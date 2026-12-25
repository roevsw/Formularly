#!/usr/bin/env python3
"""Build static data files for the equation editor.

Outputs:
  app/data/symbols.json       searchable Unicode math/chemistry symbol database
  app/data/font-metrics.json  glyph advances and OpenType MATH constants from STIX
  app/data/equations.json     curated + generated equation library
  app/data/templates.json     template/embellishment catalogue metadata
  data/presets/*.eqp          EQP preference presets (original values)
"""
from __future__ import annotations

import json
import math
import re
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP_DATA = ROOT / "app" / "data"
PRESETS = ROOT / "data" / "presets"
FONT = ROOT / "app" / "assets" / "fonts" / "STIXTwoMath-Regular.ttf"

APP_DATA.mkdir(parents=True, exist_ok=True)
PRESETS.mkdir(parents=True, exist_ok=True)


def write_text_lf(path: Path, text: str) -> None:
    """Write UTF-8 text with LF line endings on every platform.

    ``Path.write_text`` opens in text mode and translates ``\n`` to the
    system line separator (``\r\n`` on Windows), which changed the published
    data files. Writing the exact UTF-8 bytes keeps Linux and Windows output
    byte-identical.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))

# ---------------------------------------------------------------------------
# Unicode maths blocks (plus useful neighbours)
# ---------------------------------------------------------------------------
BLOCKS = [
    ("Greek and Coptic", 0x0370, 0x03FF, "greek"),
    ("General Punctuation", 0x2000, 0x206F, "punctuation"),
    ("Superscripts and Subscripts", 0x2070, 0x209F, "scripts"),
    ("Letterlike Symbols", 0x2100, 0x214F, "letterlike"),
    ("Number Forms", 0x2150, 0x218F, "numbers"),
    ("Arrows", 0x2190, 0x21FF, "arrows"),
    ("Mathematical Operators", 0x2200, 0x22FF, "operators"),
    ("Miscellaneous Technical", 0x2300, 0x23FF, "technical"),
    ("Enclosed Alphanumerics", 0x2460, 0x24FF, "numbers"),
    ("Geometric Shapes", 0x25A0, 0x25FF, "geometry"),
    ("Miscellaneous Symbols", 0x2600, 0x26FF, "symbols"),
    ("Dingbats", 0x2700, 0x27BF, "dingbats"),
    ("Miscellaneous Mathematical Symbols-A", 0x27C0, 0x27EF, "math-a"),
    ("Supplemental Arrows-A", 0x27F0, 0x27FF, "arrows"),
    ("Braille Patterns", 0x2800, 0x28FF, "braille"),
    ("Supplemental Arrows-B", 0x2900, 0x297F, "arrows"),
    ("Miscellaneous Mathematical Symbols-B", 0x2980, 0x29FF, "math-b"),
    ("Supplemental Mathematical Operators", 0x2A00, 0x2AFF, "operators"),
    ("Miscellaneous Symbols and Arrows", 0x2B00, 0x2BFF, "arrows"),
    ("Mathematical Alphanumeric Symbols", 0x1D400, 0x1D7FF, "alphanumeric"),
]

LATEX_TABLE = r"""
# Greek
alpha α
beta β
gamma γ
delta δ
epsilon ε
varepsilon ε
zeta ζ
eta η
theta θ
vartheta ϑ
iota ι
kappa κ
varkappa ϰ
lambda λ
mu μ
nu ν
xi ξ
omicron ο
pi π
varpi ϖ
rho ρ
varrho ϱ
sigma σ
varsigma ς
tau τ
upsilon υ
phi φ
varphi φ
chi χ
psi ψ
omega ω
Alpha Α
Beta Β
Gamma Γ
Delta Δ
Epsilon Ε
Zeta Ζ
Eta Η
Theta Θ
Iota Ι
Kappa Κ
Lambda Λ
Mu Μ
Nu Ν
Xi Ξ
Omicron Ο
Pi Π
Rho Ρ
Sigma Σ
Tau Τ
Upsilon Υ
Phi Φ
Chi Χ
Psi Ψ
Omega Ω
digamma ϝ
Digamma Ϝ
# Binary operators
pm ±
mp ∓
times ×
div ÷
cdot ⋅
centerdot ⋅
ast ∗
star ⋆
circ ∘
bullet ∙
oplus ⊕
ominus ⊖
otimes ⊗
oslash ⊘
odot ⊙
circledast ⊛
circledcirc ⊚
circleddash ⊝
dagger †
ddagger ‡
amalg ⨿
cap ∩
cup ∪
uplus ⊎
sqcap ⊓
sqcup ⊔
vee ∨
wedge ∧
lor ∨
land ∧
setminus ∖
smallsetminus ∖
wr ≀
diamond ⋄
Diamond ◇
bigtriangleup △
bigtriangledown ▽
triangleleft ◁
triangleright ▷
lhd ◁
rhd ▷
unlhd ⊴
unrhd ⊵
dotplus ∔
ltimes ⋉
rtimes ⋊
leftthreetimes ⋋
rightthreetimes ⋌
curlyvee ⋎
curlywedge ⋗
barwedge ⊼
veebar ⊻
doublebarwedge ⩞
Cap ⋒
Cup ⋓
boxplus ⊞
boxminus ⊟
boxtimes ⊠
boxdot ⊡
divideontimes ⋇
intercal ⊺
# Relations
le ≤
leq ≤
ge ≥
geq ≥
ne ≠
neq ≠
equiv ≡
sim ∼
simeq ≃
approx ≈
cong ≅
propto ∝
lesssim ≲
gtrsim ≳
ll ≪
gg ≫
prec ≺
succ ≻
preceq ⪯
succeq ⪰
subset ⊂
supset ⊃
subseteq ⊆
supseteq ⊇
nsubseteq ⊈
nsupseteq ⊉
subsetneq ⊊
supsetneq ⊋
sqsubset ⊏
sqsupset ⊐
sqsubseteq ⊑
sqsupseteq ⊒
in ∈
ni ∋
owns ∋
notin ∉
vdash ⊢
dashv ⊣
models ⊨
vDash ⊨
Vdash ⊩
Vvdash ⊪
nvdash ⊬
nvDash ⊭
triangleleft ◁
triangleright ▷
bowtie ⋈
smile ⌣
frown ⌢
asymp ≍
doteq ≐
doteqdot ≑
fallingdotseq ≒
risingdotseq ≓
triangleq ≜
circeq ≗
eqcirc ≖
perp ⊥
parallel ∥
mid ∣
nmid ∤
shortmid ∣
shortparallel ∥
nparallel ∦
between ≬
pitchfork ⋔
therefore ∴
because ∵
# Arrows
to →
rightarrow →
leftarrow ←
gets ←
leftrightarrow ↔
Rightarrow ⇒
Leftarrow ⇐
Leftrightarrow ⇔
implies ⇒
impliedby ⇐
iff ⇔
mapsto ↦
longmapsto ⟼
hookrightarrow ↪
hookleftarrow ↩
twoheadrightarrow ↠
twoheadleftarrow ↞
rightharpoonup ⇀
rightharpoondown ⇁
leftharpoonup ↼
leftharpoondown ↽
rightleftharpoons ⇌
leftrightharpoons ⇋
uparrow ↑
downarrow ↓
updownarrow ↕
Uparrow ⇑
Downarrow ⇓
Updownarrow ⇕
nearrow ↗
searrow ↘
swarrow ↙
nwarrow ↖
rightarrowtail ↣
leftarrowtail ↢
rightsquigarrow ⇝
leadsto ⇝
longrightarrow ⟶
longleftarrow ⟵
longleftrightarrow ⟷
Longrightarrow ⟹
Longleftarrow ⟸
Longleftrightarrow ⟺
implies ⟹
impliedby ⟸
nrightarrow ↛
nleftarrow ↚
nleftrightarrow ↮
nRightarrow ⇏
nLeftarrow ⇍
nLeftrightarrow ⇎
curvearrowright ↷
curvearrowleft ↶
circlearrowright ↻
circlearrowleft ↺
Rsh ↱
Lsh ↰
# Miscellaneous / letterlike
infty ∞
partial ∂
nabla ∇
hbar ℏ
ell ℓ
wp ℘
Re ℜ
Im ℑ
aleph ℵ
beth ℶ
gimel ℷ
daleth ℸ
emptyset ∅
varnothing ∅
forall ∀
exists ∃
nexists ∄
neg ¬
lnot ¬
top ⊤
bot ⊥
angle ∠
measuredangle ∡
sphericalangle ∢
triangle △
vartriangle △
square □
Box □
blacksquare ■
lozenge ◊
blacklozenge ✦
bigstar ★
clubsuit ♣
diamondsuit ♢
heartsuit ♡
spadesuit ♠
flat ♭
natural ♮
sharp ♯
prime ′
backprime ‵
dots …
ldots …
cdots ⋯
vdots ⋮
ddots ⋱
checkmark ✓
maltese ✠
copyright ©
registered ®
trademark ™
degree °
celsius ℃
micro µ
ohm Ω
angstrom Å
planck ℎ
ell ℓ
imath ı
jmath ȷ
# Big operators
sum ∑
prod ∏
coprod ∐
int ∫
iint ∬
iiint ∭
iiiint ⨌
oint ∮
oiint ∯
oiiint ∰
bigcup ⋃
bigcap ⋂
bigvee ⋁
bigwedge ⋀
bigoplus ⨁
bigotimes ⨂
bigodot ⨀
biguplus ⨄
bigsqcup ⨆
# Delimiters
lbrace {
rbrace }
langle ⟨
rangle ⟩
lfloor ⌊
rfloor ⌋
lceil ⌈
rceil ⌉
lvert |
rvert |
lVert ‖
rVert ‖
lgroup ⟮
rgroup ⟯
lmoustache ⎰
rmoustache ⎱
lbrack [
rbrack ]
vert |
Vert ‖
backslash \
lBrack ⟦
rBrack ⟧
lAngle ⟨
rAngle ⟩
llbracket ⟦
rrbracket ⟧
# Spaces / punctuation
quad  
qquad  
enspace  
thinspace  
medspace  
thickspace  
negthinspace ​
prime ′
second ″
third ‴
# Chemistry
bond —
dashbond —
doublebond ═
triplebond ≡
equilibrium ⇌
arrow →
uparrow ↑
downarrow ↓
hydrate ·
radical ·
standard °
transition ‡
# Music
quarternote ♩
eighthnote ♪
beamedeighthnotes ♫
beamedsixteenthnotes ♬
flat ♭
natural ♮
sharp ♯
# Letterlike / double-struck / script / fraktur
C ℂ
H ℍ
N ℕ
P ℙ
Q ℚ
R ℝ
Z ℤ
A 𝒜
B ℬ
C ℂ
E ℰ
F ℱ
G 𝒢
H ℋ
I ℐ
L ℒ
M ℳ
R ℛ
B 𝔅
C ℭ
H ℌ
I ℑ
R ℜ
Z ℨ
"""

# Spaces in the table above use visible Unicode space characters. Normalise
# LaTeX spacing commands to canonical characters accepted by the editor.
LATEX_SPACE_CANON = {
    "\u2001": "\u2003",  # em quad for \quad
    "\u2002": "\u2002",  # en space
    "\u2009": "\u2009",  # thin
    "\u2005": "\u2005",  # four-per-em
    "\u205f": "\u205f",  # medium mathematical space
    "\u200b": "\u200b",  # zero width / negative handled by parser
}

# Additional aliases not naturally expressed in the line table.
EXTRA_LATEX = {
    "\\!": "\u200b",
    "\\,": "\u2009",
    "\\:": "\u2005",
    "\\;": "\u2004",
    "\\>": "\u2005",
    "\\ ": "\u00a0",
    "\\quad": "\u2003",
    "\\qquad": "\u2003\u2003",
    "\\frac": None,  # structural command, not a symbol
    "\\lbrace": "{",
    "\\rbrace": "}",
    "\\vert": "|",
    "\\Vert": "‖",
    "\\|": "‖",
    "\\_": "_",
    "\\%": "%",
    "\\&": "&",
    "\\#": "#",
    "\\$": "$",
    "\\{": "{",
    "\\}": "}",
    "\\in": "∈",
    "\\ni": "∋",
    "\\notin": "∉",
    "\\not": None,
    "\\cdot": "⋅",
    "\\cdots": "⋯",
    "\\ldots": "…",
    "\\dots": "…",
    "\\partial": "∂",
    "\\infty": "∞",
    "\\to": "→",
    "\\rightarrow": "→",
    "\\leftarrow": "←",
    "\\leftrightarrow": "↔",
    "\\Rightarrow": "⇒",
    "\\Leftarrow": "⇐",
    "\\Leftrightarrow": "⇔",
    "\\sum": "∑",
    "\\prod": "∏",
    "\\int": "∫",
    "\\oint": "∮",
    "\\iint": "∬",
    "\\iiint": "∭",
    "\\nabla": "∇",
    "\\pm": "±",
    "\\mp": "∓",
    "\\times": "×",
    "\\div": "÷",
    "\\le": "≤",
    "\\leq": "≤",
    "\\ge": "≥",
    "\\geq": "≥",
    "\\ne": "≠",
    "\\neq": "≠",
    "\\approx": "≈",
    "\\equiv": "≡",
    "\\sim": "∼",
    "\\simeq": "≃",
    "\\propto": "∝",
    "\\in": "∈",
    "\\subset": "⊂",
    "\\subseteq": "⊆",
    "\\supset": "⊃",
    "\\supseteq": "⊇",
    "\\cup": "∪",
    "\\cap": "∩",
    "\\forall": "∀",
    "\\exists": "∃",
    "\\neg": "¬",
    "\\land": "∧",
    "\\lor": "∨",
    "\\sqrt": None,
    "\\left": None,
    "\\right": None,
    "\\begin": None,
    "\\end": None,
    "\\text": None,
    "\\mathrm": None,
    "\\mathbf": None,
    "\\mathbb": None,
    "\\mathcal": None,
    "\\mathfrak": None,
    "\\mathsf": None,
    "\\mathtt": None,
    "\\mathit": None,
    "\\operatorname": None,
    "\\sin": None,
    "\\cos": None,
    "\\tan": None,
    "\\log": None,
    "\\ln": None,
    "\\lim": None,
    "\\max": None,
    "\\min": None,
    "\\sup": None,
    "\\inf": None,
    "\\det": None,
    "\\exp": None,
}

# Greek command aliases inherit unicode names; build alias index.
def parse_latex_table(text: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        cmd, ch = parts[0], parts[1]
        if not cmd.startswith("\\"):
            cmd = "\\" + cmd
        if ch in LATEX_SPACE_CANON:
            ch = LATEX_SPACE_CANON[ch]
        out.setdefault(ch, [])
        if cmd not in out[ch]:
            out[ch].append(cmd)
    return out


CHAR_LATEX = parse_latex_table(LATEX_TABLE)


def tags_for(ch: str, name: str, block_tag: str) -> list[str]:
    tags = {block_tag}
    low = name.lower()
    keyword_tags = {
        "arrow": "arrows",
        "integral": "calculus",
        "sum": "calculus",
        "product": "calculus",
        "greek": "greek",
        "greek": "greek",
        "musical": "music",
        "music": "music",
        "circle": "geometry",
        "triangle": "geometry",
        "square": "geometry",
        "angle": "geometry",
        "parallel": "geometry",
        "perpendicular": "geometry",
        "element": "set-theory",
        "subset": "set-theory",
        "superset": "set-theory",
        "union": "set-theory",
        "intersection": "set-theory",
        "logical": "logic",
        "turnstile": "logic",
        "therefore": "logic",
        "because": "logic",
        "equilibrium": "chemistry",
        "planc": "physics",
        "ohm": "physics",
        "angstrom": "physics",
        "degree": "units",
        "micro": "units",
        "blackboard": "number-systems",
        "double-struck": "number-systems",
        "fraktur": "number-systems",
        "script": "number-systems",
    }
    for needle, tag in keyword_tags.items():
        if needle in low:
            tags.add(tag)
    if 0x1D400 <= ord(ch) <= 0x1D7FF:
        tags.add("alphanumeric")
        if "BOLD" in name:
            tags.add("bold")
        if "ITALIC" in name:
            tags.add("italic")
        if "DOUBLE-STRUCK" in name:
            tags.add("double-struck")
        if "FRAKTUR" in name:
            tags.add("fraktur")
        if "SCRIPT" in name:
            tags.add("script")
        if "SANS-SERIF" in name:
            tags.add("sans-serif")
        if "MONOSPACE" in name:
            tags.add("monospace")
    return sorted(tags)


def build_symbols() -> dict:
    symbols: list[dict] = []
    seen: set[str] = set()
    for block_name, start, end, block_tag in BLOCKS:
        for cp in range(start, end + 1):
            ch = chr(cp)
            if ch in seen:
                continue
            name = unicodedata.name(ch, "")
            if not name:
                continue
            cat = unicodedata.category(ch)
            # Keep printable graphic characters and explicit spaces; drop control/format chars.
            if cat in {"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"}:
                continue
            if block_name == "General Punctuation" and cat.startswith("Z") and cp not in {
                0x2000, 0x2001, 0x2002, 0x2003, 0x2004, 0x2005, 0x2006, 0x2007, 0x2008, 0x2009, 0x200A, 0x202F, 0x205F
            }:
                continue
            if block_name == "General Punctuation" and 0x200B <= cp <= 0x200F:
                continue
            if block_name == "General Punctuation" and 0x202A <= cp <= 0x202E:
                continue
            if block_name == "General Punctuation" and 0x2060 <= cp <= 0x206F:
                if cp not in {0x2061, 0x2062, 0x2063, 0x2064}:
                    continue
            if block_name == "Miscellaneous Technical" and cp not in range(0x2308, 0x230C) and cp not in range(0x2320, 0x232B) and cp not in range(0x239B, 0x23B4) and cp != 0x23D0:
                # Treat this block as supplemental: keep common math brackets and large operators.
                if cp not in {0x231C, 0x231D, 0x231E, 0x231F, 0x2329, 0x232A, 0x23B0, 0x23B1}:
                    continue
            if block_name == "Braille Patterns":
                continue
            latex = sorted(set(CHAR_LATEX.get(ch, [])))
            # Inverse extra aliases
            for cmd, val in EXTRA_LATEX.items():
                if val == ch and cmd not in latex:
                    latex.append(cmd)
            tags = tags_for(ch, name, block_tag)
            entry = {
                "char": ch,
                "codePoint": f"U+{cp:04X}",
                "name": name.title() if block_name == "Mathematical Alphanumeric Symbols" else name,
                "block": block_name,
                "category": cat,
                "latex": latex,
                "tags": tags,
            }
            if 0x1D400 <= cp <= 0x1D7FF:
                entry["description"] = name.replace("MATHEMATICAL ", "").replace("_", " ").title()
            else:
                entry["description"] = name.replace("-", " ").capitalize()
            symbols.append(entry)
            seen.add(ch)

    # Ensure every LaTeX alias target exists even if outside the blocks above.
    for cmd, ch in EXTRA_LATEX.items():
        if not ch or ch in seen or len(ch) != 1:
            continue
        cp = ord(ch)
        name = unicodedata.name(ch, f"Character {ch}")
        entry = {
            "char": ch,
            "codePoint": f"U+{cp:04X}",
            "name": name,
            "block": "Curated",
            "category": unicodedata.category(ch),
            "latex": [cmd],
            "tags": ["curated"],
            "description": name.replace("-", " ").capitalize(),
        }
        symbols.append(entry)
        seen.add(ch)

    # Add curated space entries
    space_entries = [
        ("\u2009", "THIN SPACE", "thin space (3/18 em)", "space"),
        ("\u2005", "FOUR-PER-EM SPACE", "medium space (4/18 em)", "space"),
        ("\u2004", "THREE-PER-EM SPACE", "thick space (5/18 em)", "space"),
        ("\u2003", "EM SPACE", "quad space (1 em)", "space"),
        ("\u2002", "EN SPACE", "en space (0.5 em)", "space"),
        ("\u205f", "MEDIUM MATHEMATICAL SPACE", "medium mathematical space", "space"),
        ("\u200b", "ZERO WIDTH SPACE", "negative thin space / zero-width break", "space"),
    ]
    for ch, name, desc, tag in space_entries:
        if ch not in seen:
            symbols.append({
                "char": ch, "codePoint": f"U+{ord(ch):04X}", "name": name,
                "block": "Spaces", "category": "Zs", "latex": sorted(CHAR_LATEX.get(ch, [])),
                "tags": [tag], "description": desc,
            })
            seen.add(ch)
    symbols.sort(key=lambda s: ord(s["char"]))
    aliases: dict[str, str] = {}
    for s in symbols:
        for cmd in s["latex"]:
            aliases.setdefault(cmd, s["char"])
    return {"version": 1, "unicodeVersion": unicodedata.unidata_version, "count": len(symbols), "blocks": [
        {"name": n, "start": f"U+{a:04X}", "end": f"U+{b:04X}", "tag": t} for n, a, b, t in BLOCKS
    ], "symbols": symbols, "latexAliases": aliases}


def build_font_metrics(symbols: dict) -> dict:
    from fontTools.ttLib import TTFont

    font = TTFont(FONT)
    upm = font["head"].unitsPerEm
    cmap = font.getBestCmap()
    hmtx = font["hmtx"].metrics
    metrics: dict[str, float] = {}

    def add(cp: int):
        glyph = cmap.get(cp)
        if glyph is None:
            return
        adv = hmtx[glyph][0]
        metrics[str(cp)] = round(adv / upm, 4)

    for cp in list(range(32, 127)) + list(range(0xA0, 0x100)) + list(range(0x370, 0x400)) + list(range(0x2000, 0x2070)):
        add(cp)
    for s in symbols["symbols"]:
        add(ord(s["char"]))
    # Extra math alphanumerics and common fallbacks
    for cp in range(0x1D400, 0x1D800):
        add(cp)

    # Ink boxes (em, y-up) and italic corrections (em) for the same glyphs.
    # Placement code uses them to keep limits, scripts and parentheses clear
    # of the actual glyph ink instead of guessing from advances alone.
    ink: dict[str, list[float]] = {}
    italic: dict[str, float] = {}
    glyf = font["glyf"] if "glyf" in font else None
    for key in metrics:
        cp = int(key)
        glyph = cmap.get(cp)
        if glyph is None:
            continue
        if glyf is not None:
            g = glyf[glyph]
            if getattr(g, "numberOfContours", 0) != 0 and hasattr(g, "xMin"):
                ink[key] = [round(g.xMin / upm, 4), round(g.yMin / upm, 4), round(g.xMax / upm, 4), round(g.yMax / upm, 4)]
            else:
                ink[key] = [0.0, 0.0, 0.0, 0.0]
    if "MATH" in font:
        info = font["MATH"].table.MathGlyphInfo
        italics = getattr(info, "MathItalicsCorrectionInfo", None)
        if italics is not None:
            coverage = italics.Coverage.glyphs
            values = italics.ItalicsCorrection
            index = {name: i for i, name in enumerate(coverage)}
            for key in metrics:
                glyph = cmap.get(int(key))
                i = index.get(glyph)
                if i is not None:
                    value = values[i].Value / upm
                    if value:
                        italic[key] = round(value, 4)

    constants = {}
    if "MATH" in font:
        mc = font["MATH"].table.MathConstants
        for key in [
            "AxisHeight", "FractionRuleThickness", "SuperscriptShiftUp", "SuperscriptShiftUpCramped",
            "SubscriptShiftDown", "SubSuperscriptGapMin", "RadicalRuleThickness", "RadicalVerticalGap",
            "RadicalDisplayStyleVerticalGap", "RadicalExtraAscender", "AccentBaseHeight", "FlattenedAccentBaseHeight",
            "DelimitedSubFormulaMinHeight", "DisplayOperatorMinHeight", "OverbarRuleThickness", "OverbarVerticalGap",
            "UnderbarRuleThickness", "UnderbarVerticalGap", "FractionNumeratorShiftUp", "FractionDenominatorShiftDown",
            "FractionNumeratorDisplayStyleShiftUp", "FractionDenominatorDisplayStyleShiftDown",
            "FractionNumeratorGapMin", "FractionDenominatorGapMin", "ScriptPercentScaleDown",
            "ScriptScriptPercentScaleDown", "SpaceAfterScript", "StackTopShiftUp", "StackBottomShiftDown",
            "StackGapMin", "UpperLimitGapMin", "LowerLimitGapMin", "UpperLimitBaselineRiseMin", "LowerLimitBaselineDropMin",
        ]:
            val = getattr(mc, key, None)
            if val is not None:
                constants[key] = round(val.Value / upm, 4) if hasattr(val, "Value") else float(val) / upm
    os2 = font["OS/2"]
    hhea = font["hhea"]
    out = {
        "font": "STIX Two Math",
        "unitsPerEm": upm,
        "ascent": round(hhea.ascent / upm, 4),
        "descent": round(abs(hhea.descent) / upm, 4),
        "xHeight": round(getattr(os2, "sxHeight", 450) / upm, 4),
        "capHeight": round(getattr(os2, "sCapHeight", 680) / upm, 4),
        "math": constants,
        "widths": metrics,
        "ink": ink,
        "italic": italic,
    }
    return out


def build_presets():
    base_spacing = {
        "LineSpacing": 150, "MatrixRowSpacing": 150, "MatrixColSpacing": 100,
        "SuperscriptHeight": 45, "SubscriptDepth": 25, "SubSupGap": 8,
        "LimHeight": 25, "LimDepth": 100, "LimLineSpacing": 100,
        "NumerHeight": 35, "DenomDepth": 100, "FractBarOver": 8,
        "FractBarThick": 5, "SubFractBarThick": 2.5, "FractGap": 8,
        "FenceOver": 8, "OperSpacing": 100, "NonOperSpacing": 100,
        "CharWidth": 0, "MinGap": 8, "VertRadGap": 17, "HorizRadGap": 8,
        "RadWidth": 100, "EmbellGap": 12.5, "PrimeHeight": 45,
        "BoxStrokeThick": 5, "StrikeThruThick": 5, "MatrixLineThick": 5,
        "RadStrokeThick": 5, "HorizFenceGap": 10,
    }
    families = {
        "Equa STIX 10": ("10 pt", "STIX Two Math", "STIX Two Text", 10),
        "Equa STIX 12": ("12 pt", "STIX Two Math", "STIX Two Text", 12),
        "Equa STIX 48": ("48 pt", "STIX Two Math", "STIX Two Text", 48),
        "Equa Latin Modern 10": ("10 pt", "Latin Modern Math", "Latin Modern Roman", 10),
        "Equa Latin Modern 12": ("12 pt", "Latin Modern Math", "Latin Modern Roman", 12),
        "Equa Serif 11": ("11 pt", "STIX Two Math", "Libertinus Serif", 11),
        "Equa Serif 12": ("12 pt", "STIX Two Math", "Libertinus Serif", 12),
        "Equa Serif 32": ("32 pt", "STIX Two Math", "Libertinus Serif", 32),
        "Equa Sans 11": ("11 pt", "STIX Two Math", "STIX Two Text", 11),
        "Equa Sans 12": ("12 pt", "STIX Two Math", "STIX Two Text", 12),
        "Equa Sans 32": ("32 pt", "STIX Two Math", "STIX Two Text", 32),
        "Equa Presentation 48": ("48 pt", "STIX Two Math", "STIX Two Text", 48),
    }
    for name, (full, math_font, text_font, size) in families.items():
        display = name.replace(" ", "_")
        if "Latin Modern" in name:
            display = "Latin_Modern_Math"
            math_font = "Latin Modern Math"
        elif "Serif" in name:
            display = "Libertinus_Serif"
        elif "Sans" in name:
            display = "STIX_Two_Text"
        elif "Presentation" in name:
            display = "STIX_Two_Text"
        else:
            display = "STIX_Two_Text"
        lines = [
            "; Open Equation Editor preference preset (EQP-compatible INI)",
            f"; Generated by scripts/build_data.py — {name}",
            "",
            "[Styles]",
            f"Text={text_font}",
            f"Function={math_font}",
            f"Variable={math_font},I",
            f"LCGreek={math_font},I",
            f"UCGreek={math_font}",
            f"Symbol={math_font}",
            f"Vector={math_font},B",
            f"Number={text_font}",
            "User1=DejaVu Sans Mono",
            f"User2={text_font}",
            f"MTExtra={math_font}",
            f"User3={display}",
            "",
            "[Sizes]",
            f"Full={full}",
            "Script=70 %",
            "ScriptScript=50 %",
            "Symbol=150 %",
            "SubSymbol=100 %",
            "User1=75 %",
            "User2=150 %",
            "SmallLargeIncr=1 pt",
            "",
            "[Spacing]",
        ]
        for k, v in base_spacing.items():
            suffix = " %" if k not in {"CharWidth"} else " %"
            lines.append(f"{k}={v}{suffix}")
        lines.append("")
        write_text_lf(PRESETS / f"{name}.eqp", "\n".join(lines))



# ---------------------------------------------------------------------------
# classic-style template toolbar catalogue
# ---------------------------------------------------------------------------

_INTEGRAL_SIGNS = [
    ("int", "∫", r"\int", "Integral"),
    ("iint", "∬", r"\iint", "Double integral"),
    ("iiint", "∭", r"\iiint", "Triple integral"),
    ("iiiint", "⨌", r"\iiiint", "Quadruple integral"),
    ("oint", "∮", r"\oint", "Contour integral"),
    ("oiint", "∯", r"\oiint", "Surface integral"),
    ("oiiint", "∰", r"\oiiint", "Volume integral"),
    ("cwint", "∱", r"\mathop{∱}", "Clockwise integral"),
    ("cwcontour", "∲", r"\mathop{∲}", "Clockwise contour integral"),
    ("ccwcontour", "∳", r"\mathop{∳}", "Counterclockwise contour integral"),
]

_NARY_OPERATOR_SIGNS = [
    ("prod", "∏", r"\prod", "Product"),
    ("coprod", "∐", r"\coprod", "Coproduct"),
    ("bigcup", "⋃", r"\bigcup", "Union"),
    ("bigcap", "⋂", r"\bigcap", "Intersection"),
    ("cup", "∪", r"\mathop{\cup}", "Set union"),
    ("cap", "∩", r"\mathop{\cap}", "Set intersection"),
    ("bigoplus", "⨁", r"\bigoplus", "Direct sum"),
    ("bigotimes", "⨂", r"\bigotimes", "Tensor product"),
    ("bigvee", "⋁", r"\bigvee", "Join"),
    ("bigwedge", "⋀", r"\bigwedge", "Meet"),
    ("biguplus", "⨄", r"\biguplus", "Multiset union"),
    ("bigsqcup", "⨆", r"\bigsqcup", "Disjoint union"),
]

_DELIM_LATEX = {
    "{": r"\{", "}": r"\}", "⟨": r"\langle", "⟩": r"\rangle", "‖": r"\|",
    "⌊": r"\lfloor", "⌋": r"\rfloor", "⌈": r"\lceil", "⌉": r"\rceil",
    "⟦": r"\llbracket", "⟧": r"\rrbracket",
}


def _delim_latex(ch: str) -> str:
    return _DELIM_LATEX.get(ch, ch)


def _nary_spec(tid, name, op, limits, has_sub=False, has_sup=False, integral=False, latex=""):
    props = {"op": op, "limits": limits}
    if integral:
        props["integral"] = True
    if has_sub:
        props["hasSub"] = True
    if has_sup:
        props["hasSup"] = True
    return {"id": tid, "name": name, "template": "nary", "props": props, "slots": 4, "latex": latex}


def _integral_variants():
    out = []
    for key, op, cmd, label in _INTEGRAL_SIGNS:
        if key == "int":
            # The four single-integral choices already exist in the palette.
            continue
        out.append(_nary_spec(f"{key}-none", f"{label} (no limits)", op, "auto", integral=True,
                              latex=f"{cmd} #1"))
        out.append(_nary_spec(f"{key}-lower", f"{label} (lower limit only)", op, "auto", has_sub=True,
                              integral=True, latex=f"{cmd}_{{#2}} #1"))
        out.append(_nary_spec(f"{key}-upper", f"{label} (upper limit only)", op, "auto", has_sup=True,
                              integral=True, latex=f"{cmd}^{{#3}} #1"))
        out.append(_nary_spec(f"{key}-beside", f"{label} (limits beside)", op, "scripts",
                              has_sub=True, has_sup=True, integral=True,
                              latex=f"{cmd}_{{#2}}^{{#3}} #1"))
        out.append(_nary_spec(f"{key}-lower-below", f"{label} (lower limit below)", op, "abovebelow",
                              has_sub=True, integral=True, latex=f"{cmd}\\limits_{{#2}} #1"))
        out.append(_nary_spec(f"{key}-upper-above", f"{label} (upper limit above)", op, "abovebelow",
                              has_sup=True, integral=True, latex=f"{cmd}\\limits^{{#3}} #1"))
        out.append(_nary_spec(f"{key}-abovebelow", f"{label} (limits above / below)", op, "abovebelow",
                              has_sub=True, has_sup=True, integral=True,
                              latex=f"{cmd}\\limits_{{#2}}^{{#3}} #1"))
    return out


def _operator_variants():
    out = []
    for key, op, cmd, label in _NARY_OPERATOR_SIGNS:
        out.append(_nary_spec(f"{key}-none", f"{label} (no limits)", op, "auto", latex=f"{cmd} #1"))
        out.append(_nary_spec(f"{key}-lower", f"{label} (lower limit only)", op, "auto", has_sub=True,
                              latex=f"{cmd}_{{#2}} #1"))
        out.append(_nary_spec(f"{key}-upper", f"{label} (upper limit only)", op, "auto", has_sup=True,
                              latex=f"{cmd}^{{#3}} #1"))
        out.append(_nary_spec(f"{key}-abovebelow", f"{label} (limits above / below)", op, "abovebelow",
                              has_sub=True, has_sup=True,
                              latex=f"{cmd}\\limits_{{#2}}^{{#3}} #1"))
        out.append(_nary_spec(f"{key}-beside", f"{label} (limits beside)", op, "scripts",
                              has_sub=True, has_sup=True,
                              latex=f"{cmd}\\nolimits_{{#2}}^{{#3}} #1"))
        out.append(_nary_spec(f"{key}-lower-beside", f"{label} (lower limit beside)", op, "scripts",
                              has_sub=True, latex=f"{cmd}\\nolimits_{{#2}} #1"))
        out.append(_nary_spec(f"{key}-upper-beside", f"{label} (upper limit beside)", op, "scripts",
                              has_sup=True, latex=f"{cmd}\\nolimits^{{#3}} #1"))
    return out


def _sum_variants():
    return [
        _nary_spec("sum-none", "Sum (no limits)", "∑", "auto", latex=r"\sum #1"),
        _nary_spec("sum-lower", "Sum (lower limit only)", "∑", "auto", has_sub=True, latex=r"\sum_{#2} #1"),
        _nary_spec("sum-upper", "Sum (upper limit only)", "∑", "auto", has_sup=True, latex=r"\sum^{#3} #1"),
        _nary_spec("sum-lower-beside", "Sum (lower limit beside)", "∑", "scripts", has_sub=True,
                   latex=r"\sum\nolimits_{#2} #1"),
        _nary_spec("sum-upper-beside", "Sum (upper limit beside)", "∑", "scripts", has_sup=True,
                   latex=r"\sum\nolimits^{#3} #1"),
    ]


def _fence_variants():
    out = []
    for key, left, right, label in [
        ("bracket", "[", "]", "bracket"),
        ("brace", "{", "}", "brace"),
        ("angle", "⟨", "⟩", "angle bracket"),
        ("bar", "|", "|", "bar"),
        ("double", "‖", "‖", "double bar"),
        ("floor", "⌊", "⌋", "floor"),
        ("ceil", "⌈", "⌉", "ceiling"),
        ("dbracket", "⟦", "⟧", "double bracket"),
    ]:
        out.append({"id": f"fence-left-{key}", "name": f"Left {label} only", "template": "fence",
                    "props": {"left": left, "right": ""}, "slots": 1,
                    "latex": f"\\left{_delim_latex(left)} #1 \\right."})
        out.append({"id": f"fence-right-{key}", "name": f"Right {label} only", "template": "fence",
                    "props": {"left": "", "right": right}, "slots": 1,
                    "latex": f"\\left. #1 \\right{_delim_latex(right)}"})
    return out


def _matrix_spec(tid, name, rows, cols, fence=None, align="c", variable=False, extra=None, column_spec=None):
    """A matrix choice. Matrices come without brackets: the user picks the
    fence first and puts the matrix inside it, so any bracket style fits.
    "fence": None is written out because a matrix node without the key
    would get parentheses."""
    letters = "abcdefghijklmnopqrstuvwxyz"
    row_text = [" & ".join(letters[(r * cols + c) % len(letters)] for c in range(cols)) for r in range(rows)]
    body = " \\\\ ".join(row_text)
    props = {"rows": rows, "cols": cols, "align": align, "fence": fence}
    if extra:
        props.update(extra)
    if column_spec or align != "c":
        cols_text = column_spec or align * cols
        latex = f"\\begin{{array}}{{{cols_text}}} {body} \\end{{array}}"
    else:
        env = {"paren": "pmatrix", "bracket": "bmatrix", "brace": "Bmatrix",
               "bar": "vmatrix", "norm": "Vmatrix"}.get(fence, "matrix")
        latex = f"\\begin{{{env}}} {body} \\end{{{env}}}"
    spec = {"id": tid, "name": name, "template": "matrix", "props": props, "slots": rows * cols,
            "latex": latex}
    if variable:
        spec["variable"] = True
    return spec


def _matrix_variants():
    return [
        _matrix_spec("mat-1x1", "1×1 matrix", 1, 1),
        _matrix_spec("mat-2x3", "2×3 matrix", 2, 3),
        _matrix_spec("mat-3x2", "3×2 matrix", 3, 2),
        _matrix_spec("mat-4x4", "4×4 matrix", 4, 4),
        _matrix_spec("mat-vec-row3", "1×3 row", 1, 3),
        _matrix_spec("mat-vec-col3", "3×1 column", 3, 1),
    ]


def _arrow_variants():
    return [
        {"id": "arrow-equilibrium", "name": "Equilibrium arrow (labelled)", "template": "arrow",
         "props": {"kind": "equilibrium"}, "slots": 2, "latex": "\\xrightleftharpoons[#2]{#1}"},
        {"id": "arrow-longequal", "name": "Long equals (labelled)", "template": "arrow",
         "props": {"kind": "longequal"}, "slots": 2, "latex": "\\xlongequal[#2]{#1}"},
    ]


_LABELLED_ARROWS = [
    "arrow-right", "arrow-left", "arrow-both", "arrow-double", "arrow-doubleleft",
    "arrow-doubleboth", "arrow-harpoonright", "arrow-harpoonleft", "arrow-mapsto",
    "arrow-longright", "arrow-longboth", "arrow-equilibrium", "arrow-longequal",
]


def _arrow_label_choices(items):
    """Each labelled arrow as three choices: a label above, a label below, or
    labels above and below (the original id). Only the label boxes a choice
    offers are drawn, so no box is forced on the user."""
    out = []
    for item in items:
        if item["id"] not in _LABELLED_ARROWS:
            out.append(item)
            continue
        latex = item.get("latex", "")
        base_name = item["name"].replace(" (labelled)", "")
        above = dict(item, id=f"{item['id']}-above", name=f"{base_name}, label above",
                     props={**item["props"], "hasAbove": True, "hasBelow": False},
                     latex=latex.replace("[#2]", ""))
        below = dict(item, id=f"{item['id']}-below", name=f"{base_name}, label below",
                     props={**item["props"], "hasAbove": False, "hasBelow": True},
                     latex=latex.replace("{#1}", "{}"))
        both = dict(item, name=f"{base_name}, labels above and below",
                    props={**item["props"], "hasAbove": True, "hasBelow": True})
        out.extend([above, below, both])
    return out


def _accent_variants():
    return [
        {"id": "acc-underarrow", "name": "Under arrow", "template": "accent",
         "props": {"kind": "underarrow"}, "slots": 1, "latex": "\\underrightarrow{#1}"},
        {"id": "acc-underleftarrow", "name": "Under left arrow", "template": "accent",
         "props": {"kind": "underleftarrow"}, "slots": 1, "latex": "\\underleftarrow{#1}"},
    ]


def _overunder_variants():
    return [
        # A brace without its label box (the label is its own choice).
        {"id": "overbrace-nolabel", "name": "Overbrace (no label)", "template": "overunder",
         "props": {"kind": "overbrace", "hasLabel": False}, "slots": 1, "latex": "\\overbrace{#1}"},
        {"id": "underbrace-nolabel", "name": "Underbrace (no label)", "template": "overunder",
         "props": {"kind": "underbrace", "hasLabel": False}, "slots": 1, "latex": "\\underbrace{#1}"},
        {"id": "overleftarrow", "name": "Over left arrow", "template": "overunder",
         "props": {"kind": "overleftarrow"}, "slots": 1, "latex": "\\overleftarrow{#1}"},
        {"id": "underleftarrow", "name": "Under left arrow", "template": "overunder",
         "props": {"kind": "underleftarrow"}, "slots": 1, "latex": "\\underleftarrow{#1}"},
    ]


def _classic_template_extras():
    return {
        "nary": _integral_variants() + _sum_variants() + _operator_variants(),
        "fences": _fence_variants(),
        "matrices": _matrix_variants(),
        "arrows": _arrow_variants(),
        "accents": _accent_variants(),
        "overunder": _overunder_variants(),
    }


def _classic_menu_specs():
    integral_sections = []
    for key, op, cmd, label in _INTEGRAL_SIGNS:
        # Every combination of which limits (lower, upper, both) and where
        # (beside the sign, or below/above it), each its own choice.
        ids = (["int", "int-lower", "int-upper", "int-def", "int-lower-below", "int-upper-above", "int-def-abovebelow"]
               if key == "int"
               else [f"{key}-none", f"{key}-lower", f"{key}-upper", f"{key}-beside",
                     f"{key}-lower-below", f"{key}-upper-above", f"{key}-abovebelow"])
        integral_sections.append({"id": f"integral-{key}", "label": f"{op} {label}", "itemIds": ids})
    operator_sections = [
        {"id": f"operator-{key}", "label": f"{op} {label}",
         "itemIds": [f"{key}-none", f"{key}-lower", f"{key}-upper", f"{key}-abovebelow",
                     f"{key}-lower-beside", f"{key}-upper-beside", f"{key}-beside"]}
        for key, op, cmd, label in _NARY_OPERATOR_SIGNS
    ]
    accent_items = [
        "acc-dot", "acc-ddot", "acc-dddot", "acc-hat", "acc-widehat", "acc-tilde",
        "acc-widetilde", "acc-bar", "acc-vec", "acc-check", "acc-breve", "acc-ring",
        "acc-underdot", "acc-underbar", "acc-undertilde", "acc-prime", "acc-not",
        "acc-overstrike", "acc-doublestrike", "acc-cross",
    ]
    return [
        {"id": "fences", "label": "Fence templates", "icon": "( )", "sections": [
            {"id": "fences", "label": "Fences and intervals", "itemIds": [
                "fence-paren", "fence-bracket", "fence-brace", "fence-angle", "fence-abs", "fence-norm",
                "fence-floor", "fence-ceil", "fence-double", "fence-mixed",
                "fence-int-closed-open", "fence-int-open-closed",
                "fence-bra", "fence-ket", "fence-braket", "fence-cases"]},
            {"id": "one-sided", "label": "One-sided fences", "itemIds": [
                "fence-left", "fence-right", "fence-left-bracket", "fence-right-bracket",
                "fence-left-brace", "fence-right-brace", "fence-left-angle", "fence-right-angle",
                "fence-left-bar", "fence-right-bar", "fence-left-double", "fence-right-double",
                "fence-left-floor", "fence-right-floor", "fence-left-ceil", "fence-right-ceil",
                "fence-left-dbracket", "fence-right-dbracket"]},
        ]},
        {"id": "fractions", "label": "Fraction and radical templates", "icon": "a/b", "sections": [
            {"id": "fractions", "label": "Fractions",
             "itemIds": ["frac", "frac-piece", "frac-slash", "frac-beveled", "frac-continued", "mixed", "binom"]},
            {"id": "roots", "label": "Roots and division",
             "itemIds": ["sqrt", "root-nth", "root-cube", "longdiv"]},
        ]},
        {"id": "scripts", "label": "Script templates", "icon": "x²", "sections": [
            {"id": "after", "label": "Scripts after the base", "itemIds": ["sup", "sub", "subsup", "stacked"]},
            {"id": "before", "label": "Scripts before the base", "itemIds": ["presup", "presub", "presubsup", "tensor"]},
        ]},
        {"id": "sums", "label": "Sum templates", "icon": "∑", "sections": [
            {"id": "sum", "label": "∑ Sum",
             "itemIds": ["sum-none", "sum-lower", "sum-upper", "sum-limits",
                         "sum-lower-beside", "sum-upper-beside", "sum-inline"]},
        ]},
        {"id": "integrals", "label": "Integral templates", "icon": "∫", "sections": integral_sections},
        {"id": "overunder", "label": "Overbar, underbar and accent templates", "icon": "x̅", "sections": [
            {"id": "bars", "label": "Bars and braces",
             "itemIds": ["overline", "underline", "overbrace-nolabel", "underbrace-nolabel",
                         "overbrace", "underbrace", "overset", "underset", "stackrel"]},
            {"id": "arrows", "label": "Arrows over and under", "itemIds": [
                "overarrow", "underarrow", "overleftarrow", "underleftarrow",
                "acc-rightarrow", "acc-leftarrow", "acc-leftrightarrow",
                "acc-underarrow", "acc-underleftarrow"]},
            {"id": "accents", "label": "Accents and embellishments", "itemIds": accent_items},
        ]},
        {"id": "arrows", "label": "Labeled arrow templates", "icon": "→", "sections": [
            {"id": "arrows-above", "label": "Label above",
             "itemIds": [f"{a}-above" for a in _LABELLED_ARROWS]},
            {"id": "arrows-below", "label": "Label below",
             "itemIds": [f"{a}-below" for a in _LABELLED_ARROWS]},
            {"id": "arrows", "label": "Labels above and below", "itemIds": list(_LABELLED_ARROWS)},
        ]},
        {"id": "products", "label": "Product and set operator templates", "icon": "∏",
         "sections": operator_sections + [
             {"id": "other", "label": "Other large operators", "itemIds": ["custom-op"]},
         ]},
        {"id": "matrices", "label": "Matrix, vector and array templates", "icon": "▦", "sections": [
            {"id": "vectors", "label": "Rows and columns",
             "itemIds": ["mat-1x2", "mat-2x1", "mat-vec-row3", "mat-vec-col3"]},
            {"id": "fixed", "label": "Fixed-size matrices",
             "itemIds": ["mat-1x1", "mat-2x2", "mat-2x3", "mat-3x2", "mat-3x3", "mat-4x4"]},
            {"id": "forms", "label": "Column line and alignment",
             "itemIds": ["mat-aug", "mat-3x3-l", "mat-3x3-r"]},
            {"id": "variable", "label": "Variable size", "itemIds": ["mat-custom"]},
            {"id": "piles", "label": "Piles, cases and equation arrays", "itemIds": [
                "pile-2", "pile-3", "pile-left", "pile-right", "system", "align", "matrix-array"]},
        ]},
        {"id": "boxes", "label": "Box, strike and spacing templates", "icon": "▭", "sections": [
            {"id": "boxes", "label": "Boxes and strikes", "itemIds": [
                "box-rect", "box-rounded", "box-circle", "box-color", "strike", "strike-double", "strike-cross"]},
            {"id": "spaces", "label": "Spaces", "itemIds": [
                "space-thin", "space-medium", "space-thick", "space-quad", "space-negthin", "space-custom"]},
        ]},
        {"id": "chemistry", "label": "Chemistry templates", "icon": "⚗", "sections": [
            {"id": "chemistry", "label": "Chemistry", "itemIds": [
                "chem-formula", "chem-equation", "chem-arrow-reversible", "chem-arrow-conditions",
                "chem-isotope", "chem-structure", "chem-lewis", "chem-orbital", "chem-electron", "chem-thermo"]},
        ]},
    ]


def build_classic_toolbar_data(templates: dict) -> dict:
    """Resolve the template-row menus against the template catalogue."""
    by_id = {}
    for cat in templates["categories"]:
        for item in cat["templates"]:
            if item["id"] in by_id:
                raise ValueError(f"duplicate template id: {item['id']}")
            by_id[item["id"]] = item
    menus = _classic_menu_specs()
    ordered, seen = [], set()
    for menu in menus:
        for section in menu["sections"]:
            for tid in section["itemIds"]:
                if tid not in by_id:
                    raise ValueError(f"template menu {menu['id']} names unknown template {tid}")
                if tid not in seen:
                    seen.add(tid)
                    ordered.append(by_id[tid])
    return {"version": 1, "menus": menus, "templates": ordered}


def write_classic_toolbar_data(templates: dict) -> None:
    data = build_classic_toolbar_data(templates)
    target = ROOT / "app" / "js" / "ui" / "classic-toolbar-template-data.js"
    target.parent.mkdir(parents=True, exist_ok=True)
    text = "// Generated by scripts/build_data.py — do not edit by hand.\n"
    text += "export const CLASSIC_TEMPLATE_DATA = " + json.dumps(data, ensure_ascii=False, indent=1) + ";\n"
    write_text_lf(target, text)


def build_templates() -> dict:
    """Catalogue of template and embellishment metadata used by the UI and MCP."""
    categories = [
        {
            "id": "fences", "name": "Fences", "icon": "( )",
            "templates": [
                {"id": "fence-paren", "name": "Parentheses", "template": "fence", "props": {"left": "(", "right": ")"}, "slots": 1, "latex": "\\left( #1 \\right)"},
                {"id": "fence-bracket", "name": "Square brackets", "template": "fence", "props": {"left": "[", "right": "]"}, "slots": 1, "latex": "\\left[ #1 \\right]"},
                {"id": "fence-brace", "name": "Braces", "template": "fence", "props": {"left": "{", "right": "}"}, "slots": 1, "latex": "\\left\\{ #1 \\right\\}"},
                {"id": "fence-angle", "name": "Angle brackets", "template": "fence", "props": {"left": "⟨", "right": "⟩"}, "slots": 1, "latex": "\\left\\langle #1 \\right\\rangle"},
                {"id": "fence-abs", "name": "Absolute value", "template": "fence", "props": {"left": "|", "right": "|"}, "slots": 1, "latex": "\\left| #1 \\right|"},
                {"id": "fence-norm", "name": "Norm", "template": "fence", "props": {"left": "‖", "right": "‖"}, "slots": 1, "latex": "\\left\\| #1 \\right\\|"},
                {"id": "fence-floor", "name": "Floor", "template": "fence", "props": {"left": "⌊", "right": "⌋"}, "slots": 1, "latex": "\\left\\lfloor #1 \\right\\rfloor"},
                {"id": "fence-ceil", "name": "Ceiling", "template": "fence", "props": {"left": "⌈", "right": "⌉"}, "slots": 1, "latex": "\\left\\lceil #1 \\right\\rceil"},
                {"id": "fence-double", "name": "Double brackets", "template": "fence", "props": {"left": "⟦", "right": "⟧"}, "slots": 1, "latex": "\\left\\llbracket #1 \\right\\rrbracket"},
                {"id": "fence-left", "name": "Left only", "template": "fence", "props": {"left": "(", "right": ""}, "slots": 1, "latex": "\\left( #1 \\right."},
                {"id": "fence-right", "name": "Right only", "template": "fence", "props": {"left": "", "right": ")"}, "slots": 1, "latex": "\\left. #1 \\right)"},
                {"id": "fence-mixed", "name": "Mixed", "template": "fence", "props": {"left": "[", "right": ")"}, "slots": 1, "latex": "\\left[ #1 \\right)"},
                {"id": "fence-int-closed-open", "name": "[a, b)", "template": "fence", "props": {"left": "[", "right": ")"}, "slots": 1, "latex": "\\left[ #1 \\right)"},
                {"id": "fence-int-open-closed", "name": "(a, b]", "template": "fence", "props": {"left": "(", "right": "]"}, "slots": 1, "latex": "\\left( #1 \\right]"},
                {"id": "fence-cases", "name": "Cases / piecewise", "template": "cases", "props": {}, "slots": 2, "latex": "\\begin{cases} #1 \\\\ #2 \\end{cases}"},
                {"id": "fence-bra", "name": "Dirac bra", "template": "fence", "props": {"left": "⟨", "right": "|"}, "slots": 1, "latex": "\\langle #1 |"},
                {"id": "fence-ket", "name": "Dirac ket", "template": "fence", "props": {"left": "|", "right": "⟩"}, "slots": 1, "latex": "| #1 \\rangle"},
                {"id": "fence-braket", "name": "Bra-ket", "template": "fence", "props": {"left": "⟨", "right": "⟩", "middle": "|"}, "slots": 2, "latex": "\\langle #1 | #2 \\rangle"},
            ],
        },
        {
            "id": "fractions", "name": "Fractions", "icon": "a/b",
            "templates": [
                {"id": "frac", "name": "Fraction", "template": "frac", "props": {"variant": "bar"}, "slots": 2, "latex": "\\frac{#1}{#2}"},
                {"id": "frac-piece", "name": "Piece fraction", "template": "frac", "props": {"variant": "piece"}, "slots": 2, "latex": "{\\textstyle \\frac{#1}{#2}}"},
                {"id": "frac-slash", "name": "Slash fraction", "template": "frac", "props": {"variant": "slash"}, "slots": 2, "latex": "{}^{#1}\\!/\\!_{#2}"},
                {"id": "frac-beveled", "name": "Beveled fraction", "template": "frac", "props": {"variant": "beveled"}, "slots": 2, "latex": "\\frac{#1}{#2}"},
                {"id": "frac-continued", "name": "Continued fraction", "template": "frac", "props": {"variant": "bar", "continued": True}, "slots": 2, "latex": "a_0 + \\cfrac{1}{a_1 + \\cfrac{1}{a_2}}"},
                {"id": "mixed", "name": "Mixed number", "template": "mixed", "props": {}, "slots": 2, "latex": "#1\\frac{#2}{#3}"},
                {"id": "binom", "name": "Binomial", "template": "binom", "props": {}, "slots": 2, "latex": "\\binom{#1}{#2}"},
                {"id": "sqrt", "name": "Square root", "template": "root", "props": {}, "slots": 1, "latex": "\\sqrt{#1}"},
                {"id": "root-nth", "name": "nth root", "template": "root", "props": {"index": True}, "slots": 2, "latex": "\\sqrt[#2]{#1}"},
                {"id": "root-cube", "name": "Cube root", "template": "root", "props": {"index": True, "indexValue": "3"}, "slots": 2, "latex": "\\sqrt[3]{#1}"},
                {"id": "longdiv", "name": "Long division", "template": "longdiv", "props": {}, "slots": 2, "latex": "\\longdiv{#1}{#2}"},
            ],
        },
        {
            "id": "scripts", "name": "Scripts", "icon": "x²",
            "templates": [
                {"id": "sup", "name": "Superscript", "template": "scripts", "props": {"hasSup": True}, "slots": 2, "latex": "#1^{#2}"},
                {"id": "sub", "name": "Subscript", "template": "scripts", "props": {"hasSub": True}, "slots": 2, "latex": "#1_{#2}"},
                {"id": "subsup", "name": "Sub + superscript", "template": "scripts", "props": {"hasSub": True, "hasSup": True}, "slots": 3, "latex": "#1_{#2}^{#3}"},
                {"id": "presup", "name": "Pre-superscript", "template": "scripts", "props": {"pre": True, "hasSup": True}, "slots": 2, "latex": "{}^{#2}#1"},
                {"id": "presub", "name": "Pre-subscript", "template": "scripts", "props": {"pre": True, "hasSub": True}, "slots": 2, "latex": "{}_{#2}#1"},
                {"id": "presubsup", "name": "Pre sub + super", "template": "scripts", "props": {"pre": True, "hasSub": True, "hasSup": True}, "slots": 3, "latex": "{}_{#2}^{#3}#1"},
                {"id": "tensor", "name": "Tensor (4 corners)", "template": "scripts", "props": {"pre": True, "hasSub": True, "hasSup": True, "post": True}, "slots": 5, "latex": "{}_{#2}^{#3}#1_{#4}^{#5}"},
                {"id": "stacked", "name": "Stacked scripts", "template": "scripts", "props": {"hasSub": True, "hasSup": True, "stacked": True}, "slots": 3, "latex": "#1_{#2}^{#3}"},
            ],
        },
        {
            "id": "nary", "name": "Sums & Integrals", "icon": "∑∫",
            "templates": [
                {"id": "sum", "name": "Sum", "template": "nary", "props": {"op": "∑", "limits": "auto", "hasSub": True, "hasSup": True}, "slots": 4, "latex": "\\sum_{#2}^{#3} #1"},
                {"id": "sum-limits", "name": "Sum (above/below)", "template": "nary", "props": {"op": "∑", "limits": "abovebelow", "hasSub": True, "hasSup": True}, "slots": 4, "latex": "\\sum\\limits_{#2}^{#3} #1"},
                {"id": "sum-inline", "name": "Sum (inline)", "template": "nary", "props": {"op": "∑", "limits": "scripts", "hasSub": True, "hasSup": True}, "slots": 4, "latex": "\\sum\\nolimits_{#2}^{#3} #1"},
                {"id": "prod", "name": "Product", "template": "nary", "props": {"op": "∏", "limits": "auto", "hasSub": True, "hasSup": True}, "slots": 4, "latex": "\\prod_{#2}^{#3} #1"},
                {"id": "coprod", "name": "Coproduct", "template": "nary", "props": {"op": "∐", "limits": "auto", "hasSub": True, "hasSup": True}, "slots": 4, "latex": "\\coprod_{#2}^{#3} #1"},
                {"id": "bigcup", "name": "Union", "template": "nary", "props": {"op": "⋃", "limits": "auto", "hasSub": True, "hasSup": True}, "slots": 4, "latex": "\\bigcup_{#2}^{#3} #1"},
                {"id": "bigcap", "name": "Intersection", "template": "nary", "props": {"op": "⋂", "limits": "auto", "hasSub": True, "hasSup": True}, "slots": 4, "latex": "\\bigcap_{#2}^{#3} #1"},
                {"id": "bigoplus", "name": "Direct sum", "template": "nary", "props": {"op": "⨁", "limits": "auto", "hasSub": True, "hasSup": True}, "slots": 4, "latex": "\\bigoplus_{#2}^{#3} #1"},
                {"id": "bigotimes", "name": "Tensor product", "template": "nary", "props": {"op": "⨂", "limits": "auto", "hasSub": True, "hasSup": True}, "slots": 4, "latex": "\\bigotimes_{#2}^{#3} #1"},
                {"id": "int", "name": "Integral (no limits)", "template": "nary", "props": {"op": "∫", "limits": "auto", "integral": True}, "slots": 4, "latex": "\\int #1"},
                {"id": "int-def", "name": "Integral with limits", "template": "nary", "props": {"op": "∫", "limits": "auto", "integral": True, "hasSub": True, "hasSup": True}, "slots": 4, "latex": "\\int_{#2}^{#3} #1"},
                {"id": "int-def-abovebelow", "name": "Integral (above / below)", "template": "nary", "props": {"op": "∫", "limits": "abovebelow", "integral": True, "hasSub": True, "hasSup": True}, "slots": 4, "latex": "\\int\\limits_{#2}^{#3} #1"},
                {"id": "int-lower", "name": "Integral (lower limit)", "template": "nary", "props": {"op": "∫", "limits": "auto", "integral": True, "hasSub": True}, "slots": 4, "latex": "\\int_{#2} #1"},
                {"id": "int-upper", "name": "Integral (upper limit)", "template": "nary", "props": {"op": "∫", "limits": "auto", "integral": True, "hasSup": True}, "slots": 4, "latex": "\\int^{#3} #1"},
                {"id": "int-lower-below", "name": "Integral (lower limit below)", "template": "nary", "props": {"op": "∫", "limits": "abovebelow", "integral": True, "hasSub": True}, "slots": 4, "latex": "\\int\\limits_{#2} #1"},
                {"id": "int-upper-above", "name": "Integral (upper limit above)", "template": "nary", "props": {"op": "∫", "limits": "abovebelow", "integral": True, "hasSup": True}, "slots": 4, "latex": "\\int\\limits^{#3} #1"},
                {"id": "iint", "name": "Double integral", "template": "nary", "props": {"op": "∬", "limits": "auto", "integral": True, "hasSub": True, "hasSup": True}, "slots": 4, "latex": "\\iint_{#2}^{#3} #1"},
                {"id": "iiint", "name": "Triple integral", "template": "nary", "props": {"op": "∭", "limits": "auto", "integral": True, "hasSub": True, "hasSup": True}, "slots": 4, "latex": "\\iiint_{#2}^{#3} #1"},
                {"id": "oint", "name": "Contour integral", "template": "nary", "props": {"op": "∮", "limits": "auto", "integral": True, "hasSub": True, "hasSup": True}, "slots": 4, "latex": "\\oint_{#2}^{#3} #1"},
                {"id": "oiint", "name": "Surface integral", "template": "nary", "props": {"op": "∯", "limits": "auto", "integral": True, "hasSub": True, "hasSup": True}, "slots": 4, "latex": "\\oiint_{#2}^{#3} #1"},
                {"id": "oiiint", "name": "Volume integral", "template": "nary", "props": {"op": "∰", "limits": "auto", "integral": True, "hasSub": True, "hasSup": True}, "slots": 4, "latex": "\\oiiint_{#2}^{#3} #1"},
                {"id": "oint-clockwise", "name": "Clockwise integral", "template": "nary", "props": {"op": "∱", "limits": "auto", "integral": True, "hasSub": True, "hasSup": True}, "slots": 4, "latex": "\\mathop{∱}_{#2}^{#3} #1"},
                {"id": "oint-cw-contour", "name": "Clockwise contour", "template": "nary", "props": {"op": "∲", "limits": "auto", "integral": True, "hasSub": True, "hasSup": True}, "slots": 4, "latex": "\\mathop{∲}_{#2}^{#3} #1"},
                {"id": "oint-ccw-contour", "name": "Counterclockwise contour", "template": "nary", "props": {"op": "∳", "limits": "auto", "integral": True, "hasSub": True, "hasSup": True}, "slots": 4, "latex": "\\mathop{∳}_{#2}^{#3} #1"},
                {"id": "custom-op", "name": "Any symbol as large op", "template": "nary", "props": {"op": "◆", "limits": "abovebelow", "hasSub": True, "hasSup": True}, "slots": 4, "latex": "\\mathop{◆}\\limits_{#2}^{#3} #1"},
            ],
        },
        {
            "id": "accents", "name": "Accents", "icon": "x̂",
            "templates": [
                {"id": "acc-dot", "name": "Dot", "template": "accent", "props": {"kind": "dot"}, "slots": 1, "latex": "\\dot{#1}"},
                {"id": "acc-ddot", "name": "Double dot", "template": "accent", "props": {"kind": "ddot"}, "slots": 1, "latex": "\\ddot{#1}"},
                {"id": "acc-dddot", "name": "Triple dot", "template": "accent", "props": {"kind": "dddot"}, "slots": 1, "latex": "\\dddot{#1}"},
                {"id": "acc-hat", "name": "Hat", "template": "accent", "props": {"kind": "hat"}, "slots": 1, "latex": "\\hat{#1}"},
                {"id": "acc-widehat", "name": "Wide hat", "template": "accent", "props": {"kind": "widehat"}, "slots": 1, "latex": "\\widehat{#1}"},
                {"id": "acc-tilde", "name": "Tilde", "template": "accent", "props": {"kind": "tilde"}, "slots": 1, "latex": "\\tilde{#1}"},
                {"id": "acc-widetilde", "name": "Wide tilde", "template": "accent", "props": {"kind": "widetilde"}, "slots": 1, "latex": "\\widetilde{#1}"},
                {"id": "acc-bar", "name": "Bar", "template": "accent", "props": {"kind": "bar"}, "slots": 1, "latex": "\\bar{#1}"},
                {"id": "acc-vec", "name": "Vector arrow", "template": "accent", "props": {"kind": "vec"}, "slots": 1, "latex": "\\vec{#1}"},
                {"id": "acc-check", "name": "Check", "template": "accent", "props": {"kind": "check"}, "slots": 1, "latex": "\\check{#1}"},
                {"id": "acc-breve", "name": "Breve", "template": "accent", "props": {"kind": "breve"}, "slots": 1, "latex": "\\breve{#1}"},
                {"id": "acc-ring", "name": "Ring", "template": "accent", "props": {"kind": "ring"}, "slots": 1, "latex": "\\mathring{#1}"},
                {"id": "acc-leftarrow", "name": "Left arrow", "template": "accent", "props": {"kind": "overleftarrow"}, "slots": 1, "latex": "\\overleftarrow{#1}"},
                {"id": "acc-rightarrow", "name": "Right arrow", "template": "accent", "props": {"kind": "overrightarrow"}, "slots": 1, "latex": "\\overrightarrow{#1}"},
                {"id": "acc-leftrightarrow", "name": "Bidirectional arrow", "template": "accent", "props": {"kind": "overleftrightarrow"}, "slots": 1, "latex": "\\overleftrightarrow{#1}"},
                {"id": "acc-underdot", "name": "Under dot", "template": "accent", "props": {"kind": "underdot"}, "slots": 1, "latex": "\\dotunder{#1}"},
                {"id": "acc-underbar", "name": "Under bar", "template": "accent", "props": {"kind": "underbar"}, "slots": 1, "latex": "\\underline{#1}"},
                {"id": "acc-undertilde", "name": "Under tilde", "template": "accent", "props": {"kind": "undertilde"}, "slots": 1, "latex": "\\undertilde{#1}"},
                {"id": "acc-prime", "name": "Prime", "template": "accent", "props": {"kind": "prime"}, "slots": 1, "latex": "{#1}'"},
                {"id": "acc-not", "name": "Not / slash", "template": "accent", "props": {"kind": "not"}, "slots": 1, "latex": "\\not{#1}"},
                {"id": "acc-overstrike", "name": "Overstrike", "template": "strike", "props": {"kind": "single"}, "slots": 1, "latex": "\\cancel{#1}"},
                {"id": "acc-doublestrike", "name": "Double strike", "template": "strike", "props": {"kind": "double"}, "slots": 1, "latex": "\\xcancel{#1}"},
                {"id": "acc-cross", "name": "Cross out", "template": "strike", "props": {"kind": "cross"}, "slots": 1, "latex": "\\bcancel{#1}"},
            ],
        },
        {
            "id": "overunder", "name": "Over / Under", "icon": "x̅",
            "templates": [
                {"id": "overline", "name": "Overline", "template": "overunder", "props": {"kind": "overline"}, "slots": 1, "latex": "\\overline{#1}"},
                {"id": "underline", "name": "Underline", "template": "overunder", "props": {"kind": "underline"}, "slots": 1, "latex": "\\underline{#1}"},
                {"id": "overbrace", "name": "Overbrace with label", "template": "overunder", "props": {"kind": "overbrace"}, "slots": 2, "latex": "\\overbrace{#1}^{#2}"},
                {"id": "underbrace", "name": "Underbrace with label", "template": "overunder", "props": {"kind": "underbrace"}, "slots": 2, "latex": "\\underbrace{#1}_{#2}"},
                {"id": "overarrow", "name": "Over arrow", "template": "overunder", "props": {"kind": "overarrow"}, "slots": 1, "latex": "\\overrightarrow{#1}"},
                {"id": "underarrow", "name": "Under arrow", "template": "overunder", "props": {"kind": "underarrow"}, "slots": 1, "latex": "\\underrightarrow{#1}"},
                {"id": "overset", "name": "Overset", "template": "overunder", "props": {"kind": "overset"}, "slots": 2, "latex": "\\overset{#2}{#1}"},
                {"id": "underset", "name": "Underset", "template": "overunder", "props": {"kind": "underset"}, "slots": 2, "latex": "\\underset{#2}{#1}"},
                {"id": "stackrel", "name": "Stacked relation", "template": "overunder", "props": {"kind": "stackrel"}, "slots": 2, "latex": "\\stackrel{#2}{#1}"},
            ],
        },
        {
            "id": "arrows", "name": "Arrows", "icon": "→",
            "templates": [
                {"id": "arrow-right", "name": "Right arrow", "template": "arrow", "props": {"kind": "rightarrow"}, "slots": 2, "latex": "\\xrightarrow[#2]{#1}"},
                {"id": "arrow-left", "name": "Left arrow", "template": "arrow", "props": {"kind": "leftarrow"}, "slots": 2, "latex": "\\xleftarrow[#2]{#1}"},
                {"id": "arrow-both", "name": "Bidirectional", "template": "arrow", "props": {"kind": "leftrightarrow"}, "slots": 2, "latex": "\\xleftrightarrow[#2]{#1}"},
                {"id": "arrow-double", "name": "Double arrow", "template": "arrow", "props": {"kind": "Rightarrow"}, "slots": 2, "latex": "\\xRightarrow[#2]{#1}"},
                {"id": "arrow-doubleleft", "name": "Double left", "template": "arrow", "props": {"kind": "Leftarrow"}, "slots": 2, "latex": "\\xLeftarrow[#2]{#1}"},
                {"id": "arrow-doubleboth", "name": "Double bidirectional", "template": "arrow", "props": {"kind": "Leftrightarrow"}, "slots": 2, "latex": "\\xLeftrightarrow[#2]{#1}"},
                {"id": "arrow-harpoonright", "name": "Right harpoon", "template": "arrow", "props": {"kind": "rightharpoonup"}, "slots": 2, "latex": "\\xrightharpoonup[#2]{#1}"},
                {"id": "arrow-harpoonleft", "name": "Left harpoon", "template": "arrow", "props": {"kind": "leftharpoonup"}, "slots": 2, "latex": "\\xleftharpoonup[#2]{#1}"},
                {"id": "arrow-mapsto", "name": "Maps to", "template": "arrow", "props": {"kind": "mapsto"}, "slots": 2, "latex": "\\xmapsto[#2]{#1}"},
                {"id": "arrow-longright", "name": "Long right arrow", "template": "arrow", "props": {"kind": "longrightarrow"}, "slots": 2, "latex": "\\longrightarrow"},
                {"id": "arrow-longboth", "name": "Long bidirectional", "template": "arrow", "props": {"kind": "longleftrightarrow"}, "slots": 2, "latex": "\\longleftrightarrow"},
            ],
        },
        {
            "id": "matrices", "name": "Matrices", "icon": "▦",
            "templates": [
                # Matrices come without brackets (the classic editor's order: the fence
                # first, then the matrix inside it). A determinant is the
                # | | fence with a matrix in it, so it is no separate choice.
                _matrix_spec("mat-2x2", "2×2 matrix", 2, 2),
                _matrix_spec("mat-3x3", "3×3 matrix", 3, 3),
                _matrix_spec("mat-1x2", "1×2 row", 1, 2),
                _matrix_spec("mat-2x1", "2×1 column", 2, 1),
                _matrix_spec("mat-aug", "Matrix with a column line", 2, 3,
                             extra={"colLines": [{"after": 1, "style": "solid"}]}, column_spec="cc|c"),
                _matrix_spec("mat-3x3-l", "Left-aligned 3×3", 3, 3, align="l"),
                _matrix_spec("mat-3x3-r", "Right-aligned 3×3", 3, 3, align="r"),
                _matrix_spec("mat-custom", "Variable-size matrix…", 3, 3, variable=True),
            ],
        },
        {
            "id": "piles", "name": "Piles", "icon": "⋮",
            "templates": [
                {"id": "pile-2", "name": "2-line pile", "template": "pile", "props": {"rows": 2, "align": "c"}, "slots": 2, "latex": "\\begin{gathered} #1 \\\\ #2 \\end{gathered}"},
                {"id": "pile-3", "name": "3-line pile", "template": "pile", "props": {"rows": 3, "align": "c"}, "slots": 3, "latex": "\\begin{gathered} #1 \\\\ #2 \\\\ #3 \\end{gathered}"},
                {"id": "pile-left", "name": "Left-aligned pile", "template": "pile", "props": {"rows": 2, "align": "l"}, "slots": 2, "latex": "\\begin{array}{l} #1 \\\\ #2 \\end{array}"},
                {"id": "pile-right", "name": "Right-aligned pile", "template": "pile", "props": {"rows": 2, "align": "r"}, "slots": 2, "latex": "\\begin{array}{r} #1 \\\\ #2 \\end{array}"},
                {"id": "system", "name": "System of equations", "template": "cases", "props": {"left": "{", "right": ""}, "slots": 2, "latex": "\\begin{cases} #1 \\\\ #2 \\end{cases}"},
                {"id": "align", "name": "Aligned equations", "template": "pile", "props": {"rows": 2, "align": "al"}, "slots": 2, "latex": "\\begin{aligned} #1 &= #2 \\\\ #3 &= #4 \\end{aligned}"},
                {"id": "matrix-array", "name": "Equation array", "template": "pile", "props": {"rows": 2, "align": "l"}, "slots": 2, "latex": "\\begin{eqnarray} #1 \\\\ #2 \\end{eqnarray}"},
            ],
        },
        {
            "id": "boxes", "name": "Boxes", "icon": "▭",
            "templates": [
                {"id": "box-rect", "name": "Box", "template": "box", "props": {"shape": "rect"}, "slots": 1, "latex": "\\boxed{#1}"},
                {"id": "box-rounded", "name": "Rounded box", "template": "box", "props": {"shape": "rounded"}, "slots": 1, "latex": "\\boxed{#1}"},
                {"id": "box-circle", "name": "Circle", "template": "box", "props": {"shape": "circle"}, "slots": 1, "latex": "\\boxed{#1}"},
                {"id": "box-color", "name": "Colored box", "template": "box", "props": {"shape": "rect", "fill": "#fff3bf", "stroke": "#b7791f"}, "slots": 1, "latex": "\\colorbox{#fff3bf}{#1}"},
                {"id": "strike", "name": "Strike-through", "template": "strike", "props": {"kind": "single"}, "slots": 1, "latex": "\\cancel{#1}"},
                {"id": "strike-double", "name": "Double strike-through", "template": "strike", "props": {"kind": "double"}, "slots": 1, "latex": "\\xcancel{#1}"},
                {"id": "strike-cross", "name": "Cross out", "template": "strike", "props": {"kind": "cross"}, "slots": 1, "latex": "\\bcancel{#1}"},
            ],
        },
        {
            "id": "spaces", "name": "Spaces", "icon": "␣",
            "templates": [
                {"id": "space-thin", "name": "Thin (3/18 em)", "template": "space", "props": {"width": "thin"}, "slots": 0, "latex": "\\,"},
                {"id": "space-medium", "name": "Medium (4/18 em)", "template": "space", "props": {"width": "medium"}, "slots": 0, "latex": "\\:"},
                {"id": "space-thick", "name": "Thick (5/18 em)", "template": "space", "props": {"width": "thick"}, "slots": 0, "latex": "\\;"},
                {"id": "space-quad", "name": "Quad (1 em)", "template": "space", "props": {"width": "quad"}, "slots": 0, "latex": "\\quad"},
                {"id": "space-negthin", "name": "Negative thin (-3/18 em)", "template": "space", "props": {"width": "negthin"}, "slots": 0, "latex": "\\!"},
                {"id": "space-custom", "name": "Custom space…", "template": "space", "props": {"width": "custom", "em": 0.5}, "slots": 0, "latex": "\\hspace{0.5em}"},
            ],
        },
        {
            "id": "chemistry", "name": "Chemistry", "icon": "⚗",
            "templates": [
                {"id": "chem-formula", "name": "Chemical formula", "template": "chem-formula", "props": {}, "slots": 1, "latex": "\\ce{H2O}"},
                {"id": "chem-equation", "name": "Reaction equation", "template": "chem-equation", "props": {}, "slots": 1, "latex": "\\ce{2H2 + O2 -> 2H2O}"},
                {"id": "chem-arrow-reversible", "name": "Equilibrium arrow", "template": "arrow", "props": {"kind": "equilibrium"}, "slots": 2, "latex": "\\ce{<=>}"},
                {"id": "chem-arrow-conditions", "name": "Arrow with conditions", "template": "arrow", "props": {"kind": "rightarrow"}, "slots": 2, "latex": "\\xrightarrow[#2]{#1}"},
                {"id": "chem-isotope", "name": "Isotope", "template": "scripts", "props": {"pre": True, "hasSub": True, "hasSup": True}, "slots": 3, "latex": "{}^{#2}_{#3}#1"},
                {"id": "chem-structure", "name": "Structural formula", "template": "chem-structure", "props": {"smiles": "CCO"}, "slots": 0, "latex": "\\chemfig{CCO}"},
                {"id": "chem-lewis", "name": "Lewis structure", "template": "lewis", "props": {"element": "O"}, "slots": 0, "latex": "\\ce{[O]}"},
                {"id": "chem-orbital", "name": "Orbital diagram", "template": "orbital", "props": {"config": "1s2 2s2 2p3"}, "slots": 0, "latex": "\\orbital{1s2 2s2 2p3}"},
                {"id": "chem-electron", "name": "Electron configuration", "template": "chem-formula", "props": {"mode": "config"}, "slots": 1, "latex": "\\ce{1s^2 2s^2 2p^6}"},
                {"id": "chem-thermo", "name": "Thermodynamics", "template": "chem-formula", "props": {"mode": "thermo"}, "slots": 1, "latex": r"\\ce{\\Delta H^\circ = -285.8 kJ/mol}"},
            ],
        },
    ]
    extras = _classic_template_extras()
    for cat in categories:
        if cat["id"] in extras:
            cat["templates"].extend(extras[cat["id"]])
    for cat in categories:
        if cat["id"] == "arrows":
            cat["templates"] = _arrow_label_choices(cat["templates"])
    for cat in categories:
        for item in cat["templates"]:
            if item["id"] in ("fence-int-closed-open", "fence-int-open-closed"):
                item["example"] = "a, b"
    return {"version": 1, "categories": categories}


def build_equations() -> dict:
    """Curated equations plus generated families to create a broad searchable library."""
    entries = []

    def add(title, latex, category, description="", tags=()):
        entries.append({
            "id": f"eq-{len(entries)+1:05d}", "title": title, "latex": latex,
            "category": category, "description": description or title,
            "tags": sorted(set([category, *tags])),
        })

    curated = {
        "Algebra": [
            ("Quadratic formula", r"x = \frac{-b \pm \sqrt{b^2 - 4ac}}{2a}", "Solutions of ax² + bx + c = 0"),
            ("Difference of squares", r"a^2 - b^2 = (a-b)(a+b)", "Factoring identity"),
            ("Square of a binomial", r"(a+b)^2 = a^2 + 2ab + b^2", "Expansion identity"),
            ("Cube of a binomial", r"(a+b)^3 = a^3 + 3a^2b + 3ab^2 + b^3", ""),
            ("Binomial theorem", r"(x+y)^n = \sum_{k=0}^{n} \binom{n}{k} x^{n-k} y^k", ""),
            ("Sum of arithmetic series", r"\sum_{k=1}^{n} k = \frac{n(n+1)}{2}", ""),
            ("Sum of squares", r"\sum_{k=1}^{n} k^2 = \frac{n(n+1)(2n+1)}{6}", ""),
            ("Sum of cubes", r"\sum_{k=1}^{n} k^3 = \left(\frac{n(n+1)}{2}\right)^2", ""),
            ("Geometric series (finite)", r"\sum_{k=0}^{n} ar^k = a\frac{1-r^{n+1}}{1-r}, \quad r \ne 1", ""),
            ("Geometric series (infinite)", r"\sum_{k=0}^{\infty} ar^k = \frac{a}{1-r}, \quad |r| < 1", ""),
            ("Logarithm product rule", r"\log_b(xy) = \log_b x + \log_b y", ""),
            ("Logarithm quotient rule", r"\log_b\!\left(\frac{x}{y}\right) = \log_b x - \log_b y", ""),
            ("Logarithm power rule", r"\log_b(x^n) = n\log_b x", ""),
            ("Change of base", r"\log_b x = \frac{\ln x}{\ln b}", ""),
            ("Exponent product rule", r"a^m a^n = a^{m+n}", ""),
            ("Exponent power rule", r"(a^m)^n = a^{mn}", ""),
            ("Absolute value equivalence", r"|x| = a \iff x = a \text{ or } x = -a \quad (a \ge 0)", ""),
            ("AM-GM inequality", r"\frac{a+b}{2} \ge \sqrt{ab}, \quad a,b \ge 0", ""),
            ("Cauchy-Schwarz inequality", r"\left(\sum_{k=1}^n a_k b_k\right)^2 \le \left(\sum_{k=1}^n a_k^2\right)\left(\sum_{k=1}^n b_k^2\right)", ""),
            ("Complex modulus", r"|z|^2 = z\bar{z} = a^2+b^2, \quad z=a+bi", ""),
            ("Euler's formula", r"e^{i\theta} = \cos\theta + i\sin\theta", ""),
            ("De Moivre's theorem", r"(\cos\theta + i\sin\theta)^n = \cos(n\theta) + i\sin(n\theta)", ""),
            ("Fundamental theorem of algebra", r"p(z) = a_n\prod_{k=1}^{n}(z-z_k)", "Degree-n complex polynomial"),
        ],
        "Calculus": [
            ("Definition of derivative", r"f'(x) = \lim_{h \to 0}\frac{f(x+h)-f(x)}{h}", "Limit definition"),
            ("Power rule", r"\frac{d}{dx}x^n = nx^{n-1}", ""),
            ("Product rule", r"(fg)' = f'g + fg'", ""),
            ("Quotient rule", r"\left(\frac{f}{g}\right)' = \frac{f'g - fg'}{g^2}", ""),
            ("Chain rule", r"\frac{d}{dx}f(g(x)) = f'(g(x))g'(x)", ""),
            ("Derivative of sine", r"\frac{d}{dx}\sin x = \cos x", ""),
            ("Derivative of cosine", r"\frac{d}{dx}\cos x = -\sin x", ""),
            ("Derivative of tangent", r"\frac{d}{dx}\tan x = \sec^2 x", ""),
            ("Derivative of exponential", r"\frac{d}{dx}e^x = e^x", ""),
            ("Derivative of natural log", r"\frac{d}{dx}\ln x = \frac{1}{x}", ""),
            ("Integration by parts", r"\int u\,dv = uv - \int v\,du", ""),
            ("Fundamental theorem of calculus", r"\int_a^b f'(x)\,dx = f(b)-f(a)", ""),
            ("Taylor series", r"f(x) = \sum_{n=0}^{\infty} \frac{f^{(n)}(a)}{n!}(x-a)^n", "Expansion about a"),
            ("Maclaurin series for e^x", r"e^x = \sum_{n=0}^{\infty} \frac{x^n}{n!}", ""),
            ("Maclaurin series for sin x", r"\sin x = \sum_{n=0}^{\infty} \frac{(-1)^n x^{2n+1}}{(2n+1)!}", ""),
            ("Maclaurin series for cos x", r"\cos x = \sum_{n=0}^{\infty} \frac{(-1)^n x^{2n}}{(2n)!}", ""),
            ("Geometric series derivative", r"\frac{1}{(1-x)^2} = \sum_{n=1}^{\infty} n x^{n-1}, \quad |x|<1", ""),
            ("Gaussian integral", r"\int_{-\infty}^{\infty} e^{-x^2}\,dx = \sqrt{\pi}", ""),
            ("Dirichlet integral", r"\int_0^{\infty} \frac{\sin x}{x}\,dx = \frac{\pi}{2}", ""),
            ("Basel problem", r"\sum_{n=1}^{\infty}\frac{1}{n^2} = \frac{\pi^2}{6}", ""),
            ("Reciprocal square integral", r"\int_1^{\infty} \frac{1}{x^2}\,dx = 1", ""),
            ("L'Hôpital's rule", r"\lim_{x \to a}\frac{f(x)}{g(x)} = \lim_{x \to a}\frac{f'(x)}{g'(x)}", "0/0 or ∞/∞ form"),
            ("Mean value theorem", r"f'(c) = \frac{f(b)-f(a)}{b-a}, \quad c \in (a,b)", ""),
            ("Riemann sum", r"\int_a^b f(x)\,dx = \lim_{n\to\infty}\sum_{k=1}^{n} f(x_k^*)\Delta x", ""),
            ("Arc length of a curve", r"L = \int_a^b \sqrt{1 + (f'(x))^2}\,dx", ""),
            ("Surface of revolution", r"S = 2\pi\int_a^b f(x)\sqrt{1+(f'(x))^2}\,dx", ""),
            ("Polar area", r"A = \frac{1}{2}\int_{\alpha}^{\beta} r(\theta)^2\,d\theta", ""),
            ("Multivariable chain rule", r"\frac{\partial z}{\partial t} = \frac{\partial z}{\partial x}\frac{dx}{dt} + \frac{\partial z}{\partial y}\frac{dy}{dt}", ""),
            ("Green's theorem", r"\oint_C (P\,dx + Q\,dy) = \iint_D \left(\frac{\partial Q}{\partial x} - \frac{\partial P}{\partial y}\right)dA", ""),
            ("Stokes' theorem", r"\oint_{\partial S} \mathbf{F}\cdot d\mathbf{r} = \iint_S (\nabla \times \mathbf{F})\cdot d\mathbf{S}", ""),
            ("Divergence theorem", r"\iiint_V (\nabla\cdot\mathbf{F})\,dV = \oiint_{\partial V} \mathbf{F}\cdot d\mathbf{S}", ""),
        ],
        "Linear Algebra": [
            ("2×2 determinant", r"\det\begin{pmatrix} a & b \\ c & d \end{pmatrix} = ad - bc", ""),
            ("Matrix inverse (2×2)", r"\begin{pmatrix} a & b \\ c & d \end{pmatrix}^{-1} = \frac{1}{ad-bc}\begin{pmatrix} d & -b \\ -c & a \end{pmatrix}", ""),
            ("Eigenvalue equation", r"A\mathbf{v} = \lambda\mathbf{v}", ""),
            ("Characteristic polynomial", r"\det(A - \lambda I) = 0", ""),
            ("Cayley-Hamilton theorem", r"p_A(A) = 0", "Every square matrix satisfies its characteristic polynomial"),
            ("Rank-nullity theorem", r"\dim V = \operatorname{rank} T + \dim\ker T", ""),
            ("Cauchy-Schwarz for vectors", r"|\langle u,v\rangle| \le \|u\|\,\|v\|", ""),
            ("Gram-Schmidt step", r"u_k = v_k - \sum_{j=1}^{k-1}\frac{\langle v_k,u_j\rangle}{\langle u_j,u_j\rangle}u_j", ""),
            ("Linear transformation basis change", r"[T]_{B'} = P^{-1}[T]_B P", ""),
            ("Singular value decomposition", r"A = U\Sigma V^{\mathsf{T}}", ""),
            ("QR decomposition", r"A = QR", ""),
            ("LU decomposition", r"PA = LU", ""),
            ("Trace cyclic property", r"\operatorname{tr}(AB) = \operatorname{tr}(BA)", ""),
            ("Determinant of a product", r"\det(AB) = \det A \det B", ""),
            ("Norm equivalence", r"\|x\|_2 \le \|x\|_1 \le \sqrt{n}\|x\|_2", ""),
        ],
        "Geometry & Trigonometry": [
            ("Pythagorean theorem", r"a^2 + b^2 = c^2", ""),
            ("Law of cosines", r"c^2 = a^2 + b^2 - 2ab\cos C", ""),
            ("Law of sines", r"\frac{a}{\sin A} = \frac{b}{\sin B} = \frac{c}{\sin C}", ""),
            ("Area of a triangle", r"A = \frac{1}{2}ab\sin C", ""),
            ("Heron's formula", r"A = \sqrt{s(s-a)(s-b)(s-c)}", "s is the semiperimeter"),
            ("Circle area", r"A = \pi r^2", ""),
            ("Circle circumference", r"C = 2\pi r", ""),
            ("Sphere volume", r"V = \frac{4}{3}\pi r^3", ""),
            ("Sphere surface area", r"S = 4\pi r^2", ""),
            ("Cone volume", r"V = \frac{1}{3}\pi r^2 h", ""),
            ("Cylinder volume", r"V = \pi r^2 h", ""),
            ("Equation of a circle", r"(x-h)^2 + (y-k)^2 = r^2", ""),
            ("Ellipse equation", r"\frac{x^2}{a^2} + \frac{y^2}{b^2} = 1", ""),
            ("Hyperbola equation", r"\frac{x^2}{a^2} - \frac{y^2}{b^2} = 1", ""),
            ("Pythagorean identity", r"\sin^2\theta + \cos^2\theta = 1", ""),
            ("Angle addition (sine)", r"\sin(\alpha\pm\beta) = \sin\alpha\cos\beta \pm \cos\alpha\sin\beta", ""),
            ("Angle addition (cosine)", r"\cos(\alpha\pm\beta) = \cos\alpha\cos\beta \mp \sin\alpha\sin\beta", ""),
            ("Double angle (sine)", r"\sin 2\theta = 2\sin\theta\cos\theta", ""),
            ("Double angle (cosine)", r"\cos 2\theta = \cos^2\theta - \sin^2\theta = 2\cos^2\theta - 1", ""),
            ("Half-angle (sine)", r"\sin^2\frac{\theta}{2} = \frac{1-\cos\theta}{2}", ""),
            ("Sum to product", r"\sin A + \sin B = 2\sin\frac{A+B}{2}\cos\frac{A-B}{2}", ""),
            ("Euler relation for trig", r"\cos\theta = \frac{e^{i\theta}+e^{-i\theta}}{2}", ""),
            ("Distance between points", r"d = \sqrt{(x_2-x_1)^2 + (y_2-y_1)^2}", ""),
            ("Point-line distance", r"d = \frac{|Ax_0+By_0+C|}{\sqrt{A^2+B^2}}", ""),
            ("Curvature of a plane curve", r"\kappa = \frac{|y''|}{(1+(y')^2)^{3/2}}", ""),
        ],
        "Physics": [
            ("Newton's second law", r"\mathbf{F} = m\mathbf{a}", ""),
            ("Kinematic displacement", r"s = ut + \frac{1}{2}at^2", ""),
            ("Kinematic velocity", r"v^2 = u^2 + 2as", ""),
            ("Universal gravitation", r"\mathbf{F} = -G\frac{m_1 m_2}{r^2}\hat{\mathbf{r}}", ""),
            ("Work-energy theorem", r"W = \Delta K = \int \mathbf{F}\cdot d\mathbf{r}", ""),
            ("Kinetic energy", r"K = \frac{1}{2}mv^2", ""),
            ("Potential energy near Earth", r"U = mgh", ""),
            ("Momentum", r"\mathbf{p} = m\mathbf{v}", ""),
            ("Angular momentum", r"\mathbf{L} = \mathbf{r}\times\mathbf{p} = I\boldsymbol{\omega}", ""),
            ("Torque", r"\boldsymbol{\tau} = \mathbf{r}\times\mathbf{F}", ""),
            ("Moment of inertia", r"I = \sum_i m_i r_i^2 = \int r^2\,dm", ""),
            ("Simple harmonic oscillator", r"x(t) = A\cos(\omega t + \phi), \quad \omega = \sqrt{\frac{k}{m}}", ""),
            ("Pendulum period", r"T = 2\pi\sqrt{\frac{L}{g}}", "Small-angle approximation"),
            ("Wave equation", r"\frac{\partial^2 u}{\partial t^2} = c^2\nabla^2 u", ""),
            ("Schrödinger equation", r"i\hbar\frac{\partial\psi}{\partial t} = \hat{H}\psi", "Time-dependent form"),
            ("Time-independent Schrödinger equation", r"\hat{H}\psi = E\psi", ""),
            ("Heisenberg uncertainty principle", r"\Delta x\,\Delta p \ge \frac{\hbar}{2}", ""),
            ("de Broglie relation", r"\lambda = \frac{h}{p}", ""),
            ("Photoelectric equation", r"K_{\max} = h\nu - \phi", ""),
            ("Planck energy", r"E = h\nu = \hbar\omega", ""),
            ("Mass-energy equivalence", r"E = mc^2", ""),
            ("Lorentz factor", r"\gamma = \frac{1}{\sqrt{1 - v^2/c^2}}", ""),
            ("Time dilation", r"\Delta t = \gamma\Delta\tau", ""),
            ("Length contraction", r"L = \frac{L_0}{\gamma}", ""),
            ("Maxwell's equations (differential)", r"\begin{aligned} \nabla\cdot\mathbf{E} &= \frac{\rho}{\varepsilon_0} & \nabla\cdot\mathbf{B} &= 0 \\ \nabla\times\mathbf{E} &= -\frac{\partial\mathbf{B}}{\partial t} & \nabla\times\mathbf{B} &= \mu_0\mathbf{J} + \mu_0\varepsilon_0\frac{\partial\mathbf{E}}{\partial t} \end{aligned}", ""),
            ("Ampère-Maxwell law", r"\nabla\times\mathbf{B} = \mu_0\mathbf{J} + \mu_0\varepsilon_0\frac{\partial\mathbf{E}}{\partial t}", ""),
            ("Faraday's law", r"\nabla\times\mathbf{E} = -\frac{\partial\mathbf{B}}{\partial t}", ""),
            ("Coulomb's law", r"\mathbf{F} = \frac{1}{4\pi\varepsilon_0}\frac{q_1 q_2}{r^2}\hat{\mathbf{r}}", ""),
            ("Electric potential energy", r"U = \frac{1}{4\pi\varepsilon_0}\frac{q_1 q_2}{r}", ""),
            ("Ideal gas law", r"PV = nRT", ""),
            ("First law of thermodynamics", r"\Delta U = Q - W", ""),
            ("Entropy change (reversible)", r"\Delta S = \int \frac{dQ_{\mathrm{rev}}}{T}", ""),
            ("Stefan-Boltzmann law", r"P = \varepsilon\sigma A T^4", ""),
            ("Doppler effect (sound)", r"f' = f\frac{v \pm v_o}{v \mp v_s}", ""),
            ("Snell's law", r"n_1\sin\theta_1 = n_2\sin\theta_2", ""),
            ("Lens equation", r"\frac{1}{f} = \frac{1}{d_o} + \frac{1}{d_i}", ""),
        ],
        "Probability & Statistics": [
            ("Expected value (discrete)", r"\mathbb{E}[X] = \sum_x x\,P(X=x)", ""),
            ("Variance", r"\operatorname{Var}(X) = \mathbb{E}[(X-\mu)^2] = \mathbb{E}[X^2] - \mu^2", ""),
            ("Standard deviation", r"\sigma = \sqrt{\operatorname{Var}(X)}", ""),
            ("Linearity of expectation", r"\mathbb{E}[aX+bY] = a\mathbb{E}[X] + b\mathbb{E}[Y]", ""),
            ("Bayes' theorem", r"P(A\mid B) = \frac{P(B\mid A)P(A)}{P(B)}", ""),
            ("Law of total probability", r"P(A) = \sum_i P(A\mid B_i)P(B_i)", ""),
            ("Binomial probability", r"P(X=k) = \binom{n}{k}p^k(1-p)^{n-k}", ""),
            ("Poisson probability", r"P(X=k) = \frac{\lambda^k e^{-\lambda}}{k!}", ""),
            ("Normal density", r"f(x) = \frac{1}{\sigma\sqrt{2\pi}}e^{-\frac{(x-\mu)^2}{2\sigma^2}}", ""),
            ("Exponential density", r"f(x) = \lambda e^{-\lambda x}, \quad x \ge 0", ""),
            ("Central limit theorem", r"\frac{\bar{X}_n - \mu}{\sigma/\sqrt{n}} \xrightarrow{d} N(0,1)", ""),
            ("Chebyshev's inequality", r"P(|X-\mu| \ge k\sigma) \le \frac{1}{k^2}", ""),
            ("Covariance", r"\operatorname{Cov}(X,Y) = \mathbb{E}[(X-\mu_X)(Y-\mu_Y)]", ""),
            ("Pearson correlation", r"\rho_{X,Y} = \frac{\operatorname{Cov}(X,Y)}{\sigma_X\sigma_Y}", ""),
            ("Ordinary least squares slope", r"\hat{\beta}_1 = \frac{\sum (x_i-\bar{x})(y_i-\bar{y})}{\sum (x_i-\bar{x})^2}", ""),
            ("Moment generating function", r"M_X(t) = \mathbb{E}[e^{tX}]", ""),
            ("Information entropy", r"H(X) = -\sum_x P(x)\log_2 P(x)", ""),
        ],
        "Differential Equations": [
            ("Separable ODE", r"\frac{dy}{dx} = g(x)h(y) \implies \int\frac{dy}{h(y)} = \int g(x)\,dx", ""),
            ("First-order linear ODE", r"y' + P(x)y = Q(x)", ""),
            ("Integrating factor", r"\mu(x) = e^{\int P(x)\,dx}", ""),
            ("Second-order linear ODE", r"ay'' + by' + cy = 0", ""),
            ("Characteristic equation", r"ar^2 + br + c = 0", ""),
            ("Damped oscillator solution", r"y(t) = e^{-\zeta\omega_0 t}\left(A\cos\omega_d t + B\sin\omega_d t\right)", ""),
            ("Heat equation", r"\frac{\partial u}{\partial t} = \alpha\frac{\partial^2 u}{\partial x^2}", ""),
            ("Laplace transform of derivative", r"\mathcal{L}\{f'(t)\} = sF(s) - f(0)", ""),
            ("Laplace transform of e^{at}", r"\mathcal{L}\{e^{at}\} = \frac{1}{s-a}", ""),
            ("Convolution theorem", r"\mathcal{L}\{f*g\} = F(s)G(s)", ""),
            ("Fourier transform pair", r"\hat{f}(\xi) = \int_{-\infty}^{\infty} f(x)e^{-2\pi i x\xi}\,dx", ""),
            ("Euler-Lagrange equation", r"\frac{\partial L}{\partial q} - \frac{d}{dt}\frac{\partial L}{\partial \dot{q}} = 0", ""),
        ],
        "Discrete Mathematics & Logic": [
            ("Pigeonhole principle", r"N > \left\lfloor \frac{N-1}{k}\right\rfloor \implies \exists \text{ box with at least } \left\lceil\frac{N}{k}\right\rceil", ""),
            ("Inclusion-exclusion (two sets)", r"|A\cup B| = |A|+|B|-|A\cap B|", ""),
            ("Handshaking lemma", r"\sum_{v\in V}\deg(v) = 2|E|", ""),
            ("Euler's formula for planar graphs", r"V - E + F = 2", "Connected planar graph"),
            ("Cartesian product cardinality", r"|A\times B| = |A||B|", ""),
            ("De Morgan's law", r"\neg(p\land q) \equiv \neg p \lor \neg q", ""),
            ("Contrapositive", r"p\to q \equiv \neg q \to \neg p", ""),
            ("Implication equivalence", r"p\to q \equiv \neg p \lor q", ""),
            ("Quantifier negation", r"\neg(\forall x\,P(x)) \equiv \exists x\,\neg P(x)", ""),
            ("Master theorem", r"T(n) = aT(n/b) + f(n)", ""),
            ("Big-O definition", r"f(n)=O(g(n)) \iff \exists c,n_0>0: |f(n)|\le c|g(n)| \ \forall n\ge n_0", ""),
            ("Euler's identity", r"e^{i\pi}+1=0", ""),
        ],
        "Chemistry": [
            ("Photosynthesis", r"\ce{6CO2 + 6H2O ->[h\nu][chlorophyll] C6H12O6 + 6O2}", "Light-driven carbohydrate synthesis"),
            ("Combustion of methane", r"\ce{CH4 + 2O2 -> CO2 + 2H2O}", ""),
            ("Combustion of propane", r"\ce{C3H8 + 5O2 -> 3CO2 + 4H2O}", ""),
            ("Water autoionization", r"\ce{2H2O <=> H3O+ + OH-}", ""),
            ("Ammonia synthesis (Haber)", r"\ce{N2 + 3H2 <=> 2NH3}", ""),
            ("Acetic acid dissociation", r"\ce{CH3COOH + H2O <=> CH3COO- + H3O+}", ""),
            ("Neutralization", r"\ce{HCl + NaOH -> NaCl + H2O}", ""),
            ("Carbonate with acid", r"\ce{CaCO3 + 2HCl -> CaCl2 + H2O + CO2 ^}", ""),
            ("Nuclear alpha decay", r"\ce{^{238}_{92}U -> ^{234}_{90}Th + ^{4}_{2}He}", ""),
            ("Nuclear beta decay", r"\ce{^{14}_{6}C -> ^{14}_{7}N + ^{0}_{-1}e + \bar{\nu}_e}", ""),
            ("Gibbs free energy", r"\Delta G = \Delta H - T\Delta S", ""),
            ("Equilibrium constant", r"K_{\mathrm{eq}} = \frac{\prod_i [\mathrm{products}]_i^{\nu_i}}{\prod_j [\mathrm{reactants}]_j^{\nu_j}}", ""),
            ("Nernst equation", r"E = E^{\circ} - \frac{RT}{nF}\ln Q", ""),
            ("Henderson-Hasselbalch", r"\mathrm{pH} = \mathrm{p}K_a + \log\frac{[\ce{A-}]}{[\ce{HA}]}", ""),
            ("Arrhenius equation", r"k = A e^{-E_a/(RT)}", ""),
            ("Ideal gas density", r"\rho = \frac{PM}{RT}", ""),
            ("Beer-Lambert law", r"A = \varepsilon \ell c", ""),
            ("First law of thermochemistry", r"\Delta H_{\mathrm{rxn}} = \sum \Delta H_f(\mathrm{products}) - \sum \Delta H_f(\mathrm{reactants})", ""),
            ("Hydrated copper sulfate", r"\ce{CuSO4.5H2O <=> CuSO4 + 5H2O}", ""),
            ("Polyatomic ion example", r"\ce{Ca(OH)2 + 2HCl -> CaCl2 + 2H2O}", ""),
            ("Ozone formation", r"\ce{3O2 <=>[UV] 2O3}", ""),
            ("Redox example", r"\ce{MnO4- + 5Fe^2+ + 8H+ -> Mn^2+ + 5Fe^3+ + 4H2O}", ""),
            ("Electrolysis of water", r"\ce{2H2O ->[electricity] 2H2 + O2}", ""),
            ("Ammonium equilibrium", r"\ce{NH3 + H2O <=> NH4+ + OH-}", ""),
            ("Standard enthalpy notation", r"\Delta H^{\circ}_{298\,\mathrm{K}} = -285.8\ \mathrm{kJ\,mol^{-1}}", ""),
        ],
    }
    for cat, items in curated.items():
        for title, latex, desc in items:
            add(title, latex, cat, desc)

    # Generated families: derivative and integral table entries (genuinely useful, deterministic).
    derivative_rules = [
        ("x^n", "n x^{n-1}"), ("\\sin x", "\\cos x"), ("\\cos x", "-\\sin x"),
        ("\\tan x", "\\sec^2 x"), ("\\cot x", "-\\csc^2 x"), ("\\sec x", "\\sec x\\tan x"),
        ("\\csc x", "-\\csc x\\cot x"), ("\\arcsin x", "\\frac{1}{\\sqrt{1-x^2}}"),
        ("\\arccos x", "-\\frac{1}{\\sqrt{1-x^2}}"), ("\\arctan x", "\\frac{1}{1+x^2}"),
        ("\\sinh x", "\\cosh x"), ("\\cosh x", "\\sinh x"), ("\\tanh x", "\\operatorname{sech}^2 x"),
        ("e^x", "e^x"), ("a^x", "a^x\\ln a"), ("\\ln x", "\\frac{1}{x}"),
        ("\\log_a x", "\\frac{1}{x\\ln a}"), ("\\sqrt{x}", "\\frac{1}{2\\sqrt{x}}"),
        ("\\frac{1}{x}", "-\\frac{1}{x^2}"), ("\\operatorname{arsinh} x", "\\frac{1}{\\sqrt{x^2+1}}"),
    ]
    for f, d in derivative_rules:
        add(f"Derivative of {f.replace(chr(92), '')}", rf"\frac{{d}}{{dx}}\left({f}\right) = {d}", "Calculus", "Derivative table entry", ("derivative", "differentiation"))
    integrals = [
        ("x^n", "\\frac{x^{n+1}}{n+1}+C"), ("\\frac{1}{x}", "\\ln|x|+C"),
        ("e^x", "e^x+C"), ("a^x", "\\frac{a^x}{\\ln a}+C"),
        ("\\sin x", "-\\cos x+C"), ("\\cos x", "\\sin x+C"),
        ("\\sec^2 x", "\\tan x+C"), ("\\csc^2 x", "-\\cot x+C"),
        ("\\tan x", "-\\ln|\\cos x|+C"), ("\\cot x", "\\ln|\\sin x|+C"),
        ("\\frac{1}{1+x^2}", "\\arctan x+C"), ("\\frac{1}{\\sqrt{1-x^2}}", "\\arcsin x+C"),
        ("\\ln x", "x\\ln x - x + C"), ("\\sqrt{x}", "\\frac{2}{3}x^{3/2}+C"),
        ("\\sinh x", "\\cosh x+C"), ("\\cosh x", "\\sinh x+C"),
    ]
    for f, F in integrals:
        add(f"Integral of {f.replace(chr(92), '')}", rf"\int {f}\,dx = {F}", "Calculus", "Indefinite integral table entry", ("integral", "antiderivative"))
    # Common unit conversion identities
    for a, b, expr in [
        ("miles to kilometres", "1.609344 km", r"1\ \mathrm{mi} = 1.609344\ \mathrm{km}"),
        ("feet to metres", "0.3048 m", r"1\ \mathrm{ft} = 0.3048\ \mathrm{m}"),
        ("inches to centimetres", "2.54 cm", r"1\ \mathrm{in} = 2.54\ \mathrm{cm}"),
        ("pounds to kilograms", "0.45359237 kg", r"1\ \mathrm{lb} = 0.45359237\ \mathrm{kg}"),
        ("atmospheres to pascals", "101325 Pa", r"1\ \mathrm{atm} = 101325\ \mathrm{Pa}"),
        ("electron volts to joules", "1.602176634e-19 J", r"1\ \mathrm{eV} = 1.602176634 \times 10^{-19}\ \mathrm{J}"),
        ("calories to joules", "4.184 J", r"1\ \mathrm{cal} = 4.184\ \mathrm{J}"),
        ("kilowatt-hours to joules", "3.6e6 J", r"1\ \mathrm{kWh} = 3.6\times 10^6\ \mathrm{J}"),
    ]:
        add(f"Conversion: {a}", expr, "Units & Constants", "Unit conversion identity", ("units", "conversion"))
    # Physical constants
    constants = [
        ("Speed of light in vacuum", r"c = 299\,792\,458\ \mathrm{m\,s^{-1}}"),
        ("Planck constant", r"h = 6.626\,070\,15\times 10^{-34}\ \mathrm{J\,s}"),
        ("Reduced Planck constant", r"\hbar = 1.054\,571\,817\times 10^{-34}\ \mathrm{J\,s}"),
        ("Elementary charge", r"e = 1.602\,176\,634\times 10^{-19}\ \mathrm{C}"),
        ("Boltzmann constant", r"k_B = 1.380\,649\times 10^{-23}\ \mathrm{J\,K^{-1}}"),
        ("Avogadro constant", r"N_A = 6.022\,140\,76\times 10^{23}\ \mathrm{mol^{-1}}"),
        ("Gas constant", r"R = 8.314\,462\,618\ \mathrm{J\,mol^{-1}\,K^{-1}}"),
        ("Gravitational constant", r"G = 6.674\,30\times 10^{-11}\ \mathrm{m^3\,kg^{-1}\,s^{-2}}"),
        ("Electron mass", r"m_e = 9.109\,383\,7015\times 10^{-31}\ \mathrm{kg}"),
        ("Proton mass", r"m_p = 1.672\,621\,923\,69\times 10^{-27}\ \mathrm{kg}"),
        ("Vacuum permittivity", r"\varepsilon_0 = 8.854\,187\,8128\times 10^{-12}\ \mathrm{F\,m^{-1}}"),
        ("Vacuum permeability", r"\mu_0 = 1.256\,637\,062\,12\times 10^{-6}\ \mathrm{N\,A^{-2}}"),
    ]
    for title, latex in constants:
        add(title, latex, "Units & Constants", "CODATA physical constant", ("physics", "constants"))

    # --- Generated conversion / identity families ---------------------------------
    try:
        import sys as _sys
        _sys.path.insert(0, str(ROOT))
        from equation_editor.units import parse_unit as _parse_unit
        # The published conversion catalogue. Units are resolved through
        # parse_unit so prefixed and compound symbols (ms, m2, mL, kJ, ...)
        # resolve instead of looking up canonical symbols only; the six scale
        # symbols absent from the published library (km, cm, mm, µm, mg, m/s)
        # stay out so the full run reproduces the published 813 entries.
        unit_groups = {
            'Length': ['m','in','ft','yd','mi','nmi','ly','au'],
            'Mass': ['kg','g','lb','oz','t','ton','stone','ct'],
            'Time': ['s','ms','min','h','day','week','year'],
            'Area': ['m2','cm2','km2','ha','acre','ft2','in2','mi2'],
            'Volume': ['L','mL','m3','gal','qt','pt','cup','floz','tbsp','tsp','ft3','in3'],
            'Energy': ['J','kJ','cal','kcal','Wh','kWh','eV','keV','MeV','GeV','BTU','erg'],
            'Power': ['W','kW','MW','hp'],
            'Pressure': ['Pa','kPa','MPa','bar','mbar','atm','torr','psi'],
            'Frequency': ['Hz','kHz','MHz','GHz'],
            'Data': ['bit','byte','kB','MB','GB','TB','KiB','MiB','GiB','TiB'],
            'Speed': ['km/h','mph','knot','ft/s'],
            'Angle': ['rad','deg','arcmin','arcsec','rev','grad'],
            'Temperature': ['K','°C','°F','°R'],
        }
        def _tex_unit(u):
            u = u.replace('µ', r'\mu ').replace('°', r'^\circ ')
            return (u.replace('m2','m^2').replace('cm2','cm^2').replace('km2','km^2')
                     .replace('ft2','ft^2').replace('in2','in^2').replace('mi2','mi^2')
                     .replace('m3','m^3').replace('ft3','ft^3').replace('in3','in^3')
                     .replace('m/s', r'm\,s^{-1}').replace('km/h', r'km\,h^{-1}'))
        for group, units in unit_groups.items():
            for i, a in enumerate(units):
                for b in units[i+1:]:
                    try:
                        ua, ub = _parse_unit(a), _parse_unit(b)
                    except Exception:
                        continue
                    if ua.dims != ub.dims:
                        continue
                    if ua.kind == 'temp' or ub.kind == 'temp':
                        val = (1.0 * float(ua.factor) + float(ua.offset) - float(ub.offset)) / float(ub.factor)
                    else:
                        val = float(ua.factor) / float(ub.factor)
                    add(f'Conversion: 1 {a} to {b}',
                        f'1\\ \\mathrm{{{_tex_unit(a)}}} = {val:.8g}\\ \\mathrm{{{_tex_unit(b)}}}',
                        'Units & Constants', f'{group} conversion identity', ('units', 'conversion', group.lower()))
    except Exception as exc:
        print('unit conversion generation skipped:', exc)

    import math as _math
    for n in range(2, 17):
        terms = []
        for k in range(n + 1):
            c = _math.comb(n, k); parts = []
            if c != 1 or k == 0: parts.append(str(c))
            if n - k > 0: parts.append('a' if n - k == 1 else f'a^{n-k}')
            if k > 0: parts.append('b' if k == 1 else f'b^{k}')
            terms.append(''.join(parts))
        add(f'Binomial expansion (a+b)^{n}', ' + '.join(terms), 'Algebra', f'Expansion of (a+b)^{n}', ('binomial', 'identity'))
    for n in range(2, 21):
        add(f'Derivative of x^{n}', rf'\frac{{d}}{{dx}}x^{{{n}}} = {n}x^{{{n-1}}}', 'Calculus', 'Power rule', ('derivative', 'power-rule'))
        add(f'Integral of x^{n}', rf'\int x^{{{n}}}\,dx = \frac{{x^{{{n+1}}}}}{{{n+1}}} + C', 'Calculus', 'Power rule for integration', ('integral', 'power-rule'))
    for name, f, series in [
        ('e^x', 'e^x', r'\sum_{n=0}^{\infty}\frac{x^n}{n!}'),
        ('sin x', r'\sin x', r'\sum_{n=0}^{\infty}\frac{(-1)^n x^{2n+1}}{(2n+1)!}'),
        ('cos x', r'\cos x', r'\sum_{n=0}^{\infty}\frac{(-1)^n x^{2n}}{(2n)!}'),
        ('1/(1-x)', r'\frac{1}{1-x}', r'\sum_{n=0}^{\infty}x^n,\quad |x|<1'),
        ('ln(1+x)', r'\ln(1+x)', r'\sum_{n=1}^{\infty}\frac{(-1)^{n+1}x^n}{n},\quad |x|\le 1'),
        ('arctan x', r'\arctan x', r'\sum_{n=0}^{\infty}\frac{(-1)^n x^{2n+1}}{2n+1},\quad |x|\le 1'),
        ('sinh x', r'\sinh x', r'\sum_{n=0}^{\infty}\frac{x^{2n+1}}{(2n+1)!}'),
        ('cosh x', r'\cosh x', r'\sum_{n=0}^{\infty}\frac{x^{2n}}{(2n)!}'),
    ]:
        add(f'Maclaurin series for {name}', f'{f} = {series}', 'Calculus', 'Taylor series about 0', ('series', 'taylor'))
    for deg in range(0, 360, 15):
        rad = _math.radians(deg)
        exact = {0: '0', 0.5: r'\frac{1}{2}', -0.5: r'-\frac{1}{2}', 1: '1', -1: '-1',
                 _math.sqrt(2)/2: r'\frac{\sqrt{2}}{2}', -_math.sqrt(2)/2: r'-\frac{\sqrt{2}}{2}',
                 _math.sqrt(3)/2: r'\frac{\sqrt{3}}{2}', -_math.sqrt(3)/2: r'-\frac{\sqrt{3}}{2}'}
        sv = next((v for k, v in exact.items() if abs(_math.sin(rad) - k) < 1e-9), f'{_math.sin(rad):.4f}')
        cv = next((v for k, v in exact.items() if abs(_math.cos(rad) - k) < 1e-9), f'{_math.cos(rad):.4f}')
        add(f'Exact trig values at {deg}°', rf'\sin({deg}^\circ) = {sv}, \quad \cos({deg}^\circ) = {cv}', 'Geometry & Trigonometry', 'Unit-circle values', ('trigonometry', 'exact-values'))
    for n in range(3, 25):
        add(f'Regular {n}-gon interior angle', rf'\theta_n = \frac{{(n-2)\cdot 180^\circ}}{{n}} = {((n-2)*180/n):.4g}^\circ', 'Geometry & Trigonometry', 'Interior angle of a regular polygon', ('polygon', 'geometry'))
    count = 0
    for m in range(2, 22):
        for n in range(1, m):
            if (m - n) % 2 == 1 and _math.gcd(m, n) == 1 and count < 70:
                a, b, c = m*m - n*n, 2*m*n, m*m + n*n
                add(f'Pythagorean triple ({a}, {b}, {c})', rf'{a}^2 + {b}^2 = {c}^2', 'Geometry & Trigonometry', 'Primitive Pythagorean triple', ('pythagorean', 'triples'))
                count += 1
    for n in range(1, 21):
        a, b, c, d = (2, 3*n + 1, 2*n, 2*n + 2) if n % 2 == 1 else (1, (3*n + 1)//2, n, n + 1)
        lhs = ('' if a == 1 else str(a)) + f'C{n if n > 1 else ""}H{2*n+2}' + ' + ' + ('' if b == 1 else str(b)) + 'O2'
        rhs = ('' if c == 1 else str(c)) + 'CO2 + ' + ('' if d == 1 else str(d)) + 'H2O'
        add(f'Alkane combustion C{n}H{2*n+2}', rf'\ce{{{lhs} -> {rhs}}}', 'Chemistry', 'Complete combustion of an alkane', ('chemistry', 'combustion', 'alkane'))
    for n in range(2, 17):
        a, b, c, d = (2, 3*n, 2*n, 2*n) if n % 2 == 1 else (1, 3*n//2, n, n)
        lhs = ('' if a == 1 else str(a)) + f'C{n}H{2*n}' + ' + ' + ('' if b == 1 else str(b)) + 'O2'
        rhs = ('' if c == 1 else str(c)) + 'CO2 + ' + ('' if d == 1 else str(d)) + 'H2O'
        add(f'Alkene combustion C{n}H{2*n}', rf'\ce{{{lhs} -> {rhs}}}', 'Chemistry', 'Complete combustion of an alkene', ('chemistry', 'combustion', 'alkene'))

    return {"version": 1, "count": len(entries), "categories": sorted({e["category"] for e in entries}), "equations": entries}



def build_latex_js(symbols: dict):
    """Emit synchronous LaTeX symbol tables for the browser/Node core."""
    commands = {}
    for s in symbols["symbols"]:
        for cmd in s["latex"]:
            if not cmd.startswith("\\") or len(cmd) < 2:
                continue
            name = cmd[1:]
            if name.isalpha() or name in {"|", "{", "}", "_", "%", "&", "#", "$", ",", ":", ";", "!", " ", ">"}:
                commands.setdefault(name, s["char"])
    commands.update({
        "cdot": "·", "ldots": "…", "cdots": "⋯", "vdots": "⋮", "ddots": "⋱",
        "quad": "\u2003", "qquad": "\u2003\u2003", ",": "\u2009", ":": "\u2005",
        "!": "\u200b", ";": "\u2004", " ": "\u00a0",
    })
    char_pref = {}
    order = ["alpha","beta","gamma","delta","epsilon","varepsilon","zeta","eta","theta","vartheta","iota","kappa","lambda","mu","nu","xi","pi","rho","sigma","tau","upsilon","phi","varphi","chi","psi","omega",
             "Gamma","Delta","Theta","Lambda","Xi","Pi","Sigma","Upsilon","Phi","Psi","Omega",
             "pm","mp","times","div","cdot","ast","star","circ","bullet","oplus","ominus","otimes","oslash","odot","cap","cup","vee","wedge","setminus","le","leq","ge","geq","ne","neq","equiv","sim","simeq","approx","cong","propto","ll","gg","subset","supset","subseteq","supseteq","in","ni","notin","forall","exists","nexists","neg","land","lor","to","rightarrow","leftarrow","leftrightarrow","Rightarrow","Leftarrow","Leftrightarrow","mapsto","longrightarrow","longleftarrow","longleftrightarrow","Longrightarrow","Longleftarrow","Longleftrightarrow","uparrow","downarrow","updownarrow","infty","partial","nabla","hbar","ell","wp","Re","Im","aleph","emptyset","varnothing","top","bot","angle","triangle","square","blacksquare","therefore","because","ldots","cdots","vdots","ddots","sum","prod","coprod","int","iint","iiint","oint","oiint","oiiint","bigcup","bigcap","bigvee","bigwedge","bigoplus","bigotimes","bigodot","ldots","quad","qquad"]
    for name in order:
        if name in commands:
            ch = commands[name]
            char_pref.setdefault(ch, "\\" + name)
    for name, ch in commands.items():
        char_pref.setdefault(ch, "\\" + name)
    js = "// Generated by scripts/build_data.py — do not edit by hand.\n"
    js += "export const LATEX_COMMANDS = " + json.dumps(commands, ensure_ascii=False, separators=(",", ":")) + ";\n"
    js += "export const CHAR_TO_LATEX = " + json.dumps(char_pref, ensure_ascii=False, separators=(",", ":")) + ";\n"
    write_text_lf(ROOT / "app" / "js" / "core" / "latex-symbols.js", js)

def main():
    symbols = build_symbols()
    write_text_lf(APP_DATA / "symbols.json", json.dumps(symbols, ensure_ascii=False, separators=(",", ":")))
    build_latex_js(symbols)
    metrics = build_font_metrics(symbols)
    write_text_lf(APP_DATA / "font-metrics.json", json.dumps(metrics, separators=(",", ":")))
    templates = build_templates()
    write_text_lf(APP_DATA / "templates.json", json.dumps(templates, ensure_ascii=False, indent=1))
    write_classic_toolbar_data(templates)
    eqs = build_equations()
    write_text_lf(APP_DATA / "equations.json", json.dumps(eqs, ensure_ascii=False, separators=(",", ":")))
    build_presets()
    print(f"symbols: {symbols['count']}  latex aliases: {len(symbols['latexAliases'])}")
    print(f"font metrics: {len(metrics['widths'])} glyphs, {len(metrics['math'])} MATH constants")
    print(f"templates: {sum(len(c['templates']) for c in templates['categories'])} in {len(templates['categories'])} categories")
    print(f"equations: {eqs['count']} in {len(eqs['categories'])} categories")
    print(f"presets: {len(list(PRESETS.glob('*.eqp')))}")


if __name__ == "__main__":
    main()
