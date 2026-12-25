"""Shared helpers for Formularly's linear equation syntaxes.

The editor stores equations as the JSON tree documented in ``app/js/core/ast.js``:
a root ``{version, type: 'math', style, children}`` whose nodes are ``char``,
``text``, ``space``, ``template``, ``matrix``, ``pile``, ``accent``,
``overunder``, ``fence``, ``arrow``, ``box``, ``strike``, or one of the
chemistry node types.  This module holds the small constructors, role
classification, symbol tables and canonical comparison helpers shared by the
LaTeX and UnicodeMath codecs.  It uses only the Python standard library.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

AST_VERSION = 1

ROLES = (
    'variable', 'function', 'number', 'text', 'vector', 'matrix', 'tensor',
    'symbol', 'operator', 'relation', 'open', 'close', 'punctuation', 'space',
    'chem', 'chem-state', 'mono', 'sans', 'blackboard', 'fraktur', 'script',
)
_ROLE_SET = frozenset(ROLES)

_BINARY = set('+−-±∓×÷·⋅∗*∘∙⊕⊖⊗⊘⊙∪∩∨∧∖⊎⊂⊃⊆⊇')
_RELATION = set('=<>≤≥≠≈≡∼≃≅∝≪≫∈∉∋⊢⊨∣∥⊥→←↔⇒⇐⇔↦⟶⟵⟷⟹⟸⟺')
_OPEN = set('([{⟨⌊⌈⟦‖|')
_CLOSE = set(')]}⟩⌋⌉⟧')
_PUNCT = set(',;:')
_BIGOPS = set('∑∏∐∫∬∭∮∯∰⋃⋂⋁⋀⨁⨂⨀⨄⨆')
_GREEK_LOWER = re.compile(r'[\u03b1-\u03c9\u03d1\u03d5\u03d6\u03f0\u03f1\u03f5]')
_GREEK_UPPER = re.compile(r'[\u0391-\u03a9]')
_LETTER = re.compile(r'[^\W\d_]', re.UNICODE)


def classify_role(value: str) -> str:
    """Classify a character the same way ``app/js/core/ast.js`` does."""
    ch = str(value or '')
    if not ch:
        return 'symbol'
    if ch == ' ':
        return 'space'
    if any('0' <= c <= '9' for c in ch):
        return 'number'
    if ch in _BIGOPS or ch in _BINARY:
        return 'operator'
    if ch in _RELATION:
        return 'relation'
    if ch in _OPEN:
        return 'open'
    if ch in _CLOSE:
        return 'close'
    if ch in _PUNCT:
        return 'punctuation'
    if _GREEK_LOWER.match(ch) or _GREEK_UPPER.match(ch):
        return 'variable'
    if _LETTER.match(ch):
        return 'variable'
    return 'symbol'


def is_bigop(ch: str) -> bool:
    return ch in _BIGOPS


def is_binary(ch: str) -> bool:
    return ch in _BINARY


def is_relation(ch: str) -> bool:
    return ch in _RELATION


# ---------------------------------------------------------------------------
# Curated LaTeX <-> Unicode tables (the subset the codecs emit and parse)
# ---------------------------------------------------------------------------
LATEX_TO_CHAR: Dict[str, str] = {
    # Greek
    'alpha': 'α', 'beta': 'β', 'gamma': 'γ', 'delta': 'δ', 'epsilon': 'ε',
    'varepsilon': 'ε', 'zeta': 'ζ', 'eta': 'η', 'theta': 'θ', 'vartheta': 'ϑ',
    'iota': 'ι', 'kappa': 'κ', 'lambda': 'λ', 'mu': 'μ', 'nu': 'ν', 'xi': 'ξ',
    'pi': 'π', 'rho': 'ρ', 'varsigma': 'ς', 'sigma': 'σ', 'tau': 'τ',
    'upsilon': 'υ', 'phi': 'φ', 'varphi': 'φ', 'chi': 'χ', 'psi': 'ψ',
    'omega': 'ω', 'Gamma': 'Γ', 'Delta': 'Δ', 'Theta': 'Θ', 'Lambda': 'Λ',
    'Xi': 'Ξ', 'Pi': 'Π', 'Sigma': 'Σ', 'Phi': 'Φ', 'Psi': 'Ψ', 'Omega': 'Ω',
    # Operators and relations
    'pm': '±', 'mp': '∓', 'times': '×', 'div': '÷', 'cdot': '·', 'ast': '∗',
    'star': '⋆', 'circ': '∘', 'bullet': '∙', 'oplus': '⊕', 'ominus': '⊖',
    'otimes': '⊗', 'oslash': '⊘', 'odot': '⊙', 'cap': '∩', 'cup': '∪',
    'vee': '∨', 'wedge': '∧', 'setminus': '∖', 'uplus': '⊎',
    'le': '≤', 'leq': '≤', 'ge': '≥', 'geq': '≥', 'ne': '≠', 'neq': '≠',
    'equiv': '≡', 'sim': '∼', 'simeq': '≃', 'approx': '≈', 'cong': '≅',
    'propto': '∝', 'll': '≪', 'gg': '≫', 'subset': '⊂', 'supset': '⊃',
    'subseteq': '⊆', 'supseteq': '⊇', 'in': '∈', 'ni': '∋', 'notin': '∉',
    'mid': '∣', 'parallel': '∥', 'perp': '⊥', 'vdash': '⊢', 'models': '⊨',
    # Arrows
    'to': '→', 'rightarrow': '→', 'leftarrow': '←', 'leftrightarrow': '↔',
    'Rightarrow': '⇒', 'Leftarrow': '⇐', 'Leftrightarrow': '⇔',
    'mapsto': '↦', 'longrightarrow': '⟶', 'longleftarrow': '⟵',
    'longleftrightarrow': '⟷', 'Longrightarrow': '⟹', 'Longleftarrow': '⟸',
    'Longleftrightarrow': '⟺', 'uparrow': '↑', 'downarrow': '↓',
    'updownarrow': '↕', 'nearrow': '↗', 'searrow': '↘', 'swarrow': '↙',
    'nwarrow': '↖', 'hookleftarrow': '↩', 'hookrightarrow': '↪',
    'rightleftharpoons': '⇌', 'leftrightharpoons': '⇋', 'rightharpoonup': '⇀',
    'rightharpoondown': '⇁', 'leftharpoonup': '↼', 'leftharpoondown': '↽',
    'rightsquigarrow': '⇝', 'leadsto': '⇝',
    # Big operators
    'sum': '∑', 'prod': '∏', 'coprod': '∐', 'int': '∫', 'iint': '∬',
    'iiint': '∭', 'iiiint': '⨌', 'oint': '∮', 'oiint': '∯', 'oiiint': '∰',
    'bigcup': '⋃', 'bigcap': '⋂', 'bigvee': '⋁', 'bigwedge': '⋀',
    'bigoplus': '⨁', 'bigotimes': '⨂', 'bigodot': '⨀', 'biguplus': '⨄',
    'bigsqcup': '⨆',
    # Miscellaneous symbols
    'infty': '∞', 'partial': '∂', 'nabla': '∇', 'forall': '∀', 'exists': '∃',
    'nexists': '∄', 'emptyset': '∅', 'varnothing': '∅', 'hbar': 'ℏ',
    'ell': 'ℓ', 'wp': '℘', 'Re': 'ℜ', 'Im': 'ℑ', 'aleph': 'ℵ', 'angle': '∠',
    'triangle': '△', 'square': '□', 'blacksquare': '■', 'therefore': '∴',
    'because': '∵', 'ldots': '…', 'dots': '…', 'cdots': '⋯', 'vdots': '⋮',
    'ddots': '⋱', 'prime': '′', 'second': '″', 'third': '‴', 'backprime': '‵',
    'neg': '¬', 'lnot': '¬', 'top': '⊤', 'bot': '⊥', 'dagger': '†',
    'ddagger': '‡', 'degree': '°', 'celsius': '℃', 'langle': '⟨',
    'rangle': '⟩', 'lceil': '⌈', 'rceil': '⌉', 'lfloor': '⌊', 'rfloor': '⌋',
    'lvert': '|', 'rvert': '|', 'vert': '|', 'Vert': '‖', 'lVert': '‖',
    'rVert': '‖', 'lbrace': '{', 'rbrace': '}', 'lbrack': '[', 'rbrack': ']',
    'llbracket': '⟦', 'rrbracket': '⟧', 'lBrack': '⟦', 'rBrack': '⟧',
    'backslash': '\\', 'surd': '√', 'clubsuit': '♣', 'diamondsuit': '♢',
    'heartsuit': '♡', 'spadesuit': '♠', 'flat': '♭', 'natural': '♮',
    'sharp': '♯', 'checkmark': '✓',
}

# Characters whose canonical LaTeX spelling is a control word.  The reverse
# table is used by the serialiser; aliases above collapse to these names.
CHAR_TO_LATEX: Dict[str, str] = {}
_CANONICAL_NAMES = {
    '±': 'pm', '∓': 'mp', '×': 'times', '÷': 'div', '·': 'cdot', '∗': 'ast',
    '⋆': 'star', '∘': 'circ', '∙': 'bullet', '⊕': 'oplus', '⊖': 'ominus',
    '⊗': 'otimes', '⊘': 'oslash', '⊙': 'odot', '∩': 'cap', '∪': 'cup',
    '∨': 'vee', '∧': 'wedge', '∖': 'setminus', '⊎': 'uplus', '≤': 'le',
    '≥': 'ge', '≠': 'ne', '≡': 'equiv', '∼': 'sim', '≃': 'simeq',
    '≈': 'approx', '≅': 'cong', '∝': 'propto', '≪': 'll', '≫': 'gg',
    '⊂': 'subset', '⊃': 'supset', '⊆': 'subseteq', '⊇': 'supseteq',
    '∈': 'in', '∋': 'ni', '∉': 'notin', '∣': 'mid', '∥': 'parallel',
    '⊥': 'perp', '⊢': 'vdash', '⊨': 'models', '→': 'to', '←': 'leftarrow',
    '↔': 'leftrightarrow', '⇒': 'Rightarrow', '⇐': 'Leftarrow',
    '⇔': 'Leftrightarrow', '↦': 'mapsto', '⟶': 'longrightarrow',
    '⟵': 'longleftarrow', '⟷': 'longleftrightarrow', '⟹': 'Longrightarrow',
    '⟸': 'Longleftarrow', '⟺': 'Longleftrightarrow', '↑': 'uparrow',
    '↓': 'downarrow', '↕': 'updownarrow', '↗': 'nearrow', '↘': 'searrow',
    '↙': 'swarrow', '↖': 'nwarrow', '↩': 'hookleftarrow', '↪': 'hookrightarrow',
    '⇌': 'rightleftharpoons', '⇋': 'leftrightharpoons', '⇀': 'rightharpoonup',
    '⇁': 'rightharpoondown', '↼': 'leftharpoonup', '↽': 'leftharpoondown',
    '⇝': 'rightsquigarrow', '∑': 'sum', '∏': 'prod', '∐': 'coprod',
    '∫': 'int', '∬': 'iint', '∭': 'iiint', '⨌': 'iiiint', '∮': 'oint',
    '∯': 'oiint', '∰': 'oiiint', '⋃': 'bigcup', '⋂': 'bigcap',
    '⋁': 'bigvee', '⋀': 'bigwedge', '⨁': 'bigoplus', '⨂': 'bigotimes',
    '⨀': 'bigodot', '⨄': 'biguplus', '⨆': 'bigsqcup', '∞': 'infty',
    '∂': 'partial', '∇': 'nabla', '∀': 'forall', '∃': 'exists',
    '∄': 'nexists', '∅': 'emptyset', 'ℏ': 'hbar', 'ℓ': 'ell', '℘': 'wp',
    'ℜ': 'Re', 'ℑ': 'Im', 'ℵ': 'aleph', '∠': 'angle', '△': 'triangle',
    '□': 'square', '■': 'blacksquare', '∴': 'therefore', '∵': 'because',
    '…': 'ldots', '⋯': 'cdots', '⋮': 'vdots', '⋱': 'ddots', '′': 'prime',
    '″': 'second', '‴': 'third', '‵': 'backprime', '¬': 'neg', '⊤': 'top',
    '†': 'dagger', '‡': 'ddagger', '°': 'degree', '℃': 'celsius',
    '⟨': 'langle', '⟩': 'rangle', '⌈': 'lceil', '⌉': 'rceil', '⌊': 'lfloor',
    '⌋': 'rfloor', '‖': 'Vert', '⟦': 'llbracket', '⟧': 'rrbracket',
    '♣': 'clubsuit', '♢': 'diamondsuit', '♡': 'heartsuit', '♠': 'spadesuit',
    '♭': 'flat', '♮': 'natural', '♯': 'sharp', '✓': 'checkmark',
    'α': 'alpha', 'β': 'beta', 'γ': 'gamma', 'δ': 'delta', 'ε': 'epsilon',
    'ζ': 'zeta', 'η': 'eta', 'θ': 'theta', 'ϑ': 'vartheta', 'ι': 'iota',
    'κ': 'kappa', 'λ': 'lambda', 'μ': 'mu', 'ν': 'nu', 'ξ': 'xi', 'π': 'pi',
    'ρ': 'rho', 'ς': 'varsigma', 'σ': 'sigma', 'τ': 'tau', 'υ': 'upsilon',
    'φ': 'phi', 'χ': 'chi', 'ψ': 'psi', 'ω': 'omega', 'Γ': 'Gamma',
    'Δ': 'Delta', 'Θ': 'Theta', 'Λ': 'Lambda', 'Ξ': 'Xi', 'Π': 'Pi',
    'Σ': 'Sigma', 'Φ': 'Phi', 'Ψ': 'Psi', 'Ω': 'Omega',
}
for _ch, _name in _CANONICAL_NAMES.items():
    CHAR_TO_LATEX[_ch] = '\\' + _name

FUNCTIONS = frozenset((
    'sin', 'cos', 'tan', 'cot', 'sec', 'csc', 'arcsin', 'arccos', 'arctan',
    'arccot', 'arcsec', 'arccsc', 'sinh', 'cosh', 'tanh', 'coth', 'sech',
    'csch', 'arsinh', 'arcosh', 'artanh', 'log', 'ln', 'lg', 'exp', 'det',
    'dim', 'ker', 'deg', 'gcd', 'hom', 'arg', 'Pr', 'tr', 'sgn', 'mod',
    'Re', 'Im', 'diag', 'span', 'rank', 'trace', 'lcm',
))
LIMIT_FUNCTIONS = frozenset(('lim', 'max', 'min', 'sup', 'inf', 'limsup', 'liminf'))

# Control words for big operators (LaTeX spelling -> (glyph, integral?)).
BIG_OPS: Dict[str, Tuple[str, bool]] = {
    'sum': ('∑', False), 'prod': ('∏', False), 'coprod': ('∐', False),
    'bigcup': ('⋃', False), 'bigcap': ('⋂', False), 'bigvee': ('⋁', False),
    'bigwedge': ('⋀', False), 'bigoplus': ('⨁', False),
    'bigotimes': ('⨂', False), 'bigodot': ('⨀', False),
    'biguplus': ('⨄', False), 'bigsqcup': ('⨆', False),
    'int': ('∫', True), 'iint': ('∬', True), 'iiint': ('∭', True),
    'iiiint': ('⨌', True), 'oint': ('∮', True), 'oiint': ('∯', True),
    'oiiint': ('∰', True),
}
OP_CHAR_TO_CMD: Dict[str, str] = {glyph: name for name, (glyph, _) in BIG_OPS.items()}

ACCENT_KINDS = (
    'dot', 'ddot', 'dddot', 'hat', 'widehat', 'tilde', 'widetilde', 'bar',
    'vec', 'check', 'breve', 'ring', 'overrightarrow', 'overleftarrow',
    'overleftrightarrow', 'underarrow', 'underleftarrow', 'underdot',
    'undertilde', 'not',
)
OVERUNDER_KINDS = (
    'overline', 'underline', 'overbrace', 'underbrace', 'overarrow',
    'underarrow', 'overset', 'underset', 'stackrel',
)
ARROW_CHARS: Dict[str, str] = {
    '→': 'rightarrow', '←': 'leftarrow', '↔': 'leftrightarrow',
    '⇒': 'Rightarrow', '⇐': 'Leftarrow', '⇔': 'Leftrightarrow',
    '↦': 'mapsto', '⇌': 'equilibrium', '⟶': 'longrightarrow',
    '⟵': 'longleftarrow', '⟷': 'longleftrightarrow', '⇀': 'rightharpoonup',
    '↼': 'leftharpoonup',
}
ARROW_KIND_CHARS: Dict[str, str] = {v: k for k, v in ARROW_CHARS.items()}
ARROW_KIND_CHARS.update({
    'longequal': '=', 'rightleftharpoons': '⇌', 'leftrightharpoons': '⇋',
    'xrightarrow': '→', 'xleftarrow': '←',
})


# ---------------------------------------------------------------------------
# Constructors (mirroring app/js/core/ast.js)
# ---------------------------------------------------------------------------
def clone(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: clone(v) for k, v in value.items()}
    if isinstance(value, list):
        return [clone(v) for v in value]
    return value


def char(value: str, role: Optional[str] = None, **opts: Any) -> Dict[str, Any]:
    v = '' if value is None else str(value)
    out: Dict[str, Any] = {
        'type': 'char',
        'value': v,
        'role': role if role in _ROLE_SET else classify_role(v),
    }
    if opts.get('style'):
        out['style'] = opts['style']
    if opts.get('color'):
        out['color'] = opts['color']
    if opts.get('props'):
        out['props'] = clone(opts['props'])
    return out


def text(value: str, role: str = 'text', **opts: Any) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        'type': 'text',
        'text': '' if value is None else str(value),
        'role': role if role in _ROLE_SET else 'text',
    }
    if opts.get('color'):
        out['color'] = opts['color']
    return out


def space(width: str = 'thin', em: Optional[float] = None, **opts: Any) -> Dict[str, Any]:
    out: Dict[str, Any] = {'type': 'space', 'width': width}
    if em is not None:
        out['em'] = float(em)
    if opts.get('props'):
        out['props'] = clone(opts['props'])
    return out


def template(name: str, slots: Sequence[Sequence[Dict[str, Any]]],
             props: Optional[Dict[str, Any]] = None, **opts: Any) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        'type': 'template',
        'template': name,
        'slots': [normalize_sequence(s) for s in (slots or [])],
        'props': clone(props or {}),
    }
    if opts.get('color'):
        out['color'] = opts['color']
    return out


def frac(num: Sequence[Dict[str, Any]], den: Sequence[Dict[str, Any]],
         variant: str = 'bar', props: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    p = {'variant': variant}
    if props:
        p.update(clone(props))
    return template('frac', [num, den], p)


def binom(num: Sequence[Dict[str, Any]], den: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    return template('binom', [num, den], {})


def sqrt(radicand: Sequence[Dict[str, Any]],
         index: Optional[Sequence[Dict[str, Any]]] = None) -> Dict[str, Any]:
    if index is not None and len(index):
        return template('root', [radicand, index], {'index': True})
    return template('root', [radicand], {'index': False})


def scripts(base: Sequence[Dict[str, Any]],
            sub: Optional[Sequence[Dict[str, Any]]] = None,
            sup: Optional[Sequence[Dict[str, Any]]] = None,
            props: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    p = dict(clone(props or {}))
    p.setdefault('hasSub', bool(sub))
    p.setdefault('hasSup', bool(sup))
    if p.get('tensor'):
        slots = [base or [], sub or [], sup or [], p.get('postSub') or [], p.get('postSup') or []]
        p.pop('postSub', None)
        p.pop('postSup', None)
    else:
        slots = [base or [], sub or [], sup or []]
    return template('scripts', slots, p)


def nary(op: str, body: Sequence[Dict[str, Any]] = (),
         sub: Optional[Sequence[Dict[str, Any]]] = None,
         sup: Optional[Sequence[Dict[str, Any]]] = None,
         props: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    p = {'op': op, 'limits': 'auto'}
    p.update(clone(props or {}))
    return template('nary', [body or [], sub or [], sup or [], [], []], p)


def fence(left: str, right: str, body: Sequence[Dict[str, Any]],
          **props: Any) -> Dict[str, Any]:
    p = {'left': left, 'right': right}
    p.update(clone(props))
    return template('fence', [body or []], p)


def accent(kind: str, base: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    return template('accent', [base or []], {'kind': kind})


def overunder(kind: str, base: Sequence[Dict[str, Any]],
              label: Optional[Sequence[Dict[str, Any]]] = None) -> Dict[str, Any]:
    slots = [base or []]
    if label is not None and len(label):
        slots.append(list(label))
    return template('overunder', slots, {'kind': kind})


def arrow(kind: str, above: Sequence[Dict[str, Any]] = (),
          below: Sequence[Dict[str, Any]] = ()) -> Dict[str, Any]:
    return template('arrow', [above or [], below or []], {'kind': kind})


def matrix(rows: Sequence[Sequence[Sequence[Dict[str, Any]]]],
           **props: Any) -> Dict[str, Any]:
    p = {'align': 'c', 'fence': 'paren'}
    p.update(clone(props))
    norm: List[Dict[str, Any]] = []
    for row in rows or []:
        cells = [normalize_sequence(c) for c in (row or [])]
        norm.append({'cells': cells})
    return {'type': 'matrix', 'rows': norm, 'props': p}


def pile(rows: Sequence[Sequence[Dict[str, Any]]], **props: Any) -> Dict[str, Any]:
    p = {'align': 'c'}
    p.update(clone(props))
    return {'type': 'pile', 'rows': [normalize_sequence(r) for r in (rows or [])], 'props': p}


def box(shape: str, body: Sequence[Dict[str, Any]],
        **props: Any) -> Dict[str, Any]:
    p = {'shape': shape}
    p.update(clone(props))
    return {'type': 'box', 'slots': [normalize_sequence(body)], 'props': p}


def strike(kind: str, body: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    return {'type': 'strike', 'slots': [normalize_sequence(body)], 'props': {'kind': kind}}


def align_mark() -> Dict[str, Any]:
    return {'type': 'char', 'value': '&', 'role': 'space', 'props': {'alignMark': True}}


def row(children: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    return {'type': 'row', 'children': normalize_sequence(children)}


def math(children: Sequence[Dict[str, Any]], style: str = 'display',
         metadata: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        'version': AST_VERSION,
        'type': 'math',
        'style': 'inline' if style == 'inline' else 'display',
        'children': normalize_sequence(children),
    }
    if metadata:
        out['metadata'] = clone(metadata)
    return out


# ---------------------------------------------------------------------------
# Normalisation (mirrors normalizeNode/normalizeMath in ast.js)
# ---------------------------------------------------------------------------
def normalize_sequence(nodes: Optional[Iterable[Any]]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for n in nodes or []:
        if n is None:
            continue
        out.append(normalize_node(n))
    return out


def normalize_node(node: Any) -> Dict[str, Any]:
    if isinstance(node, str):
        return char(node)
    if isinstance(node, list):
        return {'type': 'row', 'children': normalize_sequence(node)}
    if not isinstance(node, dict):
        return char('?')
    t = node.get('type')
    if t == 'row':
        return {'type': 'row', 'children': normalize_sequence(node.get('children') or [])}
    if t == 'char':
        ch = str(node.get('value', node.get('char', '')))
        role = node.get('role') if node.get('role') in _ROLE_SET else classify_role(ch)
        out: Dict[str, Any] = {'type': 'char', 'value': ch, 'role': role}
        if node.get('style'):
            out['style'] = node['style']
        if node.get('color'):
            out['color'] = node['color']
        if node.get('props'):
            out['props'] = clone(node['props'])
        return out
    if t == 'text':
        out = {
            'type': 'text',
            'text': str(node.get('text', '')),
            'role': node.get('role') if node.get('role') in _ROLE_SET else 'text',
        }
        if node.get('color'):
            out['color'] = node['color']
        return out
    if t == 'space':
        out = {'type': 'space'}
        if node.get('width'):
            out['width'] = node['width']
        if node.get('em') is not None:
            out['em'] = node['em']
        if node.get('props'):
            out['props'] = clone(node['props'])
        return out
    if t == 'template':
        slots = node.get('slots') or []
        return {
            'type': 'template',
            'template': node.get('template') or 'frac',
            'slots': [normalize_sequence(s if isinstance(s, list) else []) for s in slots],
            'props': clone(node.get('props') or {}),
        }
    if t == 'matrix':
        rows = []
        for r in node.get('rows') or []:
            cells = r if isinstance(r, list) else (r.get('cells') or [])
            rows.append({'cells': [normalize_sequence(c if isinstance(c, list) else []) for c in cells]})
        out = {'type': 'matrix', 'rows': rows, 'props': clone(node.get('props') or {})}
        for key in ('align', 'colAligns', 'color'):
            if node.get(key) is not None:
                out[key] = clone(node[key])
        return out
    if t == 'pile':
        out = {'type': 'pile',
               'rows': [normalize_sequence(r if isinstance(r, list) else []) for r in (node.get('rows') or [])],
               'props': clone(node.get('props') or {})}
        for key in ('align', 'color'):
            if node.get(key) is not None:
                out[key] = clone(node[key])
        return out
    if t in ('accent', 'overunder', 'fence', 'arrow', 'box', 'strike'):
        slots = node.get('slots') or []
        out = {
            'type': t,
            'slots': [normalize_sequence(s if isinstance(s, list) else []) for s in slots],
            'props': clone(node.get('props') or {}),
        }
        if node.get('kind'):
            out['kind'] = node['kind']
        if node.get('color'):
            out['color'] = node['color']
        return out
    if t in ('chem-structure', 'orbital', 'lewis'):
        out = {'type': t}
        if node.get('props'):
            out['props'] = clone(node['props'])
        if node.get('color'):
            out['color'] = node['color']
        return out
    return {'type': 'char', 'value': '?', 'role': 'symbol', 'props': {'unknownNode': clone(node)}}


def normalize_math(doc: Any) -> Dict[str, Any]:
    if not isinstance(doc, dict):
        if isinstance(doc, list):
            return math(doc)
        if doc is None:
            return math([])
        return math([doc])
    t = doc.get('type')
    if t == 'math':
        out: Dict[str, Any] = {
            'version': AST_VERSION,
            'type': 'math',
            'style': 'inline' if doc.get('style') == 'inline' else 'display',
            'children': normalize_sequence(doc.get('children') or []),
        }
        if isinstance(doc.get('metadata'), dict):
            out['metadata'] = clone(doc['metadata'])
        return out
    if t == 'row' and isinstance(doc.get('children'), list):
        return math(doc['children'])
    return math([doc])


# ---------------------------------------------------------------------------
# Traversal and plain text
# ---------------------------------------------------------------------------
def iter_nodes(doc_or_node: Any) -> Iterable[Dict[str, Any]]:
    if isinstance(doc_or_node, list):
        for n in doc_or_node:
            yield from iter_nodes(n)
        return
    if not isinstance(doc_or_node, dict):
        return
    yield doc_or_node
    t = doc_or_node.get('type')
    if t in ('math', 'row'):
        yield from iter_nodes(doc_or_node.get('children') or [])
    elif t == 'matrix':
        for r in doc_or_node.get('rows') or []:
            for c in (r.get('cells') if isinstance(r, dict) else r) or []:
                yield from iter_nodes(c)
    elif t == 'pile':
        for r in doc_or_node.get('rows') or []:
            yield from iter_nodes(r)
    else:
        for s in doc_or_node.get('slots') or []:
            yield from iter_nodes(s)


def to_plain_text(node_or_doc: Any) -> str:
    """Flatten to plain Unicode text (mirrors ``toPlainText`` in ast.js)."""
    if not node_or_doc:
        return ''
    if isinstance(node_or_doc, str):
        return node_or_doc
    if isinstance(node_or_doc, list):
        return ''.join(to_plain_text(n) for n in node_or_doc)
    if not isinstance(node_or_doc, dict):
        return ''
    t = node_or_doc.get('type')
    if t in ('math', 'row'):
        return ''.join(to_plain_text(n) for n in (node_or_doc.get('children') or []))
    if t == 'char':
        return node_or_doc.get('value') or ''
    if t == 'text':
        return node_or_doc.get('text') or ''
    if t == 'space':
        return ' '
    if t == 'matrix':
        return '; '.join(', '.join(to_plain_text(c) for c in ((r.get('cells') if isinstance(r, dict) else r) or []))
                         for r in (node_or_doc.get('rows') or []))
    if t == 'pile':
        return '\n'.join(to_plain_text(r) for r in (node_or_doc.get('rows') or []))
    if t == 'template':
        name = node_or_doc.get('template')
        slots = node_or_doc.get('slots') or []
        if name == 'frac' and len(slots) >= 2:
            return '(%s)/(%s)' % (to_plain_text(slots[0]), to_plain_text(slots[1]))
        if name == 'root' and slots:
            return '√(%s)' % to_plain_text(slots[0])
        if name == 'scripts' and slots:
            base = to_plain_text(slots[0])
            sub = to_plain_text(slots[1]) if len(slots) > 1 else ''
            sup = to_plain_text(slots[2]) if len(slots) > 2 else ''
            return '%s%s%s' % (base, '_' + sub if sub else '', '^' + sup if sup else '')
        if name == 'nary' and slots:
            op = (node_or_doc.get('props') or {}).get('op', '∑')
            return '%s(%s)' % (op, to_plain_text(slots[0]))
        if name == 'fence' and slots:
            p = node_or_doc.get('props') or {}
            return '%s%s%s' % (p.get('left', ''), to_plain_text(slots[0]), p.get('right', ''))
        return ''.join(to_plain_text(s) for s in slots)
    if t in ('accent', 'overunder', 'fence', 'arrow', 'box', 'strike'):
        return ''.join(to_plain_text(s) for s in (node_or_doc.get('slots') or []))
    if t == 'chem-structure':
        return (node_or_doc.get('props') or {}).get('smiles', '')
    if t == 'orbital':
        return (node_or_doc.get('props') or {}).get('config', '')
    if t == 'lewis':
        return (node_or_doc.get('props') or {}).get('element', 'O')
    return ''


# ---------------------------------------------------------------------------
# Canonical comparison
# ---------------------------------------------------------------------------
_KEEP_PROPS = {
    'frac': ('variant', 'continued'),
    'root': ('index',),
    'scripts': ('pre', 'tensor'),
    'nary': ('op', 'limits'),
    'fence': ('left', 'right', 'middle'),
    'accent': ('kind',),
    'overunder': ('kind',),
    'arrow': ('kind',),
    'box': ('shape',),
    'strike': ('kind',),
    'phantom': ('kind',),
    'cases': (),
    'chem-formula': ('source',),
    'chem-equation': ('source',),
}
_LAYOUT_PROPS = ('limits', 'integral', 'operatorText', 'align', 'colAligns',
                 'colLines', 'rowLines', 'colGap', 'rowGap', 'env', 'small',
                 'index')


def _trim_slots(slots: List[Any]) -> List[Any]:
    out = list(slots)
    while len(out) > 1 and not out[-1]:
        out.pop()
    return out


def canonical_ast(doc: Any, *, keep_layout: bool = True) -> Any:
    """Return a comparable representation of an equation.

    With ``keep_layout=False`` layout-only details that a linear format cannot
    express (matrix alignment, partition lines, n-ary limit placement, root
    index flag) are dropped; roles, styles, structure and text are kept.
    """
    d = normalize_math(doc)
    return {
        'style': d['style'],
        'children': [canonical_node(n, keep_layout=keep_layout) for n in d['children']],
    }


def canonical_node(n: Dict[str, Any], *, keep_layout: bool = True) -> Any:
    if not isinstance(n, dict):
        return str(n)
    t = n.get('type')
    if t == 'char':
        val = n.get('value') or ''
        out: Dict[str, Any] = {'type': 'char', 'value': val, 'role': n.get('role') or classify_role(val)}
        if n.get('style'):
            out['style'] = n['style']
        if n.get('color'):
            out['color'] = n['color']
        if n.get('props'):
            props = {k: v for k, v in n['props'].items() if k in ('alignMark', 'unknownNode')}
            if props:
                out['props'] = props
        return out
    if t == 'text':
        out = {'type': 'text', 'text': n.get('text') or '', 'role': n.get('role') or 'text'}
        if n.get('color'):
            out['color'] = n['color']
        return out
    if t == 'space':
        out = {'type': 'space', 'width': n.get('width') or 'thin'}
        if n.get('em') is not None:
            out['em'] = n['em']
        return out
    if t == 'template':
        name = n.get('template') or 'frac'
        p = n.get('props') or {}
        slots = [canonical_seq(s, keep_layout=keep_layout) for s in (n.get('slots') or [])]
        keep = {}
        for key in _KEEP_PROPS.get(name, ()):
            if key not in p:
                continue
            if not keep_layout and key in _LAYOUT_PROPS:
                continue
            if name == 'frac' and key == 'variant' and p[key] == 'bar':
                continue
            if name == 'root' and key == 'index':
                continue
            if name == 'scripts' and p[key] is False:
                continue
            if name == 'box' and key == 'shape' and p[key] == 'rect':
                continue
            keep[key] = p[key]
        out = {'type': 'template', 'template': name, 'slots': _trim_slots(slots), 'props': keep}
        if n.get('color'):
            out['color'] = n['color']
        return out
    if t == 'matrix':
        rows = []
        for r in n.get('rows') or []:
            cells = [canonical_seq(c, keep_layout=keep_layout) for c in ((r.get('cells') if isinstance(r, dict) else r) or [])]
            rows.append(cells)
        p = n.get('props') or {}
        keep = {}
        if p.get('fence'):
            keep['fence'] = p['fence']
        if keep_layout:
            for key in ('align', 'env', 'colAligns', 'colLines', 'rowLines', 'colGap', 'rowGap', 'small'):
                if p.get(key) not in (None, '', False):
                    keep[key] = p[key]
        return {'type': 'matrix', 'rows': rows, 'props': keep}
    if t == 'pile':
        rows = [canonical_seq(r, keep_layout=keep_layout) for r in (n.get('rows') or [])]
        out = {'type': 'pile', 'rows': rows}
        if keep_layout:
            p = n.get('props') or {}
            if p.get('align') and p['align'] != 'c':
                out['align'] = p['align']
            if p.get('substack'):
                out['substack'] = True
        return out
    if t in ('accent', 'overunder', 'fence', 'arrow', 'box', 'strike'):
        slots = [canonical_seq(s, keep_layout=keep_layout) for s in (n.get('slots') or [])]
        p = n.get('props') or {}
        keys = _KEEP_PROPS.get(t, ())
        keep = {k: (n.get(k) if n.get(k) is not None else p.get(k)) for k in keys
                if (n.get(k) is not None or p.get(k) is not None)}
        if t == 'box' and keep.get('shape') == 'rect':
            keep.pop('shape')
        return {'type': t, 'slots': _trim_slots(slots), 'props': keep}
    if t in ('chem-structure', 'orbital', 'lewis'):
        p = n.get('props') or {}
        return {'type': t, 'props': {k: p.get(k) for k in sorted(p)}}
    return {'type': t}


def canonical_seq(nodes: Any, *, keep_layout: bool = True) -> List[Any]:
    if not isinstance(nodes, list):
        return []
    out: List[Any] = []
    for n in nodes:
        c = canonical_node(n, keep_layout=keep_layout)
        if (c.get('type') == 'template' and c.get('template') == 'scripts'
                and not c.get('props', {}).get('pre')
                and not c.get('props', {}).get('tensor')
                and not any(c.get('slots', [])[1:])):
            out.extend(c['slots'][0] if c.get('slots') else [])
        else:
            out.append(c)
    merged: List[Any] = []
    for n in out:
        if (merged and isinstance(n, dict) and n.get('type') == 'space'
                and isinstance(merged[-1], dict) and merged[-1].get('type') == 'space'
                and n.get('width') == merged[-1].get('width')):
            continue
        merged.append(n)
    return merged


def ast_equal(a: Any, b: Any, *, keep_layout: bool = True) -> bool:
    return canonical_ast(a, keep_layout=keep_layout) == canonical_ast(b, keep_layout=keep_layout)


__all__ = [
    'AST_VERSION', 'ROLES', 'classify_role', 'is_bigop', 'is_binary', 'is_relation',
    'LATEX_TO_CHAR', 'CHAR_TO_LATEX', 'FUNCTIONS', 'LIMIT_FUNCTIONS', 'BIG_OPS',
    'OP_CHAR_TO_CMD', 'ACCENT_KINDS', 'OVERUNDER_KINDS', 'ARROW_CHARS', 'ARROW_KIND_CHARS',
    'clone', 'char', 'text', 'space', 'template', 'frac', 'binom', 'sqrt', 'scripts',
    'nary', 'fence', 'accent', 'overunder', 'arrow', 'matrix', 'pile', 'box', 'strike',
    'align_mark', 'row', 'math', 'normalize_node', 'normalize_math', 'normalize_sequence',
    'iter_nodes', 'to_plain_text', 'canonical_node', 'canonical_seq', 'canonical_ast',
    'ast_equal',
]
