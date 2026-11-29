"""Check 2: the .uefnproject settings (matchmaking, title), against [project] in preflight.toml when it has one.

Without expectations the values are reported, so a wrong player count or party size is seen before it ships.
"""
from __future__ import annotations

from ..config import PROJECT_SETTINGS
from ..project import get_path
from ..report import FAIL, INFO, PASS, WARN
from ..words import WordList


# Reported one per row when preflight.toml sets no expectation for them; the rest share a row.
HEADLINE = ("max_players", "max_party_size", "split_screen", "join_in_progress")


def _show(value) -> str:
    if value is None:
        return "(not set)"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return '"%s"' % value
    return str(value)


def check_project_file(report, project, config) -> None:
    report.section = "project"
    if project.load_error:
        report.add(FAIL, "project file", "cannot read %s: %s" % (project.shown(project.project_file),
                                                                 project.load_error))
        return
    data = project.data
    report.add(INFO, "project file", "%s, UEFN %s" % (project.shown(project.project_file),
                                                       data.get("compatibilityVersion", "?")))
    values, others = {}, []
    for key, (path, inverted) in PROJECT_SETTINGS.items():
        value = get_path(data, path)
        if inverted and isinstance(value, bool):
            value = not value
        values[key] = value
        expectation = config.project.get(key)
        stored = "%s %s" % (".".join(path[-1:]), _show(get_path(data, path))) if inverted else None
        shown = _show(value) + (" (%s)" % stored if stored else "")
        if expectation is None:
            if key in HEADLINE:
                report.add(INFO, "project %s" % key, shown)
            elif key != "compatibility_version":
                others.append("%s %s" % (key, shown))
        elif expectation.accepts(value):
            report.add(PASS, "project %s" % key, shown)
        else:
            note = " (%s)" % expectation.note if expectation.note else ""
            report.add(expectation.severity, "project %s" % key, "%s, %s%s" % (shown, expectation.describe(), note))

    if others:
        report.add(INFO, "project matchmaking", ", ".join(others))
    players, party = values.get("max_players"), values.get("max_party_size")
    if players is None:
        report.add(FAIL, "project max_players", "dataSets.matchmaking.maxPlayers is missing from the project file")
    elif isinstance(players, int) and isinstance(party, int) and party > players:
        report.add(WARN, "project max_party_size", "%d is more than max_players %d: a full party cannot join"
                   % (party, players))

    banned = WordList(config.banned, config.allow)
    rewards = WordList(config.rewards, config.allow)
    for key in ("title", "description"):
        text = data.get(key)
        if not isinstance(text, str) or not text.strip():
            if key == "title":
                report.add(WARN, "project title", "empty")
            else:
                report.add(INFO, "project description", "empty (the store description is written in the "
                           "Creator Portal)")
            continue
        bad = banned.find(text)
        reward = rewards.find(text)
        if bad:
            report.add(config.banned_severity, "project %s" % key, "contains %s" % ", ".join(
                sorted({h.shown() for h in bad})))
        elif reward:
            report.add(WARN, "project %s" % key, '"%s" mentions %s (Developer Rules 1.13)' % (
                text if key == "title" else text[:60], ", ".join(sorted({'"%s"' % h.text for h in reward}))))
        else:
            report.add(PASS if key == "title" else INFO, "project %s" % key,
                       '"%s"' % text if key == "title" else "%d characters" % len(text))
