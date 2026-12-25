"""Tests for the user-supplied TDL translator interpreter."""
from __future__ import annotations

import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
_TESTS_DIR = pathlib.Path(__file__).resolve().parent
if str(_TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(_TESTS_DIR))
from isolation_support import module_isolation  # noqa: E402

setUpModule, tearDownModule = module_isolation("formularly-tdl-test-")

from equation_editor.tdl import (  # noqa: E402
    TDLDocument,
    TDLError,
    TDLParseError,
    TDLTranslator,
    TDLUnsupportedError,
    ast_to_tdl_objects,
    codec_to_formularly,
    create_tdl_translator,
    equation_from_source,
    equation_to_source,
    inspect_tdl,
    load_tdl_file,
    parse_tdl,
    translate_payload,
    translate_with_tdl,
)


def load_fixture():
    return json.loads((ROOT / "tests" / "fixtures" / "tdl-cases.json").read_text(encoding="utf-8"))


def make_translator(definition):
    options = {"filename": definition.get("filename") or "<tdl>"}
    if definition.get("files"):
        options["files"] = definition["files"]
    return create_tdl_translator(definition["tdl"], options)


class FixtureCaseTests(unittest.TestCase):
    def test_fixture_cases(self):
        fixture = load_fixture()
        for case in fixture["cases"]:
            definition = fixture["translators"][case["translator"]]
            with self.subTest(case["name"]):
                if case.get("expected_error_code"):
                    with self.assertRaises(Exception) as ctx:
                        make_translator(definition).translate(case["ast"], case.get("options") or {})
                    self.assertEqual(getattr(ctx.exception, "code", None), case["expected_error_code"])
                    if case.get("expected_error"):
                        self.assertEqual(str(ctx.exception), case["expected_error"])
                else:
                    result = make_translator(definition).translate_detailed(case["ast"], case.get("options") or {})
                    self.assertEqual(result["text"], case["expected"])
                    self.assertIsInstance(result["warnings"], list)

    def test_fixture_has_wide_coverage(self):
        fixture = load_fixture()
        names = {case["name"] for case in fixture["cases"]}
        self.assertIn("basic fraction", names)
        self.assertIn("mathml variables and builtins", names)
        self.assertIn("composite matrix", names)
        self.assertIn("pile three rows extension", names)
        self.assertGreaterEqual(len(fixture["cases"]), 25)


class ParserTests(unittest.TestCase):
    def test_header_settings_variables_and_includes(self):
        fixture = load_fixture()
        definition = fixture["translators"]["include-override"]
        document = parse_tdl(definition["tdl"], {"filename": definition["filename"], "files": definition["files"]})
        self.assertIsInstance(document, TDLDocument)
        self.assertEqual(document.header["title"], "Include")
        self.assertEqual(document.header["version"], "1.0")
        self.assertEqual(document.sources, ["main.tdl", "base.tdl"])
        self.assertEqual(document.variables["Open"]["value"], "[")
        self.assertEqual(document.variables["Close"]["value"], "]")
        self.assertEqual(document.rules["char/0x0078"].value, "X")
        info = inspect_tdl(document)
        self.assertEqual(info["header"]["title"], "Include")
        self.assertIn("Open", info["variables"])
        self.assertIn("eqn", info["rules"])
        self.assertEqual(info["settings"]["sepchar"], "#")

        mathml = parse_tdl(fixture["translators"]["mathml-style"]["tdl"], {"filename": "mathml.tdl"})
        self.assertEqual(mathml.settings["vardelims"], "()")
        self.assertEqual(mathml.variables["ns"]["value"], "")
        latex = parse_tdl(fixture["translators"]["lesson-latex"]["tdl"], {"filename": "lesson.tdl"})
        self.assertEqual(latex.settings["escchar"], "@")

    def test_bom_and_crlf_and_comments(self):
        source = '\ufeff// leading comment\r\n\x4d\x61\x74\x68\x54\x79\x70\x65 Output Translator 1.0: "BOM", "crlf", language\r\n/* block\r\ncomment */\r\neqn = "a" "b#"; char/0x0078 = "x"; slot/1 = "#"; slot/t = "#";\r\n'
        document = parse_tdl(source, {"filename": "crlf.tdl"})
        self.assertEqual(document.header["title"], "BOM")
        self.assertEqual(TDLTranslator(document).translate({"version": 1, "type": "math", "style": "display", "children": [{"type": "char", "value": "x"}]}), "abx")

    def test_malformed_translators_report_details(self):
        with self.assertRaises(TDLParseError) as ctx:
            parse_tdl('\x4d\x61\x74\x68\x54\x79\x70\x65 Output Translator 1.0: "Bad", "bad", language\neqn = "unterminated;\n', {"filename": "bad.tdl"})
        self.assertEqual(ctx.exception.code, "unterminated_string")
        self.assertEqual(ctx.exception.file, "bad.tdl")
        self.assertGreaterEqual(ctx.exception.line, 2)
        with self.assertRaises(TDLParseError) as ctx:
            parse_tdl('eqn = "x"; /* open comment', {"filename": "comment.tdl"})
        self.assertEqual(ctx.exception.code, "unterminated_comment")
        with self.assertRaises(TDLParseError) as ctx:
            parse_tdl('eqn "x";', {"filename": "syntax.tdl"})
        self.assertEqual(ctx.exception.code, "tdl_parse_error")
        with self.assertRaises(TDLParseError) as ctx:
            parse_tdl('include "missing.tdl";', {"filename": "main.tdl", "files": {}})
        self.assertEqual(ctx.exception.code, "include_not_found")
        with self.assertRaises(TDLParseError) as ctx:
            parse_tdl('include "a.tdl";', {"filename": "a.tdl", "files": {"a.tdl": 'include "a.tdl";'}})
        self.assertEqual(ctx.exception.code, "include_cycle")
        with self.assertRaises(TDLParseError) as ctx:
            parse_tdl('include "../outside.tdl";', {"filename": "main.tdl", "files": {"../outside.tdl": 'eqn = "";'}})
        self.assertEqual(ctx.exception.code, "include_outside_root")
        with self.assertRaises(TDLParseError) as ctx:
            parse_tdl('include "/etc/passwd";', {"filename": "main.tdl", "files": {}})
        self.assertEqual(ctx.exception.code, "include_outside_root")
        with self.assertRaises(TDLParseError) as ctx:
            parse_tdl('include "a.tdl";', {
                "filename": "main.tdl", "maxIncludeDepth": 2,
                "files": {"a.tdl": 'include "b.tdl";', "b.tdl": 'include "c.tdl";', "c.tdl": 'eqn = "#";'},
            })
        self.assertEqual(ctx.exception.code, "include_depth")

    def test_include_map_nested_and_custom_resolver(self):
        files = {
            "rules/outer.tdl": 'include "inner.tdl";',
            "rules/inner.tdl": 'eqn = "ok#"; char/0x0078 = "x"; slot/1 = "#"; slot/t = "#";',
        }
        document = parse_tdl('include "rules/outer.tdl";', {"filename": "main.tdl", "files": files})
        self.assertEqual(document.sources, ["main.tdl", "rules/outer.tdl", "rules/inner.tdl"])
        ast = {"version": 1, "type": "math", "style": "display", "children": [{"type": "char", "value": "x"}]}
        self.assertEqual(TDLTranslator(document).translate(ast), "okx")

        seen = []

        def resolver(name, info):
            seen.append((name, info["fromFile"]))
            return 'eqn = "resolved#"; char/0x0078 = "x"; slot/1 = "#"; slot/t = "#";'

        resolved = parse_tdl('include "a.tdl";', {"filename": "main.tdl", "resolveInclude": resolver})
        self.assertEqual(seen, [("a.tdl", "main.tdl")])
        self.assertEqual(TDLTranslator(resolved).translate(ast), "resolvedx")

    def test_input_translator_dialect_is_rejected(self):
        fixture = load_fixture()
        definition = fixture["translators"]["input-dialect"]
        with self.assertRaises(TDLUnsupportedError) as ctx:
            parse_tdl(definition["tdl"], {"filename": definition["filename"]})
        self.assertEqual(ctx.exception.code, "tdl_input_dialect")


class FileLoaderTests(unittest.TestCase):
    def test_load_tdl_file_and_traversal_rejection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "base.tdl").write_text('var/"Tag" = "B"; eqn = "<Tag>#"; char/0x0078 = "x"; slot/1 = "#"; slot/t = "#";', encoding="utf-8")
            (root / "main.tdl").write_text('\x4d\x61\x74\x68\x54\x79\x70\x65 Output Translator 1.0: "File", "file loader", language\ninclude "base.tdl";\n', encoding="utf-8")
            document = load_tdl_file(root / "main.tdl")
            self.assertEqual(document.header["title"], "File")
            translator = TDLTranslator(document, {"filename": str(root / "main.tdl")})
            ast = {"version": 1, "type": "math", "style": "display", "children": [{"type": "char", "value": "x"}]}
            self.assertEqual(translator.translate(ast), "Bx")
            self.assertEqual(document.sources, [str((root / "main.tdl").resolve()), str((root / "base.tdl").resolve())])

            outside = root.parent / (root.name + "-outside.tdl")
            outside.write_text('eqn = "outside";', encoding="utf-8")
            try:
                (root / "escape.tdl").write_text('include "../' + outside.name + '";', encoding="utf-8")
                with self.assertRaises(TDLParseError) as ctx:
                    load_tdl_file(root / "escape.tdl")
                self.assertEqual(ctx.exception.code, "include_outside_root")
            finally:
                outside.unlink(missing_ok=True)


class AdapterTests(unittest.TestCase):
    def _translator(self, name="lesson-latex"):
        fixture = load_fixture()
        return make_translator(fixture["translators"][name])

    def test_latex_and_mathml_adapters(self):
        translator = self._translator()
        self.assertEqual(translator.translate(equation_from_source("x^2 + 1", "latex")), "\\[x^{2} + 1\\]")
        self.assertEqual(translator.translate(equation_from_source("\\frac{a}{b}", "latex")), "\\[\\frac{a}{b}\\]")
        self.assertEqual(translator.translate(equation_from_source("x_1^2 + x^3", "latex")), "\\[x_{1}^{2} + x^{3}\\]")
        self.assertEqual(translator.translate(equation_from_source("x", "latex", {"inline": True})), "$x$")
        mathml = equation_from_source("<math><mi>x</mi><mo>+</mo><mn>1</mn></math>", "mathml")
        self.assertEqual(translator.translate(mathml), "\\[x + 1\\]")
        self.assertEqual(translate_with_tdl(equation_from_source("x + 1", "latex"), load_fixture()["translators"]["lesson-latex"]["tdl"], {"filename": "lesson.tdl"}), "\\[x + 1\\]")

    def test_equation_to_source_formats(self):
        ast = equation_from_source("\\frac{a}{b}", "latex")
        self.assertEqual(equation_to_source(ast, "latex"), "\\frac{a}{b}")
        self.assertIn("<mfrac>", equation_to_source(ast, "mathml"))
        payload = json.loads(equation_to_source(ast, "json"))
        self.assertEqual(payload["type"], "math")
        self.assertIn("a", equation_to_source(ast, "text"))

    def test_codec_to_formularly_shapes(self):
        from equation_editor.latexcodec.parser import parse_latex_ast

        doc = codec_to_formularly(parse_latex_ast("x^2 + \\frac{a}{b}"))
        self.assertEqual(doc["type"], "math")
        types = [node["type"] for node in doc["children"]]
        self.assertIn("template", types)
        templates = [node.get("template") for node in doc["children"] if node["type"] == "template"]
        self.assertIn("scripts", templates)
        self.assertIn("frac", templates)

    def test_unsupported_nodes_and_missing_rules(self):
        translator = self._translator()
        for node in (
            {"type": "chem-structure", "props": {"smiles": "CCO"}},
            {"type": "orbital", "props": {"config": "1s2"}},
            {"type": "lewis", "props": {"element": "O"}},
        ):
            with self.assertRaises(TDLError) as ctx:
                translator.translate({"version": 1, "type": "math", "style": "display", "children": [node]})
            self.assertEqual(ctx.exception.code, "unsupported_node")
        minimal = parse_tdl('eqn = "#";', {"filename": "minimal.tdl"})
        frac_ast = {"version": 1, "type": "math", "style": "display", "children": [{"type": "template", "template": "frac", "slots": [[{"type": "char", "value": "a"}], [{"type": "char", "value": "b"}]], "props": {}}]}
        with self.assertRaises(TDLError) as ctx:
            TDLTranslator(minimal).translate(frac_ast)
        self.assertEqual(ctx.exception.code, "no_rule")
        self.assertEqual(TDLTranslator(minimal, {"lenient": True}).translate(frac_ast), "ab")

    def test_error_rules_expand_builtins(self):
        translator = self._translator("errors")
        with self.assertRaises(TDLError) as ctx:
            translator.translate({"version": 1, "type": "math", "style": "display", "children": [{"type": "template", "template": "frac", "slots": [[{"type": "char", "value": "a"}], [{"type": "char", "value": "b"}]], "props": {}}]})
        self.assertEqual(ctx.exception.code, "tdl_unsupported")
        self.assertEqual(str(ctx.exception), "No template frac (frac) in errors.tdl")
        with self.assertRaises(TDLError) as ctx:
            translator.translate({"version": 1, "type": "math", "style": "display", "children": [{"type": "char", "value": "@"}]})
        self.assertEqual(str(ctx.exception), "No character U+0040 '@'")

    def test_unknown_variables_expand_to_empty(self):
        source = 'eqn = "<Missing>#"; char/0x0078 = "x"; slot/1 = "#"; slot/t = "#";'
        ast = {"version": 1, "type": "math", "style": "display", "children": [{"type": "char", "value": "x"}]}
        quiet = create_tdl_translator(source, {"filename": "vars.tdl"})
        self.assertEqual(quiet.translate_detailed(ast)["warnings"], [])
        noisy = create_tdl_translator(source, {"filename": "vars.tdl", "warnUnknownVariables": True})
        result = noisy.translate_detailed(ast)
        self.assertEqual(result["text"], "x")
        self.assertEqual(result["warnings"][0]["variable"], "Missing")

    def test_object_tree_shape(self):
        doc = equation_from_source("\\frac{a}{b} + x_1", "latex")
        root = ast_to_tdl_objects(doc)
        self.assertEqual(root["type"], "eqn")
        self.assertTrue(any(node.get("type") == "frac" for node in root["contentNodes"]))
        inline = ast_to_tdl_objects(doc, {"inline": True, "eqnData": "AABB"})
        self.assertEqual(inline["selectors"], ["eqndata", "inline"])

    def test_translate_payload(self):
        fixture = load_fixture()
        tdl = fixture["translators"]["lesson-latex"]["tdl"]
        result = translate_payload({"tdl": tdl, "format": "latex", "source": "x + 1"})
        self.assertTrue(result["ok"])
        self.assertEqual(result["text"], "\\[x + 1\\]")
        with self.assertRaises(ValueError):
            translate_payload({"format": "latex", "source": "x"})
        with self.assertRaises(TDLError):
            translate_payload({"tdl": fixture["translators"]["errors"]["tdl"], "format": "latex", "source": "\\frac{a}{b}"})


class CliTests(unittest.TestCase):
    def _run(self, args, input_text=None):
        env = dict(os.environ)
        env["PYTHONPATH"] = str(ROOT) + os.pathsep + env.get("PYTHONPATH", "")
        return subprocess.run(
            [sys.executable, "-m", "equation_editor.tdl", *args],
            input=input_text, capture_output=True, text=True, encoding="utf-8",
            cwd=str(ROOT), env=env, timeout=60,
        )

    def test_cli_translate_inspect_and_convert(self):
        fixture = load_fixture()
        with tempfile.TemporaryDirectory() as tmp:
            tdl_path = pathlib.Path(tmp) / "lesson.tdl"
            tdl_path.write_text(fixture["translators"]["lesson-latex"]["tdl"], encoding="utf-8")
            run = self._run(["--tdl", str(tdl_path), "--from", "latex", "--input", "x + 1"])
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(run.stdout.strip(), "\\[x + 1\\]")

            input_path = pathlib.Path(tmp) / "input.tex"
            input_path.write_text("x + 1", encoding="utf-8")
            from_file = self._run(["--tdl", str(tdl_path), "--from", "latex", "--input", str(input_path)])
            self.assertEqual(from_file.returncode, 0, from_file.stderr)
            self.assertEqual(from_file.stdout.strip(), "\\[x + 1\\]")

            stdin_run = self._run(["--tdl", str(tdl_path), "--from", "latex", "--input", "-"], input_text="\\frac{a}{b}\n")
            self.assertEqual(stdin_run.returncode, 0, stdin_run.stderr)
            self.assertEqual(stdin_run.stdout.strip(), "\\[\\frac{a}{b}\\]")

            out_path = pathlib.Path(tmp) / "out.txt"
            written = self._run(["--tdl", str(tdl_path), "--from", "latex", "--input", "x + 1", "--output", str(out_path)])
            self.assertEqual(written.returncode, 0, written.stderr)
            self.assertEqual(out_path.read_text(encoding="utf-8"), "\\[x + 1\\]")
            as_json = self._run(["--tdl", str(tdl_path), "--from", "latex", "--input", "x + 1", "--json"])
            self.assertEqual(as_json.returncode, 0, as_json.stderr)
            self.assertEqual(json.loads(as_json.stdout)["text"], "\\[x + 1\\]")

            inspected = self._run(["--tdl", str(tdl_path), "--inspect", "--json"])
            self.assertEqual(inspected.returncode, 0, inspected.stderr)
            info = json.loads(inspected.stdout)
            self.assertEqual(info["header"]["title"], "Lesson LaTeX")
            self.assertIn("frac", info["rules"])

            listed = self._run(["--tdl", str(tdl_path), "--list-rules"])
            self.assertEqual(listed.returncode, 0, listed.stderr)
            self.assertIn("char/0x0078", listed.stdout)

            convert = self._run(["--from", "latex", "--to", "mathml", "--input", "\\frac{a}{b}"])
            self.assertEqual(convert.returncode, 0, convert.stderr)
            self.assertIn("<mfrac>", convert.stdout)

            back = self._run(["--from", "mathml", "--to", "latex", "--input", "<math><mfrac><mi>a</mi><mi>b</mi></mfrac></math>"])
            self.assertEqual(back.returncode, 0, back.stderr)
            self.assertIn("\\frac{a}{b}", back.stdout)

            errors_path = pathlib.Path(tmp) / "errors.tdl"
            errors_path.write_text(fixture["translators"]["errors"]["tdl"], encoding="utf-8")
            bad = self._run(["--tdl", str(errors_path), "--from", "latex", "--input", "\\frac{a}{b}"])
            self.assertEqual(bad.returncode, 3)

    def test_cli_error_rule_exit_code_and_json(self):
        fixture = load_fixture()
        with tempfile.TemporaryDirectory() as tmp:
            tdl_path = pathlib.Path(tmp) / "errors.tdl"
            tdl_path.write_text(fixture["translators"]["errors"]["tdl"], encoding="utf-8")
            run = self._run(["--tdl", str(tdl_path), "--from", "latex", "--input", "\\frac{a}{b}"])
            self.assertEqual(run.returncode, 3)
            self.assertIn("No template frac", run.stderr)
            as_json = self._run(["--tdl", str(tdl_path), "--from", "latex", "--input", "\\frac{a}{b}", "--json"])
            self.assertEqual(as_json.returncode, 3)
            payload = json.loads(as_json.stdout)
            self.assertFalse(payload["ok"])
            self.assertEqual(payload["code"], "tdl_unsupported")


class ServerEndpointTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import threading
        from equation_editor.server import make_server

        cls.server = make_server("127.0.0.1", 0, quiet=True)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)

    def _post(self, payload):
        import urllib.error
        import urllib.request

        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/tdl/translate",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-Formularly-Client": "local"},
        )
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def test_translate_endpoint(self):
        fixture = load_fixture()
        tdl = fixture["translators"]["lesson-latex"]["tdl"]
        status, data = self._post({"tdl": tdl, "format": "latex", "source": "x^2 + 1"})
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(data["text"], "\\[x^{2} + 1\\]")

        status, data = self._post({"tdl": tdl, "format": "json", "ast": {"version": 1, "type": "math", "style": "display", "children": [{"type": "char", "value": "x"}]}})
        self.assertEqual(status, 200)
        self.assertEqual(data["text"], "\\[x\\]")

        status, data = self._post({"format": "latex", "source": "x"})
        self.assertEqual(status, 400)
        self.assertFalse(data["ok"])

        status, data = self._post({"tdl": fixture["translators"]["errors"]["tdl"], "format": "latex", "source": "\\frac{a}{b}"})
        self.assertEqual(status, 422)
        self.assertEqual(data["error_code"], "tdl_unsupported")
        self.assertIn("No template frac", data["error"])


class ReferenceTranslatorTests(unittest.TestCase):
    def test_reference_translators_when_directory_is_supplied(self):
        directory = os.environ.get("FORMULARLY_TDL_REFERENCE_DIR")
        if not directory:
            self.skipTest("FORMULARLY_TDL_REFERENCE_DIR is not set")
        latex = TDLTranslator(load_tdl_file(pathlib.Path(directory) / "LaTeX.tdl"))
        self.assertEqual(latex.translate(equation_from_source("x^2 + 1", "latex")), "\\[x^2 + 1\\]")
        self.assertEqual(latex.translate(equation_from_source("\\frac{a}{b}", "latex")), "\\[\\frac{a}{b}\\]")
        mathml = TDLTranslator(load_tdl_file(pathlib.Path(directory) / "MathML2Base.tdl"))
        output = mathml.translate(equation_from_source("x^2", "latex"))
        self.assertIn("<msup>", output)
        self.assertIn("<mi>x</mi>", output)

    def test_javascript_parity_when_node_is_available(self):
        node = os.environ.get("FORMULARLY_NODE") or shutil.which("node")
        if not node:
            self.skipTest("node is not available")
        fixture = load_fixture()
        definition = fixture["translators"]["lesson-latex"]
        with tempfile.TemporaryDirectory() as tmp:
            tdl_path = pathlib.Path(tmp) / "lesson.tdl"
            tdl_path.write_text(definition["tdl"], encoding="utf-8")
            run = subprocess.run(
                [node, str(ROOT / "scripts" / "tdl.mjs"), "--tdl", str(tdl_path), "--from", "latex", "--input", "x^2 + 1"],
                capture_output=True, text=True, encoding="utf-8", cwd=str(ROOT), timeout=60,
            )
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout.strip(), "\\[x^{2} + 1\\]")



if __name__ == "__main__":
    unittest.main()
