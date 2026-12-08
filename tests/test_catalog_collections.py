"""Curated palettes remain valid selections without changing source maturity."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools import catalog


class RepositoryCollectionTests(unittest.TestCase):
    def test_each_curated_palette_resolves_and_preserves_source_identity(self):
        assets = catalog.load_catalog(ROOT)
        before = deepcopy(assets)
        collections = catalog.load_collections(ROOT, assets=assets)
        original_ids = {
            "warm-workstation", "cool-instrument-panel", "olive-field-equipment", "technical-drawing", "amber-signal"
        }
        self.assertTrue(original_ids <= {item["id"] for item in collections})
        for item in collections:
            with self.subTest(collection=item["id"]):
                if item["id"] in original_ids:
                    self.assertEqual(len(item["asset_ids"]), 6)
                self.assertFalse(item["production_approved"])
                self.assertEqual(item["sha256"], hashlib.sha256((ROOT / item["source_path"]).read_bytes()).hexdigest())
                self.assertEqual({role["asset_id"] for role in item["roles"]}, set(item["asset_ids"]))
                for identifier in item["asset_ids"]:
                    self.assertEqual(catalog.resolve_asset(assets, identifier)["id"], identifier)
        self.assertEqual(assets, before)

    def test_index_contains_reproducible_collection_sources(self):
        index = catalog.build_index(ROOT)
        self.assertEqual(index["collections"], catalog.build_index(ROOT)["collections"])
        self.assertTrue(all(item["source_path"].startswith("collections/") for item in index["collections"]))


class CollectionValidationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        (self.root / "collections").mkdir()
        self.path = self.root / "collections" / "palette.json"
        self.asset_id = "test_pack:tile"
        self.assets = [{"id": self.asset_id}]
        self.collection = {
            "schema_version": 1, "id": "palette", "title": "Palette", "description": "Suggested materials",
            "asset_ids": [self.asset_id],
            "roles": [{"asset_id": self.asset_id, "role": "Main surface", "usage": "Use as a masked fill."}],
            "notes": ["Suggested illustration use; source maturity is unchanged."], "production_approved": False,
        }

    def write(self, collection=None):
        self.path.write_text(json.dumps(self.collection if collection is None else collection), encoding="utf-8")

    def load(self):
        return catalog.load_collections(self.root, assets=self.assets)

    def test_missing_collection_directory_is_valid_for_older_checkouts(self):
        (self.root / "collections").rmdir()
        self.assertEqual(self.load(), [])

    def test_collection_ids_must_resolve_exactly_without_aliases(self):
        for members in ([], ["tile"], ["test_pack:missing"], [self.asset_id, self.asset_id], [False]):
            with self.subTest(members=members):
                self.write(dict(self.collection, asset_ids=members))
                with self.assertRaises(catalog.CatalogError):
                    self.load()

    def test_duplicate_or_unknown_role_assignments_are_rejected(self):
        for roles in ([], [{"asset_id": "other:tile", "role": "Main", "usage": "Use"}],
                      [{"asset_id": self.asset_id, "role": "", "usage": "Use"}],
                      [{"asset_id": self.asset_id, "role": "Main"}]):
            with self.subTest(roles=roles):
                self.write(dict(self.collection, roles=roles))
                with self.assertRaises(catalog.CatalogError):
                    self.load()

    def test_collection_cannot_promote_materials(self):
        for approved in (True, None, 0):
            with self.subTest(approved=approved):
                self.write(dict(self.collection, production_approved=approved))
                with self.assertRaisesRegex(catalog.CatalogError, "production approval"):
                    self.load()

    def test_name_schema_and_notes_are_checked(self):
        for change in (dict(schema_version=True), dict(schema_version=2), dict(id="other"), dict(notes=[]),
                       dict(notes=[None]), dict(description=""), dict(title="unpaired\ud800")):
            with self.subTest(change=change):
                self.write(dict(self.collection, **change))
                with self.assertRaises(catalog.CatalogError):
                    self.load()

    def test_collection_symlink_escape_is_rejected(self):
        with tempfile.TemporaryDirectory() as elsewhere:
            remote = Path(elsewhere) / "palette.json"
            remote.write_text(json.dumps(self.collection), encoding="utf-8")
            try:
                self.path.symlink_to(remote)
            except OSError as exc:
                self.skipTest(f"symlinks unavailable: {exc}")
            with self.assertRaisesRegex(catalog.CatalogError, "escapes"):
                self.load()

    def test_valid_collection_keeps_intentional_order_and_source_digest(self):
        self.assets.append({"id": "test_pack:accent"})
        self.collection["asset_ids"].append("test_pack:accent")
        self.collection["roles"].append({"asset_id": "test_pack:accent", "role": "Accent", "usage": "Use in a small region."})
        self.write()
        result = self.load()[0]
        self.assertEqual(result["asset_ids"], self.collection["asset_ids"])
        self.assertEqual(result["roles"], self.collection["roles"])
        self.assertEqual(result["sha256"], hashlib.sha256(self.path.read_bytes()).hexdigest())


if __name__ == "__main__":
    unittest.main()
