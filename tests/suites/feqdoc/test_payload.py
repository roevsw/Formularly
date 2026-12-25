import json

import pytest

from equation_editor.feqdoc.payload import (EquationPayload, canonical_json, ensure_rendered,
                            normalize_rendered, normalize_style)


def test_canonical_json_is_deterministic():
    a = {"b": 1, "a": [2, 3], "c": {"z": "é", "y": None}}
    b = {"c": {"y": None, "z": "é"}, "a": [2, 3], "b": 1}
    assert canonical_json(a) == canonical_json(b)
    assert "é" in canonical_json(a)


def test_roundtrip_preserves_fields():
    p = EquationPayload(id="eq_ABC123DEF456", rev=4, kind="inline",
                        ast={"type": "math", "children": []}, latex=r"x^2",
                        style={"size_pt": 14, "color": "#112233"},
                        rendered={"width_pt": 20, "height_pt": 10,
                                  "ascent_pt": 7, "descent_pt": 3},
                        numbering={"enabled": True, "value": 2, "number": "2"},
                        semantic_hash="abc", format_hash="def",
                        created="2024-01-01T00:00:00Z", updated="2024-01-02T00:00:00Z")
    data = json.loads(p.to_json())
    assert data["format"] == "formularly-equation/1"
    q = EquationPayload.from_json(p.to_json())
    assert q.to_dict() == p.to_dict()
    assert q.fingerprint() == p.fingerprint()


def test_alias_fields_are_accepted():
    p = EquationPayload.from_dict({
        "equation_id": "eq_ABCDEFGHJKLM", "revision": "7", "display": False,
        "ast_json": '{"type":"math","children":[]}', "render": {
            "width": 12, "height": 24, "depth_pt": 6, "dpi": 300},
        "size_pt": 18, "colour": "#ff0000",
        "numbering": '{"enabled": true, "value": "3"}',
    })
    assert p.id == "eq_ABCDEFGHJKLM"
    assert p.rev == 7
    assert p.kind == "inline"
    assert p.ast == {"type": "math", "children": []}
    assert p.rendered["width_pt"] == 12
    assert p.rendered["ascent_pt"] == 18
    assert p.rendered["descent_pt"] == 6
    assert p.rendered["width_px"] == 50
    assert p.style["size_pt"] == 18.0
    assert p.style["color"] == "#ff0000"
    assert p.numbering["value"] == 3


def test_rendered_metrics_derive_missing_parts():
    m = normalize_rendered({"width_pt": 10, "height_pt": 20, "baseline_pt": 15})
    assert m == {"width_pt": 10.0, "height_pt": 20.0, "ascent_pt": 15.0, "descent_pt": 5.0}
    m = normalize_rendered({"width_emu": 127000, "height_emu": 254000, "depth": 5})
    assert m["width_pt"] == 10.0 and m["height_pt"] == 20.0
    assert m["ascent_pt"] == 15.0


def test_fingerprint_ignores_revision_and_timestamps():
    p = EquationPayload(id="eq_ABC123DEF456", latex="x", rev=1, updated="t1")
    q = p.clone()
    q.rev = 9
    q.updated = "t2"
    assert p.fingerprint() == q.fingerprint()
    r = p.clone()
    r.latex = "y"
    assert r.fingerprint() != p.fingerprint()


def test_bump_and_hashes():
    p = EquationPayload(id="eq_ABC123DEF456", ast={"type": "math", "children": []},
                        style={"size_pt": 12})
    p.recompute_hashes()
    assert len(p.semantic_hash) == 64 and len(p.format_hash) == 64
    q = p.bump(source="word")
    assert q.rev == p.rev + 1
    assert q.source == "word"
    assert q.semantic_hash == p.semantic_hash
    r = p.clone()
    r.style["size_pt"] = 16
    r.recompute_hashes()
    assert r.format_hash != p.format_hash


def test_validation_flags_bad_values():
    p = EquationPayload(id="bad id", rev=0, kind="weird",
                        rendered={"width_pt": -1, "height_pt": 10,
                                  "ascent_pt": 5, "descent_pt": 2})
    issues = p.validate()
    assert any("equation id" in i for i in issues)
    assert any("revision" in i for i in issues)
    assert any("kind" in i for i in issues)
    assert any("width" in i for i in issues)
    assert any("ascent + descent" in i for i in issues)
    assert EquationPayload(id="eq_ABCDEFGHJKLM").validate() == []


def test_ensure_rendered_keeps_consistency():
    p = EquationPayload(id="eq_ABCDEFGHJKLM")
    q = ensure_rendered(p, width_pt=30, height_pt=10, ascent_pt=7, descent_pt=3, dpi=600)
    assert q.rendered["width_pt"] == 30
    assert q.rendered["ascent_pt"] + q.rendered["descent_pt"] == q.rendered["height_pt"]
    assert q.validate() == []


def test_style_normalisation():
    s = normalize_style({"fontSize": 12, "bold": 1, "colour": "red", "extra": [1]})
    assert s["size_pt"] == 12.0 and s["bold"] is True and s["color"] == "red"
    assert s["extra"] == [1]
