"""Word lists and the matcher used on Verse string literals, project text and listing text.

A list entry is a word or phrase, matched case-insensitively at word boundaries (a boundary is anything but a
letter, so "+20XP" and "3Moby" split where the digits end):
  word      the whole word only            ("xp" matches "+20 XP", not "xpath")
  word*     any word starting with it      ("coin*" matches "coins", "coinage")
  *word     any word ending with it
  *word*    the letters anywhere in a word
Spaces, hyphens and underscores in an entry match any run of them, or none: "v-buck*" matches "vbucks",
"V-Bucks" and "v bucks". Prefixes, which can be combined:
  case:     match the case exactly ("case:TODO" matches TODO, not the name "Aoi Todo")
  rot13:    the rest is ROT13-encoded, so a project's list of banned words need not sit in plain text in its files
  re:       the rest is a regular expression, matched anywhere
"""
from __future__ import annotations

import bisect
import codecs
import re
from dataclasses import dataclass

# Common English profanity, slurs and sexual terms, ROT13-encoded so this repository does not carry them in plain
# text. Epic's content review reads a project's Verse source, and an island failed review on a plain-text
# word list (a typing filter's list of words to block). ROT13 is an encoding, not protection: it only keeps
# the words from being readable at a glance.
DEFAULT_BANNED = [
    "rot13:shpx*", "rot13:zbgureshpx*", "rot13:fuvg", "rot13:fuvgf", "rot13:fuvggl", "rot13:ohyyfuvg*",
    "rot13:ovgpu*", "rot13:phag*", "rot13:qvpx", "rot13:qvpxurnq*", "rot13:pbpx", "rot13:pbpxf",
    "rot13:chffl", "rot13:nffubyr*", "rot13:onfgneq*", "rot13:fyhg", "rot13:fyhgf", "rot13:fyhggl",
    "rot13:juber*", "rot13:jnaxre*", "rot13:gjng*", "rot13:qvyqb*", "rot13:cbea*", "rot13:encr", "rot13:encrq",
    "rot13:encvfg*", "rot13:avttre*", "rot13:avttn*", "rot13:snttbg*", "rot13:snt", "rot13:sntf",
    "rot13:ergneq", "rot13:ergneqrq", "rot13:gvgf", "rot13:obbof", "rot13:frkl", "rot13:frk", "rot13:betnfz*",
    "rot13:phz", "rot13:phzfubg*", "rot13:wvmm*", "rot13:oybjwbo*", "rot13:unaqwbo*",
]

# Well-known names that contain a banned word and are not profanity.
DEFAULT_ALLOW = [
    "moby dick", "philip k. dick", "philip k dick", "dick van dyke", "dick grayson", "dick tracy", "dick cheney",
]

# Developer Rules 1.13: no mention of V-Bucks, Battle Pass, real-world currency or rewards, and no "AFK", "XP",
# "Coin farm" or "Coin slide" in an island's name, description, thumbnail, loading text or lobby art.
DEFAULT_REWARDS = [
    "v-buck*", "battle pass*", "real money", "real-world currency", "free skin*", "free item*", "giveaway*",
    "reward*", "coin*", "xp", "afk",
]

# Text that usually means something was left in by mistake. The developer markers only count in capitals.
DEFAULT_DEBUG_MARKERS = [
    "case:TODO", "case:FIXME", "case:XXX", "case:TBD", "case:WIP", "case:HACK", "lorem ipsum", "placeholder*",
    "asdf*", "debug",
]


class WordListError(ValueError):
    pass


def _prefixes(entry: str) -> tuple:
    """(text, case_sensitive) with the rot13: and case: prefixes applied."""
    text, case = entry, False
    while True:
        if text.startswith("rot13:"):
            text = codecs.decode(text[len("rot13:"):], "rot13")
        elif text.startswith("case:"):
            text, case = text[len("case:"):], True
        else:
            return text, case


def decode_entry(entry: str) -> str:
    return _prefixes(entry)[0]


_LETTER = r"[^\W\d_]"  # any letter, accented ones included
_WORD_START = r"(?<!%s)" % _LETTER


@dataclass
class _Compiled:
    name: str  # the entry, decoded
    body: str  # the regex without its leading word-start check (all of it for "re:" entries)
    first: str | None  # the one character a match must start with, or None for any letter or digit
    raw: bool  # a "re:" entry: matched as written, anywhere
    core: int = 30  # how much of a match to show: the entry's own length (a "word*" match can run on)

    @property
    def regex(self) -> str:
        return self.body if self.raw else _WORD_START + self.body


def _compile_entry(entry: str) -> _Compiled:
    text, case = _prefixes(entry)
    compiled = _compile_text(entry, text)
    if case:
        compiled.body = "(?-i:%s)" % compiled.body
    return compiled


def _compile_text(entry: str, text: str) -> _Compiled:
    if text.startswith("re:"):
        pattern = text[3:]
        try:
            re.compile(pattern)
        except re.error as e:
            raise WordListError("bad regular expression %r: %s" % (pattern, e)) from None
        return _Compiled(text, pattern, None, True)
    text = text.strip()
    if not text or text in ("*", "**"):
        raise WordListError("empty word list entry %r" % entry)
    head = text.startswith("*")
    tail = text.endswith("*")
    core = text.strip("*")
    words = [p for p in re.split(r"[\s_-]+", core) if p]
    if not words:
        raise WordListError("word list entry %r has no letters" % entry)
    body = r"[\s_-]*".join(re.escape(p) for p in words)
    if head:
        body = _LETTER + "*" + body
    body += _LETTER + "*" if tail else "(?!%s)" % _LETTER
    first = None if head or not words[0][0].isalnum() else words[0][0].lower()
    return _Compiled(text, body, first, False, len(core))


def _combine(compiled: list):
    """One regex for many entries. Word entries share one word-start check and a first-letter test, so the
    alternatives are only tried where a word starts with a letter one of them can begin with: about twenty times
    faster than a plain alternation on megabytes of text."""
    words = [c for c in compiled if not c.raw]
    raws = [c for c in compiled if c.raw]
    parts = []
    if words:
        firsts = {c.first for c in words}
        gate = "" if None in firsts else "(?=[%s])" % "".join(re.escape(f) for f in sorted(firsts))
        parts.append(_WORD_START + gate + "(?:%s)" % "|".join("(?:%s)" % c.body for c in words))
    parts += ["(?:%s)" % c.body for c in raws]
    return re.compile("|".join(parts), re.IGNORECASE) if parts else None


def _entry_regex(entry: str) -> str:
    return _compile_entry(entry).regex


@dataclass
class Hit:
    entry: str  # the list entry that matched (decoded)
    text: str  # the matched text
    offset: int  # offset of the match in the scanned text
    core: int = 30  # the entry's own length

    def shown(self, masked: bool = True) -> str:
        """The match for a report: masked, and cut short where a "word*" entry ran on through packed text."""
        text = self.text
        if len(text) > self.core + 4:
            text = text[:self.core + 3]
        text = mask(text) if masked else text
        return text + ("..." if len(text) < len(self.text) else "")


class WordList:
    """A compiled list of entries; finds every match in a text with one regular-expression pass.

    allow holds entries (same syntax) for text that must not count, such as "moby dick" or "cockpit": a match that
    lies inside a match of an allow entry is skipped.
    """

    def __init__(self, entries, allow=()):
        self.entries = [str(e) for e in entries]
        compiled = [_compile_entry(e) for e in self.entries]
        self._patterns = [(c.name, re.compile(c.regex, re.IGNORECASE), c.core) for c in compiled]
        self._combined = _combine(compiled)
        self._allow = _combine([_compile_entry(str(a)) for a in allow])

    def __bool__(self) -> bool:
        return bool(self._patterns)

    def find(self, text: str) -> list:
        if self._combined is None:
            return []
        allowed = [m.span() for m in self._allow.finditer(text)] if self._allow is not None else []
        starts = [s for s, _ in allowed]
        hits = []
        for m in self._combined.finditer(text):
            if m.start() == m.end():
                continue
            if allowed:
                k = bisect.bisect_right(starts, m.start()) - 1
                if k >= 0 and allowed[k][1] >= m.end():
                    continue
            entry, core = next(((name, n) for name, p, n in self._patterns if p.match(text, m.start())),
                               (m.group(), len(m.group())))
            hits.append(Hit(entry, m.group(), m.start(), core))
        return hits


def mask(word: str) -> str:
    """A matched word with its middle letters hidden ("f**k"), so a report can be shared."""
    letters = [i for i, c in enumerate(word) if c.isalnum()]
    if len(letters) <= 2:
        return word[0] + "*" * (len(word) - 1) if word else word
    keep = {letters[0], letters[-1]}
    return "".join(c if (i in keep or not c.isalnum()) else "*" for i, c in enumerate(word))
