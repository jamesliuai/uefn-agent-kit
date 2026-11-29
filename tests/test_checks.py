"""End-to-end runs of uefn-preflight on copies of the sample island."""
import codecs
import json

import pytest

from package_builder import Prop, png, verse
from uefn_agent_kit.preflight.cli import main


def run(island, *extra, capsys):
    code = main([str(island.root), "--json", *extra])
    out = capsys.readouterr().out
    return code, (json.loads(out) if out.strip().startswith("{") else out)


def rows(result, status=None, check=None, prefix=None):
    """Rows with this status and this exact check name (or check names starting with prefix)."""
    return [r for r in result["rows"]
            if (status is None or r["status"] == status) and (check is None or r["check"] == check)
            and (prefix is None or r["check"].startswith(prefix))]


def test_clean_island_passes(island, capsys):
    island.actor()
    island.listing()
    code, result = run(island, capsys=capsys)
    assert code == 0, rows(result, "FAIL")
    assert result["result"] == "PASS"
    (device,) = rows(result, "PASS", "device SampleDevice")
    assert "7 debug options" in device["detail"] and "none saved away" in device["detail"]
    assert rows(result, "PASS", "devices sample_device")
    assert rows(result, "PASS", "device SampleDevice SeatCount")  # 6 by the <override> default
    assert rows(result, "PASS", "listing landscape thumbnails") and rows(result, "PASS", "listing island name logos")


def test_saved_debug_option_fails(island, capsys):
    island.listing()
    island.actor(device_props=[Prop.int64(verse("DebugScreen"), 2), Prop.double(verse("DebugSpeed"), 1.0)])
    code, result = run(island, capsys=capsys)
    assert code == 1
    (fail,) = rows(result, "FAIL", "device SampleDevice DebugScreen")
    assert "saved = 2, Verse default 0 (sample_device.verse:45)" in fail["detail"]
    (same,) = rows(result, "PASS", "device SampleDevice DebugSpeed")
    assert "which is its Verse default" in same["detail"]


def test_nested_debug_options_fail(island, capsys):
    island.listing()
    island.actor(nested=[("Debug", "sample_debug_config", [Prop.bool(verse("RunTests"), True)]),
                         ("Rules", "sample_rules", [Prop.bool(verse("DebugSkipIntro"), True)])])
    code, result = run(island, capsys=capsys)
    assert code == 1
    assert {r["check"] for r in rows(result, "FAIL")} == {"device SampleDevice Debug.RunTests",
                                                         "device SampleDevice Rules.DebugSkipIntro"}


def test_debug_option_only_in_the_override_list_fails(island, capsys):
    island.listing()
    island.actor(override_props=[Prop.bool(verse("DebugAutoPlay"), True)])
    code, result = run(island, capsys=capsys)
    assert code == 1
    (fail,) = rows(result, "FAIL", "device SampleDevice DebugAutoPlay")
    assert "true" in fail["detail"]


def test_archetype_overrides_are_the_defaults(island, capsys):
    island.listing()
    # Rules is declared as sample_rules{Rounds := 7}: a saved 7 is no change, a saved 5 (the class default) is one.
    island.actor(nested=[("Rules", "sample_rules", [Prop.int64(verse("Rounds"), 5)])])
    code, result = run(island, capsys=capsys)
    assert code == 0
    (info,) = rows(result, "INFO", "device SampleDevice")
    assert "Rules.Rounds = 5" in info["detail"]


def test_required_setting_and_device_count(island, capsys):
    island.listing()
    island.actor(device_props=[Prop.int64(verse("SeatCount"), 8)])
    island.actor(name="SECOND", label="SampleDevice2")
    code, result = run(island, capsys=capsys)
    assert code == 1
    (fail,) = rows(result, "FAIL", "device SampleDevice SeatCount")
    assert "must be 6 (one per seat)" in fail["detail"]
    (warn,) = rows(result, "WARN", "devices sample_device")
    assert "2 placed" in warn["detail"]


def test_unreadable_actor_fails(island, capsys):
    island.listing()
    path = island.actor()
    data = path.read_bytes()
    path.write_bytes(data[: len(data) - 30])
    code, result = run(island, capsys=capsys)
    assert code == 1
    assert rows(result, "FAIL", "device DEVICE")


def test_actors_option_checks_a_backup(island, tmp_path, capsys):
    island.listing()
    island.actor()
    backup = island.actor(name="BACKUP", device_props=[Prop.bool(verse("DebugAutoPlay"), True)])
    elsewhere = tmp_path / "backup.uasset"
    backup.rename(elsewhere)
    code, result = run(island, capsys=capsys)
    assert code == 0
    code, result = run(island, "--actors", str(elsewhere), capsys=capsys)
    assert code == 1 and rows(result, "FAIL", "device SampleDevice DebugAutoPlay")


def test_project_settings(island, capsys):
    island.listing()
    island.actor()
    island.edit("SampleIsland.uefnproject", '"maxPlayers": 8', '"maxPlayers": 2')
    island.edit("SampleIsland.uefnproject", '"splitscreenDisabled": true', '"splitscreenDisabled": false')
    code, result = run(island, capsys=capsys)
    assert code == 1
    assert {r["check"] for r in rows(result, "FAIL")} == {"project max_players", "project split_screen"}
    (warn,) = rows(result, "WARN", "project max_party_size")
    assert "a full party cannot join" in warn["detail"]


def test_without_config_values_are_reported(island, capsys):
    island.actor()
    (island.root / "preflight.toml").unlink()
    code, result = run(island, capsys=capsys)
    assert code == 0
    (players,) = rows(result, "INFO", "project max_players")
    assert players["detail"] == "8"
    assert rows(result, "INFO", "listing images")


def test_verse_text(island, capsys):
    island.listing()
    island.actor()
    word = codecs.decode("fuvg", "rot13")
    island.write("Content/extra.verse", 'extra := class:\n    Line():string = "Oh %s, the battle pass"\n' % word)
    code, result = run(island, capsys=capsys)
    assert code == 1
    (banned,) = rows(result, "FAIL", "verse banned words")
    assert "s**t (extra.verse:2)" in banned["detail"] and word not in banned["detail"]
    (rewards,) = rows(result, "WARN", "verse reward words")
    assert '"coin*" x1 (sample_ui.verse:5)' in rewards["detail"] and '"battle pass*"' in rewards["detail"]
    (markers,) = rows(result, "WARN", "verse debug markers")
    assert '"TODO" x1 (sample_ui.verse:6)' in markers["detail"]


def test_banned_severity_and_allow(island, capsys):
    island.listing()
    island.actor()
    word = codecs.decode("fuvg", "rot13")
    island.write("Content/extra.verse", 'extra := class:\n    Line():string = "Oh %s"\n' % word)
    with open(island.root / "preflight.toml", "a", encoding="utf-8") as f:
        f.write('\n[text]\nbanned_severity = "warn"\n')
    code, result = run(island, capsys=capsys)
    assert code == 0 and rows(result, "WARN", "verse banned words")
    with open(island.root / "preflight.toml", "a", encoding="utf-8") as f:
        f.write('extra_allow = ["oh %s"]\n' % word)
    code, result = run(island, capsys=capsys)
    assert rows(result, "PASS", "verse banned words")


def test_verse_defaults(island, capsys):
    island.listing()
    island.actor()
    island.edit("Content/sample_device.verse", "DebugBanner:logic = false", "DebugBanner:logic = true")
    island.edit("Content/sample_device.verse", "SampleTrace:logic = false", "SampleTrace:logic = true")
    code, result = run(island, capsys=capsys)
    assert code == 1
    (fail,) = rows(result, "FAIL", "verse SampleTrace")
    assert "must be false" in fail["detail"]
    assert rows(result, "WARN", "verse DebugBanner")


@pytest.mark.parametrize("kwargs, status, check, text", [
    ({"logo": False}, "FAIL", "listing island name logos", "0 of 1"),
    ({"logo_alpha": False}, "FAIL", "listing logo.png", "transparency"),
    ({"landscape": ("only",)}, "FAIL", "listing landscape thumbnails", "1 of 2"),
    ({"portrait": ("a", "b", "c")}, "WARN", "listing portrait thumbnails", "3 found, 2 expected"),
    ({"extra": [("icon.png", png(512, 512))]}, "WARN", "listing images", "icon.png (512x512)"),
])
def test_listing_images(island, capsys, kwargs, status, check, text):
    island.actor()
    island.listing(**kwargs)
    code, result = run(island, capsys=capsys)
    found = rows(result, status, check)
    assert found and text in found[0]["detail"], result["rows"]


def test_listing_formats_and_size_limit(island, capsys):
    island.actor()
    folder = island.listing()
    (folder / "art.jpg").write_bytes((folder / "art.png").read_bytes())  # the same image twice
    with open(island.root / "preflight.toml", "a", encoding="utf-8") as f:
        f.write("max_mb = 0.00001\n")  # appended to [listing]: about 10 bytes, smaller than any test image
    code, result = run(island, capsys=capsys)
    assert rows(result, "PASS", "listing landscape thumbnails")
    assert rows(result, "INFO", "listing landscape thumbnails")  # counted once, two formats
    assert rows(result, "FAIL", "listing art.png") and code == 1


def test_listing_text(island, capsys):
    island.actor()
    island.listing()
    island.write("LISTING.md", "# Sample Island\nPlay with friends and earn coins!\n")
    with open(island.root / "preflight.toml", "a", encoding="utf-8") as f:
        f.write('text = ["LISTING.md"]\n')
    code, result = run(island, capsys=capsys)
    assert code == 1
    (fail,) = rows(result, "FAIL", "listing text LISTING.md")
    assert '"coins" (line 2)' in fail["detail"]


def test_bad_config_and_bad_project_exit_2(island, tmp_path, capsys):
    island.write("preflight.toml", "[devices]\nnot_a_key = 1\n")
    assert main([str(island.root)]) == 2
    assert "unknown key" in capsys.readouterr().err
    assert main([str(tmp_path / "nowhere")]) == 2
    assert main([str(island.root), "--config", str(tmp_path / "missing.toml")]) == 2


def test_table_output(island, capsys):
    island.actor(device_props=[Prop.int64(verse("DebugScreen"), 2)])
    code = main([str(island.root)])
    out = capsys.readouterr().out
    assert code == 1
    assert "STATUS  CHECK" in out and "RESULT: FAIL" in out and "Sample Island" in out


def test_listing_text_sections(island, capsys):
    island.actor()
    island.listing()
    island.write("LISTING.md", "# Draft\n## Title\nSample Island\n## Description (2 lines)\nRace friends.\n"
                               "### Short form\nRace!\n## Notes\nNever mention coins or XP.\n")
    with open(island.root / "preflight.toml", "a", encoding="utf-8") as f:
        f.write('text = ["LISTING.md#Title", "LISTING.md#description"]\n')
    code, result = run(island, capsys=capsys)
    assert code == 0, rows(result, "FAIL")
    assert rows(result, "PASS", "listing text LISTING.md#Title")
    assert rows(result, "PASS", "listing text LISTING.md#description")
    island.edit("preflight.toml", '"LISTING.md#description"', '"LISTING.md#Notes", "LISTING.md#Missing"')
    code, result = run(island, capsys=capsys)
    (notes,) = rows(result, "FAIL", "listing text LISTING.md#Notes")
    assert '"coins" (line 9)' in notes["detail"] and '"XP" (line 9)' in notes["detail"]
    assert rows(result, "FAIL", "listing text LISTING.md#Missing")
