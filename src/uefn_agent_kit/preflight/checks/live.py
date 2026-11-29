"""Check 5 (--live): the same debug options as the open editor holds them, unsaved edits included.

The saved level is what a fresh session loads, but a push to Epic sends what the open editor holds. This asks the
editor's MCP server, with read-only tools only (see mcp.READ_ONLY_TOOLS), for the current value of every debug
option and every [devices.require] setting of each saved Verse device.
"""
from __future__ import annotations

import json

from ..mcp import McpClient, McpError
from ..report import FAIL, INFO, PASS, WARN
from ..settings import DebugNames, NotALiteral, declared_settings, resolve
from ..verse import EnumCase, same_value, show

LEVEL = ("EditorToolset.LevelToolset", "GetCurrentLevel")
FIND = ("EditorToolset.LevelToolset", "FindActors")
PROPERTIES = ("ValkyrieFortniteToolset.DeviceToolset", "GetDeviceProperties")


def check_live(report, project, sources, config, devices, client: McpClient | None = None) -> None:
    report.section = "editor"
    client = client or McpClient(config.mcp_url, config.mcp_timeout)
    try:
        client.connect()
        level = client.call(*LEVEL)
    except McpError as e:
        report.add(WARN, "editor", "skipped: %s. Is UEFN open?" % e)
        return
    level = level if isinstance(level, str) else ""
    mount = level.strip("/").split("/")[0] if level else ""
    if not level:
        report.add(WARN, "editor", "skipped: the editor has no level loaded")
        return
    if project.plugin_names and mount not in project.plugin_names:
        report.add(WARN, "editor", "skipped: the open editor has %s loaded, which is not this project" % level)
        return
    report.add(INFO, "editor", "connected to %s, level %s" % (client.url, level))

    debug = DebugNames(config.debug_names)
    checked = 0
    for device in devices:
        if not device.device_class or device.device_class not in sources.classes:
            continue
        declared = declared_settings(sources, device.device_class)
        wanted = {d.path: d for d in declared if debug.is_debug(d.path, d.classes)}
        for req in config.device_require:
            d = resolve(sources, device.device_class, req.key)
            if d is not None:
                wanted.setdefault(req.key, d)
        if not wanted:
            continue
        checked += 1
        check = "editor %s" % device.name
        try:
            path = _find_actor(client, device)
            if path is None:
                report.add(WARN, check, "not found in the open level (removed since the last save?)")
                continue
            values = _read(client, path, sorted({p.split(".")[0] for p in wanted}))
            missing = [p for p in wanted if p not in values]
            if missing:
                values.update(_read(client, path, missing))
        except McpError as e:
            report.add(WARN, check, "the editor did not answer: %s" % e)
            continue
        _judge(report, check, device, wanted, values, debug, config)
    if checked == 0:
        report.add(INFO, "editor", "no saved device has debug options or required settings to read")


def _find_actor(client, device) -> str | None:
    if device.label:
        found = client.call(*FIND, {"filter": {"name": device.label}})
        for desc in found if isinstance(found, list) else []:
            if isinstance(desc, dict) and desc.get("name") == device.actor_name and desc.get("actorPath"):
                return desc["actorPath"]
        return None
    return device.actor_path


def _read(client, actor_path, names) -> dict:
    answer = client.call(*PROPERTIES, {"device": {"refPath": actor_path}, "propertyNames": list(names)})
    if isinstance(answer, str):
        try:
            answer = json.loads(answer)
        except ValueError:
            raise McpError("unreadable GetDeviceProperties answer: %s" % answer[:200]) from None
    flat = {}
    _flatten(answer if isinstance(answer, dict) else {}, "", flat)
    return flat


def _flatten(node: dict, prefix: str, out: dict) -> None:
    for key, value in node.items():
        if isinstance(value, str) and value.strip().startswith("{"):
            try:
                value = json.loads(value)
            except ValueError:
                pass
        elif isinstance(value, str):
            value = _ue_text(value)
        if isinstance(value, dict):
            _flatten(value, prefix + key + ".", out)
        else:
            out[prefix + key] = _normalise(value)


def _ue_text(text: str):
    """Unreal's text form of a struct or object, "(A=1,B=True,C=(D=2))", as a dict; other text unchanged."""
    t = text.strip()
    if not (t.startswith("(") and t.endswith(")") and "=" in t):
        return text
    body, parts, depth, start, quoted = t[1:-1], [], 0, 0, False
    for k, c in enumerate(body):
        if c == '"':
            quoted = not quoted
        elif quoted:
            continue
        elif c in "([":
            depth += 1
        elif c in ")]":
            depth -= 1
        elif c == "," and depth == 0:
            parts.append(body[start:k])
            start = k + 1
    parts.append(body[start:])
    result = {}
    for part in parts:
        name, eq, value = part.partition("=")
        if not eq or not name.strip().isidentifier():
            return text
        value = value.strip().strip('"')
        result[name.strip()] = _ue_text(value)
    return result


def _normalise(value):
    if isinstance(value, str):
        text = value.strip()
        if text.lower() in ("true", "false"):
            return text.lower() == "true"
        for convert in (int, float):
            try:
                return convert(text)
            except ValueError:
                pass
    return value


def _judge(report, check, device, wanted, values, debug, config) -> None:
    good, missing = [], []
    for path, d in sorted(wanted.items()):
        if path not in values:
            missing.append(path)
            continue
        value = values[path]
        try:
            default = d.default()
        except NotALiteral:
            default = None
        if isinstance(default, EnumCase) and isinstance(value, str):
            ok = default.matches(value)
        else:
            ok = default is not None and same_value(value, default)
        if debug.is_debug(path, d.classes):
            if default is None:
                report.add(WARN, "%s %s" % (check, path), "%s; its Verse default %s cannot be compared"
                           % (show(value), d.default_text))
            elif ok:
                good.append(path)
            else:
                report.add(FAIL, "%s %s" % (check, path), "%s in the open editor (unsaved edits included), Verse "
                           "default %s" % (show(value), show(default)))
        for req in config.device_require:
            if req.key == path:
                if req.accepts(value):
                    report.add(PASS, "%s %s" % (check, path), "%s in the open editor" % show(value))
                else:
                    report.add(req.severity, "%s %s" % (check, path), "%s in the open editor, %s%s" % (
                        show(value), req.describe(), " (%s)" % req.note if req.note else ""))
    if good:
        report.add(PASS, check, "%d debug option%s read from the open editor, all at their Verse defaults"
                   % (len(good), "" if len(good) == 1 else "s"))
    if missing:
        report.add(WARN, check, "not in the editor's answer: %s" % ", ".join(missing))
