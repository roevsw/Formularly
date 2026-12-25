import json
import zipfile
from pathlib import Path

import pytest

from equation_editor.feqdoc import cfb


def test_build_and_read_roundtrip():
    payload = json.dumps({"id": "eq_ABCDEFGHJKLM", "rev": 3, "latex": "x^2"})
    blob = cfb.build_equation_ole(payload)
    assert blob.startswith(cfb.SIGNATURE)
    parsed = cfb.read_cfb(blob)
    assert set(parsed.streams) >= {"\x01CompObj", "\x01Ole", "\x03ObjInfo", "Formularly Equation"}
    assert parsed.streams["Formularly Equation"] == payload.encode("utf-8")
    assert parsed.clsid_of("Root Entry") == cfb.FORMULARLY_CLSID
    assert json.loads(cfb.extract_equation_json(blob)) == json.loads(payload)
    comp = cfb.parse_compobj(parsed.streams["\x01CompObj"])
    assert comp["progid"] == "Formularly.Equation"
    assert comp["user_type"] == "Formularly Equation"
    assert comp["clipboard_format"] == "Formularly Equation Data"
    assert len(parsed.streams["\x01CompObj"]) == 121
    assert len(parsed.streams["\x01Ole"]) == 20
    assert parsed.streams["\x03ObjInfo"] == bytes.fromhex("000003000400")


def test_many_streams_roundtrip():
    streams = {f"stream{i}": bytes([i + 1]) * (100 + i * 97) for i in range(15)}
    streams["Formularly Equation"] = b'{"id":"eq_ABCDEFGHJKLM"}'
    blob = cfb.build_cfb(streams)
    parsed = cfb.read_cfb(blob)
    assert len(parsed.streams) == len(streams)
    for name, data in streams.items():
        assert parsed.streams[name].rstrip(b"\x00") == data


def test_real_ole_sample_parses():
    from helpers import mtef_sample
    sample = mtef_sample("quadratic-inline.docx")
    if sample is None:
        pytest.skip("reference sample document is not present in this checkout")
    with zipfile.ZipFile(sample) as zf:
        ole = zf.read("word/embeddings/oleObject1.bin")
    parsed = cfb.read_cfb(ole)
    assert "Equation Native" in parsed.streams
    assert len(parsed.streams["\x01Ole"]) == 20
    comp = cfb.parse_compobj(parsed.streams["\x01CompObj"])
    assert comp["progid"].lower() == "equation.dsmt4"
    assert comp["user_type"] == "\x4d\x61\x74\x68\x54\x79\x70\x65 6.0 Equation"
    assert comp["clipboard_format"] == "\x4d\x61\x74\x68\x54\x79\x70\x65 EF"
    # the payload extractor must not mistake foreign equation data for ours
    assert cfb.extract_equation_json(ole) is None


def test_extract_ignores_garbage():
    assert cfb.extract_equation_json(b"not a compound file") is None
    assert cfb.extract_equation_json(cfb.build_cfb({"Other": b"hello"})) is None
