"""Finds the Verse devices saved in a level and decodes their saved settings.

A placed Verse device is saved in its own actor file under Content/__ExternalActors__. Inside it:
  * the actor (class VerseDevice_C), with its label and a ScriptPropertyOverrides list: a second copy of the
    device's top-level settings that the editor re-applies when the Verse class is rebuilt;
  * the device object, whose class is the project's Verse class (saved under "/<plugin>/_Verse"),
    with the settings saved away from their defaults as tagged properties;
  * one subobject per nested Verse class instance (an editable such as Debug:debug_config), with its own
    tagged properties.
Unreal saves only values that differ from the class default (the archetype), so a saved setting is normally one
that was changed in the editor.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .uasset import (ObjectRef, Package, PackageError, Reader, Undecodable, decode, is_verse_field, plain_name,
                     read_tags)

UNREADABLE = object()  # stands for a saved value that could not be decoded
# Settings found this deep in nested Verse objects are not followed further (guards against cycles).
MAX_DEPTH = 8


def verse_class_name(name: str) -> str:
    """A Verse class's own name from its saved class name ("MyModule-my_game_device")."""
    return name.rsplit("-", 1)[-1]


@dataclass
class SavedValue:
    where: str  # "device" or "override list"
    value: object  # the decoded value, or UNREADABLE
    kind: str  # the property type, e.g. "BoolProperty"


@dataclass
class SavedSetting:
    path: str  # "Debug.SkipIntro"
    owner_class: str  # the Verse class whose field it is ("debug_config")
    field: str  # "SkipIntro"
    classes: tuple  # the nested Verse classes along the path (not the device's own class)
    values: list = field(default_factory=list)

    @property
    def readable(self) -> bool:
        return bool(self.values) and all(v.value is not UNREADABLE for v in self.values)


@dataclass
class SavedDevice:
    file: Path
    device_class: str = ""
    actor_name: str = ""
    label: str | None = None
    level_package: str | None = None
    settings: dict = field(default_factory=dict)  # path -> SavedSetting
    problems: list = field(default_factory=list)
    ue5: int = 0

    @property
    def name(self) -> str:
        return self.label or self.actor_name or self.file.stem

    @property
    def actor_path(self) -> str | None:
        """The actor's object path in the open editor: /<plugin>/<Map>.<Map>:PersistentLevel.<actor>."""
        if not self.level_package or not self.actor_name:
            return None
        level = self.level_package.rsplit("/", 1)[-1]
        return "%s.%s:PersistentLevel.%s" % (self.level_package, level, self.actor_name)

    @property
    def saved_at(self) -> str:
        try:
            return datetime.fromtimestamp(self.file.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
        except OSError:
            return "?"


def actor_files(folders) -> list:
    found = []
    for folder in folders:
        folder = Path(folder)
        if folder.is_file():
            found.append(folder)
        elif folder.is_dir():
            found.extend(sorted(folder.rglob("*.uasset")))
    return found


def read_actor_file(path: Path, verse_packages: set, is_device_class=lambda name: False) -> list:
    """The project Verse devices saved in one actor file (normally zero or one).

    verse_packages: the packages the project's Verse classes are saved under, e.g. {"/<plugin>/_Verse"}.
    is_device_class: tells whether a Verse class is a creative_device; an editable of such a class is a
    reference to another placed device, so it is not followed as a nested object.
    """
    try:
        data = Path(path).read_bytes()
    except OSError as e:
        return [SavedDevice(Path(path), problems=["cannot read the file: %s" % e])]
    if not any(p.encode() in data for p in verse_packages):
        return []
    try:
        pkg = Package(data)
    except PackageError as e:
        return [SavedDevice(Path(path), problems=["cannot read the package: %s" % e])]

    def is_project_verse(export) -> bool:
        return pkg.class_package(export) in verse_packages

    devices = []
    for index, export in enumerate(pkg.exports, 1):
        if not is_project_verse(export) or export.name.startswith("Default__"):
            continue
        outer = pkg.export(export.outer_index)
        if outer is not None and is_project_verse(outer):
            continue  # a nested object of another Verse object
        device = SavedDevice(Path(path), device_class=verse_class_name(export.class_name), ue5=pkg.ue5)
        devices.append(device)
        if outer is None:
            device.problems.append("the device object has no owning actor in this file")
        else:
            device.actor_name = outer.name
            device.level_package = _level_package(pkg, outer)
        try:
            _walk(pkg, index, device, device.device_class, "", (), is_project_verse, is_device_class, 0, set())
        except PackageError as e:
            device.problems.append("cannot read the device's saved settings: %s" % e)
        if outer is not None:
            try:
                _read_actor(pkg, outer, device)
            except PackageError as e:
                device.problems.append("cannot read the actor's saved properties: %s" % e)
    return devices


def _level_package(pkg: Package, actor) -> str | None:
    """The map package of an external actor: the outer of its PersistentLevel import."""
    level = pkg.import_(actor.outer_index)
    if level is None or level.name != "PersistentLevel":
        return None
    top = pkg.import_(level.outer_index)
    return top.name if top is not None else None


def _record(device: SavedDevice, path: str, owner: str, name: str, classes: tuple, value: SavedValue) -> None:
    setting = device.settings.get(path)
    if setting is None:
        setting = device.settings[path] = SavedSetting(path, owner, name, classes)
    setting.values.append(value)


def _walk(pkg, index, device, owner, prefix, classes, is_project_verse, is_device_class, depth, seen) -> None:
    if depth > MAX_DEPTH or index in seen:
        return
    seen = seen | {index}
    export = pkg.export(index)
    for tag in pkg.properties(export):
        if not is_verse_field(tag.name):
            continue
        name = plain_name(tag.name)
        path = prefix + name
        if tag.type == "ObjectProperty" or (tag.type == "ArrayProperty" and tag.type_names[1:2] == ["ObjectProperty"]):
            try:
                refs = decode(tag)
            except Undecodable:
                continue
            for k, ref in enumerate(refs if isinstance(refs, list) else [refs]):
                child = _nested(pkg, ref, index, is_project_verse, is_device_class)
                if child:
                    cls = verse_class_name(pkg.export(child).class_name)
                    sub = "%s[%d]." % (path, k) if isinstance(refs, list) else path + "."
                    _walk(pkg, child, device, cls, sub, classes + (cls,), is_project_verse, is_device_class,
                          depth + 1, seen)
            continue  # references to devices, props and assets are not settings this check compares
        try:
            value = decode(tag, pkg.read_name)
        except Undecodable:
            value = UNREADABLE
        _record(device, path, owner, name, classes, SavedValue("device", value, tag.type))


def _nested(pkg, ref, parent, is_project_verse, is_device_class) -> int | None:
    """The export a reference points to when it is a nested Verse object owned by `parent`."""
    if not isinstance(ref, ObjectRef) or ref.index <= 0:
        return None
    child = pkg.export(ref.index)
    if child is None or not pkg.is_inside(ref.index, parent) or ref.index == parent:
        return None
    if not is_project_verse(child) or is_device_class(verse_class_name(child.class_name)):
        return None
    return ref.index


def _read_actor(pkg: Package, actor, device: SavedDevice) -> None:
    for tag in pkg.properties(actor):
        if tag.name == "ActorLabel":
            try:
                device.label = decode(tag)
            except Undecodable:
                pass
        elif tag.name == "ScriptPropertyOverrides":
            # A byte array (count, then bytes) holding a property list written with names as strings.
            r = Reader(tag.value)
            body = r.take(r.i32())
            for entry in read_tags(Reader(body), len(body), Reader.fstring, pkg.ue5):
                if not is_verse_field(entry.name):
                    continue
                if entry.type in ("ObjectProperty", "ArrayProperty", "StructProperty", "MapProperty", "SetProperty"):
                    if entry.type != "ArrayProperty" or entry.type_names[1:2] in (["ObjectProperty"], ["StructProperty"]):
                        continue  # references and structs: the device object's copy is the one compared
                try:
                    value = decode(entry, Reader.fstring)
                except Undecodable:
                    value = UNREADABLE
                name = plain_name(entry.name)
                _record(device, name, device.device_class, name, (), SavedValue("override list", value, entry.type))
