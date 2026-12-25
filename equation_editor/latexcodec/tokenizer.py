"""LaTeX math tokenizer.

Converts a LaTeX math source string into a flat list of :class:`Token`.
Whitespace is insignificant in math mode except inside raw text arguments
(``\\text{...}``, ``\\ce{...}``, environment names, ...), which the tokenizer
captures verbatim as ``rawarg`` tokens.  Unicode math characters are accepted
and normalised to their LaTeX command equivalents, including superscript and
subscript digit runs and vulgar fractions.

The tokenizer never raises on malformed input: it records warnings and emits
``error``/best-effort tokens so that callers can still recover a tree.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from . import ast_nodes as A

MAX_INPUT_LEN = 100_000


@dataclass
class Token:
    kind: str
    value: str = ""
    pos: int = 0

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return f"Token({self.kind!r}, {self.value!r}, @{self.pos})"


# Commands whose next brace group is captured verbatim.
TEXT_RAW_COMMANDS = {
    "text", "textrm", "textbf", "textit", "textsf", "texttt", "textnormal",
    "mbox", "hbox", "operatorname", "operatorname*",
}
FONT_RAW_COMMANDS = {
    "mathrm", "mathit", "mathbf", "mathbb", "mathcal", "mathscr", "mathsf",
    "mathtt", "mathfrak", "boldsymbol", "bm", "mathnormal",
}
CHEM_RAW_COMMANDS = {"ce", "pu"}
RAW_COMMANDS_1 = (
    TEXT_RAW_COMMANDS | FONT_RAW_COMMANDS | CHEM_RAW_COMMANDS
    | {"begin", "end", "color", "pagecolor", "hspace", "kern", "mkern"}
)
RAW_COMMANDS_2 = {"rule"}

# Unicode -> LaTeX replacement fragments (re-tokenised in place).
UNICODE_GREEK = {
    "α": "alpha", "β": "beta", "γ": "gamma", "δ": "delta", "ε": "varepsilon",
    "ϵ": "epsilon", "ζ": "zeta", "η": "eta", "θ": "theta", "ϑ": "vartheta",
    "ι": "iota", "κ": "kappa", "λ": "lambda", "μ": "mu", "ν": "nu", "ξ": "xi",
    "ο": "omicron", "π": "pi", "ϖ": "varpi", "ρ": "rho", "ϱ": "varrho",
    "σ": "sigma", "ς": "varsigma", "τ": "tau", "υ": "upsilon", "φ": "varphi",
    "ϕ": "phi", "χ": "chi", "ψ": "psi", "ω": "omega",
    "Γ": "Gamma", "Δ": "Delta", "Θ": "Theta", "Λ": "Lambda", "Ξ": "Xi",
    "Π": "Pi", "Σ": "Sigma", "Υ": "Upsilon", "Φ": "Phi", "Ψ": "Psi",
    "Ω": "Omega",
}

UNICODE_SYMBOLS = {
    "×": r"\times ", "·": r"\cdot ", "⋅": r"\cdot ", "÷": r"\div ",
    "±": r"\pm ", "∓": r"\mp ", "∘": r"\circ ", "∗": r"\ast ",
    "≤": r"\le ", "≥": r"\ge ", "≠": r"\ne ", "≈": r"\approx ",
    "≡": r"\equiv ", "∼": r"\sim ", "≃": r"\simeq ", "≅": r"\cong ",
    "∝": r"\propto ", "≪": r"\ll ", "≫": r"\gg ",
    "→": r"\to ", "←": r"\leftarrow ", "↔": r"\leftrightarrow ",
    "⇒": r"\Rightarrow ", "⇐": r"\Leftarrow ", "⇔": r"\Leftrightarrow ",
    "↦": r"\mapsto ", "⟶": r"\longrightarrow ", "⟵": r"\longleftarrow ",
    "∈": r"\in ", "∉": r"\notin ", "∋": r"\ni ", "⊂": r"\subset ",
    "⊆": r"\subseteq ", "⊃": r"\supset ", "⊇": r"\supseteq ",
    "⊥": r"\perp ", "∥": r"\parallel ", "∣": r"\mid ",
    "∞": r"\infty ", "∂": r"\partial ", "∇": r"\nabla ",
    "∅": r"\emptyset ", "∀": r"\forall ", "∃": r"\exists ",
    "¬": r"\neg ", "∧": r"\wedge ", "∨": r"\vee ",
    "…": r"\ldots ", "⋯": r"\cdots ", "⋮": r"\vdots ", "⋱": r"\ddots ",
    "∑": r"\sum ", "∏": r"\prod ", "∐": r"\coprod ",
    "∫": r"\int ", "∬": r"\iint ", "∭": r"\iiint ", "⨌": r"\iiiint ",
    "∮": r"\oint ", "∯": r"\oint ", "∰": r"\oint ",
    "⋃": r"\bigcup ", "⋂": r"\bigcap ", "⨁": r"\bigoplus ",
    "⨂": r"\bigotimes ", "⨀": r"\bigodot ", "⨄": r"\biguplus ",
    "⨆": r"\bigsqcup ", "⋁": r"\bigvee ", "⋀": r"\bigwedge ",
    "√": r"\sqrt ", "∛": r"\sqrt[3] ", "∜": r"\sqrt[4] ",
    "∠": r"\angle ", "△": r"\triangle ", "□": r"\square ",
    "ℝ": r"\mathbb{R}", "ℕ": r"\mathbb{N}", "ℤ": r"\mathbb{Z}",
    "ℚ": r"\mathbb{Q}", "ℂ": r"\mathbb{C}", "ℙ": r"\mathbb{P}",
    "ℏ": r"\hbar ", "ℓ": r"\ell ", "℘": r"\wp ", "ℵ": r"\aleph ",
    "⟨": r"\langle ", "⟩": r"\rangle ", "⌊": r"\lfloor ", "⌋": r"\rfloor ",
    "⌈": r"\lceil ", "⌉": r"\rceil ", "‖": r"\| ",
    "−": "-", "–": "-", "—": "-", "‐": "-",
    "′": "'", "″": "''", "‴": "'''", "﻿": "",
    "°": r"^\circ ", "µ": r"\mu ", "μ": r"\mu ",
    "≺": r"\prec ", "≻": r"\succ ", "⊢": r"\vdash ", "⊨": r"\models ",
    "∖": r"\setminus ", "⊔": r"\sqcup ", "⊓": r"\sqcap ",
    "⊘": r"\oslash ", "⋄": r"\diamond ", "◁": r"\triangleleft ",
    "▷": r"\triangleright ", "⨿": r"\amalg ", "⋆": r"\star ",
    "∙": r"\bullet ", "≀": r"\wr ", "∤": r"\nmid ", "∦": r"\nparallel ",
    "⊈": r"\nsubseteq ", "⊉": r"\nsupseteq ", "⊊": r"\subsetneq ",
    "⊋": r"\supsetneq ", "⊴": r"\trianglelefteq ", "⊵": r"\trianglerighteq ",
    "≐": r"\doteq ", "≍": r"\asymp ", "≺": r"\prec ", "≻": r"\succ ",
    "⪯": r"\preceq ", "⪰": r"\succeq ", "⋈": r"\bowtie ",
    "⌣": r"\smile ", "⌢": r"\frown ", "∴": r"\therefore ",
    "∵": r"\because ", "⊤": r"\top ", "⊣": r"\dashv ",
    "⊢": r"\vdash ", "⊨": r"\models ", "∋": r"\ni ",
    "≪": r"\ll ", "≫": r"\gg ", "≃": r"\simeq ", "≅": r"\cong ",
    "∝": r"\propto ", "≡": r"\equiv ", "∼": r"\sim ",
    "→": r"\to ", "↦": r"\mapsto ", "⟹": r"\implies ", "⟸": r"\impliedby ",
    "⟺": r"\iff ", "∁": r"\complement ", "℧": r"\mho ", "ð": r"\eth ",
    "♭": r"\flat ", "♮": r"\natural ", "♯": r"\sharp ", "♣": r"\clubsuit ",
    "♢": r"\diamondsuit ", "♡": r"\heartsuit ", "♠": r"\spadesuit ",
    "◊": r"\lozenge ", "■": r"\blacksquare ", "✓": r"\checkmark ",
    "✠": r"\maltese ", "ℶ": r"\beth ", "ℷ": r"\gimel ", "∄": r"\nexists ",
    "∅": r"\emptyset ", "∅": r"\emptyset ", "ℜ": r"\Re ", "ℑ": r"\Im ",
}

UNICODE_SUPERSCRIPTS = {
    "⁰": "0", "¹": "1", "²": "2", "³": "3", "⁴": "4", "⁵": "5", "⁶": "6",
    "⁷": "7", "⁸": "8", "⁹": "9", "⁺": "+", "⁻": "-", "⁼": "=",
    "⁽": "(", "⁾": ")", "ⁿ": "n", "ⁱ": "i", "ᵃ": "a", "ᵇ": "b", "ᶜ": "c",
    "ᵈ": "d", "ᵉ": "e", "ᶠ": "f", "ᵍ": "g", "ʰ": "h", "ʲ": "j", "ᵏ": "k",
    "ˡ": "l", "ᵐ": "m", "ᵒ": "o", "ᵖ": "p", "ʳ": "r", "ˢ": "s", "ᵗ": "t",
    "ᵘ": "u", "ᵛ": "v", "ʷ": "w", "ˣ": "x", "ʸ": "y", "ᶻ": "z",
}
UNICODE_SUBSCRIPTS = {
    "₀": "0", "₁": "1", "₂": "2", "₃": "3", "₄": "4", "₅": "5", "₆": "6",
    "₇": "7", "₈": "8", "₉": "9", "₊": "+", "₋": "-", "₌": "=",
    "₍": "(", "₎": ")", "ₐ": "a", "ₑ": "e", "ₒ": "o", "ₓ": "x", "ₔ": "e",
    "ₕ": "h", "ₖ": "k", "ₗ": "l", "ₘ": "m", "ₙ": "n", "ₚ": "p", "ₛ": "s",
    "ₜ": "t",
}
UNICODE_FRACTIONS = {
    "½": ("1", "2"), "⅓": ("1", "3"), "⅔": ("2", "3"), "¼": ("1", "4"),
    "¾": ("3", "4"), "⅕": ("1", "5"), "⅖": ("2", "5"), "⅗": ("3", "5"),
    "⅘": ("4", "5"), "⅙": ("1", "6"), "⅚": ("5", "6"), "⅛": ("1", "8"),
    "⅜": ("3", "8"), "⅝": ("5", "8"), "⅞": ("7", "8"),
}

# Names that are control words only; used for \begin{...} handling
ALPHABETIC = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ")


def strip_math_delimiters(source: str) -> Tuple[str, bool]:
    """Strip one layer of ``$...$``, ``$$...$$``, ``\\(...\\)`` or ``\\[...\\]``.

    Returns ``(source, display)``.  Only strips when the delimiters wrap the
    entire (stripped) input, so ``$a$ + $b$`` is left untouched.
    """
    s = source.strip()
    display = False
    if s.startswith("$$") and s.endswith("$$") and len(s) >= 4:
        inner = s[2:-2]
        if "$$" not in inner:
            return inner.strip(), True
    if s.startswith("$") and s.endswith("$") and len(s) >= 2:
        inner = s[1:-1]
        if "$" not in inner.replace(r"\$", ""):
            return inner.strip(), False
    if s.startswith(r"\(") and s.endswith(r"\)") and len(s) >= 4:
        return s[2:-2].strip(), False
    if s.startswith(r"\[") and s.endswith(r"\]") and len(s) >= 4:
        return s[2:-2].strip(), True
    return s, display


class Tokenizer:
    def __init__(self, source: str, *, max_len: int = MAX_INPUT_LEN):
        if len(source) > max_len:
            raise ValueError(f"input too long: {len(source)} > {max_len}")
        self.src = source
        self.n = len(source)
        self.i = 0
        self.tokens: List[Token] = []
        self.warnings: List[str] = []

    # -- low level helpers -------------------------------------------------
    def _emit(self, kind: str, value: str = "", pos: Optional[int] = None) -> None:
        self.tokens.append(Token(kind, value, self.i if pos is None else pos))

    def _skip_ws(self) -> None:
        while self.i < self.n and self.src[self.i] in " \t\r\n":
            self.i += 1

    def _read_raw_group(self) -> Optional[str]:
        """Read a balanced ``{...}`` group raw (without outer braces)."""
        save = self.i
        self._skip_ws()
        if self.i >= self.n or self.src[self.i] != "{":
            self.i = save
            return None
        start = self.i
        depth = 0
        i = self.i
        out: List[str] = []
        while i < self.n:
            ch = self.src[i]
            if ch == "\\" and i + 1 < self.n:
                out.append(ch)
                out.append(self.src[i + 1])
                i += 2
                continue
            if ch == "{":
                depth += 1
                if depth > 1:
                    out.append(ch)
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    self.i = i + 1
                    return "".join(out)
                out.append(ch)
            else:
                out.append(ch)
            i += 1
        self.warnings.append(f"unclosed brace group starting at position {start}")
        self.i = self.n
        return "".join(out)

    # -- main loop ---------------------------------------------------------
    def tokenize(self) -> List[Token]:
        src = self.src
        while self.i < self.n:
            ch = src[self.i]
            pos = self.i
            if ch in " \t\r\n\u2061\u2062\u2063\u2064\u200b\u200c\u200d\ufeff":
                self.i += 1
                continue
            if ch == "%":
                while self.i < self.n and src[self.i] != "\n":
                    self.i += 1
                continue
            if ch == "\\":
                self._tokenize_command()
                continue
            if ch == "{":
                self.i += 1
                self._emit("lbrace", "{", pos)
                continue
            if ch == "}":
                self.i += 1
                self._emit("rbrace", "}", pos)
                continue
            if ch == "^":
                self.i += 1
                self._emit("sup", "^", pos)
                continue
            if ch == "_":
                self.i += 1
                self._emit("sub", "_", pos)
                continue
            if ch == "&":
                self.i += 1
                self._emit("amp", "&", pos)
                continue
            if ch == "~":
                self.i += 1
                self._emit("space", "space", pos)
                continue
            if ch == "'":
                j = self.i
                count = 0
                while j < self.n and src[j] == "'":
                    count += 1
                    j += 1
                self.i = j
                self._emit("prime", str(count), pos)
                continue
            if ch == "#":
                self.i += 1
                self._emit("hash", "#", pos)
                continue
            if ch == "$":
                # stray math shift inside math: treat as error marker and skip
                self.warnings.append(f"unexpected '$' at position {pos} ignored")
                self.i += 1
                continue
            if ("0" <= ch <= "9") or (ch == "." and self.i + 1 < self.n and "0" <= src[self.i + 1] <= "9"):
                j = self.i
                while j < self.n and "0" <= src[j] <= "9":
                    j += 1
                if j < self.n and src[j] == "." and j + 1 < self.n and "0" <= src[j + 1] <= "9":
                    j += 1
                    while j < self.n and "0" <= src[j] <= "9":
                        j += 1
                self.i = j
                self._emit("number", src[pos:j], pos)
                continue
            if ch in ALPHABETIC:
                self.i += 1
                self._emit("letter", ch, pos)
                continue
            if ch in UNICODE_GREEK:
                self.i += 1
                self._emit("cmd", UNICODE_GREEK[ch], pos)
                continue
            if ch in UNICODE_SUPERSCRIPTS:
                self._tokenize_script_run(UNICODE_SUPERSCRIPTS, "sup", pos)
                continue
            if ch in UNICODE_SUBSCRIPTS:
                self._tokenize_script_run(UNICODE_SUBSCRIPTS, "sub", pos)
                continue
            if ch in UNICODE_FRACTIONS:
                a, b = UNICODE_FRACTIONS[ch]
                self.i += 1
                self._emit("fracchar", a + "/" + b, pos)
                continue
            if ch in UNICODE_SYMBOLS:
                repl = UNICODE_SYMBOLS[ch]
                self.i += 1
                self._tokenize_fragment(repl, pos)
                continue
            if ch in "+-*/=<>!(),;:|.[]?":
                self.i += 1
                self._emit("char", ch, pos)
                continue
            # Unknown unicode / other character: keep as a literal symbol.
            self.i += 1
            if ch.isalpha():
                self._emit("letter", ch, pos)
            else:
                self._emit("char", ch, pos)
        self._emit("eof", "", self.n)
        return self.tokens

    def _tokenize_fragment(self, fragment: str, pos: int) -> None:
        """Tokenize a replacement fragment and append its tokens (no EOF)."""
        sub = Tokenizer(fragment, max_len=len(fragment) + 10)
        toks = sub.tokenize()
        for t in toks:
            if t.kind == "eof":
                continue
            self.tokens.append(Token(t.kind, t.value, pos))
        self.warnings.extend(sub.warnings)

    def _tokenize_script_run(self, table: Dict[str, str], kind: str, pos: int) -> None:
        chars: List[str] = []
        while self.i < self.n and self.src[self.i] in table:
            chars.append(table[self.src[self.i]])
            self.i += 1
        text = "".join(chars)
        self._emit(kind, "^" if kind == "sup" else "_", pos)
        if len(text) == 1 and text.isdigit():
            self._emit("number", text, pos)
        else:
            self._emit("lbrace", "{", pos)
            self._tokenize_fragment(text, pos)
            self._emit("rbrace", "}", pos)

    def _tokenize_command(self) -> None:
        src = self.src
        pos = self.i
        self.i += 1  # skip backslash
        if self.i >= self.n:
            self.warnings.append(f"dangling backslash at position {pos}")
            self._emit("error", "\\", pos)
            return
        ch = src[self.i]
        if ch in ALPHABETIC:
            j = self.i
            while j < self.n and src[j] in ALPHABETIC:
                j += 1
            name = src[self.i:j]
            self.i = j
            # starred operatorname
            if name == "operatorname" and self.i < self.n and src[self.i] == "*":
                self.i += 1
                name = "operatorname*"
            if ("\\" + name) in A.SPACE_COMMANDS and name not in ("hspace", "kern", "mkern"):
                self._emit("space", A.SPACE_COMMANDS["\\" + name], pos)
                return
            if name in ("Big", "big", "bigg", "Bigg", "Bigl", "bigl", "Biggl",
                        "biggl", "Bigr", "bigr", "Biggr", "biggr", "Bigm", "bigm"):
                self._emit("sizer", name, pos)
                return
            if name in ("displaystyle", "textstyle", "scriptstyle", "scriptscriptstyle"):
                self._emit("displaystyle" if name == "displaystyle" else "stylehint", name, pos)
                return
            if name in ("limits", "nolimits"):
                self._emit(name, name, pos)
                return
            if name in RAW_COMMANDS_1:
                self._emit("cmd", name, pos)
                raw = self._read_raw_group()
                if raw is not None:
                    self._emit("rawarg", raw, pos)
                else:
                    self.warnings.append(f"command \\{name} without braced argument at position {pos}")
                return
            if name in RAW_COMMANDS_2:
                self._emit("cmd", name, pos)
                for _ in range(2):
                    raw = self._read_raw_group()
                    if raw is not None:
                        self._emit("rawarg", raw, pos)
                return
            self._emit("cmd", name, pos)
            return
        # control symbol
        self.i += 1
        raw = "\\" + ch
        if ch == "\\":
            self._emit("rowbreak", "\\\\", pos)
            return
        if raw in A.SPACE_COMMANDS:
            self._emit("space", A.SPACE_COMMANDS[raw], pos)
            return
        if ch in "{}%$&#_":
            self._emit("cmdsym", ch, pos)
            return
        if ch in ",;:!> ":
            self._emit("space", A.SPACE_COMMANDS.get(raw, "space"), pos)
            return
        self._emit("cmdsym", ch, pos)


def tokenize(source: str) -> Tuple[List[Token], List[str]]:
    """Tokenize ``source``; returns ``(tokens, warnings)``."""
    tok = Tokenizer(source)
    tokens = tok.tokenize()
    return tokens, tok.warnings


def tokens_to_source(tokens: List[Token]) -> str:
    """Reconstruct an approximate LaTeX source from tokens (debug/macros)."""
    out: List[str] = []
    prev_word = False
    for t in tokens:
        if t.kind == "eof":
            continue
        if t.kind == "cmd":
            piece = "\\" + t.value
            if prev_word:
                out.append(" ")
            out.append(piece)
            prev_word = True
            continue
        if t.kind == "cmdsym":
            piece = "\\" + t.value
        elif t.kind == "char":
            piece = t.value
        elif t.kind == "letter":
            piece = t.value
        elif t.kind == "number":
            piece = t.value
        elif t.kind == "rawarg":
            piece = "{" + t.value + "}"
        elif t.kind == "lbrace":
            piece = "{"
        elif t.kind == "rbrace":
            piece = "}"
        elif t.kind == "sup":
            piece = "^"
        elif t.kind == "sub":
            piece = "_"
        elif t.kind == "amp":
            piece = "&"
        elif t.kind == "rowbreak":
            piece = r"\\"
        elif t.kind == "prime":
            piece = "'" * int(t.value or "1")
        elif t.kind == "space":
            piece = " "
        elif t.kind == "fracchar":
            a, b = t.value.split("/")
            piece = r"\frac{" + a + "}{" + b + "}"
        elif t.kind == "sizer":
            piece = "\\" + t.value + " "
        elif t.kind == "displaystyle":
            piece = r"\displaystyle "
        elif t.kind == "stylehint":
            piece = "\\" + t.value + " "
        elif t.kind == "limits":
            piece = r"\limits "
        elif t.kind == "nolimits":
            piece = r"\nolimits "
        else:
            piece = t.value
        if prev_word and piece and piece[0].isalpha() and not piece.startswith("\\"):
            out.append(" ")
        out.append(piece)
        prev_word = t.kind == "cmd" and (not piece or piece[-1].isalpha())
    return "".join(out)
