import copy
import json

import pytest

from equation_editor.feqdoc import codec, pngmeta, services
from equation_editor.feqdoc.ooxml import Package, w, wp
from equation_editor.feqdoc.payload import EquationPayload
from equation_editor.feqdoc.store import EquationStore

import helpers as H

pytestmark = pytest.mark.skipif(not H.has_templates(), reason="blank templates missing")


def test_reconcile_rekeys_duplicate_copy():
    pkg = H.blank_docx()
    H.add_own_display(pkg, H.sample_payload("eq_AAAAAAAAAAAA"), numbered=False)
    body = pkg.root("word/document.xml").find(w("body"))
    sdt = body.find(w("sdt"))
    body.append(copy.deepcopy(sdt))
    pkg.touch("word/document.xml")
    assert not services.validate(H.reparse(pkg))["ok"]
    report = services.reconcile(pkg)
    assert len(report["rekeyed"]) == 1
    old, new = report["rekeyed"][0]["from"], report["rekeyed"][0]["to"]
    assert old == "eq_AAAAAAAAAAAA" and new.startswith("eq_") and new != old
    pkg2 = H.reparse(pkg)
    objs = [o for o in codec.scan_docx(pkg2) if not o.legacy]
    assert len(objs) == 2
    assert {o.id for o in objs} == {old, new}
    assert all(o.issues == [] for o in objs)
    # the rekeyed copy owns separate picture parts carrying its new id
    rekeyed = next(o for o in objs if o.id == new)
    original = next(o for o in objs if o.id == old)
    assert rekeyed.refs["png"] != original.refs["png"]
    assert json.loads(pngmeta.read_equation_payload(pkg2.read_bytes(rekeyed.refs["png"])))["id"] == new
    assert json.loads(pngmeta.read_equation_payload(pkg2.read_bytes(original.refs["png"])))["id"] == old
    report_v = services.validate(pkg2)
    assert report_v["ok"], report_v["issues"]


def test_reconcile_syncs_stale_store_copy():
    pkg = H.blank_docx()
    H.add_own_display(pkg, H.sample_payload("eq_AAAAAAAAAAAA"))
    services.format_all(pkg, size_pt=14)  # bumps the picture copy to rev 2
    store = EquationStore(pkg, EquationStore.find(pkg))
    rec = store.get("eq_AAAAAAAAAAAA")
    stale = rec.clone()
    stale.rev = 1
    stale.latex = "stale"
    store.upsert(stale)
    store.save()
    pkg.touch(store.part)
    pkg2 = H.reparse(pkg)
    objs = [o for o in codec.scan_docx(pkg2) if not o.legacy]
    # picture payload is newer than the store record
    assert any(issue.startswith("stale_store") for issue in objs[0].issues)
    report = services.reconcile(pkg2, fix=True)
    assert any(s["id"] == "eq_AAAAAAAAAAAA" for s in report["synced"])
    pkg3 = H.reparse(pkg2)
    objs3 = [o for o in codec.scan_docx(pkg3) if not o.legacy]
    assert objs3[0].issues == []
    assert EquationStore(pkg3, EquationStore.find(pkg3)).get("eq_AAAAAAAAAAAA").latex != "stale"


def test_reconcile_prunes_orphan_records_when_asked():
    pkg = H.blank_docx()
    store = EquationStore.open(pkg, "docx")
    store.upsert(EquationPayload(id="eq_ORPHAN000001", latex="x"))
    store.save()
    pkg.touch(store.part)
    report = services.reconcile(pkg, fix=True, prune_orphans=False)
    assert report["orphans_removed"] == []
    pkg2 = H.reparse(pkg)
    report2 = services.reconcile(pkg2, fix=True, prune_orphans=True)
    assert report2["orphans_removed"] == ["eq_ORPHAN000001"]
    pkg3 = H.reparse(pkg2)
    assert EquationStore(pkg3, EquationStore.find(pkg3)).get("eq_ORPHAN000001") is None
    assert services.validate(pkg3)["ok"]


def test_validate_flags_compatibility_mode_and_duplicate_bookmarks():
    pkg = H.blank_docx()
    H.add_own_display(pkg, H.sample_payload("eq_AAAAAAAAAAAA"), numbered=True)
    from equation_editor.feqdoc.ooxml import ensure_settings_compat_mode
    ensure_settings_compat_mode(pkg, 14)
    pkg2 = H.reparse(pkg)
    report = services.validate(pkg2)
    assert any(i["code"] == "compatibility_mode" for i in report["issues"])
    # duplicate bookmark name in the same part
    p = [el for el in pkg2.root("word/document.xml").iter(w("p"))][0]
    bs = p.find(w("bookmarkStart"))
    dup = copy.deepcopy(bs)
    dup.set(w("id"), "999")
    p.append(dup)
    pkg2.touch("word/document.xml")
    report2 = services.validate(pkg2)
    assert any(i["code"] == "duplicate_bookmark" for i in report2["issues"])


def test_inspect_summarises_objects_and_issues():
    pkg = H.blank_docx()
    H.add_own_display(pkg, H.sample_payload("eq_AAAAAAAAAAAA"), numbered=True)
    H.add_pptx_own(H.blank_pptx(), H.sample_payload("eq_BBBBBBBBBBBB"))
    info = services.inspect(pkg)
    assert info["host"] == "docx"
    assert info["counts"]["own"] == 1
    assert info["objects"][0]["id"] == "eq_AAAAAAAAAAAA"
    assert info["objects"][0]["numbering"]["bookmark"] == "feqnum_AAAAAAAAAAAA"
    assert info["store"] is not None
