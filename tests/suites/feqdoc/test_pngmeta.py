import pytest

from equation_editor.feqdoc import pngmeta


def test_png_text_roundtrip():
    png = pngmeta.encode_png(40, 20)
    payload = '{"id":"eq_ABCDEFGHJKLM","latex":"\\frac{a}{b}","note":"ünïcode ✓"}'
    out = pngmeta.write_png_text(png, {"formularly.equation": payload})
    assert pngmeta.png_size(out) == (40, 20)
    assert pngmeta.read_equation_payload(out) == payload
    text = pngmeta.read_png_text(out)
    assert text["formularly.equation"] == payload
    assert "FormularlyEquation" in text


def test_replacing_payload_does_not_grow_file():
    png = pngmeta.encode_png(40, 20)
    a = pngmeta.write_png_text(png, {"formularly.equation": '{"id":"eq_ONE"}'})
    b = pngmeta.write_png_text(a, {"formularly.equation": '{"id":"eq_TWO"}'})
    c = pngmeta.write_png_text(b, {"formularly.equation": '{"id":"eq_3"}'})
    assert pngmeta.read_equation_payload(c) == '{"id":"eq_3"}'
    assert len(b) == len(c) or abs(len(b) - len(c)) < 20
    assert len(c) < len(a) + 120


def test_strip_payload():
    png = pngmeta.encode_png(8, 8)
    out = pngmeta.write_png_text(png, {"formularly.equation": '{"id":"eq_X"}'})
    stripped = pngmeta.strip_equation_payload(out)
    assert pngmeta.read_equation_payload(stripped) is None
    assert pngmeta.png_size(stripped) == (8, 8)


def test_placeholder_png_has_payload_capacity():
    png = pngmeta.placeholder_png(60, 30)
    assert pngmeta.png_size(png) == (60, 30)
    out = pngmeta.write_png_text(png, {"formularly.equation": '{"id":"eq_1"}'})
    assert pngmeta.read_equation_payload(out) == '{"id":"eq_1"}'


def test_invalid_png_raises():
    with pytest.raises(pngmeta.PngError):
        list(pngmeta.iter_chunks(b"not a png"))
