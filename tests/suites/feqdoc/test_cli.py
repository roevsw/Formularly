import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from equation_editor.feqdoc import codec, ommlast, services
from equation_editor.feqdoc.ooxml import Package, w
from equation_editor.feqdoc.store import EquationStore

import helpers as H

pytestmark = pytest.mark.skipif(not H.has_templates(), reason="blank templates missing")

PACKAGE_DIR = H.PACKAGE_DIR
REPO = H.REPO_ROOT


def run_cli(*args, cwd=None):
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([str(PACKAGE_DIR), str(REPO), env.get("PYTHONPATH", "")])
    proc = subprocess.run([sys.executable, "-m", "equation_editor.feqdoc", *map(str, args)],
                          cwd=str(cwd or PACKAGE_DIR), env=env,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          encoding="utf-8")
    return proc


def _write_docx(tmp_path, name="in.docx"):
    pkg = H.blank_docx()
    H.add_own_display(pkg, H.sample_payload("eq_AAAAAAAAAAAA"), numbered=True)
    H.add_own_inline(pkg, H.sample_payload("eq_BBBBBBBBBBBB", kind="inline"))
    path = tmp_path / name
    pkg.save(str(path))
    return path


def test_cli_inspect_and_validate(tmp_path):
    path = _write_docx(tmp_path)
    proc = run_cli("inspect", path)
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout)
    assert data["host"] == "docx"
    assert data["counts"]["own"] == 2
    proc = run_cli("validate", path)
    assert proc.returncode == 0, proc.stdout
    report = json.loads(proc.stdout)
    assert report["ok"] is True
    # invalid package exits non-zero
    pkg = Package(str(path))
    body = pkg.root("word/document.xml").find(w("body"))
    import copy
    body.append(copy.deepcopy(body.find(w("sdt"))))
    pkg.touch("word/document.xml")
    bad = tmp_path / "bad.docx"
    pkg.save(str(bad))
    proc = run_cli("validate", bad)
    assert proc.returncode == 1
    assert not json.loads(proc.stdout)["ok"]


def test_cli_renumber_and_format(tmp_path):
    path = _write_docx(tmp_path)
    out = tmp_path / "out.docx"
    proc = run_cli("renumber", path, "--out", out, "--template", "[{n}]")
    assert proc.returncode == 0, proc.stderr
    report = json.loads(proc.stdout)
    assert report["numbers"][0]["display"] == "[1]"
    pkg = Package(str(out))
    own = {o.id: o for o in codec.scan_docx(pkg) if not o.legacy}
    assert own["eq_AAAAAAAAAAAA"].payload.numbering["display"] == "[1]"
    out2 = tmp_path / "fmt.docx"
    proc = run_cli("format", out, "--out", out2, "--size", "18", "--color", "ff0000")
    assert proc.returncode == 0, proc.stderr
    report = json.loads(proc.stdout)
    assert report["updated"] == 2
    pkg2 = Package(str(out2))
    own2 = {o.id: o for o in codec.scan_docx(pkg2) if not o.legacy}
    assert own2["eq_AAAAAAAAAAAA"].payload.style["size_pt"] == 18.0
    assert own2["eq_AAAAAAAAAAAA"].payload.style["color"] == "#ff0000"
    assert services.validate(pkg2)["ok"]


def test_cli_convert_legacy_and_to_word(tmp_path):
    pkg = H.blank_docx()
    H.add_omml_paragraph(pkg, ommlast.ast_to_omml(H.frac_ast(), display=False),
                         numbered=True, bookmark="meqnum_LEGACY000001",
                         sdt_tag="meq:eq_LEGACY000001")
    src = tmp_path / "legacy.docx"
    pkg.save(str(src))
    out = tmp_path / "converted.docx"
    proc = run_cli("convert", src, "--out", out, "--anchor", "drawing")
    assert proc.returncode == 0, proc.stderr
    report = json.loads(proc.stdout)
    assert report["count"] == 1
    assert report["converted"][0]["id"] == "eq_LEGACY000001"
    converted = Package(str(out))
    own = [o for o in codec.scan_docx(converted) if not o.legacy]
    assert len(own) == 1
    back = tmp_path / "back.docx"
    proc = run_cli("to-word-equations", out, "--out", back)
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout)["count"] == 1
    report_v = services.validate(Package(str(back)))
    assert report_v["ok"], report_v["issues"]


def test_cli_fallbacks_reconcile_xref_and_batch(tmp_path):
    path = _write_docx(tmp_path)
    out = tmp_path / "fallbacks.docx"
    proc = run_cli("fallbacks", path, "--out", out)
    assert proc.returncode == 0, proc.stderr
    assert len(json.loads(proc.stdout)["regenerated"]) == 2
    out2 = tmp_path / "rec.docx"
    proc = run_cli("reconcile", path, "--out", out2, "--prune-orphans")
    assert proc.returncode == 0, proc.stderr
    # cross-reference into a paragraph of the document
    pkg = Package(str(path))
    H.add_paragraph(pkg, H.run("See "))
    para_index = len(H.paragraph_texts(pkg)) - 1
    xref_out = tmp_path / "xref.docx"
    proc = run_cli("xref", path, "--eq-id", "eq_AAAAAAAAAAAA", "--paragraph",
                   para_index, "--out", xref_out)
    # path was modified in memory only; write it first for the CLI run
    pkg.save(str(path))
    proc = run_cli("xref", path, "--eq-id", "eq_AAAAAAAAAAAA", "--paragraph",
                   para_index, "--out", xref_out)
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout)["inserted"] is True
    # batch pipeline: convert, renumber, format
    legacy = H.blank_docx()
    H.add_omml_paragraph(legacy, ommlast.ast_to_omml(H.frac_ast(), display=False),
                         numbered=True, bookmark="meqnum_LEGACY000001",
                         sdt_tag="meq:eq_LEGACY000001")
    lpath = tmp_path / "batch-in.docx"
    legacy.save(str(lpath))
    out_dir = tmp_path / "batch-out"
    proc = run_cli("batch", lpath, "--ops", "convert,renumber,format:size=16", "--out-dir", out_dir)
    assert proc.returncode == 0, proc.stderr
    report = json.loads(proc.stdout)[str(lpath)]
    assert report["operations"][0]["op"] == "convert" and report["operations"][0]["count"] == 1
    assert report["operations"][1]["op"] == "renumber"
    assert report["operations"][2]["op"] == "format"
    result = Path(report["output"])
    assert result.exists()
    pkg3 = Package(str(result))
    own = [o for o in codec.scan_docx(pkg3) if not o.legacy]
    assert len(own) == 1 and own[0].payload.style["size_pt"] == 16.0


def test_cli_runs_without_the_application_package(tmp_path):
    """The document services work on their own (fallback picture renderer)."""
    pkg = H.blank_docx()
    H.add_omml_paragraph(pkg, ommlast.ast_to_omml(H.frac_ast(), display=False),
                         numbered=True, bookmark="meqnum_LEGACY000001",
                         sdt_tag="meq:eq_LEGACY000001")
    src = tmp_path / "legacy.docx"
    pkg.save(str(src))
    out = tmp_path / "out.docx"
    env = dict(os.environ)
    env["PYTHONPATH"] = str(PACKAGE_DIR)
    proc = subprocess.run([sys.executable, "-m", "equation_editor.feqdoc", "convert", str(src),
                           "--out", str(out)],
                          cwd=str(tmp_path), env=env,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          encoding="utf-8")
    assert proc.returncode == 0, proc.stderr
    report = json.loads(proc.stdout)
    assert report["count"] == 1
    converted = Package(str(out))
    own = [o for o in codec.scan_docx(converted) if not o.legacy]
    assert len(own) == 1
    assert own[0].payload.rendered["width_pt"] > 0
    assert own[0].payload.latex
    assert services.validate(converted)["ok"]
