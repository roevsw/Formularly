#!/usr/bin/env python3
"""Run the ChemCheck acceptance pack.

Steps
  1. Python unit suite  (python3 -m unittest ...)
  2. JavaScript suite   (node --test tests/js/*.test.mjs)
  3. Conformance report against the application modules found under the
     repository root (see src/adapters.py and src/adapters.js)

Exit status is non-zero when a unit suite fails or a conformance case fails.
With --strict, pending capabilities (not wired yet) also fail. Known faults
(marked in acceptance/cases.json) are reported as xfail and do not fail the
run until they are removed from the case file.

Usage (from anywhere):
    python3 scripts/run_acceptance.py
    python3 scripts/run_acceptance.py --strict
    python3 scripts/run_acceptance.py --skip-tests --json
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

PACK = Path(__file__).resolve().parents[1]
SRC = PACK / 'src'
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))


def find_node() -> Optional[str]:
    env = os.environ.get('NODE')
    if env and Path(env).is_file():
        return env
    found = shutil.which('node')
    if found:
        return found
    candidates = [
        Path(r'C:\Program Files\nodejs\node.exe'),
        Path(r'C:\Program Files (x86)\nodejs\node.exe'),
    ]
    for c in candidates:
        if c.is_file():
            return str(c)
    return None


def child_env(node: Optional[str]) -> Dict[str, str]:
    env = os.environ.copy()
    env['PYTHON'] = sys.executable
    env.setdefault('PYTHONIOENCODING', 'utf-8')
    if node:
        env['NODE'] = node
        node_dir = str(Path(node).resolve().parent)
        env['PATH'] = node_dir + os.pathsep + env.get('PATH', '')
    return env


def run_command(cmd: List[str], env: Dict[str, str], timeout: int = 600) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd, cwd=str(PACK), env=env, capture_output=True, text=True,
        encoding='utf-8', errors='replace', timeout=timeout, check=False,
    )


def parse_python_unittest_summary(output: str, returncode: int) -> Dict[str, Any]:
    """Read the unittest summary, including runs with no skipped tests."""
    out = output or ''
    ran = re.search(r'Ran (\d+) tests?', out)
    skipped = re.search(r'skipped=(\d+)', out)
    tests = int(ran.group(1)) if ran else None
    skipped_count = int(skipped.group(1)) if skipped else 0
    ok = returncode == 0
    return {
        'ok': ok,
        'returncode': returncode,
        'tests': tests,
        'skipped': skipped_count,
        'passed': (tests - skipped_count) if (tests is not None and ok) else None,
    }


def parse_node_summary(output: str) -> Dict[str, Any]:
    """Read ``node --test`` totals from TAP or spec output (LF or CRLF)."""
    text = (output or '').replace('\r\n', '\n').replace('\r', '\n')

    def grab(label: str) -> Optional[int]:
        match = re.search(rf'^(?:#|\u2139)\s*{label}\s+(\d+)\s*$', text, flags=re.M)
        return int(match.group(1)) if match else None

    summary: Dict[str, Any] = {
        'tests': grab('tests'),
        'passed': grab('pass'),
        'failed': grab('fail'),
        'skipped': grab('skipped'),
    }
    if summary['tests'] is None:
        summary['parse_error'] = ('could not read the node --test summary '
                                  '(expected a "# tests N" or "\u2139 tests N" line)')
    return summary


def parse_node_test_summary(output: str) -> Dict[str, Optional[int]]:
    """Read the node --test summary across LF and CRLF output."""
    summary = parse_node_summary(output)
    return {key: summary.get(key) for key in ('tests', 'passed', 'failed', 'skipped')}


def run_python_suite(env: Dict[str, str]) -> Dict[str, Any]:
    proc = run_command(
        [sys.executable, '-m', 'unittest', 'discover', '-s', 'tests/py', '-p', 'test_*.py'],
        env,
    )
    out = (proc.stdout or '') + (proc.stderr or '')
    summary = parse_python_unittest_summary(out, proc.returncode)
    summary['output'] = out
    return summary


def run_node_suite(node: Optional[str], env: Dict[str, str]) -> Dict[str, Any]:
    if not node:
        return {'ok': False, 'returncode': None, 'error': 'node executable not found',
                'tests': None, 'passed': None, 'failed': None, 'skipped': None, 'output': ''}
    files = sorted(str(p) for p in (PACK / 'tests' / 'js').glob('*.test.mjs'))
    proc = run_command([node, '--test', '--test-reporter=tap', *files], env)
    out = (proc.stdout or '') + (proc.stderr or '')
    summary = parse_node_summary(out)
    return {
        'ok': proc.returncode == 0,
        'returncode': proc.returncode,
        'tests': summary['tests'],
        'passed': summary['passed'],
        'failed': summary['failed'],
        'skipped': summary['skipped'],
        'output': out,
    }


def run_conformance(node: Optional[str], env: Dict[str, str]) -> Dict[str, Any]:
    import adapters  # noqa: E402
    from harness import summarize  # noqa: E402

    data = json.loads((PACK / 'acceptance' / 'cases.json').read_text(encoding='utf-8'))
    all_cases = data['cases']
    py_cases = [c for c in all_cases if not c.get('languages') or 'py' in c['languages']]
    py_results = [adapters.run_case(c) for c in py_cases]
    js_results: List[Dict[str, Any]] = []
    js_error = None
    if node:
        proc = run_command([node, str(PACK / 'scripts' / 'report.mjs'), '--json'], env)
        if proc.returncode == 0:
            try:
                js_results = json.loads(proc.stdout)['results']
            except Exception as exc:  # noqa: BLE001
                js_error = f'could not parse JS report: {exc}'
        else:
            js_error = (proc.stderr or proc.stdout or '').strip()[:500]
    else:
        js_error = 'node executable not found'
    return {
        'python': {'summary': summarize(py_results), 'results': py_results},
        'javascript': {'summary': summarize(js_results), 'results': js_results, 'error': js_error},
    }


def print_matrix(conformance: Dict[str, Any]) -> None:
    rows: Dict[str, Dict[str, int]] = {}
    for lang in ('python', 'javascript'):
        for r in conformance[lang]['results']:
            key = f"{lang}:{r['capability']}"
            row = rows.setdefault(key, {'pass': 0, 'fail': 0, 'pending': 0, 'xfail': 0, 'xpass': 0})
            row[r['status']] = row.get(r['status'], 0) + 1
    print('\nConformance matrix (pass / fail / pending / xfail / xpass):')
    print(f"  {'capability':42s} {'pass':>5s} {'fail':>5s} {'pend':>5s} {'xfail':>5s} {'xpass':>5s}")
    for key in sorted(rows):
        row = rows[key]
        print(f"  {key:42s} {row.get('pass', 0):5d} {row.get('fail', 0):5d} "
              f"{row.get('pending', 0):5d} {row.get('xfail', 0):5d} {row.get('xpass', 0):5d}")
    for lang in ('python', 'javascript'):
        summary = conformance[lang]['summary']
        print(f"  {lang:8s} total={summary['total']} pass={summary['pass']} fail={summary['fail']} "
              f"pending={summary['pending']} xfail={summary['xfail']} xpass={summary['xpass']}")
        if conformance[lang].get('error'):
            print(f"  {lang:8s} report error: {conformance[lang]['error']}")


def list_notable(conformance: Dict[str, Any]) -> None:
    for lang in ('python', 'javascript'):
        failures = [r for r in conformance[lang]['results'] if r['status'] == 'fail']
        xfails = [r for r in conformance[lang]['results'] if r['status'] == 'xfail']
        xpasses = [r for r in conformance[lang]['results'] if r['status'] == 'xpass']
        if failures:
            print(f'\n{lang} failures:')
            for r in failures:
                print(f"  FAIL {r['id']}: {r['detail']}")
        if xfails:
            print(f'\n{lang} known faults (xfail, {len(xfails)}):')
            for r in xfails:
                print(f"  XFAIL {r['id']}: {r['detail']}")
        if xpasses:
            print(f'\n{lang} previously known faults now passing ({len(xpasses)}):')
            for r in xpasses:
                print(f"  XPASS {r['id']}")


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--strict', action='store_true', help='treat pending capabilities as failures')
    parser.add_argument('--skip-tests', action='store_true', help='only print the conformance report')
    parser.add_argument('--json', action='store_true', help='also print a JSON summary')
    args = parser.parse_args(argv)

    node = find_node()
    env = child_env(node)
    summary: Dict[str, Any] = {'node': node, 'python': sys.executable}

    if not args.skip_tests:
        print('== Python unit suite ==')
        py = run_python_suite(env)
        summary['python_suite'] = {k: v for k, v in py.items() if k != 'output'}
        print(f"  {('OK' if py['ok'] else 'FAILED')}: tests={py['tests']} skipped={py['skipped']}")
        if not py['ok']:
            print(py['output'][-4000:])

        print('== JavaScript unit suite ==')
        js = run_node_suite(node, env)
        summary['javascript_suite'] = {k: v for k, v in js.items() if k != 'output'}
        if node:
            print(f"  {('OK' if js['ok'] else 'FAILED')}: tests={js['tests']} pass={js['passed']} "
                  f"fail={js['failed']} skipped={js['skipped']}")
            if js.get('parse_error'):
                print(f"  report error: {js['parse_error']}")
            if not js['ok']:
                print(js['output'][-4000:])
        else:
            print('  SKIPPED: node executable not found (install Node 20+ or set NODE)')

    print('== Conformance report ==')
    conformance = run_conformance(node, env)
    summary['conformance'] = {
        lang: conformance[lang]['summary'] for lang in ('python', 'javascript')
    }
    print_matrix(conformance)
    list_notable(conformance)

    failed = False
    if not args.skip_tests:
        if not summary.get('python_suite', {}).get('ok', True):
            failed = True
        if node and not summary.get('javascript_suite', {}).get('ok', True):
            failed = True
        if node and summary.get('javascript_suite', {}).get('parse_error'):
            failed = True
        if not node:
            failed = True
    for lang in ('python', 'javascript'):
        if conformance[lang]['summary']['fail'] > 0:
            failed = True
    pending_total = sum(conformance[lang]['summary']['pending'] for lang in ('python', 'javascript'))
    if args.strict and pending_total > 0:
        failed = True

    summary['ok'] = not failed
    summary['pending_total'] = pending_total
    if args.json:
        print('\nJSON ' + json.dumps(summary, ensure_ascii=False))
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
