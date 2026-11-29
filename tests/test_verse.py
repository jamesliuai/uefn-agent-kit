from pathlib import Path

import pytest

from conftest import FIXTURE
from uefn_agent_kit.preflight.settings import DebugNames, declared_settings, resolve
from uefn_agent_kit.preflight.verse import (EnumCase, NotALiteral, VerseSources, lex, literal_value, same_value,
                                            show)


def literals(source):
    return [text for _, text in lex(source).literals]


def test_string_literals_and_interpolation():
    assert literals('X := "plain"') == ["plain"]
    assert literals('Print("a {B} c")') == ["a ", " c"]
    assert literals('Print("x {F("inner {"deep"}")} y")') == ["x ", "inner ", "deep", "", " y"]
    assert literals(r'S := "say \"hi\" \{not code\}"') == ['say "hi" {not code}']
    assert literals("C := 'x'\nD := '\\''\nE := \"after\"") == ["after"]


def test_comments_are_not_literals():
    source = '# "no"\nA := "yes" # "no"\n<# "no" <# nested "no" #> still "no" #>\nB := "yes"\n'
    lexed = lex(source)
    assert [t for _, t in lexed.literals] == ["yes", "yes"]
    assert len(lexed.comments) == 3
    assert '"no"' not in lexed.uncommented and '"yes"' in lexed.uncommented


def test_indented_comment_runs_while_lines_are_deeper():
    source = 'X := 1\n<#>\n    "inside"\n    more\nY := "outside"\n'
    assert literals(source) == ["outside"]


def test_masked_text_keeps_offsets():
    source = 'A := "abc" # note\nB := 2\n'
    lexed = lex(source)
    assert len(lexed.masked) == len(source)
    assert lexed.masked.split("\n")[1] == "B := 2"
    assert "abc" not in lexed.masked and "note" not in lexed.masked


def test_a_broken_literal_ends_at_the_newline():
    assert literals('A := "broken\nB := "fine"') == ["broken", "fine"]


@pytest.fixture(scope="module")
def sources():
    return VerseSources.load(sorted((FIXTURE / "Content").rglob("*.verse")))


def test_classes_parents_and_fields(sources):
    device = sources.classes["sample_device"]
    assert device.parents == ["sample_base_device"]
    assert "creative_device" in sources.ancestors("sample_device")
    assert "sample_mode" not in sources.classes  # an enum, not a class
    fields = sources.all_fields("sample_device")
    assert fields["DebugAutoPlay"].editable and fields["DebugAutoPlay"].value == "false"
    assert fields["DebugSpeed"].editable  # @editable {ToolTip := ...} on the same line
    assert not fields["Score"].editable and fields["Score"].is_var
    assert fields["SeatCount"].value == "6" and fields["SeatCount"].editable  # <override> of an inherited field
    assert fields["Rules"].overrides == {"Rounds": "7"}
    assert fields["Debug"].overrides == {"LogEvents": "false"}  # the indented archetype form
    assert "Local" not in fields  # a local inside OnBegin
    assert "FakeField" not in fields and "HiddenOption" not in sources.all_fields("sample_ui")  # in comments


def test_module_constants(sources):
    assert {c.name: c.value for c in sources.constants} == {
        "SampleTrace": "false", "DebugBanner": "false", "RoundSeconds": "30.0"}


def test_declared_settings_expand_nested_classes(sources):
    debug = DebugNames(["debug*"])
    declared = {d.path: d for d in declared_settings(sources, "sample_device")}
    assert declared["Rules.Rounds"].default_text == "7"  # the archetype override, not the class default 5
    assert declared["Debug.RunTests"].owner_class == "sample_debug_config"
    flagged = sorted(p for p, d in declared.items() if debug.is_debug(p, d.classes))
    assert flagged == ["Debug.LogEvents", "Debug.RunTests", "Debug.StartingLevel", "DebugAutoPlay",
                       "DebugScreen", "DebugSpeed", "Rules.DebugSkipIntro"]


def test_resolve_saved_paths(sources):
    assert resolve(sources, "sample_device", "Rules.Rounds").default() == 7
    assert resolve(sources, "sample_device", "SeatCount").default() == 6
    assert resolve(sources, "sample_device", "Rules.Mode").default() == EnumCase("Classic")
    assert resolve(sources, "sample_device", "NoSuchSetting") is None


def test_debug_names_match_path_parts_and_classes():
    debug = DebugNames(["debug*"])
    assert debug.is_debug("DebugScreen")
    assert debug.is_debug("Debug.SkipIntro")
    assert debug.is_debug("Dev.SkipIntro", classes=("debug_config",))
    assert debug.is_debug("Items[2].DebugColor")
    assert not debug.is_debug("Rounds")


@pytest.mark.parametrize("type_text, text, value", [
    ("logic", "true", True), ("logic", "false", False), ("int", "-1", -1), ("int", "0x10", 16),
    ("float", "0.0", 0.0), ("float", "2.5e3", 2500.0), ("float", "3", 3.0), ("string", '"a \\"b\\""', 'a "b"'),
    ("my_enum", "my_enum.Fast", EnumCase("Fast")),
])
def test_literal_values(type_text, text, value):
    assert literal_value(type_text, text) == value


@pytest.mark.parametrize("type_text, text", [
    ("[]int", "array{1, 2}"), ("config", "config{}"), ("string", '"{Name}"'), ("int", "Max + 1"), ("int", None)])
def test_non_literals(type_text, text):
    with pytest.raises(NotALiteral):
        literal_value(type_text, text)


def test_same_value():
    assert same_value(True, True) and same_value(1, True) and not same_value(2, True)
    assert same_value(0.1 + 0.2, 0.3) and not same_value(0.31, 0.3)
    assert same_value(3, 3.0) and not same_value(True, 1.0)
    assert same_value("my_enum::Fast", EnumCase("Fast")) and not same_value("Slow", EnumCase("Fast"))
    assert show(True) == "true" and show(2.0) == "2.0" and show("x") == '"x"'


def test_unreadable_file_is_reported(tmp_path):
    sources = VerseSources.load([tmp_path / "missing.verse"])
    assert sources.errors and isinstance(sources.errors[0][0], Path)
