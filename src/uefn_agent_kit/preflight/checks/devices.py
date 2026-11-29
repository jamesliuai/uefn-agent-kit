"""Check 1: the Verse device settings saved in the level.

A debug option left on in the saved level ships to players (and to Epic's reviewers). This reads every Verse
device saved under Content/__ExternalActors__, decodes the settings saved on it, and compares each debug option
(by default any setting whose name, or the name or class of an editable it sits in, starts with "Debug") with
its default in the project's Verse source.
"""
from __future__ import annotations

from ..actors import UNREADABLE, actor_files, read_actor_file
from ..report import FAIL, INFO, PASS, WARN
from ..settings import DebugNames, NotALiteral, declared_settings, is_device_class, resolve
from ..verse import same_value, show

MAX_LISTED = 8


def check_devices(report, project, sources, config, actor_paths=None, verbose=False) -> list:
    """Adds the saved-device rows; returns the SavedDevice list (the live check reuses it)."""
    report.section = "devices"
    debug = DebugNames(config.debug_names)
    if actor_paths:
        folders = list(actor_paths)
    elif project.actors_dir.is_dir():
        folders = [project.actors_dir]
    else:
        report.add(WARN, "devices", "no %s folder: the level is not saved one file per actor, so saved device "
                   "settings cannot be read" % project.shown(project.actors_dir))
        return []
    files = actor_files(folders)
    missing = [f for f in folders if not f.exists()]
    for f in missing:
        report.add(FAIL, "devices", "%s does not exist" % f)
    packages = project.verse_packages
    if not packages:
        report.add(WARN, "devices", "the project file names no plugin, so the project's Verse classes cannot be told "
                   "apart from Epic's; saved devices not checked")
        return []

    devices = []
    for path in files:
        devices.extend(read_actor_file(path, packages, lambda name: is_device_class(sources, name)))
    if not devices:
        report.add(INFO, "devices", "no Verse device saved in %d actor files under %s"
                   % (len(files), ", ".join(project.shown(f) for f in folders)))
        _counts(report, {}, config)
        _requirements(report, [], sources, config)
        return devices

    by_class = {}
    for device in devices:
        by_class.setdefault(device.device_class, []).append(device)
    report.add(INFO, "devices", "%d Verse device%s in %d actor file%s: %s" % (
        len(devices), "" if len(devices) == 1 else "s", len(files), "" if len(files) == 1 else "s",
        ", ".join("%s x%d" % (c, len(d)) if len(d) > 1 else c for c, d in sorted(by_class.items()))))

    for device in devices:
        _check_device(report, project, sources, debug, device, verbose)
    _counts(report, by_class, config, sum(1 for d in devices if not d.device_class))
    _requirements(report, devices, sources, config)
    return devices


def _counts(report, by_class, config, unreadable=0) -> None:
    """[devices.count]: how many of a device class the level should hold."""
    for req in config.device_count:
        placed = len(by_class.get(req.key, []))
        check = "devices %s" % req.key
        caveat = ""
        if unreadable:
            caveat = " (and %d actor file%s that could not be read)" % (unreadable, "" if unreadable == 1 else "s")
        if req.accepts(placed):
            report.add(PASS, check, "%d placed%s" % (placed, caveat))
        else:
            names = ", ".join(d.name for d in by_class.get(req.key, []))
            report.add(req.severity, check, "%d placed%s%s, %s%s" % (
                placed, " (%s)" % names if names else "", caveat, req.describe().replace("must be", "expected"),
                " (%s)" % req.note if req.note else ""))


def _check_device(report, project, sources, debug, device, verbose) -> None:
    check = "device %s" % device.name
    where = project.shown(device.file)
    for problem in device.problems:
        report.add(FAIL, check, "%s: %s" % (where, problem))
    if device.device_class and debug.matches(device.device_class):
        report.add(WARN, check, "a %s is placed in the level: its class name marks it as a debug tool (%s)"
                   % (device.device_class, where))
    if not device.device_class:
        return  # the file could not be read: the FAIL above says why
    cls = sources.classes.get(device.device_class)
    if cls is None:
        named = [s for s in device.settings.values() if debug.is_debug(s.path, s.classes)]
        report.add(WARN, check, "class %s is not in the project's Verse source, so its saved settings cannot be "
                   "compared with defaults (%s)%s" % (device.device_class, where,
                                                      "; debug-named settings saved: " + ", ".join(
                                                          s.path for s in named) if named else ""))
        return

    declared = declared_settings(sources, device.device_class)
    debug_declared = [d for d in declared if debug.is_debug(d.path, d.classes)]
    failures = 0
    other_changes = []
    for setting in device.settings.values():
        decl = resolve(sources, device.device_class, setting.path, setting.owner_class)
        is_debug = debug.is_debug(setting.path, setting.classes)
        if decl is None:
            if is_debug:
                report.add(WARN, "%s %s" % (check, setting.path),
                           "saved, but no such field in the Verse source (removed or renamed?)")
            continue
        if not decl.field.editable:
            continue
        values = [v.value for v in setting.values]
        shown = _shown_values(setting)
        source_at = "%s:%d" % (decl.field.file.name, decl.field.line)
        try:
            default = decl.default()
        except NotALiteral:
            default = None
        if not setting.readable:
            if is_debug:
                failures += 1
                report.add(FAIL, "%s %s" % (check, setting.path),
                           "saved, but its value could not be read%s (%s)" % (shown, source_at))
            continue
        if default is None:
            if is_debug:
                report.add(WARN, "%s %s" % (check, setting.path),
                           "saved%s; its Verse default %s is not a plain value to compare with (%s)"
                           % (shown, decl.default_text or "(none)", source_at))
            else:
                other_changes.append("%s%s" % (setting.path, shown))
            continue
        if all(same_value(v, default) for v in values):
            if is_debug:
                report.add(PASS, "%s %s" % (check, setting.path),
                           "saved%s, which is its Verse default" % shown)
            continue
        if is_debug:
            failures += 1
            report.add(FAIL, "%s %s" % (check, setting.path),
                       "saved%s, Verse default %s (%s)" % (shown, show(default), source_at))
        else:
            other_changes.append("%s%s" % (setting.path, shown))

    head = "%s, saved %s (%s)" % (device.device_class, device.saved_at, where)
    if not debug_declared:
        report.add(PASS, check, "%s: no debug options declared" % head)
    elif failures == 0:
        names = sorted({d.path for d in debug_declared})
        listed = ", ".join(names[:MAX_LISTED]) + (", ..." if len(names) > MAX_LISTED else "")
        report.add(PASS, check, "%s: %d debug option%s (%s), none saved away from its Verse default"
                   % (head, len(names), "" if len(names) == 1 else "s", listed))
    else:
        report.add(INFO, check, "%s: %d of %d debug options saved away from their Verse defaults"
                   % (head, failures, len({d.path for d in debug_declared})))
    if other_changes:
        listed = other_changes if verbose else other_changes[:MAX_LISTED]
        report.add(INFO, check, "%d other setting%s saved away from the Verse default: %s%s" % (
            len(other_changes), "" if len(other_changes) == 1 else "s", ", ".join(listed),
            "" if len(listed) == len(other_changes) else ", ... (--verbose lists all)"))


def _shown_values(setting) -> str:
    """ " = true", or each copy's value when the device object and the override list disagree."""
    readable = [v for v in setting.values if v.value is not UNREADABLE]
    if not readable:
        return ""
    texts = {show(v.value) for v in readable}
    if len(texts) == 1 and len(readable) == len(setting.values):
        return " = " + texts.pop()
    return ": " + ", ".join("%s %s" % (v.where, "unreadable" if v.value is UNREADABLE else show(v.value))
                            for v in setting.values)


def _requirements(report, devices, sources, config) -> None:
    """[devices.require]: values a setting must hold in the saved level, whatever its Verse default."""
    for req in config.device_require:
        matched = 0
        for device in devices:
            decl = resolve(sources, device.device_class, req.key) if device.device_class in sources.classes else None
            setting = device.settings.get(req.key)
            if decl is None and setting is None:
                continue
            matched += 1
            check = "device %s %s" % (device.name, req.key)
            note = " (%s)" % req.note if req.note else ""
            if setting is not None:
                if not setting.readable:
                    report.add(FAIL, check, "saved, but its value could not be read; required: %s" % req.describe())
                    continue
                bad = [v.value for v in setting.values if not req.accepts(v.value)]
                if bad:
                    report.add(req.severity, check, "saved%s, %s%s" % (_shown_values(setting), req.describe(), note))
                else:
                    report.add(PASS, check, "saved%s" % _shown_values(setting))
                continue
            try:
                default = decl.default()
            except NotALiteral:
                report.add(WARN, check, "not saved, and its Verse default %s cannot be compared; required: %s"
                           % (decl.default_text, req.describe()))
                continue
            if req.accepts(default):
                report.add(PASS, check, "not saved, so the Verse default %s" % show(default))
            else:
                report.add(req.severity, check, "not saved, so the Verse default %s (%s:%d), %s%s" % (
                    show(default), decl.field.file.name, decl.field.line, req.describe(), note))
        if matched == 0 and not any(d.problems and not d.device_class for d in devices):
            report.add(WARN, "device setting %s" % req.key,
                       "required by preflight.toml, but no saved device has a setting by that name")
