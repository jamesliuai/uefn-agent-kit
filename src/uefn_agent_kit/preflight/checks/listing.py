"""Check 4: the listing images (and, optionally, listing text) kept in the project.

Since October 2026 a publish or update needs five listing images: two landscape thumbnails (1920x1080, with
and without the island's logo), two portrait thumbnails (1440x1920, the same pair) and the island name logo
(1440x608, a transparent PNG), each at most 5 MB. Listing text falls under Developer Rules 1.13: no V-Bucks,
Battle Pass, real money or rewards, and no "AFK", "XP", "coin farm" or "coin slide".
"""
from __future__ import annotations

import bisect
import re
from pathlib import Path

from ..images import ImageError, read_image_info
from ..report import FAIL, INFO, PASS, WARN
from ..words import WordList

SIZES = {
    "landscape": (1920, 1080),
    "portrait": (1440, 1920),
    "logo": (1440, 608),
}
NAMES = {"landscape": "landscape thumbnail", "portrait": "portrait thumbnail", "logo": "island name logo"}
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg"}


def check_listing(report, project, config) -> None:
    report.section = "listing"
    _images(report, project, config)
    _text(report, project, config)


def _images(report, project, config) -> None:
    if not config.listing_images:
        report.add(INFO, "listing images", "not checked: set [listing] images to the folder holding them")
        return
    folder = (project.root / config.listing_images)
    shown = project.shown(folder)
    if not folder.is_dir():
        report.add(FAIL, "listing images", "folder %s not found" % shown)
        return
    files = sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_SUFFIXES)
    others = sorted(p.name for p in folder.iterdir() if p.is_file() and p.suffix.lower() not in IMAGE_SUFFIXES)
    groups = {kind: {} for kind in SIZES}  # kind -> stem -> [ImageInfo]
    odd = []
    limit = config.listing_max_mb * 1024 * 1024
    for path in files:
        try:
            info = read_image_info(path)
        except (OSError, ImageError) as e:
            report.add(WARN, "listing %s" % path.name, "cannot read: %s" % e)
            continue
        kind = next((k for k, size in SIZES.items() if (info.width, info.height) == size), None)
        if kind is None:
            odd.append("%s (%dx%d)" % (path.name, info.width, info.height))
            continue
        groups[kind].setdefault(path.stem.lower(), []).append(info)
        if info.bytes > limit:
            report.add(FAIL, "listing %s" % path.name, "%.1f MB, over the %.0f MB limit" % (
                info.bytes / 1048576, config.listing_max_mb))
        if kind == "logo" and not (info.format == "PNG" and info.has_alpha):
            report.add(FAIL, "listing %s" % path.name, "the island name logo must be a PNG with transparency "
                       "(this is a %s%s)" % (info.format, " without an alpha channel" if info.format == "PNG" else ""))

    for kind, (w, h) in SIZES.items():
        want = config.listing_counts.get(kind, 0)
        stems = groups[kind]
        have = len(stems)
        names = ", ".join(sorted(i.path.name for infos in stems.values() for i in infos))
        label = "listing %ss" % NAMES[kind]
        if want == 0 and have == 0:
            continue
        if have < want:
            report.add(FAIL, label, "%d of %d (%dx%d) in %s%s" % (have, want, w, h, shown,
                                                                  ": " + names if names else ""))
        elif have > want:
            report.add(WARN, label, "%d found, %d expected (%dx%d): %s" % (have, want, w, h, names))
        else:
            report.add(PASS, label, "%d (%dx%d): %s" % (have, w, h, names))
        doubles = ["%s (%s)" % (infos[0].path.stem, ", ".join(sorted(i.path.suffix for i in infos)))
                   for infos in stems.values() if len(infos) > 1]
        if doubles:
            report.add(INFO, label, "the same image in more than one format, counted once: %s" % ", ".join(doubles))
    if odd:
        report.add(WARN, "listing images", "not a listing size (1920x1080, 1440x1920 or 1440x608): %s"
                   % ", ".join(odd))
    if others:
        report.add(INFO, "listing images", "%d other file%s in the folder ignored" % (
            len(others), "" if len(others) == 1 else "s"))


def section(text: str, heading: str) -> tuple | None:
    """(start, end) of a Markdown section: from the heading that starts with `heading` (case does not matter) to
    the next heading of the same or a higher level."""
    want = heading.strip().lower()
    pos, start, level = 0, None, 0
    for line in text.splitlines(keepends=True):
        m = re.match(r"(#{1,6})\s+(.*)", line)
        if m:
            if start is not None and len(m.group(1)) <= level:
                return start, pos
            if start is None and m.group(2).strip().lower().startswith(want):
                start, level = pos + len(line), len(m.group(1))
        pos += len(line)
    return (start, len(text)) if start is not None else None


def _text(report, project, config) -> None:
    if not config.listing_text:
        return
    banned = WordList(config.banned, config.allow)
    rewards = WordList(config.rewards, config.allow)
    for name in config.listing_text:
        file_name, _, heading = name.partition("#")
        path = project.root / file_name
        check = "listing text %s%s" % (Path(file_name).name, "#" + heading if heading else "")
        try:
            text = path.read_text(encoding="utf-8-sig", errors="replace")
        except OSError as e:
            report.add(FAIL, check, "cannot read %s: %s" % (project.shown(path), e))
            continue
        start, end = 0, len(text)
        if heading:
            span = section(text, heading)
            if span is None:
                report.add(FAIL, check, "no heading starting with \"%s\" in %s" % (heading, project.shown(path)))
                continue
            start, end = span
        lines = [0] + [i + 1 for i, c in enumerate(text) if c == "\n"]

        def line_of(offset):
            return bisect.bisect_right(lines, start + offset)

        part = text[start:end]
        bad = banned.find(part)
        reward = rewards.find(part)
        if bad:
            report.add(config.banned_severity, check, "banned words: %s" % ", ".join(
                "%s (line %d)" % (h.shown(), line_of(h.offset)) for h in bad[:10]))
        if reward:
            report.add(FAIL, check, "Developer Rules 1.13 wording: %s" % ", ".join(
                '"%s" (line %d)' % (h.text, line_of(h.offset)) for h in reward[:10]))
        if not bad and not reward:
            report.add(PASS, check, "no banned or reward words (%d characters)" % len(part.strip()))
