"""MathML (Presentation MathML) export and import for the codec AST.

Export produces clean Presentation MathML 3 with Unicode symbols (so it works
without entity definitions).  Import converts common Presentation MathML back
to LaTeX and reuses the LaTeX parser, which keeps one canonical AST pathway.
"""

from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional, Tuple

from . import ast_nodes as A
from . import chem as chemmod

MATHML_NS = "http://www.w3.org/1998/Math/MathML"

GREEK_UNICODE = {
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ϵ",
    "varepsilon": "ε", "zeta": "ζ", "eta": "η", "theta": "θ", "vartheta": "ϑ",
    "iota": "ι", "kappa": "κ", "lambda": "λ", "mu": "μ", "nu": "ν", "xi": "ξ",
    "omicron": "ο", "pi": "π", "varpi": "ϖ", "rho": "ρ", "varrho": "ϱ",
    "sigma": "σ", "varsigma": "ς", "tau": "τ", "upsilon": "υ", "phi": "ϕ",
    "varphi": "φ", "chi": "χ", "psi": "ψ", "omega": "ω",
    "Gamma": "Γ", "Delta": "Δ", "Theta": "Θ", "Lambda": "Λ", "Xi": "Ξ",
    "Pi": "Π", "Sigma": "Σ", "Upsilon": "Υ", "Phi": "Φ", "Psi": "Ψ", "Omega": "Ω",
}

SYMBOL_UNICODE = {
    "+": "+", "-": "−", "=": "=", "<": "<", ">": ">", "(": "(", ")": ")",
    "[": "[", "]": "]", "|": "|", "\\|": "‖", "\\{": "{", "\\}": "}",
    "\\langle": "⟨", "\\rangle": "⟩", "\\lfloor": "⌊", "\\rfloor": "⌋",
    "\\lceil": "⌈", "\\rceil": "⌉", "\\lvert": "|", "\\rvert": "|",
    "\\lVert": "‖", "\\rVert": "‖", "\\vert": "|", "\\Vert": "‖",
    "plusminus": "±", "minusplus": "∓", "times": "×", "cdot": "⋅", "div": "÷",
    "ast": "∗", "star": "⋆", "circ": "∘", "bullet": "∙", "oplus": "⊕",
    "ominus": "⊖", "otimes": "⊗", "oslash": "⊘", "odot": "⊙", "cup": "∪",
    "cap": "∩", "sqcup": "⊔", "sqcap": "⊓", "vee": "∨", "wedge": "∧",
    "setminus": "∖", "wr": "≀", "diamond": "⋄", "triangleleft": "◁",
    "triangleright": "▷", "bigtriangleup": "△", "bigtriangledown": "▽",
    "ldots": "…", "cdots": "⋯", "vdots": "⋮", "ddots": "⋱", "dots": "…",
    "angle": "∠", "triangle": "△", "square": "□", "blacksquare": "■",
    "lozenge": "◊", "clubsuit": "♣", "diamondsuit": "♢", "heartsuit": "♡",
    "spadesuit": "♠", "flat": "♭", "natural": "♮", "sharp": "♯",
    "prime": "′", "degree": "°", "forall": "∀", "exists": "∃", "nexists": "∄",
    "neg": "¬", "land": "∧", "lor": "∨", "top": "⊤", "bot": "⊥",
    "emptyset": "∅", "partial": "∂", "nabla": "∇", "infty": "∞",
    "hbar": "ℏ", "ell": "ℓ", "wp": "℘", "Re": "ℜ", "Im": "ℑ",
    "aleph": "ℵ", "beth": "ℶ", "gimel": "ℷ", "imath": "ı", "jmath": "ȷ",
    "surd": "√", "checkmark": "✓", "maltese": "✠", "backslash": "\\",
    "therefore": "∴", "because": "∵", "complement": "∁", "mho": "℧",
    "eth": "ð", "varnothing": "∅", "nmid": "∤", "nparallel": "∦",
    "nsubseteq": "⊈", "nsupseteq": "⊉", "subsetneq": "⊊", "supsetneq": "⊋",
}

BINOP_UNICODE = {
    "pm": "±", "mp": "∓", "cup": "∪", "cap": "∩", "sqcup": "⊔", "sqcap": "⊓",
    "vee": "∨", "wedge": "∧", "land": "∧", "lor": "∨", "oplus": "⊕",
    "ominus": "⊖", "otimes": "⊗", "oslash": "⊘", "odot": "⊙", "circ": "∘",
    "setminus": "∖", "wr": "≀", "diamond": "⋄", "triangleleft": "◁",
    "triangleright": "▷", "bigtriangleup": "△", "bigtriangledown": "▽",
    "div": "÷", "cdot": "⋅", "times": "×", "bmod": "mod", "pmod": "(mod",
    "amalg": "⨿", "star": "⋆", "bullet": "∙",
}

REL_UNICODE = {
    "=": "=", "<": "<", ">": ">", ":": ":", "<=": "≤", ">=": "≥", "!=": "≠",
    "approx": "≈", "equiv": "≡", "sim": "∼", "simeq": "≃", "cong": "≅",
    "propto": "∝", "to": "→", "from": "←", "leftrightarrow": "↔",
    "implies": "⇒", "impliedby": "⇐", "iff": "⇔", "mapsto": "↦",
    "in": "∈", "notin": "∉", "contains": "∋", "subset": "⊂",
    "subseteq": "⊆", "supset": "⊃", "supseteq": "⊇", "perp": "⊥",
    "parallel": "∥", "mid": "∣", "models": "⊨", "vdash": "⊢",
    "doteq": "≐", "asymp": "≍", "ll": "≪", "gg": "≫", "prec": "≺",
    "succ": "≻", "preceq": "⪯", "succeq": "⪰", "bowtie": "⋈",
    "Join": "⋈", "smile": "⌣", "frown": "⌢", "nmid": "∤",
    "nparallel": "∦", "nsubseteq": "⊈", "nsupseteq": "⊉",
    "subsetneq": "⊊", "supsetneq": "⊋", "trianglelefteq": "⊴",
    "trianglerighteq": "⊵",
}

BIGOP_UNICODE = {
    "sum": "∑", "prod": "∏", "coprod": "∐", "int": "∫", "oint": "∮",
    "iint": "∬", "iiint": "∭", "iiiint": "⨌", "idotsint": "∫⋯∫",
    "bigcup": "⋃", "bigcap": "⋂", "bigvee": "⋁", "bigwedge": "⋀",
    "bigoplus": "⨁", "bigotimes": "⨂", "bigodot": "⨀", "biguplus": "⨄",
    "bigsqcup": "⨆", "lim": "lim", "limsup": "lim sup", "liminf": "lim inf",
    "max": "max", "min": "min", "sup": "sup", "inf": "inf", "det": "det",
    "gcd": "gcd", "Pr": "Pr", "arg": "arg", "ker": "ker", "dim": "dim",
    "hom": "hom",
}

ACCENT_UNICODE = {
    "hat": "^", "widehat": "^", "check": "ˇ", "breve": "˘", "acute": "´",
    "grave": "`", "tilde": "~", "widetilde": "~", "bar": "¯", "overline": "‾",
    "underline": "_", "vec": "→", "dot": "˙", "ddot": "¨", "dddot": "⃛",
    "ddddot": "⃜", "mathring": "˚", "overrightarrow": "→", "overleftarrow": "←",
    "overleftrightarrow": "↔", "underrightarrow": "→", "underleftarrow": "←",
    "overbrace": "⏞", "underbrace": "⏟", "widecheck": "ˇ",
}

FONT_MATHVARIANT = {
    "bb": "double-struck", "cal": "script", "bf": "bold", "rm": "normal",
    "it": "italic", "sf": "sans-serif", "tt": "monospace", "frak": "fraktur",
}

SPACE_EM = {
    "thin": "0.1667em", "med": "0.2222em", "thick": "0.2778em",
    "negthin": "-0.1667em", "quad": "1em", "qquad": "2em", "space": "0.3333em",
    "enspace": "0.5em", "enskip": "0.5em",
}

ENV_FENCES = {
    "pmatrix": ("(", ")"), "bmatrix": ("[", "]"), "Bmatrix": ("{", "}"),
    "vmatrix": ("|", "|"), "Vmatrix": ("‖", "‖"), "cases": ("{", None),
    "dcases": ("{", None), "rcases": (None, "}"),
}


def _esc(s: Any) -> str:
    return html.escape(str(s), quote=False)


def _esc_attr(s: Any) -> str:
    return html.escape(str(s), quote=True)


def _mo(text: str, **attrs: str) -> str:
    a = "".join(f' {k}="{_esc_attr(v)}"' for k, v in attrs.items())
    return f"<mo{a}>{_esc(text)}</mo>"


def _mrow(parts: List[str]) -> str:
    if len(parts) == 1:
        return parts[0]
    return "<mrow>" + "".join(parts) + "</mrow>"


class MathMLExporter:
    def __init__(self, *, display: bool = False):
        self.display = display

    def export(self, node: Dict[str, Any]) -> str:
        body = self._gen(node)
        disp = ' display="block"' if self.display else ' display="inline"'
        return (f'<math xmlns="{MATHML_NS}"{disp}>' + body + "</math>")

    def _gen(self, node: Any) -> str:
        if not isinstance(node, dict):
            return "<mrow/>"
        t = node.get("type")
        method = getattr(self, "_gen_" + str(t), None)
        if method is None:
            return f"<merror><mtext>{_esc(node.get('raw', t))}</mtext></merror>"
        return method(node)

    # -- leaves ------------------------------------------------------------
    def _gen_num(self, node: Dict[str, Any]) -> str:
        v = str(node.get("value", "0"))
        if v.startswith("-"):
            return "<mrow>" + _mo("−") + f"<mn>{_esc(v[1:])}</mn></mrow>"
        return f"<mn>{_esc(v)}</mn>"

    def _gen_sym(self, node: Dict[str, Any]) -> str:
        name = str(node.get("name", ""))
        font = node.get("font")
        mv = FONT_MATHVARIANT.get(font or "")
        if name in GREEK_UNICODE:
            ch = GREEK_UNICODE[name]
            return f'<mi{mv_attr(mv)}>{_esc(ch)}</mi>'
        if name in SYMBOL_UNICODE and (len(name) > 1 or not name.isalpha()):
            u = SYMBOL_UNICODE[name]
            if len(u) == 1 and not u.isalnum():
                return _mo(u)
            return f'<mi{mv_attr(mv)}>{_esc(u)}</mi>'
        if len(name) == 1:
            return f'<mi{mv_attr(mv)}>{_esc(name)}</mi>'
        return f'<mi mathvariant="{mv or "normal"}">{_esc(name)}</mi>'

    def _gen_op(self, node: Dict[str, Any]) -> str:
        name = str(node.get("name", ""))
        return _mo(name)

    def _gen_text(self, node: Dict[str, Any]) -> str:
        mv = FONT_MATHVARIANT.get(node.get("font") or "")
        return f'<mtext{mv_attr(mv)}>{_esc(node.get("text", ""))}</mtext>'

    def _gen_empty(self, node: Dict[str, Any]) -> str:
        return "<mrow></mrow>"

    def _gen_space(self, node: Dict[str, Any]) -> str:
        w = node.get("width", "thin")
        if w == "custom":
            width = str(node.get("em", "1em"))
        else:
            width = SPACE_EM.get(w, "0.1667em")
        return f'<mspace width="{_esc_attr(width)}"/>'

    def _gen_chem(self, node: Dict[str, Any]) -> str:
        parsed = node.get("parsed") or {}
        mode = node.get("mode") or (parsed.get("kind") if isinstance(parsed, dict) else None) or "ce"
        try:
            text = chemmod.format_chem(parsed) if parsed else node.get("raw", "")
        except Exception:
            text = node.get("raw", "")
        cls = "chemistry-pu" if mode == "pu" else "chemistry"
        return f'<mtext mathvariant="normal" class="{cls}">{_esc(text)}</mtext>'

    def _gen_unknown(self, node: Dict[str, Any]) -> str:
        raw = str(node.get("command", ""))
        for a in node.get("args", []) or []:
            raw += "{" + str(a) + "}"
        return f'<mtext class="latex-unknown">{_esc(raw)}</mtext>'

    def _gen_error(self, node: Dict[str, Any]) -> str:
        return f'<mtext class="latex-error">{_esc(node.get("raw", ""))}</mtext>'

    # -- n-ary -------------------------------------------------------------
    def _gen_add(self, node: Dict[str, Any]) -> str:
        args = node.get("args", [])
        parts = [self._gen(args[0])] if args else []
        for a in args[1:]:
            parts.append(_mo("+"))
            parts.append(self._gen(a))
        return _mrow(parts)

    def _gen_minus(self, node: Dict[str, Any]) -> str:
        args = node.get("args", [])
        parts = [self._gen(args[0])] if args else []
        for a in args[1:]:
            parts.append(_mo("−"))
            parts.append(self._gen(a))
        return _mrow(parts)

    def _gen_neg(self, node: Dict[str, Any]) -> str:
        return _mrow([_mo("−"), self._gen(node.get("arg", A.empty()))])

    def _gen_binop(self, node: Dict[str, Any]) -> str:
        op = node.get("op", "pm")
        if op == "pmod":
            return _mrow([self._gen(node.get("left", A.empty())),
                          '<mspace width="0.5em"/>', _mo("("), "<mtext>mod</mtext>",
                          '<mspace width="0.1667em"/>', self._gen(node.get("right", A.empty())),
                          _mo(")")])
        sym = BINOP_UNICODE.get(op, "\\" + op)
        return _mrow([self._gen(node.get("left", A.empty())), _mo(sym),
                      self._gen(node.get("right", A.empty()))])

    def _gen_mul(self, node: Dict[str, Any]) -> str:
        args = node.get("args", [])
        op = node.get("op", "implicit")
        op_sym = {"implicit": "\u2062", "cdot": "⋅", "times": "×"}.get(op, "\u2062")
        parts: List[str] = []
        for i, a in enumerate(args):
            if i:
                parts.append(_mo(op_sym))
            parts.append(self._gen(a))
        return _mrow(parts)

    def _gen_frac(self, node: Dict[str, Any]) -> str:
        kind = node.get("kind", "frac")
        num = self._gen(node.get("num", A.empty()))
        den = self._gen(node.get("den", A.empty()))
        if kind in ("binom", "dbinom", "tbinom"):
            frac = f'<mfrac linethickness="0">{num}{den}</mfrac>'
            return _mrow([_mo("("), frac, _mo(")")])
        if kind in ("slash", "bevel"):
            return _mrow([num, _mo("/"), den])
        return f"<mfrac>{num}{den}</mfrac>"

    # -- scripts -----------------------------------------------------------
    def _gen_power(self, node: Dict[str, Any]) -> str:
        return f"<msup>{self._gen(node.get('base', A.empty()))}{self._gen(node.get('exp', A.empty()))}</msup>"

    def _gen_subscript(self, node: Dict[str, Any]) -> str:
        return f"<msub>{self._gen(node.get('base', A.empty()))}{self._gen(node.get('sub', A.empty()))}</msub>"

    def _gen_subsup(self, node: Dict[str, Any]) -> str:
        return ("<msubsup>" + self._gen(node.get("base", A.empty()))
                + self._gen(node.get("sub", A.empty()))
                + self._gen(node.get("sup", A.empty())) + "</msubsup>")

    def _gen_prescript(self, node: Dict[str, Any]) -> str:
        pre_sub = self._gen(node["pre_sub"]) if "pre_sub" in node else "<mrow></mrow>"
        pre_sup = self._gen(node["pre_sup"]) if "pre_sup" in node else "<mrow></mrow>"
        return ("<mmultiscripts>" + self._gen(node.get("base", A.empty()))
                + "<mprescripts/>" + pre_sub + pre_sup + "</mmultiscripts>")

    def _gen_prime(self, node: Dict[str, Any]) -> str:
        marks = int(node.get("marks", 1))
        return _mrow([self._gen(node.get("base", A.empty())), _mo("′" * marks)])

    def _gen_factorial(self, node: Dict[str, Any]) -> str:
        return _mrow([self._gen(node.get("base", A.empty())), _mo("!")])

    def _gen_sqrt(self, node: Dict[str, Any]) -> str:
        arg = self._gen(node.get("arg", A.empty()))
        if "index" in node and node["index"] is not None:
            return f"<mroot>{arg}{self._gen(node['index'])}</mroot>"
        return f"<msqrt>{arg}</msqrt>"

    # -- delimiters / tables ----------------------------------------------
    def _gen_delim(self, node: Dict[str, Any]) -> str:
        open_s = node.get("open", "(")
        close_s = node.get("close", ")")
        parts: List[str] = []
        u_open = SYMBOL_UNICODE.get(open_s)
        if open_s and open_s != ".":
            parts.append(_mo(u_open if u_open is not None else open_s, fence="true", stretchy="true"))
        parts.append(self._gen(node.get("body", A.empty())))
        middles = node.get("middle", []) or []
        mdelims = node.get("middle_delims", []) or []
        for i, m in enumerate(middles):
            d = mdelims[i] if i < len(mdelims) else "|"
            parts.append(_mo(SYMBOL_UNICODE.get(d, d), fence="true", stretchy="true"))
            parts.append(self._gen(m))
        if close_s and close_s != ".":
            u_close = SYMBOL_UNICODE.get(close_s)
            parts.append(_mo(u_close if u_close is not None else close_s, fence="true", stretchy="true"))
        return _mrow(parts)

    def _gen_matrix(self, node: Dict[str, Any]) -> str:
        env = str(node.get("env", "matrix"))
        rows = node.get("rows", [])
        trs = []
        for row in rows:
            tds = "".join(f"<mtd>{self._gen(c)}</mtd>" for c in row)
            trs.append(f"<mtr>{tds}</mtr>")
        attrs = ""
        if env in ("cases", "dcases"):
            attrs = ' columnalign="left left"'
        elif env in ("aligned", "align", "align*", "split", "eqnarray", "eqnarray*"):
            attrs = ' columnalign="right left"'
        table = f"<mtable{attrs}>" + "".join(trs) + "</mtable>"
        fences = ENV_FENCES.get(env)
        if fences:
            left, right = fences
            parts = []
            if left:
                parts.append(_mo(left, fence="true", stretchy="true"))
            parts.append(table)
            if right:
                parts.append(_mo(right, fence="true", stretchy="true"))
            return _mrow(parts)
        return table

    # -- big operators -----------------------------------------------------
    def _gen_bigop(self, node: Dict[str, Any]) -> str:
        name = str(node.get("name", "sum"))
        sym = BIGOP_UNICODE.get(name, name)
        op = _mo(sym, largeop="true")
        lower = node.get("lower")
        upper = node.get("upper")
        limits = node.get("limits", "auto")
        use_under = limits == "abovebelow" or (limits == "auto" and name in (
            "sum", "prod", "coprod", "bigcup", "bigcap", "bigvee", "bigwedge",
            "bigoplus", "bigotimes", "bigodot", "biguplus", "bigsqcup", "lim",
            "limsup", "liminf", "max", "min", "sup", "inf"))
        if lower is not None and upper is not None:
            core = (f"<munderover>{op}{self._gen(lower)}{self._gen(upper)}</munderover>"
                    if use_under else
                    f"<msubsup>{op}{self._gen(lower)}{self._gen(upper)}</msubsup>")
        elif lower is not None:
            core = (f"<munder>{op}{self._gen(lower)}</munder>" if use_under
                    else f"<msub>{op}{self._gen(lower)}</msub>")
        elif upper is not None:
            core = (f"<mover>{op}{self._gen(upper)}</mover>" if use_under
                    else f"<msup>{op}{self._gen(upper)}</msup>")
        else:
            core = op
        body = node.get("body")
        if body is not None and body.get("type") != "empty":
            return _mrow([core, self._gen(body)])
        return core

    # -- accents / style ---------------------------------------------------
    def _gen_accent(self, node: Dict[str, Any]) -> str:
        name = node.get("name", "hat")
        base = self._gen(node.get("base", A.empty()))
        ch = ACCENT_UNICODE.get(name, "^")
        if name in ("underline", "underbrace", "underrightarrow", "underleftarrow"):
            acc = f"<munder accentunder=\"true\">{base}{_mo(ch)}</munder>"
        else:
            acc = f"<mover accent=\"true\">{base}{_mo(ch)}</mover>"
        if "label" in node and node["label"] is not None:
            lab = self._gen(node["label"])
            if name == "underbrace":
                return f"<munder>{acc}{lab}</munder>"
            return f"<mover>{acc}{lab}</mover>"
        return acc

    def _gen_over(self, node: Dict[str, Any]) -> str:
        name = node.get("name", "overset")
        base = self._gen(node.get("base", A.empty()))
        label = self._gen(node.get("label", A.empty()))
        if name == "underset":
            return f"<munder>{base}{label}</munder>"
        return f"<mover>{base}{label}</mover>"

    def _gen_style(self, node: Dict[str, Any]) -> str:
        sname = node.get("style", "boxed")
        body = self._gen(node.get("body", A.empty()))
        if sname == "boxed":
            return f'<menclose notation="box">{body}</menclose>'
        if sname in ("cancel", "bcancel", "xcancel", "strike"):
            notation = {"cancel": "updiagonalstrike", "bcancel": "downdiagonalstrike",
                        "xcancel": "updiagonalstrike downdiagonalstrike",
                        "strike": "horizontalstrike"}[sname]
            return f'<menclose notation="{notation}">{body}</menclose>'
        if sname == "phantom":
            return f"<mphantom>{body}</mphantom>"
        if sname == "color":
            return f'<mstyle mathcolor="{_esc_attr(node.get("value", "black"))}">{body}</mstyle>'
        if sname in FONT_MATHVARIANT:
            return f'<mstyle mathvariant="{FONT_MATHVARIANT[sname]}">{body}</mstyle>'
        return body

    # -- relations / lists -------------------------------------------------
    def _gen_rel(self, node: Dict[str, Any]) -> str:
        args = node.get("args", [])
        ops = node.get("ops", [])
        parts: List[str] = []
        for i, a in enumerate(args):
            parts.append(self._gen(a))
            if i < len(ops):
                parts.append(_mo(REL_UNICODE.get(ops[i], ops[i])))
        return _mrow(parts)

    def _gen_list(self, node: Dict[str, Any]) -> str:
        args = node.get("args", [])
        parts: List[str] = []
        for i, a in enumerate(args):
            if i:
                parts.append(_mo(","))
                parts.append('<mspace width="0.1667em"/>')
            parts.append(self._gen(a))
        return _mrow(parts)


def mv_attr(mv: Optional[str]) -> str:
    return f' mathvariant="{mv}"' if mv else ""


def to_mathml(ast: Dict[str, Any], *, display: bool = False) -> str:
    """Export ``ast`` as a Presentation MathML string."""
    return MathMLExporter(display=display).export(ast)


# ---------------------------------------------------------------------------
# MathML -> LaTeX -> AST (import)
# ---------------------------------------------------------------------------


def _local(tag: str) -> str:
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


def _children(el: ET.Element) -> List[ET.Element]:
    return [c for c in list(el) if isinstance(c.tag, str)]


def _text_content(el: ET.Element) -> str:
    return "".join(el.itertext())


MO_TO_LATEX = {
    "−": "-", "–": "-", "×": "\\times", "·": "\\cdot", "⋅": "\\cdot",
    "÷": "\\div", "±": "\\pm", "∓": "\\mp", "≤": "\\le", "≥": "\\ge",
    "≠": "\\ne", "≈": "\\approx", "≡": "\\equiv", "∼": "\\sim", "≃": "\\simeq",
    "≅": "\\cong", "∝": "\\propto", "→": "\\to", "←": "\\leftarrow",
    "↔": "\\leftrightarrow", "⇒": "\\Rightarrow", "⇐": "\\Leftarrow",
    "⇔": "\\Leftrightarrow", "↦": "\\mapsto", "∈": "\\in", "∉": "\\notin",
    "∋": "\\ni", "⊂": "\\subset", "⊆": "\\subseteq", "⊃": "\\supset",
    "⊇": "\\supseteq", "∪": "\\cup", "∩": "\\cap", "∧": "\\wedge",
    "∨": "\\vee", "⊕": "\\oplus", "⊗": "\\otimes", "∘": "\\circ", "∞": "\\infty",
    "∑": "\\sum", "∏": "\\prod", "∐": "\\coprod", "∫": "\\int", "∮": "\\oint",
    "∬": "\\iint", "∭": "\\iiint", "⋃": "\\bigcup", "⋂": "\\bigcap",
    "…": "\\ldots", "⋯": "\\cdots", "∂": "\\partial", "∇": "\\nabla",
    "∀": "\\forall", "∃": "\\exists", "¬": "\\neg", "⊥": "\\perp",
    "∥": "\\parallel", "∣": "\\mid", "∠": "\\angle", "°": "^\\circ",
    ",": ",", ";": ";", ":": ":", "!": "!", "?": "?", "%": "\\%",
    "′": "'", "″": "''", "‴": "'''", "&": "\\&", "#": "\\#",
    "{": "\\{", "}": "\\}", "⟨": "\\langle", "⟩": "\\rangle",
    "‖": "\\|", "⌊": "\\lfloor", "⌋": "\\rfloor", "⌈": "\\lceil", "⌉": "\\rceil",
    "/": "/", "|": "|", "(": "(", ")": ")", "[": "[", "]": "]", "<": "<", ">": ">",
    "=": "=", "+": "+", "-": "-",
    "∖": "\\setminus", "⊔": "\\sqcup", "⊓": "\\sqcap", "⊘": "\\oslash",
    "⋄": "\\diamond", "◁": "\\triangleleft", "▷": "\\triangleright",
    "⨿": "\\amalg", "⋆": "\\star", "∙": "\\bullet", "≀": "\\wr",
    "∤": "\\nmid", "∦": "\\nparallel", "⊈": "\\nsubseteq", "⊉": "\\nsupseteq",
    "⊊": "\\subsetneq", "⊋": "\\supsetneq", "⊴": "\\trianglelefteq",
    "⊵": "\\trianglerighteq", "≐": "\\doteq", "≍": "\\asymp",
    "≺": "\\prec", "≻": "\\succ", "⪯": "\\preceq", "⪰": "\\succeq",
    "⋈": "\\bowtie", "⌣": "\\smile", "⌢": "\\frown", "∴": "\\therefore",
    "∵": "\\because", "⊤": "\\top", "⊢": "\\vdash", "⊨": "\\models",
    "∋": "\\ni", "≪": "\\ll", "≫": "\\gg", "∁": "\\complement",
    "℧": "\\mho", "♭": "\\flat", "♮": "\\natural", "♯": "\\sharp",
    "◊": "\\lozenge", "■": "\\blacksquare", "✓": "\\checkmark",
    "∅": "\\emptyset", "ℜ": "\\Re", "ℑ": "\\Im", "∄": "\\nexists",
    "♣": "\\clubsuit", "♢": "\\diamondsuit", "♡": "\\heartsuit",
    "♠": "\\spadesuit", "∗": "\\ast",
}

ACCENT_CHAR_TO_CMD = {
    "^": "\\hat", "ˆ": "\\hat", "˜": "\\tilde", "~": "\\tilde", "¯": "\\bar",
    "‾": "\\overline", "_": "\\underline", "→": "\\vec", "˙": "\\dot",
    "¨": "\\ddot", "ˇ": "\\check", "˘": "\\breve", "´": "\\acute", "`": "\\grave",
    "˚": "\\mathring", "⏞": "\\overbrace", "⏟": "\\underbrace",
}


def _mathvariant_cmd(el: ET.Element) -> Optional[str]:
    mv = el.attrib.get("mathvariant")
    return {
        "double-struck": "\\mathbb", "script": "\\mathcal", "bold": "\\mathbf",
        "normal": "\\mathrm", "italic": "\\mathit", "sans-serif": "\\mathsf",
        "monospace": "\\mathtt", "fraktur": "\\mathfrak",
    }.get(mv or "")


_INVISIBLE = {"\u2061", "\u2062", "\u2063", "\u2064", "\u200b"}


def _mo_to_latex(text: str) -> str:
    t = text.strip()
    if not t:
        return ""
    if t in _INVISIBLE:
        return ""
    if t and all(ch in "′″‴" for ch in t):
        return "'" * len(t)
    if t in MO_TO_LATEX:
        out = MO_TO_LATEX[t]
        # pad control words so following letters don't merge
        if out.startswith("\\") and out[1:].isalpha():
            return out + " "
        return out
    if t.isalpha() and len(t) > 1:
        from . import ast_nodes as _A
        if t in _A.KNOWN_OPERATORS:
            return "\\" + t + " "
        return "\\operatorname{" + t + "} "
    return t


def _is_fence_mo(el: ET.Element) -> bool:
    return _local(el.tag) == "mo" and el.attrib.get("fence") == "true"


def _mrow_to_latex(el: ET.Element) -> str:
    children = _children(el)
    if not children:
        return ""
    # Detect table with optional surrounding fences: (matrix), [matrix], cases...
    table_idx = None
    for i, c in enumerate(children):
        if _local(c.tag) == "mtable":
            table_idx = i
            break
    if table_idx is not None and len(children) <= 3:
        before = children[:table_idx]
        after = children[table_idx + 1:]
        if all(_is_fence_mo(x) or _local(x.tag) == "mspace" for x in before) and \
           all(_is_fence_mo(x) or _local(x.tag) == "mspace" for x in after):
            left = _text_content(before[0]).strip() if before else None
            right = _text_content(after[0]).strip() if after else None
            table = children[table_idx]
            env = None
            colalign = table.attrib.get("columnalign", "")
            if left == "(" and right == ")":
                env = "pmatrix"
            elif left == "[" and right == "]":
                env = "bmatrix"
            elif left == "{" and right == "}":
                env = "Bmatrix"
            elif left == "|" and right == "|":
                env = "vmatrix"
            elif left in ("‖", "∥", "\\|") and right in ("‖", "∥", "\\|"):
                env = "Vmatrix"
            elif left == "{" and right is None:
                env = "cases"
            elif left is None and right == "}":
                env = "rcases"
            elif left is None and right is None:
                if "right" in colalign and "left" in colalign:
                    env = "aligned"
                else:
                    env = "matrix"
            if env is not None:
                rows = []
                for tr in _children(table):
                    cells = _children(tr) if _local(tr.tag) == "mtr" else [tr]
                    rows.append(" & ".join(_el_to_latex(c) for c in cells))
                return "\\begin{" + env + "} " + " \\\\ ".join(rows) + " \\end{" + env + "}"
    # Fenced expression: first and/or last child is a fence <mo>
    if _is_fence_mo(children[0]) or (len(children) > 1 and _is_fence_mo(children[-1])):
        open_s = _text_content(children[0]).strip() if _is_fence_mo(children[0]) else "."
        close_s = _text_content(children[-1]).strip() if _is_fence_mo(children[-1]) else "."
        start_i = 1 if _is_fence_mo(children[0]) else 0
        end_i = len(children) - 1 if _is_fence_mo(children[-1]) else len(children)
        inner_parts: List[str] = []
        for c in children[start_i:end_i]:
            if _is_fence_mo(c):
                d = _text_content(c).strip()
                latex_d = MO_TO_LATEX.get(d, d)
                inner_parts.append("\\middle " + latex_d + " ")
            else:
                inner_parts.append(_el_to_latex(c))
        return ("\\left" + MO_TO_LATEX.get(open_s, open_s) + " "
                + " ".join(x for x in inner_parts if x) + " \\right"
                + MO_TO_LATEX.get(close_s, close_s))
    # pmod pattern: ... <mo>(</mo><mtext>mod</mtext> ... <mo>)</mo>
    pmod_idx = None
    for i in range(len(children) - 1):
        if _local(children[i].tag) == "mo" and _text_content(children[i]).strip() == "(" \
                and _local(children[i + 1].tag) == "mtext" and _text_content(children[i + 1]).strip() == "mod":
            pmod_idx = i
            break
    if pmod_idx is not None:
        # find closing paren
        end = pmod_idx + 2
        while end < len(children):
            if _local(children[end].tag) == "mo" and _text_content(children[end]).strip() == ")":
                break
            end += 1
        prefix = " ".join(x for x in (_el_to_latex(c) for c in children[:pmod_idx]) if x)
        args = " ".join(x for x in (_el_to_latex(c) for c in children[pmod_idx + 2:end]) if x)
        suffix = " ".join(x for x in (_el_to_latex(c) for c in children[end + 1:]) if x)
        out = (prefix + " " if prefix else "") + "\\pmod{" + args + "}" + (" " + suffix if suffix else "")
        return out
    parts = []
    for c in children:
        if _is_fence_mo(c):
            d = _text_content(c).strip()
            parts.append(MO_TO_LATEX.get(d, d))
        else:
            parts.append(_el_to_latex(c))
    return " ".join(x for x in parts if x)


def _el_to_latex(el: ET.Element) -> str:
    tag = _local(el.tag)
    children = _children(el)
    if tag in ("math", "semantics", "annotation-xml"):
        if tag == "semantics" and children:
            return _el_to_latex(children[0])
        return " ".join(x for x in (_el_to_latex(c) for c in children) if x)
    if tag == "mrow":
        return _mrow_to_latex(el)
    if tag == "mstyle":
        mv_cmd = _mathvariant_cmd(el)
        inner = " ".join(x for x in (_el_to_latex(c) for c in children) if x)
        color = el.attrib.get("mathcolor")
        if color:
            return "\\textcolor{" + color + "}{" + inner + "}"
        if mv_cmd:
            return mv_cmd + "{" + inner + "}"
        return inner
    if tag == "mi":
        txt = _text_content(el).strip()
        mv = _mathvariant_cmd(el)
        if mv:
            return mv + "{" + txt + "}"
        if txt in GREEK_UNICODE.values() or len(txt) == 1:
            return txt
        return "\\mathrm{" + txt + "}"
    if tag == "mn":
        return _text_content(el).strip()
    if tag == "mo":
        return _mo_to_latex(_text_content(el))
    if tag == "mtext":
        txt = _text_content(el)
        if el.attrib.get("class") == "chemistry":
            return "\\ce{" + txt + "}"
        if el.attrib.get("class") == "chemistry-pu":
            return "\\pu{" + txt + "}"
        if el.attrib.get("class") in ("latex-unknown", "latex-error"):
            return txt
        esc = txt.replace("{", "\\{").replace("}", "\\}")
        mv = el.attrib.get("mathvariant")
        cmd = "\\textbf" if mv == "bold" else "\\text"
        return cmd + "{" + esc + "}"
    if tag == "mspace":
        w = el.attrib.get("width", "0.1667em").strip()
        table = {"0.1667em": "\\,", "0.2222em": "\\:", "0.2778em": "\\;",
                 "-0.1667em": "\\!", "1em": "\\quad", "2em": "\\qquad",
                 "0.3333em": "\\ ", "0.5em": "\\enspace", "1.0em": "\\quad"}
        if w in table:
            return table[w]
        if w.startswith("-"):
            return "\\!"
        m_em = re.fullmatch(r"([0-9.]+)em", w)
        if m_em:
            return "\\hspace{" + w + "}"
        return "\\,"
    if tag == "mfrac":
        num = _el_to_latex(children[0]) if len(children) > 0 else ""
        den = _el_to_latex(children[1]) if len(children) > 1 else ""
        if el.attrib.get("linethickness") in ("0", "0pt", "0em"):
            return "\\binom{" + num + "}{" + den + "}"
        return "\\frac{" + num + "}{" + den + "}"
    if tag == "msqrt":
        return "\\sqrt{" + " ".join(x for x in (_el_to_latex(c) for c in children) if x) + "}"
    if tag == "mroot":
        arg = _el_to_latex(children[0]) if children else ""
        idx = _el_to_latex(children[1]) if len(children) > 1 else ""
        return "\\sqrt[" + idx + "]{" + arg + "}"
    if tag == "msup":
        base = _el_to_latex(children[0]) if children else ""
        exp = _el_to_latex(children[1]) if len(children) > 1 else ""
        return "{" + base + "}^{" + exp + "}"
    if tag == "msub":
        base = _el_to_latex(children[0]) if children else ""
        sub = _el_to_latex(children[1]) if len(children) > 1 else ""
        return "{" + base + "}_{" + sub + "}"
    if tag == "msubsup":
        base = _el_to_latex(children[0]) if children else ""
        sub = _el_to_latex(children[1]) if len(children) > 1 else ""
        sup = _el_to_latex(children[2]) if len(children) > 2 else ""
        return "{" + base + "}_{" + sub + "}^{" + sup + "}"
    if tag == "mmultiscripts":
        if not children:
            return ""
        base = _el_to_latex(children[0])
        pre_sub = pre_sup = ""
        i = 1
        while i < len(children) and _local(children[i].tag) != "mprescripts":
            i += 1
        if i < len(children):
            rest = children[i + 1:]
            pre_sub = _el_to_latex(rest[0]) if len(rest) > 0 else ""
            pre_sup = _el_to_latex(rest[1]) if len(rest) > 1 else ""
        return "{}" + ("_{" + pre_sub + "}" if pre_sub else "") + ("^{" + pre_sup + "}" if pre_sup else "") + base
    if tag in ("mover", "munder", "munderover"):
        base = _el_to_latex(children[0]) if children else ""
        under = over = ""
        under_txt = over_txt = ""
        if tag == "mover" and len(children) > 1:
            over = _el_to_latex(children[1])
            over_txt = _text_content(children[1]).strip()
        elif tag == "munder" and len(children) > 1:
            under = _el_to_latex(children[1])
            under_txt = _text_content(children[1]).strip()
        elif tag == "munderover" and len(children) > 2:
            under = _el_to_latex(children[1])
            over = _el_to_latex(children[2])
            under_txt = _text_content(children[1]).strip()
            over_txt = _text_content(children[2]).strip()
        base_txt = _text_content(children[0]).strip() if children else ""
        bigop_cmd = None
        for name in ("sum", "prod", "coprod", "int", "oint", "iint", "iiint",
                     "bigcup", "bigcap", "lim", "max", "min", "sup", "inf"):
            if base_txt == BIGOP_UNICODE.get(name):
                bigop_cmd = name
                break
        if bigop_cmd is not None:
            out = "\\" + bigop_cmd
            if under:
                out += "_{" + under + "}"
            if over:
                out += "^{" + over + "}"
            return out
        if tag == "mover":
            if over_txt and over_txt in ACCENT_CHAR_TO_CMD and len(over_txt) == 1:
                return ACCENT_CHAR_TO_CMD[over_txt] + "{" + base + "}"
            if over_txt in ("⏞",):
                return "\\overbrace{" + base + "}^{" + over + "}"
            m_brace = re.match(r"^\\overbrace\{(.*)\}$", base.strip(), re.DOTALL)
            if m_brace:
                return "\\overbrace{" + m_brace.group(1) + "}^{" + over + "}"
            return "\\overset{" + over + "}{" + base + "}"
        if tag == "munder":
            if under_txt and under_txt in ACCENT_CHAR_TO_CMD and len(under_txt) == 1:
                return ACCENT_CHAR_TO_CMD[under_txt] + "{" + base + "}"
            if under_txt in ("⏟",):
                return "\\underbrace{" + base + "}_{" + under + "}"
            m_brace = re.match(r"^\\underbrace\{(.*)\}$", base.strip(), re.DOTALL)
            if m_brace:
                return "\\underbrace{" + m_brace.group(1) + "}_{" + under + "}"
            return "\\underset{" + under + "}{" + base + "}"
        return "\\overset{" + over + "}{\\underset{" + under + "}{" + base + "}}"
    if tag == "mfenced":
        op = el.attrib.get("open", "(")
        cl = el.attrib.get("close", ")")
        inner = ", ".join(_el_to_latex(c) for c in children)
        return "\\left" + (op if op != "." else ".") + " " + inner + " \\right" + (cl if cl != "." else ".")
    if tag == "mtable":
        rows = []
        for tr in children:
            cells = _children(tr) if _local(tr.tag) == "mtr" else [tr]
            rows.append(" & ".join(_el_to_latex(c) for c in cells))
        colalign = el.attrib.get("columnalign", "")
        env = "matrix"
        if "right" in colalign and "left" in colalign:
            env = "aligned"
        elif colalign.strip() == "left left":
            env = "aligned"
        return "\\begin{" + env + "} " + " \\\\ ".join(rows) + " \\end{" + env + "}"
    if tag in ("menclose", "mphantom", "mpadded", "merror"):
        inner = " ".join(x for x in (_el_to_latex(c) for c in children) if x)
        notation = el.attrib.get("notation", "")
        if tag == "menclose" and "box" in notation:
            return "\\boxed{" + inner + "}"
        if tag == "menclose" and "strike" in notation:
            return "\\cancel{" + inner + "}"
        if tag == "mphantom":
            return "\\phantom{" + inner + "}"
        if tag == "merror":
            clean = _text_content(el).replace("{", "").replace("}", "")
            return "\\text{" + clean + "}"
        return inner
    if children:
        return " ".join(x for x in (_el_to_latex(c) for c in children) if x)
    return _text_content(el)


def mathml_to_latex(xml: str) -> str:
    """Convert a Presentation MathML string to LaTeX source."""
    root = ET.fromstring(xml)
    return _el_to_latex(root).strip()


def from_mathml(xml: str, **parse_kwargs: Any) -> Dict[str, Any]:
    """Convert Presentation MathML to the codec AST (via LaTeX)."""
    from .parser import parse_latex
    latex = mathml_to_latex(xml)
    res = parse_latex(latex, **parse_kwargs)
    res["mathml_source"] = xml
    return res
