#!/usr/bin/env python3
"""Molecular geometry, Lewis structure and VSEPR analysis.

Pure-Python implementation that shares geometry_data.json with the browser
ES module molecular_geometry.js.  The public entry point is analyze_molecule();
it returns plain JSON-ready dictionaries and never guesses a structure that it
cannot justify: unsupported species return {'ok': False, 'error': ...}.

Main-group molecules and ions are handled by an exhaustive single-centre Lewis
builder (valence electrons, octet/duplex rules, formal-charge minimisation and
resonance enumeration).  Common multi-centre species are covered by a small
validated template table.  Geometry, hybridisation, bond angles and polarity
follow the VSEPR model.
"""
from __future__ import annotations

import itertools
import json
import math
import os
import re
import sys

_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'geometry_data.json')
with open(_PATH, 'r', encoding='utf-8') as _fh:
    GEOMETRY_DATA = json.load(_fh)

ELEMENTS = GEOMETRY_DATA['elements']
ELECTRON_GEOMETRIES = GEOMETRY_DATA['electronGeometries']
SHAPES = GEOMETRY_DATA['shapes']
HYBRIDIZATION = GEOMETRY_DATA['hybridization']
REFERENCE_ANGLES = GEOMETRY_DATA['referenceAngles']
TEMPLATES = GEOMETRY_DATA['templates']
AMBIGUOUS_FORMULAS = GEOMETRY_DATA.get('ambiguousFormulas', {})

LP_WEIGHT = 0.4
POLAR_THRESHOLD = 0.02


# ---------------------------------------------------------------------------
# Small numeric and vector helpers (kept identical to the JS module)
# ---------------------------------------------------------------------------
def _round_half_up(x, nd=3):
    if x == 0:
        return 0.0
    f = 10 ** nd
    return math.copysign(math.floor(abs(x) * f + 0.5) / f, x)


def _fmt_num(x):
    v = float(x)
    sign = '-' if v < 0 else ''
    scaled = int(math.floor(abs(v) * 1000 + 0.5))
    whole = scaled // 1000
    frac = scaled % 1000
    if frac == 0:
        return sign + str(whole)
    frac_text = f'{frac:03d}'.rstrip('0')
    return sign + str(whole) + '.' + frac_text


def _vadd(a, b):
    return [a[0] + b[0], a[1] + b[1], a[2] + b[2]]


def _vscale(a, s):
    return [a[0] * s, a[1] * s, a[2] * s]


def _vdot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _vnorm(a):
    return math.sqrt(_vdot(a, a))


# ---------------------------------------------------------------------------
# Formula parsing
# ---------------------------------------------------------------------------
def _error(message, input_value=None):
    out = {'ok': False, 'error': message}
    if input_value is not None:
        out['input'] = input_value
    return out


def _extract_charge(text):
    """Split a trailing charge from a formula.  Returns (formula_part, charge)."""
    s = text.strip()
    # Caret or braced charge: SO4^2-, Fe^{2+}, MnO4^-
    m = re.search(r'\^\{?(\d*)([+-])\}?$', s)
    if m:
        mag = int(m.group(1)) if m.group(1) else 1
        sign = 1 if m.group(2) == '+' else -1
        return s[:m.start()].strip(), sign * mag
    # Sign first: SO4-2, Fe+2
    m = re.search(r'([+-])(\d+)$', s)
    if m:
        sign = 1 if m.group(1) == '+' else -1
        return s[:m.start()].strip(), sign * int(m.group(2))
    # Whitespace then magnitude then sign: "SO4 2-"
    m = re.search(r'\s+(\d+)([+-])$', s)
    if m:
        sign = 1 if m.group(2) == '+' else -1
        return s[:m.start()].strip(), sign * int(m.group(1))
    # Bare trailing sign
    if s.endswith('+') or s.endswith('-'):
        sign = 1 if s[-1] == '+' else -1
        body = s[:-1].strip()
        if not body:
            return '', 0
        m = re.search(r'(\d+)$', body)
        if not m:
            return body, sign
        digits = m.group(1)
        prefix = body[:m.start()]
        single = re.fullmatch(r'([A-Z][a-z]?)(\d+)', body)
        if single and single.group(1) in ELEMENTS:
            sym = single.group(1)
            if sym == 'H':
                # H2+ is the dihydrogen radical cation, not H(2+).
                return body, sign
            if sym in ('F', 'Cl', 'Br', 'I', 'At'):
                # I3- is triiodide, not I(3-); halogens keep the subscript and take unit charge here.
                return body, sign
            mag = int(digits)
            if 1 <= mag <= 8:
                return sym, sign * mag
        if len(digits) >= 2 and digits[-1] != '0':
            # SO42- -> SO4^2-, Cr2O72- -> Cr2O7^2-, Fe(CN)63- -> Fe(CN)6^3-
            return body[:-1], sign * int(digits[-1])
        # Single digit (NH4+, C2H5+) or trailing zero: subscript, unit charge.
        return body, sign
    return s, 0


def _parse_sequence(s, i, stop_chars):
    composition = {}
    n = len(s)
    while i < n:
        ch = s[i]
        if ch in stop_chars:
            return composition, i
        if ch in ')]}':
            raise ValueError(f"unmatched closing bracket '{ch}'")
        if ch in '([{':
            pairs = {'(': ')', '[': ']', '{': '}'}
            close = pairs[ch]
            inner, i = _parse_sequence(s, i + 1, close)
            if i >= n or s[i] != close:
                raise ValueError(f"missing closing bracket '{close}'")
            i += 1
            j = i
            while j < n and s[j].isdigit():
                j += 1
            mult = int(s[i:j]) if j > i else 1
            if mult <= 0:
                raise ValueError('group multiplier must be positive')
            for sym, count in inner.items():
                composition[sym] = composition.get(sym, 0) + count * mult
            i = j
            continue
        if ch.isupper():
            j = i + 1
            if j < n and s[j].islower():
                j += 1
            sym = s[i:j]
            if sym not in ELEMENTS:
                raise ValueError(f"unknown element symbol '{sym}'")
            k = j
            while k < n and s[k].isdigit():
                k += 1
            count = int(s[j:k]) if k > j else 1
            if count <= 0:
                raise ValueError('element count must be positive')
            composition[sym] = composition.get(sym, 0) + count
            i = k
            continue
        if ch.isdigit():
            raise ValueError('unexpected leading digit (stoichiometric coefficients are not part of a formula)')
        if ch.islower():
            raise ValueError(f"unexpected lowercase letter '{ch}'")
        if ch == '·' or ch == '⋅':
            raise ValueError('hydrate or mixture dots are not a single molecule')
        raise ValueError(f"unexpected character '{ch}' in formula")
    return composition, i


def parse_formula(formula):
    """Parse a chemical formula or ion into composition and charge."""
    if formula is None:
        return _error('empty formula', formula)
    raw = str(formula).strip()
    if not raw:
        return _error('empty formula', formula)
    s = raw.replace('−', '-').replace('–', '-')
    if s.startswith('\\ce{') and s.endswith('}'):
        s = s[4:-1].strip()
    if s.startswith('$') and s.endswith('$') and len(s) >= 2:
        s = s[1:-1].strip()
    # Strip a trailing state symbol such as (aq), (s), (g), (l)
    s = re.sub(r'\s*\((?:s|l|g|aq|cr|am)\)\s*$', '', s)
    if not s:
        return _error('empty formula', formula)
    if '.' in s or '·' in s or '⋅' in s:
        return _error('hydrate or multi-component formulas are not a single molecule', formula)
    body, charge = _extract_charge(s)
    body = body.replace(' ', '').strip()
    if not body:
        return _error('no formula found', formula)
    try:
        composition, end = _parse_sequence(body, 0, '')
        if end != len(body):
            raise ValueError('unexpected trailing characters')
    except ValueError as exc:
        return _error(str(exc), formula)
    if not composition:
        return _error('empty formula', formula)
    total_atoms = sum(composition.values())
    signature = _signature(composition, charge)
    formula_clean = body
    formula_with_charge = _formula_with_charge(formula_clean, charge)
    result = {
        'ok': True,
        'input': raw,
        'formula': formula_clean,
        'charge': charge,
        'formulaWithCharge': formula_with_charge,
        'composition': composition,
        'totalAtoms': total_atoms,
        'signature': signature,
    }
    return result


def _signature(composition, charge):
    return ''.join(f'{sym}{composition[sym]}' for sym in sorted(composition)) + '|' + str(charge)


def _formula_with_charge(formula, charge):
    if charge == 0:
        return formula
    mag = abs(charge)
    sign = '+' if charge > 0 else '-'
    if mag == 1:
        return formula + sign
    return formula + '^' + str(mag) + sign


def get_element(symbol):
    """Return a copy of the element record, or None."""
    rec = ELEMENTS.get(symbol)
    return dict(rec) if rec else None


def count_valence_electrons(formula):
    """Count valence electrons for a formula or ion, with a breakdown."""
    parsed = parse_formula(formula) if isinstance(formula, str) else formula
    if not parsed.get('ok'):
        return parsed
    breakdown = []
    total = 0
    for sym, count in parsed['composition'].items():
        rec = ELEMENTS[sym]
        if not rec['mainGroup'] or rec['valenceElectrons'] is None:
            return _error(f"element {sym} is not a main-group element with a simple valence count", parsed.get('input'))
        val = rec['valenceElectrons']
        total += val * count
        breakdown.append({'element': sym, 'valence': val, 'count': count, 'subtotal': val * count})
    charge = parsed['charge']
    adjusted = total - charge
    return {
        'ok': True,
        'input': parsed.get('input', formula),
        'formula': parsed['formula'],
        'charge': charge,
        'formulaWithCharge': parsed['formulaWithCharge'],
        'composition': parsed['composition'],
        'totalAtoms': parsed['totalAtoms'],
        'breakdown': breakdown,
        'totalValenceElectrons': adjusted,
    }


# ---------------------------------------------------------------------------
# Reference and template tables
# ---------------------------------------------------------------------------
def _build_reference_map():
    out = {}
    for entry in REFERENCE_ANGLES:
        parsed = parse_formula(entry['formula'])
        if not parsed['ok']:
            raise ValueError(f"bad reference formula {entry['formula']}")
        sig = _signature(parsed['composition'], int(entry['charge']))
        out[sig] = entry
    return out


def _charge_suffix(charge):
    if charge == 0:
        return ''
    mag = abs(charge)
    sign = '+' if charge > 0 else '-'
    return sign if mag == 1 else '^' + str(mag) + sign


def _build_template_maps():
    by_formula = {}
    by_signature = {}
    for entry in TEMPLATES:
        parsed = parse_formula(entry['formula'])
        if not parsed['ok']:
            raise ValueError(f"bad template formula {entry['formula']}")
        key = parsed['formula'] + _charge_suffix(int(entry['charge']))
        if key in by_formula:
            raise ValueError(f'duplicate template formula {key}')
        by_formula[key] = entry
        sig = _signature(parsed['composition'], int(entry['charge']))
        by_signature.setdefault(sig, []).append(entry)
    return by_formula, by_signature


_REFERENCE_MAP = _build_reference_map()
_TEMPLATE_BY_FORMULA, _TEMPLATE_BY_SIGNATURE = _build_template_maps()


def _lookup_template(parsed):
    """Return (template, error_result_or_None)."""
    key = parsed['formula'] + _charge_suffix(parsed['charge'])
    direct = _TEMPLATE_BY_FORMULA.get(key)
    if direct is not None:
        return direct, None
    ambiguous = AMBIGUOUS_FORMULAS.get(key)
    if ambiguous:
        choices = ' or '.join(ambiguous)
        return None, _error(f"ambiguous formula {parsed['formulaWithCharge']}: use one of {choices}", parsed['input'])
    matches = _TEMPLATE_BY_SIGNATURE.get(parsed['signature'], [])
    if len(matches) == 1:
        return matches[0], None
    if len(matches) > 1:
        choices = ' or '.join(f"{m['formula']} ({m['name']})" for m in matches)
        return None, _error(f"ambiguous formula {parsed['formulaWithCharge']}: use one of {choices}", parsed['input'])
    return None, None


def _lookup_reference(signature):
    entry = _REFERENCE_MAP.get(signature)
    if not entry:
        return None
    return {'angles': list(entry['angles']), 'note': entry.get('note', '')}


def _element_en(symbol):
    rec = ELEMENTS.get(symbol)
    if not rec or rec.get('electronegativity') is None:
        return 0.0
    return float(rec['electronegativity'])


def _hybridization_for(domains):
    return HYBRIDIZATION.get(str(domains))


def _shape_for(domains, effective_lp):
    return SHAPES.get(f'{domains}-{effective_lp}')


def _bond_type(order):
    return {1: 'single', 2: 'double', 3: 'triple', 4: 'quadruple'}.get(order, 'unknown')


def _octet_satisfied(element, electron_count):
    if element == 'H':
        return electron_count == 2
    rec = ELEMENTS[element]
    if rec['period'] <= 2:
        return electron_count == 8
    return electron_count >= 8


def _atom_record(index, element, bos, lone_pairs, unpaired, formal_charge, bonding_domains, local_geometry=None):
    domains = bonding_domains + lone_pairs + (1 if (lone_pairs == 0 and unpaired > 0) else 0)
    effective_lp = lone_pairs + (1 if (lone_pairs == 0 and unpaired > 0) else 0)
    eg = ELECTRON_GEOMETRIES.get(str(domains), {}).get('name') if domains > 0 else 'monatomic'
    shape = _shape_for(domains, effective_lp) if domains > 0 else None
    if local_geometry is not None:
        mg = local_geometry
    elif bonding_domains == 1 and domains > 1:
        mg = 'terminal'
    elif shape:
        mg = shape['name']
    else:
        mg = 'monatomic' if domains == 0 else None
    electron_count = 2 * bos + 2 * lone_pairs + unpaired
    rec = {
        'index': index,
        'element': element,
        'lonePairs': lone_pairs,
        'unpairedElectrons': unpaired,
        'formalCharge': formal_charge,
        'bondOrderSum': bos,
        'bondingDomains': bonding_domains,
        'electronDomains': domains,
        'electronGeometry': eg,
        'molecularGeometry': mg,
        'vseprNotation': shape['notation'] if shape else None,
        'hybridization': _hybridization_for(domains),
        'electronCount': electron_count,
        'octetSatisfied': _octet_satisfied(element, electron_count),
    }
    return rec


# ---------------------------------------------------------------------------
# Single-centre Lewis builder
# ---------------------------------------------------------------------------
def _terminal_orders_choices(terminals):
    choices = []
    for sym in terminals:
        rec = ELEMENTS[sym]
        max_order = rec.get('maxTerminalOrder', 0)
        if not rec['mainGroup'] or max_order < 1:
            return None
        choices.append(range(1, int(max_order) + 1))
    return choices


def _evaluate_orders(V, central, terminals, orders):
    """Validate one bond-order assignment.  Returns a dict or None."""
    n = len(terminals)
    bos = 0
    term_nb = []
    term_fc = []
    term_lp = []
    for i, sym in enumerate(terminals):
        order = orders[i]
        bos += order
        if sym == 'H':
            if order != 1:
                return None
            nb = 0
        else:
            nb = 8 - 2 * order
            if nb < 0:
                return None
        fc = ELEMENTS[sym]['valenceElectrons'] - nb - order
        if abs(fc) >= 2:
            return None
        term_nb.append(nb)
        term_fc.append(fc)
        term_lp.append(nb // 2)
    nb_c = V - 2 * bos - sum(term_nb)
    if nb_c < 0:
        return None
    lp_c = nb_c // 2
    unpaired_c = nb_c % 2
    e_c = 2 * bos + nb_c
    fc_c = ELEMENTS[central]['valenceElectrons'] - nb_c - bos
    rec_c = ELEMENTS[central]
    period = rec_c['period']
    if central == 'H':
        if e_c > 2 or bos > 1:
            return None
        complete = (e_c == 2)
    elif period <= 2:
        if e_c > 8:
            return None
        complete = (e_c == 8) or (unpaired_c == 1 and e_c == 7)
    else:
        cap = 16 if period >= 5 else 14
        if e_c > cap:
            return None
        complete = (e_c >= 8) or (unpaired_c == 1 and e_c == 7)
    en_score = 0.0
    for sym, fc in zip([central] + list(terminals), [fc_c] + term_fc):
        en_score += fc * _element_en(sym)
    abs_fc = abs(fc_c) + sum(abs(f) for f in term_fc)
    max_fc = max([abs(fc_c)] + [abs(f) for f in term_fc])
    return {
        'orders': list(orders),
        'central': central,
        'terminals': list(terminals),
        'B': bos,
        'nb_c': nb_c,
        'lp_c': lp_c,
        'unpaired_c': unpaired_c,
        'e_c': e_c,
        'fc_c': fc_c,
        'term_nb': term_nb,
        'term_fc': term_fc,
        'term_lp': term_lp,
        'complete': complete,
        'abs_fc': abs_fc,
        'max_fc': max_fc,
        'en_score': _round_half_up(en_score, 6),
    }


def _resonance_structures(central, terminals, orders, fc_c, lp_c, unpaired_c):
    """Enumerate symmetry-equivalent resonance assignments of bond orders."""
    groups = {}
    for idx, sym in enumerate(terminals):
        groups.setdefault(sym, []).append(idx)
    varying = []
    for sym, indices in groups.items():
        if len(indices) > 1:
            vals = [orders[i] for i in indices]
            if len(set(vals)) > 1:
                perms = sorted(set(itertools.permutations(vals)))
                varying.append((indices, perms))
    if not varying:
        return [{
            'bondOrders': list(orders),
            'formalCharges': [fc_c] + [ELEMENTS[s]['valenceElectrons'] - (8 - 2 * o) - o if s != 'H' else 0
                                       for s, o in zip(terminals, orders)],
            'lonePairs': [lp_c] + [(8 - 2 * o) // 2 if s != 'H' else 0 for s, o in zip(terminals, orders)],
        }], [list(orders)]
    all_orders = []
    combos = itertools.product(*[perms for _, perms in varying])
    for combo in combos:
        arr = list(orders)
        for (indices, _), perm in zip(varying, combo):
            for idx, val in zip(indices, perm):
                arr[idx] = val
        all_orders.append(arr)
    structures = []
    for arr in all_orders:
        fcs = [fc_c]
        lps = [lp_c]
        for sym, o in zip(terminals, arr):
            if sym == 'H':
                fcs.append(0)
                lps.append(0)
            else:
                nb = 8 - 2 * o
                fcs.append(ELEMENTS[sym]['valenceElectrons'] - nb - o)
                lps.append(nb // 2)
        structures.append({
            'bondOrders': list(arr),
            'formalCharges': fcs,
            'lonePairs': lps,
        })
    return structures, all_orders


def _analyze_single_center(parsed):
    comp = parsed['composition']
    charge = parsed['charge']
    total_atoms = parsed['totalAtoms']
    # Main-group check first
    for sym in comp:
        rec = ELEMENTS.get(sym)
        if not rec:
            return _error(f"unknown element '{sym}'", parsed['input'])
        if not rec['mainGroup'] or rec['valenceElectrons'] is None:
            return _error(f"element {sym} is not supported by the main-group VSEPR model", parsed['input'])
    V = sum(ELEMENTS[sym]['valenceElectrons'] * count for sym, count in comp.items()) - charge
    central_elements = list(comp.keys())
    best = None
    best_meta = None
    for cand_index, central in enumerate(central_elements):
        rec_c = ELEMENTS[central]
        if rec_c['group'] == 18 and central in ('He', 'Ne', 'Ar'):
            continue
        if central == 'H' and len(comp) > 1:
            continue
        # Build the terminal list: remove one atom of the central element.
        terminals = []
        removed = False
        for sym, count in comp.items():
            use = count - (1 if (sym == central and not removed) else 0)
            if sym == central and not removed:
                removed = True
            if use > 0:
                terminals.extend([sym] * use)
        n = len(terminals)
        if n < 1 or n > 7:
            continue
        if rec_c['group'] in (17, 18) and 'H' in terminals and n > 1:
            continue
        choices = _terminal_orders_choices(terminals)
        if choices is None:
            continue
        for orders in itertools.product(*choices):
            ev = _evaluate_orders(V, central, terminals, orders)
            if ev is None:
                continue
            # Verify formal charge sum equals molecular charge.
            if ev['fc_c'] + sum(ev['term_fc']) != charge:
                continue
            # Octet completeness matters, but not at the price of absurd
            # formal-charge separation (for example F(+3)-B(-3) in BF3).
            energy = 10 * ev['abs_fc'] + 5 * ev['max_fc'] + (0 if ev['complete'] else 30)
            score = (
                energy,
                ev['B'],
                _element_en(central),
                ev['en_score'],
                cand_index,
                tuple(orders),
            )
            if best is None or score < best[0]:
                best = (score, ev)
                best_meta = (cand_index, central)
    if best is None:
        return _error('no single-centre Lewis structure could be assigned; the species may be multi-centre or outside the main-group model', parsed['input'])
    ev = best[1]
    central = ev['central']
    terminals = ev['terminals']
    orders = ev['orders']
    n = len(terminals)
    # Atoms: central first, then terminals in composition order.
    atoms = []
    bonds = []
    term_records = []
    for i, (sym, order) in enumerate(zip(terminals, orders)):
        if sym == 'H':
            nb = 0
            lp = 0
            fc = 0
        else:
            nb = 8 - 2 * order
            lp = nb // 2
            fc = ELEMENTS[sym]['valenceElectrons'] - nb - order
        term_records.append({'element': sym, 'order': order, 'lonePairs': lp, 'formalCharge': fc, 'bondOrderSum': order})
    # Reference angles and shape
    domains = n + ev['lp_c'] + (1 if (ev['lp_c'] == 0 and ev['unpaired_c'] > 0) else 0)
    effective_lp = ev['lp_c'] + (1 if (ev['lp_c'] == 0 and ev['unpaired_c'] > 0) else 0)
    shape = _shape_for(domains, effective_lp)
    if shape is None:
        return _error(f'no VSEPR shape is tabulated for {domains} domains with {effective_lp} lone pair(s)', parsed['input'])
    reference = _lookup_reference(parsed['signature'])
    # Resonance enumeration
    structures, all_orders = _resonance_structures(central, terminals, orders, ev['fc_c'], ev['lp_c'], ev['unpaired_c'])
    resonance_count = len(structures)
    # Average bond orders and formal charges across resonance structures
    avg_orders = []
    for i in range(n):
        avg_orders.append(sum(s['bondOrders'][i] for s in structures) / resonance_count)
    avg_fc = []
    for atom_idx in range(n + 1):
        avg_fc.append(sum(s['formalCharges'][atom_idx] for s in structures) / resonance_count)
    # Atom records
    central_record = _atom_record(0, central, ev['B'], ev['lp_c'], ev['unpaired_c'], ev['fc_c'], n,
                                  local_geometry=shape['name'])
    atoms.append(central_record)
    for i, tr in enumerate(term_records):
        rec = _atom_record(i + 1, tr['element'], tr['bondOrderSum'], tr['lonePairs'], 0,
                           tr['formalCharge'], 1, local_geometry='terminal')
        atoms.append(rec)
    for i, tr in enumerate(term_records):
        bonds.append({
            'a': 0, 'b': i + 1, 'order': tr['order'], 'type': _bond_type(tr['order']),
            'averageOrder': _round_half_up(avg_orders[i], 4),
        })
    # Polarity
    polarity = _compute_polarity(parsed, central, terminals, orders, avg_orders, avg_fc,
                                 domains, shape, ev['lp_c'], ev['unpaired_c'])
    # Bond dipoles for the report
    bond_dipoles = []
    for i, tr in enumerate(term_records):
        delta = _element_en(tr['element']) - _element_en(central)
        ad = abs(delta)
        if ad < 0.4:
            character = 'nonpolar covalent'
        elif ad < 1.7:
            character = 'polar covalent'
        else:
            character = 'ionic'
        bond_dipoles.append({
            'a': 0, 'b': i + 1, 'elements': [central, tr['element']],
            'deltaEN': _round_half_up(ad, 2), 'order': _round_half_up(avg_orders[i], 3),
            'character': character, 'polar': ad >= 0.4,
        })
    polarity['bondDipoles'] = bond_dipoles
    # Resonance payload
    avg_bond_orders = [{'a': 0, 'b': i + 1, 'order': _round_half_up(avg_orders[i], 4)} for i in range(n)]
    resonance = {
        'count': resonance_count,
        'equivalent': resonance_count > 1,
        'structures': structures if resonance_count > 1 else [],
        'averageBondOrders': avg_bond_orders,
        'note': (f'{resonance_count} equivalent resonance structures; bond orders are averaged over the equivalent terminal atoms.'
                 if resonance_count > 1 else 'One Lewis structure; no equivalent resonance forms.'),
    }
    # Warnings
    warnings = []
    for atom in atoms:
        if not atom['octetSatisfied'] and atom['unpairedElectrons'] == 0:
            warnings.append(f"{atom['element']} has an incomplete octet ({atom['electronCount']} electrons).")
        if atom['unpairedElectrons'] > 0:
            warnings.append(f"{atom['element']} carries an unpaired electron.")
    ionic_pairs = []
    for bd in bond_dipoles:
        if bd['character'] == 'ionic':
            pair = bd['elements'][0] + '-' + bd['elements'][1]
            if pair not in ionic_pairs:
                ionic_pairs.append(pair)
                warnings.append(f"Bond {pair} has strong ionic character (delta EN = {_fmt_num(bd['deltaEN'])}).")
    # Bond angles payload
    if reference:
        ref_angles = reference['angles']
        angle_note = reference['note']
    else:
        ref_angles = []
        angle_note = shape.get('note', '')
    bond_angles = {
        'ideal': list(shape['idealAngles']),
        'predicted': list(shape['predictedAngles']),
        'reference': ref_angles,
        'note': angle_note,
    }
    formula_with_charge = parsed['formulaWithCharge']
    steps = _single_center_steps(parsed, central, terminals, orders, ev, shape, domains, reference, polarity, resonance_count)
    result = {
        'ok': True,
        'input': parsed['input'],
        'formula': parsed['formula'],
        'charge': charge,
        'formulaWithCharge': formula_with_charge,
        'composition': comp,
        'totalAtoms': total_atoms,
        'signature': parsed['signature'],
        'totalValenceElectrons': V,
        'multiCenter': False,
        'centralAtom': central,
        'centralIndex': 0,
        'electronDomains': domains,
        'bondingDomains': n,
        'lonePairs': ev['lp_c'],
        'unpairedElectrons': ev['unpaired_c'],
        'vseprNotation': shape['notation'],
        'electronGeometry': ELECTRON_GEOMETRIES[str(domains)]['name'],
        'molecularGeometry': shape['name'],
        'hybridization': _hybridization_for(domains),
        'bondAngles': bond_angles,
        'atoms': atoms,
        'bonds': bonds,
        'formalChargeSum': sum(a['formalCharge'] for a in atoms),
        'resonance': resonance,
        'polarity': polarity,
        'sites': [dict(central_record, label=f"{central}1")],
        'reference': reference,
        'latex': _composition_to_latex(comp, charge),
        'ce': _composition_to_ce(comp, charge),
        'steps': steps,
        'warnings': warnings,
    }
    return result


def _single_center_steps(parsed, central, terminals, orders, ev, shape, domains, reference, polarity, resonance_count=1):
    comp = parsed['composition']
    charge = parsed['charge']
    parts = []
    for sym, count in comp.items():
        val = ELEMENTS[sym]['valenceElectrons']
        parts.append(f'{sym} {val} x {count}')
    vline = ' + '.join(parts)
    base = sum(ELEMENTS[s]['valenceElectrons'] * c for s, c in comp.items())
    if charge > 0:
        vline = f'{vline} = {base}; charge +{charge} removes {charge} = {base - charge}'
    elif charge < 0:
        vline = f'{vline} = {base}; charge {charge} adds {-charge} = {base - charge}'
    else:
        vline = f'{vline} = {base}'
    steps = [f'Count valence electrons: {vline}.']
    term_text = ', '.join(terminals)
    steps.append(f'Central atom: {central}; terminal atoms: {term_text}.')
    singles = sum(1 for o in orders if o == 1)
    doubles = sum(1 for o in orders if o == 2)
    triples = sum(1 for o in orders if o == 3)
    quads = sum(1 for o in orders if o == 4)
    order_parts = []
    if singles:
        order_parts.append(f'{singles} single')
    if doubles:
        order_parts.append(f'{doubles} double')
    if triples:
        order_parts.append(f'{triples} triple')
    if quads:
        order_parts.append(f'{quads} quadruple')
    bond_word = 'bond' if len(orders) == 1 else 'bonds'
    steps.append(f"Bonding: {', '.join(order_parts)} {bond_word} ({ev['B']} electron pairs); remaining {ev['nb_c']} electron(s) on {central} as {ev['lp_c']} lone pair(s)" + (f" plus {ev['unpaired_c']} unpaired electron(s)" if ev['unpaired_c'] else '') + '.')
    fc_bits = [f'{central} {ev["fc_c"]}']
    for i, term in enumerate(terminals):
        fc_bits.append(f'{term} {ev["term_fc"][i]}')
    steps.append(f"Formal charges: {', '.join(fc_bits)} (sum {ev['fc_c'] + sum(ev['term_fc'])}).")
    if resonance_count > 1:
        steps.append(f'Resonance: {resonance_count} equivalent structures; equivalent bonds share the bond order equally.')
    lp_text = f"{ev['lp_c']} lone pair(s)"
    if ev['unpaired_c']:
        lp_text += f" and {ev['unpaired_c']} unpaired electron(s)"
    steps.append(f"Electron domains around {central}: {len(terminals)} bonding + {lp_text} = {domains}; electron geometry {ELECTRON_GEOMETRIES[str(domains)]['name']}, hybridization {_hybridization_for(domains)}.")
    if reference:
        angle_text = ', '.join(_fmt_num(a) + ' deg' for a in reference['angles'])
        steps.append(f"Molecular geometry: {shape['name']} ({shape['notation']}); reference bond angle {angle_text}.")
    elif shape['predictedAngles']:
        angle_text = ', '.join(_fmt_num(a) + ' deg' for a in shape['predictedAngles'])
        steps.append(f"Molecular geometry: {shape['name']} ({shape['notation']}); predicted bond angle {angle_text}.")
    else:
        steps.append(f"Molecular geometry: {shape['name']} ({shape['notation']}); diatomic, no bond angle.")
    steps.append(f"Polarity: {'polar' if polarity['polar'] else 'nonpolar'}; {polarity['note']}")
    return steps


# ---------------------------------------------------------------------------
# Polarity
# ---------------------------------------------------------------------------
def _compute_polarity(parsed, central, terminals, orders, avg_orders, avg_fc, domains, shape, lp_c, unpaired_c):
    n = len(terminals)
    if n == 1 and terminals[0] == central:
        return {
            'polar': False, 'magnitude': 0.0, 'direction': 'none', 'negativeEnd': None,
            'note': 'Homonuclear diatomic: symmetry cancels any dipole.', 'source': 'computed',
        }
    eg = ELECTRON_GEOMETRIES.get(str(domains))
    directions = eg['directions'] if eg else [[1, 0, 0]]
    bond_slots = shape['bondSlots']
    lone_slots = shape['loneSlots']
    if len(bond_slots) != n:
        # Fall back to sequential slots; this should not occur for a validated table.
        bond_slots = list(range(n))
    units = []
    for i in range(n):
        slot = bond_slots[i]
        unit = directions[slot] if slot < len(directions) else [1, 0, 0]
        units.append(unit)
    bond_vec = [0.0, 0.0, 0.0]
    for i in range(n):
        delta = _element_en(terminals[i]) - _element_en(central)
        bond_vec = _vadd(bond_vec, _vscale(units[i], delta))
    fc_vec = [0.0, 0.0, 0.0]
    for i in range(n):
        fc_vec = _vadd(fc_vec, _vscale(units[i], -avg_fc[i + 1]))
    lp_vec = [0.0, 0.0, 0.0]
    if n > 1:  # diatomics have no transverse lone-pair dipole component
        for slot in lone_slots:
            if slot < len(directions):
                lp_vec = _vadd(lp_vec, _vscale(directions[slot], LP_WEIGHT))
    net = _vadd(_vadd(bond_vec, fc_vec), lp_vec)
    magnitude = _vnorm(net)
    polar = magnitude > POLAR_THRESHOLD
    negative_end = None
    if not polar:
        direction = 'none'
        note = 'Symmetry cancels the bond dipoles.'
    else:
        best_dot = None
        best_sym = None
        for i in range(n):
            d = _vdot(net, units[i])
            if best_dot is None or d > best_dot:
                best_dot = d
                best_sym = terminals[i]
        if best_dot is not None and best_dot > 1e-9:
            direction = f'toward terminal {best_sym}'
            negative_end = best_sym
            note = 'Bond dipoles, lone pairs and formal-charge separation reinforce.'
        else:
            direction = f'toward central {central}'
            negative_end = central
            note = 'Bond dipoles, lone pairs and formal-charge separation reinforce.'
    return {
        'polar': bool(polar),
        'magnitude': _round_half_up(magnitude, 3),
        'direction': direction,
        'negativeEnd': negative_end,
        'note': note,
        'source': 'computed',
    }


# ---------------------------------------------------------------------------
# Templates and monatomic species
# ---------------------------------------------------------------------------
def _analyze_template(parsed, template):
    atoms_syms = list(template['atoms'])
    bonds = [list(b) for b in template['bonds']]
    fc = list(template['formalCharges'])
    charge = int(template['charge'])
    n = len(atoms_syms)
    bos = [0] * n
    nbr = [0] * n
    for a, b, order in bonds:
        bos[a] += order
        bos[b] += order
        nbr[a] += 1
        nbr[b] += 1
    # Validate electron counts
    for i, sym in enumerate(atoms_syms):
        rec = ELEMENTS[sym]
        if not rec['mainGroup'] or rec['valenceElectrons'] is None:
            return _error(f"element {sym} is not supported by the main-group VSEPR model", parsed['input'])
        nb = rec['valenceElectrons'] - bos[i] - fc[i]
        if nb < 0 or nb % 2 != 0:
            return _error(f'invalid template electron count for {sym} at atom {i}', parsed['input'])
    V = sum(ELEMENTS[s]['valenceElectrons'] for s in atoms_syms) - charge
    atoms = []
    for i, sym in enumerate(atoms_syms):
        nb = ELEMENTS[sym]['valenceElectrons'] - bos[i] - fc[i]
        lp = nb // 2
        unpaired = nb % 2
        domains = nbr[i] + lp + (1 if (lp == 0 and unpaired > 0) else 0)
        effective_lp = lp + (1 if (lp == 0 and unpaired > 0) else 0)
        shape = _shape_for(domains, effective_lp) if domains > 0 else None
        if nbr[i] >= 2:
            local_geometry = shape['name'] if shape else None
        elif nbr[i] == 1:
            local_geometry = 'terminal'
        else:
            local_geometry = 'monatomic'
        rec = _atom_record(i, sym, bos[i], lp, unpaired, fc[i], nbr[i], local_geometry=local_geometry)
        atoms.append(rec)
    # Average bond orders for equivalent bonds
    avg_orders = [float(order) for _, _, order in bonds]
    eq_pairs = [tuple(p) for p in template.get('equivalentBonds', [])]
    if eq_pairs:
        pair_orders = []
        for a, b in eq_pairs:
            found = None
            for j, (x, y, order) in enumerate(bonds):
                if (x == a and y == b) or (x == b and y == a):
                    found = (j, order)
                    break
            if found:
                pair_orders.append(found)
        if pair_orders:
            mean_order = sum(o for _, o in pair_orders) / len(pair_orders)
            for j, _ in pair_orders:
                avg_orders[j] = mean_order
    bond_records = []
    for j, (a, b, order) in enumerate(bonds):
        bond_records.append({
            'a': a, 'b': b, 'order': order, 'type': _bond_type(order),
            'averageOrder': _round_half_up(avg_orders[j], 4),
        })
    reference = _lookup_reference(parsed['signature'])
    sites = []
    for atom in atoms:
        if atom['bondingDomains'] >= 2:
            sites.append(dict(atom, label=f"{atom['element']}{atom['index'] + 1}"))
    # Polarity records (from the reference template plus bond character data)
    bond_dipoles = []
    for j, (a, b, order) in enumerate(bonds):
        sym_a, sym_b = atoms_syms[a], atoms_syms[b]
        delta = _element_en(sym_b) - _element_en(sym_a)
        ad = abs(delta)
        if ad < 0.4:
            character = 'nonpolar covalent'
        elif ad < 1.7:
            character = 'polar covalent'
        else:
            character = 'ionic'
        bond_dipoles.append({
            'a': a, 'b': b, 'elements': [sym_a, sym_b],
            'deltaEN': _round_half_up(ad, 2), 'order': _round_half_up(avg_orders[j], 3),
            'character': character, 'polar': ad >= 0.4,
        })
    polarity = {
        'polar': bool(template['polar']),
        'magnitude': None,
        'direction': None,
        'negativeEnd': None,
        'note': template.get('polarityNote', ''),
        'source': 'reference',
        'bondDipoles': bond_dipoles,
    }
    if reference:
        ref_angles = reference['angles']
        angle_note = reference['note']
    else:
        ref_angles = []
        angle_note = ''
    bond_angles = {'ideal': [], 'predicted': [], 'reference': ref_angles, 'note': angle_note}
    resonance_count = int(template.get('resonanceCount', 1))
    avg_bond_orders = [{'a': a, 'b': b, 'order': _round_half_up(avg_orders[j], 4)}
                       for j, (a, b, order) in enumerate(bonds)]
    resonance = {
        'count': resonance_count,
        'equivalent': resonance_count > 1,
        'structures': [],
        'averageBondOrders': avg_bond_orders,
        'note': (f'{resonance_count} equivalent resonance forms; equivalent bond orders are averaged.'
                 if resonance_count > 1 else 'Single Lewis structure in the template table.'),
    }
    warnings = []
    for atom in atoms:
        if not atom['octetSatisfied'] and atom['unpairedElectrons'] == 0:
            warnings.append(f"{atom['element']} has an incomplete octet ({atom['electronCount']} electrons).")
        if atom['unpairedElectrons'] > 0:
            warnings.append(f"{atom['element']} carries an unpaired electron.")
    steps = []
    parts = []
    for sym, count in parsed['composition'].items():
        val = ELEMENTS[sym]['valenceElectrons']
        parts.append(f'{sym} {val} x {count}')
    base = sum(ELEMENTS[s]['valenceElectrons'] * c for s, c in parsed['composition'].items())
    vline = ' + '.join(parts)
    if charge > 0:
        vline = f'{vline} = {base}; charge +{charge} removes {charge} = {base - charge}'
    elif charge < 0:
        vline = f'{vline} = {base}; charge {charge} adds {-charge} = {base - charge}'
    else:
        vline = f'{vline} = {base}'
    steps.append(f'Count valence electrons: {vline}.')
    steps.append(f"Connectivity: {template['name']} ({parsed['formulaWithCharge']}) from the validated multi-centre template table.")
    fc_bits = ', '.join(f"{atoms_syms[i]} {fc[i]}" for i in range(n))
    steps.append(f"Formal charges: {fc_bits} (sum {sum(fc)}).")
    if resonance_count > 1:
        steps.append(f'Resonance: {resonance_count} equivalent forms; equivalent bond orders are averaged.')
    for site in sites:
        if site['vseprNotation']:
            steps.append(f"Site {site['label']}: {site['bondingDomains']} bonding domains + {site['lonePairs']} lone pair(s) = {site['electronDomains']} ({site['electronGeometry']}); {site['molecularGeometry']} ({site['vseprNotation']}), {site['hybridization']}.")
        else:
            steps.append(f"Site {site['label']}: {site['bondingDomains']} bonding domains + {site['lonePairs']} lone pair(s) = {site['electronDomains']} ({site['electronGeometry']}); {site['molecularGeometry']}.")
    steps.append(f"Polarity: {'polar' if template['polar'] else 'nonpolar'}; {template.get('polarityNote', '')}")
    return {
        'ok': True,
        'input': parsed['input'],
        'formula': parsed['formula'],
        'charge': charge,
        'formulaWithCharge': parsed['formulaWithCharge'],
        'composition': parsed['composition'],
        'totalAtoms': parsed['totalAtoms'],
        'signature': parsed['signature'],
        'totalValenceElectrons': V,
        'multiCenter': True,
        'templateName': template['name'],
        'centralAtom': None,
        'centralIndex': None,
        'electronDomains': None,
        'bondingDomains': None,
        'lonePairs': None,
        'unpairedElectrons': None,
        'vseprNotation': None,
        'electronGeometry': None,
        'molecularGeometry': None,
        'hybridization': None,
        'bondAngles': bond_angles,
        'atoms': atoms,
        'bonds': bond_records,
        'formalChargeSum': sum(fc),
        'resonance': resonance,
        'polarity': polarity,
        'sites': sites,
        'reference': reference,
        'latex': _composition_to_latex(parsed['composition'], charge),
        'ce': _composition_to_ce(parsed['composition'], charge),
        'steps': steps,
        'warnings': warnings,
    }


def _analyze_monatomic(parsed):
    comp = parsed['composition']
    sym = next(iter(comp))
    rec = ELEMENTS.get(sym)
    if not rec:
        return _error(f"unknown element '{sym}'", parsed['input'])
    if not rec['mainGroup'] or rec['valenceElectrons'] is None:
        return _error(f"element {sym} is not supported by the main-group VSEPR model", parsed['input'])
    charge = parsed['charge']
    V = rec['valenceElectrons'] - charge
    nb = V
    lp = max(0, nb // 2)
    unpaired = max(0, nb % 2)
    fc = charge
    atom = _atom_record(0, sym, 0, lp, unpaired, fc, 0, local_geometry='monatomic')
    polarity = {
        'polar': False, 'magnitude': 0.0, 'direction': 'none', 'negativeEnd': None,
        'note': 'A monatomic species has no bond dipole.', 'source': 'computed', 'bondDipoles': [],
    }
    steps = [
        f'Monatomic species {parsed["formulaWithCharge"]}: valence electrons = {V}.',
        f'Formal charge {charge}; {lp} lone pair(s)' + (f' and {unpaired} unpaired electron(s)' if unpaired else '') + '.',
        'No bonds; geometry is monatomic.',
    ]
    return {
        'ok': True,
        'input': parsed['input'],
        'formula': parsed['formula'],
        'charge': charge,
        'formulaWithCharge': parsed['formulaWithCharge'],
        'composition': comp,
        'totalAtoms': 1,
        'signature': parsed['signature'],
        'totalValenceElectrons': V,
        'multiCenter': False,
        'centralAtom': sym,
        'centralIndex': 0,
        'electronDomains': 0,
        'bondingDomains': 0,
        'lonePairs': lp,
        'unpairedElectrons': unpaired,
        'vseprNotation': 'monatomic',
        'electronGeometry': 'monatomic',
        'molecularGeometry': 'monatomic',
        'hybridization': None,
        'bondAngles': {'ideal': [], 'predicted': [], 'reference': [], 'note': 'Monatomic species: no bond angle.'},
        'atoms': [atom],
        'bonds': [],
        'formalChargeSum': fc,
        'resonance': {'count': 1, 'equivalent': False, 'structures': [], 'averageBondOrders': [],
                      'note': 'Monatomic species.'},
        'polarity': polarity,
        'sites': [],
        'reference': None,
        'latex': _composition_to_latex(comp, charge),
        'ce': _composition_to_ce(comp, charge),
        'steps': steps,
        'warnings': [],
    }


# ---------------------------------------------------------------------------
# Public analysis entry point
# ---------------------------------------------------------------------------
def analyze_molecule(formula):
    """Build a complete Lewis/VSEPR analysis for a molecule or ion."""
    parsed = parse_formula(formula)
    if not parsed['ok']:
        return parsed
    # Validate elements up front (except monatomic which has its own message)
    for sym in parsed['composition']:
        if sym not in ELEMENTS:
            return _error(f"unknown element '{sym}'", parsed['input'])
    template, template_error = _lookup_template(parsed)
    if template_error is not None:
        return template_error
    if template is not None:
        return _analyze_template(parsed, template)
    if parsed['totalAtoms'] == 1:
        return _analyze_monatomic(parsed)
    return _analyze_single_center(parsed)


def build_lewis_structure(formula):
    """Alias for analyze_molecule(), kept for callers that only need the Lewis graph."""
    return analyze_molecule(formula)


def geometry_for_domains(domains, lone_pairs):
    """Return a copy of the VSEPR shape record for (domains, lone pairs)."""
    shape = SHAPES.get(f'{int(domains)}-{int(lone_pairs)}')
    return dict(shape) if shape else None


# ---------------------------------------------------------------------------
# Formatting helpers
# ---------------------------------------------------------------------------
def _sub_count(count):
    return str(count) if count != 1 else ''


def _composition_text(composition, charge=0):
    text = ''.join(f'{sym}{_sub_count(count)}' for sym, count in composition.items())
    return _formula_with_charge(text, charge)


def _composition_to_latex(composition, charge=0):
    body = ''
    for sym, count in composition.items():
        body += sym
        if count != 1:
            body += '_' + str(count)
    if charge != 0:
        mag = abs(charge)
        sign = '+' if charge > 0 else '-'
        sup = (str(mag) if mag > 1 else '') + sign
        body += '^{' + sup + '}'
    return '\\mathrm{' + body + '}'


def _composition_to_ce(composition, charge=0):
    body = ''.join(f'{sym}{_sub_count(count)}' for sym, count in composition.items())
    if charge == 0:
        return '\\ce{' + body + '}'
    sign = '+' if charge > 0 else '-'
    mag = abs(charge)
    suffix = sign if mag == 1 else '^' + str(mag) + sign
    return '\\ce{' + body + suffix + '}'


def _as_result(value):
    if isinstance(value, dict) and 'ok' in value:
        return value
    return analyze_molecule(value)


def to_latex(value):
    """Return a LaTeX formula for a formula string or an analysis result."""
    if isinstance(value, dict) and value.get('ok'):
        return value.get('latex') or _composition_to_latex(value['composition'], value.get('charge', 0))
    parsed = parse_formula(value)
    if not parsed['ok']:
        return None
    return _composition_to_latex(parsed['composition'], parsed['charge'])


def to_ce(value):
    """Return an mhchem \\ce{...} formula for a formula string or analysis result."""
    if isinstance(value, dict) and value.get('ok'):
        return value.get('ce') or _composition_to_ce(value['composition'], value.get('charge', 0))
    parsed = parse_formula(value)
    if not parsed['ok']:
        return None
    return _composition_to_ce(parsed['composition'], parsed['charge'])


def format_lewis_text(value):
    """Render a compact ASCII description of the Lewis structure and VSEPR result."""
    res = _as_result(value)
    if not res.get('ok'):
        return f"Error: {res.get('error', 'unknown error')}"
    lines = []
    lines.append(f"Species: {res['formulaWithCharge']} ({res['totalValenceElectrons']} valence electrons)")
    lines.append('Atoms:')
    for atom in res['atoms']:
        lines.append(
            f"  {atom['element']}{atom['index'] + 1}: {atom['lonePairs']} lone pair(s), "
            f"formal charge {atom['formalCharge']}, {atom['electronDomains']} domain(s), "
            f"{atom['hybridization'] or 'n/a'}"
        )
    lines.append('Bonds:')
    if not res['bonds']:
        lines.append('  none')
    for bond in res['bonds']:
        a = res['atoms'][bond['a']]['element']
        b = res['atoms'][bond['b']]['element']
        extra = ''
        if bond.get('averageOrder') is not None and abs(bond['averageOrder'] - bond['order']) > 1e-9:
            extra = f", average order {_fmt_num(bond['averageOrder'])}"
        lines.append(f"  {a}{bond['a'] + 1}-{b}{bond['b'] + 1} ({bond['type']}{extra})")
    if res.get('multiCenter'):
        lines.append(f"Multi-centre species ({res.get('templateName', 'template')}); local geometries:")
        for site in res['sites']:
            lines.append(
                f"  {site['label']}: {site['vseprNotation'] or 'n/a'}, {site['molecularGeometry']}, "
                f"{site['hybridization'] or 'n/a'}"
            )
    else:
        lines.append(f"Central atom: {res['centralAtom']}; {res['vseprNotation']}; "
                     f"electron geometry {res['electronGeometry']}; molecular geometry {res['molecularGeometry']}; "
                     f"hybridization {res['hybridization'] or 'n/a'}.")
    return '\n'.join(lines)


def format_report(value):
    """Render a multi-line ASCII report with geometry, angles and polarity."""
    res = _as_result(value)
    if not res.get('ok'):
        return f"Error: {res.get('error', 'unknown error')}"
    lines = []
    lines.append(f"{res['formulaWithCharge']}: {res['totalValenceElectrons']} valence electrons")
    lines.append(format_lewis_text(res).split('\n', 1)[1])
    ba = res['bondAngles']
    if res.get('multiCenter'):
        if ba.get('reference'):
            lines.append('Reference bond angles: ' + ', '.join(_fmt_num(a) + ' deg' for a in ba['reference']))
        lines.append(f"Polarity: {'polar' if res['polarity']['polar'] else 'nonpolar'} - {res['polarity']['note']}")
    else:
        if res.get('multiCenter') is False and res['totalAtoms'] > 1 and res.get('vseprNotation') != 'monatomic':
            angles = ba.get('reference') or ba.get('predicted') or ba.get('ideal') or []
            angle_label = 'reference' if ba.get('reference') else ('predicted' if ba.get('predicted') else 'ideal')
            if angles:
                lines.append(f"Bond angles ({angle_label}): " + ', '.join(_fmt_num(a) + ' deg' for a in angles))
            else:
                lines.append('Bond angles: none (diatomic or monatomic).')
        lines.append(f"Resonance: {res['resonance']['count']} form(s); {res['resonance']['note']}")
        pol = res['polarity']
        if pol['polar']:
            lines.append(f"Polarity: polar ({pol['direction']}; magnitude {_fmt_num(pol['magnitude'])} in Pauling-difference units)")
        else:
            lines.append(f"Polarity: nonpolar ({pol['note']})")
    if res.get('warnings'):
        for w in res['warnings']:
            lines.append(f"Note: {w}")
    return '\n'.join(lines)


def format_summary(value):
    """Single-line summary of the geometry result."""
    res = _as_result(value)
    if not res.get('ok'):
        return f"Error: {res.get('error', 'unknown error')}"
    if res.get('multiCenter'):
        sites = '; '.join(f"{s['label']} {s['molecularGeometry']} ({s['hybridization']})" for s in res['sites'])
        return f"{res['formulaWithCharge']}: multi-centre ({sites}); {'polar' if res['polarity']['polar'] else 'nonpolar'}"
    if res['vseprNotation'] == 'monatomic':
        return f"{res['formulaWithCharge']}: monatomic"
    angles = res['bondAngles'].get('reference') or res['bondAngles'].get('predicted') or []
    angle_text = (', '.join(_fmt_num(a) + ' deg' for a in angles)) if angles else 'no bond angle'
    return (f"{res['formulaWithCharge']}: {res['molecularGeometry']} ({res['vseprNotation']}), "
            f"{res['hybridization']}, {angle_text}, {'polar' if res['polarity']['polar'] else 'nonpolar'}")


__all__ = [
    'GEOMETRY_DATA', 'ELEMENTS', 'ELECTRON_GEOMETRIES', 'SHAPES', 'HYBRIDIZATION',
    'REFERENCE_ANGLES', 'TEMPLATES', 'AMBIGUOUS_FORMULAS', 'parse_formula', 'count_valence_electrons',
    'get_element', 'analyze_molecule', 'build_lewis_structure', 'geometry_for_domains',
    'to_latex', 'to_ce', 'format_lewis_text', 'format_report', 'format_summary',
]


if __name__ == '__main__':
    args = sys.argv[1:]
    if not args:
        print('usage: python3 molecular_geometry.py [--json] FORMULA [FORMULA ...]')
        sys.exit(1)
    as_json = False
    if args and args[0] == '--json':
        as_json = True
        args = args[1:]
    for item in args:
        result = analyze_molecule(item)
        if as_json:
            print(json.dumps(result, ensure_ascii=True, sort_keys=True))
        else:
            print(format_report(result))
            print()
