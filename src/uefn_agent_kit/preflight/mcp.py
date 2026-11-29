"""A minimal, read-only client for the UEFN editor's MCP server (JSON-RPC 2.0 over streamable HTTP).

UEFN serves its editor tools at http://127.0.0.1:8000/mcp while the editor is open. The server exposes one
top-level tool, call_tool, that runs a tool from one of its toolsets. This client only lets through the toolset
tools listed in READ_ONLY_TOOLS: anything else is refused before a request is sent, so the preflight cannot change
the open project. It keeps its session in memory and writes no files.
"""
from __future__ import annotations

import json
import socket
import urllib.error
import urllib.request

PROTOCOL_VERSION = "2025-06-18"

# The only editor tools the preflight calls. Each reads and changes nothing.
READ_ONLY_TOOLS = frozenset({
    ("EditorToolset.LevelToolset", "GetCurrentLevel"),  # the loaded level's package path
    ("EditorToolset.LevelToolset", "FindActors"),  # actor descriptors (label, name, object path)
    ("ValkyrieFortniteToolset.DeviceToolset", "GetDeviceProperties"),  # a Verse device's settings as JSON
})


class McpError(Exception):
    """The editor could not be reached, or answered with an error."""


class NotAllowed(McpError):
    """A tool outside READ_ONLY_TOOLS was asked for."""


class McpClient:
    def __init__(self, url: str, timeout: float = 30.0, opener=None):
        self.url = url
        self.timeout = timeout
        self.session_id = None
        self._next_id = 0
        self._open = opener or urllib.request.urlopen

    # -- transport --------------------------------------------------------------------------------------------

    def _post(self, payload: dict) -> dict | None:
        headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
            headers["MCP-Protocol-Version"] = PROTOCOL_VERSION
        request = urllib.request.Request(self.url, data=json.dumps(payload).encode("utf-8"), headers=headers,
                                         method="POST")
        try:
            with self._open(request, timeout=self.timeout) as response:
                session = response.headers.get("Mcp-Session-Id")
                if session:
                    self.session_id = session
                kind = response.headers.get("Content-Type", "")
                body = response.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            raise McpError("HTTP %d from %s" % (e.code, self.url)) from None
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError, OSError) as e:
            reason = getattr(e, "reason", e)
            raise McpError("cannot reach %s (%s)" % (self.url, reason)) from None
        if "id" not in payload:
            return None  # a notification: no answer expected
        return _answer(body, kind, payload["id"])

    def _rpc(self, method: str, params: dict) -> dict:
        self._next_id += 1
        answer = self._post({"jsonrpc": "2.0", "id": self._next_id, "method": method, "params": params})
        if answer is None:
            raise McpError("no answer to %s" % method)
        if answer.get("error"):
            error = answer["error"]
            raise McpError(error.get("message", str(error)) if isinstance(error, dict) else str(error))
        return answer.get("result") or {}

    # -- protocol ---------------------------------------------------------------------------------------------

    def connect(self) -> dict:
        result = self._rpc("initialize", {
            "protocolVersion": PROTOCOL_VERSION, "capabilities": {},
            "clientInfo": {"name": "uefn-preflight", "version": "0.1"},
        })
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return result

    def call(self, toolset: str, tool: str, arguments: dict | None = None):
        """Runs one read-only toolset tool; returns its returnValue (parsed from JSON where it is JSON)."""
        if (toolset, tool) not in READ_ONLY_TOOLS:
            raise NotAllowed("%s.%s is not a read-only tool this client may call" % (toolset, tool))
        result = self._rpc("tools/call", {"name": "call_tool", "arguments": {
            "toolset_name": toolset, "tool_name": tool, "arguments": arguments or {}}})
        text = _text_of(result)
        if result.get("isError"):
            raise McpError(text.strip() or "%s failed" % tool)
        try:
            value = json.loads(text)
        except ValueError:
            return text
        if isinstance(value, dict) and "returnValue" in value:
            value = value["returnValue"]
        return value


def _answer(body: str, kind: str, wanted_id) -> dict:
    """The JSON-RPC answer in a plain JSON body or in a server-sent event stream."""
    messages = []
    if kind.startswith("text/event-stream"):
        data = []
        for line in body.splitlines() + [""]:
            if line.startswith("data:"):
                data.append(line[5:].strip())
            elif not line.strip() and data:
                messages.append("\n".join(data))
                data = []
    elif body.strip():
        messages.append(body)
    parsed = []
    for message in messages:
        try:
            parsed.append(json.loads(message))
        except ValueError:
            continue
    for message in parsed:
        if isinstance(message, dict) and message.get("id") == wanted_id:
            return message
    if parsed and isinstance(parsed[-1], dict):
        return parsed[-1]
    raise McpError("unreadable answer from the editor: %s" % body[:200])


def _text_of(result: dict) -> str:
    parts = [c.get("text", "") for c in result.get("content", []) if isinstance(c, dict) and c.get("type") == "text"]
    if not parts and result.get("structuredContent") is not None:
        parts.append(json.dumps(result["structuredContent"]))
    return "\n".join(parts)
