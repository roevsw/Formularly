from lxml import etree

from equation_editor.feqdoc import ommlast
from equation_editor.feqdoc.ooxml import parse_xml

M = "http://schemas.openxmlformats.org/officeDocument/2006/math"


def _omml(body: str):
    return parse_xml(f'<m:oMath xmlns:m="{M}">{body}</m:oMath>')


def test_fraction_roundtrip():
    el = _omml("<m:f><m:num><m:r><m:t>a</m:t></m:r></m:num>"
               "<m:den><m:r><m:t>b</m:t></m:r></m:den></m:f>")
    ast = ommlast.omml_to_ast(el)
    assert ast["type"] == "math"
    node = ast["children"][0]
    assert node["type"] == "template" and node["template"] == "frac"
    assert ommlast.ast_plain_text(ast) == "ab"
    back = ommlast.ast_to_omml(ast, display=False)
    assert back.tag == f"{{{M}}}oMath"
    assert ommlast.ast_plain_text(ommlast.omml_to_ast(back)) == "ab"


def test_scripts_and_root():
    el = _omml("<m:rad><m:radPr><m:degHide m:val=\"1\"/></m:radPr><m:deg/>"
               "<m:e><m:sSup><m:e><m:r><m:t>x</m:t></m:r></m:e>"
               "<m:sup><m:r><m:t>2</m:t></m:r></m:sup></m:sSup></m:e></m:rad>")
    ast = ommlast.omml_to_ast(el)
    root = ast["children"][0]
    assert root["template"] == "root"
    script = root["slots"][0][0]
    assert script["template"] == "scripts"
    assert script["props"]["hasSup"] is True and script["props"]["hasSub"] is False
    latex = ommlast.ast_to_latex(ast)
    assert "\\sqrt" in latex and "^{2}" in latex


def test_nary_fence_matrix():
    el = _omml("<m:nary><m:naryPr><m:chr m:val=\"∫\"/><m:limLoc m:val=\"subSup\"/>"
               "</m:naryPr><m:sub><m:r><m:t>0</m:t></m:r></m:sub>"
               "<m:sup><m:r><m:t>1</m:t></m:r></m:sup><m:e><m:r><m:t>x</m:t></m:r></m:e></m:nary>")
    ast = ommlast.omml_to_ast(el)
    nary = ast["children"][0]
    assert nary["template"] == "nary" and nary["props"]["op"] == "∫"
    el = _omml("<m:d><m:dPr><m:begChr m:val=\"[\"/><m:endChr m:val=\"]\"/></m:dPr>"
               "<m:e><m:r><m:t>y</m:t></m:r></m:e></m:d>")
    fence = ommlast.omml_to_ast(el)["children"][0]
    assert fence["template"] == "fence" and fence["props"]["left"] == "["
    el = _omml("<m:m><m:mr><m:e><m:r><m:t>1</m:t></m:r></m:e><m:e><m:r><m:t>2</m:t></m:r></m:e></m:mr>"
               "<m:mr><m:e><m:r><m:t>3</m:t></m:r></m:e><m:e><m:r><m:t>4</m:t></m:r></m:e></m:mr></m:m>")
    matrix = ommlast.omml_to_ast(el)["children"][0]
    assert matrix["type"] == "matrix"
    assert len(matrix["rows"]) == 2 and len(matrix["rows"][0]["cells"]) == 2
    back = ommlast.ast_to_omml(ommlast.omml_to_ast(_omml(
        "<m:m><m:mr><m:e><m:r><m:t>1</m:t></m:r></m:e></m:mr></m:m>")), display=False)
    assert ommlast.ast_plain_text(ommlast.omml_to_ast(back)) == "1"


def test_accents_and_overunder():
    el = _omml("<m:acc><m:accPr><m:chr m:val=\"^\"/></m:accPr><m:e><m:r><m:t>v</m:t></m:r></m:e></m:acc>")
    acc = ommlast.omml_to_ast(el)["children"][0]
    assert acc["type"] == "template" and acc["template"] == "accent"
    assert acc["props"]["kind"] == "hat"
    el = _omml("<m:bar><m:barPr><m:pos m:val=\"top\"/></m:barPr><m:e><m:r><m:t>z</m:t></m:r></m:e></m:bar>")
    bar = ommlast.omml_to_ast(el)["children"][0]
    assert bar["template"] == "overunder" and bar["props"]["kind"] == "overline"
    back = ommlast.ast_to_omml(ommlast.omml_to_ast(el), display=False)
    assert ommlast.ast_plain_text(ommlast.omml_to_ast(back)) == "z"


def test_run_style_roles():
    el = _omml("<m:r><m:rPr><m:sty m:val=\"p\"/></m:rPr><m:t>sin</m:t></m:r>"
               "<m:r><m:t>x</m:t></m:r>")
    ast = ommlast.omml_to_ast(el)
    roles = [c.get("role") for c in ast["children"]]
    assert roles[0] == "function"
    assert "variable" in roles
    assert ommlast.ast_plain_text(ast) == "sinx"


def test_omml_para_display():
    el = parse_xml(f'<m:oMathPara xmlns:m="{M}"><m:oMath><m:r><m:t>x</m:t></m:r></m:oMath></m:oMathPara>')
    ast = ommlast.omml_to_ast(el, kind="display")
    assert ast["style"] == "display"
    display = ommlast.ast_to_omml(ast, display=True)
    assert display.tag == f"{{{M}}}oMathPara"
    assert display.find(f"{{{M}}}oMath") is not None
