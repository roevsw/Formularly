"""Calculator session state for Formularly (Python parity module).

Mirrors ``app/js/core/calculator_session.js``: history tape, variables,
user-defined functions, memory register, addressable answers, settings,
undo/redo and JSON persistence. Every piece of state is JSON-safe and the
serialized form is byte-for-byte compatible with the JavaScript module
(same keys, ordering and identifiers).

The module is dependency-free and never evaluates expressions itself:
pass an ``evaluate(expression, hooks)`` callable to ``run_statement`` or
use the lower-level methods from the calculator controller / service.
"""
from __future__ import annotations

import json
import math
import re
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

SESSION_VERSION = 1

HISTORY_KINDS = (
    'calculation', 'assignment', 'function', 'equation', 'conversion', 'chemistry', 'other',
)

RESERVED_CONSTANTS = (
    'pi', 'π', 'e', 'tau', 'τ', 'phi', 'φ', 'i', 'inf', '∞', 'nan', 'NaN',
    'Ans', 'ans', 'M', 'MR', 'MC',
)

RESERVED_FUNCTIONS = (
    'sin', 'cos', 'tan', 'cot', 'sec', 'csc',
    'arcsin', 'arccos', 'arctan', 'arccot', 'arcsec', 'arccsc',
    'asin', 'acos', 'atan', 'acot', 'asec', 'acsc',
    'sinh', 'cosh', 'tanh', 'coth', 'sech', 'csch',
    'arsinh', 'arcosh', 'artanh', 'asinh', 'acosh', 'atanh',
    'exp', 'ln', 'log', 'lg', 'log10', 'log2', 'logb',
    'sqrt', 'cbrt', 'root', 'nthroot', 'abs', 'sign', 'sgn', 'floor', 'ceil',
    'round', 'trunc', 'frac', 'mod', 'rem', 'gcd', 'lcm', 'factorial', 'fact',
    'nCr', 'nPr', 'binom', 'perm', 'comb', 'min', 'max', 'sum', 'prod',
    'mean', 'median', 'mode', 'stdev', 'stdevp', 'stddev', 'variance', 'var', 'varp',
    'random', 'rand', 'randint', 'Re', 'Im', 'arg', 'conj', 'cis', 'polar', 'rect',
    'deg', 'rad', 'grad', 'det', 'inv', 'transpose', 'rank', 'trace', 'norm',
    'dot', 'cross', 'solve', 'diff', 'integrate', 'limit', 'series', 'simplify',
    'expand', 'factor', 'subst', 'if', 'and', 'or', 'not', 'xor', 'nand', 'nor',
)

RESERVED_NAMES = tuple(dict.fromkeys(RESERVED_CONSTANTS + RESERVED_FUNCTIONS))

_RESERVED_LOWER = {name.lower() for name in RESERVED_NAMES}
_ANSWER_TOKEN_RE = re.compile(r'^(?:ans|prevans)\d*$')

GREEK = 'αβγδεζηθικλμνξοπρστυφχψωΑΒΓΔΕΖΗΘΙΚΛΜΝΞΟΠΡΣΤΥΦΧΨΩ'
_IDENT_SOURCE = '[A-Za-z' + GREEK + '][A-Za-z0-9_' + GREEK + ']*'
IDENT_RE = re.compile('^' + _IDENT_SOURCE + '$')
FUNCTION_LEFT_RE = re.compile('^([A-Za-z' + GREEK + '][A-Za-z0-9_' + GREEK + ']*)\\s*\\(([\\s\\S]*)\\)$')
SETTING_KEY_RE = re.compile(r'^[A-Za-z0-9_.-]{1,64}$')
_GREEK_SET = set(GREEK)

_DECIMAL_RE = re.compile(r'^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$')
_FRACTION_RE = re.compile(r'^([+-]?)(\d+)\s*/\s*(\d+)$')


class SessionError(Exception):
    """Error raised by session operations, with a stable machine code."""

    def __init__(self, code: str, message: str, details: Any = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details


# ---------------------------------------------------------------------------
# Names and JSON-safe values
# ---------------------------------------------------------------------------

def is_setting_key(key: Any) -> bool:
    if not isinstance(key, str) or SETTING_KEY_RE.fullmatch(key) is None:
        return False
    return key not in ('__proto__', 'prototype', 'constructor')


def is_reserved_name(name: Any) -> bool:
    if not isinstance(name, str) or not name:
        return False
    lower = name.lower()
    if lower in _RESERVED_LOWER:
        return True
    return bool(_ANSWER_TOKEN_RE.match(lower))


def is_valid_identifier(name: Any) -> bool:
    if not isinstance(name, str):
        return False
    if len(name) == 0 or len(name) > 32:
        return False
    return bool(IDENT_RE.fullmatch(name))


def is_valid_variable_name(name: Any) -> bool:
    return is_valid_identifier(name) and not is_reserved_name(name)


def is_valid_function_name(name: Any) -> bool:
    return is_valid_identifier(name) and not is_reserved_name(name)


def _is_ascii_letter(ch: str) -> bool:
    return ('a' <= ch <= 'z') or ('A' <= ch <= 'Z')


def _is_ascii_digit(ch: str) -> bool:
    return '0' <= ch <= '9'


def _is_ident_start(ch: str) -> bool:
    return _is_ascii_letter(ch) or ch in _GREEK_SET


def _is_ident_part(ch: str) -> bool:
    return _is_ascii_letter(ch) or _is_ascii_digit(ch) or ch == '_' or ch in _GREEK_SET


def clone_json(value: Any, path: str = 'value', _seen: Optional[set] = None) -> Any:
    """Deep-copy a JSON-compatible value, rejecting anything JSON would change."""
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return int(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise SessionError('invalid_value', f'{path} must be a finite number')
        if value.is_integer():
            return int(value)
        return float(value)
    if isinstance(value, str):
        return value
    if _seen is None:
        _seen = set()
    if isinstance(value, (list, tuple)):
        if id(value) in _seen:
            raise SessionError('invalid_value', f'{path} contains a circular reference')
        _seen.add(id(value))
        try:
            return [clone_json(item, f'{path}[{i}]', _seen) for i, item in enumerate(value)]
        finally:
            _seen.discard(id(value))
    if isinstance(value, dict):
        if id(value) in _seen:
            raise SessionError('invalid_value', f'{path} contains a circular reference')
        _seen.add(id(value))
        try:
            out: Dict[str, Any] = {}
            for key, item in value.items():
                if not isinstance(key, str):
                    raise SessionError('invalid_value', f'{path} keys must be strings')
                out[key] = clone_json(item, f'{path}.{key}', _seen)
            return out
        finally:
            _seen.discard(id(value))
    raise SessionError('invalid_value', f'{path} is not JSON-serialisable ({type(value).__name__})')


def _clone_entry(entry: Any) -> Any:
    return None if entry is None else clone_json(entry)


# ---------------------------------------------------------------------------
# Exact decimal and fraction helpers (used by the memory register)
# ---------------------------------------------------------------------------

def _pow10(n: int) -> int:
    return 10 ** n


def parse_numeric(value: Any) -> Dict[str, Any]:
    """Parse a number or numeric string into an exact rational."""
    if isinstance(value, bool):
        raise SessionError('not_numeric', 'Value must be a number or numeric string')
    if isinstance(value, int):
        value = str(value)
    elif isinstance(value, float):
        if not math.isfinite(value):
            raise SessionError('not_numeric', 'Value must be a finite number')
        value = str(value)
    if not isinstance(value, str):
        raise SessionError('not_numeric', 'Value must be a number or numeric string')
    s = value.strip().replace('\u2212', '-')
    if not s:
        raise SessionError('not_numeric', 'Value must not be empty')
    fm = _FRACTION_RE.fullmatch(s)
    if fm:
        sign = -1 if fm.group(1) == '-' else 1
        num = sign * int(fm.group(2))
        den = int(fm.group(3))
        if den == 0:
            raise SessionError('not_numeric', 'Division by zero in numeric value')
        g = math.gcd(abs(num), den) or 1
        return {'num': num // g, 'den': den // g, 'is_fraction': True}
    if not _DECIMAL_RE.fullmatch(s):
        raise SessionError('not_numeric', f"Not a numeric value: '{value}'")
    sign = 1
    body = s
    if body[0] in '+-':
        if body[0] == '-':
            sign = -1
        body = body[1:]
    exp = 0
    e_idx = body.find('e')
    if e_idx < 0:
        e_idx = body.find('E')
    if e_idx >= 0:
        exp = int(body[e_idx + 1:])
        body = body[:e_idx]
    dot = body.find('.')
    digits = body
    frac_len = 0
    if dot >= 0:
        frac_len = len(body) - dot - 1
        digits = body[:dot] + body[dot + 1:]
    num = sign * int(digits or '0')
    scale = exp - frac_len
    den = 1
    if scale >= 0:
        num *= _pow10(scale)
    else:
        den = _pow10(-scale)
    g = math.gcd(abs(num), den) or 1
    return {'num': num // g, 'den': den // g, 'is_fraction': False}


def _terminating_decimal_length(den: int) -> Optional[int]:
    d = den
    twos = 0
    fives = 0
    while d % 2 == 0:
        d //= 2
        twos += 1
    while d % 5 == 0:
        d //= 5
        fives += 1
    if d != 1:
        return None
    return max(twos, fives)


def format_rational(num: int, den: int, prefer_fraction: bool = False) -> str:
    """Format an exact rational, preferring a reduced fraction or terminating decimal."""
    if den == 0:
        raise SessionError('not_numeric', 'Division by zero in numeric value')
    if den < 0:
        num = -num
        den = -den
    g = math.gcd(abs(num), den) or 1
    num //= g
    den //= g
    if num == 0:
        return '0'
    if prefer_fraction:
        return str(num) if den == 1 else f'{num}/{den}'
    places = _terminating_decimal_length(den)
    if places is None:
        return str(num) if den == 1 else f'{num}/{den}'
    negative = num < 0
    abs_num = -num if negative else num
    scaled = abs_num * _pow10(places)
    quotient = scaled // den
    digits = str(quotient)
    if places == 0:
        out = digits
    else:
        if len(digits) <= places:
            digits = digits.rjust(places + 1, '0')
        int_part = digits[:len(digits) - places]
        frac_part = digits[len(digits) - places:].rstrip('0')
        out = f'{int_part}.{frac_part}' if frac_part else int_part
    return f'-{out}' if negative else out


def normalize_numeric(value: Any) -> str:
    parsed = parse_numeric(value)
    return format_rational(parsed['num'], parsed['den'], parsed['is_fraction'])


def add_numeric(a: Any, b: Any) -> str:
    x = parse_numeric(a)
    y = parse_numeric(b)
    num = x['num'] * y['den'] + y['num'] * x['den']
    den = x['den'] * y['den']
    return format_rational(num, den, x['is_fraction'] or y['is_fraction'])


def subtract_numeric(a: Any, b: Any) -> str:
    x = parse_numeric(a)
    y = parse_numeric(b)
    num = x['num'] * y['den'] - y['num'] * x['den']
    den = x['den'] * y['den']
    return format_rational(num, den, x['is_fraction'] or y['is_fraction'])


# ---------------------------------------------------------------------------
# Statement parsing and identifier scanning
# ---------------------------------------------------------------------------

def _parse_error(code: str, message: str, position: int = 0) -> Dict[str, Any]:
    return {'kind': 'error', 'code': code, 'message': message, 'position': position}


def _scan_top_level_equals(s: str) -> List[Dict[str, Any]]:
    found: List[Dict[str, Any]] = []
    parens = brackets = braces = 0
    i = 0
    n = len(s)
    while i < n:
        ch = s[i]
        if ch == '\\':
            i += 2
            continue
        if ch == '(':
            parens += 1
        elif ch == ')':
            parens = max(0, parens - 1)
        elif ch == '[':
            brackets += 1
        elif ch == ']':
            brackets = max(0, brackets - 1)
        elif ch == '{':
            braces += 1
        elif ch == '}':
            braces = max(0, braces - 1)
        if parens or brackets or braces:
            i += 1
            continue
        if ch == ':' and i + 1 < n and s[i + 1] == '=':
            found.append({'start': i, 'end': i + 2, 'op': ':='})
            i += 2
            continue
        if ch == '=':
            prev = s[i - 1] if i > 0 else ''
            nxt = s[i + 1] if i + 1 < n else ''
            if prev in ('<', '>', '!', '='):
                i += 1
                continue
            if nxt == '=':
                found.append({'start': i, 'end': i + 2, 'op': '=='})
                i += 2
                continue
            if nxt == '>':
                i += 1
                continue
            found.append({'start': i, 'end': i + 1, 'op': '='})
        i += 1
    return found


def parse_statement(text: Any) -> Dict[str, Any]:
    """Classify a calculator input line (see the JavaScript module for details)."""
    if not isinstance(text, str):
        return _parse_error('invalid_input', 'Statement must be a string', 0)
    original = text.strip()
    if not original:
        return _parse_error('empty_statement', 'Enter an expression', 0)
    normalized = original.replace('＝', '=').replace('≔', ':=')
    seps = _scan_top_level_equals(normalized)
    if not seps:
        return {'kind': 'expression', 'expression': original, 'source': original}
    if len(seps) > 1:
        return _parse_error('multiple_equals', 'Only one top-level equals sign is allowed', seps[1]['start'])
    sep = seps[0]
    raw_left = normalized[:sep['start']]
    raw_right = normalized[sep['end']:]
    left = raw_left.strip()
    right = raw_right.strip()
    left_start = len(raw_left) - len(raw_left.lstrip())
    if not left:
        return _parse_error('missing_left_side', 'Missing expression before the equals sign', sep['start'])
    if not right:
        return _parse_error('missing_right_side', 'Missing expression after the equals sign', len(normalized))

    if sep['op'] == '==':
        return {
            'kind': 'equation',
            'left': normalized[:sep['start']].strip(),
            'right': normalized[sep['end']:].strip(),
            'source': original,
        }
    if sep['op'] in ('=', ':='):
        fn_match = FUNCTION_LEFT_RE.fullmatch(left)
        if fn_match:
            name = fn_match.group(1)
            param_text = fn_match.group(2)
            if is_reserved_name(name):
                return _parse_error('reserved_name', f"'{name}' is a reserved name and cannot be defined", left_start)
            if not param_text.strip():
                return _parse_error('invalid_parameters', 'A function definition needs at least one parameter', left_start)
            params: List[str] = []
            seen = set()
            for piece in param_text.split(','):
                param = piece.strip()
                if not param:
                    return _parse_error('invalid_parameters', 'Empty parameter in function definition', left_start)
                if not is_valid_identifier(param):
                    at = normalized.find(param, left_start)
                    return _parse_error('invalid_parameters', f"'{param}' is not a valid parameter name", at if at >= 0 else left_start)
                if is_reserved_name(param):
                    at = normalized.find(param, left_start)
                    return _parse_error('invalid_parameters', f"'{param}' is a reserved name and cannot be a parameter", at if at >= 0 else left_start)
                if param in seen:
                    at = normalized.find(param, left_start)
                    return _parse_error('invalid_parameters', f"Duplicate parameter '{param}'", at if at >= 0 else left_start)
                if param == name:
                    return _parse_error('invalid_parameters', f"Parameter '{param}' cannot have the function's own name", left_start)
                seen.add(param)
                params.append(param)
            return {'kind': 'function', 'name': name, 'params': params, 'expression': right, 'source': original}
        if IDENT_RE.fullmatch(left):
            if is_reserved_name(left):
                return _parse_error('reserved_name', f"'{left}' is a reserved name and cannot be assigned", left_start)
            return {'kind': 'assignment', 'name': left, 'expression': right, 'source': original}
        if sep['op'] == ':=':
            return _parse_error('invalid_assignment', 'The left side of := must be a variable or function definition', left_start)
        return {
            'kind': 'equation',
            'left': normalized[:sep['start']].strip(),
            'right': normalized[sep['end']:].strip(),
            'source': original,
        }
    return _parse_error('invalid_operator', f"Unsupported assignment operator '{sep['op']}'", sep['start'])


def extract_identifiers(text: Any) -> Dict[str, List[str]]:
    """Scan an expression for identifier names and function calls."""
    if not isinstance(text, str) or not text:
        return {'identifiers': [], 'calls': []}
    identifiers: List[str] = []
    calls: List[str] = []
    seen = set()
    call_seen = set()
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == '\\':
            i += 1
            if i < n and _is_ascii_letter(text[i]):
                while i < n and _is_ascii_letter(text[i]):
                    i += 1
            continue
        if _is_ident_start(ch):
            if ch in 'eE' and i > 0 and _is_ascii_digit(text[i - 1]):
                nxt = text[i + 1] if i + 1 < n else ''
                if _is_ascii_digit(nxt) or (nxt in ('+', '-') and i + 2 < n and _is_ascii_digit(text[i + 2])):
                    i += 1
                    continue
            j = i + 1
            while j < n and _is_ident_part(text[j]):
                j += 1
            name = text[i:j]
            if name not in seen:
                seen.add(name)
                identifiers.append(name)
            k = j
            while k < n and text[k].isspace():
                k += 1
            if k < n and text[k] == '(' and name not in call_seen:
                call_seen.add(name)
                calls.append(name)
            i = j
            continue
        i += 1
    return {'identifiers': identifiers, 'calls': calls}

# ---------------------------------------------------------------------------
# Session state, serialisation and validation
# ---------------------------------------------------------------------------

def empty_session_state() -> Dict[str, Any]:
    return {
        'version': SESSION_VERSION,
        'nextSeq': 1,
        'history': [],
        'answers': [],
        'variables': {},
        'functions': {},
        'memory': {'value': '0', 'updatedAt': None},
        'settings': {},
    }


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_finite_number(value: Any) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(float(value)))


def _warning(code: str, message: str, **extra: Any) -> Dict[str, Any]:
    out: Dict[str, Any] = {'code': code, 'message': message}
    out.update(extra)
    return out


def _canonical_state(state: Dict[str, Any]) -> Dict[str, Any]:
    history = []
    for e in state['history']:
        history.append({
            'id': e['id'],
            'seq': e['seq'],
            'input': e['input'],
            'result': e['result'],
            'decimal': e['decimal'] if e.get('decimal') is not None else None,
            'exact': e.get('exact') is True,
            'kind': e['kind'],
            'time': e['time'],
            'tags': list(e['tags']),
            'meta': clone_json(e.get('meta') if e.get('meta') is not None else {}),
        })
    answers = []
    for a in state['answers']:
        answers.append({
            'value': a['value'],
            'decimal': a['decimal'] if a.get('decimal') is not None else None,
            'exact': a.get('exact') is True,
            'entryId': a['entryId'],
            'seq': a['seq'],
            'time': a['time'],
        })
    variables: Dict[str, Any] = {}
    for name in sorted(state['variables'].keys()):
        v = state['variables'][name]
        variables[name] = {
            'value': clone_json(v['value']),
            'updatedAt': v.get('updatedAt'),
            'source': v.get('source'),
        }
    functions: Dict[str, Any] = {}
    for name in sorted(state['functions'].keys()):
        f = state['functions'][name]
        functions[name] = {
            'params': list(f['params']),
            'body': f['body'],
            'updatedAt': f.get('updatedAt'),
            'source': f.get('source'),
        }
    settings: Dict[str, Any] = {}
    for key in sorted(state['settings'].keys()):
        settings[key] = clone_json(state['settings'][key])
    return {
        'version': SESSION_VERSION,
        'nextSeq': state['nextSeq'],
        'history': history,
        'answers': answers,
        'variables': variables,
        'functions': functions,
        'memory': {
            'value': state['memory']['value'],
            'updatedAt': state['memory'].get('updatedAt'),
        },
        'settings': settings,
    }


def _find_cycle_from(functions: Dict[str, Any], start: str) -> Optional[List[str]]:
    names = set(functions.keys())
    stack: List[str] = []
    on_stack = set()
    visited = set()

    def dfs(node: str) -> Optional[List[str]]:
        stack.append(node)
        on_stack.add(node)
        fn = functions[node]
        params = set(fn['params'])
        for ident in extract_identifiers(fn['body'])['identifiers']:
            if ident not in names or ident in params:
                continue
            if ident in on_stack:
                return stack[stack.index(ident):] + [ident]
            if ident not in visited:
                visited.add(ident)
                cycle = dfs(ident)
                if cycle:
                    return cycle
        stack.pop()
        on_stack.discard(node)
        return None

    visited.add(start)
    return dfs(start)


def _cyclic_function_names(functions: Dict[str, Any]) -> List[str]:
    bad = []
    for name in functions.keys():
        if _find_cycle_from(functions, name):
            bad.append(name)
    return bad


def _normalize_history_entry(raw: Any, ctx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    raw_input = raw.get('input')
    if not isinstance(raw_input, str) or not raw_input.strip():
        return None
    result = raw.get('result')
    if isinstance(result, bool):
        result = 'true' if result else 'false'
    elif _is_int(result):
        result = str(result)
    elif isinstance(result, float) and math.isfinite(result):
        result = str(int(result)) if result.is_integer() else str(result)
    if not isinstance(result, str):
        return None
    kind = raw.get('kind')
    if not isinstance(kind, str) or kind not in HISTORY_KINDS:
        raw_kind = raw.get('kind')
        kind_text = 'missing' if raw_kind is None else str(raw_kind)
        kind = 'other'
        ctx['warnings'].append(_warning('unknown_history_kind', f"History entry kind '{kind_text}' was replaced by 'other'"))
    decimal = raw.get('decimal')
    if isinstance(decimal, bool):
        decimal = None
    elif _is_int(decimal):
        decimal = str(decimal)
    elif isinstance(decimal, float) and math.isfinite(decimal):
        decimal = str(int(decimal)) if decimal.is_integer() else str(decimal)
    if not isinstance(decimal, str):
        decimal = None
    exact = raw.get('exact') is True
    time_value = raw.get('time')
    if not _is_finite_number(time_value):
        time_value = 0
    tags: List[str] = []
    if 'tags' in raw:
        raw_tags = raw.get('tags')
        if isinstance(raw_tags, list):
            tags = [t for t in raw_tags if isinstance(t, str)]
            if len(tags) != len(raw_tags):
                ctx['warnings'].append(_warning('invalid_tags', 'Non-string history tags were dropped'))
        else:
            ctx['warnings'].append(_warning('invalid_tags', 'History tags must be an array of strings'))
    meta: Dict[str, Any] = {}
    if 'meta' in raw:
        try:
            meta_value = clone_json(raw.get('meta'))
            if not isinstance(meta_value, dict):
                raise SessionError('invalid_value', 'meta must be an object')
            meta = meta_value
        except SessionError:
            meta = {}
            ctx['warnings'].append(_warning('invalid_meta', 'History entry metadata was not JSON-serialisable and was dropped'))
    seq = raw.get('seq')
    if not _is_int(seq) or seq < 1 or seq in ctx['seqs']:
        seq = ctx['nextSeq']
        ctx['warnings'].append(_warning('repair_seq', f'History entry sequence number was repaired to {seq}'))
    if seq >= ctx['nextSeq']:
        ctx['nextSeq'] = seq + 1
    ctx['seqs'].add(seq)
    entry_id = raw.get('id')
    if not isinstance(entry_id, str) or not entry_id or entry_id in ctx['ids']:
        entry_id = f'h{seq}'
        ctx['warnings'].append(_warning('repair_id', f"History entry id was repaired to '{entry_id}'"))
    ctx['ids'].add(entry_id)
    return {
        'id': entry_id,
        'seq': seq,
        'input': raw_input.strip(),
        'result': result,
        'decimal': decimal,
        'exact': exact,
        'kind': kind,
        'time': time_value,
        'tags': tags,
        'meta': meta,
    }


def _normalize_answer_entry(raw: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    value = raw.get('value')
    if isinstance(value, bool):
        value = 'true' if value else 'false'
    elif _is_int(value):
        value = str(value)
    elif isinstance(value, float) and math.isfinite(value):
        value = str(int(value)) if value.is_integer() else str(value)
    if not isinstance(value, str) or value == '':
        return None
    decimal = raw.get('decimal')
    if isinstance(decimal, bool):
        decimal = None
    elif _is_int(decimal):
        decimal = str(decimal)
    elif isinstance(decimal, float) and math.isfinite(decimal):
        decimal = str(int(decimal)) if decimal.is_integer() else str(decimal)
    if not isinstance(decimal, str):
        decimal = None
    entry_id = raw.get('entryId')
    if not isinstance(entry_id, str):
        entry_id = ''
    seq = raw.get('seq')
    if not _is_int(seq) or seq < 0:
        seq = 0
    time_value = raw.get('time')
    if not _is_finite_number(time_value):
        time_value = 0
    return {
        'value': value,
        'decimal': decimal,
        'exact': raw.get('exact') is True,
        'entryId': entry_id,
        'seq': seq,
        'time': time_value,
    }


def normalize_session_state(raw: Any, *, history_limit: int = 500, answer_limit: int = 20,
                            max_params: int = 8) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """Validate and repair a serialized session object; returns ``(state, warnings)``."""
    if not _is_int(history_limit) or history_limit <= 0:
        history_limit = 500
    if not _is_int(answer_limit) or answer_limit <= 0:
        answer_limit = 20
    if not _is_int(max_params) or max_params <= 0:
        max_params = 8
    warnings: List[Dict[str, Any]] = []
    if not isinstance(raw, dict):
        raise SessionError('invalid_session', 'Session state must be a JSON object')
    version = raw.get('version', 1)
    if not _is_int(version) or version < 1:
        raise SessionError('invalid_session', f"Unsupported session version: {raw.get('version')}")
    if version > SESSION_VERSION:
        raise SessionError('unsupported_version', f'Session version {version} is newer than supported version {SESSION_VERSION}')

    state = empty_session_state()
    next_seq = raw.get('nextSeq') if _is_int(raw.get('nextSeq')) and raw.get('nextSeq') >= 1 else 1
    ctx: Dict[str, Any] = {'nextSeq': next_seq, 'seqs': set(), 'ids': set(), 'warnings': warnings}

    if 'history' in raw and not isinstance(raw.get('history'), list):
        warnings.append(_warning('invalid_history', 'History was not an array and was discarded'))
    if isinstance(raw.get('history'), list):
        for item in raw['history']:
            entry = _normalize_history_entry(item, ctx)
            if entry:
                state['history'].append(entry)
            else:
                warnings.append(_warning('invalid_history_entry', 'An invalid history entry was dropped'))
    if len(state['history']) > history_limit:
        drop = len(state['history']) - history_limit
        state['history'] = state['history'][drop:]
        warnings.append(_warning('history_trimmed', f'{drop} old history entries exceeded the history limit'))
    state['nextSeq'] = max(ctx['nextSeq'], next_seq)

    if not isinstance(raw.get('answers'), list):
        derived = [e for e in state['history'] if e['kind'] != 'function'][-answer_limit:][::-1]
        state['answers'] = [{
            'value': e['result'],
            'decimal': e['decimal'],
            'exact': e['exact'],
            'entryId': e['id'],
            'seq': e['seq'],
            'time': e['time'],
        } for e in derived]
        if 'answers' in raw:
            warnings.append(_warning('answers_rebuilt', 'Answers were rebuilt from the history tape'))
    else:
        for item in raw['answers']:
            ans = _normalize_answer_entry(item)
            if ans:
                state['answers'].append(ans)
            else:
                warnings.append(_warning('invalid_answer', 'An invalid answer entry was dropped'))
        if len(state['answers']) > answer_limit:
            state['answers'] = state['answers'][:answer_limit]
            warnings.append(_warning('answers_trimmed', 'Answers exceeded the answer limit'))

    variables: Dict[str, Any] = {}
    if 'variables' in raw and not isinstance(raw.get('variables'), dict):
        warnings.append(_warning('invalid_variables', 'Variables were not an object and were discarded'))
    if isinstance(raw.get('variables'), dict):
        for name in raw['variables'].keys():
            if not is_valid_variable_name(name):
                warnings.append(_warning('invalid_variable_name', f"Variable name '{name}' is not allowed and was dropped"))
                continue
            raw_entry = raw['variables'][name]
            if isinstance(raw_entry, dict) and 'value' in raw_entry and 'updatedAt' in raw_entry:
                try:
                    updated = raw_entry.get('updatedAt')
                    if not _is_finite_number(updated):
                        updated = None
                    source = raw_entry.get('source') if isinstance(raw_entry.get('source'), str) else None
                    entry = {'value': clone_json(raw_entry.get('value')), 'updatedAt': updated, 'source': source}
                except SessionError:
                    warnings.append(_warning('invalid_variable', f"Variable '{name}' has an invalid value and was dropped"))
                    continue
            else:
                try:
                    entry = {'value': clone_json(raw_entry), 'updatedAt': None, 'source': None}
                    warnings.append(_warning('bare_variable_value', f"Variable '{name}' had a bare value and was wrapped"))
                except SessionError:
                    warnings.append(_warning('invalid_variable', f"Variable '{name}' has an invalid value and was dropped"))
                    continue
            variables[name] = entry

    functions: Dict[str, Any] = {}
    if 'functions' in raw and not isinstance(raw.get('functions'), dict):
        warnings.append(_warning('invalid_functions', 'Functions were not an object and were discarded'))
    if isinstance(raw.get('functions'), dict):
        for name in raw['functions'].keys():
            if not is_valid_function_name(name):
                warnings.append(_warning('invalid_function_name', f"Function name '{name}' is not allowed and was dropped"))
                continue
            if name in variables:
                warnings.append(_warning('name_conflict', f"'{name}' is both a variable and a function; the variable was dropped"))
                del variables[name]
            raw_entry = raw['functions'][name]
            if (not isinstance(raw_entry, dict) or not isinstance(raw_entry.get('params'), list)
                    or not isinstance(raw_entry.get('body'), str) or not raw_entry.get('body', '').strip()):
                warnings.append(_warning('invalid_function', f"Function '{name}' is malformed and was dropped"))
                continue
            params = raw_entry['params']
            if len(params) < 1 or len(params) > max_params:
                warnings.append(_warning('invalid_function', f"Function '{name}' has an invalid number of parameters and was dropped"))
                continue
            seen = set()
            valid = True
            for p in params:
                if (not isinstance(p, str) or not is_valid_identifier(p) or is_reserved_name(p)
                        or p in seen or p == name):
                    valid = False
                    break
                seen.add(p)
            if not valid:
                warnings.append(_warning('invalid_function', f"Function '{name}' has invalid parameters and was dropped"))
                continue
            updated = raw_entry.get('updatedAt')
            if not _is_finite_number(updated):
                updated = None
            source = raw_entry.get('source') if isinstance(raw_entry.get('source'), str) else None
            functions[name] = {
                'params': list(params),
                'body': raw_entry['body'].strip(),
                'updatedAt': updated,
                'source': source,
            }
    for name in _cyclic_function_names(functions):
        del functions[name]
        warnings.append(_warning('recursive_function', f"Function '{name}' is recursive and was dropped"))
    state['variables'] = variables
    state['functions'] = functions

    memory_value = '0'
    memory_updated_at = None
    if 'memory' in raw:
        raw_mem = raw['memory']
        candidate: Any = raw_mem
        if isinstance(raw_mem, dict):
            candidate = raw_mem.get('value')
            updated = raw_mem.get('updatedAt')
            if _is_finite_number(updated):
                memory_updated_at = updated
        try:
            memory_value = normalize_numeric('0' if candidate is None else candidate)
        except SessionError:
            memory_value = '0'
            warnings.append(_warning('invalid_memory', 'Memory value was not numeric and was reset to 0'))
    state['memory'] = {'value': memory_value, 'updatedAt': memory_updated_at}

    if 'settings' in raw and not isinstance(raw.get('settings'), dict):
        warnings.append(_warning('invalid_settings', 'Settings were not an object and were discarded'))
    if isinstance(raw.get('settings'), dict):
        for key in raw['settings'].keys():
            if not is_setting_key(key):
                warnings.append(_warning('invalid_setting', f"Setting key '{key}' is not allowed and was dropped"))
                continue
            try:
                state['settings'][key] = clone_json(raw['settings'][key])
            except SessionError:
                warnings.append(_warning('invalid_setting', f"Setting '{key}' is not JSON-serialisable and was dropped"))
    return _canonical_state(state), warnings


def serialize_session(session_or_state: Any) -> str:
    """Serialise a session state (or SessionStore) to compact, key-sorted JSON."""
    state = session_or_state
    if hasattr(state, 'to_json') and callable(getattr(state, 'to_json')):
        state = state.to_json()
    normalized, _warnings = normalize_session_state(state)
    return json.dumps(_canonical_state(normalized), ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def deserialize_session(data: Any) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """Parse JSON (or accept a dict) into a validated session state."""
    raw = data
    if isinstance(data, (bytes, bytearray)):
        data = data.decode('utf-8')
    if isinstance(data, str):
        try:
            raw = json.loads(data)
        except Exception as exc:  # noqa: BLE001 - parser details differ between platforms
            raise SessionError('invalid_json', 'Session data is not valid JSON') from exc
    return normalize_session_state(raw)

# ---------------------------------------------------------------------------
# Evaluation result normalisation
# ---------------------------------------------------------------------------

def _js_string(value: Any) -> str:
    if isinstance(value, bool):
        return 'true' if value else 'false'
    if value is None:
        return 'null'
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return str(value)
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    except Exception:  # noqa: BLE001
        return str(value)


def _session_error_payload(err: Exception) -> Dict[str, Any]:
    if isinstance(err, SessionError):
        out: Dict[str, Any] = {'code': err.code, 'message': err.message}
        if err.details is not None:
            out['details'] = err.details
        return out
    return {'code': 'evaluation_failed', 'message': str(err)}


def normalize_evaluation_result(raw: Any) -> Dict[str, Any]:
    """Normalise an evaluator return value (see the JavaScript module)."""
    if isinstance(raw, dict):
        if raw.get('ok') is False:
            err = raw.get('error')
            if isinstance(err, str):
                err = {'code': 'evaluation_failed', 'message': err}
            if not isinstance(err, dict):
                err = {'code': 'evaluation_failed', 'message': 'Evaluation failed'}
            code = err.get('code')
            if not isinstance(code, str) or not code:
                code = 'evaluation_failed'
            message = err.get('message')
            if not isinstance(message, str) or not message:
                message = 'Evaluation failed'
            out: Dict[str, Any] = {'code': code, 'message': message}
            position = err.get('position')
            if _is_finite_number(position):
                out['position'] = position
            if 'details' in err and err.get('details') is not None:
                try:
                    out['details'] = clone_json(err['details'])
                except SessionError:
                    pass
            return {'ok': False, 'error': out}
        if raw.get('ok') is True:
            if 'value' in raw:
                value = raw.get('value')
            elif 'display' in raw:
                value = raw.get('display')
            else:
                value = None
            if 'display' in raw and raw.get('display') is not None:
                display = _js_string(raw.get('display'))
            elif isinstance(value, (str, int, float, bool)) or value is None:
                display = '' if value is None else _js_string(value)
            else:
                try:
                    display = json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
                except Exception:  # noqa: BLE001
                    display = str(value)
            meta: Dict[str, Any] = {}
            if 'meta' in raw and raw.get('meta') is not None:
                if not isinstance(raw.get('meta'), dict):
                    raise SessionError('invalid_value', 'Evaluation meta must be an object')
                meta = clone_json(raw.get('meta'))
            decimal = raw.get('decimal')
            return {
                'ok': True,
                'value': value,
                'display': display,
                'decimal': _js_string(decimal) if decimal is not None else None,
                'exact': raw.get('exact') is True,
                'meta': meta,
            }
    if raw is None:
        return {'ok': False, 'error': {'code': 'evaluation_failed', 'message': 'Evaluator returned no result'}}
    if isinstance(raw, bool):
        return {'ok': True, 'value': raw, 'display': 'true' if raw else 'false', 'decimal': None, 'exact': False, 'meta': {}}
    if isinstance(raw, (int, float)):
        if isinstance(raw, float) and not math.isfinite(raw):
            return {'ok': False, 'error': {'code': 'evaluation_failed', 'message': 'Evaluator returned a non-finite number'}}
        return {'ok': True, 'value': raw, 'display': _js_string(raw), 'decimal': None, 'exact': False, 'meta': {}}
    if isinstance(raw, str):
        return {'ok': True, 'value': raw, 'display': raw, 'decimal': None, 'exact': False, 'meta': {}}
    try:
        display = json.dumps(raw, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    except Exception:  # noqa: BLE001
        display = str(raw)
    return {'ok': True, 'value': raw, 'display': display, 'decimal': None, 'exact': False, 'meta': {}}


def _storage_get(storage: Any, key: str) -> Any:
    if hasattr(storage, 'get_item'):
        return storage.get_item(key)
    if hasattr(storage, 'getItem'):
        return storage.getItem(key)
    if isinstance(storage, dict):
        return storage.get(key)
    raise SessionError('storage_unavailable', 'Storage must provide get_item and set_item')


def _storage_set(storage: Any, key: str, value: str) -> None:
    if hasattr(storage, 'set_item'):
        storage.set_item(key, value)
    elif hasattr(storage, 'setItem'):
        storage.setItem(key, value)
    elif isinstance(storage, dict):
        storage[key] = value
    else:
        raise SessionError('storage_unavailable', 'Storage must provide set_item')


def _storage_remove(storage: Any, key: str) -> bool:
    if hasattr(storage, 'remove_item'):
        storage.remove_item(key)
        return True
    if hasattr(storage, 'removeItem'):
        storage.removeItem(key)
        return True
    if isinstance(storage, dict):
        storage.pop(key, None)
        return True
    if hasattr(storage, 'set_item') or hasattr(storage, 'setItem') or isinstance(storage, dict):
        _storage_set(storage, key, '')
        return True
    return False


class MemoryStorage:
    """Dict-backed storage adapter with get_item/set_item/remove_item."""

    def __init__(self, initial: Optional[Dict[str, str]] = None):
        self._data: Dict[str, str] = {str(k): str(v) for k, v in (initial or {}).items()}

    def get_item(self, key: str) -> Optional[str]:
        return self._data.get(key)

    def set_item(self, key: str, value: str) -> None:
        self._data[key] = str(value)

    def remove_item(self, key: str) -> None:
        self._data.pop(key, None)

    def clear(self) -> None:
        self._data.clear()

    def keys(self) -> List[str]:
        return list(self._data.keys())

    # JavaScript-style aliases
    def getItem(self, key: str) -> Optional[str]:
        return self.get_item(key)

    def setItem(self, key: str, value: str) -> None:
        self.set_item(key, value)

    def removeItem(self, key: str) -> None:
        self.remove_item(key)


# ---------------------------------------------------------------------------
# SessionStore
# ---------------------------------------------------------------------------

class SessionStore:
    """Mutable calculator session with undo/redo and optional autosave."""

    def __init__(self, *, history_limit: int = 500, answer_limit: int = 20,
                 undo_limit: int = 100, max_function_depth: int = 32, max_params: int = 8,
                 now: Optional[Callable[[], int]] = None, arithmetic: Any = None,
                 state: Any = None, serialized: Optional[str] = None,
                 storage: Any = None, storage_key: str = 'formularly.calculator.session',
                 restore: bool = False):
        self.history_limit = self._positive_int(history_limit, 500, 'history_limit', 1)
        self.answer_limit = self._positive_int(answer_limit, 20, 'answer_limit', 1)
        self.undo_limit = self._positive_int(undo_limit, 100, 'undo_limit', 0)
        self.max_function_depth = self._positive_int(max_function_depth, 32, 'max_function_depth', 1)
        self.max_params = self._positive_int(max_params, 8, 'max_params', 1)
        self._now = now if callable(now) else (lambda: int(time.time() * 1000))
        self._arithmetic = arithmetic
        if arithmetic is not None:
            if not callable(self._arith_fn('add')) or not callable(self._arith_fn('sub')):
                raise SessionError('invalid_options', 'arithmetic must provide add(a, b) and sub(a, b) functions')
        self._storage: Any = None
        self.storage_key = storage_key if isinstance(storage_key, str) and storage_key else 'formularly.calculator.session'
        self._undo_stack: List[Dict[str, Any]] = []
        self._redo_stack: List[Dict[str, Any]] = []
        self._tx_depth = 0
        self._listeners: List[Callable[[Dict[str, Any]], None]] = []
        self.last_save_report: Optional[Dict[str, Any]] = None
        self.last_load_report: Optional[Dict[str, Any]] = None

        if serialized is not None:
            parsed, _warnings = deserialize_session(serialized)
            self._state = parsed
        elif state is not None:
            parsed, _warnings = normalize_session_state(
                state, history_limit=self.history_limit, answer_limit=self.answer_limit,
                max_params=self.max_params)
            self._state = parsed
        else:
            self._state = empty_session_state()
        if storage is not None:
            has_get = hasattr(storage, 'get_item') or hasattr(storage, 'getItem') or isinstance(storage, dict)
            has_set = hasattr(storage, 'set_item') or hasattr(storage, 'setItem') or isinstance(storage, dict)
            if not (has_get and has_set):
                raise SessionError('storage_unavailable', 'Storage must provide get_item and set_item')
            self._storage = storage
            if restore is True:
                self.load_from_storage()

    @staticmethod
    def _positive_int(value: Any, fallback: int, name: str, minimum: int = 1) -> int:
        if value is None:
            return fallback
        if not _is_int(value) or value < minimum:
            raise SessionError('invalid_options', f'{name} must be an integer >= {minimum}')
        return value

    def _arith_fn(self, name: str) -> Any:
        arith = self._arithmetic
        if arith is None:
            return None
        if isinstance(arith, dict):
            return arith.get(name)
        return getattr(arith, name, None)

    # -- snapshots ------------------------------------------------------------

    def get_state(self) -> Dict[str, Any]:
        return _canonical_state(self._state)

    def to_json(self) -> Dict[str, Any]:
        return self.get_state()

    def serialize(self) -> str:
        return json.dumps(self.get_state(), ensure_ascii=False, separators=(',', ':'), allow_nan=False)

    def _snapshot(self) -> Dict[str, Any]:
        return _canonical_state(self._state)

    def _push_undo(self, label: str, snapshot: Dict[str, Any]) -> None:
        if self.undo_limit <= 0:
            return
        self._undo_stack.append({'label': label, 'state': snapshot})
        if len(self._undo_stack) > self.undo_limit:
            del self._undo_stack[:len(self._undo_stack) - self.undo_limit]
        self._redo_stack = []

    def _after_change(self, change_type: str, label: str) -> None:
        self._autosave()
        self._notify(change_type, label)

    def _autosave(self) -> None:
        if self._storage is not None:
            self.save_to_storage()

    def _notify(self, change_type: str, label: str) -> None:
        event = {'type': change_type, 'label': label, 'session': self, 'save': self.last_save_report}
        for listener in list(self._listeners):
            try:
                listener(event)
            except Exception:  # noqa: BLE001 - listeners must not break state changes
                pass

    def _mutate(self, label: str, fn: Callable[[], Any]) -> Any:
        if self._tx_depth > 0:
            return fn()
        before = self._snapshot()
        try:
            result = fn()
        except Exception:
            self._state = before
            raise
        self._push_undo(label, before)
        self._after_change('change', label)
        return result

    def transaction(self, label: str, fn: Callable[[], Any]) -> Any:
        """Run ``fn`` as one undoable step; nested transactions join the outer one."""
        if not callable(fn):
            raise SessionError('invalid_options', 'transaction requires a function')
        if self._tx_depth > 0:
            self._tx_depth += 1
            try:
                return fn()
            finally:
                self._tx_depth -= 1
        before = self._snapshot()
        self._tx_depth = 1
        try:
            result = fn()
        except Exception:
            self._tx_depth = 0
            self._state = before
            raise
        self._tx_depth = 0
        after = self._snapshot()
        if json.dumps(before, ensure_ascii=False, separators=(',', ':'), sort_keys=False) != \
                json.dumps(after, ensure_ascii=False, separators=(',', ':'), sort_keys=False):
            self._push_undo(label, before)
            self._after_change('change', label)
        return result

    # -- undo / redo ----------------------------------------------------------

    def can_undo(self) -> bool:
        return len(self._undo_stack) > 0

    def can_redo(self) -> bool:
        return len(self._redo_stack) > 0

    def undo_label(self) -> Optional[str]:
        return self._undo_stack[-1]['label'] if self._undo_stack else None

    def redo_label(self) -> Optional[str]:
        return self._redo_stack[-1]['label'] if self._redo_stack else None

    def undo(self) -> Dict[str, Any]:
        if not self._undo_stack:
            return {'ok': False, 'label': None}
        entry = self._undo_stack.pop()
        self._redo_stack.append({'label': entry['label'], 'state': self._snapshot()})
        self._state = entry['state']
        self._after_change('undo', entry['label'])
        return {'ok': True, 'label': entry['label']}

    def redo(self) -> Dict[str, Any]:
        if not self._redo_stack:
            return {'ok': False, 'label': None}
        entry = self._redo_stack.pop()
        if self.undo_limit > 0:
            self._undo_stack.append({'label': entry['label'], 'state': self._snapshot()})
            if len(self._undo_stack) > self.undo_limit:
                del self._undo_stack[:len(self._undo_stack) - self.undo_limit]
        self._state = entry['state']
        self._after_change('redo', entry['label'])
        return {'ok': True, 'label': entry['label']}

    def clear_undo_history(self) -> None:
        self._undo_stack = []
        self._redo_stack = []

    # -- history tape ---------------------------------------------------------

    def add_history(self, entry: Any, options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        opts = options or {}
        if not isinstance(entry, dict):
            raise SessionError('invalid_history_entry', 'History entry must be an object')
        raw_input = entry.get('input')
        input_text = raw_input.strip() if isinstance(raw_input, str) else ''
        if not input_text:
            raise SessionError('invalid_history_entry', 'History input must be a non-empty string')
        result = entry.get('result')
        if isinstance(result, bool):
            result = 'true' if result else 'false'
        elif _is_int(result):
            result = str(result)
        elif isinstance(result, float) and math.isfinite(result):
            result = str(int(result)) if result.is_integer() else str(result)
        if not isinstance(result, str):
            raise SessionError('invalid_history_entry', 'History result must be a string or number')
        decimal = entry.get('decimal')
        if isinstance(decimal, bool):
            raise SessionError('invalid_history_entry', 'History decimal must be a string or null')
        if isinstance(decimal, int):
            decimal = str(decimal)
        elif isinstance(decimal, float) and math.isfinite(decimal):
            decimal = str(int(decimal)) if decimal.is_integer() else str(decimal)
        if decimal is not None and not isinstance(decimal, str):
            raise SessionError('invalid_history_entry', 'History decimal must be a string or null')
        kind = entry.get('kind', 'calculation')
        if not isinstance(kind, str) or kind not in HISTORY_KINDS:
            raise SessionError('invalid_history_entry', f"Unknown history kind '{kind}'")
        exact = entry.get('exact') is True
        tags: List[str] = []
        if 'tags' in entry and entry.get('tags') is not None:
            raw_tags = entry.get('tags')
            if not isinstance(raw_tags, list) or any(not isinstance(t, str) for t in raw_tags):
                raise SessionError('invalid_history_entry', 'History tags must be an array of strings')
            tags = list(raw_tags)
        meta: Dict[str, Any] = {}
        if 'meta' in entry and entry.get('meta') is not None:
            if not isinstance(entry.get('meta'), dict):
                raise SessionError('invalid_history_entry', 'History meta must be an object')
            meta = clone_json(entry.get('meta'))
        if 'time' in entry and entry.get('time') is not None:
            time_value = entry.get('time')
        elif opts.get('time') is not None:
            time_value = opts.get('time')
        else:
            time_value = self._now()
        if not _is_finite_number(time_value):
            raise SessionError('invalid_history_entry', 'History time must be a finite number')
        if 'record_ans' in opts:
            record_ans = opts.get('record_ans') is True
        else:
            record_ans = kind != 'function'

        def apply() -> Dict[str, Any]:
            seq = self._state['nextSeq']
            self._state['nextSeq'] = seq + 1
            entry_id = f'h{seq}'
            item = {
                'id': entry_id,
                'seq': seq,
                'input': input_text,
                'result': result,
                'decimal': decimal,
                'exact': exact,
                'kind': kind,
                'time': time_value,
                'tags': tags,
                'meta': meta,
            }
            self._state['history'].append(item)
            if len(self._state['history']) > self.history_limit:
                del self._state['history'][:len(self._state['history']) - self.history_limit]
            if record_ans:
                self._state['answers'].insert(0, {
                    'value': result,
                    'decimal': decimal,
                    'exact': exact,
                    'entryId': entry_id,
                    'seq': seq,
                    'time': time_value,
                })
                del self._state['answers'][self.answer_limit:]
            return clone_json(item)

        return self._mutate('history:add', apply)

    def get_history(self, options: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        opts = options or {}
        entries = list(self._state['history'])
        kind = opts.get('kind')
        if kind:
            entries = [e for e in entries if e['kind'] == kind]
        if opts.get('order', 'desc') != 'asc':
            entries.reverse()
        limit = opts.get('limit')
        if _is_int(limit) and limit >= 0:
            entries = entries[:limit]
        return [clone_json(e) for e in entries]

    def get_history_entry(self, entry_id: Any) -> Optional[Dict[str, Any]]:
        for entry in self._state['history']:
            if entry['id'] == entry_id:
                return clone_json(entry)
        return None

    def search_history(self, query: Any, options: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        opts = options or {}
        q = ('' if query is None else str(query)).strip().lower()
        limit = opts.get('limit')
        if _is_int(limit) and limit <= 0:
            return []
        out: List[Dict[str, Any]] = []
        for entry in reversed(self._state['history']):
            if opts.get('kind') and entry['kind'] != opts.get('kind'):
                continue
            if q:
                haystack = '\n'.join([
                    entry['input'],
                    entry['result'],
                    entry['decimal'] or '',
                    entry['kind'],
                    *entry['tags'],
                    json.dumps(entry.get('meta') or {}, ensure_ascii=False, separators=(',', ':')),
                ]).lower()
                if q not in haystack:
                    continue
            out.append(clone_json(entry))
            limit = opts.get('limit')
            if _is_int(limit) and limit >= 0 and len(out) >= limit:
                break
        if opts.get('order', 'desc') == 'asc':
            out.reverse()
        return out

    def reuse_history(self, entry_id: Any, part: str = 'input') -> Any:
        entry = self.get_history_entry(entry_id)
        if entry is None:
            raise SessionError('history_not_found', f"No history entry with id '{entry_id}'")
        if part not in ('input', 'result', 'decimal', 'equation'):
            raise SessionError('invalid_history_part', f"Unknown history part '{part}'")
        if part == 'input':
            return entry['input']
        if part == 'result':
            return entry['result']
        if part == 'decimal':
            return entry['decimal']
        if entry['kind'] == 'equation':
            return f"{entry['input']} -> {entry['result']}"
        if entry['kind'] in ('function', 'assignment'):
            return entry['input']
        return f"{entry['input']} = {entry['result']}"

    def delete_history(self, entry_id: Any) -> bool:
        for index, entry in enumerate(self._state['history']):
            if entry['id'] == entry_id:
                def apply() -> None:
                    self._state['history'].pop(index)
                self._mutate('history:delete', apply)
                return True
        return False

    def clear_history(self, keep_answers: bool = False) -> int:
        count = len(self._state['history'])
        has_answers = len(self._state['answers']) > 0
        if count == 0 and (keep_answers or not has_answers):
            return 0

        def apply() -> None:
            self._state['history'] = []
            if not keep_answers:
                self._state['answers'] = []
        self._mutate('history:clear', apply)
        return count

    # -- answers --------------------------------------------------------------

    def get_ans(self, index: int = 1) -> Optional[str]:
        if not _is_int(index) or index < 1:
            return None
        if index > len(self._state['answers']):
            return None
        return self._state['answers'][index - 1]['value']

    def get_answer(self, index: int = 1) -> Optional[Dict[str, Any]]:
        if not _is_int(index) or index < 1:
            return None
        if index > len(self._state['answers']):
            return None
        return clone_json(self._state['answers'][index - 1])

    def get_answers(self) -> List[Dict[str, Any]]:
        return [clone_json(a) for a in self._state['answers']]

    def resolve_answer_token(self, token: Any) -> Optional[str]:
        if not isinstance(token, str):
            return None
        t = token.strip()
        m = re.match(r'^ans\((\d+)\)$', t, re.IGNORECASE)
        if m:
            return self.get_ans(int(m.group(1)))
        if re.match(r'^ans$', t, re.IGNORECASE):
            return self.get_ans(1)
        m = re.match(r'^ans(\d+)$', t, re.IGNORECASE)
        if m:
            return self.get_ans(int(m.group(1)))
        m = re.match(r'^prevans\((\d+)\)$', t, re.IGNORECASE)
        if m:
            return self.get_ans(int(m.group(1)) + 1)
        if re.match(r'^prevans$', t, re.IGNORECASE):
            return self.get_ans(2)
        return None

    # -- variables ------------------------------------------------------------

    def _assert_variable_name(self, name: Any) -> None:
        if not isinstance(name, str) or not is_valid_variable_name(name):
            if isinstance(name, str) and is_reserved_name(name):
                raise SessionError('reserved_name', f"'{name}' is a reserved name and cannot be used as a variable")
            raise SessionError('invalid_variable_name', f"'{name}' is not a valid variable name")

    def set_variable(self, name: str, value: Any, opts: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        opts = opts or {}
        self._assert_variable_name(name)
        if name in self._state['functions']:
            raise SessionError('name_conflict', f"'{name}' is already defined as a function")
        cloned = clone_json(value)
        if 'time' in opts and opts.get('time') is not None:
            time_value = opts.get('time')
        else:
            time_value = self._now()
        if not _is_finite_number(time_value):
            raise SessionError('invalid_value', 'Variable timestamp must be a finite number')
        source = opts.get('source') if isinstance(opts.get('source'), str) else None

        def apply() -> Dict[str, Any]:
            self._state['variables'][name] = {'value': cloned, 'updatedAt': time_value, 'source': source}
            return {'name': name, 'value': clone_json(cloned), 'updatedAt': time_value, 'source': source}
        return self._mutate('variable:set', apply)

    def get_variable(self, name: Any) -> Any:
        if not isinstance(name, str) or name not in self._state['variables']:
            return None
        return clone_json(self._state['variables'][name]['value'])

    def has_variable(self, name: Any) -> bool:
        return isinstance(name, str) and name in self._state['variables']

    def get_variable_entry(self, name: Any) -> Optional[Dict[str, Any]]:
        if not isinstance(name, str) or name not in self._state['variables']:
            return None
        entry = self._state['variables'][name]
        return {
            'name': name,
            'value': clone_json(entry['value']),
            'updatedAt': entry.get('updatedAt'),
            'source': entry.get('source'),
        }

    def get_variables(self) -> Dict[str, Any]:
        return {name: clone_json(self._state['variables'][name]['value'])
                for name in sorted(self._state['variables'].keys())}

    def get_variable_entries(self) -> List[Dict[str, Any]]:
        return [self.get_variable_entry(name) for name in sorted(self._state['variables'].keys())]

    def delete_variable(self, name: Any) -> bool:
        if not isinstance(name, str) or name not in self._state['variables']:
            return False

        def apply() -> None:
            del self._state['variables'][name]
        self._mutate('variable:delete', apply)
        return True

    def clear_variables(self) -> int:
        count = len(self._state['variables'])
        if count == 0:
            return 0

        def apply() -> None:
            self._state['variables'] = {}
        self._mutate('variable:clear', apply)
        return count

    # -- user functions -------------------------------------------------------

    def _validate_function_definition(self, name: Any, params: Any, body: Any) -> Dict[str, Any]:
        if not isinstance(name, str) or not is_valid_function_name(name):
            if isinstance(name, str) and is_reserved_name(name):
                raise SessionError('reserved_name', f"'{name}' is a reserved name and cannot be defined")
            raise SessionError('invalid_name', f"'{name}' is not a valid function name")
        if name in self._state['variables']:
            raise SessionError('name_conflict', f"'{name}' is already defined as a variable")
        if not isinstance(params, (list, tuple)):
            raise SessionError('invalid_parameters', 'Function parameters must be an array of names')
        if len(params) < 1 or len(params) > self.max_params:
            raise SessionError('invalid_parameters', f"Function '{name}' needs between 1 and {self.max_params} parameters")
        seen = set()
        clean: List[str] = []
        for p in params:
            if not isinstance(p, str) or not is_valid_identifier(p):
                raise SessionError('invalid_parameters', f"'{p}' is not a valid parameter name")
            if is_reserved_name(p):
                raise SessionError('invalid_parameters', f"'{p}' is a reserved name and cannot be a parameter")
            if p in seen:
                raise SessionError('invalid_parameters', f"Duplicate parameter '{p}'")
            if p == name:
                raise SessionError('invalid_parameters', f"Parameter '{p}' cannot have the function's own name")
            seen.add(p)
            clean.append(p)
        if not isinstance(body, str) or not body.strip():
            raise SessionError('invalid_body', 'Function body must be a non-empty expression')
        return {'name': name, 'params': clean, 'body': body.strip()}

    def define_function(self, name: str, params: Any, body: str,
                        opts: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        opts = opts or {}
        clean = self._validate_function_definition(name, params, body)
        if 'time' in opts and opts.get('time') is not None:
            time_value = opts.get('time')
        else:
            time_value = self._now()
        if not _is_finite_number(time_value):
            raise SessionError('invalid_value', 'Function timestamp must be a finite number')
        if isinstance(opts.get('source'), str):
            source = opts.get('source')
        else:
            source = f"{clean['name']}({', '.join(clean['params'])}) = {clean['body']}"
        candidate = {existing: self._state['functions'][existing] for existing in self._state['functions']}
        candidate[clean['name']] = {'params': clean['params'], 'body': clean['body']}
        cycle = _find_cycle_from(candidate, clean['name'])
        if cycle:
            raise SessionError('recursive_function',
                               f"Function '{clean['name']}' is recursive ({' -> '.join(cycle)})",
                               {'cycle': cycle})
        validate_body = opts.get('validate_body', opts.get('validateBody'))
        if validate_body is not None:
            if not callable(validate_body):
                raise SessionError('invalid_options', 'validateBody must be a function')
            try:
                verdict = validate_body(clean['body'], list(clean['params']))
            except SessionError:
                raise
            except Exception as exc:  # noqa: BLE001
                raise SessionError('invalid_body', str(exc)) from exc
            if verdict is False:
                raise SessionError('invalid_body', 'Function body is not a valid expression')
            if isinstance(verdict, dict) and verdict.get('ok') is False:
                err = verdict.get('error') if isinstance(verdict.get('error'), dict) else {}
                details = {'position': err['position']} if _is_finite_number(err.get('position')) else None
                code = err.get('code') if isinstance(err.get('code'), str) and err.get('code') else 'invalid_body'
                message = err.get('message') if isinstance(err.get('message'), str) and err.get('message') else 'Function body is not a valid expression'
                raise SessionError(code, message, details)

        def apply() -> Dict[str, Any]:
            self._state['functions'][clean['name']] = {
                'params': list(clean['params']),
                'body': clean['body'],
                'updatedAt': time_value,
                'source': source,
            }
            return {
                'name': clean['name'],
                'params': list(clean['params']),
                'body': clean['body'],
                'updatedAt': time_value,
                'source': source,
            }
        return self._mutate('function:define', apply)

    def define_function_from_text(self, text: Any, opts: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        opts = opts or {}
        parsed = parse_statement(text)
        if parsed['kind'] == 'error':
            raise SessionError(parsed['code'], parsed['message'], {'position': parsed['position']})
        if parsed['kind'] != 'function':
            raise SessionError('not_a_function', 'Expected a function definition such as f(x) = x^2 + 1')
        merged = dict(opts)
        merged['source'] = parsed['source']
        return self.define_function(parsed['name'], parsed['params'], parsed['expression'], merged)

    def get_function(self, name: Any) -> Optional[Dict[str, Any]]:
        if not isinstance(name, str) or name not in self._state['functions']:
            return None
        f = self._state['functions'][name]
        return {
            'name': name,
            'params': list(f['params']),
            'body': f['body'],
            'updatedAt': f.get('updatedAt'),
            'source': f.get('source'),
        }

    def has_function(self, name: Any) -> bool:
        return isinstance(name, str) and name in self._state['functions']

    def get_functions(self) -> Dict[str, Any]:
        return {name: self.get_function(name) for name in sorted(self._state['functions'].keys())}

    def get_function_entries(self) -> List[Dict[str, Any]]:
        return [self.get_function(name) for name in sorted(self._state['functions'].keys())]

    def delete_function(self, name: Any) -> bool:
        if not isinstance(name, str) or name not in self._state['functions']:
            return False

        def apply() -> None:
            del self._state['functions'][name]
        self._mutate('function:delete', apply)
        return True

    def clear_functions(self) -> int:
        count = len(self._state['functions'])
        if count == 0:
            return 0

        def apply() -> None:
            self._state['functions'] = {}
        self._mutate('function:clear', apply)
        return count

    def get_function_references(self, name: Any) -> Dict[str, Any]:
        fn = self.get_function(name)
        if fn is None:
            raise SessionError('unknown_function', f"Unknown function '{name}'")
        extracted = extract_identifiers(fn['body'])
        param_set = set(fn['params'])
        local: List[str] = []
        functions: List[str] = []
        builtins: List[str] = []
        variables: List[str] = []
        for ident in extracted['identifiers']:
            if ident in param_set:
                local.append(ident)
            elif self.has_function(ident):
                functions.append(ident)
            elif is_reserved_name(ident):
                builtins.append(ident)
            else:
                variables.append(ident)
        return {
            'name': fn['name'],
            'params': list(fn['params']),
            'identifiers': extracted['identifiers'],
            'calls': extracted['calls'],
            'local': local,
            'functions': functions,
            'builtins': builtins,
            'variables': variables,
        }

    def get_function_order(self) -> List[str]:
        functions = self.get_functions()
        result: List[str] = []
        status: Dict[str, int] = {}

        def visit(name: str) -> None:
            st = status.get(name, 0)
            if st == 2:
                return
            if st == 1:
                raise SessionError('recursive_function', f"Function '{name}' is recursive")
            status[name] = 1
            param_set = set(functions[name]['params'])
            for ident in extract_identifiers(functions[name]['body'])['identifiers']:
                if ident in functions and ident not in param_set:
                    visit(ident)
            status[name] = 2
            result.append(name)

        for name in sorted(functions.keys()):
            visit(name)
        return result

    def call_function(self, name: str, args: Any, evaluate: Callable[[str, Dict[str, Any]], Any],
                      options: Optional[Dict[str, Any]] = None) -> Any:
        opts = options or {}
        if not callable(evaluate):
            raise SessionError('invalid_evaluator', 'callFunction requires an evaluator function')
        fn = self.get_function(name)
        if fn is None:
            raise SessionError('unknown_function', f"Unknown function '{name}'")
        if not isinstance(args, (list, tuple)):
            raise SessionError('invalid_arguments', 'Function arguments must be an array')
        args_list = list(args)
        if len(args_list) != len(fn['params']):
            raise SessionError('arity_mismatch',
                               f"Function '{fn['name']}' expects {len(fn['params'])} argument(s), got {len(args_list)}",
                               {'expected': len(fn['params']), 'got': len(args_list)})
        depth = opts.get('depth', 0)
        if not _is_int(depth) or depth < 0:
            raise SessionError('invalid_options', 'Call depth must be a non-negative integer')
        if depth >= self.max_function_depth:
            raise SessionError('recursion_limit', f'Function call depth exceeded {self.max_function_depth}')
        param_scope = {p: args_list[i] for i, p in enumerate(fn['params'])}
        scope = {
            'name': fn['name'],
            'params': param_scope,
            'variables': self.get_variables(),
            'functions': self.get_functions(),
            'depth': depth,
            'call': lambda nested_name, nested_args: self.call_function(
                nested_name, nested_args, evaluate, {'depth': depth + 1}),
        }
        return evaluate(fn['body'], scope)

    def create_hooks(self, evaluate: Callable[[str, Dict[str, Any]], Any]) -> Dict[str, Callable[..., Any]]:
        if not callable(evaluate):
            raise SessionError('invalid_evaluator', 'createHooks requires an evaluator function')
        return {
            'getVariable': lambda name: self.get_variable(name),
            'hasVariable': lambda name: self.has_variable(name),
            'getVariables': lambda: self.get_variables(),
            'getFunction': lambda name: self.get_function(name),
            'hasFunction': lambda name: self.has_function(name),
            'getFunctions': lambda: self.get_functions(),
            'callFunction': lambda name, args: self.call_function(name, args, evaluate),
            'getAns': lambda index=1: self.get_ans(index),
            'resolveAnswerToken': lambda token: self.resolve_answer_token(token),
            'memoryRecall': lambda: self.memory_recall(),
            'getSetting': lambda key, fallback=None: self.get_setting(key, fallback),
            'getSettings': lambda: self.get_settings(),
        }

    # -- memory register ------------------------------------------------------

    def _normalize_memory_input(self, value: Any) -> str:
        normalize = self._arith_fn('normalize')
        if callable(normalize):
            out = normalize(value)
            if not isinstance(out, (str, int, float)) or isinstance(out, bool):
                raise SessionError('not_numeric', 'Custom arithmetic normalise must return a string or number')
            return _js_string(out)
        return normalize_numeric(value)

    def _memory_combine(self, op: str, value: Any) -> str:
        current = self._state['memory']['value']
        if self._arithmetic is not None:
            fn = self._arith_fn(op)
            out = fn(current, value)
            if not isinstance(out, (str, int, float)) or isinstance(out, bool):
                raise SessionError('not_numeric', 'Custom arithmetic must return a string or number')
            return _js_string(out)
        operand = normalize_numeric(value)
        return add_numeric(current, operand) if op == 'add' else subtract_numeric(current, operand)

    def memory_store(self, value: Any) -> str:
        stored = self._normalize_memory_input(value)
        time_value = self._now()

        def apply() -> str:
            self._state['memory'] = {'value': stored, 'updatedAt': time_value}
            return stored
        return self._mutate('memory:store', apply)

    def memory_add(self, value: Any) -> str:
        def apply() -> str:
            out = self._memory_combine('add', value)
            self._state['memory'] = {'value': out, 'updatedAt': self._now()}
            return out
        return self._mutate('memory:add', apply)

    def memory_sub(self, value: Any) -> str:
        def apply() -> str:
            out = self._memory_combine('sub', value)
            self._state['memory'] = {'value': out, 'updatedAt': self._now()}
            return out
        return self._mutate('memory:sub', apply)

    def memory_recall(self) -> str:
        return self._state['memory']['value']

    def memory_clear(self) -> str:
        def apply() -> str:
            self._state['memory'] = {'value': '0', 'updatedAt': self._now()}
            return '0'
        return self._mutate('memory:clear', apply)

    def get_memory(self) -> Dict[str, Any]:
        return {'value': self._state['memory']['value'], 'updatedAt': self._state['memory'].get('updatedAt')}

    # -- calculator settings --------------------------------------------------

    def set_setting(self, key: Any, value: Any) -> Any:
        if not is_setting_key(key):
            raise SessionError('invalid_setting', f"'{key}' is not a valid setting key")
        cloned = clone_json(value)

        def apply() -> Any:
            self._state['settings'][key] = cloned
            return clone_json(cloned)
        return self._mutate('setting:set', apply)

    def get_setting(self, key: Any, fallback: Any = None) -> Any:
        if not isinstance(key, str) or key not in self._state['settings']:
            return fallback
        return clone_json(self._state['settings'][key])

    def get_settings(self) -> Dict[str, Any]:
        return {key: clone_json(self._state['settings'][key]) for key in sorted(self._state['settings'].keys())}

    def delete_setting(self, key: Any) -> bool:
        if not isinstance(key, str) or key not in self._state['settings']:
            return False

        def apply() -> None:
            del self._state['settings'][key]
        self._mutate('setting:delete', apply)
        return True

    def clear_settings(self) -> int:
        count = len(self._state['settings'])
        if count == 0:
            return 0

        def apply() -> None:
            self._state['settings'] = {}
        self._mutate('setting:clear', apply)
        return count

    # -- statements -----------------------------------------------------------

    def run_statement(self, text: Any, options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        opts = options if isinstance(options, dict) else {}
        parsed = parse_statement(text)
        if parsed['kind'] == 'error':
            return {
                'ok': False,
                'kind': 'error',
                'error': {'code': parsed['code'], 'message': parsed['message'], 'position': parsed['position']},
            }
        evaluate = opts.get('evaluate')
        solve_equation = opts.get('solve_equation', opts.get('solveEquation'))
        time_value = opts.get('time') if opts.get('time') is not None else self._now()
        try:
            if parsed['kind'] == 'function':
                def run_function() -> Dict[str, Any]:
                    fn_opts: Dict[str, Any] = {'source': parsed['source'], 'time': time_value}
                    if opts.get('validate_body', opts.get('validateBody')) is not None:
                        fn_opts['validate_body'] = opts.get('validate_body', opts.get('validateBody'))
                    fn = self.define_function(parsed['name'], parsed['params'], parsed['expression'], fn_opts)
                    display = f"{fn['name']}({', '.join(fn['params'])}) = {fn['body']}"
                    hist = self.add_history({
                        'input': parsed['source'],
                        'result': display,
                        'kind': 'function',
                        'exact': False,
                        'time': time_value,
                        'meta': {'name': fn['name'], 'params': list(fn['params'])},
                    }, {'record_ans': False})
                    return {
                        'ok': True,
                        'kind': 'function',
                        'name': fn['name'],
                        'params': list(fn['params']),
                        'body': fn['body'],
                        'function': fn,
                        'entry': hist,
                    }
                return self.transaction('statement:function', run_function)

            if parsed['kind'] == 'assignment':
                if not callable(evaluate):
                    return {'ok': False, 'kind': 'assignment',
                            'error': {'code': 'no_evaluator', 'message': 'An evaluator is required to evaluate assignments'}}
                try:
                    raw = evaluate(parsed['expression'], self.create_hooks(evaluate))
                except Exception as exc:  # noqa: BLE001
                    return {'ok': False, 'kind': 'assignment', 'error': _session_error_payload(exc)}
                norm = normalize_evaluation_result(raw)
                if not norm['ok']:
                    return {'ok': False, 'kind': 'assignment', 'error': norm['error']}

                def run_assignment() -> Dict[str, Any]:
                    variable = self.set_variable(parsed['name'], norm['value'],
                                                 {'source': parsed['source'], 'time': time_value})
                    meta = dict(norm['meta'])
                    meta['name'] = parsed['name']
                    hist = self.add_history({
                        'input': parsed['source'],
                        'result': norm['display'],
                        'decimal': norm['decimal'],
                        'exact': norm['exact'],
                        'kind': 'assignment',
                        'time': time_value,
                        'meta': meta,
                    })
                    return {
                        'ok': True,
                        'kind': 'assignment',
                        'name': parsed['name'],
                        'value': variable['value'],
                        'display': norm['display'],
                        'decimal': norm['decimal'],
                        'exact': norm['exact'],
                        'entry': hist,
                    }
                return self.transaction('statement:assignment', run_assignment)

            if parsed['kind'] == 'equation':
                if not callable(solve_equation):
                    return {'ok': False, 'kind': 'equation',
                            'error': {'code': 'equation_not_supported', 'message': 'Provide solveEquation to evaluate equations'}}
                try:
                    raw = solve_equation({
                        'left': parsed['left'],
                        'right': parsed['right'],
                        'source': parsed['source'],
                        'hooks': self.create_hooks(evaluate) if callable(evaluate) else None,
                    })
                except Exception as exc:  # noqa: BLE001
                    return {'ok': False, 'kind': 'equation', 'error': _session_error_payload(exc)}
                norm = normalize_evaluation_result(raw)
                if not norm['ok']:
                    return {'ok': False, 'kind': 'equation', 'error': norm['error']}

                def run_equation() -> Dict[str, Any]:
                    meta = dict(norm['meta'])
                    meta['left'] = parsed['left']
                    meta['right'] = parsed['right']
                    hist = self.add_history({
                        'input': parsed['source'],
                        'result': norm['display'],
                        'decimal': norm['decimal'],
                        'exact': norm['exact'],
                        'kind': 'equation',
                        'time': time_value,
                        'meta': meta,
                    })
                    return {
                        'ok': True,
                        'kind': 'equation',
                        'left': parsed['left'],
                        'right': parsed['right'],
                        'result': norm['value'],
                        'display': norm['display'],
                        'decimal': norm['decimal'],
                        'exact': norm['exact'],
                        'entry': hist,
                    }
                return self.transaction('statement:equation', run_equation)

            if not callable(evaluate):
                return {'ok': False, 'kind': 'calculation',
                        'error': {'code': 'no_evaluator', 'message': 'An evaluator is required to evaluate expressions'}}
            try:
                raw = evaluate(parsed['expression'], self.create_hooks(evaluate))
            except Exception as exc:  # noqa: BLE001
                return {'ok': False, 'kind': 'calculation', 'error': _session_error_payload(exc)}
            norm = normalize_evaluation_result(raw)
            if not norm['ok']:
                return {'ok': False, 'kind': 'calculation', 'error': norm['error']}

            def run_calculation() -> Dict[str, Any]:
                hist = self.add_history({
                    'input': parsed['source'],
                    'result': norm['display'],
                    'decimal': norm['decimal'],
                    'exact': norm['exact'],
                    'kind': 'calculation',
                    'time': time_value,
                    'meta': norm['meta'],
                })
                return {
                    'ok': True,
                    'kind': 'calculation',
                    'result': norm['value'],
                    'display': norm['display'],
                    'decimal': norm['decimal'],
                    'exact': norm['exact'],
                    'entry': hist,
                }
            return self.transaction('statement:calculation', run_calculation)
        except Exception as exc:  # noqa: BLE001
            return {'ok': False, 'kind': parsed['kind'], 'error': _session_error_payload(exc)}

    # -- persistence ----------------------------------------------------------

    def subscribe(self, listener: Callable[[Dict[str, Any]], None]) -> Callable[[], None]:
        if not callable(listener):
            raise SessionError('invalid_options', 'Listener must be a function')
        self._listeners.append(listener)

        def unsubscribe() -> None:
            if listener in self._listeners:
                self._listeners.remove(listener)
        return unsubscribe

    def attach_storage(self, storage: Any, key: Optional[str] = None) -> 'SessionStore':
        has_get = hasattr(storage, 'get_item') or hasattr(storage, 'getItem') or isinstance(storage, dict)
        has_set = hasattr(storage, 'set_item') or hasattr(storage, 'setItem') or isinstance(storage, dict)
        if not has_get or not has_set:
            raise SessionError('storage_unavailable', 'Storage must provide get_item and set_item')
        self._storage = storage
        if isinstance(key, str) and key:
            self.storage_key = key
        return self

    def detach_storage(self) -> None:
        self._storage = None

    def save_to_storage(self, storage: Any = None, key: Optional[str] = None) -> Dict[str, Any]:
        store = storage if storage is not None else self._storage
        storage_key = key if isinstance(key, str) and key else self.storage_key
        if store is None or not (hasattr(store, 'set_item') or hasattr(store, 'setItem') or isinstance(store, dict)):
            report = {'ok': False, 'error': {'code': 'storage_unavailable', 'message': 'No storage is attached'}}
            self.last_save_report = report
            return report
        try:
            payload = self.serialize()
        except Exception as exc:  # noqa: BLE001
            report = {'ok': False, 'error': {'code': 'serialize_error', 'message': str(exc)}}
            self.last_save_report = report
            return report
        try:
            _storage_set(store, storage_key, payload)
            report = {'ok': True}
            self.last_save_report = report
            return report
        except Exception as exc:  # noqa: BLE001
            message = str(exc)
            code = 'quota_exceeded' if re.search(r'quota|exceeded|full', message, re.IGNORECASE) else 'storage_error'
            report = {'ok': False, 'error': {'code': code, 'message': message}}
            self.last_save_report = report
            return report

    def load_from_storage(self, storage: Any = None, key: Optional[str] = None) -> Dict[str, Any]:
        store = storage if storage is not None else self._storage
        storage_key = key if isinstance(key, str) and key else self.storage_key
        if store is None or not (hasattr(store, 'get_item') or hasattr(store, 'getItem') or isinstance(store, dict)):
            report = {'ok': False, 'restored': False,
                      'error': {'code': 'storage_unavailable', 'message': 'No storage is attached'}}
            self.last_load_report = report
            return report
        try:
            raw = _storage_get(store, storage_key)
        except Exception as exc:  # noqa: BLE001
            report = {'ok': False, 'restored': False, 'error': {'code': 'storage_error', 'message': str(exc)}}
            self.last_load_report = report
            return report
        if raw is None or raw == '':
            report = {'ok': True, 'restored': False, 'warnings': []}
            self.last_load_report = report
            return report
        try:
            text = raw if isinstance(raw, str) else json.dumps(raw)
            parsed, warnings = deserialize_session(text)
        except Exception as exc:  # noqa: BLE001
            code = exc.code if isinstance(exc, SessionError) and exc.code != 'invalid_json' else 'corrupt_storage'
            report = {'ok': False, 'restored': False, 'error': {'code': code, 'message': str(exc)}}
            self.last_load_report = report
            return report
        self._state = parsed
        self._undo_stack = []
        self._redo_stack = []
        report = {'ok': True, 'restored': True, 'warnings': warnings}
        self.last_load_report = report
        self._notify('load', 'storage')
        return report

    def clear_storage(self, storage: Any = None, key: Optional[str] = None) -> Dict[str, Any]:
        store = storage if storage is not None else self._storage
        storage_key = key if isinstance(key, str) and key else self.storage_key
        if store is None:
            return {'ok': False, 'error': {'code': 'storage_unavailable', 'message': 'No storage is attached'}}
        try:
            if not _storage_remove(store, storage_key):
                return {'ok': False, 'error': {'code': 'storage_unavailable',
                                               'message': 'Storage must provide remove_item or set_item'}}
            return {'ok': True}
        except Exception as exc:  # noqa: BLE001
            return {'ok': False, 'error': {'code': 'storage_error', 'message': str(exc)}}

    def save_to_file(self, path: str) -> Dict[str, Any]:
        try:
            with open(path, 'w', encoding='utf-8', newline='\n') as handle:
                handle.write(self.serialize())
            return {'ok': True}
        except Exception as exc:  # noqa: BLE001
            return {'ok': False, 'error': {'code': 'storage_error', 'message': str(exc)}}

    def load_from_file(self, path: str) -> Dict[str, Any]:
        try:
            with open(path, 'r', encoding='utf-8') as handle:
                text = handle.read()
        except FileNotFoundError:
            report = {'ok': True, 'restored': False, 'warnings': []}
            self.last_load_report = report
            return report
        except Exception as exc:  # noqa: BLE001
            report = {'ok': False, 'restored': False, 'error': {'code': 'storage_error', 'message': str(exc)}}
            self.last_load_report = report
            return report
        try:
            parsed, warnings = deserialize_session(text)
        except Exception as exc:  # noqa: BLE001
            code = exc.code if isinstance(exc, SessionError) and exc.code != 'invalid_json' else 'corrupt_storage'
            report = {'ok': False, 'restored': False, 'error': {'code': code, 'message': str(exc)}}
            self.last_load_report = report
            return report
        self._state = parsed
        self._undo_stack = []
        self._redo_stack = []
        report = {'ok': True, 'restored': True, 'warnings': warnings}
        self.last_load_report = report
        self._notify('load', 'storage')
        return report

    def restore(self, data: Any) -> Dict[str, Any]:
        parsed, warnings = deserialize_session(data)
        self._state = parsed
        self._undo_stack = []
        self._redo_stack = []
        self._after_change('restore', 'session')
        return {'ok': True, 'warnings': warnings}

    def reset(self) -> Dict[str, Any]:
        def apply() -> None:
            self._state = empty_session_state()
        self._mutate('session:reset', apply)
        return self.get_state()


def create_session(**kwargs: Any) -> SessionStore:
    """Convenience factory: ``create_session(...)`` == ``SessionStore(...)``."""
    return SessionStore(**kwargs)
