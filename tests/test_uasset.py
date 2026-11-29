import pytest

from package_builder import PackageBuilder, Prop, verse, verse_device_actor
from uefn_agent_kit.preflight.actors import UNREADABLE, read_actor_file
from uefn_agent_kit.preflight.uasset import ObjectRef, Package, PackageError, Undecodable, decode, plain_name

PLUGIN = "11111111-2222-4333-8444-555555555555"
VERSE_PKG = {"/%s/_Verse" % PLUGIN}


def test_reads_names_imports_exports_and_tags():
    b = PackageBuilder("/Game/Test")
    pkg_import = b.add_import("/Script/CoreUObject", "Package", 0, "/Script/Engine")
    cls = b.add_import("/Script/CoreUObject", "Class", pkg_import, "Actor")
    first = b.add_export(cls, 0, "Thing")
    b.set_props(first, [
        Prop.bool("On", True), Prop.bool("Off", False), Prop.int("Count", -3), Prop.int64("Big", 1 << 40),
        Prop.double("Ratio", 0.25), Prop.float("Half", 0.5), Prop.str("Label", "Hello"),
        Prop.str("Wide", "café ☃"), Prop.object("Self", first), Prop.ints("List", [1, 2, 3]),
    ])
    package = Package(b.build())
    assert package.package_name == "/Game/Test"
    assert package.exports[0].name == "Thing" and package.exports[0].class_name == "Actor"
    assert package.top_package(cls) == "/Script/Engine"
    values = {t.name: decode(t, package.read_name) for t in package.properties(package.exports[0])}
    assert values == {"On": True, "Off": False, "Count": -3, "Big": 1 << 40, "Ratio": 0.25, "Half": 0.5,
                      "Label": "Hello", "Wide": "café ☃", "Self": ObjectRef(first), "List": [1, 2, 3]}


def test_struct_values_are_not_decoded():
    b = PackageBuilder("/Game/Test")
    e = b.add_export(0, 0, "Thing", [Prop.struct_blob("Where", "Vector", b"\x00" * 24)])
    package = Package(b.build())
    (tag,) = package.properties(package.export(e))
    with pytest.raises(Undecodable):
        decode(tag, package.read_name)


@pytest.mark.parametrize("data", [b"", b"not a package at all", b"\xc1\x83\x2a\x9e" + b"\x00" * 8])
def test_rejects_non_packages(data):
    with pytest.raises(PackageError):
        Package(data)


def test_truncated_package_is_an_error():
    data = verse_device_actor(PLUGIN, "my_device", "Dev")
    with pytest.raises(PackageError):
        Package(data[: len(data) // 2])


def test_plain_name_strips_verse_mangling():
    assert plain_name("__verse_0x8A22F0B1_Debug") == "Debug"
    assert plain_name("ActorLabel") == "ActorLabel"


def test_actor_file_settings_nested_and_override_list(tmp_path):
    path = tmp_path / "actor.uasset"
    path.write_bytes(verse_device_actor(
        PLUGIN, "my_device", "Game Device", module="MyModule",
        device_props=[Prop.int64(verse("DebugScreen"), 2), Prop.bool(verse("Ready"), True)],
        override_props=[Prop.int64(verse("DebugScreen"), 2), Prop.bool(verse("DebugLog"), True)],
        nested=[("Debug", "debug_config", [Prop.bool(verse("SkipIntro"), True)])]))
    (device,) = read_actor_file(path, VERSE_PKG)
    assert device.problems == []
    assert device.device_class == "my_device"  # the module prefix ("MyModule-") is dropped
    assert device.label == "Game Device"
    assert device.actor_path == "/%s/MyIsland.MyIsland:PersistentLevel.VerseDevice_C_UAID_TEST_0001" % PLUGIN
    settings = device.settings
    assert [(v.where, v.value) for v in settings["DebugScreen"].values] == [("device", 2), ("override list", 2)]
    assert [(v.where, v.value) for v in settings["DebugLog"].values] == [("override list", True)]
    nested = settings["Debug.SkipIntro"]
    assert nested.owner_class == "debug_config" and nested.classes == ("debug_config",)
    assert nested.values[0].value is True


def test_files_without_the_project_verse_package_are_skipped(tmp_path):
    path = tmp_path / "actor.uasset"
    path.write_bytes(verse_device_actor("99999999-0000-4000-8000-000000000000", "other_device", "Other"))
    assert read_actor_file(path, VERSE_PKG) == []


def test_unreadable_values_and_files(tmp_path):
    path = tmp_path / "actor.uasset"
    path.write_bytes(verse_device_actor(PLUGIN, "my_device", "Dev", device_props=[
        Prop.struct_blob(verse("DebugColor"), "LinearColor", b"\x00" * 16)]))
    (device,) = read_actor_file(path, VERSE_PKG)
    assert device.settings["DebugColor"].values[0].value is UNREADABLE

    broken = tmp_path / "broken.uasset"
    data = path.read_bytes()
    broken.write_bytes(data[: len(data) - 40])
    (device,) = read_actor_file(broken, VERSE_PKG)
    assert device.problems and not device.device_class
