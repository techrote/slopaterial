"""Validate generated-reference ingestion without ever modifying source art."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from catalog_reference_pack import (
    ReferencePackError, build_reference_catalog, catalog_reference_pack,
    render_catalog,
)
from material_pipeline import IntegrityError, verify_asset


class ReferencePackTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="slopaterial-reference-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.pack_path = "roughref/material_texture_pack_03"
        self.pack = self.root / self.pack_path
        self.source = self.pack / "source_png/blue_steel.png"
        self.source.parent.mkdir(parents=True)
        image = Image.new("RGB", (4, 3), (10, 20, 30))
        image.save(self.source)
        image.close()
        self.original = self.source.read_bytes()
        self.metadata_path = self.pack / "metadata/generation.json"
        self.metadata_path.parent.mkdir()
        self.metadata = {
            "schema_version": 1, "title": "Workshop Surface References",
            "generation_date": "2026-12-08", "tool": "Test generator",
            "asset_status": "roughref; initial generated references",
            "assets": [{
                "id": "blue_steel", "filename": "blue_steel.png", "category": "metals",
                "kind": "weathered-metal", "description": "Quiet blue-grey steel.",
                "tags": ["metal", "blue"], "prompt": "A quiet steel surface.\nNo objects.",
                "generated_at": "2026-12-08T02:00:00Z", "generator": "Test generator",
            }],
        }
        self.write_metadata()

    def write_metadata(self):
        self.metadata_path.write_text(json.dumps(self.metadata, indent=2) + "\n", encoding="utf-8")

    def test_pixels_checksums_and_prompt_provenance_are_independent_of_file_order(self):
        rows = build_reference_catalog(self.root, self.pack_path)
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["sha256"], hashlib.sha256(self.original).hexdigest())
        self.assertEqual(row["dimensions"], [4, 3])
        self.assertEqual(row["mode"], "RGB")
        self.assertEqual(row["base_rgb_approx"], [10, 20, 30])
        self.assertEqual(set(row["seam"].values()), {0.0})
        self.assertEqual(row["generation_metadata_sha256"], hashlib.sha256(self.metadata_path.read_bytes()).hexdigest())
        self.assertEqual(row["prompt_sha256"], hashlib.sha256(self.metadata["assets"][0]["prompt"].encode("utf-8")).hexdigest())
        self.assertEqual(row["pack_title"], "Texture Pack 03 — Workshop Surface References")
        self.assertIn("not approved for production", row["quality"])
        self.assertIn("not-verified-seamless", row["tags"])
        self.assertEqual(render_catalog(rows), render_catalog(build_reference_catalog(self.root, self.pack_path)))
        self.assertEqual(self.source.read_bytes(), self.original)

    def test_create_check_and_explicit_replace_preserve_sources(self):
        result = catalog_reference_pack(self.root, self.pack_path)
        self.assertEqual(result["mode"], "created")
        output = self.pack / "catalog.jsonl"
        original_catalog = output.read_bytes()
        with self.assertRaisesRegex(ReferencePackError, "already exists"):
            catalog_reference_pack(self.root, self.pack_path)
        checked = catalog_reference_pack(self.root, self.pack_path, check=True)
        self.assertEqual(checked["sha256"], result["sha256"])
        self.assertEqual(output.read_bytes(), original_catalog)
        self.metadata["assets"][0]["prompt"] += " A deliberate provenance correction."
        self.write_metadata()
        with self.assertRaisesRegex(ReferencePackError, "differs"):
            catalog_reference_pack(self.root, self.pack_path, check=True)
        self.assertEqual(output.read_bytes(), original_catalog)
        replaced = catalog_reference_pack(self.root, self.pack_path, replace=True)
        self.assertEqual(replaced["mode"], "replaced")
        self.assertNotEqual(replaced["sha256"], result["sha256"])
        self.assertEqual(self.source.read_bytes(), self.original)

    def test_missing_check_does_not_create_a_catalog(self):
        with self.assertRaisesRegex(ReferencePackError, "Catalog is missing"):
            catalog_reference_pack(self.root, self.pack_path, check=True)
        self.assertFalse((self.pack / "catalog.jsonl").exists())

    def test_missing_or_unlisted_sources_stop_publication(self):
        self.source.rename(self.source.with_name("unlisted.png"))
        with self.assertRaisesRegex(ReferencePackError, "Missing source PNGs"):
            catalog_reference_pack(self.root, self.pack_path)
        self.source.with_name("unlisted.png").rename(self.source)
        self.source.with_name("unlisted.png").write_bytes(self.original)
        with self.assertRaisesRegex(ReferencePackError, "Unlisted files"):
            catalog_reference_pack(self.root, self.pack_path)
        self.assertFalse((self.pack / "catalog.jsonl").exists())

    def test_duplicate_ids_and_case_colliding_filenames_are_rejected(self):
        for field in ("id", "filename"):
            duplicate = deepcopy(self.metadata["assets"][0])
            duplicate["id"] = "second"
            duplicate["filename"] = "second.png"
            duplicate[field] = self.metadata["assets"][0][field].upper()
            self.metadata["assets"].append(duplicate)
            self.write_metadata()
            with self.subTest(field=field), self.assertRaisesRegex(ReferencePackError, "case-colliding"):
                build_reference_catalog(self.root, self.pack_path)
            self.metadata["assets"].pop()

    def test_generation_record_requires_prompt_and_valid_timestamp(self):
        original = deepcopy(self.metadata)
        for field, value in (("prompt", ""), ("generated_at", "2026-13-32"), ("filename", "../escape.png"), ("filename", "CON.png")):
            self.metadata = deepcopy(original)
            self.metadata["assets"][0][field] = value
            self.write_metadata()
            with self.subTest(field=field, value=value), self.assertRaises(ReferencePackError):
                build_reference_catalog(self.root, self.pack_path)

    def test_metadata_duplicate_keys_are_rejected(self):
        self.metadata_path.write_text('{"schema_version":1,"schema_version":1}', encoding="utf-8")
        with self.assertRaisesRegex(ReferencePackError, "Duplicate JSON"):
            build_reference_catalog(self.root, self.pack_path)

    def test_nonstandard_generation_numbers_never_replace_a_valid_catalog(self):
        catalog_reference_pack(self.root, self.pack_path)
        output = self.pack / "catalog.jsonl"
        before = output.read_bytes()
        original = deepcopy(self.metadata)
        for number in (float("nan"), float("inf"), float("-inf")):
            for nested in (False, True):
                self.metadata = deepcopy(original)
                if nested:
                    self.metadata["assets"][0]["future_metadata"] = {"samples": [number]}
                else:
                    self.metadata["future_metadata"] = number
                self.write_metadata()
                with self.subTest(number=number, nested=nested), self.assertRaisesRegex(ReferencePackError, "Non-standard JSON number"):
                    catalog_reference_pack(self.root, self.pack_path, replace=True)
                self.assertEqual(output.read_bytes(), before)
                self.assertEqual(self.source.read_bytes(), self.original)

    def test_source_verifier_rejects_nonstandard_generation_numbers_after_rehashing(self):
        row = build_reference_catalog(self.root, self.pack_path)[0]
        asset = {
            **row, "id": "material_texture_pack_03:" + row["id"], "source_id": row["id"],
            "path": self.pack_path + "/" + row["path"], "source_sha256": row["sha256"],
            "generation_metadata_path": self.pack_path + "/metadata/generation.json",
        }
        original = deepcopy(self.metadata)
        for number in (float("nan"), float("inf"), float("-inf")):
            self.metadata = deepcopy(original)
            self.metadata["future_metadata"] = {"samples": [number]}
            self.write_metadata()
            asset["generation_metadata_sha256"] = hashlib.sha256(self.metadata_path.read_bytes()).hexdigest()
            with self.subTest(number=number), self.assertRaisesRegex(IntegrityError, "Non-standard JSON number"):
                verify_asset(self.root, asset)
            self.assertEqual(self.source.read_bytes(), self.original)

    def test_maturity_promotion_original_rewrite_and_traversal_are_rejected(self):
        paths = (
            "mediumqual/material_texture_pack_03", "heavilyrefined/material_texture_pack_03",
            "roughref/somewhatrefined", "roughref/material_texture_pack_01",
            "roughref/material_texture_pack_02", "roughref/../escaped",
            str(self.pack), "roughref\\material_texture_pack_03",
        )
        for path in paths:
            with self.subTest(path=path), self.assertRaises(ReferencePackError):
                build_reference_catalog(self.root, path)
        self.metadata["asset_status"] = "mediumqual; accept me"
        self.write_metadata()
        with self.assertRaisesRegex(ReferencePackError, "asset_status"):
            build_reference_catalog(self.root, self.pack_path)

    def test_mislabelled_jpeg_and_palette_png_are_not_converted(self):
        for mode, format in (("RGB", "JPEG"), ("P", "PNG")):
            image = Image.new(mode, (4, 3))
            image.save(self.source, format=format)
            image.close()
            bytes_before = self.source.read_bytes()
            with self.subTest(mode=mode), self.assertRaises(ReferencePackError):
                build_reference_catalog(self.root, self.pack_path)
            self.assertEqual(self.source.read_bytes(), bytes_before)

    def test_alpha_mean_ignores_hidden_rgb_without_modifying_it(self):
        pixels = bytes((100, 0, 0, 255, 0, 100, 0, 255, 0, 0, 255, 0, 255, 255, 255, 0))
        image = Image.frombytes("RGBA", (2, 2), pixels)
        image.save(self.source)
        image.close()
        before = self.source.read_bytes()
        row = build_reference_catalog(self.root, self.pack_path)[0]
        self.assertEqual(row["base_rgb_approx"], [50, 50, 0])
        self.assertEqual(row["mode"], "RGBA")
        self.assertEqual(self.source.read_bytes(), before)

    def test_symlink_sources_and_catalog_destinations_are_rejected(self):
        outside = self.root / "outside.png"
        outside.write_bytes(self.original)
        self.source.unlink()
        try:
            self.source.symlink_to(outside)
        except OSError as exc:
            self.skipTest(f"Symbolic links unavailable: {exc}")
        with self.assertRaisesRegex(ReferencePackError, "symbolic link"):
            build_reference_catalog(self.root, self.pack_path)
        self.source.unlink()
        self.source.write_bytes(self.original)
        output = self.pack / "catalog.jsonl"
        output.symlink_to(outside)
        with self.assertRaisesRegex(ReferencePackError, "symbolic link"):
            catalog_reference_pack(self.root, self.pack_path, replace=True)
        self.assertEqual(outside.read_bytes(), self.original)

    def test_corrupt_image_does_not_replace_an_existing_catalog(self):
        catalog_reference_pack(self.root, self.pack_path)
        output = self.pack / "catalog.jsonl"
        before = output.read_bytes()
        self.source.write_bytes(b"not a png")
        with self.assertRaisesRegex(ReferencePackError, "Cannot decode"):
            catalog_reference_pack(self.root, self.pack_path, replace=True)
        self.assertEqual(output.read_bytes(), before)

    def test_source_verifier_binds_metadata_prompt_generator_and_filename(self):
        row = build_reference_catalog(self.root, self.pack_path)[0]
        asset = {
            **row, "id": "material_texture_pack_03:" + row["id"], "source_id": row["id"],
            "path": self.pack_path + "/" + row["path"], "source_sha256": row["sha256"],
            "generation_metadata_path": self.pack_path + "/metadata/generation.json",
        }
        self.assertTrue(verify_asset(self.root, asset)["generation_metadata_verified"])
        original = deepcopy(self.metadata)
        for field, value, message in (
            ("prompt", "A changed prompt.", "prompt SHA-256 mismatch"),
            ("generator", "A different generator", "generator or generation date"),
            ("generated_at", "2026-12-09", "generator or generation date"),
            ("filename", "another.png", "different PNG"),
        ):
            self.metadata = deepcopy(original)
            self.metadata["assets"][0][field] = value
            self.write_metadata()
            with self.subTest(field=field), self.assertRaisesRegex(IntegrityError, "metadata SHA-256 mismatch"):
                verify_asset(self.root, asset)
            rebound = {**asset, "generation_metadata_sha256": hashlib.sha256(self.metadata_path.read_bytes()).hexdigest()}
            with self.subTest(field=field, rehashed=True), self.assertRaisesRegex(IntegrityError, message):
                verify_asset(self.root, rebound)

    def test_source_verifier_rejects_duplicate_generation_records(self):
        row = build_reference_catalog(self.root, self.pack_path)[0]
        self.metadata["assets"].append(deepcopy(self.metadata["assets"][0]))
        self.write_metadata()
        asset = {
            **row, "id": "material_texture_pack_03:" + row["id"], "source_id": row["id"],
            "path": self.pack_path + "/" + row["path"], "source_sha256": row["sha256"],
            "generation_metadata_path": self.pack_path + "/metadata/generation.json",
            "generation_metadata_sha256": hashlib.sha256(self.metadata_path.read_bytes()).hexdigest(),
        }
        with self.assertRaisesRegex(IntegrityError, "missing or duplicated"):
            verify_asset(self.root, asset)


if __name__ == "__main__":
    unittest.main()
