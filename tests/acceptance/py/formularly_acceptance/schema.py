"""Structural validation for fixtures, properties, benchmarks and manifests."""

from __future__ import annotations

import math
import re
from fractions import Fraction

from .compare import is_plain_object, MATCHER_KEYS, ERROR_CODES
from .rat import try_parse_complex_literal
from .expr import parse_expression, ExprError

__all__ = [
    "OPS", "PROPERTY_KINDS", "validate_matcher", "validate_steps_spec",
    "validate_expect", "validate_error_expect", "validate_case",
    "validate_property_spec", "validate_benchmark_spec", "validate_manifest",
    "validate_suite_data",
]

OPS = [
    "evaluate", "solve", "differentiate", "integrate", "limit", "sum", "product",
    "series", "simplify", "expand", "factor", "partialFractions", "substitute",
    "matrix", "stat", "distribution", "convertBase", "bitwise", "session",
]

PROPERTY_KINDS = [
    "rational_add_commutes", "rational_field_laws", "decimal_sum_exact",
    "trig_pythagorean", "log_exp_roundtrip", "base_roundtrip", "complex_norm",
    "matrix_inverse_identity", "statistics_shift", "regression_line_exact",
    "quadratic_roots", "integral_power", "derivative_polynomial",
    "distribution_inverse_roundtrip", "number_theory_gcd_lcm",
    "combinatorics_symmetry", "decimal_precision_bound",
]

STRING_INPUT_OPS = {
    "evaluate", "differentiate", "integrate", "limit", "sum", "product", "series",
    "simplify", "expand", "factor", "partialFractions", "substitute",
}

ID_RE = re.compile(r"^[a-z][a-z0-9-]*(\.[a-z0-9-]+)+$")
ERROR_CODE_SET = set(ERROR_CODES)
ASPECTS = {"exact", "decimal", "value", "display", "latex"}


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def _valid_regex(pattern) -> bool:
    try:
        re.compile(pattern)
        return True
    except (re.error, TypeError):
        return False


def _check_literal(errors, value, path, allow_number=True):
    if isinstance(value, str):
        ok, reason = try_parse_complex_literal(value)
        if not ok:
            errors.append(f"{path}: '{value}' is not a number or complex literal")
        return
    if allow_number and _is_number(value):
        return
    errors.append(f"{path}: expected a numeric literal string" + (" or finite number" if allow_number else ""))


def validate_matcher(matcher, path="matcher"):
    errors = []
    if not is_plain_object(matcher):
        return [f"{path}: matcher must be an object"]
    keys = list(matcher.keys())
    if not keys:
        errors.append(f"{path}: matcher is empty")
    primary = 0
    for key in keys:
        spec = matcher[key]
        where = f"{path}.{key}"
        if key not in MATCHER_KEYS:
            errors.append(f"{where}: unknown matcher key")
            continue
        if key not in ("tolerance", "variable", "aspect"):
            primary += 1
        if key in ("exact", "decimal"):
            _check_literal(errors, spec, where, allow_number=True)
        elif key in ("value", "string"):
            if not isinstance(spec, str) and not (key == "value" and _is_number(spec)):
                errors.append(f"{where}: expected a string")
        elif key == "approx":
            if not _is_number(spec):
                errors.append(f"{where}: expected a finite number")
        elif key == "approxComplex":
            if not is_plain_object(spec) or "re" not in spec or "im" not in spec:
                errors.append(f"{where}: expected {{re, im}}")
            else:
                _check_literal(errors, spec["re"], f"{where}.re", allow_number=True)
                _check_literal(errors, spec["im"], f"{where}.im", allow_number=True)
        elif key in ("solutions", "solutionsApprox"):
            if isinstance(spec, list):
                if not spec:
                    errors.append(f"{where}: solution list is empty")
                for i, item in enumerate(spec):
                    if not is_plain_object(item):
                        errors.append(f"{where}[{i}]: expected an assignment object")
            elif is_plain_object(spec):
                if not spec:
                    errors.append(f"{where}: solution map is empty")
                for k, raw in spec.items():
                    if isinstance(raw, list):
                        if not raw:
                            errors.append(f"{where}.{k}: empty solution list")
                    elif raw is None:
                        errors.append(f"{where}.{k}: missing solution value")
                multi = len(spec) > 1
                if multi and any(isinstance(v, list) and len(v) != 1 for v in spec.values()):
                    errors.append(f"{where}: systems with multiple variables must use a list of assignment objects")
            else:
                errors.append(f"{where}: expected a solution map or list of assignments")
        elif key in ("expression", "expressionUpToConstant"):
            if not isinstance(spec, str) or not spec.strip():
                errors.append(f"{where}: expected a non-empty expression")
            else:
                try:
                    parse_expression(spec)
                except ExprError as exc:
                    errors.append(f"{where}: expected expression does not parse: {exc.message}")
        elif key == "matrix":
            if not isinstance(spec, list) or not spec:
                errors.append(f"{where}: expected a non-empty matrix")
            else:
                width = len(spec[0]) if isinstance(spec[0], list) else -1
                if width <= 0:
                    errors.append(f"{where}: first row is empty or not an array")
                for r, row in enumerate(spec):
                    if not isinstance(row, list) or len(row) != width:
                        errors.append(f"{where}[{r}]: rows must all have the same non-zero length")
                        continue
                    for c, entry in enumerate(row):
                        _check_literal(errors, entry, f"{where}[{r}][{c}]", allow_number=True)
        elif key in ("set", "list"):
            if not isinstance(spec, list):
                errors.append(f"{where}: expected an array")
            else:
                for i, item in enumerate(spec):
                    if key == "list" and is_plain_object(item):
                        errors.extend(validate_matcher(item, f"{where}[{i}]"))
                    else:
                        _check_literal(errors, item, f"{where}[{i}]", allow_number=True)
        elif key == "fields":
            if not is_plain_object(spec) or not spec:
                errors.append(f"{where}: expected a non-empty object of field matchers")
            else:
                for field, sub in spec.items():
                    errors.extend(validate_matcher(sub, f"{where}.{field}"))
        elif key in ("anyOf", "allOf"):
            if not isinstance(spec, list) or not spec:
                errors.append(f"{where}: expected a non-empty array of matchers")
            else:
                for i, sub in enumerate(spec):
                    errors.extend(validate_matcher(sub, f"{where}[{i}]"))
        elif key == "not":
            errors.extend(validate_matcher(spec, where))
        elif key == "equals":
            pass
        elif key == "empty":
            if not isinstance(spec, bool):
                errors.append(f"{where}: expected a boolean")
        elif key in ("intDigits", "sigFigs"):
            if not _is_int(spec) or spec <= 0:
                errors.append(f"{where}: expected a positive integer")
        elif key in ("intPrefix", "intSuffix"):
            if not isinstance(spec, str) or not re.match(r"^-?\d+$", spec):
                errors.append(f"{where}: expected a digit string")
        elif key in ("scientific", "engineering"):
            if not isinstance(spec, bool):
                errors.append(f"{where}: expected a boolean")
        elif key in ("prefix", "suffix"):
            if not isinstance(spec, str):
                errors.append(f"{where}: expected a string")
        elif key == "minLength":
            if not _is_int(spec) or spec < 0:
                errors.append(f"{where}: expected a non-negative integer")
        elif key == "regex":
            if not isinstance(spec, str) or not _valid_regex(spec):
                errors.append(f"{where}: invalid regular expression")
        elif key == "tolerance":
            if not _is_number(spec) or float(spec) < 0:
                errors.append(f"{where}: expected a non-negative number")
        elif key == "variable":
            if not isinstance(spec, str) or not re.match(r"^[A-Za-z_]\w*$", spec):
                errors.append(f"{where}: expected a variable name")
        elif key == "aspect":
            if spec not in ASPECTS:
                errors.append(f"{where}: expected one of {', '.join(sorted(ASPECTS))}")
    if primary == 0 and keys:
        errors.append(f"{path}: matcher has only modifiers")
    return errors


def validate_steps_spec(spec, path="steps"):
    if not is_plain_object(spec):
        return [f"{path}: expected an object"]
    errors = []
    allowed = {"required", "minCount", "noRawLatex", "contains"}
    for key in spec:
        if key not in allowed:
            errors.append(f"{path}.{key}: unknown key")
    if "required" in spec and not isinstance(spec["required"], bool):
        errors.append(f"{path}.required: expected a boolean")
    if "minCount" in spec and (not _is_int(spec["minCount"]) or spec["minCount"] < 0):
        errors.append(f"{path}.minCount: expected a non-negative integer")
    if "noRawLatex" in spec and not isinstance(spec["noRawLatex"], bool):
        errors.append(f"{path}.noRawLatex: expected a boolean")
    if "contains" in spec:
        value = spec["contains"]
        if not isinstance(value, list) or any(not isinstance(s, str) or not s for s in value):
            errors.append(f"{path}.contains: expected an array of non-empty strings")
    return errors


def validate_expect(expect, path="expect"):
    if not is_plain_object(expect):
        return [f"{path}: expected an object"]
    errors = []
    allowed = {"result", "steps", "contains", "notContains", "notContainsResult"}
    for key in expect:
        if key not in allowed:
            errors.append(f"{path}.{key}: unknown expectation key")
    if not expect:
        errors.append(f"{path}: empty expectation")
    if "result" in expect:
        errors.extend(validate_matcher(expect["result"], f"{path}.result"))
    if "steps" in expect:
        errors.extend(validate_steps_spec(expect["steps"], f"{path}.steps"))
    for key in ("contains", "notContains", "notContainsResult"):
        if key in expect:
            value = expect[key]
            if not isinstance(value, list) or any(not isinstance(s, str) or not s for s in value):
                errors.append(f"{path}.{key}: expected an array of non-empty strings")
    return errors


def validate_error_expect(spec, path="expectError"):
    if not is_plain_object(spec):
        return [f"{path}: expected an object"]
    errors = []
    allowed = {"code", "position", "messageIncludes", "messagePattern", "allowEmptyMessage"}
    for key in spec:
        if key not in allowed:
            errors.append(f"{path}.{key}: unknown key")
    if "code" in spec:
        codes = spec["code"] if isinstance(spec["code"], list) else [spec["code"]]
        if not codes:
            errors.append(f"{path}.code: empty code list")
        for code in codes:
            if not isinstance(code, str) or code not in ERROR_CODE_SET:
                errors.append(f"{path}.code: unknown error code '{code}'")
    if "position" in spec and (not _is_int(spec["position"]) or spec["position"] < 0):
        errors.append(f"{path}.position: expected a non-negative integer")
    if "messageIncludes" in spec:
        value = spec["messageIncludes"]
        if not isinstance(value, list) or any(not isinstance(s, str) or not s for s in value):
            errors.append(f"{path}.messageIncludes: expected an array of non-empty strings")
    if "messagePattern" in spec and (not isinstance(spec["messagePattern"], str) or not _valid_regex(spec["messagePattern"])):
        errors.append(f"{path}.messagePattern: invalid regular expression")
    if "allowEmptyMessage" in spec and not isinstance(spec["allowEmptyMessage"], bool):
        errors.append(f"{path}.allowEmptyMessage: expected a boolean")
    return errors


def validate_case(test_case, path="case"):
    if not is_plain_object(test_case):
        return [f"{path}: expected an object"]
    errors = []
    where = f"{path} ({test_case.get('id')})" if test_case.get("id") else path
    allowed = {"id", "description", "op", "input", "options", "expect", "expectError", "tags", "acceptance", "group", "notes", "slow"}
    for key in test_case:
        if key not in allowed:
            errors.append(f"{where}: unknown case key '{key}'")
    case_id = test_case.get("id")
    if not isinstance(case_id, str) or not ID_RE.match(case_id):
        errors.append(f"{where}: invalid id '{case_id}'")
    if not isinstance(test_case.get("description"), str) or not test_case["description"].strip():
        errors.append(f"{where}: description must be a non-empty string")
    op = test_case.get("op")
    if not isinstance(op, str) or op not in OPS:
        errors.append(f"{where}: unknown op '{op}'")
    if "options" in test_case and not is_plain_object(test_case["options"]):
        errors.append(f"{where}: options must be an object")
    if "input" not in test_case:
        errors.append(f"{where}: input is required (use null when unused)")
    inp = test_case.get("input")
    if op in STRING_INPUT_OPS:
        if not isinstance(inp, str) or not inp.strip():
            errors.append(f"{where}: {op} requires a non-empty string input")
    elif op == "solve":
        valid = (isinstance(inp, str) and bool(inp.strip())) or (
            isinstance(inp, list) and bool(inp) and all(isinstance(s, str) and s.strip() for s in inp)
        )
        if not valid:
            errors.append(f"{where}: solve requires a string or non-empty array of strings")
    elif op == "session":
        opts = test_case.get("options") or {}
        stmts = opts.get("statements") if isinstance(opts, dict) else None
        if not isinstance(stmts, list) or not stmts or any(not isinstance(s, str) or not s.strip() for s in stmts):
            errors.append(f"{where}: session requires options.statements as a non-empty array of strings")
    has_expect = "expect" in test_case
    has_error = "expectError" in test_case
    if has_expect == has_error:
        errors.append(f"{where}: exactly one of expect or expectError is required")
    if has_expect:
        errors.extend(validate_expect(test_case["expect"], f"{where}.expect"))
    if has_error:
        errors.extend(validate_error_expect(test_case["expectError"], f"{where}.expectError"))
    if "tags" in test_case:
        tags = test_case["tags"]
        if not isinstance(tags, list) or any(not isinstance(t, str) or not t for t in tags):
            errors.append(f"{where}: tags must be an array of non-empty strings")
    if "acceptance" in test_case:
        acc = test_case["acceptance"]
        if not isinstance(acc, str) or not re.match(r"^math-\d{2}$", acc):
            errors.append(f"{where}: acceptance must look like 'math-01'")
    return errors


def validate_property_spec(spec, path="property"):
    if not is_plain_object(spec):
        return [f"{path}: expected an object"]
    errors = []
    where = f"{path} ({spec.get('id')})" if spec.get("id") else path
    allowed = {"id", "kind", "description", "iterations", "seed", "options"}
    for key in spec:
        if key not in allowed:
            errors.append(f"{where}: unknown key '{key}'")
    if not isinstance(spec.get("id"), str) or not ID_RE.match(spec["id"]):
        errors.append(f"{where}: invalid id")
    if spec.get("kind") not in PROPERTY_KINDS:
        errors.append(f"{where}: unknown kind '{spec.get('kind')}'")
    if not isinstance(spec.get("description"), str) or not spec["description"].strip():
        errors.append(f"{where}: description must be a non-empty string")
    iterations = spec.get("iterations")
    if not _is_int(iterations) or iterations < 1 or iterations > 500:
        errors.append(f"{where}: iterations must be an integer in 1..500")
    seed = spec.get("seed")
    if not _is_int(seed) or seed < 0:
        errors.append(f"{where}: seed must be a non-negative integer")
    if "options" in spec and not is_plain_object(spec["options"]):
        errors.append(f"{where}: options must be an object")
    return errors


def validate_benchmark_spec(spec, path="benchmark"):
    if not is_plain_object(spec):
        return [f"{path}: expected an object"]
    errors = []
    where = f"{path} ({spec.get('id')})" if spec.get("id") else path
    allowed = {"id", "description", "op", "input", "options", "runs", "warmup", "budgetMs", "verify"}
    for key in spec:
        if key not in allowed:
            errors.append(f"{where}: unknown key '{key}'")
    if not isinstance(spec.get("id"), str) or not ID_RE.match(spec["id"]):
        errors.append(f"{where}: invalid id")
    if not isinstance(spec.get("description"), str) or not spec["description"].strip():
        errors.append(f"{where}: description must be a non-empty string")
    if spec.get("op") not in OPS:
        errors.append(f"{where}: unknown op '{spec.get('op')}'")
    if "input" not in spec:
        errors.append(f"{where}: input is required (use null when unused)")
    if "options" in spec and not is_plain_object(spec["options"]):
        errors.append(f"{where}: options must be an object")
    if "runs" in spec and (not _is_int(spec["runs"]) or spec["runs"] < 1 or spec["runs"] > 20):
        errors.append(f"{where}: runs must be an integer in 1..20")
    if "warmup" in spec and (not _is_int(spec["warmup"]) or spec["warmup"] < 0 or spec["warmup"] > 5):
        errors.append(f"{where}: warmup must be an integer in 0..5")
    if not _is_number(spec.get("budgetMs")) or float(spec["budgetMs"]) <= 0:
        errors.append(f"{where}: budgetMs must be a positive number")
    if "verify" not in spec:
        errors.append(f"{where}: verify expectation is required")
    else:
        errors.extend(validate_expect(spec["verify"], f"{where}.verify"))
    return errors


def validate_manifest(manifest, path="manifest"):
    if not is_plain_object(manifest):
        return [f"{path}: expected an object"]
    errors = []
    if not isinstance(manifest.get("name"), str) or not manifest["name"].strip():
        errors.append(f"{path}.name: required string")
    if not isinstance(manifest.get("version"), str) or not re.match(r"^\d+\.\d+\.\d+$", manifest["version"]):
        errors.append(f"{path}.version: expected x.y.z")
    files = manifest.get("files")
    if not isinstance(files, list) or not files or any(not isinstance(f, str) or not f.endswith(".json") for f in files):
        errors.append(f"{path}.files: expected a non-empty array of .json file names")
    for key in ("properties", "benchmarks", "parity"):
        if key in manifest and not isinstance(manifest[key], str):
            errors.append(f"{path}.{key}: expected a file name")
    if "defaults" in manifest:
        defaults = manifest["defaults"]
        if not is_plain_object(defaults):
            errors.append(f"{path}.defaults: expected an object")
        elif "options" in defaults and not is_plain_object(defaults["options"]):
            errors.append(f"{path}.defaults.options: expected an object")
    if manifest.get("requireAcceptanceChecks") is True:
        entries = manifest.get("acceptanceChecks")
        if not isinstance(entries, list) or len(entries) != 14:
            errors.append(f"{path}.acceptanceChecks: expected 14 acceptance entries")
        else:
            ids = set()
            for entry in entries:
                if not is_plain_object(entry):
                    errors.append(f"{path}.acceptanceChecks: entries must be objects")
                    continue
                entry_id = entry.get("id")
                if not isinstance(entry_id, str) or not re.match(r"^math-\d{2}$", entry_id):
                    errors.append(f"{path}.acceptanceChecks: invalid id '{entry_id}'")
                if entry_id in ids:
                    errors.append(f"{path}.acceptanceChecks: duplicate id '{entry_id}'")
                ids.add(entry_id)
                if not isinstance(entry.get("fixture"), str):
                    errors.append(f"{path}.acceptanceChecks.{entry_id}: fixture id required")
                if not isinstance(entry.get("title"), str) or not entry["title"].strip():
                    errors.append(f"{path}.acceptanceChecks.{entry_id}: title required")
            for i in range(1, 15):
                entry_id = f"math-{i:02d}"
                if entry_id not in ids:
                    errors.append(f"{path}.acceptanceChecks: missing acceptance id {entry_id}")
    elif "acceptanceChecks" in manifest and not isinstance(manifest["acceptanceChecks"], list):
        errors.append(f"{path}.acceptanceChecks: expected an array")
    return errors


def validate_suite_data(suite):
    errors = []
    manifest = suite.get("manifest") if isinstance(suite, dict) else None
    errors.extend(validate_manifest(manifest, "manifest"))
    if not is_plain_object(manifest):
        return errors
    seen_ids = {}

    def register(identifier, where):
        if not isinstance(identifier, str):
            return
        if identifier in seen_ids:
            errors.append(f"{where}: duplicate id '{identifier}' (already used by {seen_ids[identifier]})")
        else:
            seen_ids[identifier] = where

    files = suite.get("files") if isinstance(suite.get("files"), dict) else {}
    for file_name in manifest.get("files", []):
        cases = files.get(file_name)
        if not isinstance(cases, list):
            errors.append(f"fixtures/{file_name}: missing or not a JSON array")
            continue
        for index, test_case in enumerate(cases):
            where = f"fixtures/{file_name}[{index}]"
            errors.extend(validate_case(test_case, where))
            if isinstance(test_case, dict):
                register(test_case.get("id"), where)
    properties = suite.get("properties") if isinstance(suite.get("properties"), list) else []
    for index, spec in enumerate(properties):
        where = f"properties[{index}]"
        errors.extend(validate_property_spec(spec, where))
        if isinstance(spec, dict):
            register(spec.get("id"), where)
    benchmarks = suite.get("benchmarks") if isinstance(suite.get("benchmarks"), list) else []
    for index, spec in enumerate(benchmarks):
        where = f"benchmarks[{index}]"
        errors.extend(validate_benchmark_spec(spec, where))
        if isinstance(spec, dict):
            register(spec.get("id"), where)
    if manifest.get("requireAcceptanceChecks") is True and isinstance(manifest.get("acceptanceChecks"), list):
        case_by_id = {}
        for file_name in manifest.get("files", []):
            for test_case in files.get(file_name, []) or []:
                if isinstance(test_case, dict) and isinstance(test_case.get("id"), str):
                    case_by_id[test_case["id"]] = test_case
        referenced = set()
        for entry in manifest["acceptanceChecks"]:
            if not is_plain_object(entry):
                continue
            fixture = case_by_id.get(entry.get("fixture"))
            if fixture is None:
                errors.append(f"manifest.acceptanceChecks.{entry.get('id')}: fixture '{entry.get('fixture')}' not found")
            elif fixture.get("acceptance") != entry.get("id"):
                errors.append(
                    f"manifest.acceptanceChecks.{entry.get('id')}: fixture '{entry.get('fixture')}' has acceptance '{fixture.get('acceptance')}'"
                )
            referenced.add(entry.get("fixture"))
        for test_case in case_by_id.values():
            if "acceptance" in test_case and test_case["id"] not in referenced:
                errors.append(
                    f"fixture '{test_case['id']}' declares acceptance {test_case['acceptance']} but is not listed in manifest.acceptanceChecks"
                )
    return errors
