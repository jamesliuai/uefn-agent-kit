"""Builds small synthetic UEFN editor packages (.uasset) for the tests.

The layout is the one UEFN writes for an external actor (UE5 object version 1018, property tags with complete
type names): summary, name map, imports, export table, then each export's tagged properties. Only the fields the
reader looks at carry meaning; the rest are zeros. No real game data is involved.
"""
from __future__ import annotations

import struct

TAG = 0x9E2A83C1
UE4, UE5 = 522, 1018
BOOL_TRUE = 0x10


def fstring(text: str) -> bytes:
    if text == "":
        return struct.pack("<i", 0)
    try:
        data = text.encode("latin-1") + b"\x00"
        return struct.pack("<i", len(data)) + data
    except UnicodeEncodeError:
        data = text.encode("utf-16-le") + b"\x00\x00"
        return struct.pack("<i", -(len(data) // 2)) + data


class Prop:
    """One tagged property: a name, a type tree [(type name, child count), ...] in pre-order, and its value."""

    def __init__(self, name, types, value=b"", flags=0):
        self.name, self.types, self.value, self.flags = name, types, value, flags

    @staticmethod
    def bool(name, value):
        return Prop(name, [("BoolProperty", 0)], b"", BOOL_TRUE if value else 0)

    @staticmethod
    def int(name, value):
        return Prop(name, [("IntProperty", 0)], struct.pack("<i", value))

    @staticmethod
    def int64(name, value):
        return Prop(name, [("Int64Property", 0)], struct.pack("<q", value))

    @staticmethod
    def double(name, value):
        return Prop(name, [("DoubleProperty", 0)], struct.pack("<d", value))

    @staticmethod
    def float(name, value):
        return Prop(name, [("FloatProperty", 0)], struct.pack("<f", value))

    @staticmethod
    def str(name, value):
        return Prop(name, [("StrProperty", 0)], fstring(value))

    @staticmethod
    def object(name, index):
        return Prop(name, [("ObjectProperty", 0)], struct.pack("<i", index))

    @staticmethod
    def objects(name, indexes):
        return Prop(name, [("ArrayProperty", 1), ("ObjectProperty", 0)],
                    struct.pack("<i", len(indexes)) + b"".join(struct.pack("<i", i) for i in indexes))

    @staticmethod
    def ints(name, values):
        return Prop(name, [("ArrayProperty", 1), ("Int64Property", 0)],
                    struct.pack("<i", len(values)) + b"".join(struct.pack("<q", v) for v in values))

    @staticmethod
    def struct_blob(name, struct_name, blob):
        return Prop(name, [("StructProperty", 1), (struct_name, 0)], blob)


def verse(name: str, hash_text: str = "0x1234ABCD") -> str:
    """A field name as Verse compiles it."""
    return "__verse_%s_%s" % (hash_text, name)


class PackageBuilder:
    def __init__(self, package_name: str):
        self.package_name = package_name
        self.names = ["None"]
        self.imports = []  # (class_package, class_name, outer, name)
        self.exports = []  # [class_index, outer, name, props or raw bytes]

    def _name_index(self, text: str) -> int:
        if text not in self.names:
            self.names.append(text)
        return self.names.index(text)

    def fname(self, text: str) -> bytes:
        return struct.pack("<ii", self._name_index(text), 0)

    def add_import(self, class_package: str, class_name: str, outer: int, name: str) -> int:
        self.imports.append((class_package, class_name, outer, name))
        return -len(self.imports)

    def add_export(self, class_index: int, outer: int, name: str, props=None) -> int:
        self.exports.append([class_index, outer, name, props or []])
        return len(self.exports)

    def set_props(self, index: int, props) -> None:
        self.exports[index - 1][3] = props

    # -- serialisation ------------------------------------------------------------------------------------------

    def tagged(self, props, name_writer=None) -> bytes:
        """A tagged-property list: control byte, tags, closing None. name_writer defaults to FNames."""
        write = name_writer or self.fname
        out = [b"\x00"]
        for p in props:
            out.append(write(p.name))
            for type_name, children in p.types:
                out.append(write(type_name) + struct.pack("<i", children))
            out.append(struct.pack("<iB", len(p.value), p.flags))
            out.append(p.value)
        out.append(write("None"))
        return b"".join(out)

    def override_list(self, props) -> Prop:
        """An actor's ScriptPropertyOverrides: a byte array holding a tagged list written with string names."""
        body = self.tagged(props, fstring)
        return Prop("ScriptPropertyOverrides", [("ArrayProperty", 1), ("ByteProperty", 0)],
                    struct.pack("<i", len(body)) + body)

    def build(self) -> bytes:
        # Intern every name first: the name map is written before the tables that use it.
        for class_package, class_name, _, name in self.imports:
            for text in (class_package, class_name, name):
                self._name_index(text)
        bodies = []
        for _, _, name, props in self.exports:
            self._name_index(name)
            bodies.append(props if isinstance(props, bytes) else self.tagged(props))

        def summary(name_offset, import_offset, export_offset):
            s = [struct.pack("<Ii", TAG, -9), struct.pack("<iiii", 864, UE4, UE5, 0)]
            s.append(b"\x00" * 20 + struct.pack("<i", 0))  # saved hash, total header size
            s.append(struct.pack("<i", 0))  # custom versions
            s.append(fstring(self.package_name))
            s.append(struct.pack("<I", 0))  # package flags
            s.append(struct.pack("<ii", len(self.names), name_offset))
            s.append(struct.pack("<ii", 0, 0))  # soft object paths
            s.append(fstring(""))  # localization id
            s.append(struct.pack("<ii", 0, 0))  # gatherable text
            s.append(struct.pack("<ii", len(self.exports), export_offset))
            s.append(struct.pack("<ii", len(self.imports), import_offset))
            s.append(b"\x00" * 64)  # the rest of the summary, unread
            return b"".join(s)

        names = b"".join(fstring(n) + b"\x00" * 4 for n in self.names)
        imports = b"".join(self.fname(cp) + self.fname(cn) + struct.pack("<i", outer) + self.fname(n)
                           + b"\x00" * 8 + b"\x00" * 4 for cp, cn, outer, n in self.imports)
        export_entry = 4 * 4 + 8 + 4 + 16 + 12 + 4 + 4 + 4 + 4 + 4 + 20 + 16
        head = len(summary(0, 0, 0))
        name_offset = head
        import_offset = name_offset + len(names)
        export_offset = import_offset + len(imports)
        data_offset = export_offset + export_entry * len(self.exports)
        table, offset = [], data_offset
        for (class_index, outer, name, _), body in zip(self.exports, bodies):
            table.append(struct.pack("<iiii", class_index, 0, 0, outer) + self.fname(name) + struct.pack("<I", 0)
                         + struct.pack("<qq", len(body), offset) + b"\x00" * 12 + b"\x00" * 4 + b"\x00" * 4
                         + b"\x00" * 4 + b"\x00" * 4 + b"\x00" * 4 + b"\x00" * 20
                         + struct.pack("<qq", 0, len(body)))
            offset += len(body)
        data = summary(name_offset, import_offset, export_offset) + names + imports + b"".join(table) + b"".join(bodies)
        assert len(summary(0, 0, 0)) == head
        return data


def verse_device_actor(plugin: str, device_class: str, label: str, device_props=(), override_props=(),
                       nested=(), module: str = "", level: str = "MyIsland") -> bytes:
    """An external actor holding one placed Verse device, laid out like UEFN's.

    nested: (field name, class name, props) for nested Verse objects (an editable such as Debug:debug_config).
    """
    b = PackageBuilder("/%s/__ExternalActors__/%s/A/BC/TESTACTOR" % (plugin, level))
    verse_pkg = b.add_import("/Script/CoreUObject", "Package", 0, "/%s/_Verse" % plugin)
    level_pkg = b.add_import("/Script/CoreUObject", "Package", 0, "/%s/%s" % (plugin, level))
    persistent = b.add_import("/Script/Engine", "Level", level_pkg, "PersistentLevel")
    engine_pkg = b.add_import("/Script/CoreUObject", "Package", 0, "/CRD_VerseDevices/VerseDevice")
    actor_class = b.add_import("/Script/Engine", "BlueprintGeneratedClass", engine_pkg, "VerseDevice_C")
    prefix = module + "-" if module else ""
    device_cls = b.add_import("/Script/CoreUObject", "Class", verse_pkg, prefix + device_class)
    actor = b.add_export(actor_class, persistent, "VerseDevice_C_UAID_TEST_0001")
    device = b.add_export(device_cls, actor, prefix + device_class + "_0")
    props = list(device_props)
    for field_name, class_name, nested_props in nested:
        cls = b.add_import("/Script/CoreUObject", "Class", verse_pkg, prefix + class_name)
        child = b.add_export(cls, device, verse(field_name), list(nested_props))
        props.append(Prop.object(verse(field_name), child))
    b.set_props(device, props)
    actor_props = [Prop.str("ActorLabel", label)]
    if override_props:
        actor_props.append(b.override_list(list(override_props)))
    b.set_props(actor, actor_props)
    return b.build()


def png(width: int, height: int, alpha: bool = False, trns: bool = False) -> bytes:
    """A PNG header and one empty IDAT/IEND: enough for header readers."""
    import zlib

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    color_type = 6 if alpha else 2
    ihdr = struct.pack(">IIBBBBB", width, height, 8, color_type, 0, 0, 0)
    body = chunk(b"IHDR", ihdr)
    if trns:
        body += chunk(b"tRNS", b"\x00\x00\x00\x00\x00\x00")
    return b"\x89PNG\r\n\x1a\n" + body + chunk(b"IDAT", zlib.compress(b"")) + chunk(b"IEND", b"")


def jpeg(width: int, height: int) -> bytes:
    """A JPEG with an APP0 segment and a baseline frame header (no image data)."""
    app0 = b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    sof0 = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, height, width, 1) + b"\x01\x11\x00"
    return b"\xff\xd8" + app0 + sof0 + b"\xff\xd9"
