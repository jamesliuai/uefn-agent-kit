"""The read-only MCP client and the --live check, against a small fake editor server."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from package_builder import Prop, verse
from uefn_agent_kit.preflight.checks.live import check_live
from uefn_agent_kit.preflight.config import load_config
from uefn_agent_kit.preflight.mcp import READ_ONLY_TOOLS, McpClient, McpError, NotAllowed
from uefn_agent_kit.preflight.project import Project
from uefn_agent_kit.preflight.report import Report
from uefn_agent_kit.preflight.verse import VerseSources
from uefn_agent_kit.preflight.checks.devices import check_devices

PLUGIN = "00000000-0000-4000-8000-000000000001"


class FakeEditor:
    """Answers initialize and call_tool like UEFN's MCP server; records every tool asked for."""

    def __init__(self, level="/%s/SampleIsland" % PLUGIN, properties=None, sse=False):
        self.level, self.properties, self.sse = level, properties or {}, sse
        self.calls = []
        editor = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if "id" not in body:
                    self.send_response(202)
                    self.end_headers()
                    return
                result = editor.answer(body["method"], body.get("params", {}))
                payload = json.dumps({"jsonrpc": "2.0", "id": body["id"], "result": result})
                self.send_response(200)
                self.send_header("Mcp-Session-Id", "test-session")
                if editor.sse:
                    self.send_header("Content-Type", "text/event-stream")
                    data = ("event: message\ndata: %s\n\n" % payload).encode()
                else:
                    self.send_header("Content-Type", "application/json")
                    data = payload.encode()
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = "http://127.0.0.1:%d/mcp" % self.server.server_port
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def answer(self, method, params):
        if method == "initialize":
            return {"protocolVersion": "2025-06-18", "capabilities": {}, "serverInfo": {"name": "fake"}}
        args = params["arguments"]
        tool = (args["toolset_name"], args["tool_name"])
        self.calls.append(tool)
        name = tool[1]
        if name == "GetCurrentLevel":
            value = self.level
        elif name == "FindActors":
            value = [{"name": "VerseDevice_C_UAID_TEST_0001", "label": "SampleDevice",
                      "actorPath": "/%s/SampleIsland.SampleIsland:PersistentLevel.VerseDevice_C_UAID_TEST_0001"
                                   % PLUGIN}]
        elif name == "GetDeviceProperties":
            wanted = args["arguments"]["propertyNames"]
            value = json.dumps({k: v for k, v in self.properties.items() if k in wanted})
        else:
            return {"content": [{"type": "text", "text": "no such tool"}], "isError": True}
        return {"content": [{"type": "text", "text": json.dumps({"returnValue": value})}]}

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()


def test_write_tools_are_refused_before_any_request():
    client = McpClient("http://127.0.0.1:9/mcp", timeout=0.5)
    for tool in ("SetDeviceProperty", "PlaceDevice", "AddEventBinding"):
        with pytest.raises(NotAllowed):
            client.call("ValkyrieFortniteToolset.DeviceToolset", tool, {})
    with pytest.raises(NotAllowed):
        client.call("editor_toolset.toolsets.python_scripting.PythonScriptingTools", "execute_python", {})


def test_the_allow_list_holds_only_reads():
    verbs = {"Set", "Add", "Remove", "Place", "Save", "Load", "Create", "Delete", "Replace", "Unload", "Rename"}
    assert all(not any(tool.startswith(v) for v in verbs) for _, tool in READ_ONLY_TOOLS)


def test_no_server_is_an_error():
    client = McpClient("http://127.0.0.1:9/mcp", timeout=0.5)
    with pytest.raises(McpError):
        client.connect()


@pytest.mark.parametrize("sse", [False, True])
def test_client_reads_json_and_event_streams(sse):
    with FakeEditor(sse=sse) as editor:
        client = McpClient(editor.url)
        client.connect()
        assert client.session_id == "test-session"
        assert client.call("EditorToolset.LevelToolset", "GetCurrentLevel") == editor.level


def live_report(island, editor):
    project = Project.locate(island.root)
    config = load_config(island.root / "preflight.toml")
    config.mcp_url = editor.url
    sources = VerseSources.load(project.verse_files())
    report = Report()
    devices = check_devices(report, project, sources, config)
    check_live(report, project, sources, config, devices)
    return [(r.status, r.check, r.detail) for r in report.rows if r.section == "editor"]


def test_live_check_flags_unsaved_debug_options(island):
    island.actor()  # nothing saved: the saved level is clean
    props = {"DebugScreen": 0, "DebugAutoPlay": True, "DebugSpeed": 1.0, "SeatCount": 6,
             "Rules": {"DebugSkipIntro": False, "Rounds": 7},
             "Debug": {"RunTests": False, "LogEvents": False, "StartingLevel": 0}}
    with FakeEditor(properties=props) as editor:
        result = live_report(island, editor)
    assert ("FAIL", "editor SampleDevice DebugAutoPlay",
            "true in the open editor (unsaved edits included), Verse default false") in result
    assert any(s == "PASS" and c == "editor SampleDevice" and "6 debug options" in d for s, c, d in result)
    assert any(s == "PASS" and c == "editor SampleDevice SeatCount" for s, c, d in result)
    assert set(editor.calls) <= READ_ONLY_TOOLS


def test_live_check_skips_another_project(island):
    island.actor()
    with FakeEditor(level="/99999999-0000-4000-8000-000000000000/OtherIsland") as editor:
        result = live_report(island, editor)
    assert result[0][0] == "WARN" and "not this project" in result[0][2]


def test_live_check_without_an_editor(island):
    island.actor()

    class Nowhere:
        url = "http://127.0.0.1:9/mcp"

    result = live_report(island, Nowhere)
    assert result[0][0] == "WARN" and "Is UEFN open?" in result[0][2]


def test_unreal_text_form_is_read():
    from uefn_agent_kit.preflight.checks.live import _ue_text
    assert _ue_text("(A=1,B=True,C=(D=2,E=\"x, y\"))") == {"A": "1", "B": "True", "C": {"D": "2", "E": "x, y"}}
    assert _ue_text("plain text") == "plain text" and _ue_text("(not a struct)") == "(not a struct)"


def test_live_check_reads_nested_settings_in_text_form(island):
    island.actor()
    props = {"DebugScreen": 0, "DebugAutoPlay": False, "DebugSpeed": 1.0, "SeatCount": 6,
             "Rules": "(Rounds=7,DebugSkipIntro=False,Mode=Classic)",
             "Debug": "(RunTests=True,LogEvents=False,StartingLevel=0)"}
    with FakeEditor(properties=props) as editor:
        result = live_report(island, editor)
    assert [c for s, c, d in result if s == "FAIL"] == ["editor SampleDevice Debug.RunTests"]
