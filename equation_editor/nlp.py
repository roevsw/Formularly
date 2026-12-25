"""Natural-language ⇄ LaTeX conversion for common mathematical phrasing.

The forward parser accepts both compact and wordy English phrasing: word
numbers (including fractions and mixed numbers), operators written as words,
integrals with bounds in either order, ordinary and partial derivatives,
limits, sums/products, roots, fractions, quotients, ratios, binomial
coefficients, logarithmic bases and common function powers.  The reverse
describer turns a LaTeX expression into a readable English sentence.
"""
from __future__ import annotations

import re
from fractions import Fraction
from typing import Any, Dict, List, Optional, Tuple

from .latexcodec import parse_latex_ast

WORD_NUMBERS = {
    'zero': 0, 'one': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5, 'six': 6,
    'seven': 7, 'eight': 8, 'nine': 9, 'ten': 10, 'eleven': 11, 'twelve': 12,
    'thirteen': 13, 'fourteen': 14, 'fifteen': 15, 'sixteen': 16, 'seventeen': 17,
    'eighteen': 18, 'nineteen': 19, 'twenty': 20, 'thirty': 30, 'forty': 40,
    'fifty': 50, 'sixty': 60, 'seventy': 70, 'eighty': 80, 'ninety': 90,
}
NUMBER_WORDS = list(WORD_NUMBERS) + ['hundred', 'thousand']
ORDINAL_WORDS = {
    'first': 1, 'second': 2, 'third': 3, 'fourth': 4, 'fifth': 5, 'sixth': 6,
    'seventh': 7, 'eighth': 8, 'ninth': 9, 'tenth': 10, 'eleventh': 11,
    'twelfth': 12, 'thirteenth': 13, 'fourteenth': 14, 'fifteenth': 15,
    'sixteenth': 16, 'seventeenth': 17, 'eighteenth': 18, 'nineteenth': 19,
    'twentieth': 20,
}
FRACTION_DENOMINATORS = {
    'half': 2, 'halves': 2, 'third': 3, 'thirds': 3, 'quarter': 4, 'quarters': 4,
    'fourth': 4, 'fourths': 4, 'fifth': 5, 'fifths': 5, 'sixth': 6, 'sixths': 6,
    'seventh': 7, 'sevenths': 7, 'eighth': 8, 'eighths': 8, 'ninth': 9, 'ninths': 9,
    'tenth': 10, 'tenths': 10,
}
GREEK = {
    'alpha': r'\alpha', 'beta': r'\beta', 'gamma': r'\gamma', 'delta': r'\delta', 'epsilon': r'\epsilon',
    'zeta': r'\zeta', 'eta': r'\eta', 'theta': r'\theta', 'iota': r'\iota', 'kappa': r'\kappa',
    'lambda': r'\lambda', 'mu': r'\mu', 'nu': r'\nu', 'xi': r'\xi', 'pi': r'\pi', 'rho': r'\rho',
    'sigma': r'\sigma', 'tau': r'\tau', 'upsilon': r'\upsilon', 'phi': r'\phi', 'chi': r'\chi',
    'psi': r'\psi', 'omega': r'\omega', 'infinity': r'\infty', 'infty': r'\infty',
}
FUNCTIONS = {
    'sine': r'\sin', 'sin': r'\sin', 'cosine': r'\cos', 'cos': r'\cos', 'tangent': r'\tan', 'tan': r'\tan',
    'cotangent': r'\cot', 'cot': r'\cot', 'secant': r'\sec', 'sec': r'\sec', 'cosecant': r'\csc', 'csc': r'\csc',
    'arcsine': r'\arcsin', 'arccosine': r'\arccos', 'arctangent': r'\arctan',
    'hyperbolic sine': r'\sinh', 'hyperbolic cosine': r'\cosh', 'hyperbolic tangent': r'\tanh',
    'natural logarithm': r'\ln', 'natural log': r'\ln', 'logarithm': r'\log', 'log': r'\log', 'ln': r'\ln',
    'exponential': r'\exp', 'exp': r'\exp', 'absolute value': r'abs',
    'inverse sine': r'\arcsin', 'inverse cosine': r'\arccos', 'inverse tangent': r'\arctan',
    'arc sine': r'\arcsin', 'arc cosine': r'\arccos', 'arc tangent': r'\arctan',
}
RELATIONS = [
    ('is greater than or equal to', r'\ge'), ('greater than or equal to', r'\ge'),
    ('is less than or equal to', r'\le'), ('less than or equal to', r'\le'),
    ('is not equal to', r'\ne'), ('not equal to', r'\ne'), ('does not equal', r'\ne'),
    ('is approximately equal to', r'\approx'), ('approximately equal to', r'\approx'),
    ('is approximately', r'\approx'), ('is about', r'\approx'), ('is roughly', r'\approx'),
    ('is proportional to', r'\propto'), ('proportional to', r'\propto'),
    ('is identically equal to', r'\equiv'), ('is identical to', r'\equiv'),
    ('is the same as', '='), ('is equal to', '='), ('equals', '='), ('equal to', '='),
    ('is greater than', '>'), ('greater than', '>'), ('is less than', '<'), ('less than', '<'),
    ('is at least', r'\ge'), ('is at most', r'\le'), ('at least', r'\ge'), ('at most', r'\le'),
    ('is no less than', r'\ge'), ('is no more than', r'\le'),
    ('plus or minus', r'\pm'), ('minus or plus', r'\mp'),
    ('plus', '+'), ('minus', '-'), ('multiplied by', r'\times'), ('times', r'\times'),
    ('divided by', r'\div'), ('over', '/'), ('per', '/'),
    ('squared', '^2'), ('cubed', '^3'),
    ('to the power of', '^'), ('raised to the power of', '^'), ('raised to', '^'),
    ('to the power', '^'), ('to the', '^'),
]
_POWER_WORDS = {
    'first': 1, 'second': 2, 'third': 3, 'fourth': 4, 'fifth': 5, 'sixth': 6,
    'seventh': 7, 'eighth': 8, 'ninth': 9, 'tenth': 10,
}

# Convert simple LaTeX fragments that may be typed directly into the
# natural-language box before the word patterns run.
_DIRECT_LATEX = [
    (r'\\cdot\b', ' * '), (r'\\times\b', ' * '), (r'\\div\b', ' / '),
    (r'\\left\b', ''), (r'\\right\b', ''),
    (r'\\,|\\;|\\:|\\!|\\quad\b|\\qquad\b', ' '),
    (r'\\pi\b', ' pi '), (r'\\infty\b', ' infinity '), (r'\\theta\b', ' theta '),
    (r'\\alpha\b', ' alpha '), (r'\\beta\b', ' beta '), (r'\\gamma\b', ' gamma '),
    (r'\\lambda\b', ' lambda '), (r'\\mu\b', ' mu '), (r'\\sigma\b', ' sigma '),
    (r'\\omega\b', ' omega '), (r'\\phi\b', ' phi '), (r'\\Delta\b', ' delta '),
]


def _split_cardinal(words: List[str]) -> Optional[int]:
    """Turn a run of number words such as ``one hundred and five`` into 105."""
    if not words:
        return None
    total = 0
    current = 0
    seen = False
    for word in words:
        if word == 'and':
            if not seen:
                return None
            continue
        if word == 'hundred':
            current = (current or 1) * 100
            seen = True
        elif word == 'thousand':
            total += (current or 1) * 1000
            current = 0
            seen = True
        elif word in WORD_NUMBERS:
            value = WORD_NUMBERS[word]
            if value >= 10 and value % 10 == 0 and current and current % 10 != 0:
                # Two tens in a row are not one number (``twenty thirty``).
                return None
            current += value
            seen = True
        else:
            return None
    if not seen:
        return None
    return total + current


def _replace_fraction_phrases(s: str) -> str:
    """Replace ``two thirds``, ``one and a half`` and ``a half`` with fractions."""
    cardinals = '|'.join(sorted(WORD_NUMBERS, key=len, reverse=True))
    denoms = '|'.join(sorted(FRACTION_DENOMINATORS, key=len, reverse=True))

    def mixed(match: re.Match) -> str:
        whole = WORD_NUMBERS[match.group(1)]
        den = FRACTION_DENOMINATORS[match.group(2)]
        frac = Fraction(whole * den + 1, den)
        return f' \\frac{{{frac.numerator}}}{{{frac.denominator}}} '

    def simple(match: re.Match) -> str:
        whole_word = match.group(1)
        whole = 1 if whole_word == 'a' else WORD_NUMBERS[whole_word]
        den = FRACTION_DENOMINATORS[match.group(2)]
        frac = Fraction(whole, den)
        return f' \\frac{{{frac.numerator}}}{{{frac.denominator}}} '

    s = re.sub(rf'\b({cardinals})\s+and\s+(?:a\s+)?({denoms})\b', mixed, s)
    s = re.sub(rf'\b(a|{cardinals})\s+({denoms})\b', simple, s)
    return s


def _replace_cardinals(s: str) -> str:
    number_words = '|'.join(sorted(NUMBER_WORDS, key=len, reverse=True))
    pattern = re.compile(rf'\b(?:{number_words})(?:(?:\s+and)?\s+(?:{number_words}))*\b')

    def repl(match: re.Match) -> str:
        words = match.group(0).split()
        value = _split_cardinal(words)
        return str(value) if value is not None else match.group(0)

    return pattern.sub(repl, s)


def _words_to_symbols(phrase: str) -> str:
    s = ' ' + phrase.strip().lower() + ' '
    s = s.replace('−', '-').replace('–', '-').replace('—', '-')
    s = s.replace('×', ' times ').replace('·', ' times ').replace('÷', ' divided by ')
    s = _replace_fraction_phrases(s)
    s = _replace_cardinals(s)
    # Fractional multipliers written as words.
    s = re.sub(r'\b(?:a\s+)?(half|third|quarter|fourth|fifth|sixth|seventh|eighth|ninth|tenth)\s+of\b',
               lambda m: f' \\frac{{1}}{{{FRACTION_DENOMINATORS[m.group(1)]}}} ', s)
    s = re.sub(r'\btwice\b', ' 2 ', s)
    s = re.sub(r'\bthrice\b', ' 3 ', s)
    # "x to the fourth power" -> "x ^ 4".
    s = re.sub(r'\bto\s+the\s+(' + '|'.join(_POWER_WORDS) + r')\s+power\b',
               lambda m: f' ^{_POWER_WORDS[m.group(1)]} ', s)
    s = s.replace('square root of', ' sqrt ').replace('cube root of', ' cbrt ').replace('nth root of', ' root ')
    s = s.replace('the square root of', ' sqrt ').replace('absolute value of', ' abs ')
    # Function names, including function powers such as "sine squared of x".
    for name, cmd in sorted(FUNCTIONS.items(), key=lambda kv: -len(kv[0])):
        pat = re.escape(name)
        def power_repl(m, c=cmd):
            power = 2 if m.group(1) == 'squared' else 3
            return f' {c}^{{{power}}} '
        s = re.sub(rf'(?<!\\)\b{pat}\s+(squared|cubed)\s+(?:of\s+)?', power_repl, s)
        s = re.sub(rf'(?<!\\)\b{pat}\s+of\b', lambda m, c=cmd: f' {c} ', s)
        s = re.sub(rf'(?<!\\)\b{pat}\b', lambda m, c=cmd: f' {c} ', s)
    # Negative word numbers.
    s = re.sub(r'\bnegative\s+(\d+(?:\.\d+)?)\b', r' -\1 ', s)
    for name, sym in sorted(RELATIONS, key=lambda kv: -len(kv[0])):
        s = re.sub(rf'\b{re.escape(name)}\b', lambda m, sy=sym: f' {sy} ', s)
    for name, sym in sorted(GREEK.items(), key=lambda kv: -len(kv[0])):
        s = re.sub(rf'(?<!\\)\b{re.escape(name)}\b', lambda m, sy=sym: f' {sy} ', s)
    s = re.sub(r'\bpercent\b', r' \% ', s)
    s = re.sub(r'\bdegrees?\s+celsius\b', ' °C ', s)
    s = re.sub(r'\bdegrees?\s+fahrenheit\b', ' °F ', s)
    s = re.sub(r'\bdegrees?\b', ' ° ', s)
    return re.sub(r'\s+', ' ', s).strip()


def _clean_output(s: str) -> str:
    s = re.sub(r'\s+', ' ', s).strip()
    s = s.replace('( ', '(').replace(' )', ')')
    s = re.sub(r'\s+([,;:])', r'\1', s)
    s = re.sub(r'\s+([_^])\s*', r'\1', s)
    # "to the minus x" is one exponent: e^{-x}, not e^- x.
    s = re.sub(r'([_^])-\s*([A-Za-z0-9]+)', r'\1{-\2}', s)

    # "e to the minus x squared" is e^{-x^2}: a power spoken after an
    # exponent belongs to that exponent, never a double superscript.
    def merge(m: re.Match) -> str:
        strip = lambda t: t[1:-1] if t.startswith('{') else t
        outer = strip(m.group(2))
        return '^{%s^%s}' % (strip(m.group(1)), outer if len(outer) == 1 else '{%s}' % outer)

    s = re.sub(r'\^(\{[^{}]*\}|[A-Za-z0-9]+)\^(\{[^{}]*\}|[A-Za-z0-9]+)', merge, s)
    return s


def _wrap_term(text: str) -> str:
    t = text.strip()
    if not t:
        return t
    # Parenthesise a sum or difference when it becomes an operand of a
    # binary operator, but leave single tokens and already grouped terms alone.
    if re.search(r'(?<![\\^_])\s[+\-]\s', t) and not (t.startswith('(') and t.endswith(')')):
        return f'({t})'
    return t


def _result(latex: str, pattern: str, raw: str, **extra: Any) -> Dict[str, Any]:
    out = {'ok': bool(latex), 'latex': _clean_output(latex), 'pattern': pattern, 'normalized': raw}
    if not out['ok']:
        out['error'] = 'Could not interpret the phrase'
    out.update(extra)
    return out


def _bare_prefix(s: str) -> str:
    """Strip polite lead-ins such as ``please find`` and trailing filler."""
    s = ' ' + str(s or '').strip().lower() + ' '
    s = re.sub(r'[?!.]+$', ' ', s)
    lead = re.compile(
        r'^\s*(?:please\s+)?(?:can\s+you\s+|could\s+you\s+|would\s+you\s+|will\s+you\s+|help\s+me\s+)?'
        r'(?:solve|find|calculate|compute|evaluate|work\s+out|determine|give\s+me|tell\s+me|'
        r'what\s+is|what\'s|whats|what\s+are|how\s+much\s+is|how\s+many\s+is|write|express)?\s*'
        r'(?:the\s+)?(?:value\s+of\s+|result\s+of\s+|equation\s+|expression\s+)?'
    )
    for _ in range(3):
        nxt = lead.sub(' ', s, count=1)
        if nxt == s:
            break
        s = ' ' + nxt.strip() + ' '
    s = re.sub(r'\s+for\s+(?:the\s+)?(?:variable\s+)?[a-z]\s*$', ' ', s)
    s = re.sub(r'\s+please\s*$', ' ', s)
    return re.sub(r'\s+', ' ', s).strip()


def _strip_differential(body: str) -> Tuple[str, Optional[str]]:
    m = re.search(r'\s+d\s*([a-z])\s*$', ' ' + body.strip() + ' ')
    if m:
        return re.sub(r'\s+d\s*[a-z]\s*$', '', ' ' + body.strip() + ' ').strip(), m.group(1)
    return body.strip(), None


def _order_value(word: str) -> int:
    w = (word or '').strip().lower()
    if w in ORDINAL_WORDS:
        return ORDINAL_WORDS[w]
    if w in _POWER_WORDS:
        return _POWER_WORDS[w]
    m = re.match(r'(\d+)', w)
    return int(m.group(1)) if m else 1


def natural_language_to_latex(text: str) -> Dict[str, Any]:
    raw = str(text or '').strip()
    if not raw:
        return {'ok': False, 'error': 'Empty input'}
    s = raw.lower()
    for pat, repl in _DIRECT_LATEX:
        s = re.sub(pat, repl, s)
    s = _bare_prefix(s)

    # --- integrals ---------------------------------------------------------
    integral_kind = r'(?:(double|triple|contour)\s+)?integral'
    m = re.search(
        rf'\b(?:the\s+)?{integral_kind}\s+(?:of\s+)?(.+?)\s+from\s+(.+?)\s+to\s+(.+?)'
        rf'(?:\s+(?:with\s+respect\s+to|w\.?r\.?t\.?|d)\s*([a-z]))?\s*$', s)
    if not m:
        m = re.search(
            rf'\b(?:the\s+)?{integral_kind}\s+from\s+(.+?)\s+to\s+(.+?)\s+(?:of\s+)?(.+?)'
            rf'(?:\s+(?:with\s+respect\s+to|w\.?r\.?t\.?|d)\s*([a-z]))?\s*$', s)
        if m:
            kind, lo, hi, body, var = m.groups()
            m = None
            order = ('after', kind, lo, hi, body, var)
        else:
            order = None
    else:
        kind, body, lo, hi, var = m.groups()
        order = ('before', kind, body, lo, hi, var)
    if order is not None:
        if order[0] == 'before':
            _, kind, body, lo, hi, var = order
        else:
            _, kind, lo, hi, body, var = order
        body, diff_var = _strip_differential(body)
        var = (var or diff_var or _guess_variable(body) or 'x').strip()
        lo = re.sub(r'^[a-z]\s*(?:=|equals)\s*', '', lo.strip())
        hi = re.sub(r'^[a-z]\s*(?:=|equals)\s*', '', hi.strip())
        op = {'double': r'\iint', 'triple': r'\iiint', 'contour': r'\oint'}.get(kind or '', r'\int')
        latex = rf'{op}_{{{_inline_phrase(lo)}}}^{{{_inline_phrase(hi)}}} {_inline_phrase(body)}\, d{var}'
        return _result(latex, 'integral', raw, variable=var, lower=lo, upper=hi)

    m = re.search(
        rf'\b(?:the\s+)?{integral_kind}\s+(?:of\s+)?(.+?)'
        rf'(?:\s+(?:with\s+respect\s+to|w\.?r\.?t\.?|d)\s*([a-z]))?\s*$', s)
    if m and ' from ' not in s:
        kind, body, var = m.groups()
        body, diff_var = _strip_differential(body)
        var = (var or diff_var or _guess_variable(body) or 'x').strip()
        op = {'double': r'\iint', 'triple': r'\iiint', 'contour': r'\oint'}.get(kind or '', r'\int')
        return _result(rf'{op} {_inline_phrase(body)}\, d{var}', 'indefinite_integral', raw, variable=var)

    # --- derivative patterns ----------------------------------------------
    deriv_order = r'(first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|\d+(?:st|nd|rd|th))?'
    m = re.search(
        rf'\b(?:the\s+)?{deriv_order}\s*(partial\s+)?derivative\s+of\s+(.+?)'
        rf'(?:\s+(?:with\s+respect\s+to|w\.?r\.?t\.?)\s+([a-z])\b)?\s*$', s)
    if m:
        order_word, partial, body, var = m.groups()
        var = (var or _guess_variable(body) or 'x').strip()
        return _derivative_result(body, var, _order_value(order_word or 'first'), bool(partial), raw, 'derivative')
    m = re.search(
        rf'\b(?:the\s+)?{deriv_order}\s*(partial\s+)?derivative\s+with\s+respect\s+to\s+'
        rf'([a-z])\s+of\s+(.+?)\s*$', s)
    if m:
        order_word, partial, var, body = m.groups()
        return _derivative_result(body, var, _order_value(order_word or 'first'), bool(partial), raw, 'derivative')
    m = re.search(
        r'\b(?:the\s+)?d\s*(?:\^\s*\(?(\d+)\)?)?\s*/\s*d([a-z])\s*'
        r'(?:\^\s*\(?(\d+)\)?)?\s*(?:of\s+)?(.+?)\s*$', s)
    if m:
        order = int(m.group(1) or m.group(3) or 1)
        return _derivative_result(m.group(4), m.group(2), order, False, raw, 'derivative')
    m = re.search(r'\bdifferentiate\s+(.+?)(?:\s+(?:with\s+respect\s+to|w\.?r\.?t\.?)\s+([a-z]))?\s*$', s)
    if m:
        body = m.group(1)
        var = (m.group(2) or _guess_variable(body) or 'x').strip()
        return _derivative_result(body, var, 1, False, raw, 'derivative')
    m = re.search(r'\b(?:the\s+)?derivative\s+of\s+(.+?)(?:\s+with\s+respect\s+to\s+([a-z]))?\s*$', s)
    if m:
        body = m.group(1)
        var = (m.group(2) or _guess_variable(body) or 'x').strip()
        return _derivative_result(body, var, 1, False, raw, 'derivative')

    # --- limits ------------------------------------------------------------
    limit_word = r'(?:approaches|goes\s+to|tends\s+to|->|→)'
    m = re.search(rf'\b(?:the\s+)?limit\s+(?:of\s+)?(.+?)\s+as\s+([a-z])\s+{limit_word}\s+(.+?)\s*$', s)
    if m:
        body, var, point = m.groups()
        return _result(rf'\lim_{{{var} \to {_inline_phrase(point)}}} {_inline_phrase(body)}', 'limit', raw,
                       variable=var, point=point)
    m = re.search(rf'\b(?:the\s+)?limit\s+as\s+([a-z])\s+{limit_word}\s+(.+?)\s+of\s+(.+?)\s*$', s)
    if m:
        var, point, body = m.groups()
        return _result(rf'\lim_{{{var} \to {_inline_phrase(point)}}} {_inline_phrase(body)}', 'limit', raw,
                       variable=var, point=point)
    m = re.search(rf'\b(?:the\s+)?limit\s+(?:of\s+)?([a-z])\s+{limit_word}\s+(.+?)\s+of\s+(.+?)\s*$', s)
    if m:
        var, point, body = m.groups()
        return _result(rf'\lim_{{{var} \to {_inline_phrase(point)}}} {_inline_phrase(body)}', 'limit', raw,
                       variable=var, point=point)

    # --- sums and products -------------------------------------------------
    bigop = r'(sum|product|series)'
    m = re.search(
        rf'\b(?:the\s+)?{bigop}\s+(?:of\s+)?(.+?)\s+from\s+([a-z])\s*(?:=|equals|equal\s+to)?\s*(.+?)\s+to\s+(.+?)\s*$', s)
    if m:
        kind, body, var, lo, hi = m.groups()
        op = r'\prod' if kind in ('product', 'series') else r'\sum'
        return _result(rf'{op}_{{{var}={_inline_phrase(lo)}}}^{{{_inline_phrase(hi)}}} {_inline_phrase(body)}',
                       kind if kind != 'series' else 'product', raw, variable=var, lower=lo, upper=hi)
    m = re.search(
        rf'\b(?:the\s+)?{bigop}\s+from\s+([a-z])\s*(?:=|equals|equal\s+to)?\s*(.+?)\s+to\s+(.+?)\s+of\s+(.+?)\s*$', s)
    if m:
        kind, var, lo, hi, body = m.groups()
        op = r'\prod' if kind in ('product', 'series') else r'\sum'
        return _result(rf'{op}_{{{var}={_inline_phrase(lo)}}}^{{{_inline_phrase(hi)}}} {_inline_phrase(body)}',
                       kind if kind != 'series' else 'product', raw, variable=var, lower=lo, upper=hi)

    m = re.search(
        rf'\b(?:the\s+)?{bigop}\s+(?:of\s+)?(.+?)\s+from\s+(.+?)\s+to\s+(.+?)\s*$', s)
    if m:
        kind, body, lo, hi = m.groups()
        op = r'\prod' if kind in ('product', 'series') else r'\sum'
        var = _guess_variable(body) or 'i'
        return _result(rf'{op}_{{{var}={_inline_phrase(lo)}}}^{{{_inline_phrase(hi)}}} {_inline_phrase(body)}',
                       kind if kind != 'series' else 'product', raw, variable=var, lower=lo, upper=hi)

    # Two-term word operations.
    m = re.search(r'\b(?:the\s+)?(sum|product|difference|quotient|ratio)\s+(?:of|between)\s+(.+?)\s+(?:and|to)\s+(.+?)\s*$', s)
    if m:
        kind, a, b = m.groups()
        left, right = _inline_phrase(a), _inline_phrase(b)
        if kind == 'sum':
            return _result(f'{left} + {right}', 'sum', raw)
        if kind == 'product':
            return _result(f'{_wrap_term(left)} \\cdot {_wrap_term(right)}', 'product', raw)
        if kind == 'difference':
            return _result(f'{left} - {_wrap_term(right)}', 'difference', raw)
        return _result(rf'\frac{{{left}}}{{{right}}}', 'quotient' if kind == 'quotient' else 'ratio', raw)

    # --- fractions, quotients and ratios -----------------------------------
    m = re.search(r'\bfraction\s+(?:of\s+)?(.+?)\s+over\s+(.+?)\s*$', s)
    if m:
        return _result(rf'\frac{{{_inline_phrase(m.group(1))}}}{{{_inline_phrase(m.group(2))}}}', 'fraction', raw)
    m = re.search(r'\b(?:the\s+)?quantity\s+(.+?)\s+over\s+(.+?)\s*$', s)
    if m:
        return _result(rf'\frac{{{_inline_phrase(m.group(1))}}}{{{_inline_phrase(m.group(2))}}}', 'fraction', raw)
    m = re.search(r'\b(.+?)\s+all\s+over\s+(.+?)\s*$', s)
    if m:
        return _result(rf'\frac{{{_inline_phrase(m.group(1))}}}{{{_inline_phrase(m.group(2))}}}', 'fraction', raw)
    m = re.search(r'\b(?:the\s+)?ratio\s+of\s+(.+?)\s+to\s+(.+?)\s*$', s)
    if m:
        return _result(rf'\frac{{{_inline_phrase(m.group(1))}}}{{{_inline_phrase(m.group(2))}}}', 'ratio', raw)

    # --- roots -------------------------------------------------------------
    root_kind = r'(square\s+root|cube\s+root|nth\s+root|(?:\d+(?:st|nd|rd|th)|first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)\s+root|sqrt)'
    m = re.search(rf'\b(?:the\s+)?{root_kind}\s+(?:of\s+)?(.+?)\s*$', s)
    if m:
        kind, body = m.groups()
        body_tex = _inline_phrase(body)
        if kind.startswith('square') or kind == 'sqrt':
            latex = rf'\sqrt{{{body_tex}}}'
        elif kind.startswith('cube'):
            latex = rf'\sqrt[3]{{{body_tex}}}'
        elif kind.startswith('nth'):
            latex = rf'\sqrt[n]{{{body_tex}}}'
        else:
            n = _order_value(kind.split()[0])
            latex = rf'\sqrt[{n}]{{{body_tex}}}'
        return _result(latex, 'root', raw)
    m = re.search(r'\b(?:the\s+)?root\s+(\d+)\s+of\s+(.+?)\s*$', s)
    if m:
        return _result(rf'\sqrt[{m.group(1)}]{{{_inline_phrase(m.group(2))}}}', 'root', raw)

    # --- absolute value ----------------------------------------------------
    m = re.search(r'\b(?:the\s+)?(?:absolute\s+value|modulus)\s+(?:of\s+)?(.+?)\s*$', s)
    if m:
        return _result(rf'\left|{_inline_phrase(m.group(1))}\right|', 'absolute', raw)

    # --- logarithms with explicit bases ------------------------------------
    m = re.search(r'\b(?:the\s+)?log(?:arithm)?\s+base\s+(.+?)\s+of\s+(.+?)\s*$', s)
    if m:
        base = _inline_phrase(m.group(1))
        return _result(rf'\log_{{{base}}}\left({_inline_phrase(m.group(2))}\right)', 'logarithm', raw)

    # --- binomial coefficients --------------------------------------------
    m = re.search(r'\b(?:the\s+)?(?:binomial\s+coefficient\s+)?(.+?)\s+choose\s+(.+?)\s*$', s)
    if m:
        return _result(rf'\binom{{{_inline_phrase(m.group(1))}}}{{{_inline_phrase(m.group(2))}}}', 'binomial', raw)

    # --- percentages -------------------------------------------------------
    m = re.search(r'\b(?:what\s+is\s+)?(.+?)\s+percent\s+of\s+(.+?)\s*$', s)
    if m:
        pct = _inline_phrase(m.group(1))
        return _result(rf'\frac{{{pct}}}{{100}} \cdot {_wrap_term(_inline_phrase(m.group(2)))}', 'percent', raw)
    m = re.search(r'^(?:what\s+is\s+)?(.+?)\s*%\s+of\s+(.+?)\s*$', s)
    if m:
        pct = _inline_phrase(m.group(1).strip())
        return _result(rf'\frac{{{pct}}}{{100}} \cdot {_wrap_term(_inline_phrase(m.group(2)))}', 'percent', raw)

    m = re.search(r'\b(?:the\s+)?factorial\s+of\s+(.+?)\s*$', s)
    if m:
        return _result(rf'\left({_inline_phrase(m.group(1))}\right)!', 'factorial', raw)
    m = re.search(r'\b(.+?)\s+factorial\s*$', s)
    if m:
        return _result(rf'\left({_inline_phrase(m.group(1))}\right)!', 'factorial', raw)

    m = re.search(r'\b(?:the\s+)?reciprocal\s+of\s+(.+?)\s*$', s)
    if m:
        return _result(rf'\frac{{1}}{{{_inline_phrase(m.group(1))}}}', 'reciprocal', raw)

    # --- square / cube of a phrase -----------------------------------------
    m = re.search(r'\b(?:the\s+)?(square|cube)\s+of\s+(.+?)\s*$', s)
    if m:
        power = 2 if m.group(1) == 'square' else 3
        return _result(rf'\left({_inline_phrase(m.group(2))}\right)^{power}', 'power', raw)
    m = re.search(r'\b(?:the\s+)?(square|cube)\s+(.+?)\s*$', s)
    if m and not re.match(r'root', s):
        power = 2 if m.group(1) == 'square' else 3
        return _result(rf'\left({_inline_phrase(m.group(2))}\right)^{power}', 'power', raw)

    latex = _inline_phrase(s)
    return _result(latex, 'generic', raw)


def _derivative_result(body: str, var: str, order: int, partial: bool, raw: str, pattern: str) -> Dict[str, Any]:
    body_tex = _inline_phrase(body)
    d = r'\partial' if partial else 'd'
    sep = ' ' if partial else ''
    if order == 1:
        latex = rf'\frac{{{d}}}{{{d}{sep}{var}}}\left({body_tex}\right)'
    else:
        latex = rf'\frac{{{d}^{order}}}{{{d}{sep}{var}^{order}}}\left({body_tex}\right)'
    return _result(latex, pattern, raw, variable=var, order=order, partial=partial)


def _guess_variable(body: str) -> Optional[str]:
    toks = [t for t in re.findall(r'\b[a-z]\b', body.lower())
            if t not in ('a', 'an', 'the', 'of', 'to', 'from', 'and', 'or', 'd', 'e')]
    for pref in ('x', 'y', 'z', 't', 'n', 'k'):
        if pref in toks:
            return pref
    return toks[-1] if toks else None


def _inline_phrase(phrase: str) -> str:
    s = ' ' + phrase.strip().lower() + ' '
    s = re.sub(r'[?!.]+$', ' ', s)
    s = re.sub(r'\b([0-9]+)\s*([a-z])\b', r'\1\2', s)
    s = _words_to_symbols(s)
    # Function arguments may span a coefficient and a variable ("sine of two x").
    s = re.sub(
        r'(\\(?:sin|cos|tan|cot|sec|csc|arcsin|arccos|arctan|sinh|cosh|tanh|ln|log|exp))'
        r'\^\{?(\d+)\}?\s+([A-Za-z0-9]+)',
        lambda m: rf'{m.group(1)}^{{{m.group(2)}}}({m.group(3)})', s)
    s = re.sub(
        r'(\\(?:sin|cos|tan|cot|sec|csc|arcsin|arccos|arctan|sinh|cosh|tanh|ln|log|exp))'
        r'\s+([A-Za-z0-9]+(?:\s+[A-Za-z0-9]+)?)',
        lambda m: rf'{m.group(1)}({m.group(2).strip()})', s)
    s = re.sub(r'(\\(?:sin|cos|tan|cot|sec|csc|arcsin|arccos|arctan|sinh|cosh|tanh|ln|log|exp))\s*\(([^()]*)\)',
               lambda m: rf'{m.group(1)}({m.group(2).strip()})', s)
    s = re.sub(r'\bsqrt\s+([A-Za-z0-9]+)', r'\\sqrt{\1}', s)
    s = re.sub(r'\bcbrt\s+([A-Za-z0-9]+)', r'\\sqrt[3]{\1}', s)
    s = re.sub(r'\babs\s+([A-Za-z0-9]+)', r'\\left|\1\\right|', s)
    s = re.sub(r'\broot\s+([A-Za-z0-9]+)', r'\\sqrt{\1}', s)
    s = s.replace('*', r'\cdot ')
    s = re.sub(r'(?<!\\)%', r'\\%', s)
    s = s.replace('of ', ' ') if '\\frac' in s else s
    s = re.sub(r'\s+', ' ', s).strip()
    s = re.sub(r'\s*([_^])\s*', r'\1', s)
    s = re.sub(r'([_^])\{?([A-Za-z0-9+\-]+)\}?',
               lambda m: m.group(1) + (m.group(2) if len(m.group(2)) == 1 else '{' + m.group(2) + '}'), s)
    s = s.replace('\\\\ ', ' ').strip()
    return s.strip()


GREEK_SPOKEN = {
    'alpha': 'alpha', 'beta': 'beta', 'gamma': 'gamma', 'delta': 'delta', 'epsilon': 'epsilon', 'zeta': 'zeta',
    'eta': 'eta', 'theta': 'theta', 'iota': 'iota', 'kappa': 'kappa', 'lambda': 'lambda', 'mu': 'mu', 'nu': 'nu',
    'xi': 'xi', 'pi': 'pi', 'rho': 'rho', 'sigma': 'sigma', 'tau': 'tau', 'upsilon': 'upsilon', 'phi': 'phi',
    'chi': 'chi', 'psi': 'psi', 'omega': 'omega', 'Gamma': 'capital gamma', 'Delta': 'capital delta',
    'Theta': 'capital theta', 'Lambda': 'capital lambda', 'Xi': 'capital xi', 'Pi': 'capital pi',
    'Sigma': 'capital sigma', 'Phi': 'capital phi', 'Psi': 'capital psi', 'Omega': 'capital omega',
}
OP_SPOKEN = {
    '=': 'equals', '<': 'is less than', '>': 'is greater than', '<=': 'is less than or equal to',
    '>=': 'is greater than or equal to', '!=': 'is not equal to', 'approx': 'is approximately equal to',
    'equiv': 'is identically equal to', 'sim': 'is similar to', 'in': 'is an element of', 'notin': 'is not an element of',
    'to': 'approaches', 'implies': 'implies', 'iff': 'if and only if', 'propto': 'is proportional to',
    'pm': 'plus or minus', 'mp': 'minus or plus', 'times': 'times', 'cdot': 'times', 'div': 'divided by',
    'le': 'is less than or equal to', 'ge': 'is greater than or equal to', 'ne': 'is not equal to',
    'leq': 'is less than or equal to', 'geq': 'is greater than or equal to', 'neq': 'is not equal to',
    'cup': 'union', 'cap': 'intersection', 'subset': 'is a subset of', 'subseteq': 'is a subset of or equal to',
    'infty': 'infinity', 'partial': 'partial', 'nabla': 'del',
}
ACCENT_SPOKEN = {'hat': 'hat', 'bar': 'bar', 'vec': 'vector', 'dot': 'dot', 'ddot': 'double dot', 'tilde': 'tilde'}
FUNC_SPOKEN = {'sin': 'sine', 'cos': 'cosine', 'tan': 'tangent', 'cot': 'cotangent', 'sec': 'secant', 'csc': 'cosecant',
               'arcsin': 'arcsine', 'arccos': 'arccosine', 'arctan': 'arctangent', 'sinh': 'hyperbolic sine',
               'cosh': 'hyperbolic cosine', 'tanh': 'hyperbolic tangent', 'ln': 'natural log', 'log': 'log',
               'exp': 'exponential', 'det': 'determinant', 'lim': 'limit'}


def _sym_name(name: str) -> str:
    if name in GREEK_SPOKEN: return GREEK_SPOKEN[name]
    if name == 'e': return 'e'
    if name in ('infty', 'infinity'): return 'infinity'
    return name


def _describe(node: Any) -> str:
    if node is None: return ''
    if isinstance(node, str): return node
    t = node.get('type')
    if t == 'num': return str(node.get('value', ''))
    if t == 'sym': return _sym_name(str(node.get('name', 'x')))
    if t == 'op': return FUNC_SPOKEN.get(str(node.get('name', '')), str(node.get('name', '')))
    if t == 'text': return str(node.get('text', ''))
    if t in ('empty', 'space'): return ''
    if t == 'add': return ' plus '.join(_describe(a) for a in node.get('args', []))
    if t == 'minus': return ' minus '.join(_describe(a) for a in node.get('args', []))
    if t == 'neg': return f'negative {_describe(node.get("arg"))}'
    if t == 'mul':
        raw_args = [a for a in node.get('args', []) if a.get('type') != 'space']
        if raw_args:
            first = raw_args[0]
            fname = None
            if first.get('type') == 'op':
                fname = FUNC_SPOKEN.get(str(first.get('name')), str(first.get('name')))
            elif first.get('type') == 'power' and first.get('base', {}).get('type') == 'op':
                bn = FUNC_SPOKEN.get(str(first.get('base', {}).get('name')), str(first.get('base', {}).get('name')))
                exp_txt = _describe(first.get('exp'))
                fname = f'{bn} squared' if exp_txt == '2' else (f'{bn} cubed' if exp_txt == '3' else f'{bn} to the power of {exp_txt}')
            if fname and len(raw_args) > 1:
                rest = ' '.join(_describe(a) for a in raw_args[1:] if _describe(a))
                return f'{fname} of {rest}'
        args = [_describe(a) for a in raw_args]
        out = ''
        for i, tx in enumerate(args):
            if not tx: continue
            if i == 0 or not out: out = tx
            elif re.match(r'^[A-Za-z]$', tx) and re.match(r'^[A-Za-z0-9]$', out[-1:] or ''): out += tx
            elif re.match(r'^\d+$', tx) and re.match(r'^[A-Za-z]$', out[-1:] or ''): out += ' times ' + tx
            elif re.match(r'^[A-Za-z]', tx) and re.match(r'^\d+$', tx): out += ' ' + tx
            elif tx.startswith('('): out += ' ' + tx
            else: out += ' times ' + tx
        return out.strip() or '1'
    if t == 'binop':
        op = OP_SPOKEN.get(node.get('op', ''), node.get('op', ''))
        return f'{_describe(node.get("left"))} {op} {_describe(node.get("right"))}'
    if t == 'frac':
        kind = node.get('kind', 'frac'); num, den = _describe(node.get('num')), _describe(node.get('den'))
        if kind in ('binom', 'dbinom', 'tbinom'): return f'{num} choose {den}'
        return f'the fraction {num} over {den}'
    if t == 'power':
        base_node = node.get('base', {})
        base, exp = _describe(base_node), _describe(node.get('exp'))
        if exp == '2': return f'{base} squared'
        if exp == '3': return f'{base} cubed'
        return f'{base} to the power of {exp}'
    if t == 'subscript': return f'{_describe(node.get("base"))} sub {_describe(node.get("sub"))}'
    if t == 'subsup': return f'{_describe(node.get("base"))} sub {_describe(node.get("sub"))} and superscript {_describe(node.get("sup"))}'
    if t == 'prescript': return f'prescript {_describe(node.get("pre_sup"))} {_describe(node.get("pre_sub"))} before {_describe(node.get("base"))}'
    if t == 'prime':
        marks = int(node.get('marks', 1) or 1)
        return _describe(node.get('base')) + ' prime' + (' prime' * (marks - 1) if marks > 1 else '')
    if t == 'factorial': return f'{_describe(node.get("base"))} factorial'
    if t == 'sqrt':
        idx = node.get('index')
        return f'the {_describe(idx)}th root of {_describe(node.get("arg"))}' if idx else f'the square root of {_describe(node.get("arg"))}'
    if t == 'delim':
        op, cl, body = node.get('open', ''), node.get('close', ''), _describe(node.get('body'))
        if op == '|' and cl == '|': return f'the absolute value of {body}'
        if op == '{' and cl == '': return f'cases: {body}'
        return f'open {op} {body} close {cl}'
    if t == 'matrix':
        rows = node.get('rows', [])
        row_txt = '; '.join(' , '.join(_describe(c) for c in row) for row in rows)
        return f'a {len(rows)} by {len(rows[0]) if rows else 0} matrix with rows {row_txt}'
    if t == 'bigop':
        name = node.get('name', 'sum')
        word = {'sum': 'the sum', 'prod': 'the product', 'int': 'the integral', 'iint': 'the double integral',
                'iiint': 'the triple integral', 'oint': 'the contour integral', 'bigcup': 'the union',
                'bigcap': 'the intersection'}.get(name, f'the {name}')
        lower, upper = node.get('lower'), node.get('upper')
        body = _describe(node.get('body'))
        if name in ('int', 'iint', 'iiint', 'oint'):
            pre = word
            if lower is not None and upper is not None: pre += f' from {_describe(lower)} to {_describe(upper)}'
            elif lower is not None: pre += f' from {_describe(lower)}'
            body = re.sub(r'\s*d\s*x\s*$', '', body).strip()
            return f'{pre} of {body} with respect to x' if body else pre
        pre = word
        if lower is not None: pre += f' from {_describe(lower)}'
        if upper is not None: pre += f' to {_describe(upper)}'
        return f'{pre} of {body}' if body else pre
    if t == 'accent':
        name = node.get('name', 'hat')
        return f'{_describe(node.get("base"))} with a {ACCENT_SPOKEN.get(name, name)}'
    if t == 'over':
        name = node.get('name', 'overset')
        if name == 'overset': return f'{_describe(node.get("base"))} with {_describe(node.get("label"))} above'
        if name == 'underset': return f'{_describe(node.get("base"))} with {_describe(node.get("label"))} below'
        return f'{_describe(node.get("base"))} with {name} {_describe(node.get("label"))}'
    if t == 'style':
        style = node.get('style'); body = _describe(node.get('body'))
        if style == 'boxed': return f'{body} inside a box'
        if style in ('cancel', 'bcancel', 'xcancel'): return f'{body} struck through'
        return body
    if t == 'rel':
        ops, args = node.get('ops', []), node.get('args', [])
        parts = []
        for i, a in enumerate(args):
            parts.append(_describe(a))
            if i < len(ops): parts.append(OP_SPOKEN.get(ops[i], ops[i]))
        return ' '.join(parts)
    if t == 'list': return ', '.join(_describe(a) for a in node.get('args', []))
    if t == 'chem': return f'chemical expression {node.get("raw", "")}'
    if t == 'unknown': return f'unknown command {node.get("command", "")}'
    if t == 'error': return f'unrecognized input {node.get("raw", "")}'
    return str(node)


def latex_to_natural_language(latex: str, ast: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    try:
        parsed = ast or parse_latex_ast(str(latex or ''))
        text = re.sub(r'\s+', ' ', _describe(parsed)).strip()
        text = text.replace(' ,', ',').replace(' .', '.')
        if text:
            if not re.match(r'^[A-Za-z]\s', text + ' '):
                text = text[0].upper() + text[1:]
            else:
                text = 'The equation ' + text
            if not text.endswith(('.', '?', '!')): text += '.'
        return {'ok': True, 'natural_language': text, 'description': text, 'spoken': text, 'latex': latex}
    except Exception as exc:
        return {'ok': False, 'error': f'Could not describe equation: {exc}', 'natural_language': '', 'description': ''}


__all__ = ['natural_language_to_latex', 'latex_to_natural_language']
