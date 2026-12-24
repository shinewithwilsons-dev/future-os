"""MPRIS: lets the keyboard's media keys, the Plasma panel and lock screen, and phones linked with KDE Connect
control Future Music. Runs its own D-Bus connection (jeepney) on a background thread.

`Mpris.handle()` holds all the logic and needs no D-Bus, so it can be tested on its own."""
from __future__ import annotations

import sys
import threading

from PySide6.QtCore import QObject, Signal

PATH = "/org/mpris/MediaPlayer2"
ROOT = "org.mpris.MediaPlayer2"
PLAYER = "org.mpris.MediaPlayer2.Player"
PROPS = "org.freedesktop.DBus.Properties"
INTRO = "org.freedesktop.DBus.Introspectable"
BUS_NAME = "org.mpris.MediaPlayer2.futuremusic"

INTROSPECT = """<!DOCTYPE node PUBLIC "-//freedesktop//DTD D-BUS Object Introspection 1.0//EN"
 "http://www.freedesktop.org/standards/dbus/1.0/introspect.dtd">
<node>
 <interface name="org.freedesktop.DBus.Introspectable"><method name="Introspect"><arg type="s" direction="out"/></method></interface>
 <interface name="org.freedesktop.DBus.Properties">
  <method name="Get"><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="v" direction="out"/></method>
  <method name="GetAll"><arg type="s" direction="in"/><arg type="a{sv}" direction="out"/></method>
  <method name="Set"><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="v" direction="in"/></method>
  <signal name="PropertiesChanged"><arg type="s"/><arg type="a{sv}"/><arg type="as"/></signal>
 </interface>
 <interface name="org.mpris.MediaPlayer2">
  <method name="Raise"/><method name="Quit"/>
  <property name="CanQuit" type="b" access="read"/><property name="CanRaise" type="b" access="read"/>
  <property name="HasTrackList" type="b" access="read"/><property name="Identity" type="s" access="read"/>
  <property name="DesktopEntry" type="s" access="read"/>
  <property name="SupportedUriSchemes" type="as" access="read"/><property name="SupportedMimeTypes" type="as" access="read"/>
 </interface>
 <interface name="org.mpris.MediaPlayer2.Player">
  <method name="Next"/><method name="Previous"/><method name="Pause"/><method name="PlayPause"/><method name="Stop"/>
  <method name="Play"/><method name="Seek"><arg type="x" direction="in"/></method>
  <method name="SetPosition"><arg type="o" direction="in"/><arg type="x" direction="in"/></method>
  <method name="OpenUri"><arg type="s" direction="in"/></method>
  <signal name="Seeked"><arg type="x"/></signal>
  <property name="PlaybackStatus" type="s" access="read"/><property name="LoopStatus" type="s" access="readwrite"/>
  <property name="Rate" type="d" access="readwrite"/><property name="Shuffle" type="b" access="readwrite"/>
  <property name="Metadata" type="a{sv}" access="read"/><property name="Volume" type="d" access="readwrite"/>
  <property name="Position" type="x" access="read"/><property name="MinimumRate" type="d" access="read"/>
  <property name="MaximumRate" type="d" access="read"/><property name="CanGoNext" type="b" access="read"/>
  <property name="CanGoPrevious" type="b" access="read"/><property name="CanPlay" type="b" access="read"/>
  <property name="CanPause" type="b" access="read"/><property name="CanSeek" type="b" access="read"/>
  <property name="CanControl" type="b" access="read"/>
 </interface>
</node>"""

LOOP_TO_MPRIS = {"off": "None", "all": "Playlist", "one": "Track"}
LOOP_FROM_MPRIS = {v: k for k, v in LOOP_TO_MPRIS.items()}


class Mpris(QObject):
    """Commands arrive as Qt signals on the UI thread. Call update() whenever what's playing changes."""
    command = Signal(str, object)        # name, argument: play, pause, toggle, next, previous, stop, seek_by,
    #                                       seek_to, volume, shuffle, loop, raise, quit

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.lock = threading.Lock()
        self.send_lock = threading.Lock()
        self.state = {"status": "Stopped", "loop": "off", "shuffle": False, "volume": 0.8, "position": 0.0,
                      "meta": {}, "can_seek": False, "has_track": False}
        self.conn = None
        self.thread = None

    # ------------------------------------------------------------ state from the app
    def update(self, **changes) -> dict:
        """Change the published state. Returns the D-Bus properties that changed."""
        with self.lock:
            before = self._player_props()
            self.state.update(changes)
            after = self._player_props()
        changed = {k: v for k, v in after.items() if before.get(k) != v and k != "Position"}
        if changed and self.conn is not None:
            self._emit_changed(changed)
        return changed

    def set_track(self, t, length: float, art: str = "") -> None:
        if t is None:
            self.update(meta={}, has_track=False, can_seek=False)
            return
        import hashlib
        tid = "/org/futureos/music/track/" + hashlib.sha1(t.key.encode()).hexdigest()[:16]
        meta = {"mpris:trackid": ("o", tid), "xesam:title": ("s", t.title or "")}
        if t.artist:
            meta["xesam:artist"] = ("as", [t.artist])
        if t.album:
            meta["xesam:album"] = ("s", t.album)
        if length > 0:
            meta["mpris:length"] = ("x", int(length * 1_000_000))
        if art:
            meta["mpris:artUrl"] = ("s", art)
        live = t.source == "radio" or t.extra.get("live")
        self.update(meta=meta, has_track=True, can_seek=not live)

    def seeked(self, sec: float) -> None:
        with self.lock:
            self.state["position"] = sec
        if self.conn is not None:
            from jeepney import new_signal, DBusAddress
            addr = DBusAddress(PATH, interface=PLAYER)
            self._send(new_signal(addr, "Seeked", "x", (int(sec * 1_000_000),)))

    # ------------------------------------------------------------ the properties
    def _root_props(self) -> dict:
        return {"CanQuit": ("b", True), "CanRaise": ("b", True), "HasTrackList": ("b", False),
                "Identity": ("s", "Future Music"), "DesktopEntry": ("s", "future-music"),
                "SupportedUriSchemes": ("as", ["file", "http", "https"]),
                "SupportedMimeTypes": ("as", ["audio/mpeg", "audio/mp4", "audio/flac", "audio/ogg", "audio/x-wav"])}

    def _player_props(self) -> dict:
        s = self.state
        has = s["has_track"]
        return {"PlaybackStatus": ("s", s["status"]), "LoopStatus": ("s", LOOP_TO_MPRIS[s["loop"]]),
                "Rate": ("d", 1.0), "Shuffle": ("b", bool(s["shuffle"])), "Metadata": ("a{sv}", dict(s["meta"])),
                "Volume": ("d", float(s["volume"])), "Position": ("x", int(s["position"] * 1_000_000)),
                "MinimumRate": ("d", 1.0), "MaximumRate": ("d", 1.0), "CanGoNext": ("b", True),
                "CanGoPrevious": ("b", True), "CanPlay": ("b", has), "CanPause": ("b", has),
                "CanSeek": ("b", bool(s["can_seek"])), "CanControl": ("b", True)}

    # ------------------------------------------------------------ requests (no D-Bus needed)
    def handle(self, interface: str, member: str, args: tuple = ()) -> tuple[str, tuple]:
        """Answer one D-Bus method call. Returns (reply signature, reply body). Raises KeyError if unknown."""
        if interface == INTRO and member == "Introspect":
            return "s", (INTROSPECT,)
        if interface == PROPS:
            if member == "GetAll":
                with self.lock:
                    props = self._root_props() if args[0] == ROOT else self._player_props() if args[0] == PLAYER else {}
                return "a{sv}", (props,)
            if member == "Get":
                with self.lock:
                    props = self._root_props() if args[0] == ROOT else self._player_props()
                return "v", (props[args[1]],)
            if member == "Set":
                _iface, name, (_sig, value) = args
                if name == "Volume":
                    self.command.emit("volume", max(0.0, min(1.0, float(value))))
                elif name == "Shuffle":
                    self.command.emit("shuffle", bool(value))
                elif name == "LoopStatus":
                    self.command.emit("loop", LOOP_FROM_MPRIS.get(value, "off"))
                return "", ()
        if interface == ROOT and member in ("Raise", "Quit"):
            self.command.emit(member.lower(), None)
            return "", ()
        if interface == PLAYER:
            simple = {"Play": "play", "Pause": "pause", "PlayPause": "toggle", "Next": "next",
                      "Previous": "previous", "Stop": "stop"}
            if member in simple:
                self.command.emit(simple[member], None)
                return "", ()
            if member == "Seek":
                self.command.emit("seek_by", args[0] / 1_000_000)
                return "", ()
            if member == "SetPosition":
                self.command.emit("seek_to", args[1] / 1_000_000)
                return "", ()
            if member == "OpenUri":
                return "", ()
        raise KeyError(f"{interface}.{member}")

    # ------------------------------------------------------------ D-Bus plumbing
    def start(self) -> bool:
        """Connect to the session bus and start answering. False if there is no session bus or jeepney."""
        try:
            # The blocking connection: the threading one in jeepney 0.9 has no send_and_get_reply (0.6.4 test).
            # One thread receives; sends from either thread go through self.send_lock.
            from jeepney.io.blocking import open_dbus_connection
            from jeepney.bus_messages import message_bus
            self.conn = open_dbus_connection(bus="SESSION")
            reply = self.conn.send_and_get_reply(message_bus.RequestName(BUS_NAME, 4), timeout=5)
            if reply.body[0] not in (1, 4):          # primary owner / already owner
                name = f"{BUS_NAME}.instance{__import__('os').getpid()}"
                self.conn.send_and_get_reply(message_bus.RequestName(name, 4), timeout=5)
        except Exception as e:
            print(f"Future Music: media keys are off ({e.__class__.__name__}: {e})", file=sys.stderr)
            if self.conn is not None:
                try:
                    self.conn.close()
                except Exception:
                    pass
            self.conn = None
            return False
        self.thread = threading.Thread(target=self._loop, name="mpris", daemon=True)
        self.thread.start()
        return True

    def _loop(self) -> None:
        from jeepney import HeaderFields, MessageType, new_error, new_method_return
        while self.conn is not None:
            try:
                msg = self.conn.receive()
            except Exception:
                break
            h = msg.header
            if h.message_type != MessageType.method_call or h.fields.get(HeaderFields.path) != PATH:
                continue
            try:
                sig, body = self.handle(h.fields.get(HeaderFields.interface, ""), h.fields.get(HeaderFields.member, ""),
                                        msg.body)
                self._send(new_method_return(msg, sig, body))
            except Exception as e:
                self._send(new_error(msg, "org.freedesktop.DBus.Error.UnknownMethod", "s", (str(e),)))

    def _send(self, msg) -> None:
        try:
            with self.send_lock:
                if self.conn is not None:
                    self.conn.send(msg)
        except Exception as e:
            print(f"Future Music: media keys: {e}", file=sys.stderr)

    def _emit_changed(self, changed: dict) -> None:
        from jeepney import DBusAddress, new_signal
        addr = DBusAddress(PATH, interface=PROPS)
        self._send(new_signal(addr, "PropertiesChanged", "sa{sv}as", (PLAYER, changed, [])))

    def stop(self) -> None:
        conn, self.conn = self.conn, None
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
