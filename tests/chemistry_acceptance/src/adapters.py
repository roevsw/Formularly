"""Production module adapters for the Python conformance cases.

Mirrors src/adapters.js. Application modules are imported from a repository
root found by walking up from this file (or from FORMULARLY_ROOT), and a
capability that is not exported yet is reported as "pending".
"""
from __future__ import annotations

import importlib
import importlib.util
import os
import re
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

try:  # imported as part of a package or with src/ on sys.path
    from .harness import finalize_case
except ImportError:  # pragma: no cover - exercised by plain script imports
    from harness import finalize_case  # type: ignore

HERE = Path(__file__).resolve().parent

DEFAULT_ENGINE_MODULES = [
    'equation_editor.chem_molar_mass',
    'equation_editor.chem_solutions',
    'equation_editor.gaslaws',
    'equation_editor.chemistry_calc',
    'equation_editor.chemistry_engine',
    'equation_editor.chem_engine',
    'equation_editor.chemistry_advanced',
]


def find_repo_root(start: Optional[Path] = None) -> Optional[Path]:
    env = os.environ.get('FORMULARLY_ROOT')
    if env:
        return Path(env).resolve()
    d = Path(start or HERE).resolve()
    for _ in range(10):
        if (d / 'app' / 'js' / 'core' / 'chemistry.js').is_file() and (d / 'equation_editor' / 'chemistry.py').is_file():
            return d
        if d.parent == d:
            break
        d = d.parent
    return None


_cache: Optional[Dict[str, Any]] = None


def _load_all() -> Dict[str, Any]:
    root = find_repo_root()
    modules: Dict[str, Any] = {}
    errors: Dict[str, str] = {}
    if root is None:
        return {'root': None, 'modules': modules, 'errors': errors}
    root_str = str(root)
    if root_str not in sys.path:
        sys.path.insert(0, root_str)
    env_list = [s.strip() for s in os.environ.get('FORMULARLY_CHEM_PY', '').split(',') if s.strip()]
    candidates: List[str] = list(env_list)
    candidates.append('equation_editor.chemistry')
    candidates.extend(DEFAULT_ENGINE_MODULES)
    seen = set()
    for modname in candidates:
        if modname in seen:
            continue
        seen.add(modname)
        if modname.endswith('.py') or os.sep in modname or '/' in modname:
            path = Path(modname)
            if not path.is_absolute():
                path = (root / path).resolve()
            if not path.is_file():
                errors[modname] = f'file not found: {path}'
                continue
            try:
                unique = 'formularly_ext_' + re.sub(r'\W+', '_', path.stem) + f'_{len(modules)}'
                spec = importlib.util.spec_from_file_location(unique, path)
                if spec is None or spec.loader is None:
                    raise ImportError(f'cannot load {path}')
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                modules[unique] = mod
            except Exception as exc:  # noqa: BLE001 - the adapters report it
                errors[modname] = str(exc)
            continue
        rel = root / (modname.replace('.', '/') + '.py')
        pkg_init = root / modname.replace('.', '/') / '__init__.py'
        if modname not in env_list and not rel.is_file() and not pkg_init.is_file():
            continue
        try:
            modules[modname] = importlib.import_module(modname)
        except Exception as exc:  # noqa: BLE001 - the adapters report it
            errors[modname] = str(exc)
    return {'root': root, 'modules': modules, 'errors': errors}


def _loaded() -> Dict[str, Any]:
    global _cache
    if _cache is None:
        _cache = _load_all()
    return _cache


def _reset_cache() -> None:
    global _cache
    _cache = None


def _resolve(loaded: Dict[str, Any], names: List[str]) -> Optional[Callable[..., Any]]:
    mods = loaded.get('modules', {})
    for mod in mods.values():
        for name in names:
            fn = getattr(mod, name, None)
            if callable(fn):
                return fn
    return None


def _resolve_from_module(loaded: Dict[str, Any], suffix: str,
                         names: List[str]) -> Optional[Callable[..., Any]]:
    for modname, mod in loaded.get('modules', {}).items():
        if not modname.endswith(suffix):
            continue
        for name in names:
            fn = getattr(mod, name, None)
            if callable(fn):
                return fn
    return None


def _pending(reason: str) -> Dict[str, Any]:
    return {'status': 'pending', 'reason': reason}


def _ok(value: Any) -> Dict[str, Any]:
    return {'status': 'ok', 'value': value}


def _error_reason(res: Dict[str, Any]) -> str:
    err = res.get('error') or {}
    if isinstance(err, dict):
        return str(err.get('message') or err.get('code') or 'solver returned ok:false')
    return str(err) or 'solver returned ok:false'


def _call(fn: Callable[..., Any], positional: List[Any], obj: Any) -> Any:
    try:
        res = fn(obj)
        if res is not None:
            return res
    except (TypeError, ValueError, KeyError, AttributeError):
        pass
    return fn(*positional)


def _formula_string(res: Any) -> Optional[str]:
    if isinstance(res, str):
        return res
    if isinstance(res, dict):
        for key in ('formula', 'empiricalFormula', 'molecularFormula', 'hydrateFormula', 'result'):
            if isinstance(res.get(key), str):
                return res[key]
    return None


def _equation_string(res: Any) -> Optional[str]:
    if isinstance(res, str):
        return res
    if isinstance(res, dict):
        for key in ('equation', 'balanced', 'balancedEquation', 'result'):
            if isinstance(res.get(key), str):
                return res[key]
    return None


# ---------------------------------------------------------------------------
# Capability adapters
# ---------------------------------------------------------------------------

def ad_parse_formula(inp: Dict[str, Any], loaded: Dict[str, Any]) -> Dict[str, Any]:
    fn = _resolve(loaded, ['parseFormula', 'parse_formula', 'parseChemFormula'])
    if not fn:
        return _pending('parse_formula export not found')
    res = fn(inp['formula'])
    if not isinstance(res, dict):
        return {'status': 'fail', 'reason': 'parser returned no dict'}
    return _ok({'elements': res.get('elements'), 'charge': res.get('charge')})


def ad_balance_equation(inp: Dict[str, Any], loaded: Dict[str, Any]) -> Dict[str, Any]:
    fn = _resolve(loaded, ['balanceEquation', 'balance_equation', 'balanceChemicalEquation'])
    if not fn:
        return _pending('balance_equation export not found')
    res = fn(inp['equation'])
    eq = _equation_string(res)
    if not eq:
        return {'status': 'fail', 'reason': 'balancer returned no equation'}
    return _ok({'equation': eq})


def ad_molar_mass(inp: Dict[str, Any], loaded: Dict[str, Any]) -> Dict[str, Any]:
    fn = _resolve(loaded, ['molarMass', 'molar_mass', 'calculate_molar_mass'])
    if not fn:
        return _pending('molar_mass export not found')
    res = _call(fn, [inp['formula']], inp['formula'])
    if isinstance(res, (int, float)) and not isinstance(res, bool):
        fmt = _resolve(loaded, ['formatMolarMass', 'format_molar_mass', 'molarMassString'])
        if fmt:
            try:
                text = fmt(inp['formula'])
                if isinstance(text, str) and 'g/mol' in text.replace(' ', ''):
                    return _ok({'value': float(res), 'formatted': text})
            except Exception:  # noqa: BLE001 - keep the numeric result
                pass
    return _ok(res)


def ad_percent_composition(inp: Dict[str, Any], loaded: Dict[str, Any]) -> Dict[str, Any]:
    fn = _resolve(loaded, ['percentComposition', 'percent_composition', 'composition'])
    if not fn:
        return _pending('percent_composition export not found')
    res = fn(inp['formula'])
    if isinstance(res, dict) and res.get('ok') is False:
        err = res.get('error') or {}
        reason = err.get('message') if isinstance(err, dict) else str(err)
        return {'status': 'fail', 'reason': reason or 'solver returned ok:false'}
    if isinstance(res, dict) and isinstance(res.get('composition'), list):
        res = res['composition']
    if isinstance(res, list):
        elems = {}
        for row in res:
            if isinstance(row, dict) and row.get('element') is not None:
                elems[row['element']] = row.get('percentValue', row.get('percent_value',
                    row.get('percent', row.get('value'))))
        res = {'elements': elems}
    elif isinstance(res, dict) and 'elements' not in res:
        res = {'elements': res}
    return _ok(res)


def ad_empirical_formula(inp: Dict[str, Any], loaded: Dict[str, Any]) -> Dict[str, Any]:
    fn = _resolve(loaded, ['empiricalFormula', 'empirical_formula', 'empirical'])
    if not fn:
        return _pending('empirical_formula export not found')
    res = fn(inp)
    formula = _formula_string(res)
    return _ok({'formula': formula}) if formula else {'status': 'fail', 'reason': 'no formula returned'}


def ad_molecular_formula(inp: Dict[str, Any], loaded: Dict[str, Any]) -> Dict[str, Any]:
    fn = _resolve(loaded, ['molecularFormula', 'molecular_formula'])
    if not fn:
        return _pending('molecular_formula export not found')
    res = _call(fn, [inp['empirical'], inp['molarMass']], inp)
    formula = _formula_string(res)
    return _ok({'formula': formula}) if formula else {'status': 'fail', 'reason': 'no formula returned'}


def ad_hydrate_formula(inp: Dict[str, Any], loaded: Dict[str, Any]) -> Dict[str, Any]:
    fn = _resolve(loaded, ['hydrateFormula', 'hydrate_formula', 'hydrate_from_mass_loss'])
    if not fn:
        return _pending('hydrate_formula export not found')
    res = fn(inp)
    formula = _formula_string(res)
    return _ok({'formula': formula}) if formula else {'status': 'fail', 'reason': 'no formula returned'}


def ad_predict_products(inp: Dict[str, Any], loaded: Dict[str, Any]) -> Dict[str, Any]:
    fn = _resolve(loaded, ['predictProducts', 'predict_products', 'predictReaction', 'predict'])
    if not fn:
        return _pending('predict_products export not found')
    res = _call(fn, [inp.get('reactants', ''), inp], inp)
    if isinstance(res, str):
        res = {'equation': res}
    if not isinstance(res, dict):
        return {'status': 'fail', 'reason': 'no prediction dict'}
    return _ok(res)


def ad_net_ionic(inp: Dict[str, Any], loaded: Dict[str, Any]) -> Dict[str, Any]:
    fn = _resolve(loaded, ['netIonic', 'netIonicEquation', 'net_ionic_equation', 'net_ionic'])
    if not fn:
        return _pending('net_ionic export not found')
    res = _call(fn, [inp['equation']], inp)
    if isinstance(res, str):
        return _ok({'equation': res})
    eq = _equation_string(res)
    return _ok({'equation': eq}) if eq else {'status': 'fail', 'reason': 'no net ionic equation returned'}


def ad_oxidation_states(inp: Dict[str, Any], loaded: Dict[str, Any]) -> Dict[str, Any]:
    fn = _resolve(loaded, ['oxidationStates', 'oxidation_states', 'assignOxidationStates', 'oxidation_state_of'])
    if not fn:
        return _pending('oxidation_states export not found')
    res = _call(fn, [inp['formula']], inp)
    if isinstance(res, list):
        return _ok({'states': res})
    if isinstance(res, dict) and 'states' in res:
        return _ok({'states': res['states']})
    if isinstance(res, dict):
        return _ok({'states': res})
    return {'status': 'fail', 'reason': 'unexpected oxidation state result'}


def ad_stoichiometry(inp: Dict[str, Any], loaded: Dict[str, Any]) -> Dict[str, Any]:
    fn = _resolve(loaded, ['stoichiometry', 'solve_stoichiometry', 'stoichiometry_for'])
    if not fn:
        return _pending('stoichiometry export not found')
    res = _call(fn, [inp['equation'], inp['given']], inp)
    if not isinstance(res, dict):
        return {'status': 'fail', 'reason': 'no stoichiometry dict'}
    return _ok(res)


def ad_percent_yield(inp: Dict[str, Any], loaded: Dict[str, Any]) -> Dict[str, Any]:
    fn = _resolve(loaded, ['percentYield', 'percent_yield'])
    if not fn:
        return _pending('percent_yield export not found')
    return _ok(_call(fn, [inp['actual'], inp['theoretical']], inp))


def ad_gas_law(inp: Dict[str, Any], loaded: Dict[str, Any]) -> Dict[str, Any]:
    kind = inp.get('kind', 'ideal')
    table = {
        'ideal': ['idealGas', 'idealGasLaw', 'ideal_gas', 'ideal_gas_law', 'solve_ideal_gas', 'gasLaw', 'gas_law'],
        'molarVolume': ['molarVolume', 'molar_volume', 'molar_volume_at_stp'],
        'combined': ['combinedGasLaw', 'combined_gas_law', 'combinedGasLaw', 'solve_combined_gas_law'],
        'density': ['gasDensity', 'gas_density'],
        'molarMassFromDensity': ['molarMassFromDensity', 'molar_mass_from_density'],
        'graham': ['graham', 'grahamsLaw', 'grahams_law', 'effusion_ratio'],
        'dalton': ['dalton', 'daltonLaw', 'daltonsLaw', 'daltons_law', 'partial_pressures'],
        'pressure': ['convertPressure', 'pressureToAtm', 'pressure_to_atm', 'convert_pressure'],
        'volume': ['convertVolume', 'volumeToLitre', 'volume_to_litre', 'convert_volume'],
        'temperature': ['convertTemperature', 'temperatureToKelvin', 'temperature_to_kelvin', 'convert_temperature'],
    }
    fn = _resolve_from_module(loaded, 'gaslaws', table.get(kind, []))
    is_gas_laws = fn is not None
    if fn is None:
        fn = _resolve(loaded, table.get(kind, []))
    if not fn:
        return _pending(f'gasLaw {kind} export not found')
    if is_gas_laws:
        if kind == 'ideal':
            args: Dict[str, Any] = {'units': {'P': 'atm', 'V': 'L', 'n': 'mol', 'T': 'K'}}
            if inp.get('P') is not None:
                args['P'] = {'value': inp['P'], 'unit': 'atm'}
            if inp.get('V') is not None:
                args['V'] = {'value': inp['V'], 'unit': 'L'}
            if inp.get('n') is not None:
                args['n'] = inp['n']
            if inp.get('T') is not None:
                args['T'] = inp['T']
            res = fn(args)
            if isinstance(res, dict) and res.get('ok') is False:
                return {'status': 'fail', 'reason': _error_reason(res)}
            return _ok({res.get('quantity', 'value'): res.get('value')})
        if kind == 'combined':
            args = {'units': {'P1': 'atm', 'V1': 'L', 'T1': 'K', 'P2': 'atm', 'V2': 'L', 'T2': 'K'}}
            for key, unit in (('P1', 'atm'), ('V1', 'L'), ('T1', 'K'),
                              ('P2', 'atm'), ('V2', 'L'), ('T2', 'K')):
                v = inp.get(key)
                if v is not None:
                    args[key] = v if unit == 'K' else {'value': v, 'unit': unit}
            res = fn(args)
            if isinstance(res, dict) and res.get('ok') is False:
                return {'status': 'fail', 'reason': _error_reason(res)}
            return _ok({res.get('quantity', 'value'): res.get('value')})
        if kind == 'molarVolume':
            res = fn({'T': inp.get('T'), 'P': {'value': inp.get('P'), 'unit': 'atm'},
                      'units': {'molarVolume': 'L/mol'}})
            if isinstance(res, dict) and res.get('ok') is False:
                return {'status': 'fail', 'reason': _error_reason(res)}
            return _ok({'V': res.get('value')})
        if kind == 'density':
            res = fn({'molarMass': {'value': inp.get('molarMass'), 'unit': 'g/mol'},
                      'T': inp.get('T'), 'P': {'value': inp.get('P'), 'unit': 'atm'},
                      'units': {'density': 'g/L'}})
            if isinstance(res, dict) and res.get('ok') is False:
                return {'status': 'fail', 'reason': _error_reason(res)}
            return _ok({'value': res.get('value')})
        if kind == 'molarMassFromDensity':
            res = fn({'density': {'value': inp.get('density'), 'unit': 'g/L'},
                      'T': inp.get('T'), 'P': {'value': inp.get('P'), 'unit': 'atm'},
                      'units': {'molarMass': 'g/mol'}})
            if isinstance(res, dict) and res.get('ok') is False:
                return {'status': 'fail', 'reason': _error_reason(res)}
            return _ok({'value': res.get('value')})
        if kind == 'graham':
            res = fn({'M1': inp.get('M1'), 'M2': inp.get('M2'), 'r2': 1, 'solveFor': 'r1'})
            if isinstance(res, dict) and res.get('ok') is False:
                return {'status': 'fail', 'reason': _error_reason(res)}
            return _ok({'value': res.get('value')})
        if kind == 'dalton':
            gases = [{'name': name, 'x': x} for name, x in (inp.get('moleFractions') or {}).items()]
            res = fn({'gases': gases, 'Ptotal': {'value': inp.get('totalPressure'), 'unit': 'atm'}})
            if isinstance(res, dict) and res.get('ok') is False:
                return {'status': 'fail', 'reason': _error_reason(res)}
            conv = _resolve_from_module(loaded, 'gaslaws', ['convert_pressure', 'convertPressure'])
            partial: Dict[str, Any] = {}
            for g in res.get('gases', []):
                p = g.get('partialPressure')
                if conv:
                    c = conv(p, 'Pa', 'atm')
                    partial[g['name']] = c.get('value') if isinstance(c, dict) else c
                else:
                    partial[g['name']] = p / 101325
            return _ok({'partial': partial, 'totalPressure': inp.get('totalPressure')})
        if kind in ('pressure', 'volume', 'temperature'):
            target = 'atm' if kind == 'pressure' else 'L' if kind == 'volume' else 'K'
            res = fn(inp.get('value'), inp.get('unit'), target)
            if isinstance(res, dict) and res.get('ok') is False:
                return {'status': 'fail', 'reason': _error_reason(res)}
            return _ok({'value': res.get('value') if isinstance(res, dict) else res})
        return {'status': 'fail', 'reason': f'unknown gasLaw kind {kind}'}
    positional = {
        'ideal': [inp.get('P'), inp.get('V'), inp.get('n'), inp.get('T')],
        'molarVolume': [inp.get('T'), inp.get('P')],
        'combined': [inp.get('P1'), inp.get('V1'), inp.get('T1'), inp.get('P2'), inp.get('V2'), inp.get('T2')],
        'density': [inp.get('molarMass'), inp.get('T'), inp.get('P')],
        'molarMassFromDensity': [inp.get('density'), inp.get('T'), inp.get('P')],
        'graham': [inp.get('M1'), inp.get('M2')],
        'dalton': [inp.get('totalPressure'), inp.get('moleFractions')],
        'pressure': [inp.get('value'), inp.get('unit')],
        'volume': [inp.get('value'), inp.get('unit')],
        'temperature': [inp.get('value'), inp.get('unit')],
    }.get(kind, [])
    res = _call(fn, positional, inp)
    if isinstance(res, dict) and res.get('ok') is False:
        return {'status': 'fail', 'reason': _error_reason(res)}
    if isinstance(res, (int, float)) and not isinstance(res, bool):
        return _ok({'V': res}) if kind == 'molarVolume' else _ok({'value': res})
    return _ok(res)


def ad_solutions(inp: Dict[str, Any], loaded: Dict[str, Any]) -> Dict[str, Any]:
    kind = inp.get('kind')
    table = {
        'dilution': ['dilution', 'dilute', 'solve_dilution'],
        'molarityFromMass': ['molarityFromMass', 'molarity', 'solve_molarity', 'molarity_from_mass'],
        'molarityFromMassPercent': ['molarityFromMassPercent', 'molarity_from_mass_percent'],
        'mix': ['mixSolutions', 'mix', 'mix_solutions'],
        'molality': ['molality', 'molality_from_mass'],
        'massPercent': ['massPercent', 'mass_percent'],
        'moleFraction': ['moleFraction', 'mole_fraction'],
        'ppm': ['ppm', 'parts_per_million'],
    }
    fn = _resolve(loaded, table.get(kind, []))
    if not fn:
        return _pending(f'solutions {kind} export not found')
    arg: Dict[str, Any] = dict(inp)
    if kind == 'dilution':
        arg = {
            'C1': inp.get('C1'), 'V1': inp.get('V1'), 'C2': inp.get('C2'), 'V2': inp.get('V2'),
            'c1': inp.get('C1'), 'v1': inp.get('V1'), 'c2': inp.get('C2'), 'v2': inp.get('V2'),
        }
    elif kind == 'mix':
        sols = [{'C': s.get('C'), 'V': s.get('V'), 'c': s.get('C'), 'v': s.get('V'),
                 'concentration': s.get('C'), 'volume': s.get('V')}
                for s in (inp.get('solutions') or [])]
        arg = dict(inp, solutions=sols)
    elif kind == 'molality':
        arg = dict(inp, moles=inp['massSolute'] / inp['molarMass'],
                   solventMassKg=inp['massSolventKg'])
    elif kind in ('massPercent', 'ppm'):
        arg = dict(inp, soluteMass=inp['massSolute'], solutionMass=inp['massSolution'],
                   soluteMassG=inp['massSolute'], solutionMassG=inp['massSolution'])
    elif kind == 'molarityFromMass':
        arg = dict(inp, mass=inp['mass'], massG=inp['mass'],
                   molarMass=inp['molarMass'], volumeL=inp['volumeL'])
    positional = {
        'dilution': [inp.get('C1'), inp.get('V1'), inp.get('C2'), inp.get('V2')],
        'molarityFromMass': [inp.get('mass'), inp.get('molarMass'), inp.get('volumeL')],
        'molarityFromMassPercent': [inp.get('massPercent'), inp.get('density'), inp.get('molarMass')],
        'mix': [arg.get('solutions')],
        'molality': [inp.get('massSolute'), inp.get('molarMass'), inp.get('massSolventKg')],
        'massPercent': [inp.get('massSolute'), inp.get('massSolution')],
        'moleFraction': [inp.get('molesA'), inp.get('molesB')],
        'ppm': [inp.get('massSolute'), inp.get('massSolution')],
    }.get(kind, [])
    try:
        res = fn(arg)
    except Exception:  # noqa: BLE001 - fall back to positional arguments
        res = fn(*positional)
    if isinstance(res, dict) and res.get('ok') is False:
        err = res.get('error') or {}
        if isinstance(err, dict):
            reason = err.get('message') or err.get('code') or 'solver returned ok:false'
        else:
            reason = str(err) or 'solver returned ok:false'
        return {'status': 'fail', 'reason': reason}
    if kind == 'dilution' and isinstance(res, dict) and isinstance(res.get('quantities'), dict):
        q = res['quantities']
        get = lambda key: (q[key].get('value') if isinstance(q.get(key), dict) else q.get(key))
        return _ok({
            'C1': get('c1') if get('c1') is not None else get('C1'),
            'V1': get('v1') if get('v1') is not None else get('V1'),
            'C2': get('c2') if get('c2') is not None else get('C2'),
            'V2': get('v2') if get('v2') is not None else get('V2'),
        })
    if isinstance(res, (int, float)) and not isinstance(res, bool):
        return _ok({'value': res})
    return _ok(res)


def ad_ph(inp: Dict[str, Any], loaded: Dict[str, Any]) -> Dict[str, Any]:
    kind = inp.get('kind')
    table = {
        'strongAcid': ['strongAcidPH', 'strong_acids_ph', 'strong_acid_ph', 'phStrongAcid', 'pHStrongAcid'],
        'strongBase': ['strongBasePH', 'strong_base_ph', 'phStrongBase', 'pHStrongBase'],
        'weakAcid': ['weakAcidPH', 'weak_acid_ph', 'phWeakAcid', 'pHWeakAcid'],
        'weakBase': ['weakBasePH', 'weak_base_ph', 'phWeakBase', 'pHWeakBase'],
        'buffer': ['bufferPH', 'buffer_ph', 'bufferPh', 'henderson_hasselbalch'],
        'titrationStrong': ['titrationStrong', 'strong_titration_ph', 'titration_ph', 'titration_strong'],
    }
    fn = _resolve(loaded, table.get(kind, []))
    if not fn:
        return _pending(f'pH {kind} export not found')
    positional = {
        'strongAcid': [inp.get('C')],
        'strongBase': [inp.get('C')],
        'weakAcid': [inp.get('C'), inp.get('Ka')],
        'weakBase': [inp.get('C'), inp.get('Kb')],
        'buffer': [inp.get('acid'), inp.get('base'), inp.get('pKa')],
        'titrationStrong': [inp.get('Ca'), inp.get('Va'), inp.get('Cb'), inp.get('Vb')],
    }.get(kind, [])
    res = _call(fn, positional, inp)
    if isinstance(res, (int, float)):
        return _ok({'pH': res})
    return _ok(res)


def ad_electrochemistry(inp: Dict[str, Any], loaded: Dict[str, Any]) -> Dict[str, Any]:
    kind = inp.get('kind')
    table = {
        'cell': ['eCell', 'cellPotential', 'standard_cell_potential', 'e_cell'],
        'nernst': ['nernst', 'nernstEquation', 'nernst_equation'],
        'faraday': ['faraday', 'faradayLaw', 'faraday_law', 'electrolysis_mass'],
    }
    fn = _resolve(loaded, table.get(kind, []))
    if not fn:
        return _pending(f'electrochemistry {kind} export not found')
    positional = {
        'cell': [inp.get('cathode'), inp.get('anode')],
        'nernst': [inp.get('E0'), inp.get('n'), inp.get('Q'), inp.get('T', 298.15)],
        'faraday': [inp.get('current'), inp.get('time'), inp.get('electrons'), inp.get('molarMass')],
    }.get(kind, [])
    return _ok(_call(fn, positional, inp))


def ad_thermochemistry(inp: Dict[str, Any], loaded: Dict[str, Any]) -> Dict[str, Any]:
    kind = inp.get('kind')
    table = {
        'hess': ['hess', 'hessLaw', 'hess_law', 'reaction_enthalpy'],
        'q': ['qCalorimetry', 'calorimetry', 'q_calorimetry'],
        'gibbs': ['gibbs', 'gibbsFreeEnergy', 'gibbs_free_energy', 'delta_g'],
        'equilibriumFromGibbs': ['equilibriumFromGibbs', 'equilibrium_from_gibbs'],
        'gibbsFromK': ['gibbsFromK', 'gibbs_from_k'],
        'cellFromGibbs': ['cellPotentialFromGibbs', 'cell_potential_from_gibbs'],
    }
    fn = _resolve(loaded, table.get(kind, []))
    if not fn:
        return _pending(f'thermochemistry {kind} export not found')
    positional = {
        'hess': [inp.get('products'), inp.get('reactants')],
        'q': [inp.get('mass'), inp.get('c'), inp.get('deltaT')],
        'gibbs': [inp.get('dH'), inp.get('dS'), inp.get('T')],
        'equilibriumFromGibbs': [inp.get('dG'), inp.get('T')],
        'gibbsFromK': [inp.get('K'), inp.get('T')],
        'cellFromGibbs': [inp.get('dG'), inp.get('n')],
    }.get(kind, [])
    res = _call(fn, positional, inp)
    if isinstance(res, (int, float)):
        return _ok({'value': res})
    return _ok(res)


def ad_notation(inp: Dict[str, Any], loaded: Dict[str, Any]) -> Dict[str, Any]:
    kind = inp.get('kind')
    fn = _resolve(loaded, ['parse_formula', 'parseFormula', 'parseChemFormula'])
    if not fn:
        return _pending('parse_formula export not found')
    if kind == 'formulaCharge':
        res = fn(inp['formula'])
        return _ok({'charge': res.get('charge')})
    return _pending(f'notation {kind} is checked in the JavaScript suite')


ADAPTERS: Dict[str, Callable[[Dict[str, Any], Dict[str, Any]], Dict[str, Any]]] = {
    'parseFormula': ad_parse_formula,
    'balanceEquation': ad_balance_equation,
    'molarMass': ad_molar_mass,
    'percentComposition': ad_percent_composition,
    'empiricalFormula': ad_empirical_formula,
    'molecularFormula': ad_molecular_formula,
    'hydrateFormula': ad_hydrate_formula,
    'predictProducts': ad_predict_products,
    'netIonic': ad_net_ionic,
    'oxidationStates': ad_oxidation_states,
    'stoichiometry': ad_stoichiometry,
    'percentYield': ad_percent_yield,
    'gasLaw': ad_gas_law,
    'solutions': ad_solutions,
    'pH': ad_ph,
    'electrochemistry': ad_electrochemistry,
    'thermochemistry': ad_thermochemistry,
    'notation': ad_notation,
}


def run_case(defn: Dict[str, Any]) -> Dict[str, Any]:
    loaded = _loaded()
    if loaded.get('root') is None:
        return finalize_case(defn, {'status': 'pending', 'reason': 'repository root not found'}, 'py')
    adapter = ADAPTERS.get(defn['capability'])
    if adapter is None:
        return finalize_case(defn, {'status': 'pending', 'reason': f"no adapter for {defn['capability']}"}, 'py')
    try:
        outcome = adapter(defn.get('input') or {}, loaded)
    except Exception as exc:  # noqa: BLE001 - reported as a case failure
        outcome = {'status': 'fail', 'reason': str(exc)}
    if outcome.get('status') == 'pending' and loaded.get('errors'):
        errs = '; '.join(f'{k}: {v}' for k, v in loaded['errors'].items())
        outcome = dict(outcome, reason=f"{outcome.get('reason', '')} (module import errors: {errs})")
    return finalize_case(defn, outcome, 'py')


def run_cases(defs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [run_case(d) for d in defs]


def cases_for_language(cases: List[Dict[str, Any]], lang: str) -> List[Dict[str, Any]]:
    return [c for c in cases if not c.get('languages') or lang in c['languages']]
