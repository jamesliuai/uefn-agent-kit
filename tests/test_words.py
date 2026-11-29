import codecs

import pytest

from uefn_agent_kit.preflight.words import (DEFAULT_ALLOW, DEFAULT_BANNED, DEFAULT_DEBUG_MARKERS, DEFAULT_REWARDS,
                                            WordList, WordListError, decode_entry, mask)


def found(entries, text, allow=()):
    return [h.text for h in WordList(entries, allow).find(text)]


def test_whole_words_prefixes_and_suffixes():
    assert found(["xp"], "Win +20 XP now, xpath no") == ["XP"]
    assert found(["coin*"], "coins, Coinage, bitcoin") == ["coins", "Coinage"]
    assert found(["*coin"], "bitcoin and coins") == ["bitcoin"]
    assert found(["*oin*"], "bitcoins") == ["bitcoins"]


def test_digits_and_punctuation_are_boundaries():
    assert found(["xp"], "+20XP") == ["XP"]
    assert found(["moby dick"], "item 3Moby Dick;") == ["Moby Dick"]
    assert found(["zap*"], "zap!-style, ZAP, kazap") == ["zap", "ZAP"]


def test_phrases_match_spaces_hyphens_and_underscores():
    assert found(["v-buck*"], "V-Bucks, vbucks, v bucks, V_BUCKS") == ["V-Bucks", "vbucks", "v bucks", "V_BUCKS"]
    assert found(["battle pass*"], "the battlepass and Battle-Pass") == ["battlepass", "Battle-Pass"]


def test_case_and_regex_entries():
    assert found(["case:TODO"], "TODO fix, Aoi Todo") == ["TODO"]
    assert found(["re:\\b[0-9]{4}-[0-9]{4}\\b"], "code 1234-5678 here") == ["1234-5678"]
    with pytest.raises(WordListError):
        WordList(["re:("])
    with pytest.raises(WordListError):
        WordList(["*"])


def test_rot13_entries_are_decoded():
    assert decode_entry("rot13:uryyb") == "hello"
    assert decode_entry("case:rot13:GBQB") == "TODO"
    assert found(["rot13:uryyb*"], "Hellos there") == ["Hellos"]


def test_allow_entries_cover_phrases():
    word = codecs.decode("qvpx", "rot13")
    text = "Moby %s and Philip K. %s, but %s alone" % (word.title(), word.title(), word)
    hits = found(["rot13:qvpx"], text, DEFAULT_ALLOW)
    assert hits == [word]


def test_hit_entry_and_shortened_display():
    (hit,) = WordList(["bast*"]).find("bastionqzxwvplmrtkqzxwvplmrtk")
    assert hit.entry == "bast*"
    assert hit.shown(masked=False) == "bastion..."
    assert mask("hello") == "h***o" and mask("ab") == "a*" and mask("x-y-z") == "x-*-z"


def test_default_lists_compile_and_hold_no_plain_profanity():
    for entries in (DEFAULT_BANNED, DEFAULT_REWARDS, DEFAULT_DEBUG_MARKERS, DEFAULT_ALLOW):
        WordList(entries)
    assert all(e.startswith("rot13:") for e in DEFAULT_BANNED)


def test_large_text_is_scanned_quickly():
    import time
    text = ("lorem ipsum dolor sit amet consectetur " * 30000) + " battlepass"
    start = time.perf_counter()
    hits = WordList(DEFAULT_BANNED + DEFAULT_REWARDS).find(text)
    assert [h.text for h in hits] == ["battlepass"]
    assert time.perf_counter() - start < 5.0
