"""Checks for the icon pipeline: containers, rasteriser, generated tree, wiring.

Run from the repository root with:

    python3 -m unittest tests.test_icon_pipeline -v

or directly:

    python3 tests/test_icon_pipeline.py
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from io import BytesIO
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for candidate in (ROOT / "scripts", ROOT):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

try:  # noqa: E402
    from iconkit import builder, checks, containers, svg  # noqa: E402
    from iconkit.targets import ASSETS  # noqa: E402
    from PIL import Image  # noqa: E402
except ImportError as exc:  # pragma: no cover - only when the test requirements are missing
    raise unittest.SkipTest(
        "the icon pipeline tests need numpy and Pillow ("
        + str(exc)
        + "); install the development requirements (requirements-dev.txt)"
    )

import numpy as np  # noqa: E402


def generated_root() -> Path:
    """Where the generated tree lives: beside the sources or synced into a project."""
    local = ROOT / "assets" / "generated"
    if local.is_dir():
        return local
    return ROOT


def source_root() -> Path:
    for candidate in (ROOT / "assets" / "source", ROOT / "assets" / "icons"):
        if (candidate / "formularly-mark.svg").exists():
            return candidate
    raise FileNotFoundError("vector icon sources not found")


def project_root() -> Path | None:
    for candidate in [ROOT, *ROOT.parents]:
        if ((candidate / "app" / "manifest.webmanifest").exists()
                and (candidate / "office").is_dir()
                and (candidate / "equation_editor").is_dir()):
            return candidate
    return None


def _rgba(size: int, colour: tuple[int, int, int, int]) -> bytes:
    return bytes(colour) * (size * size)


class PngTests(unittest.TestCase):
    def test_round_trip(self):
        pixels = _rgba(8, (10, 20, 30, 255))
        data = containers.encode_png(8, 8, pixels)
        header = containers.read_png_header(data)
        self.assertEqual((header.width, header.height, header.bit_depth, header.color_type), (8, 8, 8, 6))
        decoded = np.asarray(Image.open(BytesIO(data)).convert("RGBA"))
        self.assertEqual(decoded.shape, (8, 8, 4))
        self.assertTrue((decoded[..., 3] == 255).all())
        self.assertEqual(tuple(decoded[4, 4]), (10, 20, 30, 255))

    def test_rejects_short_buffer(self):
        with self.assertRaises(ValueError):
            containers.encode_png(4, 4, b"\x00" * 10)

    def test_rejects_non_png(self):
        with self.assertRaises(ValueError):
            containers.read_png_header(b"GIF89a" + b"\x00" * 32)


class IcoTests(unittest.TestCase):
    def _icon(self):
        images = []
        for size in (16, 32, 256):
            pixels = _rgba(size, (30, 60, 90, 255))
            if size >= 256:
                images.append((size, containers.encode_png(size, size, pixels), "png"))
            else:
                images.append((size, pixels, "bmp"))
        return containers.build_ico(images)

    def test_directory(self):
        data = self._icon()
        entries = containers.parse_ico(data)
        self.assertEqual([entry.width for entry in entries], [16, 32, 256])
        self.assertEqual({entry.encoding for entry in entries}, {"bmp", "png"})
        self.assertTrue(all(entry.bit_count == 32 for entry in entries))

    def test_pillow_reads_every_image(self):
        data = self._icon()
        image = Image.open(BytesIO(data))
        self.assertEqual(sorted(image.info["sizes"]), [(16, 16), (32, 32), (256, 256)])
        for size in (16, 32, 256):
            image.size = (size, size)
            frame = np.asarray(image.convert("RGBA"))
            self.assertEqual(frame.shape, (size, size, 4))
            self.assertEqual(tuple(frame[size // 2, size // 2]), (30, 60, 90, 255))

    def test_rejects_size_mismatch(self):
        png = containers.encode_png(32, 32, _rgba(32, (0, 0, 0, 255)))
        with self.assertRaises(ValueError):
            containers.build_ico([(16, png, "png")])

    def test_rejects_unknown_encoding(self):
        with self.assertRaises(ValueError):
            containers.build_ico([(16, b"\x00" * 16, "jpeg")])

    def test_parse_rejects_truncated(self):
        data = self._icon()
        with self.assertRaises(ValueError):
            containers.parse_ico(data[:-10])


class IcnsTests(unittest.TestCase):
    def test_chunks(self):
        png16 = containers.encode_png(16, 16, _rgba(16, (1, 2, 3, 255)))
        png128 = containers.encode_png(128, 128, _rgba(128, (4, 5, 6, 255)))
        data = containers.build_icns([("icp4", png16), ("ic07", png128)])
        chunks = containers.parse_icns(data)
        self.assertEqual([chunk[0] for chunk in chunks], ["icp4", "ic07"])
        self.assertEqual(containers.decode_png_size(chunks[1][2]), (128, 128))
        image = Image.open(BytesIO(data))
        image.load()
        self.assertEqual(image.size, (128, 128))

    def test_rejects_unknown_type(self):
        with self.assertRaises(ValueError):
            containers.build_icns([("zzzz", containers.encode_png(16, 16, _rgba(16, (0, 0, 0, 255))))])

    def test_rejects_wrong_pixel_size(self):
        with self.assertRaises(ValueError):
            containers.build_icns([("ic07", containers.encode_png(64, 64, _rgba(64, (0, 0, 0, 255))))])

    def test_parse_rejects_bad_length(self):
        with self.assertRaises(ValueError):
            containers.parse_icns(b"icns" + (99).to_bytes(4, "big"))


class RasteriserTests(unittest.TestCase):
    def test_rounded_rect_corners_are_clear(self):
        document = svg.parse_svg(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
            '<rect x="0" y="0" width="64" height="64" rx="16" fill="#336699"/>'
            "</svg>"
        )
        pixels = np.frombuffer(svg.render(document, 64), dtype=np.uint8).reshape(64, 64, 4)
        self.assertEqual(pixels[0, 0, 3], 0)
        self.assertEqual(pixels[0, -1, 3], 0)
        self.assertEqual(pixels[32, 32, 3], 255)
        self.assertEqual(tuple(pixels[32, 32, :3]), (0x33, 0x66, 0x99))

    def test_linear_gradient_runs_along_its_vector(self):
        document = svg.parse_svg(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><defs>'
            '<linearGradient id="g" gradientUnits="userSpaceOnUse" x1="0" y1="0" x2="64" y2="0">'
            '<stop offset="0" stop-color="#000000"/><stop offset="1" stop-color="#ffffff"/>'
            "</linearGradient></defs>"
            '<rect x="0" y="0" width="64" height="64" fill="url(#g)"/></svg>'
        )
        pixels = np.frombuffer(svg.render(document, 64), dtype=np.uint8).reshape(64, 64, 4)
        self.assertLess(pixels[32, 2, 0], 40)
        self.assertGreater(pixels[32, 61, 0], 215)
        self.assertLess(abs(int(pixels[2, 32, 0]) - int(pixels[61, 32, 0])), 3)

    def test_even_odd_counters(self):
        document = svg.parse_svg(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
            '<path fill="#000000" d="M 4,4 H 60 V 60 H 4 Z M 20,20 H 44 V 44 H 20 Z"/></svg>'
        )
        pixels = np.frombuffer(svg.render(document, 64), dtype=np.uint8).reshape(64, 64, 4)
        self.assertEqual(pixels[32, 32, 3], 0)
        self.assertEqual(pixels[10, 32, 3], 255)

    def test_curves_are_flattened(self):
        document = svg.parse_svg(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
            '<path fill="#000000" d="M 8,56 C 8,8 56,8 56,56 Z"/></svg>'
        )
        pixels = np.frombuffer(svg.render(document, 64), dtype=np.uint8).reshape(64, 64, 4)
        self.assertEqual(pixels[50, 32, 3], 255)
        self.assertEqual(pixels[10, 32, 3], 0)

    def test_unknown_element_is_reported(self):
        with self.assertRaises(ValueError):
            svg.parse_svg('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 8 8"><circle cx="4" cy="4" r="3"/></svg>')


class SourceTests(unittest.TestCase):
    def test_sources_are_plain_vectors(self):
        directory = source_root()
        for name in ("formularly-mark.svg", "formularly-eqe.svg"):
            text = (directory / name).read_text(encoding="utf-8")
            self.assertIn('viewBox="0 0 512 512"', text)
            self.assertIn("<path", text)
            self.assertNotIn("base64", text)
            self.assertNotIn("<image", text)
            svg.parse_svg(text)

    def test_mark_uses_the_brand_gradient(self):
        text = (source_root() / "formularly-mark.svg").read_text(encoding="utf-8")
        for stop in ("#2f63e8", "#1741a8", "#0d2c7a"):
            self.assertIn(stop, text)


class GeneratedTreeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out = generated_root()
        cls.sources = source_root()
        cls.rendered = builder.render_all(cls.sources)

    def test_tree_matches_sources(self):
        stale = [path for path, data in self.rendered.items()
                 if not (self.out / path).exists() or (self.out / path).read_bytes() != data]
        self.assertEqual(stale, [])

    def test_render_is_deterministic(self):
        again = builder.render_all(self.sources)
        self.assertEqual(sorted(again), sorted(self.rendered))
        for path in self.rendered:
            self.assertEqual(again[path], self.rendered[path], path)

    def test_manifest_matches_files(self):
        manifest = json.loads(builder.find_manifest(self.out).read_text(encoding="utf-8"))
        self.assertEqual(manifest["file_count"], len(self.rendered))
        self.assertEqual(manifest["generator"], "scripts/build_icons.py")
        self.assertEqual(manifest["sources"], ["formularly-eqe.svg", "formularly-mark.svg"])
        for item in manifest["files"]:
            data = (self.out / item["path"]).read_bytes()
            self.assertEqual(item["sha256"], builder.sha256(data))
            self.assertEqual(item["bytes"], len(data))

    def test_manifest_records_container_sizes(self):
        manifest = json.loads(builder.find_manifest(self.out).read_text(encoding="utf-8"))
        for item in manifest["files"]:
            data = (self.out / item["path"]).read_bytes()
            if item["path"].endswith(".png"):
                self.assertEqual(item["sizes"], [containers.read_png_header(data).width])
            elif item["path"].endswith(".ico"):
                self.assertEqual(item["sizes"], [entry.width for entry in containers.parse_ico(data)])
            elif item["path"].endswith(".icns"):
                self.assertEqual(item["sizes"], [containers.ICNS_TYPES[kind]
                                                for kind, _, _ in containers.parse_icns(data)])
            else:
                self.assertEqual(item["sizes"], [])

    def test_no_cache_files_in_tree(self):
        manifest = json.loads(builder.find_manifest(self.out).read_text(encoding="utf-8"))
        listed = [item["path"] for item in manifest["files"]]
        junk = [path for path in listed
                if path.endswith(".pyc") or any(part in ("__pycache__", ".pytest_cache") for part in path.split("/"))
                or path.rsplit("/", 1)[-1] in (".DS_Store", "Thumbs.db", "desktop.ini")]
        self.assertEqual(junk, [])
        self.assertTrue(all(not path.startswith("./") and ".." not in path.split("/") for path in listed))

    def test_every_asset_target_exists(self):
        missing = []
        for asset in ASSETS:
            if asset.kind == "png":
                missing += [asset.path.format(size=size) for size in asset.sizes
                            if not (self.out / asset.path.format(size=size)).exists()]
            elif not (self.out / asset.path).exists():
                missing.append(asset.path)
        self.assertEqual(missing, [])

    def test_total_size_is_modest(self):
        total = sum(len(data) for data in self.rendered.values())
        self.assertLess(total, 1_500_000, f"generated icons take {total} bytes")

    def test_container_checks_pass(self):
        results = checks.check_generated(self.out)
        failures = [f"{result.name}: {result.detail}" for result in results if not result.ok]
        self.assertEqual(failures, [])
        self.assertGreater(len(results), 80)


class IndependentRendererTests(unittest.TestCase):
    """The vector sources must be ordinary SVG, not just readable by our rasteriser."""

    def test_cairosvg_agrees_with_the_builtin_rasteriser(self):
        try:
            import cairosvg
        except Exception as exc:  # pragma: no cover - optional dependency
            self.skipTest(f"cairosvg unavailable: {exc}")
        for name in ("formularly-mark.svg", "formularly-eqe.svg"):
            text = (source_root() / name).read_text(encoding="utf-8")
            rendered = cairosvg.svg2png(bytestring=text.encode("utf-8"), output_width=256, output_height=256)
            reference = np.asarray(Image.open(BytesIO(rendered)).convert("RGBA")).astype(np.int16)
            mine = np.frombuffer(svg.render(svg.parse_svg(text), 256), dtype=np.uint8).reshape(256, 256, 4).astype(np.int16)
            self.assertEqual(reference.shape, mine.shape)
            difference = float(np.abs(reference - mine).mean())
            self.assertLess(difference, 2.5, f"{name}: mean difference {difference:.2f}/255")


class ContrastTests(unittest.TestCase):
    def test_glyph_contrast(self):
        for result in checks.check_contrast():
            self.assertTrue(result.ok, f"{result.name}: {result.detail}")


class ProjectWiringTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repo = project_root()
        if cls.repo is None:
            raise unittest.SkipTest("project files not present")
        cls.out = generated_root()

    def test_shipped_icons_match_generated_design(self):
        results = checks.check_fidelity(self.out, self.repo)
        failures = [f"{result.name}: {result.detail}" for result in results if not result.ok]
        self.assertEqual(failures, [])

    def test_manifests_and_pages_reference_existing_icons(self):
        results = checks.check_project(self.repo, self.out)
        failures = [f"{result.name}: {result.detail}" for result in results if not result.ok]
        self.assertEqual(failures, [])

    def test_project_copies_match_generated_tree(self):
        manifest = json.loads(builder.find_manifest(self.out).read_text(encoding="utf-8"))
        changed = [item["path"] for item in manifest["files"]
                   if not (self.repo / item["path"]).exists()
                   or (self.repo / item["path"]).read_bytes() != (self.out / item["path"]).read_bytes()]
        self.assertEqual(changed, [])

    def test_no_unaccounted_icon_files(self):
        manifest = json.loads(builder.find_manifest(self.out).read_text(encoding="utf-8"))
        listed = {item["path"] for item in manifest["files"]}
        extra = []
        for top in ("app", "desktop", "office", "packaging", "scripts"):
            base = self.repo / top
            if not base.is_dir():
                continue
            for path in sorted(base.rglob("*")):
                if path.is_file() and path.suffix.lower() in (".png", ".ico", ".icns"):
                    rel = path.relative_to(self.repo).as_posix()
                    if rel not in listed:
                        extra.append(rel)
        self.assertEqual(extra, [])


class ManifestCheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.tree = Path(self.tmp.name) / "generated"
        shutil.copytree(generated_root(), self.tree)

    def _write_manifest(self, mutate):
        path = self.tree / "manifest.json"
        manifest = json.loads(path.read_text(encoding="utf-8"))
        mutate(manifest)
        path.write_text(json.dumps(manifest), encoding="utf-8")

    def _results(self):
        return {result.name: result for result in checks.check_manifest(self.tree)}

    def test_accepts_the_generated_tree(self):
        failures = [result.name for result in checks.check_manifest(self.tree) if not result.ok]
        self.assertEqual(failures, [])

    def test_reports_a_wrong_file_count(self):
        self._write_manifest(lambda manifest: manifest.update(file_count=1))
        self.assertFalse(self._results()["manifest file list"].ok)

    def test_reports_a_wrong_byte_size(self):
        self._write_manifest(lambda manifest: manifest["files"][0].update(bytes=manifest["files"][0]["bytes"] + 1))
        self.assertFalse(self._results()["manifest checksums"].ok)

    def test_reports_wrong_pixel_sizes(self):
        def mutate(manifest):
            for item in manifest["files"]:
                if item["kind"] == "png":
                    item["sizes"] = [999]
                    break
        self._write_manifest(mutate)
        self.assertFalse(self._results()["generated size"].ok)


class CommandLineTests(unittest.TestCase):
    def _run(self, *args):
        return subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "build_icons.py"), *args],
            capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=str(ROOT),
        )

    def test_list_prints_every_target(self):
        completed = self._run("--list")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        for asset in ASSETS:
            self.assertIn(asset.path.split("{")[0], completed.stdout)

    def test_check_passes_on_generated_tree(self):
        completed = self._run("--check", "--out", str(generated_root()), "--source", str(source_root()))
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)

    def test_check_reports_a_stale_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "generated"
            builder.write_tree(builder.render_all(source_root()), copy)
            victim = copy / "desktop/build/icon.png"
            victim.write_bytes(victim.read_bytes()[:-1] + b"\x00")
            completed = self._run("--check", "--out", str(copy), "--source", str(source_root()))
            self.assertEqual(completed.returncode, 1)
            self.assertIn("desktop/build/icon.png", completed.stdout)

    def test_check_reports_an_unexpected_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "generated"
            builder.write_tree(builder.render_all(source_root()), copy)
            (copy / "desktop/build/leftover.png").write_bytes(b"x")
            completed = self._run("--check", "--out", str(copy), "--source", str(source_root()))
            self.assertEqual(completed.returncode, 1)
            self.assertIn("leftover.png", completed.stdout)

    def test_sync_writes_the_project_layout(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "project"
            project.mkdir()
            generated = Path(tmp) / "generated"
            completed = self._run("--sync", str(project), "--out", str(generated),
                                  "--source", str(source_root()), "--quiet")
            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            self.assertTrue((project / "desktop/build/icon.ico").exists())
            self.assertTrue((project / "app/favicon.ico").exists())
            self.assertTrue((project / "assets/icons-manifest.json").exists())
            self.assertTrue((project / "assets/source/formularly-mark.svg").exists())
            self.assertFalse((project / "manifest.json").exists())

    def test_check_accepts_a_synced_project(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "project"
            project.mkdir()
            builder.write_tree(builder.render_all(source_root()), project, manifest_rel=builder.PROJECT_MANIFEST)
            (project / "app").mkdir(exist_ok=True)
            (project / "app" / "manifest.webmanifest").write_text("{}", encoding="utf-8")
            (project / "equation_editor").mkdir(exist_ok=True)
            (project / "README.md").write_text("unrelated file\n", encoding="utf-8")
            completed = self._run("--check", "--out", str(project), "--source", str(source_root()))
            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
