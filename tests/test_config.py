from pathlib import Path

import pytest

from uefn_agent_kit.preflight.config import ConfigError, Expectation, load_config
from uefn_agent_kit.preflight.report import FAIL, WARN
from uefn_agent_kit.preflight.words import DEFAULT_BANNED

EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "preflight.toml"


def write(tmp_path, text):
    path = tmp_path / "preflight.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_no_file_gives_defaults(tmp_path):
    config = load_config(tmp_path / "preflight.toml")
    assert config.path is None and config.debug_names == ["debug*"] and config.banned == DEFAULT_BANNED
    with pytest.raises(ConfigError):
        load_config(tmp_path / "preflight.toml", required=True)


def test_the_example_config_loads():
    config = load_config(EXAMPLE, required=True)
    assert config.listing_images and config.project


def test_expectations(tmp_path):
    config = load_config(write(tmp_path, """
[devices.require]
SeatCount = 8
"Debug.SkipIntro" = { value = false, note = "never on a published island" }
SpawnTestProps = { value = false, severity = "warn" }
[devices.count]
my_device = 1
[project]
max_party_size = { max = 8 }
queue_privacy = { one_of = ["Public", "Private"] }
"""))
    by_key = {e.key: e for e in config.device_require}
    assert by_key["SeatCount"].accepts(8) and not by_key["SeatCount"].accepts(7)
    assert by_key["Debug.SkipIntro"].note and by_key["SpawnTestProps"].severity == WARN
    assert config.device_count[0].severity == WARN and config.device_count[0].accepts(1)
    party = config.project["max_party_size"]
    assert party.accepts(4) and not party.accepts(9) and not party.accepts(True) and party.severity == FAIL
    assert config.project["queue_privacy"].accepts("Private") and not config.project["queue_privacy"].accepts("X")


def test_word_lists_replace_or_extend(tmp_path):
    config = load_config(write(tmp_path, """
[text]
rewards = ["gems"]
extra_banned = ["badword"]
extra_allow = ["good phrase"]
banned_severity = "warn"
include_comments = true
"""))
    assert config.rewards == ["gems"]
    assert config.banned[-1] == "badword" and len(config.banned) == len(DEFAULT_BANNED) + 1
    assert config.allow[-1] == "good phrase" and config.banned_severity == WARN and config.include_comments


@pytest.mark.parametrize("text, message", [
    ("[devices]\ndebug_name = ['x']", "unknown key"),
    ("[project]\nmaxPlayers = 8", "unknown key"),
    ("[nonsense]\n", "unknown key"),
    ("[devices.require]\nX = { min = 'a' }", "must be a number"),
    ("[devices.require]\nX = { note = 'n' }", "needs value"),
    ("[devices.require]\nX = { value = 1, severity = 'loud' }", "severity"),
    ("[devices.count]\nmy_device = 1.5", "whole number"),
    ("[text]\nbanned = 'one'", "list of strings"),
    ("[text]\nextra_banned = ['re:(']", "bad regular expression"),
    ("[listing]\nlogo = -1", "whole number"),
    ("[live]\nurl = 'ftp://x'", "http"),
    ("not toml at all = = =", "cannot read"),
])
def test_bad_config_is_an_error(tmp_path, text, message):
    with pytest.raises(ConfigError, match=message):
        load_config(write(tmp_path, text))


def test_describe():
    assert Expectation("k", value=8, has_value=True).describe() == "must be 8"
    assert Expectation("k", min=1, max=4).describe() == "at least 1 and at most 4"
