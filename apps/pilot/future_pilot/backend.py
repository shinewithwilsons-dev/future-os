"""Accessibility backends.

Future Pilot never moves the mouse or reads pixels. It works through the
AT-SPI accessibility tree, which KDE Plasma exposes on Wayland and X11, so it
can only press things that an app itself declares as buttons, menu items,
links and text fields.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Protocol

# Roles that are worth showing to the assistant.
ACTIONABLE_ROLES = {
    "push button", "button", "toggle button", "check box", "radio button",
    "menu item", "check menu item", "radio menu item", "menu", "link",
    "page tab", "combo box", "list item", "tree item", "spin button",
    "text", "entry", "password text", "slider", "toolbar button",
}
TEXT_ROLES = {"text", "entry", "password text", "terminal"}


@dataclass
class Element:
    id: str              # path of child indexes from the app root, e.g. "0.2.5"
    role: str
    name: str
    actions: list[str] = field(default_factory=list)
    editable: bool = False
    showing: bool = True

    def as_dict(self) -> dict:
        return {"id": self.id, "role": self.role, "name": self.name,
                "actions": self.actions, "editable": self.editable}


@dataclass
class App:
    index: int
    name: str
    pid: int = 0


class Backend(Protocol):
    def apps(self) -> list[App]: ...
    def elements(self, app: int, limit: int = 200) -> list[Element]: ...
    def element(self, app: int, element_id: str) -> Element: ...
    def do_action(self, app: int, element_id: str, action: str) -> None: ...
    def set_text(self, app: int, element_id: str, text: str) -> None: ...


class PilotError(Exception):
    pass


class AtspiBackend:
    """Real backend using gi.repository.Atspi (Debian: gir1.2-atspi-2.0)."""

    def __init__(self) -> None:
        try:
            import gi
            gi.require_version("Atspi", "2.0")
            from gi.repository import Atspi
        except (ImportError, ValueError) as exc:  # pragma: no cover - needs a desktop
            raise PilotError("AT-SPI is not available (install gir1.2-atspi-2.0)") from exc
        self.Atspi = Atspi

    # -- helpers --------------------------------------------------------
    def _desktop(self):
        return self.Atspi.get_desktop(0)

    def _app(self, index: int):
        desk = self._desktop()
        if index < 0 or index >= desk.get_child_count():
            raise PilotError(f"No app with index {index}")
        return desk.get_child_at_index(index)

    def _resolve(self, app: int, element_id: str):
        node = self._app(app)
        if element_id:
            for part in element_id.split("."):
                i = int(part)
                if i < 0 or i >= node.get_child_count():
                    raise PilotError(f"Element {element_id} no longer exists; describe the app again")
                node = node.get_child_at_index(i)
        return node

    def _to_element(self, node, element_id: str) -> Element:
        A = self.Atspi
        actions: list[str] = []
        act = node.get_action_iface()
        if act is not None:
            actions = [act.get_action_name(i) for i in range(act.get_n_actions())]
        states = node.get_state_set()
        editable = node.get_editable_text_iface() is not None and states.contains(A.StateType.EDITABLE)
        return Element(element_id, node.get_role_name() or "", node.get_name() or "",
                       actions, editable, states.contains(A.StateType.SHOWING))

    # -- Backend --------------------------------------------------------
    def apps(self) -> list[App]:
        desk = self._desktop()
        out = []
        for i in range(desk.get_child_count()):
            a = desk.get_child_at_index(i)
            if a is None:
                continue
            try:
                pid = a.get_process_id()
            except Exception:  # pragma: no cover
                pid = 0
            out.append(App(i, a.get_name() or "(unnamed)", pid))
        return out

    def elements(self, app: int, limit: int = 200) -> list[Element]:
        A = self.Atspi
        found: list[Element] = []
        stack = [(self._app(app), "")]
        visited = 0
        while stack and len(found) < limit and visited < 5000:
            node, path = stack.pop()
            visited += 1
            try:
                states = node.get_state_set()
                if path and not states.contains(A.StateType.SHOWING):
                    continue
                el = self._to_element(node, path)
                if el.role in ACTIONABLE_ROLES and (el.actions or el.editable):
                    found.append(el)
                n = node.get_child_count()
            except Exception:
                continue
            for i in reversed(range(min(n, 500))):
                child = node.get_child_at_index(i)
                if child is not None:
                    stack.append((child, f"{path}.{i}" if path else str(i)))
        return found

    def element(self, app: int, element_id: str) -> Element:
        return self._to_element(self._resolve(app, element_id), element_id)

    def do_action(self, app: int, element_id: str, action: str) -> None:
        node = self._resolve(app, element_id)
        act = node.get_action_iface()
        if act is None:
            raise PilotError("That element has no actions")
        names = [act.get_action_name(i) for i in range(act.get_n_actions())]
        if action not in names:
            raise PilotError(f"Action '{action}' not offered; choose from {names}")
        act.do_action(names.index(action))

    def set_text(self, app: int, element_id: str, text: str) -> None:
        node = self._resolve(app, element_id)
        ed = node.get_editable_text_iface()
        if ed is None:
            raise PilotError("That element is not an editable text field")
        ed.set_text_contents(text)


class MockBackend:
    """In-memory backend for tests and demos."""

    def __init__(self, tree: dict[str, list[Element]]) -> None:
        self.tree = tree
        self.log: list[tuple] = []

    def apps(self) -> list[App]:
        return [App(i, name, 1000 + i) for i, name in enumerate(self.tree)]

    def _list(self, app: int) -> list[Element]:
        names = list(self.tree)
        if app < 0 or app >= len(names):
            raise PilotError(f"No app with index {app}")
        return self.tree[names[app]]

    def elements(self, app: int, limit: int = 200) -> list[Element]:
        return self._list(app)[:limit]

    def element(self, app: int, element_id: str) -> Element:
        for el in self._list(app):
            if el.id == element_id:
                return el
        raise PilotError(f"Element {element_id} no longer exists; describe the app again")

    def do_action(self, app: int, element_id: str, action: str) -> None:
        self.log.append(("action", app, element_id, action))

    def set_text(self, app: int, element_id: str, text: str) -> None:
        self.log.append(("text", app, element_id, text))


def summarise(elements: Iterable[Element]) -> str:
    lines = []
    for e in elements:
        extra = " [editable]" if e.editable else ""
        acts = f" actions={','.join(e.actions)}" if e.actions else ""
        lines.append(f"{e.id}: {e.role} '{e.name}'{acts}{extra}")
    return "\n".join(lines) or "(nothing actionable is showing)"
