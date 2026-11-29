"""Reads the parts of a UEFN editor package (.uasset) that the preflight needs.

UEFN saves a level one file per actor ("One File Per Actor") under Content/__ExternalActors__, in the
uncooked editor format of UE 5.x: a package summary, a name map, import and export tables, then each
object's tagged properties. This module reads those tables and the tagged properties written by UE 5.4
and later (property tags carrying their complete type name), which is the format UEFN writes.

Nothing here writes to disk.
"""
from __future__ import annotations

import re
import struct
from dataclasses import dataclass, field

PACKAGE_TAG = 0x9E2A83C1
PKG_UNVERSIONED_PROPERTIES = 0x00002000
PKG_FILTER_EDITOR_ONLY = 0x80000000

# Object versions that change the layout of what this module reads (ObjectVersion.h).
UE4_LOAD_FOR_EDITOR_GAME = 365
UE4_SERIALIZE_TEXT_IN_PACKAGES = 459
UE4_COOKED_ASSETS_IN_EDITOR_SUPPORT = 485
UE4_NAME_HASHES_SERIALIZED = 504
UE4_PRELOAD_DEPENDENCIES_IN_COOKED_EXPORTS = 507
UE4_TEMPLATE_INDEX_IN_COOKED_EXPORTS = 508
UE4_64BIT_EXPORTMAP_SERIALSIZES = 511
UE4_ADDED_PACKAGE_SUMMARY_LOCALIZATION_ID = 516
UE4_NON_OUTER_PACKAGE_IMPORT = 520
UE5_OPTIONAL_RESOURCES = 1003
UE5_REMOVE_OBJECT_EXPORT_PACKAGE_GUID = 1005
UE5_TRACK_OBJECT_EXPORT_IS_INHERITED = 1006
UE5_ADD_SOFTOBJECTPATH_LIST = 1008
UE5_SCRIPT_SERIALIZATION_OFFSET = 1010
UE5_PROPERTY_TAG_EXTENSION = 1011
UE5_PROPERTY_TAG_COMPLETE_TYPE_NAME = 1012
UE5_PACKAGE_SAVED_HASH = 1016

# Flags byte of a property tag (UE 5.4 and later).
TAG_HAS_ARRAY_INDEX = 0x01
TAG_HAS_GUID = 0x02
TAG_HAS_EXTENSIONS = 0x04
TAG_BOOL_TRUE = 0x10

# struct formats of the number properties, by property type.
NUMBER_FORMATS = {
    "Int8Property": "b", "ByteProperty": "B", "Int16Property": "h", "UInt16Property": "H", "IntProperty": "i",
    "UInt32Property": "I", "Int64Property": "q", "UInt64Property": "Q", "FloatProperty": "f", "DoubleProperty": "d",
}

# Verse compiles field names to "__verse_0x<hash>_<Name>".
VERSE_MANGLING_RE = re.compile(r"^__verse_0x[0-9A-Fa-f]+_")


class PackageError(Exception):
    """The data is not in a form this module can read."""


class Reader:
    """Reads little-endian values from bytes, refusing to read past the end."""

    def __init__(self, data: bytes, pos: int = 0):
        self.data, self.pos = data, pos

    def take(self, count: int) -> bytes:
        if count < 0 or self.pos + count > len(self.data):
            raise PackageError("unexpected end of data at byte %d" % self.pos)
        chunk = self.data[self.pos:self.pos + count]
        self.pos += count
        return chunk

    def u8(self) -> int:
        return self.take(1)[0]

    def i32(self) -> int:
        return struct.unpack("<i", self.take(4))[0]

    def u32(self) -> int:
        return struct.unpack("<I", self.take(4))[0]

    def i64(self) -> int:
        return struct.unpack("<q", self.take(8))[0]

    def fstring(self) -> str:
        """An FString: its length (negative for UTF-16), then the characters and a closing null."""
        length = self.i32()
        if abs(length) > 1 << 20:
            raise PackageError("implausible string length %d at byte %d" % (length, self.pos - 4))
        if length == 0:
            return ""
        if length > 0:
            return self.take(length)[:-1].decode("latin-1")
        return self.take(-2 * length)[:-2].decode("utf-16-le", "replace")


@dataclass
class Import:
    class_package: str = ""
    class_name: str = ""
    outer_index: int = 0
    name: str = ""


@dataclass
class Export:
    name: str = ""
    class_index: int = 0
    outer_index: int = 0
    class_name: str = ""
    serial_size: int = 0
    serial_offset: int = 0
    script_start: int = 0
    script_end: int = 0


@dataclass
class Tag:
    """One tagged property: its name, its full type (names in pre-order), flags and raw value bytes."""
    name: str
    type_names: list
    size: int
    flags: int
    value: bytes = field(repr=False)

    @property
    def type(self) -> str:
        return self.type_names[0]


class Package:
    """An editor package's versions, name map, imports and exports."""

    def __init__(self, data: bytes):
        self.data = data
        r = Reader(data)
        if r.u32() != PACKAGE_TAG:
            raise PackageError("not an Unreal package")
        legacy = r.i32()
        if not -9 <= legacy <= -6:  # -6 to -9: late UE4 and UE5; older layouts are not handled
            raise PackageError("unsupported package format (legacy version %d)" % legacy)
        r.i32()  # the old UE3 version, still written
        self.ue4 = r.i32()
        self.ue5 = r.i32() if legacy <= -8 else 0
        r.i32()  # licensee version
        if self.ue4 == 0:
            raise PackageError("unversioned (cooked) package")
        if self.ue5 >= UE5_PACKAGE_SAVED_HASH:
            r.take(20)  # hash of the saved package
            r.i32()  # total header size
        custom_versions = r.i32()
        if not 0 <= custom_versions <= 4096:
            raise PackageError("implausible custom-version count %d" % custom_versions)
        r.take(20 * custom_versions)  # (guid, version) pairs
        if self.ue5 < UE5_PACKAGE_SAVED_HASH:
            r.i32()  # total header size
        self.package_name = r.fstring()
        flags = r.u32()
        if flags & PKG_UNVERSIONED_PROPERTIES:
            raise PackageError("cooked package (unversioned properties)")
        self.editor_only_filtered = bool(flags & PKG_FILTER_EDITOR_ONLY)
        name_count, name_offset = r.i32(), r.i32()
        if self.ue5 >= UE5_ADD_SOFTOBJECTPATH_LIST:
            r.take(8)  # soft object path count and offset
        if not self.editor_only_filtered and self.ue4 >= UE4_ADDED_PACKAGE_SUMMARY_LOCALIZATION_ID:
            r.fstring()  # localization id
        if self.ue4 >= UE4_SERIALIZE_TEXT_IN_PACKAGES:
            r.take(8)  # gatherable text count and offset
        export_count, export_offset = r.i32(), r.i32()
        import_count, import_offset = r.i32(), r.i32()
        for count, offset in ((name_count, name_offset), (export_count, export_offset),
                              (import_count, import_offset)):
            if not (0 <= count <= 1 << 20 and 0 <= offset <= len(data)):
                raise PackageError("implausible table position in the package summary")

        r = Reader(data, name_offset)
        self.names = []
        for _ in range(name_count):
            self.names.append(r.fstring())
            if self.ue4 >= UE4_NAME_HASHES_SERIALIZED:
                r.take(4)  # two name hashes

        r = Reader(data, import_offset)
        self.imports = [self._read_import(r) for _ in range(import_count)]
        r = Reader(data, export_offset)
        self.exports = [self._read_export(r) for _ in range(export_count)]
        for export in self.exports:
            export.class_name = self.object_name(export.class_index)

    # -- tables -------------------------------------------------------------------------------------------------

    def read_name(self, r: Reader) -> str:
        """An FName: an index into the name map and a number (Name_0 is stored as number 1)."""
        index, number = r.i32(), r.i32()
        if not 0 <= index < len(self.names):
            raise PackageError("name index %d out of range at byte %d" % (index, r.pos - 8))
        return self.names[index] if number == 0 else "%s_%d" % (self.names[index], number - 1)

    def _read_import(self, r: Reader) -> Import:
        imp = Import()
        imp.class_package = self.read_name(r)
        imp.class_name = self.read_name(r)
        imp.outer_index = r.i32()
        imp.name = self.read_name(r)
        if self.ue4 >= UE4_NON_OUTER_PACKAGE_IMPORT and not self.editor_only_filtered:
            r.take(8)  # package name
        if self.ue5 >= UE5_OPTIONAL_RESOURCES:
            r.take(4)  # optional import flag
        return imp

    def _read_export(self, r: Reader) -> Export:
        e = Export()
        e.class_index = r.i32()
        r.i32()  # super
        if self.ue4 >= UE4_TEMPLATE_INDEX_IN_COOKED_EXPORTS:
            r.i32()  # template
        e.outer_index = r.i32()
        e.name = self.read_name(r)
        r.u32()  # object flags
        if self.ue4 >= UE4_64BIT_EXPORTMAP_SERIALSIZES:
            e.serial_size, e.serial_offset = r.i64(), r.i64()
        else:
            e.serial_size, e.serial_offset = r.i32(), r.i32()
        r.take(12)  # forced export, not for client, not for server
        if self.ue5 < UE5_REMOVE_OBJECT_EXPORT_PACKAGE_GUID:
            r.take(16)  # package guid
        if self.ue5 >= UE5_TRACK_OBJECT_EXPORT_IS_INHERITED:
            r.take(4)  # is inherited instance
        r.take(4)  # package flags
        if self.ue4 >= UE4_LOAD_FOR_EDITOR_GAME:
            r.take(4)  # not always loaded for editor game
        if self.ue4 >= UE4_COOKED_ASSETS_IN_EDITOR_SUPPORT:
            r.take(4)  # is asset
        if self.ue5 >= UE5_OPTIONAL_RESOURCES:
            r.take(4)  # generate public hash
        if self.ue4 >= UE4_PRELOAD_DEPENDENCIES_IN_COOKED_EXPORTS:
            r.take(20)  # first dependency and four dependency counts
        e.script_start, e.script_end = 0, e.serial_size
        if self.ue5 >= UE5_SCRIPT_SERIALIZATION_OFFSET:
            e.script_start, e.script_end = r.i64(), r.i64()  # the tagged properties, relative to the object
        if not (0 < e.serial_offset and e.serial_offset + e.serial_size <= len(self.data)
                and 0 <= e.script_start <= e.script_end <= e.serial_size):
            raise PackageError("export %s lies outside the file (unexpected export table layout)" % e.name)
        return e

    def object_name(self, index: int) -> str:
        """The name of an import (negative index) or export (positive index)."""
        if index < 0 and -index <= len(self.imports):
            return self.imports[-index - 1].name
        if 0 < index <= len(self.exports):
            return self.exports[index - 1].name
        return ""

    def export(self, index: int) -> Export | None:
        return self.exports[index - 1] if 0 < index <= len(self.exports) else None

    def import_(self, index: int) -> Import | None:
        return self.imports[-index - 1] if index < 0 and -index <= len(self.imports) else None

    def top_package(self, index: int) -> str:
        """The outermost object of an import's outer chain: the package it comes from."""
        seen = set()
        imp = self.import_(index)
        while imp is not None and imp.outer_index < 0 and index not in seen:
            seen.add(index)
            index = imp.outer_index
            imp = self.import_(index)
        return imp.name if imp is not None else ""

    def class_package(self, export: Export) -> str:
        """The package an export's class comes from, e.g. "/<plugin>/_Verse" for a project's Verse class."""
        return self.top_package(export.class_index) if export.class_index < 0 else ""

    def is_inside(self, index: int, outer: int) -> bool:
        """Whether export `index` is `outer` or one of its subobjects (directly or further down)."""
        seen = set()
        while index > 0 and index not in seen:
            if index == outer:
                return True
            seen.add(index)
            e = self.export(index)
            if e is None:
                return False
            index = e.outer_index
        return False

    def properties(self, export: Export) -> list:
        """The tagged properties saved for an object."""
        start = export.serial_offset + export.script_start
        return read_tags(Reader(self.data, start), export.serial_offset + export.script_end, self.read_name, self.ue5)


def read_tags(r: Reader, end: int, read_name, ue5: int) -> list:
    """Reads a tagged-property list up to its closing "None" tag. read_name reads a property or type name: an FName
    in a package, an FString in an actor's ScriptPropertyOverrides list."""
    if ue5 < UE5_PROPERTY_TAG_COMPLETE_TYPE_NAME:
        raise PackageError("property tags older than UE 5.4 are not handled (UE5 object version %d)" % ue5)
    if ue5 >= UE5_PROPERTY_TAG_EXTENSION and r.u8() & 0x02:  # the list's serialization-control byte
        r.u8()  # its overridden-property operation
    tags = []
    while r.pos < end:
        name = read_name(r)
        if name == "None":
            return tags
        # The full type, e.g. ArrayProperty(ObjectProperty): names in pre-order, each followed by its child count.
        type_names, remaining = [], 1
        while remaining > 0:
            type_names.append(read_name(r))
            children = r.i32()
            if not 0 <= children <= 16:
                raise PackageError("unreadable type of property %s" % name)
            remaining += children - 1
        size, flags = r.i32(), r.u8()
        if flags & TAG_HAS_ARRAY_INDEX:
            r.i32()
        if flags & TAG_HAS_GUID:
            r.take(16)
        if flags & TAG_HAS_EXTENSIONS and r.u8() & 0x02:
            r.take(5)  # overridable-property operation and a flag
        if size < 0 or r.pos + size > end:
            raise PackageError("property %s runs past the end of its object" % name)
        tags.append(Tag(name, type_names, size, flags, r.take(size)))
    raise PackageError("property list without an end marker")


class Undecodable(Exception):
    """A saved value of a kind this module does not decode (structs, maps, text, ...)."""


@dataclass(frozen=True)
class ObjectRef:
    """An ObjectProperty value: a package index (positive: an export of this package)."""
    index: int


def decode(tag: Tag, read_name=None):
    """The value of a bool, number, string, name, enum, object or simple array property.

    read_name reads an FName in the tag's context (a package's name map, or FStrings in an override list); without
    it, name-valued properties cannot be decoded. Raises Undecodable for any other kind.
    """
    kind = tag.type
    if kind == "BoolProperty":
        return bool(tag.flags & TAG_BOOL_TRUE) if tag.size == 0 else any(tag.value)
    fmt = NUMBER_FORMATS.get(kind)
    if fmt and struct.calcsize("<" + fmt) == tag.size:
        return struct.unpack("<" + fmt, tag.value)[0]
    try:
        if kind == "StrProperty":
            return Reader(tag.value).fstring()
        if kind in ("NameProperty", "EnumProperty", "ByteProperty") and read_name is not None:
            return read_name(Reader(tag.value))  # an enum's value is the name of its case
        if kind == "ObjectProperty" and tag.size == 4:
            return ObjectRef(struct.unpack("<i", tag.value)[0])
        if kind == "ArrayProperty" and len(tag.type_names) > 1:
            return _decode_array(tag, read_name)
    except PackageError as e:
        raise Undecodable(str(e)) from None
    raise Undecodable("a %d-byte %s" % (tag.size, kind))


def _decode_array(tag: Tag, read_name) -> list:
    inner = tag.type_names[1]
    r = Reader(tag.value)
    count = r.i32()
    if not 0 <= count <= 1 << 20:
        raise Undecodable("implausible array length %d" % count)
    fmt = NUMBER_FORMATS.get(inner)
    if fmt:
        return [struct.unpack("<" + fmt, r.take(struct.calcsize("<" + fmt)))[0] for _ in range(count)]
    if inner == "BoolProperty":
        return [bool(r.u8()) for _ in range(count)]
    if inner == "StrProperty":
        return [r.fstring() for _ in range(count)]
    if inner == "ObjectProperty":
        return [ObjectRef(r.i32()) for _ in range(count)]
    if inner in ("NameProperty", "EnumProperty") and read_name is not None:
        return [read_name(r) for _ in range(count)]
    raise Undecodable("an array of %s" % inner)


def plain_name(name: str) -> str:
    """A Verse field's name without the compiler's __verse_0x<hash>_ prefix."""
    return VERSE_MANGLING_RE.sub("", name)


def is_verse_field(name: str) -> bool:
    return bool(VERSE_MANGLING_RE.match(name))
