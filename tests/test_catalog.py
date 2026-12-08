"""Catalog regressions: discoverability, provenance and unsafe-input handling."""
from __future__ import annotations

from copy import deepcopy
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools import catalog


class RepositoryCatalogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.assets = catalog.load_catalog(ROOT)
        cls.originals = [asset for asset in cls.assets if asset["pack"] in ("material_texture_pack_01", "material_texture_pack_02")]

    def test_all_originals_remain_discoverable_without_promotion(self):
        self.assertEqual(len(self.originals), 56)
        self.assertEqual(sum(asset["stage"] == "roughref" for asset in self.originals), 10)
        self.assertEqual(sum(asset["stage"] == "mediumqual" for asset in self.originals), 46)
        self.assertEqual(sum(asset["has_alpha"] for asset in self.originals), 12)
        self.assertFalse(any(asset["production_approved"] for asset in self.assets))
        self.assertEqual(len({asset["id"] for asset in self.assets}), len(self.assets))

    def test_reencoded_source_preserves_both_hash_meanings(self):
        asset = catalog.resolve_asset(self.assets, "seamless_pale_concrete_stone_texture")
        self.assertNotEqual(asset["sha256"], asset["source_sha256"])
        self.assertEqual(asset["sha256"], hashlib.sha256((ROOT / asset["path"]).read_bytes()).hexdigest())
        self.assertEqual(asset["decoded_rgb_sha256"], "8a1ed1973975fee2026988ef97b0938adec09b5a7aad0cefbcd47520d0172471")
        self.assertEqual(sum(asset["sha256"] != asset["source_sha256"] for asset in self.originals), 1)

    def test_recorded_seams_do_not_certify_rough_references(self):
        rough = catalog.resolve_asset(self.assets, "pastel_holographic_pearlescent_swirl")
        self.assertEqual(rough["seam"]["left_right_ratio"], 4.994)
        self.assertEqual(rough["seam"]["assessment"], "unverified-reference")
        brass = catalog.resolve_asset(self.assets, "01_Satin_Brass")
        self.assertEqual(brass["seam"]["left_right_mae"], 2.4189)
        self.assertEqual(brass["seam"]["assessment"], "periodic-candidate")
        self.assertFalse(brass["production_approved"])

    def test_original_pat_metadata_is_present_for_every_pack02_asset(self):
        patterns = [asset for asset in self.originals if asset["pat"]]
        self.assertEqual(len(patterns), 46)
        brass = catalog.resolve_asset(patterns, "01_Satin_Brass")
        self.assertEqual(brass["pat"]["display_name"], "01 Satin Brass")
        self.assertEqual(brass["pat"]["filename"], "metals__01_Satin_Brass.pat")

    def test_spelling_aliases_and_titles_find_materials(self):
        found = catalog.select_assets(self.originals, "aluminum")
        self.assertEqual([asset["source_id"] for asset in found], ["seamless_brushed_aluminium_texture"])
        found = catalog.select_assets(self.originals, "gray steel")
        self.assertEqual(found[0]["source_id"], "07_Blue_Grey_Steel")
        found = catalog.select_assets(self.originals, "Bakelite")
        self.assertEqual(found[0]["source_id"], "09_Walnut_Bakelite")

    def test_word_boundaries_prevent_accidental_substring_matches(self):
        self.assertEqual(catalog.select_assets(self.originals, "tin"), [])
        self.assertEqual(catalog.select_assets(self.originals, "sat"), [])

    def test_quoted_and_hyphenated_phrases_keep_spelling_aliases(self):
        for query in ('"blue gray"', 'blue-gray'):
            with self.subTest(query=query):
                found = catalog.select_assets(self.originals, query)
                self.assertIn("07_Blue_Grey_Steel", [asset["source_id"] for asset in found])

    def test_phrases_exclusions_and_exact_filters_combine(self):
        found = catalog.select_assets(self.assets, '"satin brass"', stages=["mediumqual"], categories=["metals"])
        self.assertEqual([asset["source_id"] for asset in found], ["01_Satin_Brass"])
        found = catalog.select_assets(self.assets, "grid -dot", alpha=True)
        self.assertEqual({asset["source_id"] for asset in found}, {"07_Technical_Square_Grid", "08_Rhombus_Grid"})
        self.assertEqual(catalog.select_assets(self.assets, "brass", stages=["roughref"]), [])

    def test_filter_groups_use_or_and_tags_use_and(self):
        found = catalog.select_assets(self.originals, categories=["optical", "plastics"])
        self.assertEqual(len(found), 3)
        found = catalog.select_assets(self.originals, tags=["tileable", "alpha-ink"])
        self.assertEqual(len(found), 12)
        self.assertTrue(all(asset["has_alpha"] for asset in found))

    def test_namespaced_and_path_lookup_resolve_exactly(self):
        asset = catalog.resolve_asset(self.assets, "01_Satin_Brass")
        self.assertEqual(catalog.resolve_asset(self.assets, asset["id"]), asset)
        self.assertEqual(catalog.resolve_asset(self.assets, asset["path"]), asset)
        duplicate = dict(asset, id="another_pack:01_Satin_Brass", pack="another_pack")
        with self.assertRaisesRegex(catalog.CatalogError, "ambiguous"):
            catalog.resolve_asset([asset, duplicate], "01_Satin_Brass")
        with self.assertRaisesRegex(catalog.CatalogError, "no asset"):
            catalog.resolve_asset(self.assets, "brass")

    def test_empty_limit_is_not_interpreted_as_no_limit(self):
        self.assertEqual(catalog.select_assets(self.assets, limit=0), [])
        with self.assertRaises(catalog.CatalogError):
            catalog.select_assets(self.assets, limit=-1)
        with self.assertRaises(catalog.CatalogError):
            catalog.select_assets(self.assets, limit=True)
        with self.assertRaises(catalog.CatalogError):
            catalog.select_assets(self.assets, alpha="no")

    def test_export_is_deterministic_and_repository_relative(self):
        first = catalog.build_index(ROOT)
        second = catalog.build_index(ROOT)
        self.assertEqual(first, second)
        self.assertEqual(first["asset_count"], len(self.assets))
        self.assertEqual(sum(source["count"] for source in first["source_catalogs"]), len(self.assets))
        encoded = json.dumps(first, sort_keys=True)
        self.assertNotIn(str(ROOT), encoded)
        self.assertNotIn("generated_at", first)  # Source generation dates belong to assets, never export-time metadata.

    def test_invalid_query_and_cli_filter_report_errors(self):
        with self.assertRaisesRegex(catalog.CatalogError, "search query"):
            catalog.select_assets(self.assets, '"unclosed')
        err = io.StringIO()
        with redirect_stderr(err):
            result = catalog.main(["list", "--category", "nonexistent"])
        self.assertEqual(result, 2)
        self.assertIn("available:", err.getvalue())

    def test_cli_runs_from_other_working_directory_without_pillow(self):
        with tempfile.TemporaryDirectory() as temp:
            # -S disables site-packages: catalog access must not require Pillow.
            result = subprocess.run([sys.executable, "-S", str(ROOT / "tools/catalog.py"), "search", "brass", "--format", "json"],
                                    cwd=temp, text=True, capture_output=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)[0]["source_id"], "01_Satin_Brass")


class CatalogFixtureTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.pack = self.root / "roughref" / "fixture_pack"
        self.pack.mkdir(parents=True)
        self.path = self.pack / "catalog.jsonl"
        self.row = {
            "id": "tile", "path": "tile.png", "category": "metals", "kind": "metal", "description": "test material",
            "tags": ["reference"], "dimensions": [8, 8], "mode": "RGB", "base_rgb_approx": [1, 2, 3],
            "seam": {"edge_lr_mae": 0.0, "edge_tb_mae": 0.0, "edge_lr_relative_to_interior": 0.0, "edge_tb_relative_to_interior": 0.0},
            "sha256": "a" * 64, "provenance": "test fixture", "quality": "roughref; not approved for production",
        }
        (self.pack / "tile.png").write_bytes(b"not a PNG: catalog access does not decode images")
        self.write(self.row)

    def write(self, *rows):
        self.path.write_text("\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8")

    def test_metadata_loader_does_not_pretend_to_verify_pixels(self):
        self.assertEqual(len(catalog.load_catalog(self.root)), 1)

    def test_traversal_and_windows_paths_are_rejected(self):
        for path in ("../tile.png", "sub/../../tile.png", "/tmp/tile.png", "C:/tile.png", r"sub\tile.png", "sub//tile.png", "./tile.png", "https://example.com/tile.png"):
            with self.subTest(path=path):
                self.write(dict(self.row, path=path))
                with self.assertRaises(catalog.CatalogError):
                    catalog.load_catalog(self.root)

    def test_windows_device_names_and_ambiguous_names_are_rejected(self):
        for path in ("CON.png", "NUL/tile.png", "LPT1.png", "tile?.png", "tile*.png", "trailing./tile.png", "trailing /tile.png"):
            with self.subTest(path=path):
                self.write(dict(self.row, path=path))
                with self.assertRaises(catalog.CatalogError):
                    catalog.load_catalog(self.root)

    def test_future_pack_is_discovered_with_readable_title(self):
        future = self.pack.with_name("material_texture_pack_03")
        self.pack.rename(future)
        assets = catalog.load_catalog(self.root)
        self.assertEqual(len(assets), 1)
        self.assertEqual(assets[0]["pack_title"], "Texture Pack 03")
        self.assertEqual(assets[0]["seam"]["assessment"], "unverified-reference")
        self.assertFalse(assets[0]["production_approved"])

    def test_new_pack_can_supply_one_consistent_display_title(self):
        (self.pack / "other.png").write_bytes(b"other")
        title = "Workshop surface references"
        first = dict(self.row, pack_title=title)
        second = dict(self.row, id="other", path="other.png", pack_title=title)
        self.write(first, second)
        self.assertEqual({asset["pack_title"] for asset in catalog.load_catalog(self.root)}, {title})
        second["pack_title"] = "Conflicting title"
        self.write(first, second)
        with self.assertRaisesRegex(catalog.CatalogError, "consistent"):
            catalog.load_catalog(self.root)

    def test_generation_metadata_is_normalized_with_contained_path(self):
        metadata = self.pack / "metadata" / "generation.json"
        metadata.parent.mkdir()
        metadata.write_text('{"schema_version":1}\n', encoding="utf-8")
        fields = dict(generation_metadata_path="metadata/generation.json", generation_metadata_sha256=hashlib.sha256(metadata.read_bytes()).hexdigest(),
                      prompt_sha256="d" * 64, generated_at="2026-12-08", generator="Recorded generator")
        self.write(dict(self.row, **fields))
        asset = catalog.load_catalog(self.root)[0]
        self.assertEqual(asset["generation_metadata_path"], "roughref/fixture_pack/metadata/generation.json")
        self.assertEqual(asset["generation_metadata_sha256"], fields["generation_metadata_sha256"])
        for bad in (dict(fields, generation_metadata_path="../../outside.json"),
                    dict(fields, prompt_sha256="invalid"), dict(fields, generated_at=None)):
            with self.subTest(bad=bad):
                self.write(dict(self.row, **bad))
                with self.assertRaises(catalog.CatalogError):
                    catalog.load_catalog(self.root)

    def test_pack_names_are_case_insensitively_unique(self):
        other = self.root / "mediumqual" / "FIXTURE_PACK"
        other.mkdir(parents=True)
        (other / "other.png").write_bytes(b"other")
        row = dict(self.row, id="other", path="other.png", quality="mediumqual; candidate")
        (other / "catalog.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
        with self.assertRaisesRegex(catalog.CatalogError, "not unique"):
            catalog.load_catalog(self.root)

    def test_pack_cannot_alias_another_packs_source(self):
        outside = self.root / "outside.png"
        outside.write_bytes(b"outside")
        link = self.pack / "linked.png"
        try:
            link.symlink_to(outside)
        except OSError as exc:
            self.skipTest(f"symlinks unavailable: {exc}")
        self.write(dict(self.row, path="linked.png"))
        with self.assertRaisesRegex(catalog.CatalogError, "escapes"):
            catalog.load_catalog(self.root)

    def test_safe_asset_path_checks_symlink_boundary_and_extension(self):
        with self.assertRaises(catalog.CatalogError):
            catalog.safe_asset_path(self.root, "roughref/fixture_pack/catalog.jsonl")
        with self.assertRaises(catalog.CatalogError):
            catalog.safe_asset_path(self.root, "roughref/fixture_pack/missing.png")
        path = catalog.safe_asset_path(self.root, "roughref/fixture_pack/tile.png")
        self.assertEqual(path, (self.pack / "tile.png").resolve())

    def test_duplicate_json_keys_are_not_silently_overwritten(self):
        text = json.dumps(self.row)
        self.path.write_text(text[:-1] + ', "sha256": "' + "b" * 64 + '"}\n', encoding="utf-8")
        with self.assertRaisesRegex(catalog.CatalogError, "duplicate JSON object key"):
            catalog.load_catalog(self.root)

    def test_nonstandard_json_constants_are_rejected_even_in_unknown_fields(self):
        self.write(dict(self.row, extra=float("nan")))
        with self.assertRaisesRegex(catalog.CatalogError, "non-standard JSON number"):
            catalog.load_catalog(self.root)

    def test_invalid_json_includes_source_line(self):
        self.path.write_text("\n{bad json\n", encoding="utf-8")
        with self.assertRaisesRegex(catalog.CatalogError, r"catalog.jsonl:2"):
            catalog.load_catalog(self.root)

    def test_duplicate_ids_and_case_collisions_are_rejected(self):
        (self.pack / "another.png").write_bytes(b"another")
        self.write(self.row, dict(self.row, id="TILE", path="another.png"))
        with self.assertRaisesRegex(catalog.CatalogError, "duplicate asset id"):
            catalog.load_catalog(self.root)

    def test_duplicate_source_paths_are_rejected(self):
        self.write(self.row, dict(self.row, id="another"))
        with self.assertRaisesRegex(catalog.CatalogError, "duplicate asset path"):
            catalog.load_catalog(self.root)

    def test_source_stage_and_quality_must_agree(self):
        self.write(dict(self.row, quality="heavilyrefined; approved"))
        with self.assertRaisesRegex(catalog.CatalogError, "maturity folder"):
            catalog.load_catalog(self.root)

    def test_source_and_stored_hash_exception_requires_pixel_evidence(self):
        self.write(dict(self.row, stored_sha256="b" * 64))
        with self.assertRaisesRegex(catalog.CatalogError, "decoded_rgb_sha256"):
            catalog.load_catalog(self.root)
        self.write(dict(self.row, stored_sha256="b" * 64, decoded_rgb_sha256="c" * 64, transport_note="lossless re-encode"))
        asset = catalog.load_catalog(self.root)[0]
        self.assertEqual(asset["sha256"], "b" * 64)
        self.assertEqual(asset["source_sha256"], "a" * 64)

    def test_redundant_or_non_rgb_reencode_exception_is_rejected(self):
        for change in ({"decoded_rgb_sha256": "c" * 64},
                       {"mode": "RGBA", "stored_sha256": "b" * 64, "decoded_rgb_sha256": "c" * 64, "transport_note": "re-encoded"}):
            self.write(dict(self.row, **change))
            with self.assertRaises(catalog.CatalogError):
                catalog.load_catalog(self.root)

    def test_invalid_scalars_and_dimensions_do_not_pass_as_numbers(self):
        mutations = [dict(dimensions=[True, 8]), dict(dimensions=[0, 8]), dict(dimensions=[8.0, 8]),
                     dict(mode="P"), dict(sha256="g" * 64), dict(base_rgb_approx=[-1, 0, 0]),
                     dict(base_rgb_approx=[False, 0, 0]), dict(tags="reference"), dict(id="../bad"),
                     dict(description="line\nbreak")]
        for change in mutations:
            with self.subTest(change=change):
                self.write(dict(self.row, **change))
                with self.assertRaises(catalog.CatalogError):
                    catalog.load_catalog(self.root)

    def test_non_finite_or_absurd_seam_values_are_rejected(self):
        for value in (float("nan"), float("inf"), -1, True, "0", 10 ** 1000):
            with self.subTest(value=str(value)[:20]):
                seam = dict(self.row["seam"], edge_lr_mae=value)
                self.write(dict(self.row, seam=seam))
                with self.assertRaises(catalog.CatalogError):
                    catalog.load_catalog(self.root)

    def test_pat_metadata_is_all_or_nothing_and_filename_cannot_escape(self):
        (self.pack / "rebuild.py").write_text("# fixture\n", encoding="utf-8")
        metadata = dict(pat_filename="tile.pat", pat_display_name="Tile", pat_sha256="d" * 64, pat_rebuild="rebuild.py")
        for changed in (dict(pat_filename="tile.pat"), dict(metadata, pat_filename="../tile.pat"), dict(metadata, pat_display_name="Tile\0Hidden")):
            self.write(dict(self.row, **changed))
            with self.assertRaises(catalog.CatalogError):
                catalog.load_catalog(self.root)
        self.write(dict(self.row, **metadata))
        self.assertIsNotNone(catalog.load_catalog(self.root)[0]["pat"])

    def test_duplicate_pat_names_are_rejected_case_insensitively(self):
        (self.pack / "rebuild.py").write_text("# fixture\n", encoding="utf-8")
        (self.pack / "other.png").write_bytes(b"other")
        metadata = dict(pat_filename="tile.pat", pat_display_name="Tile", pat_sha256="d" * 64, pat_rebuild="rebuild.py")
        first = dict(self.row, **metadata)
        self.write(first, dict(first, id="other", path="other.png", pat_filename="TILE.PAT"))
        with self.assertRaisesRegex(catalog.CatalogError, "duplicate PAT"):
            catalog.load_catalog(self.root)

    def test_original_pack_counts_cannot_silently_shrink(self):
        original = self.pack.with_name("material_texture_pack_01")
        self.pack.rename(original)
        with self.assertRaisesRegex(catalog.CatalogError, "requires 10"):
            catalog.load_catalog(self.root)

    def test_exports_cannot_overwrite_source_metadata_even_with_force(self):
        destination = self.pack / "source_manifest.json"
        destination.write_text("original\n", encoding="utf-8")
        err = io.StringIO()
        with redirect_stderr(err):
            result = catalog.main(["--root", str(self.root), "export", "--output", str(destination), "--force"])
        self.assertEqual(result, 2)
        self.assertEqual(destination.read_text(encoding="utf-8"), "original\n")

    def test_exports_are_idempotent_but_refuse_unrelated_existing_files(self):
        destination = self.root / "derived" / "catalog.json"
        args = ["--root", str(self.root), "export", "--output", str(destination)]
        self.assertEqual(catalog.main(args), 0)
        original = destination.read_bytes()
        self.assertEqual(catalog.main(args), 0)
        self.assertEqual(destination.read_bytes(), original)
        destination.write_text("unrelated\n", encoding="utf-8")
        with redirect_stderr(io.StringIO()):
            self.assertEqual(catalog.main(args), 2)
        self.assertEqual(destination.read_text(encoding="utf-8"), "unrelated\n")
        self.assertEqual(catalog.main(args + ["--force"]), 0)
        self.assertEqual(destination.read_bytes(), original)

    def test_concurrent_catalog_output_is_not_clobbered(self):
        destination = self.root / "catalog.json"
        import os
        actual_link = os.link

        def race(source, target):
            Path(target).write_bytes(b"concurrent owner data")
            return actual_link(source, target)

        with patch("tools.catalog.os.link", side_effect=race), redirect_stderr(io.StringIO()):
            result = catalog.main(["--root", str(self.root), "export", "--output", str(destination)])
        self.assertEqual(result, 2)
        self.assertEqual(destination.read_bytes(), b"concurrent owner data")
        self.assertFalse(list(self.root.glob(".*.tmp")))

    def test_export_symlinks_are_rejected(self):
        destination = self.root / "catalog.json"
        target = self.root / "target.json"
        target.write_text("original\n", encoding="utf-8")
        try:
            destination.symlink_to(target)
        except OSError as exc:
            self.skipTest(f"symlinks unavailable: {exc}")
        with redirect_stderr(io.StringIO()):
            result = catalog.main(["--root", str(self.root), "export", "--output", str(destination), "--force"])
        self.assertEqual(result, 2)
        self.assertEqual(target.read_text(encoding="utf-8"), "original\n")

    def test_optimized_python_still_rejects_invalid_catalog(self):
        self.write(dict(self.row, quality="wrong-stage"))
        result = subprocess.run([sys.executable, "-O", str(ROOT / "tools/catalog.py"), "--root", str(self.root), "validate"],
                                text=True, capture_output=True, check=False)
        self.assertEqual(result.returncode, 2)
        self.assertIn("maturity folder", result.stderr)


if __name__ == "__main__":
    unittest.main()
