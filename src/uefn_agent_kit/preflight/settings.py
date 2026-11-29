"""What the Verse source says about a device's settings: which are debug options, and their defaults."""
from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass

from .verse import Field, NotALiteral, VerseSources, literal_value

MAX_DEPTH = 8


class DebugNames:
    """Name patterns ("debug*") that mark a setting as a debug option, matched without regard to case against
    each part of the setting's path and against the nested classes it lives in."""

    def __init__(self, patterns):
        self.patterns = list(patterns)
        self._res = [re.compile(fnmatch.translate(p), re.IGNORECASE) for p in self.patterns]

    def matches(self, name: str) -> bool:
        return any(r.match(name) for r in self._res)

    def is_debug(self, path: str, classes=()) -> bool:
        parts = [re.sub(r"\[\d+\]$", "", p) for p in path.split(".")]
        return any(self.matches(p) for p in parts) or any(self.matches(c) for c in classes)


@dataclass
class Declared:
    """An editable setting as the Verse source declares it."""
    path: str  # "Debug.SkipIntro"
    field: Field
    owner_class: str  # the class that declares the field
    classes: tuple  # the nested classes along the path
    default_text: str | None  # the effective default: an archetype override, else the field's own default

    def default(self):
        """The default as a Python value; raises NotALiteral when it is not a plain literal."""
        return literal_value(self.field.type, self.default_text)


def is_device_class(sources: VerseSources, name: str) -> bool:
    return "creative_device" in sources.ancestors(name)


def element_class(field: Field) -> str | None:
    """The class of a field holding a nested object, or an array of them ([]my_config)."""
    if field.type_name:
        return field.type_name
    m = re.fullmatch(r"\s*\[\]\s*([A-Za-z_]\w*)\s*", field.type or "")
    return m.group(1) if m else None


def declared_settings(sources: VerseSources, class_name: str) -> list:
    """Every editable setting of a class, nested config classes expanded (Debug.SkipIntro)."""
    out = []
    _declared(sources, class_name, "", (), {}, out, 0)
    return out


def _declared(sources, class_name, prefix, classes, overrides, out, depth) -> None:
    for fld in sources.all_fields(class_name).values():
        if not fld.editable:
            continue
        path = prefix + fld.name
        nested = element_class(fld)
        if (nested and nested in sources.classes and nested != class_name and nested not in classes
                and not is_device_class(sources, nested) and fld.type_name and depth < MAX_DEPTH):
            _declared(sources, nested, path + ".", classes + (nested,), fld.overrides, out, depth + 1)
            continue
        out.append(Declared(path, fld, class_name, classes, overrides.get(fld.name, fld.value)))


def resolve(sources: VerseSources, device_class: str, path: str, owner_class: str | None = None) -> Declared | None:
    """The declaration behind a saved setting's path, with the effective default it is saved against."""
    parts = path.split(".")
    cls, classes, overrides = device_class, (), {}
    for k, part in enumerate(parts):
        name = re.sub(r"\[\d+\]$", "", part)
        last = k == len(parts) - 1
        lookup_class = owner_class if (last and owner_class) else cls
        fld = sources.lookup_field(lookup_class, name)
        if fld is None:
            return None
        if last:
            # Archetype overrides apply to a nested object held directly (not to the elements of an array).
            text = overrides.get(name, fld.value)
            return Declared(path, fld, lookup_class, classes, text)
        nested = element_class(fld)
        if not nested:
            return None
        overrides = fld.overrides if not part.endswith("]") else {}
        classes = classes + (nested,)
        cls = nested
    return None


__all__ = ["DebugNames", "Declared", "declared_settings", "resolve", "is_device_class", "NotALiteral"]
