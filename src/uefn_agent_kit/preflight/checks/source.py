"""Checks 3a and 3b: the project's Verse source.

3a. Debug switches in the source itself: a debug option (or debug-named constant) of type logic whose default is
    true is on wherever the device is placed, unless someone turns it off. [verse.require] in preflight.toml pins
    other declarations, such as a trace switch or a debug option's release value.
3b. Words in string literals. Epic's content review reads Verse source (an island failed on a plain-text word
    list), Developer Rules 1.13 keeps reward and coin wording out of an island's listing, loading text and lobby
    art, and leftover markers such as TODO or "placeholder" can reach the screen.
"""
from __future__ import annotations

import bisect

from ..report import FAIL, PASS, WARN
from ..settings import DebugNames, declared_settings, is_device_class, resolve
from ..verse import NotALiteral, literal_value, show
from ..words import WordList

MAX_PLACES = 10
_SEPARATOR = "\x00"  # joins the scanned texts: never matched by a list entry, and a word boundary


def check_verse_defaults(report, project, sources, config) -> None:
    report.section = "verse"
    if not sources.files:
        return
    debug = DebugNames(config.debug_names)
    seen, total, on = set(), 0, []
    device_classes = [c for c in sources.classes if is_device_class(sources, c)]
    for cls in sorted(device_classes):
        for d in declared_settings(sources, cls):
            if not debug.is_debug(d.path, d.classes):
                continue
            key = (str(d.field.file), d.field.line, d.default_text)
            if key in seen:
                continue
            seen.add(key)
            total += 1
            if (d.field.type or "").strip() == "logic" and d.default_text == "true":
                on.append((d.path, d.field, "%s.%s" % (cls, d.path)))
    constants = 0
    for c in sources.constants:
        if debug.matches(c.name) and (c.type or "").strip() in ("logic", "") and c.value == "true":
            on.append((c.name, c, c.name))
        elif debug.matches(c.name):
            constants += 1
    for path, fld, full in on:
        report.add(WARN, "verse %s" % path, "a debug switch that defaults to true (%s:%d): it is on wherever it is "
                   "used unless switched off in the editor" % (fld.file.name, fld.line))
    if not on:
        report.add(PASS, "verse debug defaults", "%d debug option%s in %d device class%s, %d debug-named constant%s: "
                   "none defaults to true" % (total, "" if total == 1 else "s", len(device_classes),
                                              "" if len(device_classes) == 1 else "es", constants,
                                              "" if constants == 1 else "s"))
    for req in config.verse_require:
        found = _declarations(sources, req.key)
        if not found:
            report.add(WARN, "verse %s" % req.key, "required by preflight.toml, but no declaration by that name "
                       "is in the Verse source")
            continue
        note = " (%s)" % req.note if req.note else ""
        for label, fld, text in found:
            place = "%s:%d" % (fld.file.name, fld.line)
            try:
                value = literal_value(fld.type, text)
            except NotALiteral:
                report.add(WARN, "verse %s" % label, "%s is not a plain value to compare (%s); required: %s"
                           % (text, place, req.describe()))
                continue
            if req.accepts(value):
                report.add(PASS, "verse %s" % label, "%s (%s)" % (show(value), place))
            else:
                report.add(req.severity, "verse %s" % label, "%s (%s), %s%s" % (show(value), place, req.describe(),
                                                                                  note))


def _declarations(sources, key) -> list:
    """(label, field, default text) for the declarations a [verse.require] key names: a module constant, a field
    of any class, ClassName.Field, or a device setting path such as Debug.SkipIntro."""
    found = []
    if "." not in key:
        found += [(c.name, c, c.value) for c in sources.constants if c.name == key]
        for cls in sorted(sources.classes):
            fld = sources.classes[cls].fields.get(key)
            if fld is not None and not fld.is_override:
                found.append(("%s.%s" % (cls, key), fld, fld.value))
        return found
    head, rest = key.split(".", 1)
    if head in sources.classes:
        d = resolve(sources, head, rest)
        return [(key, d.field, d.default_text)] if d else []
    seen = set()
    for cls in sorted(sources.classes):
        if is_device_class(sources, cls):
            d = resolve(sources, cls, key)
            if d and (d.field.file, d.field.line, d.default_text) not in seen:
                seen.add((d.field.file, d.field.line, d.default_text))
                found.append(("%s.%s" % (cls, key), d.field, d.default_text))
    return found


def check_verse_text(report, project, sources, config) -> None:
    report.section = "verse"
    for path, error in sources.errors:
        report.add(FAIL, "verse files", "cannot read %s: %s" % (project.shown(path), error))
    if not sources.files:
        report.add(FAIL, "verse files", "no .verse files under %s" % project.shown(project.content))
        return
    literal_count = sum(len(f.lexed.literals) for f in sources.files)
    scope = "%d string literals of %d files" % (literal_count, len(sources.files))
    allow = config.allow

    banned = WordList(config.banned, allow)
    hits = _scan(sources, banned, comments=config.include_comments)
    if hits:
        places = ["%s (%s:%d)" % (h.shown(), f.path.name, line) for h, f, line in hits]
        report.add(config.banned_severity, "verse banned words", "%d in %s: %s%s. Epic's content review reads Verse source; "
                   "store such lists encoded or hashed" % (
                       len(hits), "string literals" + (" and comments" if config.include_comments else ""),
                       ", ".join(places[:MAX_PLACES]), _more(places)))
    elif banned:
        report.add(PASS, "verse banned words", "none in %s%s" % (scope, " and their comments"
                                                                 if config.include_comments else ""))

    for name, entries, why in (
            ("verse reward words", config.rewards,
             "Rule 1.13 keeps these out of the listing, loading text and lobby art: check where each one shows"),
            ("verse debug markers", config.debug_markers, "Check none of these reaches the screen")):
        wordlist = WordList(entries, allow)
        if not wordlist:
            continue
        hits = _scan(sources, wordlist)
        if not hits:
            report.add(PASS, name, "none in %s" % scope)
            continue
        report.add(WARN, name, "%s. %s" % (_grouped(hits), why))


def _scan(sources, wordlist, comments=False) -> list:
    """(hit, file, line) for every match in the string literals (and comments) of every file."""
    parts, starts, owners = [], [], []
    pos = 0
    for f in sources.files:
        items = f.lexed.literals + (f.lexed.comments if comments else [])
        for offset, text in items:
            if not text:
                continue
            starts.append(pos)
            owners.append((f, offset))
            parts.append(text)
            pos += len(text) + 1
    if not parts:
        return []
    found = []
    for hit in wordlist.find(_SEPARATOR.join(parts)):
        k = bisect.bisect_right(starts, hit.offset) - 1
        f, offset = owners[k]
        found.append((hit, f, f.lines.line(offset + hit.offset - starts[k])))
    return found


def _grouped(hits) -> str:
    """ "coin* x14 (a.verse:3, b.verse:9, ...); xp x2 (...)" """
    groups = {}
    for hit, f, line in hits:
        groups.setdefault(hit.entry, []).append("%s:%d" % (f.path.name, line))
    parts = []
    for entry, places in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        unique = list(dict.fromkeys(places))
        parts.append('"%s" x%d (%s%s)' % (entry, len(places), ", ".join(unique[:4]),
                                         ", ..." if len(unique) > 4 else ""))
    return "; ".join(parts)


def _more(places) -> str:
    return " and %d more" % (len(places) - MAX_PLACES) if len(places) > MAX_PLACES else ""
