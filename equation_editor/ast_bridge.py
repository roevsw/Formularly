"""Convert the editor's JSON AST (app/js/core/ast.js schema) to OMML and LaTeX."""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional, Sequence
from lxml import etree

from .eqbridge import chem_omml
from .eqbridge import omml as O
from .eqbridge.namespaces import M, W
from .eqbridge.docx import m as mtag, w as wtag


def _role_sty_scr(ch: str, role: str, style: Optional[str]):
    if style == 'bold': return 'b', None, False
    if style == 'italic': return 'i', None, False
    if style == 'bolditalic' or style == 'bold-italic': return 'bi', None, False
    if role in ('vector', 'matrix'): return 'b', None, False
    if role == 'tensor': return 'bi', None, False
    if role == 'blackboard': return 'p', 'double-struck', False
    if role == 'fraktur': return 'p', 'fraktur', False
    if role == 'script': return 'p', 'script', False
    if role == 'mono': return 'p', 'monospace', False
    if role == 'sans': return 'p', 'sans-serif', False
    if role in ('text', 'chem-state'): return None, None, True
    if role == 'function': return 'p', None, False
    if role == 'number': return 'p', None, False
    if role == 'variable':
        if any('\u0391' <= c <= '\u03a9' for c in ch): return 'p', None, False
        if any(c.isalpha() for c in ch): return 'i', None, False
        return 'p', None, False
    if role in ('operator', 'relation', 'open', 'close', 'punctuation', 'symbol', 'space', 'chem'):
        return 'p', None, False
    return None, None, False


def _run(text: str, node: Dict[str, Any]) -> etree._Element:
    if not text:
        return O.mr('', sty='p')
    role = node.get('role') or 'symbol'
    ch = node.get('value') or text
    sty, scr, nor = _role_sty_scr(ch, role, node.get('style'))
    return O.mr(text, sty=sty, scr=scr, nor=nor)


def _children(nodes: Optional[Iterable[Dict[str, Any]]]) -> List[etree._Element]:
    out: List[etree._Element] = []
    for n in nodes or []:
        out.extend(_node(n))
    return out


def _slots(node: Dict[str, Any]) -> List[List[Dict[str, Any]]]:
    return [list(s or []) for s in (node.get('slots') or [])]


def _seq_at(slots: List[List[Dict[str, Any]]], i: int) -> List[etree._Element]:
    return _children(slots[i] if i < len(slots) else [])


def _cell_seq(nodes) -> List[etree._Element]:
    return _children(nodes or [])


ACCENTS = {'dot': '˙', 'ddot': '¨', 'dddot': '⃛', 'hat': 'ˆ', 'widehat': 'ˆ', 'tilde': '˜', 'widetilde': '˜',
           'bar': '¯', 'vec': '→', 'check': 'ˇ', 'breve': '˘', 'ring': '˚', 'overrightarrow': '→',
           'overleftarrow': '←', 'overleftrightarrow': '↔'}
UNDER_ACCENTS = {'underdot': '˙', 'undertilde': '˜', 'underarrow': '→', 'underleftarrow': '←'}
ARROW_CHARS = {'rightarrow': '→', 'leftarrow': '←', 'leftrightarrow': '↔', 'Rightarrow': '⇒', 'Leftarrow': '⇐',
               'Leftrightarrow': '⇔', 'mapsto': '↦', 'rightharpoonup': '⇀', 'leftharpoonup': '↼',
               'equilibrium': '⇌', 'longrightarrow': '⟶', 'longleftarrow': '⟵', 'longleftrightarrow': '⟷', 'longequal': '='}


def _chem_slot_is_plain(slot: Sequence[Dict[str, Any]]) -> bool:
    """True when a chem slot only carries flat text rather than parsed nodes."""
    for n in slot or []:
        if not isinstance(n, dict):
            return True
        t = n.get('type')
        if t == 'text':
            continue
        if t == 'row' and all(isinstance(c, dict) and c.get('type') == 'text'
                              for c in (n.get('children') or [])):
            continue
        return False
    return True


def _node(n: Optional[Dict[str, Any]]) -> List[etree._Element]:
    if not n:
        return []
    t = n.get('type')
    if t in ('math', 'row'):
        return _children(n.get('children'))
    if t == 'char':
        val = n.get('value') or ''
        if n.get('props', {}).get('alignMark'):
            return [O.mr('&', sty='p')]
        if not val:
            return []
        # Split multi-codepoint values into separate runs so each style is applied.
        if len(val) > 1 and all(ord(c) < 128 for c in val):
            return [_run(c, n) for c in val]
        return [_run(val, n)]
    if t == 'text':
        txt = n.get('text') or ''
        if n.get('role') in ('function', 'chem'):
            return [O.mr(txt, sty='p')]
        return [O.mtext(txt)]
    if t == 'space':
        w = n.get('width')
        text = {'quad': '\u2003\u2003', 'thick': '\u2005\u2005', 'medium': '\u2005', 'thin': '\u2009', 'negthin': ''}.get(w, ' ')
        return [O.mr(text, sty='p')] if text else []
    if t == 'template':
        return _template(n)
    if t in ('accent',):
        return _accent_node(n)
    if t in ('fence',):
        return _fence_node(n)
    if t in ('overunder',):
        return _overunder_node(n)
    if t in ('arrow',):
        return _arrow_node(n)
    if t in ('box',):
        body = _seq_at(_slots(n), 0)
        return [O.border_box(body)]
    if t in ('strike',):
        body = _seq_at(_slots(n), 0)
        return [O.border_box(body)]
    if t == 'matrix':
        rows = [[_cell_seq((cell or [])) for cell in ((r.get('cells') if isinstance(r, dict) else r) or [])] for r in (n.get('rows') or [])]
        if not rows:
            rows = [[[]]]
        mat = O.matrix(rows, jc='center')
        fence = (n.get('props') or {}).get('fence')
        if fence:
            beg, end = {'paren': ('(', ')'), 'bracket': ('[', ']'), 'brace': ('{', '}'), 'braceLeft': ('{', ''), 'braceRight': ('', '}'), 'bar': ('|', '|'), 'norm': ('‖', '‖')}.get(fence, ('(', ')'))
            return [O.d([ [mat] ], beg=beg, end=end, grow=True)]
        return [mat]
    if t == 'pile':
        rows = [_children(r) for r in (n.get('rows') or [])]
        return [O.eq_arr(rows if rows else [[]])]
    if t == 'chem-structure':
        return [O.mtext(n.get('props', {}).get('smiles') or '')]
    if t == 'orbital':
        return [O.mtext(n.get('props', {}).get('config') or '')]
    if t == 'lewis':
        return [O.mtext(n.get('props', {}).get('element') or 'O')]
    return []


def _template(n: Dict[str, Any]) -> List[etree._Element]:
    t = n.get('template')
    p = n.get('props') or {}
    slots = _slots(n)
    S = lambda i: _seq_at(slots, i)
    if t == 'frac':
        variant = p.get('variant') or 'bar'
        ftype = 'skw' if variant in ('slash', 'beveled') else None
        return [O.frac(S(0), S(1), ftype=ftype)]
    if t == 'mixed':
        return S(0) + [O.frac(S(1), S(2))]
    if t == 'binom':
        return [O.d([[O.frac(S(0), S(1), ftype='noBar')]], beg='(', end=')')]
    if t == 'root':
        has_index = p.get('index') or len(slots) > 1
        return [O.rad(S(0), S(1) if has_index and len(slots) > 1 else None)]
    if t == 'longdiv':
        return [O.rad(S(0))]
    if t == 'scripts':
        base = S(0)
        pre = bool(p.get('pre'))
        tensor = bool(p.get('tensor')) or (pre and len(slots) >= 5)
        if tensor:
            pre_sub, pre_sup, post_sub, post_sup = S(1), S(2), S(3), S(4)
            inner = O.s_sub_sup(base, post_sub, post_sup) if (post_sub or post_sup) else (base[0] if len(base) == 1 else O.o_math(*base))
            return [O.s_pre(pre_sub, pre_sup, [inner])]
        if pre:
            return [O.s_pre(S(1), S(2), base)]
        sub, sup = S(1), S(2)
        if sub and sup: return [O.s_sub_sup(base, sub, sup)]
        if sub: return [O.s_sub(base, sub)]
        if sup: return [O.s_sup(base, sup)]
        return base
    if t == 'nary':
        op = p.get('op') or '∑'
        body, sub, sup = S(0), S(1), S(2)
        integral = bool(p.get('integral')) or any(c in op for c in '∫∬∭∮∯∰')
        operator_text = bool(p.get('operatorText')) or (len(op) > 1 and not integral)
        if operator_text:
            name_run = [O.mr(op, sty='p')]
            core: List[etree._Element]
            if sub and sup:
                core = [O.lim_upp([O.lim_low(name_run, sub)], sup)]
            elif sub: core = [O.lim_low(name_run, sub)]
            elif sup: core = [O.lim_upp(name_run, sup)]
            else: core = name_run
            return [O.func(core, body)]
        lim_loc = 'undOvr' if (p.get('limits') == 'abovebelow' or (p.get('limits', 'auto') == 'auto' and not integral)) else 'subSup'
        return [O.nary(op, sub=sub, sup=sup, e=body, lim_loc=lim_loc)]
    if t == 'fence':
        return _fence_node(n)
    if t == 'cases':
        rows = [S(i) for i in range(len(slots))] or [[]]
        beg = p.get('left', '{')
        end = p.get('right', '')
        return [O.d([[O.eq_arr(rows)]], beg=beg, end=end, grow=True)]
    if t == 'accent':
        return _accent_node(n)
    if t == 'overunder':
        return _overunder_node(n)
    if t == 'arrow':
        return _arrow_node(n)
    if t == 'box':
        return [O.border_box(S(0))]
    if t == 'strike':
        return [O.border_box(S(0))]
    if t == 'space':
        return _node({'type': 'space', **p})
    if t in ('chem-formula', 'chem-equation'):
        slot = list(slots[0]) if slots else []
        if _chem_slot_is_plain(slot):
            source = p.get('source')
            if not source:
                source = ''.join(str(n.get('text') or '') for n in slot
                                 if isinstance(n, dict) and n.get('type') == 'text')
            if source:
                return chem_omml.chem_to_omml_nodes(source)
        return _children(slot)
    if t == 'phantom':
        return [O.phant(S(0))]
    return [el for s in slots for el in _children(s)]


def _accent_node(n: Dict[str, Any]) -> List[etree._Element]:
    p = n.get('props') or {}
    kind = p.get('kind') or n.get('kind') or 'hat'
    base = _seq_at(_slots(n), 0)
    if kind == 'not':
        return [O.acc('/', base)]
    if kind in UNDER_ACCENTS:
        if kind == 'underdot':
            return [O.acc('˙', base)]
        return [O.bar(base, pos='bot')]
    if kind == 'prime':
        return [O.s_sup(base, [O.mr('′', sty='p')])]
    if kind in ('overarrow', 'underarrow', 'overleftarrow', 'underleftarrow', 'overleftrightarrow'):
        chr_ = {'overarrow': '→', 'underarrow': '→', 'overleftarrow': '←', 'underleftarrow': '←', 'overleftrightarrow': '↔'}[kind]
        pos = 'top' if kind.startswith('over') else 'bot'
        return [O.group_chr(chr_, base, pos=pos)]
    chr_ = ACCENTS.get(kind, 'ˆ')
    return [O.acc(chr_, base)]


def _overunder_node(n: Dict[str, Any]) -> List[etree._Element]:
    p = n.get('props') or {}
    kind = p.get('kind') or n.get('kind') or 'overline'
    slots = _slots(n)
    base = _seq_at(slots, 0)
    label = _seq_at(slots, 1) if len(slots) > 1 else []
    if kind == 'overline': return [O.bar(base, pos='top')]
    if kind == 'underline': return [O.bar(base, pos='bot')]
    if kind in ('overbrace', 'underbrace'):
        top = kind == 'overbrace'
        group = O.group_chr('⏞' if top else '⏟', base, pos='top' if top else 'bot')
        if label:
            return [O.lim_upp([group], label) if top else O.lim_low([group], label)]
        return [group]
    if kind == 'overarrow': return [O.group_chr('→', base, pos='top')]
    if kind == 'underarrow': return [O.group_chr('→', base, pos='bot')]
    if kind == 'overset': return [O.lim_upp(base, label)]
    if kind in ('underset', 'stackrel'): return [O.lim_low(base, label)]
    return [O.bar(base)]


def _fence_node(n: Dict[str, Any]) -> List[etree._Element]:
    p = n.get('props') or {}
    slots = _slots(n)
    segs = [_seq_at(slots, i) for i in range(len(slots))] or [[]]
    if len(segs) == 1:
        return [O.d([segs[0]], beg=p.get('left', '('), end=p.get('right', ')'), sep=None, grow=True)]
    return [O.d(segs, beg=p.get('left', '('), end=p.get('right', ')'), sep=p.get('middle', '|'), grow=True)]


def _arrow_node(n: Dict[str, Any]) -> List[etree._Element]:
    p = n.get('props') or {}
    kind = p.get('kind') or 'rightarrow'
    slots = _slots(n)
    above = _seq_at(slots, 0) if len(slots) > 0 else []
    below = _seq_at(slots, 1) if len(slots) > 1 else []
    chr_ = ARROW_CHARS.get(kind, '→')
    core: List[etree._Element] = [O.mr(chr_, sty='p')]
    if below: core = [O.lim_low(core, below)]
    if above: core = [O.lim_upp(core, above)]
    return core


def js_ast_to_omml(ast: Optional[Dict[str, Any]]) -> etree._Element:
    """Return an ``m:oMath`` element for the editor AST."""
    nodes = ast.get('children') if isinstance(ast, dict) and ast.get('type') == 'math' else ([ast] if ast else [])
    return O.o_math(*_children(nodes))


# ---------------------------------------------------------------------------
# LaTeX serializer (mirrors app/js/core/latex.js for AST-only inputs)
# ---------------------------------------------------------------------------
_GREEK_NAMES = {'α': 'alpha', 'β': 'beta', 'γ': 'gamma', 'δ': 'delta', 'ε': 'epsilon', 'ζ': 'zeta', 'η': 'eta', 'θ': 'theta', 'ι': 'iota', 'κ': 'kappa', 'λ': 'lambda', 'μ': 'mu', 'ν': 'nu', 'ξ': 'xi', 'π': 'pi', 'ρ': 'rho', 'σ': 'sigma', 'τ': 'tau', 'υ': 'upsilon', 'φ': 'phi', 'χ': 'chi', 'ψ': 'psi', 'ω': 'omega', 'Γ': 'Gamma', 'Δ': 'Delta', 'Θ': 'Theta', 'Λ': 'Lambda', 'Ξ': 'Xi', 'Π': 'Pi', 'Σ': 'Sigma', 'Φ': 'Phi', 'Ψ': 'Psi', 'Ω': 'Omega'}
_SYMBOL_NAMES = {'∞': r'\infty', '∂': r'\partial', '∇': r'\nabla', '±': r'\pm', '∓': r'\mp', '×': r'\times', '÷': r'\div', '≤': r'\le', '≥': r'\ge', '≠': r'\ne', '≈': r'\approx', '≡': r'\equiv', '∈': r'\in', '∉': r'\notin', '⊂': r'\subset', '⊆': r'\subseteq', '∪': r'\cup', '∩': r'\cap', '→': r'\to', '←': r'\leftarrow', '↔': r'\leftrightarrow', '⇒': r'\Rightarrow', '⇐': r'\Leftarrow', '⇔': r'\Leftrightarrow', '∑': r'\sum', '∏': r'\prod', '∫': r'\int', '∮': r'\oint', '∬': r'\iint', '∭': r'\iiint', '√': r'\sqrt', '·': r'\cdot', '−': '-', '′': r'\prime', '…': r'\ldots', '⋯': r'\cdots', 'ℝ': r'\mathbb{R}', 'ℂ': r'\mathbb{C}', 'ℤ': r'\mathbb{Z}', 'ℕ': r'\mathbb{N}', 'ℚ': r'\mathbb{Q}', 'ℏ': r'\hbar', 'ℓ': r'\ell', '⟨': r'\langle', '⟩': r'\rangle', '⌊': r'\lfloor', '⌋': r'\rfloor', '⌈': r'\lceil', '⌉': r'\rceil'}


def _latex_char(n: Dict[str, Any]) -> str:
    ch = n.get('value') or ''
    role = n.get('role') or ''
    if ch in _GREEK_NAMES: return '\\' + _GREEK_NAMES[ch]
    if ch in _SYMBOL_NAMES: return _SYMBOL_NAMES[ch]
    if ch in '{}\\^_&%#$': return '\\' + ch
    if n.get('style') == 'bold' or role in ('vector', 'matrix'): return r'\mathbf{' + ch + '}'
    if n.get('style') == 'italic': return r'\mathit{' + ch + '}'
    if role == 'blackboard': return r'\mathbb{' + ch + '}'
    if role == 'fraktur': return r'\mathfrak{' + ch + '}'
    if role == 'script': return r'\mathcal{' + ch + '}'
    if role == 'mono': return r'\mathtt{' + ch + '}'
    if role == 'sans': return r'\mathsf{' + ch + '}'
    return ch


def _latex_seq(nodes: Optional[Iterable[Dict[str, Any]]]) -> str:
    return ''.join(_latex_node(n) for n in nodes or [])


def _latex_slots(n: Dict[str, Any]) -> List[List[Dict[str, Any]]]:
    return [list(s or []) for s in (n.get('slots') or [])]


def _latex_node(n: Optional[Dict[str, Any]]) -> str:
    if not n: return ''
    t = n.get('type')
    if t in ('math', 'row'): return _latex_seq(n.get('children'))
    if t == 'char': return _latex_char(n)
    if t == 'text': return r'\text{' + (n.get('text') or '') + '}'
    if t == 'space':
        return {'thin': r'\,', 'medium': r'\:', 'thick': r'\;', 'quad': r'\quad ', 'negthin': r'\!'}.get(n.get('width'), ' ')
    if t == 'template':
        name = n.get('template'); p = n.get('props') or {}; slots = _latex_slots(n)
        S = lambda i: _latex_seq(slots[i] if i < len(slots) else [])
        if name == 'frac':
            v = p.get('variant') or 'bar'
            if v == 'slash': return rf'\slashfrac{{{S(0)}}}{{{S(1)}}}'
            if v == 'beveled': return rf'\bevelfrac{{{S(0)}}}{{{S(1)}}}'
            if v == 'piece': return rf'\tfrac{{{S(0)}}}{{{S(1)}}}'
            return rf'\frac{{{S(0)}}}{{{S(1)}}}'
        if name == 'mixed': return S(0) + rf'\frac{{{S(1)}}}{{{S(2)}}}'
        if name == 'binom': return rf'\binom{{{S(0)}}}{{{S(1)}}}'
        if name == 'root': return rf'\sqrt[{S(1)}]{{{S(0)}}}' if (p.get('index') or len(slots) > 1) else rf'\sqrt{{{S(0)}}}'
        if name == 'longdiv': return rf'\longdiv{{{S(0)}}}{{{S(1)}}}'
        if name == 'scripts':
            base = S(0)
            if p.get('tensor') or (p.get('pre') and len(slots) >= 5):
                return rf'\tensor{{{base}}}{{{S(1)}}}{{{S(2)}}}{{{S(3)}}}{{{S(4)}}}'
            if p.get('pre'): return rf'\prescript{{{S(2)}}}{{{S(1)}}}{{{base}}}'
            out = base
            if S(1): out += '_{' + S(1) + '}'
            if S(2): out += '^{' + S(2) + '}'
            return out
        if name == 'nary':
            op = p.get('op') or '∑'
            cmd = '\\' + {v: k for k, v in {'∑': 'sum', '∏': 'prod', '∐': 'coprod', '∫': 'int', '∬': 'iint', '∭': 'iiint', '∮': 'oint', '⋃': 'bigcup', '⋂': 'bigcap', '⨁': 'bigoplus', '⨂': 'bigotimes'}.items()}.get(op, 'mathop{' + op + '}')
            out = cmd
            if S(1): out += '_{' + S(1) + '}'
            if S(2): out += '^{' + S(2) + '}'
            if S(0): out += ' ' + S(0)
            return out
        if name == 'fence': return _latex_fence(n)
        if name == 'cases':
            return r'\begin{cases} ' + r' \\ '.join(S(i) for i in range(len(slots))) + r' \end{cases}'
        if name in ('accent', 'overunder', 'arrow', 'box', 'strike'): return _latex_node({**n, 'type': name})
        if name in ('chem-formula', 'chem-equation'): return r'\ce{' + _chem_latex_payload(slots[0] if slots else []) + '}'
        if name == 'phantom': return r'\phantom{' + S(0) + '}'
        return ''.join(S(i) for i in range(len(slots)))
    if t == 'accent':
        p = n.get('props') or {}; kind = p.get('kind') or n.get('kind') or 'hat'; base = _latex_seq((n.get('slots') or [[]])[0])
        cmd = {'ddot': 'ddot', 'dddot': 'dddot', 'hat': 'hat', 'widehat': 'widehat', 'tilde': 'tilde', 'widetilde': 'widetilde', 'bar': 'bar', 'vec': 'vec', 'check': 'check', 'breve': 'breve', 'ring': 'mathring', 'overrightarrow': 'overrightarrow', 'overleftarrow': 'overleftarrow', 'overleftrightarrow': 'overleftrightarrow', 'underdot': 'dotunder', 'undertilde': 'undertilde'}.get(kind, 'hat')
        if kind == 'not': return r'\not{' + base + '}'
        return '\\' + cmd + '{' + base + '}'
    if t == 'overunder':
        p = n.get('props') or {}; kind = p.get('kind') or n.get('kind') or 'overline'; slots = _latex_slots(n)
        base = _latex_seq(slots[0] if slots else []); label = _latex_seq(slots[1] if len(slots) > 1 else [])
        if kind == 'overbrace': return r'\overbrace{' + base + '}' + ('^{' + label + '}' if label else '')
        if kind == 'underbrace': return r'\underbrace{' + base + '}' + ('_{' + label + '}' if label else '')
        if kind in ('overset', 'underset', 'stackrel'): return '\\' + kind + '{' + label + '}{' + base + '}'
        return '\\' + {'overarrow': 'overrightarrow', 'underarrow': 'underrightarrow', 'overline': 'overline', 'underline': 'underline'}.get(kind, 'overline') + '{' + base + '}'
    if t == 'fence': return _latex_fence(n)
    if t == 'arrow':
        p = n.get('props') or {}; kind = p.get('kind') or 'rightarrow'; slots = _latex_slots(n)
        above = _latex_seq(slots[0] if slots else []); below = _latex_seq(slots[1] if len(slots) > 1 else [])
        cmd = {'rightarrow': 'xrightarrow', 'leftarrow': 'xleftarrow', 'leftrightarrow': 'xleftrightarrow', 'Rightarrow': 'xRightarrow', 'Leftarrow': 'xLeftarrow', 'Leftrightarrow': 'xLeftrightarrow', 'mapsto': 'xmapsto', 'equilibrium': 'xrightleftharpoons'}.get(kind, 'xrightarrow')
        return '\\' + cmd + (f'[{below}]' if below else '') + '{' + above + '}'
    if t == 'box': return r'\boxed{' + _latex_seq((n.get('slots') or [[]])[0]) + '}'
    if t == 'strike': return r'\cancel{' + _latex_seq((n.get('slots') or [[]])[0]) + '}'
    if t == 'matrix':
        rows = n.get('rows') or []
        p = n.get('props') or {}
        body = r' \\ '.join(' & '.join(_latex_seq(c) for c in ((r.get('cells') if isinstance(r, dict) else r) or [])) for r in rows)
        if p.get('env') == 'cases': return r'\begin{cases} ' + body + r' \end{cases}'
        if p.get('env') == 'aligned': return r'\begin{aligned} ' + body + r' \end{aligned}'
        env = {'paren': 'pmatrix', 'bracket': 'bmatrix', 'brace': 'Bmatrix', 'braceLeft': 'matrix', 'bar': 'vmatrix', 'norm': 'Vmatrix'}.get(p.get('fence'), 'matrix')
        if p.get('fence') == 'braceLeft': return r'\left\{ \begin{matrix} ' + body + r' \end{matrix} \right.'
        return '\\begin{' + env + '} ' + body + ' \\end{' + env + '}'
    if t == 'pile':
        body = r' \\ '.join(_latex_seq(r) for r in (n.get('rows') or []))
        align = (n.get('props') or {}).get('align') or n.get('align') or 'c'
        if align == 'al': return r'\begin{aligned} ' + body + r' \end{aligned}'
        if align in ('l', 'r'): return '\\begin{array}{' + align + '} ' + body + ' \\end{array}'
        return r'\begin{gathered} ' + body + r' \end{gathered}'
    if t == 'chem-structure': return r'\chemfig{' + ((n.get('props') or {}).get('smiles') or '') + '}'
    if t == 'orbital': return r'\orbital{' + ((n.get('props') or {}).get('config') or '') + '}'
    if t == 'lewis': return r'\ce{[' + ((n.get('props') or {}).get('element') or 'O') + ']}'
    return ''


def _latex_fence(n: Dict[str, Any]) -> str:
    p = n.get('props') or {}
    slots = _latex_slots(n)
    left, right = p.get('left', '('), p.get('right', ')')
    ml = lambda d: {'{': r'\{', '}': r'\}', '⟨': r'\langle', '⟩': r'\rangle', '⌊': r'\lfloor', '⌋': r'\rfloor', '⌈': r'\lceil', '⌉': r'\rceil', '‖': r'\|', '': '.'}.get(d, d)
    if len(slots) > 1:
        body = (' \\middle' + ml(p.get('middle', '|')) + ' ').join(_latex_seq(s) for s in slots)
    else:
        body = _latex_seq(slots[0] if slots else [])
    return r'\left' + ml(left) + ' ' + body + r' \right' + ml(right)


_CHEM_ARROWS = {'rightarrow': '->', 'leftarrow': '<-', 'leftrightarrow': '<->', 'equilibrium': '<=>',
                'Rightarrow': '=>', 'Leftarrow': '<=', 'Leftrightarrow': '<->',
                'longrightarrow': '-->', 'Longrightarrow': '=>'}


def _chem_arrow_raw(n: Dict[str, Any]) -> str:
    slots = [list(x or []) for x in (n.get('slots') or [])]
    above = _chem_raw(slots[0] if len(slots) > 0 else [])
    below = _chem_raw(slots[1] if len(slots) > 1 else [])
    out = _CHEM_ARROWS.get((n.get('props') or {}).get('kind'), '->')
    if above:
        out += '[' + above + ']'
    if below:
        out += '[' + below + ']'
    return out


def _chem_raw(nodes: Optional[Iterable[Dict[str, Any]]]) -> str:
    out = ''
    for n in nodes or []:
        if not isinstance(n, dict):
            continue
        t = n.get('type')
        if t == 'char': out += '-' if n.get('value') == '−' else (n.get('value') or '')
        elif t == 'text': out += n.get('text') or ''
        elif t == 'space': out += ' '
        elif t == 'arrow' or (t == 'template' and n.get('template') == 'arrow'):
            out += _chem_arrow_raw(n)
        elif t == 'template':
            s = [list(x or []) for x in (n.get('slots') or [])]
            if n.get('template') == 'scripts':
                p = n.get('props') or {}
                base = _chem_raw(s[0] if s else [])
                sub = _chem_raw(s[1] if len(s) > 1 else [])
                sup = _chem_raw(s[2] if len(s) > 2 else [])
                if p.get('pre'): out += f'^{{{sup}}}' + (f'_{{{sub}}}' if sub else '') + base
                else: out += base + (f'_{{{sub}}}' if sub else '') + (f'^{{{sup}}}' if sup else '')
            elif n.get('template') in ('chem-formula', 'chem-equation'):
                out += _chem_raw(s[0] if s else [])
            else:
                out += _chem_raw([x for sl in s for x in sl])
        elif t == 'row': out += _chem_raw(n.get('children'))
    return out


def _chem_latex_payload(nodes: Optional[Iterable[Dict[str, Any]]]) -> str:
    """mhchem payload with spaces around top-level '+' (matches latex.js)."""
    raw = _chem_raw(nodes)
    out: List[str] = []
    depth = 0
    for ch in raw:
        if ch == '{':
            depth += 1
            out.append(ch)
        elif ch == '}':
            depth = max(0, depth - 1)
            out.append(ch)
        elif ch == '+' and depth == 0:
            out.append(' + ')
        else:
            out.append(ch)
    return re.sub(r'\s+', ' ', ''.join(out)).strip()


def js_ast_to_latex(ast: Optional[Dict[str, Any]]) -> str:
    return _latex_node(ast).strip()


__all__ = ['js_ast_to_omml', 'js_ast_to_latex']
