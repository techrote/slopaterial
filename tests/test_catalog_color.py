"""Colour retrieval: independent numerical witnesses and useful failure cases."""
from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools import catalog
from tools.color_match import ColorMatchError, METHOD, parse_color, rank_by_color, srgb_to_oklab

FIXTURE = json.loads((ROOT / "tests/fixtures/color-matching-v1.json").read_text(encoding="utf-8"))


class ColorNumericsTests(unittest.TestCase):
    def test_independent_high_precision_and_xyz_vectors(self):
        self.assertEqual(METHOD, FIXTURE["method"])
        for vector in FIXTURE["vectors"]:
            with self.subTest(rgb=vector["rgb"]):
                actual = srgb_to_oklab(vector["rgb"])
                for value, expected in zip(actual, vector["oklab"]):
                    self.assertAlmostEqual(value, expected, delta=FIXTURE["vector_tolerance"])
                for value, independent in zip(actual, vector["xyz_reference_oklab"]):
                    self.assertAlmostEqual(value, independent, delta=FIXTURE["xyz_reference_tolerance"])

    def test_target_parser_expands_hex_and_keeps_byte_semantics(self):
        self.assertEqual(parse_color("#AbC"), (170, 187, 204))
        self.assertEqual(parse_color("#12abEF"), (18, 171, 239))
        self.assertEqual(parse_color([0, 1, 255]), (0, 1, 255))
        self.assertEqual(parse_color((128, 128, 128)), (128, 128, 128))
        invalid = ("", "white", "#abcd", "#12345678", "#12gg45", " #123", "#123\n", "123456",
                   None, True, 17, [0, 0], [0, 0, 0, 0], [False, 0, 0], [1.0, 2, 3],
                   [float("nan"), 0, 0], [float("inf"), 0, 0], [-1, 0, 0], [256, 0, 0])
        for value in invalid:
            with self.subTest(value=value), self.assertRaises(ColorMatchError):
                parse_color(value)

    def test_equal_colour_ties_use_exact_ascii_ids_and_skip_missing_colours(self):
        assets = [{"id": identifier, "base_rgb": [18, 52, 86]}
                  for identifier in ("pack:beta", "pack:Zed", "pack:Alpha")]
        assets.append({"id": "pack:ink", "base_rgb": None, "has_alpha": True})
        ranked = rank_by_color(assets, "#123456")
        self.assertEqual([asset["id"] for asset in ranked], ["pack:Alpha", "pack:Zed", "pack:beta"])
        self.assertTrue(all(asset["color_match"]["distance_oklab"] == 0 for asset in ranked))
        self.assertEqual(rank_by_color(list(reversed(assets)), "#123456", 1), ranked[:1])
        self.assertEqual(rank_by_color(assets, "#123456", 0), [])

    def test_invalid_records_or_options_never_produce_partial_rankings(self):
        valid = {"id": "pack:valid", "base_rgb": [1, 2, 3]}
        for invalid in ({"id": "pack:invalid", "base_rgb": [1, 2, 999]},
                        {"id": "pack:invalid", "base_rgb": "#123456"},
                        {"id": "pack:caf\u00e9", "base_rgb": [1, 2, 3]},
                        {"id": "no_namespace", "base_rgb": [1, 2, 3]},
                        {"id": "pack:VALID", "base_rgb": None}, None):
            with self.subTest(invalid=invalid), self.assertRaises(ColorMatchError):
                rank_by_color([valid, invalid], "#123", limit=1)
        for limit in (True, -1, 1.5):
            with self.subTest(limit=limit), self.assertRaises(ColorMatchError):
                rank_by_color([valid], "#123", limit=limit)
        with self.assertRaises(ColorMatchError):
            rank_by_color([], "invalid", limit=0)


class RepositoryColorRetrievalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.assets = catalog.load_catalog(ROOT)

    def test_whole_checkpoint_library_matches_frozen_rankings(self):
        # New packs may grow the library. The recorded 2026-12-08 subset must
        # keep its supplied colour identity and ranking across implementations.
        by_id = {asset["id"]: asset for asset in self.assets}
        for expected in FIXTURE["library"]["assets"]:
            self.assertEqual({key: by_id[expected["id"]][key] for key in expected}, expected)
        snapshot = [by_id[item["id"]] for item in FIXTURE["library"]["assets"]]
        for case in FIXTURE["library"]["rankings"]:
            with self.subTest(target=case["target"]):
                ranked = rank_by_color(snapshot, case["target"])
                actual = [{"id": asset["id"], "distance_oklab": asset["color_match"]["distance_oklab"]}
                          for asset in ranked]
                self.assertEqual(actual, case["matches"])
                self.assertTrue(all(asset["base_rgb"] is not None for asset in ranked))

    def test_colour_ranking_preserves_source_objects_and_index(self):
        before = deepcopy(self.assets)
        original_index = catalog.build_index(ROOT)
        ranked = catalog.select_assets(self.assets, near_color="#648A6A", limit=2)
        self.assertEqual(ranked[0]["color_match"], {
            "method": METHOD, "target_rgb": [100, 138, 106],
            "target_hex": "#648a6a", "distance_oklab": 0.0,
        })
        self.assertEqual(ranked[0]["base_rgb_basis"], "approximate")
        ranked[0]["base_rgb"][0] = 0
        ranked[0]["tags"].append("result-only")
        ranked[0]["color_match"]["target_rgb"][0] = 0
        self.assertEqual(ranked[1]["color_match"]["target_rgb"], [100, 138, 106])
        self.assertEqual(self.assets, before)
        self.assertEqual(catalog.build_index(ROOT), original_index)
        self.assertFalse(any("color_match" in asset for asset in original_index["assets"]))

    def test_text_and_exact_filters_apply_before_colour_ranking_and_limit(self):
        # The exact green target belongs to roughref. Filtering first must
        # still find mediumqual metals instead of returning an empty top one.
        ranked = catalog.select_assets(self.assets, "metal", stages=["mediumqual"], categories=["metals"],
                                       packs=["material_texture_pack_02"], kinds=["metal"], tags=["tileable"],
                                       alpha=False, near_color="#648a6a", limit=1)
        expected = catalog.select_assets(self.assets, "metal", stages=["mediumqual"], categories=["metals"],
                                         packs=["material_texture_pack_02"], kinds=["metal"], tags=["tileable"], alpha=False)
        self.assertTrue(expected)
        matching_ids = {asset["id"] for asset in expected}
        full = next(case["matches"] for case in FIXTURE["library"]["rankings"] if case["target"] == "#648a6a")
        self.assertEqual([asset["id"] for asset in ranked], [item["id"] for item in full if item["id"] in matching_ids][:1])
        self.assertEqual(catalog.select_assets(self.assets, "grid", alpha=True, near_color="#123456"), [])
        self.assertEqual(catalog.select_assets(self.assets, near_color="#123456", limit=0), [])

    def test_missing_target_and_conflicting_sort_have_clear_errors(self):
        with self.assertRaisesRegex(catalog.CatalogError, "requires --near-color"):
            catalog.select_assets(self.assets, sort_by="color")
        for order in ("relevance", "name", "id", "category", "stage"):
            with self.subTest(order=order), self.assertRaisesRegex(catalog.CatalogError, "requires colour ordering"):
                catalog.select_assets(self.assets, near_color="#123456", sort_by=order)
        self.assertEqual(catalog.select_assets(self.assets, near_color="#123456", sort_by="color", limit=2),
                         catalog.select_assets(self.assets, near_color="#123456", limit=2))
        self.assertEqual(catalog.select_assets(self.assets, "brass"),
                         catalog.select_assets(self.assets, "brass", sort_by="relevance"))

    def test_cli_formats_and_british_alias_preserve_rank_order(self):
        results = {}
        for format_name in ("json", "jsonl", "paths", "table"):
            output = io.StringIO()
            with redirect_stdout(output):
                code = catalog.main(["list", "--near-colour", "#648A6A", "--limit", "2", "--format", format_name])
            self.assertEqual(code, 0)
            results[format_name] = output.getvalue()
        assets = json.loads(results["json"])
        self.assertEqual(assets, [json.loads(line) for line in results["jsonl"].splitlines()])
        self.assertEqual([asset["path"] for asset in assets], results["paths"].splitlines())
        self.assertIn("Target #648a6a", results["table"])
        self.assertIn("authored/approximate base colours", results["table"])
        self.assertIn("d=0.000000000", results["table"])

    def test_cli_errors_return_status_two_without_machine_output(self):
        cases = (["list", "--sort", "color"],
                 ["list", "--near-color", "#123456", "--sort", "relevance"],
                 ["search", "does-not-exist", "--near-color", "#1234"],
                 ["list", "--near-color", "#abc", "--limit", "-1"])
        for args in cases:
            output, error = io.StringIO(), io.StringIO()
            with self.subTest(args=args), redirect_stdout(output), redirect_stderr(error):
                code = catalog.main([*args, "--format", "json"])
            self.assertEqual(code, 2)
            self.assertEqual(output.getvalue(), "")
            self.assertIn("ERROR:", error.getvalue())

    def test_colour_search_works_without_site_packages_from_another_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run([sys.executable, "-S", str(ROOT / "tools/catalog.py"), "search", "metal",
                                     "--near-color", "#648a6a", "--stage", "mediumqual", "--limit", "3", "--format", "json"],
                                    cwd=directory, capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        assets = json.loads(result.stdout)
        self.assertEqual(len(assets), 3)
        self.assertTrue(all(asset["color_match"]["method"] == METHOD for asset in assets))


if __name__ == "__main__":
    unittest.main()
