"""Visual notes stay bound to one exact stored source and an explicit method."""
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


class ReviewValidationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        (self.root / "reviews").mkdir()
        self.path = self.root / "reviews/fixture.json"
        self.assets = [{"id": "test_pack:tile", "sha256": "a" * 64}]
        self.review = {
            "schema_version": 1, "review_kind": "ai-assisted-visual", "review_date": "2026-12-08",
            "method": "Inspected a native-resolution repeated corner crop.",
            "limitations": "The full boundary was not inspected.", "production_approved": False,
            "assets": [{"asset_id": self.assets[0]["id"], "stored_sha256": self.assets[0]["sha256"],
                        "repeat_caveat": "A repeated motif is visible.", "scale_caveat": "Thin marks soften when reduced."}],
        }

    def write(self, value=None):
        self.path.write_text(json.dumps(self.review if value is None else value), encoding="utf-8")

    def load(self):
        return catalog.load_reviews(self.root, assets=self.assets)

    def test_optional_directory_keeps_older_checkouts_usable(self):
        self.path.parent.rmdir()
        self.assertEqual(self.load(), [])

    def test_valid_review_binds_exact_file_and_stored_source_without_mutation(self):
        original = deepcopy(self.assets)
        self.write()
        result = self.load()[0]
        self.assertEqual(result["asset_id"], self.assets[0]["id"])
        self.assertEqual(result["stored_sha256"], self.assets[0]["sha256"])
        self.assertEqual(result["sha256"], hashlib.sha256(self.path.read_bytes()).hexdigest())
        self.assertEqual(result["source_path"], "reviews/fixture.json")
        self.assertEqual(result["method"], self.review["method"])
        self.assertFalse(result["production_approved"])
        self.assertEqual(self.assets, original)

    def test_stale_sha_and_unknown_or_unnamespaced_assets_are_rejected(self):
        for field, value in (("stored_sha256", "0" * 64), ("asset_id", "test_pack:other"), ("asset_id", "tile")):
            review = deepcopy(self.review)
            review["assets"][0][field] = value
            self.write(review)
            with self.subTest(field=field, value=value), self.assertRaises(catalog.CatalogError):
                self.load()

    def test_multiple_active_assessments_require_explicit_supersession(self):
        self.write()
        duplicate = self.root / "reviews/later-review.json"
        duplicate.write_bytes(self.path.read_bytes())
        with self.assertRaisesRegex(catalog.CatalogError, "multiple active reviews"):
            self.load()

    def test_uppercase_json_suffix_cannot_change_discovery_across_platforms(self):
        (self.path.parent / "other.JSON").write_text(json.dumps(self.review), encoding="utf-8")
        with self.assertRaisesRegex(catalog.CatalogError, "review filenames"):
            self.load()

    def test_duplicate_entries_in_one_document_are_rejected(self):
        review = deepcopy(self.review)
        review["assets"].append(deepcopy(review["assets"][0]))
        self.write(review)
        with self.assertRaisesRegex(catalog.CatalogError, "duplicate review asset"):
            self.load()

    def test_review_cannot_claim_acceptance_or_an_unsupported_assessment_kind(self):
        for field, value in (("production_approved", True), ("production_approved", 0),
                             ("review_kind", "certified-seamless"), ("schema_version", True)):
            self.write({**self.review, field: value})
            with self.subTest(field=field, value=value), self.assertRaises(catalog.CatalogError):
                self.load()

    def test_date_and_method_are_real_explicit_metadata(self):
        for field, value in (("review_date", "2026-02-31"), ("review_date", "20261208"),
                             ("method", ""), ("limitations", "No limits\nHidden line")):
            self.write({**self.review, field: value})
            with self.subTest(field=field, value=value), self.assertRaises(catalog.CatalogError):
                self.load()

    def test_extra_grade_or_missing_caveat_cannot_be_ignored(self):
        for change in (lambda review: review.update(quality_score=99),
                       lambda review: review["assets"][0].pop("repeat_caveat")):
            review = deepcopy(self.review)
            change(review)
            self.write(review)
            with self.assertRaises(catalog.CatalogError):
                self.load()

    def test_sidecar_symlink_cannot_escape_review_directory(self):
        elsewhere = self.root / "outside.json"
        elsewhere.write_text(json.dumps(self.review), encoding="utf-8")
        try:
            self.path.symlink_to(elsewhere)
        except OSError as exc:
            self.skipTest(f"symlinks unavailable: {exc}")
        with self.assertRaisesRegex(catalog.CatalogError, "escapes"):
            self.load()


class RepositoryReviewTests(unittest.TestCase):
    def test_original_review_covers_each_opaque_source_without_promoting_it(self):
        assets = catalog.load_catalog(ROOT)
        originals = {
            asset["id"]: asset for asset in assets
            if asset["pack"] in {"material_texture_pack_01", "material_texture_pack_02"}
            and not asset["has_alpha"]
        }
        path = ROOT / "reviews/original-opaque-surfaces-20261208.json"
        document = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(len(originals), 44)
        self.assertEqual({entry["asset_id"] for entry in document["assets"]}, set(originals))
        for asset in originals.values():
            with self.subTest(asset=asset["id"]):
                review = asset["review"]
                self.assertEqual(review["source_path"], path.relative_to(ROOT).as_posix())
                self.assertEqual(review["stored_sha256"], asset["sha256"])
                self.assertEqual(review["sha256"], hashlib.sha256(path.read_bytes()).hexdigest())
                self.assertEqual(review["review_kind"], "ai-assisted-visual")
                self.assertFalse(review["production_approved"])
                self.assertFalse(asset["production_approved"])
                self.assertEqual(asset["stage"], "roughref" if asset["pack"].endswith("_01") else "mediumqual")

    def test_workshop_notes_are_attached_consistently_in_catalog_and_index(self):
        assets = catalog.load_catalog(ROOT)
        by_id = {asset["id"]: asset for asset in assets}
        document = json.loads((ROOT / "reviews/workshop-surfaces-20261208.json").read_text(encoding="utf-8"))
        for entry in document["assets"]:
            asset = by_id[entry["asset_id"]]
            self.assertEqual(asset["review"]["stored_sha256"], asset["sha256"])
            self.assertEqual(asset["review"]["repeat_caveat"], entry["repeat_caveat"])
            self.assertEqual(asset["stage"], "roughref")
            self.assertFalse(asset["production_approved"])
        carbon = by_id["material_texture_pack_03:charcoal_carbon_twill"]
        self.assertIn("phase jump", carbon["review"]["repeat_caveat"])
        self.assertEqual(catalog.build_index(ROOT)["assets"], assets)


if __name__ == "__main__":
    unittest.main()
