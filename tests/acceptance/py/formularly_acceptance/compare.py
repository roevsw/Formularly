"""Result matchers mirroring js/compare.js."""

from __future__ import annotations

import json
import math
import re
from fractions import Fraction

from .rat import (
    LiteralError, parse_number_literal, parse_complex_literal, canonical_text,
    format_complex, is_scientific_text, is_engineering_text,
    count_significant_digits,
)
from .expr import evaluate_expression, equivalent_expressions

__all__ = [
    "MATCHER_KEYS", "ERROR_CODES", "is_plain_object", "result_text",
    "display_text_of", "approx_complex_of", "match_result", "match_steps",
    "match_error", "match_expectation", "collect_text",
]

MATCHER_KEYS = {
    "exact", "decimal", "value", "string", "approx", "approxComplex",
    "solutions", "solutionsApprox", "expression", "expressionUpToConstant",
    "matrix", "set", "list", "fields", "anyOf", "allOf", "not", "equals", "empty",
    "intDigits", "intPrefix", "intSuffix", "scientific", "engineering", "sigFigs",
    "prefix", "suffix", "minLength", "regex", "aspect", "tolerance", "variable",
}

MODIFIER_KEYS = {"tolerance", "variable", "aspect"}

ERROR_CODES = [
    "syntax_error", "unknown_function", "unknown_variable", "division_by_zero",
    "domain_error", "invalid_argument", "unsupported_operation", "limit_does_not_exist",
    "convergence_error", "dimension_error", "no_solution",
]


def is_plain_object(value) -> bool:
    return isinstance(value, dict)


def _as_text(value):
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return str(value)
    return None


def _complex_text_from_parts(obj):
    if "re" not in obj or "im" not in obj:
        return None
    try:
        re_text = _as_text(obj["re"])
        im_text = _as_text(obj["im"])
        if re_text is None or im_text is None:
            return None
        return format_complex(parse_number_literal(re_text), parse_number_literal(im_text))
    except (LiteralError, ValueError, TypeError):
        return None


def _is_scalar_result(result) -> bool:
    if not isinstance(result, dict):
        return True
    if "kind" not in result:
        return True
    return result.get("kind") in ("number", "complex", "scalar", "text")


def result_text(result, aspect: str = "value"):
    if result is None:
        return None
    if isinstance(result, str):
        return None if aspect == "latex" else result
    if isinstance(result, bool):
        return None
    if isinstance(result, (int, float)):
        return str(result)
    if not isinstance(result, dict):
        return None
    scalar = _is_scalar_result(result)
    parts = _complex_text_from_parts(result)
    if aspect == "latex":
        return _as_text(result.get("latex"))
    if aspect == "value":
        for key in ("value", "display", "exact", "decimal"):
            text = _as_text(result.get(key))
            if text is not None:
                return text
        return parts if scalar else None
    if aspect == "display":
        for key in ("display", "value", "exact", "decimal"):
            text = _as_text(result.get(key))
            if text is not None:
                return text
        return parts if scalar else None
    if aspect == "exact":
        text = _as_text(result.get("exact"))
        if text is not None:
            return text
        if scalar:
            for key in ("value", "display"):
                text = _as_text(result.get(key))
                if text is not None:
                    return text
            return parts
        return None
    if aspect == "decimal":
        text = _as_text(result.get("decimal"))
        if text is not None:
            return text
        if scalar:
            for key in ("value", "display", "exact"):
                text = _as_text(result.get(key))
                if text is not None:
                    return text
            return parts
        return None
    return None


def display_text_of(result):
    for aspect in ("display", "value", "decimal", "exact"):
        text = result_text(result, aspect)
        if text is not None:
            return text
    return None


def _approx_from_text(value):
    if isinstance(value, bool):
        return {"ok": False, "reason": "not a numeric value"}
    if isinstance(value, (int, float)):
        v = float(value)
        return {"ok": True, "re": v, "im": 0.0} if math.isfinite(v) else {"ok": False, "reason": "non-finite number"}
    if isinstance(value, dict):
        return approx_complex_of(value)
    if not isinstance(value, str):
        return {"ok": False, "reason": "not a numeric value"}
    s = value.strip()
    if not s:
        return {"ok": False, "reason": "empty value"}
    if re.fullmatch(r"(?:nan|undefined|null|infinity|-infinity)", s, re.IGNORECASE):
        return {"ok": False, "reason": f"non-numeric value '{s}'"}
    try:
        re_part, im_part = parse_complex_literal(s)
        re_num = float(re_part)
        im_num = float(im_part)
        if math.isfinite(re_num) and math.isfinite(im_num):
            return {"ok": True, "re": re_num, "im": im_num}
    except (LiteralError, ValueError, OverflowError, TypeError):
        pass
    try:
        v = float(evaluate_expression(s, {}))
        if math.isfinite(v):
            return {"ok": True, "re": v, "im": 0.0}
    except Exception:
        pass
    return {"ok": False, "reason": f"cannot read numeric value from '{s}'"}


def approx_complex_of(result):
    if isinstance(result, (str, int, float)) and not isinstance(result, bool):
        return _approx_from_text(result)
    if not isinstance(result, dict):
        return {"ok": False, "reason": "not a numeric result"}
    if "approx" in result and result["approx"] is not None:
        approx = result["approx"]
        if isinstance(approx, (int, float)) and not isinstance(approx, bool):
            v = float(approx)
            if math.isfinite(v):
                return {"ok": True, "re": v, "im": 0.0}
            return {"ok": False, "reason": "non-finite approx"}
        if isinstance(approx, dict) and "re" in approx and "im" in approx:
            re_part = _approx_from_text(approx["re"])
            im_part = _approx_from_text(approx["im"])
            if re_part["ok"] and im_part["ok"]:
                return {"ok": True, "re": re_part["re"], "im": im_part["re"]}
    if "re" in result and "im" in result and _is_scalar_result(result):
        re_part = _approx_from_text(result["re"])
        im_part = _approx_from_text(result["im"])
        if re_part["ok"] and im_part["ok"]:
            return {"ok": True, "re": re_part["re"], "im": im_part["re"]}
    for aspect in ("value", "decimal", "exact", "display"):
        text = result_text(result, aspect)
        if text is not None:
            parsed = _approx_from_text(text)
            if parsed["ok"]:
                return parsed
    return {"ok": False, "reason": "no numeric value in result"}


def _close_scaled(actual: float, expected: float, tolerance: float) -> bool:
    return math.isfinite(actual) and abs(actual - expected) <= tolerance * max(1.0, abs(expected))


def _close_complex(actual: dict, expected: dict, tolerance: float) -> bool:
    return _close_scaled(actual["re"], expected["re"], tolerance) and _close_scaled(actual["im"], expected["im"], tolerance)


def _deep_equal(a, b) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b or (isinstance(a, float) and isinstance(b, float) and math.isnan(a) and math.isnan(b))
    if isinstance(a, list) or isinstance(b, list):
        return isinstance(a, list) and isinstance(b, list) and len(a) == len(b) and all(_deep_equal(x, y) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return set(a.keys()) == set(b.keys()) and all(_deep_equal(a[k], b[k]) for k in a)
    return type(a) is type(b) and a == b


def _literal_of(value):
    if isinstance(value, bool):
        raise LiteralError("not a numeric literal")
    if isinstance(value, int):
        return Fraction(value), Fraction(0)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise LiteralError("non-finite number")
        return parse_complex_literal(str(value))
    if isinstance(value, str):
        return parse_complex_literal(value)
    if isinstance(value, dict) and "re" in value and "im" in value:
        re_text = _as_text(value["re"])
        im_text = _as_text(value["im"])
        if re_text is None or im_text is None:
            raise LiteralError("complex parts must be numbers or strings")
        return parse_number_literal(re_text), parse_number_literal(im_text)
    if isinstance(value, dict):
        text = result_text(value, "exact")
        if text is None:
            text = result_text(value, "value")
        if text is not None:
            return parse_complex_literal(text)
    raise LiteralError("not a numeric literal")


def _literal_key(value) -> str:
    re_part, im_part = _literal_of(value)
    return f"{re_part.numerator}/{re_part.denominator},{im_part.numerator}/{im_part.denominator}"


def _expand_object_map(obj: dict):
    keys = list(obj.keys())
    if not keys:
        return {"ok": False, "reason": "no variables in solution set"}
    assignments = [{}]
    for key in keys:
        raw = obj[key]
        values = raw if isinstance(raw, list) else [raw]
        if not values:
            return {"ok": False, "reason": f"no values for '{key}'"}
        next_assignments = []
        for base in assignments:
            for value in values:
                item = dict(base)
                item[key] = value
                next_assignments.append(item)
        assignments = next_assignments
    return {"ok": True, "assignments": assignments}


def _normalize_solutions(value):
    if isinstance(value, list):
        assignments = []
        for item in value:
            if isinstance(item, dict):
                expanded = _expand_object_map(item)
                if not expanded["ok"]:
                    return expanded
                assignments.extend(expanded["assignments"])
            elif isinstance(item, str) and "=" in item:
                assignment = {}
                parts = [p.strip() for p in item.split(",") if p.strip()]
                valid = True
                for part in parts:
                    m = re.match(r"^([A-Za-z_]\w*)\s*=\s*(.+)$", part)
                    if not m:
                        valid = False
                        break
                    assignment[m.group(1)] = m.group(2).strip()
                if not valid:
                    return {"ok": False, "reason": f"unrecognized solution entry '{item}'"}
                assignments.append(assignment)
            elif isinstance(item, (str, int, float)) and not isinstance(item, bool):
                assignments.append({"x": item})
            else:
                return {"ok": False, "reason": "unrecognized solution entry"}
        return {"ok": True, "assignments": assignments}
    if isinstance(value, dict):
        if "solutions" in value and value["solutions"] is not None:
            return _normalize_solutions(value["solutions"])
        if "roots" in value and value["roots"] is not None:
            return _normalize_solutions(value["roots"])
        if "value" in value and isinstance(value["value"], (list, dict)):
            return _normalize_solutions(value["value"])
        keys = [k for k in value.keys() if k not in ("kind", "steps", "latex", "display", "method", "notes", "warnings")]
        if not keys:
            return {"ok": False, "reason": "no solutions in result"}
        return _expand_object_map({k: value[k] for k in keys})
    return {"ok": False, "reason": "unrecognized solution set"}


def _assignment_key(assignment: dict):
    keys = sorted(assignment.keys())
    parts = []
    for key in keys:
        try:
            parts.append(f"{key}={_literal_key(assignment[key])}")
        except (LiteralError, ValueError, TypeError) as exc:
            return {"ok": False, "reason": f"solution {key} is not a numeric literal: {exc}"}
    return {"ok": True, "key": ";".join(parts), "vars": ",".join(keys)}


def match_solutions_exact(actual, expected):
    a = _normalize_solutions(actual)
    if not a["ok"]:
        return {"pass": False, "reason": f"actual solutions: {a['reason']}"}
    e = _normalize_solutions(expected)
    if not e["ok"]:
        return {"pass": False, "reason": f"expected solutions: {e['reason']}"}
    counts = {}
    for assignment in a["assignments"]:
        k = _assignment_key(assignment)
        if not k["ok"]:
            return {"pass": False, "reason": k["reason"]}
        full = f"{k['vars']}|{k['key']}"
        counts[full] = counts.get(full, 0) + 1
    expected_counts = {}
    for assignment in e["assignments"]:
        k = _assignment_key(assignment)
        if not k["ok"]:
            return {"pass": False, "reason": k["reason"]}
        full = f"{k['vars']}|{k['key']}"
        expected_counts[full] = expected_counts.get(full, 0) + 1
    missing = [key for key, count in expected_counts.items() if counts.get(key, 0) < count]
    extra = [key for key, count in counts.items() if count > expected_counts.get(key, 0)]
    if missing or extra:
        bits = []
        if missing:
            bits.append("missing " + " and ".join(missing))
        if extra:
            bits.append("unexpected " + " and ".join(extra))
        return {"pass": False, "reason": f"solution set mismatch ({'; '.join(bits)})"}
    return {"pass": True}


def _approx_assignment(assignment: dict):
    keys = sorted(assignment.keys())
    values = {}
    for key in keys:
        approx = _approx_from_text(assignment[key])
        if not approx["ok"]:
            return {"ok": False, "reason": f"solution {key}: {approx['reason']}"}
        values[key] = approx
    return {"ok": True, "keys": keys, "values": values}


def match_solutions_approx(actual, expected, tolerance: float):
    a = _normalize_solutions(actual)
    if not a["ok"]:
        return {"pass": False, "reason": f"actual solutions: {a['reason']}"}
    e = _normalize_solutions(expected)
    if not e["ok"]:
        return {"pass": False, "reason": f"expected solutions: {e['reason']}"}
    actuals = []
    for assignment in a["assignments"]:
        parsed = _approx_assignment(assignment)
        if not parsed["ok"]:
            return {"pass": False, "reason": f"actual {parsed['reason']}"}
        actuals.append(parsed)
    expecteds = []
    for assignment in e["assignments"]:
        parsed = _approx_assignment(assignment)
        if not parsed["ok"]:
            return {"pass": False, "reason": f"expected {parsed['reason']}"}
        expecteds.append(parsed)
    if len(actuals) != len(expecteds):
        return {"pass": False, "reason": f"expected {len(expecteds)} solution(s), got {len(actuals)}"}
    used = [False] * len(actuals)
    for want in expecteds:
        found = False
        for i, got in enumerate(actuals):
            if used[i] or want["keys"] != got["keys"]:
                continue
            if all(_close_complex(got["values"][key], want["values"][key], tolerance) for key in want["keys"]):
                used[i] = True
                found = True
                break
        if not found:
            want_text = ", ".join(
                f"{k}={want['values'][k]['re']}{'+' if want['values'][k]['im'] >= 0 else ''}{want['values'][k]['im']}i"
                for k in want["keys"]
            )
            return {"pass": False, "reason": f"no actual solution matches {want_text} within {tolerance}"}
    return {"pass": True}


def _extract_matrix(actual):
    if isinstance(actual, list):
        return actual
    if isinstance(actual, dict):
        for key in ("matrix", "value", "entries", "rows"):
            if isinstance(actual.get(key), list):
                return actual[key]
    return None


def _match_matrix(actual, matcher):
    matrix = _extract_matrix(actual)
    if matrix is None:
        return {"pass": False, "reason": "result does not contain a matrix"}
    expected = matcher["matrix"]
    if len(matrix) != len(expected):
        return {"pass": False, "reason": f"matrix has {len(matrix)} row(s); expected {len(expected)}"}
    tolerance = matcher.get("tolerance")
    approximate = tolerance is not None
    for r, expected_row in enumerate(expected):
        if not isinstance(matrix[r], list) or len(matrix[r]) != len(expected_row):
            return {"pass": False, "reason": f"matrix row {r} has wrong length"}
        for c, want in enumerate(expected_row):
            got = matrix[r][c]
            if approximate:
                ga = _approx_from_text(got)
                wa = _approx_from_text(want)
                if not ga["ok"] or not wa["ok"] or not _close_complex(ga, wa, tolerance):
                    return {"pass": False, "reason": f"matrix[{r}][{c}]: expected {want}, got {got}"}
            else:
                try:
                    gk = _literal_key(got)
                    wk = _literal_key(want)
                except (LiteralError, ValueError, TypeError) as exc:
                    return {"pass": False, "reason": f"matrix[{r}][{c}]: {exc}"}
                if gk != wk:
                    return {"pass": False, "reason": f"matrix[{r}][{c}]: expected {want}, got {got}"}
    return {"pass": True}


def _match_literal_list(actual, expected, ordered: bool, label: str, options=None):
    options = options or {}
    items = actual
    if isinstance(actual, dict):
        for key in ("value", "list", "set", "items"):
            if isinstance(actual.get(key), list):
                items = actual[key]
                break
    if not isinstance(items, list):
        return {"pass": False, "reason": f"result is not a {label}"}
    if len(items) != len(expected):
        return {"pass": False, "reason": f"{label} has {len(items)} item(s); expected {len(expected)}"}
    if ordered and any(isinstance(entry, dict) for entry in expected):
        for i, want in enumerate(expected):
            if isinstance(want, dict):
                res = match_result(items[i], want, options)
                if not res["pass"]:
                    return {"pass": False, "reason": f"{label}[{i}]: {res.get('reason', res['failures'][0])}"}
                continue
            try:
                if _literal_key(items[i]) != _literal_key(want):
                    return {"pass": False, "reason": f"{label}[{i}]: expected {want}, got {items[i]}"}
            except (LiteralError, ValueError, TypeError) as exc:
                return {"pass": False, "reason": f"{label}[{i}]: {exc}"}
        return {"pass": True}
    keys = []
    for item in items:
        try:
            keys.append(_literal_key(item))
        except (LiteralError, ValueError, TypeError) as exc:
            return {"pass": False, "reason": f"{label}: {exc}"}
    want_keys = []
    for item in expected:
        try:
            want_keys.append(_literal_key(item))
        except (LiteralError, ValueError, TypeError) as exc:
            return {"pass": False, "reason": f"{label}: {exc}"}
    if ordered:
        for i, (got, want) in enumerate(zip(keys, want_keys)):
            if got != want:
                return {"pass": False, "reason": f"{label}[{i}]: expected {expected[i]}, got {items[i]}"}
        return {"pass": True}
    remaining = list(keys)
    for item, key in zip(expected, want_keys):
        if key not in remaining:
            return {"pass": False, "reason": f"{label} is missing {item}"}
        remaining.remove(key)
    if remaining:
        return {"pass": False, "reason": f"{label} has unexpected item ({remaining[0]})"}
    return {"pass": True}


def _integer_text_of(actual):
    text = result_text(actual, "exact")
    if text is None:
        text = result_text(actual, "value")
    if text is None:
        text = result_text(actual, "decimal")
    if text is None:
        raise LiteralError("result has no integer value")
    value = parse_number_literal(text)
    if value.denominator != 1:
        raise LiteralError(f"value '{text}' is not an integer")
    return str(value.numerator)


def _is_empty_actual(actual) -> bool:
    if actual is None:
        return True
    if isinstance(actual, str):
        return actual.strip() == ""
    if isinstance(actual, list):
        return len(actual) == 0
    if isinstance(actual, dict):
        for key in ("value", "display", "exact", "decimal"):
            if key in actual and actual[key] is not None:
                return _is_empty_actual(actual[key])
        return len(actual) == 0
    return False


def match_result(actual, matcher, options=None):
    options = options or {}
    failures = []

    def fail(message: str):
        failures.append(message)

    def finish():
        out = {"pass": len(failures) == 0, "failures": failures}
        if failures:
            out["reason"] = failures[0]
        return out

    if not isinstance(matcher, dict):
        if isinstance(matcher, bool):
            got = actual.get("value", actual) if isinstance(actual, dict) and "value" in actual else actual
            if got is not matcher:
                fail(f"expected {matcher}, got {actual!r}")
            return finish()
        if isinstance(matcher, (int, float)):
            ga = approx_complex_of(actual)
            if not ga["ok"] or not _close_scaled(ga["re"], float(matcher), 1e-12):
                fail(f"expected {matcher}, got {actual!r}")
            return finish()
        if isinstance(matcher, str):
            text = result_text(actual, "value")
            if text is None and isinstance(actual, str):
                text = actual
            if text is None:
                fail(f"expected '{matcher}', result has no text value")
                return finish()
            try:
                if _literal_key(text) != _literal_key(matcher):
                    fail(f"expected {matcher}, got {text}")
            except (LiteralError, ValueError, TypeError):
                if canonical_text(text) != canonical_text(matcher):
                    fail(f"expected {matcher}, got {text}")
            return finish()
        fail("matcher must be an object or literal")
        return finish()

    tolerance = matcher.get("tolerance", options.get("tolerance", 1e-9))
    matched_something = False

    for key, spec in matcher.items():
        if key in MODIFIER_KEYS:
            continue
        matched_something = True
        if key == "exact":
            text = result_text(actual, "exact")
            if text is None:
                fail(f"expected exact value {spec}, result has none")
            else:
                try:
                    if _literal_key(text) != _literal_key(spec):
                        fail(f"exact value: expected {spec}, got {text}")
                except (LiteralError, ValueError, TypeError) as exc:
                    fail(f"exact value '{text}' is not a numeric literal ({exc})")
        elif key == "decimal":
            text = result_text(actual, "decimal")
            if text is None:
                fail(f"expected decimal value {spec}, result has none")
            else:
                try:
                    if _literal_key(text) != _literal_key(spec):
                        fail(f"decimal value: expected {spec}, got {text}")
                except (LiteralError, ValueError, TypeError) as exc:
                    fail(f"decimal value '{text}' is not a numeric literal ({exc})")
        elif key == "value":
            text = result_text(actual, "value")
            if text is None:
                fail(f"expected value '{spec}', result has none")
            elif canonical_text(text) != canonical_text(spec):
                fail(f"value: expected '{spec}', got '{text}'")
        elif key == "string":
            text = result_text(actual, "value")
            if text is None and isinstance(actual, str):
                text = actual
            if text != spec:
                fail(f"string: expected '{spec}', got '{text}'")
        elif key == "approx":
            if isinstance(spec, bool) or not isinstance(spec, (int, float)) or not math.isfinite(float(spec)):
                fail("approx matcher needs a finite number")
            else:
                got = approx_complex_of(actual)
                if not got["ok"]:
                    fail(f"approx: {got['reason']}")
                elif abs(got["im"]) > tolerance * max(1.0, abs(float(spec))):
                    fail(f"approx: expected real {spec}, got {got['re']}+{got['im']}i")
                elif not _close_scaled(got["re"], float(spec), tolerance):
                    fail(f"approx: expected {spec} ± {tolerance}, got {got['re']}")
        elif key == "approxComplex":
            want = _approx_from_text(spec)
            got = approx_complex_of(actual)
            if not want["ok"]:
                fail(f"approxComplex matcher is invalid: {want['reason']}")
            elif not got["ok"]:
                fail(f"approxComplex: {got['reason']}")
            elif not _close_complex(got, want, tolerance):
                fail(f"approxComplex: expected {want['re']}+{want['im']}i ± {tolerance}, got {got['re']}+{got['im']}i")
        elif key == "solutions":
            res = match_solutions_exact(actual, spec)
            if not res["pass"]:
                fail(res["reason"])
        elif key == "solutionsApprox":
            res = match_solutions_approx(actual, spec, tolerance)
            if not res["pass"]:
                fail(res["reason"])
        elif key in ("expression", "expressionUpToConstant"):
            text = result_text(actual, "value")
            if text is None:
                text = result_text(actual, "display")
            if text is None and isinstance(actual, str):
                text = actual
            if text is None or not str(text).strip():
                fail(f"{key}: result has no expression text")
            elif re.search(r"\[object |\bundefined\b|\bNaN\b|\bnull\b", str(text)):
                fail(f"{key}: result contains a placeholder ({text})")
            else:
                res = equivalent_expressions(spec, str(text), {
                    "variable": matcher.get("variable"),
                    "upToConstant": key == "expressionUpToConstant",
                    "tolerance": max(1e-9, matcher.get("tolerance", options.get("expressionTolerance", 1e-7))),
                })
                if not res["ok"]:
                    fail(f"{key}: {res['reason']}")
        elif key == "matrix":
            res = _match_matrix(actual, matcher)
            if not res["pass"]:
                fail(res["reason"])
        elif key in ("set", "list"):
            res = _match_literal_list(actual, spec, key == "list", key, {**options, "tolerance": tolerance})
            if not res["pass"]:
                fail(res["reason"])
        elif key == "fields":
            if not isinstance(actual, dict):
                fail("fields: result is not an object")
            else:
                for field, sub in spec.items():
                    if field not in actual:
                        fail(f"field '{field}' is missing")
                        continue
                    res = match_result(actual[field], sub, {**options, "tolerance": tolerance})
                    if not res["pass"]:
                        for msg in res["failures"]:
                            fail(f"field '{field}': {msg}")
        elif key == "anyOf":
            reasons = []
            ok = False
            for sub in spec:
                res = match_result(actual, sub, {**options, "tolerance": tolerance})
                if res["pass"]:
                    ok = True
                    break
                reasons.append(res["failures"][0] if res["failures"] else "no match")
            if not ok:
                fail(f"no alternative matched ({' | '.join(reasons)})")
        elif key == "allOf":
            for sub in spec:
                res = match_result(actual, sub, {**options, "tolerance": tolerance})
                if not res["pass"]:
                    for msg in res["failures"]:
                        fail(msg)
        elif key == "not":
            res = match_result(actual, spec, {**options, "tolerance": tolerance})
            if res["pass"]:
                fail(f"negated matcher unexpectedly matched: {json.dumps(spec, sort_keys=True)}")
        elif key == "equals":
            if not _deep_equal(actual, spec):
                fail(f"expected {json.dumps(spec)}, got {json.dumps(actual)}")
        elif key == "empty":
            if _is_empty_actual(actual) != spec:
                fail(f"expected empty={spec}, got {actual!r}")
        elif key == "intDigits":
            try:
                digits = len(_integer_text_of(actual).lstrip("-"))
                if digits != spec:
                    fail(f"intDigits: expected {spec} digits, got {digits}")
            except (LiteralError, ValueError, TypeError) as exc:
                fail(f"intDigits: {exc}")
        elif key == "intPrefix":
            try:
                text = _integer_text_of(actual)
                if not text.startswith(str(spec)):
                    fail(f"intPrefix: expected prefix {spec}, got {text[:len(str(spec))]}")
            except (LiteralError, ValueError, TypeError) as exc:
                fail(f"intPrefix: {exc}")
        elif key == "intSuffix":
            try:
                text = _integer_text_of(actual)
                if not text.endswith(str(spec)):
                    fail(f"intSuffix: expected suffix {spec}, got {text[-len(str(spec)):]}")
            except (LiteralError, ValueError, TypeError) as exc:
                fail(f"intSuffix: {exc}")
        elif key == "scientific":
            text = result_text(actual, matcher.get("aspect", "value")) or display_text_of(actual) or ""
            if is_scientific_text(text) != spec:
                fail(f"scientific: expected {spec} for '{text}'")
        elif key == "engineering":
            text = result_text(actual, matcher.get("aspect", "value")) or display_text_of(actual) or ""
            if is_engineering_text(text) != spec:
                fail(f"engineering: expected {spec} for '{text}'")
        elif key == "sigFigs":
            text = result_text(actual, matcher.get("aspect", "value")) or display_text_of(actual) or ""
            count = count_significant_digits(text)
            if count != spec:
                fail(f"sigFigs: expected {spec} significant digits, got {count} in '{text}'")
        elif key in ("prefix", "suffix"):
            raw = result_text(actual, matcher.get("aspect", "value")) or display_text_of(actual) or ""
            hay = canonical_text(raw)
            needle = canonical_text(spec)
            if key == "prefix" and not hay.startswith(needle):
                fail(f"prefix: '{raw}' does not start with '{spec}'")
            if key == "suffix" and not hay.endswith(needle):
                fail(f"suffix: '{raw}' does not end with '{spec}'")
        elif key == "minLength":
            raw = result_text(actual, matcher.get("aspect", "value")) or display_text_of(actual) or ""
            if len(raw) < spec:
                fail(f"minLength: '{raw[:24]}...' has {len(raw)} characters, expected at least {spec}")
        elif key == "regex":
            raw = result_text(actual, matcher.get("aspect", "value")) or display_text_of(actual) or ""
            if not re.search(spec, raw):
                fail(f"regex: '{raw}' does not match /{spec}/")
        else:
            fail(f"unknown matcher key '{key}'")
    if not matched_something:
        fail("matcher has no conditions")
    return finish()


def collect_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return ""
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, list):
        return "\n".join(t for t in (collect_text(v) for v in value) if t)
    if isinstance(value, dict):
        return "\n".join(t for t in (collect_text(v) for v in value.values()) if t)
    return ""


def _step_plain_text(step) -> str:
    if isinstance(step, str):
        return step
    if isinstance(step, (int, float)) and not isinstance(step, bool):
        return str(step)
    if isinstance(step, dict):
        parts = []
        for key, value in step.items():
            if re.fullmatch(r"latex|tex|mathml|katex", key, re.IGNORECASE):
                continue
            text = collect_text(value)
            if text:
                parts.append(text)
        return " ".join(parts)
    return ""


def match_steps(response, spec=None):
    spec = spec or {}
    failures = []
    steps = None
    if isinstance(response, dict):
        steps = response.get("steps")
        if steps is None and isinstance(response.get("result"), dict):
            steps = response["result"].get("steps")
    required = spec.get("required", True) is not False
    if steps is None:
        if required:
            failures.append("steps are missing")
        return {"pass": len(failures) == 0, "failures": failures}
    if not isinstance(steps, list):
        return {"pass": False, "failures": ["steps must be an array"]}
    min_count = spec.get("minCount", 1 if required else 0)
    if len(steps) < min_count:
        failures.append(f"expected at least {min_count} step(s), got {len(steps)}")
    for i, step in enumerate(steps):
        text = _step_plain_text(step)
        if not text.strip():
            failures.append(f"step {i + 1} has no readable text")
        if spec.get("noRawLatex") and re.search(r"\\[A-Za-z]+", text):
            failures.append(f"step {i + 1} contains raw LaTeX in plain text: {text[:80]}")
    if spec.get("contains"):
        joined = "\n".join(_step_plain_text(step) for step in steps)
        for needle in spec["contains"]:
            if needle not in joined:
                failures.append(f"steps do not mention '{needle}'")
    return {"pass": len(failures) == 0, "failures": failures}


def match_error(response, spec=None):
    spec = spec or {}
    failures = []
    if not isinstance(response, dict) or response.get("ok") is not False:
        return {"pass": False, "failures": ["expected an error response with ok:false"]}
    err = response.get("error")
    if not isinstance(err, dict):
        return {"pass": False, "failures": ["response.error must be an object"]}
    code = err.get("code")
    message = err.get("message")
    if not isinstance(code, str) or not code.strip():
        failures.append("error.code must be a non-empty string")
    if spec.get("allowEmptyMessage") is not True and (not isinstance(message, str) or not message.strip()):
        failures.append("error.message must be a non-empty string")
    if "code" in spec:
        codes = spec["code"] if isinstance(spec["code"], list) else [spec["code"]]
        if code not in codes:
            failures.append(f"error code: expected {' or '.join(codes)}, got {code}")
    if "position" in spec:
        if err.get("position") != spec["position"]:
            failures.append(f"error position: expected {spec['position']}, got {err.get('position')}")
    if spec.get("messageIncludes"):
        text = message if isinstance(message, str) else ""
        for needle in spec["messageIncludes"]:
            if needle not in text:
                failures.append(f"error message does not include '{needle}'")
    if spec.get("messagePattern"):
        text = message if isinstance(message, str) else ""
        if not re.search(spec["messagePattern"], text):
            failures.append(f"error message does not match /{spec['messagePattern']}/")
    return {"pass": len(failures) == 0, "failures": failures}


def match_expectation(response, expect, options=None):
    failures = []
    if "result" in expect:
        res = match_result(response.get("result"), expect["result"], options or {})
        if not res["pass"]:
            failures.extend(res["failures"])
    if "steps" in expect:
        res = match_steps(response, expect["steps"])
        if not res["pass"]:
            failures.extend(res["failures"])
    if "notContainsResult" in expect:
        result_only = collect_text(response.get("result"))
        for needle in expect["notContainsResult"]:
            if needle in result_only:
                failures.append(f"result must not contain '{needle}'")
    if "contains" in expect or "notContains" in expect:
        steps = response.get("steps")
        if steps is None and isinstance(response.get("result"), dict):
            steps = response["result"].get("steps")
        haystack = "\n".join([collect_text(response.get("result")), collect_text(steps)])
        for needle in expect.get("contains", []):
            if needle not in haystack:
                failures.append(f"result does not contain '{needle}'")
        for needle in expect.get("notContains", []):
            if needle in haystack:
                failures.append(f"result must not contain '{needle}'")
    return {"pass": len(failures) == 0, "failures": failures}
