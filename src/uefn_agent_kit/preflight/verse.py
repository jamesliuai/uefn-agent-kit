"""Reads Verse source: string literals and comments, and the declarations of classes, fields and constants.

This is not a Verse compiler. It understands enough of the language to find:
  * every string literal's text (the parts outside {interpolation}, and literals nested inside it),
  * every comment (# lines, <# blocks #>, and <#> indented comments),
  * class and struct declarations, their parents, and the fields declared directly in their bodies
    (with @editable, var, specifiers, defaults and archetype overrides such as config{A := 1}),
  * module-level constants.
Declarations inside function bodies are ignored, because only a scope's own indentation level is read.
"""
from __future__ import annotations

import bisect
import re
from dataclasses import dataclass, field
from pathlib import Path

# ---------------------------------------------------------------------------------------------------------------------
# Lexing

_CODE_TOKEN = re.compile(r"<#>|<#|#|\"|'|\{|\}")
_STRING_TOKEN = re.compile(r"[\\\"{\n]")
_BLOCK_TOKEN = re.compile(r"<#|#>")
_NOT_NEWLINE = re.compile(r"[^\n]")


@dataclass
class Lexed:
    """A source file split into code, string literals and comments."""
    masked: str  # comments and string contents blanked (offsets and newlines kept): code only
    uncommented: str  # comments blanked, strings kept
    literals: list  # (offset, text) for each piece of literal text
    comments: list  # (offset, text) for each comment


def _line_end(source: str, i: int) -> int:
    end = source.find("\n", i)
    return len(source) if end < 0 else end


def _indent_at(source: str, i: int) -> int:
    start = source.rfind("\n", 0, i) + 1
    j = start
    while j < len(source) and source[j] in " \t":
        j += 1
    return j - start


def _blank_spans(source: str, spans: list) -> str:
    """The source with every (start, end) span replaced by spaces, newlines kept."""
    if not spans:
        return source
    pieces, pos = [], 0
    for start, end in sorted(spans):
        if end <= pos:
            continue
        start = max(start, pos)
        pieces.append(source[pos:start])
        pieces.append(_NOT_NEWLINE.sub(" ", source[start:end]))
        pos = end
    pieces.append(source[pos:])
    return "".join(pieces)


def lex(source: str) -> Lexed:
    """Splits Verse source into code, string-literal text and comments."""
    n = len(source)
    literals, comments = [], []
    string_spans, comment_spans = [], []
    interp = []  # one entry per {interpolation} we are inside: its count of open { in code
    outer_start = None  # where the outermost string literal's contents begin

    def read_string(i):
        """i is just after an opening quote, or just after the } closing an interpolation.
        Returns (next index, how the piece ended: "quote", "interp", "newline" or "eof")."""
        start, text = i, []
        while True:
            m = _STRING_TOKEN.search(source, i)
            if m is None:
                text.append(source[i:])
                literals.append((start, "".join(text)))
                return n, "eof"
            j = m.start()
            text.append(source[i:j])
            c = source[j]
            if c == "\\":
                if j + 1 < n:
                    text.append(source[j + 1])
                i = j + 2
                continue
            literals.append((start, "".join(text)))
            if c == "{":
                return j + 1, "interp"
            if c == "\n":  # a newline ends a broken literal
                return j, "newline"
            return j + 1, "quote"

    def close_outer(i, how):
        nonlocal outer_start
        end = i - 1 if how == "quote" else i
        string_spans.append((outer_start, end))
        outer_start = None

    i = 0
    while i < n:
        m = _CODE_TOKEN.search(source, i)
        if m is None:
            break
        j, tok = m.start(), m.group()
        if tok == '"':
            if outer_start is None:
                outer_start = j + 1
            i, how = read_string(j + 1)
            if how == "interp":
                interp.append(0)
            elif not interp:
                close_outer(i, how)
            continue
        if tok == "{":
            if interp:
                interp[-1] += 1
            i = j + 1
            continue
        if tok == "}":
            if interp and interp[-1] == 0:  # back into the string
                interp.pop()
                i, how = read_string(j + 1)
                if how == "interp":
                    interp.append(0)
                elif not interp and outer_start is not None:
                    close_outer(i, how)
                continue
            if interp:
                interp[-1] -= 1
            i = j + 1
            continue
        if tok == "'":  # a character literal such as '"' or '\''
            close = j + 3 if source.startswith("\\", j + 1) else j + 2
            i = close + 1 if close < n and source[close] == "'" else j + 1
            continue
        if tok == "<#>":  # indented comment: the rest of the line and the deeper-indented lines after it
            base = _indent_at(source, j)
            end = _line_end(source, j)
            while end < n:
                nxt = end + 1
                line_end = _line_end(source, nxt)
                line = source[nxt:line_end]
                if line.strip() and len(line) - len(line.lstrip(" \t")) <= base:
                    break
                end = line_end
            comments.append((j, source[j:end]))
            comment_spans.append((j, end))
            i = end
            continue
        if tok == "<#":  # block comment, may nest
            depth, k = 0, j
            while k < n:
                bm = _BLOCK_TOKEN.search(source, k)
                if bm is None:
                    k = n
                    break
                depth += 1 if bm.group() == "<#" else -1
                k = bm.end()
                if depth == 0:
                    break
            comments.append((j, source[j:k]))
            comment_spans.append((j, k))
            i = k
            continue
        end = _line_end(source, j)  # "#": a line comment
        comments.append((j, source[j:end]))
        comment_spans.append((j, end))
        i = end
    if outer_start is not None:
        string_spans.append((outer_start, n))
    return Lexed(_blank_spans(source, comment_spans + string_spans), _blank_spans(source, comment_spans),
                 literals, comments)


class LineIndex:
    """Maps offsets in a text to 1-based line numbers."""

    def __init__(self, text: str):
        self.starts = [0] + [m.end() for m in re.finditer("\n", text)]

    def line(self, offset: int) -> int:
        return bisect.bisect_right(self.starts, offset)


# ---------------------------------------------------------------------------------------------------------------------
# Declarations

@dataclass
class Field:
    name: str
    type: str | None  # the type as written ("logic", "[]int", "debug_config"), None for "Name := value"
    value: str | None  # the default value as written, None when there is none
    editable: bool
    file: Path
    line: int
    is_var: bool = False
    is_override: bool = False  # Name<override>:type = value: a subclass giving an inherited field a new default
    overrides: dict = field(default_factory=dict)  # archetype field overrides: cls{A := 1} gives {"A": "1"}

    @property
    def type_name(self) -> str | None:
        """The class a field's type names, when it is a plain (possibly qualified) identifier."""
        if not self.type or re.search(r"[\[\]?{}\s<>,]", self.type):
            return None
        names = re.findall(r"[A-Za-z_]\w*", self.type)
        return names[-1] if names else None


@dataclass
class VerseClass:
    name: str
    kind: str  # "class" or "struct"
    parents: list
    file: Path
    line: int
    fields: dict = field(default_factory=dict)  # name -> Field, in declaration order


@dataclass
class SourceFile:
    path: Path
    text: str
    lexed: Lexed
    lines: LineIndex


_HEADER_RE = re.compile(
    r"^(?P<name>[A-Za-z_]\w*)(?:<[^>]*>)*\s*:=\s*(?P<kind>class|struct|interface|module|enum)\b(?P<rest>.*):\s*$")
_ATTR = r"@[A-Za-z_]\w*(?:\([^()]*\))?(?:\s*\{[^{}]*\})?"
_ATTR_ONLY_RE = re.compile(r"^(?:%s\s*)+$" % _ATTR)
# Lines are stripped before matching, and the value and type groups are greedy: a lazy group followed by \s*$ goes
# quadratic on the long blanked-out string runs of data files.
_FIELD_RE = re.compile(
    r"^(?P<attrs>(?:%s\s*)*)(?P<var>var\s+)?(?P<name>[A-Za-z_]\w*)(?P<spec>(?:<[^>]*>)*)"
    r"\s*:\s*(?P<type>[^=:\s][^=]*)(?:=\s*(?P<value>.*))?$" % _ATTR)
_UNTYPED_RE = re.compile(r"^(?P<var>var\s+)?(?P<name>[A-Za-z_]\w*)(?P<spec>(?:<[^>]*>)*)\s*:=\s*(?P<value>.+)$")
_EDITABLE_RE = re.compile(r"@editable\w*")

_OPENERS, _CLOSERS = "([{", ")]}"
# Constructors that are never a class archetype; skipping them keeps big data arrays out of parse_archetype.
_NOT_ARCHETYPES = {"array", "map", "option", "tuple", "logic", "set", "external"}


def _balance(text: str) -> int:
    depth = 0
    for c in text:
        if c in _OPENERS:
            depth += 1
        elif c in _CLOSERS:
            depth -= 1
    return depth


def _indent(line: str) -> int:
    expanded = line.expandtabs(4)
    return len(expanded) - len(expanded.lstrip(" "))


def _split_top_level(text: str) -> list:
    """Splits "A := 1, B := f(2, 3)" on the commas, newlines and semicolons that are not inside brackets."""
    parts, depth, start = [], 0, 0
    for k, c in enumerate(text):
        if c in _OPENERS:
            depth += 1
        elif c in _CLOSERS:
            depth -= 1
        elif c in ",;\n" and depth == 0:
            parts.append(text[start:k])
            start = k + 1
    parts.append(text[start:])
    return [p.strip() for p in parts if p.strip()]


def parse_archetype(value: str | None) -> dict:
    """The field overrides of an archetype value: cls{A := 1, B := 2}, or cls: followed by indented A := 1 lines."""
    if not value:
        return {}
    m = re.match(r"\s*([A-Za-z_][\w.]*)\s*(\{|:)", value)
    if not m or m.group(1) in _NOT_ARCHETYPES:
        return {}
    body = value[m.end():]
    if m.group(2) == "{":
        depth, end = 1, len(body)
        for k, c in enumerate(body):
            if c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    end = k
                    break
        body = body[:end]
    result = {}
    for part in _split_top_level(body):
        pm = re.match(r"([A-Za-z_]\w*)\s*:=\s*(.+)$", part, re.S)
        if pm:
            result[pm.group(1)] = pm.group(2).strip()
    return result


@dataclass
class _Scope:
    kind: str  # "file", "module", "class", "struct", "other"
    header_indent: int
    body_indent: int | None
    cls: VerseClass | None = None


class VerseSources:
    """Every .verse file of a project, lexed, with the classes and module constants they declare."""

    def __init__(self):
        self.files: list = []
        self.classes: dict = {}
        self.duplicate_classes: set = set()
        self.constants: list = []  # module-level declarations
        self.errors: list = []  # (path, message)
        self._fields_cache: dict = {}

    @classmethod
    def load(cls, paths) -> "VerseSources":
        sources = cls()
        for path in sorted(paths):
            try:
                text = Path(path).read_text(encoding="utf-8-sig", errors="replace")
            except OSError as e:
                sources.errors.append((Path(path), str(e)))
                continue
            sources.add(Path(path), text)
        return sources

    def add(self, path: Path, text: str) -> SourceFile:
        source = SourceFile(path, text, lex(text), LineIndex(text))
        self.files.append(source)
        self._declarations(source)
        self._fields_cache.clear()
        return source

    # -- declarations ---------------------------------------------------------------------------------------------

    def _declarations(self, source: SourceFile) -> None:
        masked_lines = source.lexed.masked.split("\n")
        clean_lines = source.lexed.uncommented.split("\n")
        scopes = [_Scope("file", -1, None)]
        pending_editable = False  # an attribute-only @editable line waits for its declaration
        number = 0
        while number < len(masked_lines):
            line = masked_lines[number]
            number += 1
            code = line.strip()
            if not code:
                continue
            indent = _indent(line)
            while len(scopes) > 1 and indent <= scopes[-1].header_indent:
                scopes.pop()
                pending_editable = False
            scope = scopes[-1]
            if scope.body_indent is None:
                scope.body_indent = indent
            if indent != scope.body_indent:
                if indent < scope.body_indent:
                    pending_editable = False
                continue

            header = _HEADER_RE.match(code)
            if header:
                kind = header.group("kind")
                if kind in ("class", "struct"):
                    parents = []
                    pm = re.search(r"\(([^()]*)\)\s*$", header.group("rest"))
                    if pm:
                        for p in pm.group(1).split(","):
                            pn = re.search(r"([A-Za-z_]\w*)\s*$", re.sub(r"<[^>]*>", "", p).strip())
                            if pn:
                                parents.append(pn.group(1))
                    vc = VerseClass(header.group("name"), kind, parents, source.path, number)
                    if vc.name in self.classes:
                        self.duplicate_classes.add(vc.name)
                    else:
                        self.classes[vc.name] = vc
                    scopes.append(_Scope(kind, indent, None, vc))
                else:
                    scopes.append(_Scope("module" if kind == "module" else "other", indent, None))
                pending_editable = False
                continue

            if _ATTR_ONLY_RE.match(code):
                pending_editable = pending_editable or bool(_EDITABLE_RE.search(code))
                continue
            if code.startswith("@") and _balance(code) > 0:  # an attribute whose (...) or {...} runs on
                depth = _balance(code)
                pending_editable = pending_editable or bool(_EDITABLE_RE.search(code))
                while depth > 0 and number < len(masked_lines):
                    depth += _balance(masked_lines[number])
                    number += 1
                continue

            m = _FIELD_RE.match(code) or _UNTYPED_RE.match(code)
            if not m or scope.kind not in ("file", "module", "class", "struct"):
                pending_editable = False
                continue
            typed = "type" in m.groupdict()
            start_line = number
            lead = len(line) - len(line.lstrip())
            value_lines = []
            value_code = m.group("value")
            if value_code is not None:
                # The value runs on while brackets are open, or as an indented block after a trailing ':'.
                depth = _balance(value_code)
                block = value_code.endswith(":")
                while (depth > 0 or block) and number < len(masked_lines):
                    nxt = masked_lines[number]
                    if depth <= 0 and nxt.strip() and _indent(nxt) <= indent:
                        break
                    value_lines.append(number)
                    depth += _balance(nxt)
                    number += 1
                    if not block and depth <= 0:
                        break
            raw_value = None
            if value_code is not None:
                col = lead + m.start("value")
                first = clean_lines[start_line - 1][col:col + len(value_code)]
                raw_value = "\n".join([first] + [clean_lines[k] for k in value_lines]).strip()
            attrs = m.groupdict().get("attrs") or ""
            fld = Field(
                name=m.group("name"),
                type=m.group("type").strip() if typed else None,
                value=raw_value,
                editable=bool(_EDITABLE_RE.search(attrs)) or pending_editable,
                file=source.path,
                line=start_line,
                is_var=bool(m.group("var")),
                is_override="override" in (m.group("spec") or ""),
            )
            fld.overrides = parse_archetype(raw_value)
            pending_editable = False
            if scope.cls is not None:
                scope.cls.fields.setdefault(fld.name, fld)
            else:
                self.constants.append(fld)

    # -- lookups --------------------------------------------------------------------------------------------------

    def all_fields(self, class_name: str, _seen=None) -> dict:
        """Every field of a class, its project-defined parents' first, with <override> defaults applied."""
        if _seen is None and class_name in self._fields_cache:
            return self._fields_cache[class_name]
        vc = self.classes.get(class_name)
        if vc is None:
            return {}
        seen = (_seen or set()) | {class_name}
        result = {}
        for parent in vc.parents:
            if parent not in seen:
                result.update(self.all_fields(parent, seen))
        for name, fld in vc.fields.items():
            base = result.get(name)
            if fld.is_override and base is not None:
                result[name] = Field(base.name, base.type, fld.value, base.editable, fld.file, fld.line,
                                     base.is_var, True, parse_archetype(fld.value))
            else:
                result[name] = fld
        if _seen is None:
            self._fields_cache[class_name] = result
        return result

    def lookup_field(self, class_name: str, name: str) -> Field | None:
        return self.all_fields(class_name).get(name)

    def ancestors(self, class_name: str) -> list:
        """A class's parents, their parents and so on (project classes and the outside names they derive from)."""
        found, todo = [], [class_name]
        while todo:
            vc = self.classes.get(todo.pop())
            for p in (vc.parents if vc else []):
                if p not in found and p != class_name:
                    found.append(p)
                    todo.append(p)
        return found


# ---------------------------------------------------------------------------------------------------------------------
# Values

class NotALiteral(ValueError):
    pass


@dataclass(frozen=True)
class EnumCase:
    """An enum value written as my_enum.Case: equal to a saved enum name ending in the same case."""
    case: str

    def matches(self, saved) -> bool:
        return isinstance(saved, str) and re.split(r"::|\.", saved)[-1] == self.case

    def __str__(self) -> str:
        return self.case


def literal_value(type_text: str | None, text: str | None):
    """A Verse literal as a Python value: logic, int, float, string, or an enum case.

    Raises NotALiteral for anything else (arrays, archetypes, device references, expressions).
    """
    if text is None:
        raise NotALiteral("no value")
    t = text.strip()
    kind = (type_text or "").strip()
    if t in ("true", "false") and kind in ("logic", ""):
        return t == "true"
    if kind in ("int", "float", ""):
        if re.fullmatch(r"-?\d+", t):
            return float(t) if kind == "float" else int(t)
        if re.fullmatch(r"-?0x[0-9A-Fa-f]+", t):
            return int(t, 16)
        if re.fullmatch(r"-?(?:\d+\.\d*|\.\d+)(?:[eE][+-]?\d+)?|-?\d+[eE][+-]?\d+", t):
            return float(t)
    if kind in ("string", "") and len(t) >= 2 and t[0] == '"' and t[-1] == '"' and "{" not in t:
        return re.sub(r"\\(.)", r"\1", t[1:-1])
    if kind not in ("int", "float", "logic", "string") and re.fullmatch(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+", t):
        return EnumCase(t.rsplit(".", 1)[1])
    raise NotALiteral(t)


def same_value(saved, default) -> bool:
    """Whether a decoded saved value equals a Verse default (logic as bool or 0/1, numbers within float rounding)."""
    if isinstance(default, EnumCase):
        return default.matches(saved)
    if isinstance(default, bool):
        return isinstance(saved, (bool, int)) and saved in (0, 1) and bool(saved) == default
    if isinstance(default, (int, float)):
        if isinstance(saved, bool) or not isinstance(saved, (int, float)):
            return False
        return abs(saved - default) <= 1e-6 * max(1.0, abs(default))
    if isinstance(default, str):
        return isinstance(saved, str) and saved == default
    return False


def show(value) -> str:
    """A value as Verse writes it: true/false, 12.0, -1, "text"."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        text = repr(value)
        return text if any(c in text for c in ".ein") else text + ".0"
    if isinstance(value, str):
        return '"%s"' % value
    if isinstance(value, list):
        inner = ", ".join(show(v) for v in value[:6])
        return "array{%s%s}" % (inner, ", ..." if len(value) > 6 else "")
    return str(value)
