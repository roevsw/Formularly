"""Suite, property and benchmark runner mirroring js/runner.js."""

from __future__ import annotations

import datetime as _dt
import time

from .adapter import invoke_adapter, PROTOCOL_VERSION
from .compare import match_expectation, match_error
from .properties import run_property

__all__ = ["run_case", "run_benchmark", "run_suite", "format_summary"]


def _round_ms(value: float) -> float:
    return round(value * 1000) / 1000


def _merge_options(defaults, own):
    merged = {}
    if isinstance(defaults, dict) and isinstance(defaults.get("options"), dict):
        merged.update(defaults["options"])
    if isinstance(own, dict):
        merged.update(own)
    return merged


def _matches_filter(item, options):
    groups = options.get("groups") or None
    if groups and item.get("group") not in groups and item.get("file") not in groups:
        return False
    ids = options.get("ids") or None
    if ids and not any(item.get("id") == prefix or str(item.get("id", "")).startswith(prefix) for prefix in ids):
        return False
    return True


def run_case(adapter, test_case, defaults=None, options=None):
    options = options or {}
    defaults = defaults or {}
    started = time.perf_counter()
    request = {
        "id": test_case["id"],
        "op": test_case["op"],
        "input": test_case.get("input"),
        "options": _merge_options(defaults, test_case.get("options")),
    }
    base = {"id": test_case["id"], "group": test_case.get("group", ""), "op": test_case["op"]}
    try:
        outcome = invoke_adapter(adapter, request)
    except Exception as exc:  # noqa: BLE001
        return {**base, "status": "error", "durationMs": _round_ms((time.perf_counter() - started) * 1000), "failures": [f"runner error: {exc}"]}
    duration_ms = _round_ms((time.perf_counter() - started) * 1000)
    if "protocolError" in outcome:
        return {**base, "status": "error", "durationMs": duration_ms, "failures": [f"protocol error: {outcome['protocolError']}"]}
    if "threw" in outcome:
        return {**base, "status": "error", "durationMs": duration_ms, "failures": [f"adapter threw: {outcome['message']}"]}
    response = outcome["response"]
    if "expectError" in test_case:
        matched = match_error(response, test_case["expectError"])
        if matched["pass"]:
            return {**base, "status": "pass", "durationMs": duration_ms}
        return {**base, "status": "fail", "durationMs": duration_ms, "failures": matched["failures"]}
    matched = match_expectation(response, test_case["expect"], options)
    if matched["pass"]:
        return {**base, "status": "pass", "durationMs": duration_ms}
    return {**base, "status": "fail", "durationMs": duration_ms, "failures": matched["failures"]}


def _summarize(entries):
    summary = {"total": len(entries), "passed": 0, "failed": 0, "skipped": 0, "errors": 0}
    for entry in entries:
        status = entry.get("status")
        if status == "pass":
            summary["passed"] += 1
        elif status == "fail":
            summary["failed"] += 1
        elif status == "skip":
            summary["skipped"] += 1
        else:
            summary["errors"] += 1
    return summary


def _median(values):
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2 == 1:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2


def run_benchmark(adapter, spec, defaults=None, options=None):
    options = options or {}
    defaults = defaults or {}
    started = time.perf_counter()
    budget_scale = options.get("budgetScale", 1)
    scaled_budget = float(spec["budgetMs"]) * float(budget_scale)
    runs = spec.get("runs", 3)
    warmup = spec.get("warmup", 1)
    base = {
        "id": spec["id"], "op": spec["op"], "runs": runs,
        "budgetMs": spec["budgetMs"], "scaledBudgetMs": _round_ms(scaled_budget),
    }
    request = {
        "id": spec["id"], "op": spec["op"], "input": spec.get("input"),
        "options": _merge_options(defaults, spec.get("options")),
    }

    def elapsed_ms():
        return _round_ms((time.perf_counter() - started) * 1000)

    def is_unsupported(response):
        return (
            isinstance(response, dict)
            and response.get("ok") is False
            and isinstance(response.get("error"), dict)
            and response["error"].get("code") == "unsupported_operation"
        )

    for _ in range(warmup):
        outcome = invoke_adapter(adapter, request)
        if "protocolError" in outcome:
            return {**base, "status": "error", "verified": False, "failures": [f"protocol error during warmup: {outcome['protocolError']}"], "durationMs": elapsed_ms()}
        if "threw" in outcome:
            return {**base, "status": "error", "verified": False, "failures": [f"adapter threw during warmup: {outcome['message']}"], "durationMs": elapsed_ms()}
        response = outcome["response"]
        if response.get("ok") is False:
            if is_unsupported(response):
                return {**base, "status": "skip", "verified": False, "reason": f"adapter does not support {spec['op']}", "durationMs": elapsed_ms()}
            err = response.get("error", {})
            return {**base, "status": "fail", "verified": False, "failures": [f"warmup error {err.get('code')}: {err.get('message')}"], "durationMs": elapsed_ms()}

    durations = []
    for index in range(runs):
        t0 = time.perf_counter()
        outcome = invoke_adapter(adapter, request)
        elapsed = (time.perf_counter() - t0) * 1000
        if "protocolError" in outcome:
            return {**base, "status": "error", "verified": False, "failures": [f"protocol error on run {index + 1}: {outcome['protocolError']}"], "durationMs": elapsed_ms()}
        if "threw" in outcome:
            return {**base, "status": "error", "verified": False, "failures": [f"adapter threw on run {index + 1}: {outcome['message']}"], "durationMs": elapsed_ms()}
        response = outcome["response"]
        if response.get("ok") is False:
            if is_unsupported(response):
                return {**base, "status": "skip", "verified": False, "reason": f"adapter does not support {spec['op']}", "durationMs": elapsed_ms()}
            err = response.get("error", {})
            return {**base, "status": "fail", "verified": False, "failures": [f"run {index + 1} returned error {err.get('code')}: {err.get('message')}"], "durationMs": elapsed_ms()}
        verified = match_expectation(response, spec["verify"], options)
        if not verified["pass"]:
            return {
                **base, "status": "fail", "verified": False, "failures": verified["failures"],
                "durationsMs": [_round_ms(d) for d in durations], "durationMs": elapsed_ms(),
            }
        durations.append(elapsed)
    med = _median(durations)
    entry = {
        **base, "status": "pass", "verified": True,
        "durationsMs": [_round_ms(d) for d in durations],
        "medianMs": _round_ms(med), "minMs": _round_ms(min(durations)), "maxMs": _round_ms(max(durations)),
        "durationMs": elapsed_ms(),
    }
    if med > scaled_budget:
        entry["status"] = "fail"
        entry["failures"] = [f"median {_round_ms(med)} ms exceeds budget {_round_ms(scaled_budget)} ms (scale {budget_scale})"]
    return entry


def run_suite(adapter, suite, options=None):
    options = options or {}
    if not suite or not suite.get("manifest"):
        raise ValueError("run_suite requires a loaded suite")
    validation_errors = suite.get("validation_errors") or []
    if validation_errors:
        raise ValueError("Suite validation failed:\n" + "\n".join(validation_errors[:20]))
    started_at = _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    started = time.perf_counter()
    defaults = suite["manifest"].get("defaults", {})
    strict = options.get("strict") is True
    strict_ops = options.get("strictOps") is True
    budget_scale = options.get("budgetScale", 1)
    cases = [test_case for test_case in suite.get("cases", []) if _matches_filter(test_case, options)]
    results = [run_case(adapter, test_case, defaults, options) for test_case in cases]

    properties = []
    if options.get("runProperties", True) is not False:
        for spec in suite.get("properties", []):
            ids = options.get("ids") or None
            if ids and not any(spec["id"] == prefix or spec["id"].startswith(prefix) for prefix in ids):
                continue
            groups = options.get("groups") or None
            if groups and "properties" not in groups and "properties.json" not in groups:
                continue
            entry = run_property(adapter, spec)
            if entry["status"] == "skip" and (strict or strict_ops):
                entry["status"] = "fail"
                entry["failures"] = [f"unsupported operation in property: {entry.get('reason', 'skipped')}"]
            properties.append(entry)

    benchmarks = []
    if options.get("runBenchmarks", True) is not False:
        for spec in suite.get("benchmarks", []):
            groups = options.get("groups") or None
            if groups and "benchmarks" not in groups and "benchmarks.json" not in groups:
                continue
            ids = options.get("ids") or None
            if ids and not any(spec["id"] == prefix or spec["id"].startswith(prefix) for prefix in ids):
                continue
            entry = run_benchmark(adapter, spec, defaults, options)
            if entry["status"] == "skip" and (strict or strict_ops):
                entry["status"] = "fail"
                entry["failures"] = [f"unsupported operation in benchmark: {entry.get('reason', 'skipped')}"]
            benchmarks.append(entry)

    case_summary = _summarize(results)
    property_summary = _summarize(properties)
    benchmark_summary = _summarize(benchmarks)
    totals = {
        "total": case_summary["total"] + property_summary["total"] + benchmark_summary["total"],
        "passed": case_summary["passed"] + property_summary["passed"] + benchmark_summary["passed"],
        "failed": case_summary["failed"] + property_summary["failed"] + benchmark_summary["failed"],
        "skipped": case_summary["skipped"] + property_summary["skipped"] + benchmark_summary["skipped"],
        "errors": case_summary["errors"] + property_summary["errors"] + benchmark_summary["errors"],
    }
    ok = totals["failed"] == 0 and totals["errors"] == 0 and (not strict or totals["skipped"] == 0)
    return {
        "suite": suite["manifest"]["name"],
        "version": suite["manifest"]["version"],
        "language": options.get("language", "python"),
        "adapter": options.get("adapterName", "anonymous"),
        "protocolVersion": PROTOCOL_VERSION,
        "startedAt": started_at,
        "durationMs": _round_ms((time.perf_counter() - started) * 1000),
        "options": {
            "strict": strict, "strictOps": strict_ops, "budgetScale": budget_scale,
            "runBenchmarks": options.get("runBenchmarks", True) is not False,
            "runProperties": options.get("runProperties", True) is not False,
            "groups": options.get("groups", []),
            "ids": options.get("ids", []),
        },
        "summary": {
            "ok": ok,
            "cases": case_summary,
            "properties": property_summary,
            "benchmarks": benchmark_summary,
            "totals": totals,
        },
        "results": results,
        "properties": properties,
        "benchmarks": benchmarks,
    }


def format_summary(report):
    lines = [f'Acceptance report — {report["language"]} adapter "{report["adapter"]}"']
    lines.append(f'Suite: {report["suite"]} {report["version"]} ({report["durationMs"]} ms)')
    summary = report["summary"]
    cases, properties, benchmarks, totals = summary["cases"], summary["properties"], summary["benchmarks"], summary["totals"]
    lines.append(f"Cases: {cases['passed']}/{cases['total']} passed, {cases['failed']} failed, {cases['errors']} errors, {cases['skipped']} skipped")
    lines.append(f"Properties: {properties['passed']}/{properties['total']} passed, {properties['failed']} failed, {properties['errors']} errors, {properties['skipped']} skipped")
    lines.append(f"Benchmarks: {benchmarks['passed']}/{benchmarks['total']} passed, {benchmarks['failed']} failed, {benchmarks['errors']} errors, {benchmarks['skipped']} skipped")
    lines.append(f"Total: {totals['passed']}/{totals['total']} passed, {totals['failed']} failed, {totals['errors']} errors, {totals['skipped']} skipped")
    failures = []
    for entry in report["results"]:
        if entry["status"] != "pass":
            failures.append(f"  [{entry['status']}] {entry['id']}: {'; '.join(entry.get('failures', []))}")
    for entry in report["properties"]:
        if entry["status"] != "pass":
            failures.append(f"  [{entry['status']}] {entry['id']}: {'; '.join(entry.get('failures', [])) or entry.get('reason', '')}")
    for entry in report["benchmarks"]:
        if entry["status"] != "pass":
            failures.append(f"  [{entry['status']}] {entry['id']}: {'; '.join(entry.get('failures', [])) or entry.get('reason', '')}")
    if failures:
        lines.append("Non-passing entries:")
        lines.extend(failures[:80])
        if len(failures) > 80:
            lines.append(f"  ... and {len(failures) - 80} more")
    lines.append("RESULT: PASS" if summary["ok"] else "RESULT: FAIL")
    return "\n".join(lines)
