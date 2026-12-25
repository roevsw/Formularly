"""Parser for user-supplied TDL output translator files.

The parser understands the statement forms used by output translators:
an optional header line, ``include`` directives, ``var/"Name" = "value"``
variables, character/separator/variable-delimiter settings, string rules,
``error`` rules and plain word rules.  Translator files are read from the
caller's own files or file map; no translator content is built into the
package.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple


TDL_DIALECT_OUTPUT = "output"
TDL_DIALECT_INPUT = "input"

TDL_DEFAULT_SETTINGS: Dict[str, str] = {
    "escchar": "$",
    "sepchar": "#",
    "vardelims": "<>",
    "eqndatachars": "@+=",
    "indent": "",
}

SETTING_NAMES = frozenset({"escchar", "sepchar", "eqndatachars", "vardelims", "indent"})


class TDLParseError(ValueError):
    """Raised when a translator file is malformed."""

    def __init__(self, message: str, *, code: str = "tdl_parse_error", file: Optional[str] = None,
                 line: Optional[int] = None, column: Optional[int] = None):
        where = ""
        if file:
            where = file + (f":{line}" if line else "") + (f":{column}" if column else "") + ": "
        super().__init__(where + message)
        self.name = "TDLParseError"
        self.code = code
        self.detail = message
        self.file = file
        self.line = line
        self.column = column


class TDLError(RuntimeError):
    """Raised when a rule reports an unsupported construct."""

    def __init__(self, message: str, *, code: str = "tdl_error", rule: Optional[str] = None,
                 file: Optional[str] = None, line: Optional[int] = None,
                 object: Optional[str] = None):
        super().__init__(message)
        self.name = "TDLError"
        self.code = code
        self.rule = rule
        self.file = file
        self.line = line
        self.object = object


class TDLUnsupportedError(TDLError):
    """Raised for translator dialects that this interpreter does not execute."""

    def __init__(self, message: str, *, code: str = "tdl_unsupported_dialect", **kwargs: Any):
        super().__init__(message, code=code, **kwargs)
        self.name = "TDLUnsupportedError"


@dataclass
class TDLRule:
    name: str
    segments: List[str]
    key: str
    value: Optional[str] = None
    error: Optional[str] = None
    word: Optional[str] = None
    file: Optional[str] = None
    line: Optional[int] = None


@dataclass
class TDLDocument:
    dialect: str = TDL_DIALECT_OUTPUT
    header: Optional[Dict[str, str]] = None
    variables: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    rules: Dict[str, TDLRule] = field(default_factory=dict)
    settings: Dict[str, str] = field(default_factory=lambda: dict(TDL_DEFAULT_SETTINGS))
    sources: List[str] = field(default_factory=list)
    warnings: List[Dict[str, Any]] = field(default_factory=list)
    char_index: List[Dict[str, Any]] = field(default_factory=list)


def _hex4(code: int) -> str:
    return f"0x{int(code):04X}"


def canonical_segment(segment: Any) -> str:
    text = str(segment if segment is not None else "").strip()
    if len(text) >= 2 and text.startswith('"') and text.endswith('"'):
        inner = text[1:-1].replace('\\"', '"')
        return '"' + inner.replace('"', '\\"') + '"'
    if text.lower().startswith("0x"):
        try:
            return _hex4(int(text[2:], 16))
        except ValueError:
            return text
    if text.isdigit():
        return str(int(text, 10))
    return text


def canonical_key(segments: Iterable[Any]) -> str:
    return "/".join(canonical_segment(s) for s in segments)


def numeric_segment(segment: Any) -> Optional[int]:
    text = str(segment if segment is not None else "").strip()
    try:
        if text.lower().startswith("0x"):
            return int(text[2:], 16)
        if text.isdigit():
            return int(text, 10)
    except ValueError:
        return None
    return None


def quoted_segment_value(segment: Any) -> Optional[str]:
    text = str(segment if segment is not None else "").strip()
    if len(text) >= 2 and text.startswith('"') and text.endswith('"'):
        return text[1:-1].replace('\\"', '"')
    return None


class SourceReader:
    def __init__(self, source: str, filename: str = "<tdl>"):
        text = str(source if source is not None else "")
        if text.startswith("\ufeff"):
            text = text[1:]
        self.src = text.replace("\r\n", "\n").replace("\r", "\n")
        self.filename = filename
        self.pos = 0
        self.line = 1
        self.column = 1

    def eof(self) -> bool:
        return self.pos >= len(self.src)

    def peek(self, offset: int = 0) -> str:
        index = self.pos + offset
        return self.src[index] if index < len(self.src) else ""

    def advance(self, count: int = 1) -> None:
        for _ in range(count):
            if self.pos >= len(self.src):
                return
            if self.src[self.pos] == "\n":
                self.line += 1
                self.column = 1
            else:
                self.column += 1
            self.pos += 1

    def error(self, message: str, code: str = "tdl_parse_error") -> TDLParseError:
        raise TDLParseError(message, code=code, file=self.filename, line=self.line, column=self.column)

    def skip_space(self, comments: bool = True) -> None:
        while not self.eof():
            c = self.peek()
            if c in " \t\n\f\v":
                self.advance()
                continue
            if comments and c == "/" and self.peek(1) == "/":
                while not self.eof() and self.peek() != "\n":
                    self.advance()
                continue
            if comments and c == "/" and self.peek(1) == "*":
                self.advance(2)
                while not self.eof() and not (self.peek() == "*" and self.peek(1) == "/"):
                    self.advance()
                if self.eof():
                    self.error("Unterminated block comment", code="unterminated_comment")
                self.advance(2)
                continue
            break

    def starts_with_keyword(self, word: str) -> bool:
        if not self.src.startswith(word, self.pos):
            return False
        after_index = self.pos + len(word)
        after = self.src[after_index] if after_index < len(self.src) else ""
        return not (after.isalnum() or after == "_")

    def read_word(self, pattern: str = r"[^\s=;/]+") -> str:
        import re

        compiled = re.compile(pattern)
        start = self.pos
        while not self.eof() and compiled.match(self.peek()):
            self.advance()
        return self.src[start:self.pos]

    def read_identifier(self) -> str:
        import re

        if not re.match(r"[A-Za-z_]", self.peek()):
            self.error("Expected an identifier")
        start = self.pos
        self.advance()
        while not self.eof() and re.match(r"[A-Za-z0-9_.-]", self.peek()):
            self.advance()
        return self.src[start:self.pos]

    def read_string(self, escchar: str, what: str = "string") -> str:
        if self.peek() != '"':
            self.error(f"Expected {what}")
        self.advance()
        out: List[str] = []
        while not self.eof():
            c = self.peek()
            if escchar and c == escchar and self.peek(1) == '"':
                out.append('"')
                self.advance(2)
                continue
            if c == '"':
                self.advance()
                return "".join(out)
            out.append(c)
            self.advance()
        return self.error(f"Unterminated {what}", code="unterminated_string")


def parse_header_line(line: str) -> Optional[Dict[str, str]]:
    import re

    match = re.match(r"^\s*\x4d\x61\x74\x68\x54\x79\x70\x65\s+(Output|Input)\s+Translator\s+([0-9][0-9.]*)\s*:\s*(.*)$", line, re.I)
    if not match:
        return None
    rest = match.group(3)
    parts: List[str] = []
    i = 0
    while i < len(rest):
        while i < len(rest) and rest[i] in " \t,":
            i += 1
        if i >= len(rest):
            break
        if rest[i] == '"':
            i += 1
            value: List[str] = []
            while i < len(rest) and rest[i] != '"':
                if rest[i] == "\\" and i + 1 < len(rest):
                    value.append(rest[i + 1])
                    i += 2
                    continue
                value.append(rest[i])
                i += 1
            if i < len(rest):
                i += 1
            parts.append("".join(value))
        else:
            start = i
            while i < len(rest) and rest[i] != ",":
                i += 1
            parts.append(rest[start:i].strip())
    return {
        "dialect": match.group(1).lower(),
        "version": match.group(2),
        "title": parts[0] if len(parts) > 0 else "",
        "description": parts[1] if len(parts) > 1 else "",
        "language": parts[2] if len(parts) > 2 else "",
    }


def _normalise_include_name(name: Any) -> str:
    text = str(name if name is not None else "").replace("\\", "/")
    return text[2:] if text.startswith("./") else text


def resolve_include(name: str, options: Dict[str, Any], from_file: Optional[str]) -> Tuple[str, str]:
    clean = _normalise_include_name(name)
    if not options.get("allowOutsideRoot"):
        import re

        if (not clean or clean.startswith("/") or re.match(r"^[A-Za-z]:", clean)
                or ".." in clean.split("/")):
            raise TDLParseError(f'Include path "{name}" escapes the translator directory',
                                code="include_outside_root", file=from_file)
    resolver: Optional[Callable] = options.get("resolveInclude") or options.get("resolve_include")
    if callable(resolver):
        found = resolver(name, {"fromFile": from_file, "from_file": from_file})
        if isinstance(found, str):
            return found, clean
        if isinstance(found, dict) and isinstance(found.get("source"), str):
            return found["source"], found.get("filename") or clean
        raise TDLParseError(f'Include "{name}" could not be resolved', code="include_not_found", file=from_file)
    files = options.get("files")
    if files:
        if not isinstance(files, dict):
            files = dict(files)
        from_dir = ""
        if from_file and from_file != "<tdl>":
            parts = str(from_file).replace("\\", "/").split("/")[:-1]
            from_dir = "/".join(parts)
        joined = "/".join(p for p in (from_dir, clean) if p)
        normalised_parts: List[str] = []
        for part in joined.split("/"):
            if not part or part == ".":
                continue
            if part == "..":
                if normalised_parts:
                    normalised_parts.pop()
                continue
            normalised_parts.append(part)
        normalised = "/".join(normalised_parts)
        candidates = [normalised, clean, clean.split("/")[-1]]
        for candidate in candidates:
            if candidate in files:
                value = files[candidate]
                source = value if isinstance(value, str) else str((value or {}).get("source", ""))
                return source, candidate
        raise TDLParseError(f'Included translator "{name}" was not supplied', code="include_not_found", file=from_file)
    raise TDLParseError(f'No include resolver is available for "{name}"', code="include_not_found", file=from_file)


def parse_tdl_source(source: str, filename: str, doc: TDLDocument, state: Dict[str, str],
                     stack: List[str], options: Dict[str, Any]) -> None:
    if filename in stack:
        raise TDLParseError("Include cycle: " + " -> ".join(stack + [filename]), code="include_cycle", file=filename)
    if len(stack) >= int(options.get("maxIncludeDepth", options.get("max_include_depth", 32))):
        raise TDLParseError("Include depth limit exceeded", code="include_depth", file=filename)
    stack.append(filename)
    try:
        reader = SourceReader(source, filename)
        doc.sources.append(filename)
        reader.skip_space()
        if doc.header is None:
            line_end = reader.src.find("\n", reader.pos)
            line = reader.src[reader.pos:] if line_end < 0 else reader.src[reader.pos:line_end]
            header = parse_header_line(line)
            if header:
                doc.header = header
                doc.dialect = header["dialect"]
                if header["dialect"] == TDL_DIALECT_INPUT:
                    raise TDLUnsupportedError(
                        f'"{filename}" is an input translator script. Input scripts use a pattern-matching dialect; '
                        "this interpreter executes output translators and converts "
                        "TeX/MathML input with the equation parsers.",
                        code="tdl_input_dialect", file=filename)
                reader.advance(len(line))
        while True:
            reader.skip_space()
            if reader.eof():
                break
            line_no = reader.line
            if reader.starts_with_keyword("include"):
                reader.advance(len("include"))
                reader.skip_space()
                name = reader.read_string(state["escchar"], "include path")
                reader.skip_space()
                if reader.peek() == ";":
                    reader.advance()
                included_source, included_name = resolve_include(name, options, filename)
                parse_tdl_source(included_source, included_name, doc, state, stack, options)
                continue
            if reader.starts_with_keyword("var") and reader.peek(3) == "/":
                reader.advance(4)
                reader.skip_space()
                if reader.peek() == '"':
                    name = reader.read_string(state["escchar"], "variable name")
                else:
                    name = reader.read_word(r"[^\s=;]+")
                reader.skip_space()
                if reader.peek() != "=":
                    reader.error(f'Expected "=" after var/{name}')
                reader.advance()
                reader.skip_space()
                if reader.peek() == '"':
                    pieces: List[str] = []
                    while reader.peek() == '"':
                        pieces.append(reader.read_string(state["escchar"], "variable value"))
                        reader.skip_space()
                    var_value = "".join(pieces)
                else:
                    var_value = reader.read_word(r"[^\s;]+")
                if reader.peek() == ";":
                    reader.advance()
                doc.variables[name] = {"value": var_value, "file": filename, "line": line_no}
                continue

            segments = [reader.read_identifier()]
            while True:
                saved = (reader.pos, reader.line, reader.column)
                reader.skip_space()
                if reader.peek() != "/":
                    reader.pos, reader.line, reader.column = saved
                    break
                reader.advance()
                reader.skip_space()
                if reader.peek() == '"':
                    value = reader.read_string(state["escchar"], "rule selector")
                    segments.append('"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"')
                else:
                    segment = reader.read_word(r"[^\s=;/]+")
                    if not segment:
                        reader.error('Expected a rule selector after "/"')
                    segments.append(segment)
            reader.skip_space()
            if reader.peek() != "=":
                reader.error(f'Expected "=" after rule "{" / ".join(segments)}"')
            reader.advance()
            reader.skip_space()
            value: Optional[str] = None
            error: Optional[str] = None
            word: Optional[str] = None
            if reader.starts_with_keyword("error"):
                reader.advance(len("error"))
                reader.skip_space()
                pieces: List[str] = []
                while reader.peek() == '"':
                    pieces.append(reader.read_string(state["escchar"], "error message"))
                    reader.skip_space()
                if not pieces:
                    reader.error("Expected an error message string")
                error = "".join(pieces)
            elif reader.peek() == '"':
                pieces = []
                while reader.peek() == '"':
                    pieces.append(reader.read_string(state["escchar"], "rule value"))
                    reader.skip_space()
                value = "".join(pieces)
            else:
                word = reader.read_word(r"[^\s;]+")
                if not word:
                    reader.error(f'Expected a value for rule "{" / ".join(segments)}"')
            if reader.peek() == ";":
                reader.advance()

            canonical = canonical_key(segments)
            if len(segments) == 1 and segments[0] in SETTING_NAMES:
                setting_value = value if value is not None else (word or "")
                doc.settings[segments[0]] = setting_value
                if segments[0] == "escchar":
                    state["escchar"] = setting_value[:1]
                if segments[0] == "sepchar":
                    state["sepchar"] = setting_value[:1] or "#"
                continue
            doc.rules[canonical] = TDLRule(
                name=segments[0], segments=segments, key=canonical,
                value=value, error=error, word=word, file=filename, line=line_no,
            )
    finally:
        stack.pop()


def build_char_index(doc: TDLDocument) -> List[Dict[str, Any]]:
    index: List[Dict[str, Any]] = []
    order = 0
    for rule in doc.rules.values():
        order += 1
        if rule.name != "char":
            continue
        segments = rule.segments[1:]
        if not segments:
            continue
        start = numeric_segment(segments[0])
        if start is None:
            continue
        cursor = 1
        end = start
        if cursor < len(segments):
            second = numeric_segment(segments[cursor])
            if second is not None:
                end = second
                cursor += 1
        qualifiers = segments[cursor:]
        index.append({"rule": rule, "start": start, "end": end, "qualifiers": qualifiers, "order": order})
    return index


def parse_tdl(source: str, options: Optional[Dict[str, Any]] = None) -> TDLDocument:
    """Parse a TDL output translator source string."""
    options = dict(options or {})
    doc = TDLDocument()
    state = {"escchar": doc.settings["escchar"], "sepchar": doc.settings["sepchar"]}
    filename = options.get("filename") or "<tdl>"
    parse_tdl_source(source, filename, doc, state, [], options)
    doc.char_index = build_char_index(doc)
    return doc


def load_tdl_file(path: Any, options: Optional[Dict[str, Any]] = None) -> TDLDocument:
    """Parse a translator file from disk, resolving includes next to it."""
    options = dict(options or {})
    resolved = Path(path).expanduser().resolve()
    root = Path(options.get("rootDir") or options.get("root_dir") or resolved.parent).resolve()
    files: Dict[str, str] = {}

    def make_resolver():
        def resolve(name: str, info: Optional[Dict[str, Any]] = None) -> Dict[str, str]:
            clean = str(name).replace("\\", "/")
            if not options.get("allowOutsideRoot"):
                import re

                if not clean or clean.startswith("/") or re.match(r"^[A-Za-z]:", clean) or ".." in clean.split("/"):
                    raise TDLParseError(f'Include path "{name}" escapes the translator directory',
                                        code="include_outside_root", file=(info or {}).get("fromFile"))
            from_file = (info or {}).get("fromFile") or str(resolved)
            base_dir = Path(from_file).parent if from_file != "<tdl>" else root
            candidate = (base_dir / clean).resolve()
            try:
                candidate.relative_to(root)
            except ValueError:
                if not options.get("allowOutsideRoot"):
                    raise TDLParseError(f'Include path "{name}" escapes the translator directory',
                                        code="include_outside_root", file=from_file)
            try:
                real = candidate.resolve(strict=True)
            except FileNotFoundError:
                raise TDLParseError(f'Included translator "{name}" was not found',
                                    code="include_not_found", file=from_file)
            try:
                real.relative_to(root.resolve(strict=True))
            except ValueError:
                if not options.get("allowOutsideRoot"):
                    raise TDLParseError(f'Include path "{name}" escapes the translator directory',
                                        code="include_outside_root", file=from_file)
            return {"source": real.read_text(encoding="utf-8"), "filename": str(real)}

        return resolve

    resolve_include = options.get("resolveInclude") or options.get("resolve_include") or make_resolver()
    parse_options = dict(options)
    parse_options["filename"] = str(resolved)
    parse_options["resolveInclude"] = resolve_include
    parse_options.pop("resolve_include", None)
    source = resolved.read_text(encoding="utf-8")
    return parse_tdl(source, parse_options)


def inspect_tdl(source_or_doc: Any, options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    doc = parse_tdl(source_or_doc, options) if isinstance(source_or_doc, str) else source_or_doc
    return {
        "dialect": doc.dialect,
        "header": dict(doc.header) if doc.header else None,
        "settings": dict(doc.settings),
        "variables": sorted(doc.variables.keys()),
        "rules": list(doc.rules.keys()),
        "sources": list(doc.sources),
    }
