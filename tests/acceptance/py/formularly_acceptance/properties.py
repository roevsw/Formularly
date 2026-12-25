"""Deterministic property checks mirroring js/properties.js."""

from __future__ import annotations

import math
import time
from fractions import Fraction

from .rat import parse_number_literal, parse_complex_literal
from .expr import parse_expression, evaluate_ast, ExprError
from .compare import result_text, approx_complex_of, is_plain_object

__all__ = ["xorshift32", "rand_int", "rand_non_zero", "run_property"]


def xorshift32(seed: int):
    state = (int(seed) & 0xFFFFFFFF) or 0x9E3779B9

    def next_value():
        nonlocal state
        state ^= (state << 13) & 0xFFFFFFFF
        state ^= state >> 17
        state ^= (state << 5) & 0xFFFFFFFF
        state &= 0xFFFFFFFF
        return state

    return next_value


def rand_int(rng, low: int, high: int) -> int:
    return low + (rng() % (high - low + 1))


def rand_non_zero(rng, low: int, high: int) -> int:
    while True:
        value = rand_int(rng, low, high)
        if value != 0:
            return value


class PropertyFailure(Exception):
    def __init__(self, message, context=None, adapter_code=None):
        super().__init__(message)
        self.context = context
        self.adapter_code = adapter_code


class _Context:
    def __init__(self):
        self.requests = 0


def _request(adapter, context: _Context, req: dict) -> dict:
    context.requests += 1
    request_obj = {"op": req["op"], "input": req.get("input"), "options": req.get("options", {})}
    try:
        response = adapter(request_obj)
    except Exception as exc:  # noqa: BLE001
        raise PropertyFailure(f"adapter threw: {type(exc).__name__}: {exc}", request_obj) from exc
    if not isinstance(response, dict) or not isinstance(response.get("ok"), bool):
        raise PropertyFailure("adapter returned an invalid response envelope", request_obj)
    if not response["ok"]:
        err = response.get("error") if isinstance(response.get("error"), dict) else {}
        code = err.get("code")
        raise PropertyFailure(f"adapter error {code or 'unknown'}: {err.get('message', '')}", request_obj, adapter_code=code)
    return response


def _exact_text(response, context=None) -> str:
    text = result_text(response.get("result"), "exact")
    if text is None:
        text = result_text(response.get("result"), "value")
    if text is None:
        raise PropertyFailure("result has no exact/value text", {"result": response.get("result")})
    return text


def _exact_rational(response) -> Fraction:
    text = _exact_text(response)
    try:
        return parse_number_literal(text)
    except Exception as exc:  # noqa: BLE001
        raise PropertyFailure(f"result '{text}' is not an exact number literal", {"text": text}) from exc


def _approx_of(response):
    approx = approx_complex_of(response.get("result"))
    if not approx["ok"]:
        raise PropertyFailure(f"result has no numeric value: {approx['reason']}", {"result": response.get("result")})
    return approx


def _assert_close(actual, expected, tolerance, message):
    if not math.isfinite(actual) or abs(actual - expected) > tolerance * max(1.0, abs(expected)):
        raise PropertyFailure(f"{message}: expected {expected}, got {actual}", {"expected": expected, "actual": actual, "tolerance": tolerance})


def _polynomial_string(coefficients, variable="x"):
    out = ""
    degree = len(coefficients) - 1
    for i, coeff in enumerate(coefficients):
        if coeff == 0:
            continue
        power = degree - i
        abs_c = abs(coeff)
        if power == 0:
            term = str(abs_c)
        elif power == 1:
            term = variable if abs_c == 1 else f"{abs_c}{variable}"
        else:
            term = f"{variable}^{power}" if abs_c == 1 else f"{abs_c}{variable}^{power}"
        if not out:
            out = f"-{term}" if coeff < 0 else term
        else:
            out += f"-{term}" if coeff < 0 else f"+{term}"
    return out or "0"


def _extract_matrix(result):
    if isinstance(result, list):
        return result
    if isinstance(result, dict):
        for key in ("matrix", "value", "rows", "entries"):
            if isinstance(result.get(key), list):
                return result[key]
    return None


def _normalize_for_property(result):
    if isinstance(result, list):
        return {"ok": True, "assignments": [a for a in result if isinstance(a, dict)]}
    if isinstance(result, dict):
        if "solutions" in result and result["solutions"] is not None:
            return _normalize_for_property(result["solutions"])
        keys = [k for k in result if k not in ("kind", "steps", "latex", "display")]
        if len(keys) == 1 and isinstance(result[keys[0]], list):
            return {"ok": True, "assignments": [{keys[0]: v} for v in result[keys[0]]]}
        if keys and all(not isinstance(result[k], (list, dict)) for k in keys):
            return {"ok": True, "assignments": [{k: result[k] for k in keys}]}
    return {"ok": False, "reason": "unrecognized solution shape"}


def _rational_add_commutes(adapter, spec, rng, context):
    for _ in range(spec["iterations"]):
        a = Fraction((rng() % 19) - 9, rand_int(rng, 1, 9))
        b = Fraction((rng() % 19) - 9, rand_int(rng, 1, 9))
        expected = a + b
        r1 = _request(adapter, context, {"op": "evaluate", "input": f"({a}) + ({b})", "options": {"exact": True}})
        r2 = _request(adapter, context, {"op": "evaluate", "input": f"({b}) + ({a})", "options": {"exact": True}})
        v1 = _exact_rational(r1)
        v2 = _exact_rational(r2)
        if v1 != expected or v2 != expected:
            raise PropertyFailure(f"fraction sum mismatch: expected {expected}, got {v1} and {v2}", {"a": str(a), "b": str(b)})


def _rational_field_laws(adapter, spec, rng, context):
    for _ in range(spec["iterations"]):
        a = Fraction((rng() % 13) - 6, rand_int(rng, 1, 7))
        b = Fraction((rng() % 13) - 6, rand_int(rng, 1, 7))
        c = Fraction((rng() % 13) - 6, rand_int(rng, 1, 7))
        expected_assoc = (a + b) + c
        r_assoc = _request(adapter, context, {"op": "evaluate", "input": f"(({a}) + ({b})) + ({c})", "options": {"exact": True}})
        if _exact_rational(r_assoc) != expected_assoc:
            raise PropertyFailure(f"associativity failed for {a}, {b}, {c}", {"expected": str(expected_assoc)})
        expected_dist = a * (b + c)
        r_dist = _request(adapter, context, {"op": "evaluate", "input": f"({a}) * (({b}) + ({c}))", "options": {"exact": True}})
        if _exact_rational(r_dist) != expected_dist:
            raise PropertyFailure(f"distributivity failed for {a}, {b}, {c}", {"expected": str(expected_dist)})


def _decimal_sum_exact(adapter, spec, rng, context):
    for _ in range(spec["iterations"]):
        places_a = rand_int(rng, 1, 4)
        places_b = rand_int(rng, 1, 4)
        a_int = rand_int(rng, -9999, 9999)
        b_int = rand_int(rng, -9999, 9999)
        a_text = f"{a_int / 10 ** places_a:.{places_a}f}"
        b_text = f"{b_int / 10 ** places_b:.{places_b}f}"
        expected = parse_number_literal(a_text) + parse_number_literal(b_text)
        response = _request(adapter, context, {"op": "evaluate", "input": f"({a_text}) + ({b_text})", "options": {"exact": True}})
        got = _exact_rational(response)
        if got != expected:
            raise PropertyFailure(f"decimal sum mismatch: {a_text} + {b_text} expected {expected}, got {got}", {"input": f"({a_text}) + ({b_text})"})


def _trig_pythagorean(adapter, spec, rng, context):
    for _ in range(spec["iterations"]):
        angle = rand_int(rng, -720, 720)
        response = _request(adapter, context, {
            "op": "evaluate", "input": f"sin({angle})^2 + cos({angle})^2", "options": {"angleMode": "deg", "exact": False},
        })
        value = _approx_of(response)
        _assert_close(value["re"], 1.0, 1e-9, f"sin^2+cos^2 at {angle} deg")


def _log_exp_roundtrip(adapter, spec, rng, context):
    for _ in range(spec["iterations"]):
        x = rand_int(rng, 5, 2000) / 100
        r1 = _request(adapter, context, {"op": "evaluate", "input": f"exp(ln({x}))", "options": {"exact": False}})
        _assert_close(_approx_of(r1)["re"], x, 1e-9, f"exp(ln({x}))")
        y = rand_int(rng, -500, 500) / 100
        r2 = _request(adapter, context, {"op": "evaluate", "input": f"ln(exp({y}))", "options": {"exact": False}})
        _assert_close(_approx_of(r2)["re"], y, 1e-9, f"ln(exp({y}))")


def _base_roundtrip(adapter, spec, rng, context):
    for _ in range(spec["iterations"]):
        n = rng() & 0xFFFFFFFF
        to_hex = _request(adapter, context, {"op": "convertBase", "input": str(n), "options": {"from": "dec", "to": "hex"}})
        hex_text = str(result_text(to_hex.get("result"), "value") or "").strip()
        if hex_text.lower().startswith("0x"):
            hex_text = hex_text[2:]
        hex_text = hex_text.upper()
        expected_hex = format(n, "X")
        if hex_text != expected_hex:
            raise PropertyFailure(f"dec→hex mismatch for {n}: expected {expected_hex}, got {hex_text}", {"n": n})
        back = _request(adapter, context, {"op": "convertBase", "input": f"0x{hex_text}", "options": {"from": "hex", "to": "dec"}})
        dec_text = str(result_text(back.get("result"), "value") or "").strip()
        try:
            dec_value = parse_number_literal(dec_text)
        except Exception as exc:  # noqa: BLE001
            raise PropertyFailure(f"hex→dec result '{dec_text}' is not an integer literal", {"n": n}) from exc
        if dec_value != Fraction(n):
            raise PropertyFailure(f"hex→dec mismatch for {hex_text}: expected {n}, got {dec_text}", {"n": n})
        low = n & 0xFFFF
        to_bin = _request(adapter, context, {"op": "convertBase", "input": str(low), "options": {"from": "dec", "to": "bin"}})
        bin_text = str(result_text(to_bin.get("result"), "value") or "").strip()
        if bin_text.lower().startswith("0b"):
            bin_text = bin_text[2:]
        expected_bin = format(low, "b")
        if bin_text != expected_bin:
            raise PropertyFailure(f"dec→bin mismatch for {low}", {"n": low})


def _complex_norm(adapter, spec, rng, context):
    for _ in range(spec["iterations"]):
        a = rand_non_zero(rng, -9, 9)
        b = rand_non_zero(rng, -9, 9)
        a_text = f"({a})" if a < 0 else str(a)
        b_text = f"({b})" if b < 0 else str(b)
        expr = f"(({a_text})+({b_text})*i)*(({a_text})-({b_text})*i)"
        response = _request(adapter, context, {"op": "evaluate", "input": expr, "options": {"complex": True, "exact": True}})
        text = _exact_text(response)
        try:
            re_part, im_part = parse_complex_literal(text)
        except Exception as exc:  # noqa: BLE001
            raise PropertyFailure(f"complex result '{text}' is not a complex literal", {"expr": expr}) from exc
        expected = Fraction(a * a + b * b)
        if re_part != expected or im_part != 0:
            raise PropertyFailure(f"{expr}: expected {expected}, got {text}", {"expr": expr})
        abs_resp = _request(adapter, context, {"op": "evaluate", "input": f"abs(({a_text})+({b_text})*i)", "options": {"complex": True}})
        _assert_close(_approx_of(abs_resp)["re"], math.hypot(a, b), 1e-9, f"abs({a}+{b}i)")


def _matrix_inverse_identity(adapter, spec, rng, context):
    done = 0
    attempts = 0
    while done < spec["iterations"] and attempts < spec["iterations"] * 20:
        attempts += 1
        a = rand_int(rng, -4, 4)
        b = rand_int(rng, -4, 4)
        c = rand_int(rng, -4, 4)
        d = rand_int(rng, -4, 4)
        if a * d - b * c == 0:
            continue
        matrix = [[a, b], [c, d]]
        inv_resp = _request(adapter, context, {"op": "matrix", "input": None, "options": {"operation": "inverse", "a": matrix}})
        inv_matrix = _extract_matrix(inv_resp.get("result"))
        if inv_matrix is None:
            raise PropertyFailure("inverse result has no matrix", {"matrix": matrix})
        prod_resp = _request(adapter, context, {"op": "matrix", "input": None, "options": {"operation": "multiply", "a": matrix, "b": inv_matrix}})
        prod = _extract_matrix(prod_resp.get("result"))
        if prod is None or len(prod) != 2 or not isinstance(prod[0], list) or len(prod[0]) != 2:
            raise PropertyFailure("product result is not a 2x2 matrix", {"matrix": matrix})
        for r in range(2):
            for col in range(2):
                want = 1.0 if r == col else 0.0
                got = approx_complex_of(prod[r][col])
                if not got["ok"]:
                    raise PropertyFailure(f"product entry ({r},{col}) is not numeric", {"matrix": matrix})
                if abs(got["re"] - want) > 1e-9 or abs(got["im"]) > 1e-9:
                    raise PropertyFailure(f"A*A^-1 entry ({r},{col}) is {got['re']}, expected {want}", {"matrix": matrix})
        done += 1
    if done < spec["iterations"]:
        raise PropertyFailure("could not generate enough invertible matrices")


def _statistics_shift(adapter, spec, rng, context):
    for _ in range(spec["iterations"]):
        n = rand_int(rng, 4, 8)
        data = [rand_int(rng, -20, 20) for _ in range(n)]
        shift = rand_int(rng, -10, 10)
        shifted = [v + shift for v in data]
        mean_a = _request(adapter, context, {"op": "stat", "input": None, "options": {"operation": "mean", "data": data}})
        mean_b = _request(adapter, context, {"op": "stat", "input": None, "options": {"operation": "mean", "data": shifted}})
        sd_a = _request(adapter, context, {"op": "stat", "input": None, "options": {"operation": "std", "data": data, "sample": True}})
        sd_b = _request(adapter, context, {"op": "stat", "input": None, "options": {"operation": "std", "data": shifted, "sample": True}})
        ma = _approx_of(mean_a)["re"]
        mb = _approx_of(mean_b)["re"]
        _assert_close(mb, ma + shift, 1e-9, "mean shift")
        _assert_close(_approx_of(sd_b)["re"], _approx_of(sd_a)["re"], 1e-9, "standard deviation shift invariance")


def _regression_line_exact(adapter, spec, rng, context):
    for _ in range(spec["iterations"]):
        slope = rand_non_zero(rng, -9, 9)
        intercept = rand_int(rng, -9, 9)
        xs = [0, 1, 2, 3, 4, 5]
        ys = [slope * x + intercept for x in xs]
        response = _request(adapter, context, {
            "op": "stat", "input": None, "options": {"operation": "regression", "model": "linear", "xs": xs, "ys": ys},
        })
        result = response.get("result")
        if not isinstance(result, dict):
            raise PropertyFailure("regression result must be an object", {"result": result})
        for field, expected in (("slope", slope), ("intercept", intercept)):
            got = approx_complex_of(result.get(field))
            if not got["ok"]:
                raise PropertyFailure(f"regression {field} is not numeric", {"result": result})
            _assert_close(got["re"], expected, 1e-8, f"regression {field}")
        r_value = approx_complex_of(result.get("r"))
        if not r_value["ok"]:
            raise PropertyFailure("regression r is not numeric", {"result": result})
        _assert_close(abs(r_value["re"]), 1.0, 1e-8, "regression |r|")


def _quadratic_roots(adapter, spec, rng, context):
    done = 0
    while done < spec["iterations"]:
        r1 = rand_int(rng, -6, 6)
        r2 = rand_non_zero(rng, -6, 6)
        if r1 == r2:
            continue
        done += 1
        b = -(r1 + r2)
        c = r1 * r2
        equation = f"{_polynomial_string([1, b, c])} = 0"
        response = _request(adapter, context, {"op": "solve", "input": equation, "options": {"variable": "x", "domain": "complex"}})
        sols = _normalize_for_property(response.get("result"))
        if not sols["ok"]:
            raise PropertyFailure(f"solve result: {sols['reason']}", {"equation": equation})
        got_roots = [approx_complex_of(a.get("x")) for a in sols["assignments"]]
        if len(got_roots) != 2 or any(not g["ok"] for g in got_roots):
            raise PropertyFailure(f"expected two roots for {equation}, got {response.get('result')!r}", {"equation": equation})
        for want in (r1, r2):
            if not any(abs(g["re"] - want) <= 1e-8 * max(1.0, abs(want)) and abs(g["im"]) <= 1e-8 for g in got_roots):
                raise PropertyFailure(f"root {want} missing for {equation}", {"equation": equation, "got": got_roots})


def _integral_power(adapter, spec, rng, context):
    for n in range(0, 7):
        if n >= spec["iterations"]:
            break
        power = "1" if n == 0 else ("x" if n == 1 else f"x^{n}")
        response = _request(adapter, context, {
            "op": "integrate", "input": power, "options": {"variable": "x", "lower": "0", "upper": "1"},
        })
        _assert_close(_approx_of(response)["re"], 1.0 / (n + 1), 1e-8, f"integral of {power} on [0,1]")


def _derivative_polynomial(adapter, spec, rng, context):
    for _ in range(spec["iterations"]):
        a = rand_non_zero(rng, -5, 5)
        b = rand_int(rng, -5, 5)
        c = rand_int(rng, -5, 5)
        d = rand_int(rng, -5, 5)
        expression = _polynomial_string([a, b, c, d])
        response = _request(adapter, context, {"op": "differentiate", "input": expression, "options": {"variable": "x"}})
        text = result_text(response.get("result"), "value")
        if text is None:
            text = result_text(response.get("result"), "display")
        if text is None:
            raise PropertyFailure("derivative result has no expression text", {"expression": expression})
        try:
            actual_ast = parse_expression(str(text))
        except ExprError as exc:
            raise PropertyFailure(f"derivative '{text}' does not parse: {exc.message}", {"expression": expression}) from exc
        for x in (0.37, 0.91, 1.23, 2.11):
            expected = 3 * a * x * x + 2 * b * x + c
            try:
                got = evaluate_ast(actual_ast, {"x": x})
            except ExprError as exc:
                raise PropertyFailure(f"derivative '{text}' failed at x={x}: {exc.message}", {"expression": expression}) from exc
            _assert_close(got, expected, 1e-7, f"derivative of {expression} at x={x}")


def _distribution_inverse_roundtrip(adapter, spec, rng, context):
    probabilities = [0.05, 0.1, 0.25, 0.5, 0.75, 0.9, 0.95]
    for i in range(spec["iterations"]):
        which = i % 3
        if which == 0:
            distribution = "normal"
            parameters = {"mean": rand_int(rng, -5, 5), "sd": rand_int(rng, 1, 4)}
        elif which == 1:
            distribution = "chiSquare"
            parameters = {"df": rand_int(rng, 1, 10)}
        else:
            distribution = "studentT"
            parameters = {"df": rand_int(rng, 1, 15)}
        p = probabilities[rand_int(rng, 0, len(probabilities) - 1)]
        inv = _request(adapter, context, {
            "op": "distribution", "input": None, "options": {"distribution": distribution, "operation": "inverseCdf", "p": p, "parameters": parameters},
        })
        x = _approx_of(inv)["re"]
        cdf = _request(adapter, context, {
            "op": "distribution", "input": None, "options": {"distribution": distribution, "operation": "cdf", "x": x, "parameters": parameters},
        })
        _assert_close(_approx_of(cdf)["re"], p, 1e-6, f"{distribution} CDF(inverseCDF({p}))")


def _number_theory_gcd_lcm(adapter, spec, rng, context):
    for _ in range(spec["iterations"]):
        a = rand_int(rng, 1, 500)
        b = rand_int(rng, 1, 500)
        gcd_resp = _request(adapter, context, {"op": "evaluate", "input": f"gcd({a},{b})", "options": {"exact": True}})
        lcm_resp = _request(adapter, context, {"op": "evaluate", "input": f"lcm({a},{b})", "options": {"exact": True}})
        g = _exact_rational(gcd_resp)
        l = _exact_rational(lcm_resp)
        if g.denominator != 1 or l.denominator != 1:
            raise PropertyFailure("gcd/lcm must be integers", {"a": a, "b": b})
        if g.numerator * l.numerator != a * b:
            raise PropertyFailure(f"gcd*lcm != a*b for {a}, {b}: {g} * {l}", {"a": a, "b": b})
        if a % g.numerator != 0 or b % g.numerator != 0:
            raise PropertyFailure(f"gcd {g} does not divide {a} and {b}", {"a": a, "b": b})


def _combinatorics_symmetry(adapter, spec, rng, context):
    for _ in range(spec["iterations"]):
        n = rand_int(rng, 5, 25)
        k = rand_int(rng, 0, n)
        r1 = _request(adapter, context, {"op": "evaluate", "input": f"nCr({n},{k})", "options": {"exact": True}})
        r2 = _request(adapter, context, {"op": "evaluate", "input": f"nCr({n},{n - k})", "options": {"exact": True}})
        v1 = _exact_rational(r1)
        v2 = _exact_rational(r2)
        if v1 != v2:
            raise PropertyFailure(f"nCr({n},{k}) != nCr({n},{n - k})", {"n": n, "k": k, "v1": str(v1), "v2": str(v2)})
        if v1.denominator != 1 or v1 <= 0:
            raise PropertyFailure(f"nCr({n},{k}) is not a positive integer", {"n": n, "k": k})


def _decimal_precision_bound(adapter, spec, rng, context):
    for _ in range(spec["iterations"]):
        precision = rand_int(rng, 3, 12)
        response = _request(adapter, context, {
            "op": "evaluate", "input": "1/3", "options": {"exact": False, "precision": precision},
        })
        text = result_text(response.get("result"), "decimal")
        if text is None:
            text = result_text(response.get("result"), "value")
        if text is None:
            raise PropertyFailure("decimal result has no text", {"precision": precision})
        try:
            value = float(parse_number_literal(text))
        except Exception as exc:  # noqa: BLE001
            raise PropertyFailure(f"decimal '{text}' is not numeric", {"precision": precision}) from exc
        bound = 0.5 * 10 ** (-precision)
        if abs(value - 1 / 3) > bound * 1.000001:
            raise PropertyFailure(f"1/3 to {precision} significant digits gave {text}, error exceeds {bound}", {"precision": precision, "text": text})


PROPERTIES = {
    "rational_add_commutes": _rational_add_commutes,
    "rational_field_laws": _rational_field_laws,
    "decimal_sum_exact": _decimal_sum_exact,
    "trig_pythagorean": _trig_pythagorean,
    "log_exp_roundtrip": _log_exp_roundtrip,
    "base_roundtrip": _base_roundtrip,
    "complex_norm": _complex_norm,
    "matrix_inverse_identity": _matrix_inverse_identity,
    "statistics_shift": _statistics_shift,
    "regression_line_exact": _regression_line_exact,
    "quadratic_roots": _quadratic_roots,
    "integral_power": _integral_power,
    "derivative_polynomial": _derivative_polynomial,
    "distribution_inverse_roundtrip": _distribution_inverse_roundtrip,
    "number_theory_gcd_lcm": _number_theory_gcd_lcm,
    "combinatorics_symmetry": _combinatorics_symmetry,
    "decimal_precision_bound": _decimal_precision_bound,
}


def run_property(adapter, spec):
    started = time.perf_counter()
    fn = PROPERTIES.get(spec.get("kind"))
    if fn is None:
        return {
            "id": spec.get("id"), "kind": spec.get("kind"), "status": "fail",
            "iterations": spec.get("iterations", 0), "checked": 0,
            "failures": [f"unknown property kind '{spec.get('kind')}'"], "durationMs": 0.0,
        }
    rng = xorshift32(spec["seed"])
    context = _Context()
    iterations = spec["iterations"]
    try:
        fn(adapter, {**spec, "options": spec.get("options", {})}, rng, context)
        return {
            "id": spec["id"], "kind": spec["kind"], "status": "pass", "iterations": iterations,
            "checked": iterations, "failures": [], "durationMs": round((time.perf_counter() - started) * 1000, 3),
            "requests": context.requests,
        }
    except PropertyFailure as exc:
        if exc.adapter_code == "unsupported_operation":
            return {
                "id": spec["id"], "kind": spec["kind"], "status": "skip", "iterations": iterations,
                "checked": 0, "failures": [], "reason": str(exc), "durationMs": round((time.perf_counter() - started) * 1000, 3),
                "requests": context.requests,
            }
        return {
            "id": spec["id"], "kind": spec["kind"], "status": "fail", "iterations": iterations,
            "checked": 0, "failures": [str(exc)], "context": exc.context,
            "durationMs": round((time.perf_counter() - started) * 1000, 3), "requests": context.requests,
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "id": spec["id"], "kind": spec["kind"], "status": "fail", "iterations": iterations,
            "checked": 0, "failures": [f"{type(exc).__name__}: {exc}"],
            "durationMs": round((time.perf_counter() - started) * 1000, 3), "requests": context.requests,
        }
