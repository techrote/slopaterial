"""Catalog selections must pass actual gallery, ZIP and GPL consumers."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
import zipfile


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools import catalog, export_bundle, export_palette


class CatalogSelectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.assets = catalog.load_catalog(ROOT)

    def run_cli(self, *arguments):
        output, error = io.StringIO(), io.StringIO()
        with redirect_stdout(output), redirect_stderr(error):
            code = catalog.main([*arguments, "--format", "selection"])
        return code, output.getvalue(), error.getvalue()

    def colour_document(self):
        code, output, error = self.run_cli("list", "--near-color", "#648A6A", "--limit", "3")
        self.assertEqual(code, 0, error)
        return json.loads(output)

    def test_colour_selection_preserves_rank_and_only_compact_context(self):
        document = self.colour_document()
        ranked = catalog.select_assets(self.assets, near_color="#648a6a", limit=3)
        self.assertEqual(document["asset_ids"], [asset["id"] for asset in ranked])
        self.assertNotEqual(document["asset_ids"], sorted(document["asset_ids"]))
        self.assertEqual(set(document), {"schema_version", "asset_ids", "retrieval"})
        self.assertEqual(document["retrieval"], {
            "sort": "color", "limit": 3,
            "color_match": {"method": "oklab-euclidean-v1", "target_rgb": [100, 138, 106], "target_hex": "#648a6a"},
        })
        self.assertNotIn("assets", document)
        self.assertNotIn("preview", document)

    def test_query_and_applied_filters_are_recorded_without_unused_defaults(self):
        code, output, error = self.run_cli("search", "metal -brass", "--stage", "mediumqual", "--category", "METALS",
                                           "--category", "metals", "--kind", "metal", "--tag", "tileable", "--alpha", "no")
        self.assertEqual(code, 0, error)
        document = json.loads(output)
        self.assertEqual(document["retrieval"], {
            "sort": "relevance", "query": "metal -brass",
            "filters": {"stage": ["mediumqual"], "category": ["metals"], "kind": ["metal"], "tag": ["tileable"], "alpha": False},
        })
        expected = catalog.select_assets(self.assets, "metal -brass", stages=["mediumqual"], categories=["metals"],
                                         kinds=["metal"], tags=["tileable"], alpha=False)
        self.assertEqual(document["asset_ids"], [asset["id"] for asset in expected])

    def test_empty_matches_and_zero_limit_fail_without_partial_json(self):
        for args in (("search", "no-such-material-xyz"), ("list", "--limit", "0"),
                     ("list", "--alpha", "yes", "--near-color", "#fff")):
            with self.subTest(args=args):
                code, output, error = self.run_cli(*args)
                self.assertEqual(code, 2)
                self.assertEqual(output, "")
                self.assertIn("at least one matching asset", error)

    def test_consumer_size_limits_reject_instead_of_truncating(self):
        args = SimpleNamespace(sort=None, near_color=None, query="", stage=None, category=None, pack=None,
                               kind=None, tag=None, alpha="any", limit=None)
        assets = [{"id": f"pack:asset{index}"} for index in range(catalog.MAX_SELECTION_ASSETS)]
        document = json.loads(catalog._selection_cli(assets, args))
        self.assertEqual(len(document["asset_ids"]), 10000)
        self.assertEqual(document["asset_ids"][-1], "pack:asset9999")
        with self.assertRaisesRegex(catalog.CatalogError, "10000-asset"):
            catalog._selection_cli([*assets, {"id": "pack:overflow"}], args)
        args.query = "\u00e9" * (catalog.MAX_SELECTION_BYTES // 2)
        with self.assertRaisesRegex(catalog.CatalogError, "1 MiB"):
            catalog._selection_cli(assets[:1], args)

    def test_zip_and_palette_round_trip_keep_ids_order_and_retrieval_context(self):
        document = self.colour_document()
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            path = directory / "near-green.json"
            path.write_text(json.dumps(document), encoding="utf-8")
            retained = export_bundle.read_selection_document(path)
            selected = export_bundle.resolve_selection(self.assets, retained["asset_ids"])
            bundle = directory / "near-green.zip"
            export_bundle.export_bundle(ROOT, bundle, selected, selection_metadata=retained)
            self.assertEqual(export_bundle.verify_bundle(bundle)["asset_count"], len(document["asset_ids"]))
            with zipfile.ZipFile(bundle) as archive:
                self.assertEqual(json.loads(archive.read("selection.json")), document)
            palette_assets, metadata = export_palette.select_palette(ROOT, selection=path)
            self.assertEqual([asset["id"] for asset in palette_assets], document["asset_ids"])
            data, palette = export_palette.build_palette(palette_assets, name=metadata["name"], selection_metadata=metadata)
            self.assertEqual([swatch["id"] for swatch in palette["swatches"]], document["asset_ids"])
            rows = [tuple(int(channel) for channel in line.split()[:3])
                    for line in data.decode("utf-8").splitlines() if line.strip() and line.lstrip()[0].isdigit()]
            self.assertEqual(rows, [tuple(asset["base_rgb"]) for asset in palette_assets])

    def test_unknown_entries_are_rejected_by_both_python_consumers(self):
        document = self.colour_document()
        document["asset_ids"].append("unknown:missing")
        with self.assertRaisesRegex(catalog.CatalogError, "no asset"):
            export_bundle.resolve_selection(self.assets, document["asset_ids"])
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "unknown.json"
            path.write_text(json.dumps(document), encoding="utf-8")
            with self.assertRaisesRegex(catalog.CatalogError, "no asset"):
                export_palette.select_palette(ROOT, selection=path)

    @unittest.skipUnless(shutil.which("node"), "Node is optional; required for the actual gallery parser witness")
    def test_actual_gallery_parser_accepts_order_and_rejects_unknown_entries(self):
        document = self.colour_document()
        script = """
const fs = require('node:fs');
const core = require(process.argv[1]);
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
const parsed = core.parseRecipe(input.document, input.assets);
const bad = JSON.parse(JSON.stringify(input.document));
bad.asset_ids.push('unknown:missing');
let rejected = false;
try { core.parseSelection(bad, input.assets); } catch (_) { rejected = true; }
process.stdout.write(JSON.stringify({ids:Array.from(parsed.ids), preview:parsed.preview, rejected}));
"""
        result = subprocess.run([shutil.which("node"), "-e", script, str(ROOT / "gallery/core.js")],
                                input=json.dumps({"document": document, "assets": self.assets}),
                                capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {"ids": document["asset_ids"], "preview": None, "rejected": True})
        self.assertEqual(document, self.colour_document())


if __name__ == "__main__":
    unittest.main()
