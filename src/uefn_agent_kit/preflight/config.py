"""preflight.toml: optional settings for a project's preflight. Every section and key is optional."""
from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from . import words
from .report import FAIL, WARN

DEFAULT_MCP_URL = "http://127.0.0.1:8000/mcp"

# The .uefnproject matchmaking settings preflight.toml can set expectations for, by friendly name:
# (path in the project file, whether the friendly value is the inverse of the stored bool).
PROJECT_SETTINGS = {
    "max_players": (("dataSets", "matchmaking", "maxPlayers"), False),
    "min_players": (("dataSets", "matchmaking", "minPlayers"), False),
    "max_party_size": (("dataSets", "matchmaking", "maxSocialPartySize"), False),
    "max_team_count": (("dataSets", "matchmaking", "maxTeamCount"), False),
    "max_team_size": (("dataSets", "matchmaking", "maxTeamSize"), False),
    "split_screen": (("dataSets", "matchmaking", "splitscreenDisabled"), True),
    "join_in_progress": (("dataSets", "matchmaking", "allowJoinInProgress"), False),
    "squad_fill": (("dataSets", "matchmaking", "allowSquadFillOption"), False),
    "queue_privacy": (("dataSets", "matchmaking", "islandQueuePrivacy"), False),
    "skill_based_matchmaking": (("dataSets", "matchmaking", "useSkillBasedMatchmaking"), False),
    "compatibility_version": (("compatibilityVersion",), False),
}


class ConfigError(ValueError):
    pass


@dataclass
class Expectation:
    """What a value must be: exactly `value`, within min/max, or one of `one_of`."""
    key: str
    value: object = None
    min: float | None = None
    max: float | None = None
    one_of: list | None = None
    severity: str = FAIL
    note: str = ""
    has_value: bool = False

    def describe(self) -> str:
        parts = []
        if self.has_value:
            parts.append("must be %s" % _show(self.value))
        if self.min is not None:
            parts.append("at least %s" % _show(self.min))
        if self.max is not None:
            parts.append("at most %s" % _show(self.max))
        if self.one_of is not None:
            parts.append("one of %s" % ", ".join(_show(v) for v in self.one_of))
        return " and ".join(parts)

    def accepts(self, actual) -> bool:
        if self.has_value and not _equal(actual, self.value):
            return False
        if self.min is not None or self.max is not None:
            if isinstance(actual, bool) or not isinstance(actual, (int, float)):
                return False
            if self.min is not None and actual < self.min:
                return False
            if self.max is not None and actual > self.max:
                return False
        if self.one_of is not None and not any(_equal(actual, v) for v in self.one_of):
            return False
        return True


def _show(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return '"%s"' % value
    return str(value)


def _equal(a, b) -> bool:
    if isinstance(b, bool) or isinstance(a, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(a - b) <= 1e-6 * max(1.0, abs(b))
    return a == b


@dataclass
class Config:
    path: Path | None = None
    debug_names: list = field(default_factory=lambda: ["debug*"])
    device_require: list = field(default_factory=list)
    device_count: list = field(default_factory=list)
    verse_require: list = field(default_factory=list)
    project: dict = field(default_factory=dict)  # friendly key -> Expectation
    banned: list = field(default_factory=lambda: list(words.DEFAULT_BANNED))
    rewards: list = field(default_factory=lambda: list(words.DEFAULT_REWARDS))
    debug_markers: list = field(default_factory=lambda: list(words.DEFAULT_DEBUG_MARKERS))
    allow: list = field(default_factory=lambda: list(words.DEFAULT_ALLOW))
    include_comments: bool = False
    banned_severity: str = FAIL
    listing_images: str | None = None
    listing_counts: dict = field(default_factory=lambda: {"landscape": 2, "portrait": 2, "logo": 1})
    listing_max_mb: float = 5.0
    listing_text: list = field(default_factory=list)
    mcp_url: str = DEFAULT_MCP_URL
    mcp_timeout: float = 30.0


_SECTIONS = {"devices", "verse", "project", "text", "listing", "live"}


def load_config(path: Path | None, required: bool = False) -> Config:
    """Reads preflight.toml. With no file (and not required), the defaults."""
    if path is None or not Path(path).is_file():
        if required:
            raise ConfigError("config file %s not found" % path)
        return Config()
    try:
        data = tomllib.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise ConfigError("cannot read %s: %s" % (path, e)) from None
    config = Config(path=Path(path))
    _unknown(data, _SECTIONS, "")

    devices = _table(data, "devices")
    _unknown(devices, {"debug_names", "require", "count"}, "devices")
    if "debug_names" in devices:
        config.debug_names = _strings(devices["debug_names"], "devices.debug_names")
    config.device_require = _expectations(_table(devices, "require", "devices"), "devices.require")
    config.device_count = _expectations(_table(devices, "count", "devices"), "devices.count", default_severity=WARN)
    for e in config.device_count:
        if e.has_value and (isinstance(e.value, bool) or not isinstance(e.value, int)):
            raise ConfigError("devices.count.%s must be a whole number" % e.key)

    verse = _table(data, "verse")
    _unknown(verse, {"require"}, "verse")
    config.verse_require = _expectations(_table(verse, "require", "verse"), "verse.require")

    project = _table(data, "project")
    _unknown(project, set(PROJECT_SETTINGS), "project")
    config.project = {e.key: e for e in _expectations(project, "project")}

    text = _table(data, "text")
    lists = {"banned", "rewards", "debug_markers", "allow"}
    _unknown(text, lists | {"extra_" + k for k in lists} | {"include_comments", "banned_severity"}, "text")
    for name in sorted(lists):
        if name in text:
            setattr(config, name, _strings(text[name], "text." + name))
        if "extra_" + name in text:
            getattr(config, name).extend(_strings(text["extra_" + name], "text.extra_" + name))
    config.include_comments = _bool(text.get("include_comments", False), "text.include_comments")
    severity = str(text.get("banned_severity", "fail")).upper()
    if severity not in (FAIL, WARN):
        raise ConfigError('text.banned_severity must be "fail" or "warn"')
    config.banned_severity = severity
    for name in lists:
        try:
            words.WordList(getattr(config, name))
        except words.WordListError as e:
            raise ConfigError("text.%s: %s" % (name, e)) from None

    listing = _table(data, "listing")
    _unknown(listing, {"images", "landscape", "portrait", "logo", "max_mb", "text"}, "listing")
    if "images" in listing:
        if not isinstance(listing["images"], str) or not listing["images"].strip():
            raise ConfigError("listing.images must be a folder path")
        config.listing_images = listing["images"]
    for kind in ("landscape", "portrait", "logo"):
        if kind in listing:
            value = listing[kind]
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ConfigError("listing.%s must be a whole number of images" % kind)
            config.listing_counts[kind] = value
    if "max_mb" in listing:
        config.listing_max_mb = _number(listing["max_mb"], "listing.max_mb")
    config.listing_text = _strings(listing.get("text", []), "listing.text")

    live = _table(data, "live")
    _unknown(live, {"url", "timeout"}, "live")
    if "url" in live:
        if not isinstance(live["url"], str) or not live["url"].startswith(("http://", "https://")):
            raise ConfigError("live.url must be an http:// URL")
        config.mcp_url = live["url"]
    if "timeout" in live:
        config.mcp_timeout = _number(live["timeout"], "live.timeout")
    return config


def _table(data: dict, key: str, where: str = "") -> dict:
    value = data.get(key, {})
    if not isinstance(value, dict):
        raise ConfigError("%s must be a table" % ((where + "." if where else "") + key))
    return value


def _unknown(table: dict, allowed: set, where: str) -> None:
    extra = sorted(set(table) - allowed)
    if extra:
        raise ConfigError("unknown key%s in %s: %s (allowed: %s)" % (
            "s" if len(extra) > 1 else "", "[%s]" % where if where else "preflight.toml", ", ".join(extra),
            ", ".join(sorted(allowed))))


def _strings(value, where: str) -> list:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ConfigError("%s must be a list of strings" % where)
    return list(value)


def _bool(value, where: str) -> bool:
    if not isinstance(value, bool):
        raise ConfigError("%s must be true or false" % where)
    return value


def _number(value, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        raise ConfigError("%s must be a positive number" % where)
    return float(value)


def _expectations(table: dict, where: str, default_severity: str = FAIL) -> list:
    result = []
    for key, spec in table.items():
        e = Expectation(key=key, severity=default_severity)
        if isinstance(spec, dict):
            _unknown(spec, {"value", "min", "max", "one_of", "severity", "note"}, "%s.%s" % (where, key))
            if "value" in spec:
                e.value, e.has_value = _scalar(spec["value"], where, key), True
            for bound in ("min", "max"):
                if bound in spec:
                    if isinstance(spec[bound], bool) or not isinstance(spec[bound], (int, float)):
                        raise ConfigError("%s.%s.%s must be a number" % (where, key, bound))
                    setattr(e, bound, spec[bound])
            if "one_of" in spec:
                if not isinstance(spec["one_of"], list) or not spec["one_of"]:
                    raise ConfigError("%s.%s.one_of must be a list of values" % (where, key))
                e.one_of = [_scalar(v, where, key) for v in spec["one_of"]]
            severity = str(spec.get("severity", default_severity)).upper()
            if severity not in (FAIL, WARN):
                raise ConfigError('%s.%s.severity must be "fail" or "warn"' % (where, key))
            e.severity = severity
            note = spec.get("note", "")
            if not isinstance(note, str):
                raise ConfigError("%s.%s.note must be text" % (where, key))
            e.note = note
            if not (e.has_value or e.min is not None or e.max is not None or e.one_of is not None):
                raise ConfigError("%s.%s needs value, min, max or one_of" % (where, key))
        else:
            e.value, e.has_value = _scalar(spec, where, key), True
        result.append(e)
    return result


def _scalar(value, where: str, key: str):
    if isinstance(value, (bool, int, float, str)):
        return value
    raise ConfigError("%s.%s must be true/false, a number or text" % (where, key))
