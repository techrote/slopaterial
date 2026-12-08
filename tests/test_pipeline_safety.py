"""Failure-oriented checks for source provenance and non-destructive exports."""
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from catalog import CatalogError, load_catalog
from material_pipeline import (
    IntegrityError, MANIFEST_FILENAME, PACK02_PATH, _select_patterns,
    export_patterns, seam_metrics, verify_asset, verify_source_manifest,
    verify_sources, visible_seam_metrics,
)


class PipelineSafetyTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="slopaterial-test-")
        self.root = Path(self.temporary.name)
        self.addCleanup(self.temporary.cleanup)
        self.output = self.root / "export"
        self.source = self.root / "roughref/fixture/source.png"
        self.source.parent.mkdir(parents=True)
        self.pixels = bytes((12, 34, 56, 0, 78, 90, 123, 128, 255, 200, 150, 255, 0, 5, 10, 37))
        image = Image.frombytes("RGBA", (2, 2), self.pixels)
        image.save(self.source)
        image.close()
        digest = hashlib.sha256(self.source.read_bytes()).hexdigest()
        title = b"Fixture\0"
        self.pattern = struct.pack(">5I", 24 + len(title), 1, 2, 2, 4) + b"GPAT" + title + self.pixels
        self.asset = {
            "id": "fixture:one", "source_id": "one", "pack": "fixture",
            "path": "roughref/fixture/source.png", "dimensions": [2, 2], "mode": "RGBA",
            "sha256": digest, "source_sha256": digest, "decoded_rgb_sha256": None,
            "category": "fill_patterns", "pat": {
                "filename": "fixture.pat", "display_name": "Fixture",
                "sha256": hashlib.sha256(self.pattern).hexdigest(),
            },
        }

    def test_valid_png_changed_after_catalog_is_rejected(self):
        with Image.open(self.source) as original:
            image = original.copy()
        image.putpixel((0, 0), (1, 2, 3, 4))
        image.save(self.source)
        image.close()
        with self.assertRaisesRegex(IntegrityError, "PNG SHA-256 mismatch"):
            verify_asset(self.root, self.asset)

    def test_actual_dimensions_and_mode_are_checked(self):
        for field, bad in (("dimensions", [3, 3]), ("mode", "RGB")):
            asset = deepcopy(self.asset)
            asset[field] = bad
            with self.subTest(field=field), self.assertRaisesRegex(IntegrityError, field):
                verify_asset(self.root, asset)

    def test_changed_source_bytes_need_pixel_provenance(self):
        asset = deepcopy(self.asset)
        asset["source_sha256"] = "0" * 64
        with self.assertRaisesRegex(IntegrityError, "require decoded pixel provenance"):
            verify_asset(self.root, asset)
        asset["decoded_rgb_sha256"] = "0" * 64
        with self.assertRaisesRegex(IntegrityError, "requires RGB"):
            verify_asset(self.root, asset)

    def test_lossless_exception_checks_decoded_rgb_bytes(self):
        with Image.open(self.source) as image:
            rgb = image.convert("RGB")
        rgb.save(self.source)
        asset = deepcopy(self.asset)
        asset.update(mode="RGB", sha256=hashlib.sha256(self.source.read_bytes()).hexdigest(), source_sha256="0" * 64, decoded_rgb_sha256="1" * 64)
        with self.assertRaisesRegex(IntegrityError, "decoded RGB SHA-256 mismatch"):
            verify_asset(self.root, asset)
        asset["decoded_rgb_sha256"] = hashlib.sha256(rgb.tobytes()).hexdigest()
        self.assertFalse(verify_asset(self.root, asset)["source_byte_identical"])
        asset["source_sha256"] = asset["sha256"]
        with self.assertRaisesRegex(IntegrityError, "redundant"):
            verify_asset(self.root, asset)
        rgb.close()

    def test_export_matches_independent_binary_fixture_and_is_idempotent(self):
        first = export_patterns(self.root, self.output, [self.asset])
        pattern = self.output / "fixture.pat"
        self.assertEqual(pattern.read_bytes(), self.pattern)
        self.assertEqual(first["files_created"], 2)
        manifest = (self.output / MANIFEST_FILENAME).read_bytes()
        self.assertEqual(json.loads(manifest)["assets"][0]["stored_png_sha256"], self.asset["sha256"])
        os.utime(pattern, ns=(123000000000, 123000000000))
        second = export_patterns(self.root, self.output, [self.asset])
        self.assertEqual(second["files_reused"], 2)
        self.assertEqual(pattern.stat().st_mtime_ns, 123000000000)
        self.assertEqual((self.output / MANIFEST_FILENAME).read_bytes(), manifest)
        checked = export_patterns(self.root, self.output, [self.asset], verify_only=True)
        self.assertEqual(checked["mode"], "verify")
        self.assertEqual(pattern.stat().st_mtime_ns, 123000000000)

    def test_dry_run_and_missing_verify_only_never_create_output(self):
        report = export_patterns(self.root, self.output, [self.asset], dry_run=True)
        self.assertEqual(report["mode"], "dry-run")
        self.assertFalse(self.output.exists())
        with self.assertRaisesRegex(IntegrityError, "missing"):
            export_patterns(self.root, self.output, [self.asset], verify_only=True)
        self.assertFalse(self.output.exists())

    def test_changed_outputs_are_preserved_until_explicit_replace(self):
        export_patterns(self.root, self.output, [self.asset])
        pattern = self.output / "fixture.pat"
        pattern.write_bytes(b"owner-modified-pattern")
        with self.assertRaisesRegex(IntegrityError, "preserved existing file"):
            export_patterns(self.root, self.output, [self.asset])
        self.assertEqual(pattern.read_bytes(), b"owner-modified-pattern")
        report = export_patterns(self.root, self.output, [self.asset], replace=True)
        self.assertEqual(report["files_replaced"], 1)
        self.assertEqual(pattern.read_bytes(), self.pattern)

    def test_corrupt_second_asset_does_not_publish_first(self):
        bad = deepcopy(self.asset)
        bad["id"] = "fixture:two"
        bad["pat"]["filename"] = "second.pat"
        bad["pat"]["sha256"] = "0" * 64
        with self.assertRaisesRegex(IntegrityError, "differs from original"):
            export_patterns(self.root, self.output, [self.asset, bad])
        self.assertFalse(self.output.exists())

    def test_late_conflict_does_not_publish_earlier_file(self):
        second = deepcopy(self.asset)
        second["id"] = "fixture:two"
        second["pat"]["filename"] = "second.pat"
        self.output.mkdir()
        (self.output / "second.pat").write_bytes(b"keep this")
        with self.assertRaisesRegex(IntegrityError, "preserved existing file"):
            export_patterns(self.root, self.output, [self.asset, second])
        self.assertEqual([path.name for path in self.output.iterdir()], ["second.pat"])
        self.assertEqual((self.output / "second.pat").read_bytes(), b"keep this")

    def test_corrupt_manifest_is_not_silently_replaced(self):
        export_patterns(self.root, self.output, [self.asset])
        (self.output / MANIFEST_FILENAME).write_text("owner notes", encoding="utf-8")
        with self.assertRaisesRegex(IntegrityError, "preserved existing file"):
            export_patterns(self.root, self.output, [self.asset])
        self.assertEqual((self.output / MANIFEST_FILENAME).read_text(), "owner notes")

    def test_source_directory_and_unportable_filenames_are_rejected(self):
        with self.assertRaisesRegex(IntegrityError, "inside source"):
            export_patterns(self.root, self.source.parent, [self.asset])
        for filename in ("../escape.pat", "subdir/file.pat", "subdir\\file.pat", "CON.pat", "NUL.pat", "evil?.pat", "evil\n.pat"):
            asset = deepcopy(self.asset)
            asset["pat"]["filename"] = filename
            with self.subTest(filename=filename), self.assertRaises(IntegrityError):
                export_patterns(self.root, self.output, [asset])
        self.assertFalse(self.output.exists())

    def test_case_insensitive_collisions_are_rejected(self):
        duplicate = deepcopy(self.asset)
        duplicate["id"] = "fixture:two"
        duplicate["pat"]["filename"] = "FIXTURE.pat"
        with self.assertRaisesRegex(IntegrityError, "Duplicate PAT"):
            export_patterns(self.root, self.output, [self.asset, duplicate])
        self.output.mkdir()
        (self.output / "FIXTURE.pat").write_bytes(self.pattern)
        with self.assertRaisesRegex(IntegrityError, "case-insensitive filename collision"):
            export_patterns(self.root, self.output, [self.asset])

    def test_symlink_output_cannot_overwrite_another_file(self):
        self.output.mkdir()
        outside = self.root / "outside.txt"
        outside.write_bytes(b"precious")
        try:
            (self.output / "fixture.pat").symlink_to(outside)
        except OSError as exc:
            self.skipTest(f"Symbolic links unavailable: {exc}")
        with self.assertRaisesRegex(IntegrityError, "symbolic-link"):
            export_patterns(self.root, self.output, [self.asset], replace=True)
        self.assertEqual(outside.read_bytes(), b"precious")

    def test_unmanifested_and_ambiguous_selections_are_rejected(self):
        original = deepcopy(self.asset)
        original["pat"] = None
        with self.assertRaisesRegex(IntegrityError, "no original PAT"):
            _select_patterns([original], [original["id"]], None)
        duplicate = deepcopy(self.asset)
        duplicate["id"] = "another:one"
        with self.assertRaisesRegex(CatalogError, "ambiguous"):
            _select_patterns([self.asset, duplicate], ["one"], None)


class HistoricalIntegrityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.assets = load_catalog(ROOT)

    def test_original_sources_and_retained_manifest_pass(self):
        report = verify_sources(ROOT)
        self.assertEqual(report["count"], len(self.assets))
        self.assertEqual(report["pack_counts"]["material_texture_pack_01"], 10)
        self.assertEqual(report["pack_counts"]["material_texture_pack_02"], 46)
        self.assertEqual(report["lossless_reencodes"], 1)
        self.assertTrue(report["source_manifest_verified"])

    def test_source_manifest_mismatch_is_reported(self):
        source = ROOT / PACK02_PATH / "metadata/source_manifest.json"
        mutations = (
            ("category", lambda data: data["textures"][0].update(category="invented")),
            ("source PNG and PAT paths", lambda data: data["textures"][0].update(png=None)),
            ("left_right_mae", lambda data: data["textures"][0]["metrics"].update(seam_horizontal=999)),
            ("duplicate source", lambda data: data["textures"][1].update(name=data["textures"][0]["name"])),
        )
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            manifest_path = root / PACK02_PATH / "metadata/source_manifest.json"
            manifest_path.parent.mkdir(parents=True)
            for message, mutate in mutations:
                manifest = json.loads(source.read_text(encoding="utf-8"))
                mutate(manifest)
                manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
                with self.subTest(error=message), self.assertRaisesRegex(IntegrityError, message):
                    verify_source_manifest(root, self.assets)
            manifest_path.write_text('{"total":46,"total":46}', encoding="utf-8")
            with self.assertRaisesRegex(IntegrityError, "Duplicate JSON"):
                verify_source_manifest(root, self.assets)

    def test_optimized_cli_rejects_corrupt_checksum(self):
        with tempfile.TemporaryDirectory() as temporary:
            fixture = Path(temporary)
            # Only link immutable PNGs; catalogs are copied before mutation.
            for asset in self.assets:
                destination = fixture / asset["path"]
                destination.parent.mkdir(parents=True, exist_ok=True)
                try:
                    os.link(ROOT / asset["path"], destination)
                except OSError:
                    shutil.copyfile(ROOT / asset["path"], destination)
                if asset.get("pat"):
                    rebuild = fixture / asset["pat"]["rebuild"]
                    rebuild.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(ROOT / asset["pat"]["rebuild"], rebuild)
                if asset.get("generation_metadata_path"):
                    generation = fixture / asset["generation_metadata_path"]
                    generation.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(ROOT / asset["generation_metadata_path"], generation)
            for path in ROOT.glob("**/catalog.jsonl"):
                if path.parts[len(ROOT.parts)] not in ("roughref", "mediumqual", "heavilyrefined"):
                    continue
                destination = fixture / path.relative_to(ROOT)
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, destination)
            manifest = fixture / PACK02_PATH / "metadata/source_manifest.json"
            manifest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / PACK02_PATH / "metadata/source_manifest.json", manifest)
            catalog = fixture / "roughref/material_texture_pack_01/catalog.jsonl"
            rows = [json.loads(line) for line in catalog.read_text(encoding="utf-8").splitlines()]
            rows[0]["sha256"] = "0" * 64
            catalog.write_text("\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8")
            result = subprocess.run([sys.executable, "-O", str(ROOT / "tools/verify_import.py"), "--root", str(fixture), "--json"], text=True, capture_output=True)
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            report = json.loads(result.stdout)
            self.assertEqual(report["status"], "fail")
            self.assertIn("SHA-256 mismatch", report["error"])
            self.assertNotIn("Traceback", result.stderr)


class SeamDiagnosticTests(unittest.TestCase):
    def test_edge_jump_and_constant_fields_have_distinct_metrics(self):
        constant = np.full((8, 8, 3), 120, dtype=np.uint8)
        self.assertEqual(seam_metrics(constant)["left_right_mae"], 0)
        jump = constant.copy()
        jump[:, -1, :] = 220
        metrics = seam_metrics(jump)
        self.assertEqual(metrics["left_right_mae"], 100)
        self.assertAlmostEqual(metrics["left_right_ratio"], 7)
        self.assertEqual(metrics["top_bottom_mae"], 0)

    def test_hidden_rgb_cannot_create_a_visible_alpha_seam(self):
        pixels = np.zeros((8, 8, 4), dtype=np.uint8)
        pixels[:, -1, :3] = 255
        image = Image.fromarray(pixels, "RGBA")
        try:
            self.assertGreater(seam_metrics(image)["left_right_ratio"], 3)
            for metrics in visible_seam_metrics(image).values():
                self.assertEqual(metrics["left_right_ratio"], 0)
        finally:
            image.close()

    def test_alpha_discontinuity_is_seen_on_white(self):
        pixels = np.zeros((8, 8, 4), dtype=np.uint8)
        pixels[:, -1, 3] = 8
        image = Image.fromarray(pixels, "RGBA")
        try:
            # Old raw RGBA averaging masks this low-alpha but systematic edge.
            self.assertLess(seam_metrics(image)["left_right_ratio"], 3)
            self.assertGreater(visible_seam_metrics(image)["over_white"]["left_right_ratio"], 3)
        finally:
            image.close()

    def test_invalid_dimensions_and_nonfinite_values_are_rejected(self):
        for pixels in (np.zeros((1, 8, 3)), np.full((2, 2), np.nan)):
            with self.assertRaises(IntegrityError):
                seam_metrics(pixels)


if __name__ == "__main__":
    unittest.main()
