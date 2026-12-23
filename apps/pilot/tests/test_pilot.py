import io
import json

import pytest

from future_pilot import pilot as P
from future_pilot.backend import Element, MockBackend, PilotError
from future_pilot.mcp_server import handle, serve


@pytest.fixture(autouse=True)
def runtime(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setattr(P, "MIN_GAP_SECONDS", 0)
    yield


def make(answer="allow"):
    tree = {
        "LibreOffice Writer": [
            Element("0.1", "push button", "Save", ["press"]),
            Element("0.2", "text", "Document title", [], editable=True),
            Element("0.3", "password text", "Password", [], editable=True),
            Element("0.4", "text", "Card number", [], editable=True),
            Element("0.5", "push button", "Hidden", ["press"], showing=False),
        ],
        "Konsole": [Element("0.0", "push button", "Run", ["press"])],
    }
    asked = []

    def approver(req):
        asked.append(req)
        return answer

    be = MockBackend(tree)
    return P.Pilot(be, approver), be, asked


def test_list_hides_blocked_apps():
    pilot, _, _ = make()
    out = pilot.list_apps()
    assert "LibreOffice Writer" in out and "Konsole" not in out


def test_describe_hides_password_fields():
    pilot, _, _ = make()
    out = pilot.describe(0)
    assert "Save" in out and "Password" not in out


def test_click_needs_approval_and_runs():
    pilot, be, asked = make("allow")
    assert "Done" in pilot.click(0, "0.1")
    assert be.log == [("action", 0, "0.1", "press")]
    assert asked and "Save" in asked[0].sentence()


def test_denied_click_does_nothing():
    pilot, be, _ = make("deny")
    with pytest.raises(PilotError, match="declined"):
        pilot.click(0, "0.1")
    assert be.log == []


def test_stop_answer_stops_everything():
    pilot, be, _ = make("stop")
    with pytest.raises(PilotError, match="stopped"):
        pilot.click(0, "0.1")
    assert P.is_stopped()
    with pytest.raises(PilotError, match="stopped"):
        pilot.list_apps()
    P.resume()
    assert not P.is_stopped()


def test_password_and_secret_fields_refused_without_asking():
    pilot, be, asked = make()
    for el in ("0.3", "0.4"):
        with pytest.raises(PilotError, match="password"):
            pilot.type_text(0, el, "x")
    assert asked == [] and be.log == []


def test_blocked_app_refused():
    pilot, _, asked = make()
    with pytest.raises(PilotError, match="not allowed"):
        pilot.click(1, "0.0")
    assert asked == []


def test_hidden_element_refused():
    pilot, _, _ = make()
    with pytest.raises(PilotError, match="not on screen"):
        pilot.click(0, "0.5")


def test_type_text_and_limits():
    pilot, be, _ = make()
    assert "Typed 5" in pilot.type_text(0, "0.2", "Hello")
    assert be.log[-1] == ("text", 0, "0.2", "Hello")
    with pytest.raises(PilotError, match="longer"):
        pilot.type_text(0, "0.2", "x" * (P.MAX_TEXT + 1))
    with pytest.raises(PilotError, match="not an editable"):
        pilot.type_text(0, "0.1", "x")


def test_actions_are_logged():
    pilot, _, _ = make()
    pilot.click(0, "0.1")
    assert "press LibreOffice Writer 0.1 'Save'" in pilot.log_path.read_text()


def test_mcp_roundtrip():
    pilot, be, _ = make()
    msgs = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
         "params": {"name": "pilot_click", "arguments": {"app": 0, "element": "0.1"}}},
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
         "params": {"name": "pilot_type", "arguments": {"app": 0, "element": "0.3", "text": "x"}}},
    ]
    out = io.StringIO()
    serve(lambda: pilot, io.StringIO("\n".join(json.dumps(m) for m in msgs) + "\n"), out)
    replies = [json.loads(l) for l in out.getvalue().splitlines()]
    assert [r["id"] for r in replies] == [1, 2, 3, 4]
    assert replies[0]["result"]["protocolVersion"] == "2025-03-26"
    assert {t["name"] for t in replies[1]["result"]["tools"]} >= {"pilot_click", "pilot_type"}
    assert replies[2]["result"]["isError"] is False
    assert replies[3]["result"]["isError"] is True


def test_mcp_unavailable_backend_reports_error():
    def broken():
        raise PilotError("no AT-SPI bus")
    out = io.StringIO()
    req = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "pilot_list_apps"}}
    serve(broken, io.StringIO(json.dumps(req) + "\n"), out)
    r = json.loads(out.getvalue())
    assert r["result"]["isError"] and "unavailable" in r["result"]["content"][0]["text"]


def test_unknown_method():
    pilot, _, _ = make()
    r = handle(pilot, {"jsonrpc": "2.0", "id": 9, "method": "nope"})
    assert r["error"]["code"] == -32601
