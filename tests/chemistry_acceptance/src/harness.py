"""ChemCheck comparison helpers shared by the Python conformance suite.

Pure functions only: no application imports, no I/O. Mirrors src/harness.js so
both language suites apply the same tolerances and text normalisation.
"""
from __future__ import annotations

import math
import re
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional

CHAR_MAP = {
    '⁰': '0', '¹': '1', '²': '2', '³': '3', '⁴': '4', '⁵': '5', '⁶': '6', '⁷': '7', '⁸': '8', '⁹': '9',
    '₀': '0', '₁': '1', '₂': '2', '₃': '3', '₄': '4', '₅': '5', '₆': '6', '₇': '7', '₈': '8', '₉': '9',
    '⁺': '+', '⁻': '-', '−': '-', '–': '-', '—': '-',
    '→': '->', '⟶': '->', '⟹': '->', '⇒': '->', '↔': '<->', '⟷': '->',
    '⇌': '<=>', '⇄': '<=>', '←': '<-', '⟵': '<-',
}
_CHAR_RE = re.compile('[' + re.escape(''.join(CHAR_MAP)) + ']')


def canonical_chem_text(value: Any) -> str:
    t = str('' if value is None else value)
    t = re.sub(r'\\ce\s*\{([\s\S]*)\}', r'\1', t)
    t = re.sub(r'\\(?:longrightarrow|rightarrow|to)\b', '->', t)
    t = re.sub(r'\\(?:longleftarrow|leftarrow)\b', '<-', t)
    t = re.sub(r'\\(?:rightleftharpoons|leftrightharpoons)\b', '<=>', t)
    t = re.sub(r'\\cdotp|\\cdot', '·', t)
    t = _CHAR_RE.sub(lambda m: CHAR_MAP[m.group(0)], t)
    t = re.sub(r'[\s{}^_$]', '', t)
    t = re.sub(r'[.⋅*]', '·', t)
    return t


def normalize_type(value: Any) -> str:
    t = str('' if value is None else value).lower().strip()
    t = re.sub(r'\([^)]*\)', ' ', t)
    t = re.sub(r'[_\-]+', ' ', t)
    t = re.sub(r'\s+', ' ', t).strip()
    alias = {
        'neutralization': 'neutralisation',
        'acid base': 'neutralisation',
        'acid base neutralisation': 'neutralisation',
        'acid base neutralization': 'neutralisation',
        'single displacement': 'single replacement',
        'double displacement': 'double replacement',
        'precipitation': 'double replacement',
        'combination': 'synthesis',
        'direct combination': 'synthesis',
        'decomposition reaction': 'decomposition',
        'combustion reaction': 'combustion',
    }
    return alias.get(t, t)


def is_no_reaction(value: Any) -> bool:
    if value is True:
        return True
    if value is None or value is False:
        return False
    if isinstance(value, str):
        return re.search(r'no\s+reaction', value, flags=re.I) is not None
    if isinstance(value, dict):
        if value.get('noReaction') is True or value.get('reaction') is False:
            return True
        for key in ('reaction', 'outcome'):
            v = value.get(key)
            if isinstance(v, str) and re.search(r'no\s+reaction', v, flags=re.I):
                return True
        products = value.get('products')
        if isinstance(products, list) and not products:
            return True
    return False


def to_number(value: Any) -> float:
    if isinstance(value, bool):
        return float('nan')
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        cleaned = re.sub(r'[^0-9eE+\-.]', '', value.replace(',', ''))
        if cleaned in ('', '-', '+'):
            return float('nan')
        try:
            return float(cleaned)
        except ValueError:
            return float('nan')
    if isinstance(value, dict):
        for key in ('value', 'pH', 'V', 'P', 'T', 'n', 'C', 'percent', 'mass', 'E', 'dH', 'dG', 'q', 'K'):
            if key in value:
                return to_number(value[key])
    return float('nan')


def close_to(actual: Any, expected: Any, tolerance: float = 1e-6) -> bool:
    a = to_number(actual)
    e = to_number(expected)
    if not (math.isfinite(a) and math.isfinite(e)):
        return False
    return abs(a - e) <= tolerance + 1e-12 * abs(e)


def round_to(value: float, decimals: int) -> float:
    q = Decimal(1).scaleb(-decimals)
    return float(Decimal(repr(float(value))).quantize(q, rounding=ROUND_HALF_UP))


def _formula_string(value: Any) -> Optional[str]:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        for key in ('formula', 'empiricalFormula', 'molecularFormula', 'hydrateFormula', 'result', 'text'):
            if isinstance(value.get(key), str):
                return value[key]
    return None


def _equation_string(value: Any) -> Optional[str]:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        for key in ('equation', 'balanced', 'balancedEquation', 'result', 'netIonic', 'netIonicEquation'):
            if isinstance(value.get(key), str):
                return value[key]
    return None


def _fail(detail: str) -> Dict[str, Any]:
    return {'pass': False, 'detail': detail}


def _pass(detail: str = '') -> Dict[str, Any]:
    return {'pass': True, 'detail': detail}


def compare_case(defn: Dict[str, Any], actual: Any) -> Dict[str, Any]:
    expect = defn.get('expect', {})
    tol = defn.get('tolerance', 1e-6)
    cap = defn['capability']

    if cap == 'parseFormula':
        if not isinstance(actual, dict):
            return _fail('no parsed formula object')
        elems = actual.get('elements') or {}
        want = expect.get('elements', {})
        got_keys = sorted(k for k, v in elems.items() if v > 0)
        want_keys = sorted(want.keys())
        if got_keys != want_keys:
            return _fail(f'elements {elems} != {want}')
        for k in want_keys:
            if int(elems[k]) != int(want[k]):
                return _fail(f'element {k}: {elems[k]} != {want[k]}')
        if int(actual.get('charge', 0)) != int(expect.get('charge', 0)):
            return _fail(f"charge {actual.get('charge')} != {expect.get('charge')}")
        return _pass()

    if cap == 'balanceEquation':
        eq = _equation_string(actual)
        if not eq:
            return _fail('no equation string in result')
        if canonical_chem_text(eq) != canonical_chem_text(expect['equation']):
            return _fail(f'"{eq}" != "{expect["equation"]}"')
        return _pass()

    if cap == 'molarMass':
        value = actual.get('value') if isinstance(actual, dict) and 'value' in actual else actual
        if not close_to(value, expect['value'], tol):
            return _fail(f'value {value} != {expect["value"]} (±{tol})')
        if expect.get('formatted') is not None:
            formatted = actual.get('formatted') if isinstance(actual, dict) else None
            if not isinstance(formatted, str):
                return _fail('formatted molar mass missing')
            if re.sub(r'\s+', ' ', formatted).strip() != re.sub(r'\s+', ' ', expect['formatted']).strip():
                return _fail(f'formatted "{formatted}" != "{expect["formatted"]}"')
        return _pass()

    if cap == 'percentComposition':
        elems = actual.get('elements') if isinstance(actual, dict) and 'elements' in actual else actual
        if not isinstance(elems, dict):
            return _fail('no percent composition object')
        decimals = expect.get('decimals', 2)
        for el, want in expect['elements'].items():
            if el not in elems:
                return _fail(f'missing element {el}')
            got = round_to(float(elems[el]), decimals)
            if abs(got - want) > 0.5 * 10 ** (-decimals) + 1e-9:
                return _fail(f'{el}: {elems[el]}% rounds to {got}%, expected {want}%')
        return _pass()

    if cap in ('empiricalFormula', 'molecularFormula', 'hydrateFormula'):
        got = _formula_string(actual)
        if not got:
            return _fail('no formula string in result')
        if canonical_chem_text(got) != canonical_chem_text(expect['formula']):
            return _fail(f'"{got}" != "{expect["formula"]}"')
        return _pass()

    if cap == 'predictProducts':
        if expect.get('noReaction'):
            return _pass() if is_no_reaction(actual) else _fail(f'expected no reaction, got {actual!r}')
        if is_no_reaction(actual) and not expect.get('noReaction'):
            return _fail('reported no reaction')
        eq = _equation_string(actual)
        if not eq:
            return _fail('no predicted equation')
        if canonical_chem_text(eq) != canonical_chem_text(expect['equation']):
            return _fail(f'equation "{eq}" != "{expect["equation"]}"')
        if expect.get('type') is not None:
            got_type = actual.get('type') if isinstance(actual, dict) else None
            if got_type is None:
                return _fail(f'reaction type missing (expected {expect["type"]})')
            if normalize_type(got_type) != normalize_type(expect['type']):
                return _fail(f'type "{got_type}" != "{expect["type"]}"')
        return _pass()

    if cap == 'netIonic':
        eq = _equation_string(actual)
        if not eq:
            return _fail('no net ionic equation in result')
        expected = str(expect['equation'])
        has_state = re.search(r'\((?:s|l|g|aq)\)', expected) is not None

        def strip_states(text: str) -> str:
            return re.sub(r'\((?:s|l|g|aq)\)', '', canonical_chem_text(text))

        left = canonical_chem_text(eq) if has_state else strip_states(eq)
        right = canonical_chem_text(expected) if has_state else strip_states(expected)
        if left != right:
            return _fail(f'"{eq}" != "{expected}"')
        return _pass()

    if cap == 'oxidationStates':
        states = actual
        if isinstance(actual, dict) and 'states' in actual:
            states = actual['states']
        if isinstance(actual, list):
            states = {}
            for item in actual:
                if isinstance(item, dict) and item.get('element') is not None and item.get('oxidationState') is not None:
                    states[item['element']] = item['oxidationState']
        if not isinstance(states, dict):
            return _fail('no oxidation state map')
        for el, want in expect['states'].items():
            if el not in states:
                return _fail(f'missing element {el}')
            got = to_number(states[el])
            if not math.isfinite(got) or abs(got - want) > 1e-9:
                return _fail(f'{el}: {states[el]} != {want}')
        return _pass()

    if cap == 'stoichiometry':
        if not isinstance(actual, dict):
            return _fail('no stoichiometry result object')
        if expect.get('limiting') is not None:
            got = actual.get('limiting', actual.get('limitingReagent', actual.get('limitingFormula')))
            if canonical_chem_text(got) != canonical_chem_text(expect['limiting']):
                return _fail(f'limiting "{got}" != "{expect["limiting"]}"')
        products: Dict[str, Any] = {}
        raw_products = actual.get('products')
        if isinstance(raw_products, list):
            for p in raw_products:
                if isinstance(p, dict) and p.get('formula') is not None:
                    products[p['formula']] = p.get('mass', p.get('value', p.get('amount')))
        elif isinstance(raw_products, dict):
            for k, v in raw_products.items():
                products[k] = v.get('mass', v.get('value')) if isinstance(v, dict) else v
        elif isinstance(actual.get('productMasses'), dict):
            products.update(actual['productMasses'])
        for formula, want in (expect.get('products') or {}).items():
            key = next((k for k in products if canonical_chem_text(k) == canonical_chem_text(formula)), None)
            if key is None:
                return _fail(f'missing product {formula}')
            if not close_to(products[key], want, tol):
                return _fail(f'{formula}: {products[key]} != {want} (±{tol})')
        if expect.get('excess'):
            excess = actual.get('excess') or {}
            for formula, want in expect['excess'].items():
                got = None
                if isinstance(excess, list):
                    item = next((e for e in excess if isinstance(e, dict)
                                 and canonical_chem_text(e.get('formula')) == canonical_chem_text(formula)), None)
                    if item is not None:
                        got = item.get('mass', item.get('value'))
                elif isinstance(excess, dict):
                    key = next((k for k in excess if canonical_chem_text(k) == canonical_chem_text(formula)), None)
                    if key is not None:
                        v = excess[key]
                        got = v.get('mass', v.get('value')) if isinstance(v, dict) else v
                if got is None:
                    return _fail(f'missing excess amount for {formula}')
                if not close_to(got, want, tol):
                    return _fail(f'excess {formula}: {got} != {want} (±{tol})')
        return _pass()

    if cap == 'percentYield':
        value = actual.get('percent', actual.get('value')) if isinstance(actual, dict) else actual
        if not close_to(value, expect['value'], tol):
            return _fail(f'percent yield {value} != {expect["value"]}')
        return _pass()

    if cap == 'gasLaw':
        kind = defn['input'].get('kind', 'ideal')
        if kind == 'ideal':
            if not isinstance(actual, dict):
                return _fail('no ideal gas result object')
            for key in ('P', 'V', 'n', 'T'):
                if key in expect and not close_to(actual.get(key), expect[key], tol):
                    return _fail(f'{key}: {actual.get(key)} != {expect[key]} (±{tol})')
            return _pass()
        if kind == 'combined':
            if not isinstance(actual, dict):
                return _fail('no combined gas law result object')
            for key in ('P1', 'V1', 'T1', 'P2', 'V2', 'T2'):
                if key in expect and not close_to(actual.get(key), expect[key], tol):
                    return _fail(f'{key}: {actual.get(key)} != {expect[key]} (±{tol})')
            return _pass()
        if kind == 'molarVolume':
            v = actual.get('V', actual.get('value', actual.get('molarVolume'))) if isinstance(actual, dict) else actual
            return _pass() if close_to(v, expect['V'], tol) else _fail(f'{v} != {expect["V"]}')
        if kind in ('density', 'molarMassFromDensity', 'graham'):
            v = None
            if isinstance(actual, dict):
                for key in ('value', 'density', 'molarMass', 'ratio'):
                    if key in actual:
                        v = actual[key]
                        break
            else:
                v = actual
            return _pass() if close_to(v, expect['value'], tol) else _fail(f'{v} != {expect["value"]} (±{tol})')
        if kind == 'dalton':
            partial = actual.get('partial') if isinstance(actual, dict) and 'partial' in actual else actual
            if not isinstance(partial, dict):
                return _fail('no partial pressures')
            for gas, want in expect['partial'].items():
                if not close_to(partial.get(gas), want, tol):
                    return _fail(f'{gas}: {partial.get(gas)} != {want}')
            return _pass()
        if kind in ('pressure', 'volume', 'temperature'):
            v = actual.get('value', actual.get('converted')) if isinstance(actual, dict) else actual
            return _pass() if close_to(v, expect['value'], tol) else _fail(f'{v} != {expect["value"]} (±{tol})')
        return _fail(f'unknown gasLaw kind {kind}')

    if cap == 'solutions':
        kind = defn['input'].get('kind')
        if kind == 'dilution':
            if not isinstance(actual, dict):
                return _fail('no dilution result object')
            for key in ('C1', 'V1', 'C2', 'V2'):
                if key in expect and not close_to(actual.get(key), expect[key], tol):
                    return _fail(f'{key}: {actual.get(key)} != {expect[key]}')
            return _pass()
        v = None
        if isinstance(actual, dict):
            for key in ('value', 'C', 'percent', 'result'):
                if key in actual:
                    v = actual[key]
                    break
        else:
            v = actual
        return _pass() if close_to(v, expect['value'], tol) else _fail(f'{v} != {expect["value"]} (±{tol})')

    if cap == 'pH':
        pH = actual.get('pH') if isinstance(actual, dict) else actual
        if pH is None or not math.isfinite(to_number(pH)):
            return _fail('no pH value')
        if expect.get('decimals') is not None:
            decimals = expect['decimals']
            got = round_to(float(pH), decimals)
            if abs(got - expect['pH']) > 0.5 * 10 ** (-decimals) + 1e-9:
                return _fail(f'pH {pH} rounds to {got}, expected {expect["pH"]}')
            return _pass()
        return _pass() if close_to(pH, expect['pH'], tol) else _fail(f'pH {pH} != {expect["pH"]}')

    if cap in ('electrochemistry', 'thermochemistry'):
        v = None
        if isinstance(actual, dict):
            for key in ('value', 'E', 'Ecell', 'dH', 'dG', 'q', 'K', 'mass', 'pH'):
                if key in actual:
                    v = actual[key]
                    break
        else:
            v = actual
        return _pass() if close_to(v, expect['value'], tol) else _fail(f'{v} != {expect["value"]} (±{tol})')

    if cap == 'notation':
        kind = defn['input'].get('kind')
        if not isinstance(actual, dict):
            return _fail('no notation result')
        if kind == 'formulaLatex':
            latex = str(actual.get('latex') or '')
            for needle in expect.get('contains', []):
                if needle not in latex:
                    return _fail(f'LaTeX "{latex}" lacks "{needle}"')
            for bad in expect.get('notContains', []):
                if bad in latex:
                    return _fail(f'LaTeX "{latex}" contains "{bad}"')
            return _pass()
        if kind == 'formulaScript':
            sup = None if actual.get('sup') is None else str(actual['sup']).strip()
            sub = None if actual.get('sub') is None else str(actual['sub']).strip()
            if (expect.get('sup') or None) != sup:
                return _fail(f'superscript "{sup}" != "{expect.get("sup")}"')
            want_sub = expect.get('sub')
            if (want_sub or None) != (None if sub in (None, '') else sub):
                return _fail(f'subscript "{sub}" != "{want_sub}"')
            return _pass()
        if kind == 'formulaOmml':
            omml = str(actual.get('omml') or '')
            for needle in expect.get('contains', []):
                if needle not in omml:
                    return _fail(f'OMML lacks "{needle}"')
            for bad in expect.get('notContains', []):
                if bad in omml:
                    return _fail(f'OMML contains "{bad}"')
            return _pass()
        if kind == 'formulaCharge':
            if to_number(actual.get('charge')) != to_number(expect.get('charge')):
                return _fail(f"charge {actual.get('charge')} != {expect.get('charge')}")
            return _pass()
        if kind == 'formulaLayout':
            ops = actual.get('ops') if isinstance(actual.get('ops'), list) else []
            for bad in expect.get('forbidText', []):
                if any(bad in str(o.get('text', '')) for o in ops):
                    return _fail(f'layout contains literal "{bad}"')
            for token in expect.get('above', []):
                hits = [o for o in ops if str(o.get('text', '')) == token]
                if not hits:
                    return _fail(f'layout lacks "{token}"')
                if not any(to_number(o.get('y')) < -0.05 for o in hits):
                    return _fail(f'"{token}" is not above the baseline (y={[o.get("y") for o in hits]})')
            for token in expect.get('below', []):
                hits = [o for o in ops if str(o.get('text', '')) == token]
                if not hits:
                    return _fail(f'layout lacks "{token}"')
                if not any(to_number(o.get('y')) > 0.05 for o in hits):
                    return _fail(f'"{token}" is not below the baseline (y={[o.get("y") for o in hits]})')
            return _pass()
        return _fail(f'unknown notation kind {kind}')

    return _fail(f'unknown capability {cap}')


def summarize(results: List[Dict[str, Any]]) -> Dict[str, int]:
    counts = {'pass': 0, 'fail': 0, 'pending': 0, 'xfail': 0, 'xpass': 0, 'total': len(results)}
    for r in results:
        counts[r['status']] = counts.get(r['status'], 0) + 1
    return counts


def finalize_case(defn: Dict[str, Any], outcome: Dict[str, Any], lang: Optional[str] = None) -> Dict[str, Any]:
    known = bool(defn.get('knownFault')) or bool(lang and lang in (defn.get('knownFaultLanguages') or []))
    if outcome.get('status') == 'pending':
        status = 'pending'
        detail = outcome.get('reason', 'capability not wired')
    elif outcome.get('status') == 'fail':
        status = 'xfail' if known else 'fail'
        detail = outcome.get('reason', 'adapter error')
    else:
        cmp = compare_case(defn, outcome.get('value'))
        if cmp['pass']:
            status = 'xpass' if known else 'pass'
            detail = cmp.get('detail', '')
        else:
            status = 'xfail' if known else 'fail'
            detail = cmp.get('detail', '')
    return {
        'id': defn['id'],
        'section': defn.get('section', ''),
        'capability': defn['capability'],
        'status': status,
        'detail': detail,
        'knownFault': known,
    }
