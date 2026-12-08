"""Bundle integration checks: source identity, deterministic output and safe failure."""

from copy import deepcopy
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from export_bundle import (
    BundleError, checked_member, export_bundle, read_selection, read_selection_document,
    validate_preview, verify_bundle,
)
from catalog import load_reviews


def sha(data):
    return hashlib.sha256(data).hexdigest()


class BundleTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.pack = "mediumqual/test_pack"
        self.path = f"{self.pack}/sample.png"
        folder = self.root / self.pack
        folder.mkdir(parents=True)
        self.pixels = bytes((12, 34, 56, 0, 78, 90, 12, 127))
        with Image.frombytes("RGBA", (2, 1), self.pixels) as image:
            image.save(self.root / self.path)
        self.raw = (self.root / self.path).read_bytes()
        self.pattern = struct.pack(">5I", 31, 1, 2, 1, 4) + b"GPATSample\0" + self.pixels
        self.asset = {
            "id": "test_pack:sample", "source_id": "sample", "title": "Sample",
            "pack": "test_pack", "pack_path": self.pack, "stage": "mediumqual",
            "catalog_path": f"{self.pack}/catalog.jsonl", "quality": "mediumqual; not approved for production",
            "path": self.path, "sha256": sha(self.raw), "source_sha256": sha(self.raw),
            "dimensions": [2, 1], "mode": "RGBA", "production_approved": False,
            "pat": {"filename": "sample.pat", "display_name": "Sample", "sha256": sha(self.pattern)},
        }
        self.source_row = {
            "id": "sample", "path": "sample.png", "sha256": sha(self.raw),
            "dimensions": [2, 1], "mode": "RGBA", "quality": self.asset["quality"],
            "pat_filename": "sample.pat", "pat_display_name": "Sample", "pat_sha256": sha(self.pattern),
        }
        (folder / "catalog.jsonl").write_text(json.dumps(self.source_row) + "\n", encoding="utf-8")
        (folder / "README.md").write_text("# Candidate pack\n", encoding="utf-8")
        (self.root / "mediumqual/readme.md").write_text("Candidate stage\n", encoding="utf-8")
        self.output = self.root / "bundle.zip"

    def rewrite_bundle(self, change):
        """Change a bundle and rehash it, testing semantics beyond raw hashes."""
        with zipfile.ZipFile(self.output) as archive:
            members = {name: archive.read(name) for name in archive.namelist()}
        manifest = json.loads(members.pop("manifest.json"))
        change(members, manifest)
        for record in manifest["members"]:
            if record["path"] in members:
                data = members[record["path"]]
                record["sha256"] = sha(data)
                record["bytes"] = len(data)
        members["manifest.json"] = json.dumps(manifest).encode()
        altered = self.root / "altered.zip"
        with zipfile.ZipFile(altered, "w") as archive:
            for name, data in members.items():
                archive.writestr(name, data)
        return altered

    def add_generation_provenance(self):
        # Generated references use canonical source_png filenames.
        old = self.root / self.path
        self.path = f"{self.pack}/source_png/sample.png"
        (self.root / self.path).parent.mkdir()
        old.rename(self.root / self.path)
        self.asset["path"] = self.path
        self.source_row["path"] = "source_png/sample.png"
        self.prompt = "A restrained surface reference.\nKeep the texture flat."
        metadata = {"schema_version": 1, "title": "Test references", "assets": [
            {"id": "sample", "filename": "sample.png", "prompt": self.prompt,
             "generated_at": "2026-12-08", "generator": "Recorded test generator"}
        ]}
        path = self.root / self.pack / "metadata/generation.json"
        path.parent.mkdir()
        path.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
        fields = {"generation_metadata_path": "metadata/generation.json", "generation_metadata_sha256": sha(path.read_bytes()),
                  "prompt_sha256": sha(self.prompt.encode()), "generated_at": "2026-12-08", "generator": "Recorded test generator"}
        self.source_row.update(fields)
        self.asset.update(fields)
        self.asset["generation_metadata_path"] = f"{self.pack}/metadata/generation.json"
        (self.root / self.pack / "catalog.jsonl").write_text(json.dumps(self.source_row) + "\n", encoding="utf-8")
        return path

    @staticmethod
    def change_json(members, path, change):
        value = json.loads(members[path])
        change(value)
        members[path] = json.dumps(value).encode()

    def add_opaque_companion(self):
        path = f"{self.pack}/surface.png"
        with Image.new("RGB", (2, 1), (190, 200, 180)) as image:
            image.save(self.root / path)
        checksum = sha((self.root / path).read_bytes())
        asset = {**self.asset, "id": "test_pack:surface", "source_id": "surface", "title": "Surface",
                 "path": path, "sha256": checksum, "source_sha256": checksum, "mode": "RGB", "pat": None}
        source_row = {"id": "surface", "path": "surface.png", "sha256": checksum,
                      "dimensions": [2, 1], "mode": "RGB", "quality": asset["quality"]}
        with (self.root / self.pack / "catalog.jsonl").open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(source_row) + "\n")
        return asset

    def add_review_provenance(self):
        document = {"schema_version": 1, "review_kind": "ai-assisted-visual", "review_date": "2026-12-08",
                    "method": "Inspected a native corner repeat.", "limitations": "Only the stated crop was inspected.",
                    "production_approved": False,
                    "assets": [{"asset_id": self.asset["id"], "stored_sha256": self.asset["sha256"],
                                "repeat_caveat": "A repeat boundary needs refinement.",
                                "scale_caveat": "Fine lines soften when reduced."}]}
        path = self.root / "reviews/fixture.json"
        path.parent.mkdir()
        path.write_text(json.dumps(document), encoding="utf-8")
        self.asset["review"] = load_reviews(self.root, assets=[self.asset])[0]
        return path

    def recipe(self, companion=None):
        primary = self.asset
        sources = [primary] if companion is None else [companion, primary]
        return {"schema_version": 1, "title": "Working ink view", "asset_ids": [asset["id"] for asset in sources],
                "preview": {"schema_version": 1, "primary_id": primary["id"],
                            "companion_id": companion["id"] if companion else None,
                            "stored_sha256": {asset["id"]: asset["sha256"] for asset in sources},
                            "repeats": 2, "scale_percent": 75, "fit_to_viewport": False,
                            "background": "paper", "ink_opacity_percent": 40, "seam_guides": True}}

    def test_recipe_and_curated_metadata_survive_in_declared_order(self):
        companion = self.add_opaque_companion()
        recipe = self.recipe(companion)
        recipe["notes"] = "This is a view suggestion, not acceptance."
        recipe["roles"] = [{"asset_id": companion["id"], "role": "Ground"}, {"asset_id": self.asset["id"], "role": "Marks"}]
        result = export_bundle(self.root, self.output, [self.asset, companion], selection_metadata=recipe)
        self.assertTrue(result["preview_preserved"])
        with zipfile.ZipFile(self.output) as archive:
            self.assertEqual(json.loads(archive.read("selection.json")), recipe)
            self.assertEqual(archive.read(self.path), self.raw)
            self.assertIn(b"source-bound preview recipe", archive.read("README.md"))
        self.assertTrue(verify_bundle(self.output)["preview_preserved"])

    def test_wrong_recipe_identity_and_mismatched_selection_fail_before_writing(self):
        for case in ("changed_source", "missing_selected_asset", "unknown_selected_asset"):
            recipe = self.recipe()
            if case == "changed_source":
                recipe["preview"]["stored_sha256"][self.asset["id"]] = "0" * 64
            elif case == "missing_selected_asset":
                recipe["asset_ids"] = ["test_pack:other"]
            else:
                recipe["asset_ids"].append("test_pack:other")
            output = self.root / "not-created" / f"{case}.zip"
            with self.subTest(case=case), self.assertRaises(BundleError):
                export_bundle(self.root, output, [self.asset], selection_metadata=recipe)
            self.assertFalse(output.parent.exists())

    def test_recipe_uses_stored_container_digest_for_lossless_reencode(self):
        # The historical source digest is not the PNG that a recipe reopens.
        self.asset["source_sha256"] = "f" * 64
        recipe = self.recipe()
        self.assertEqual(validate_preview(recipe["preview"], recipe["asset_ids"], [self.asset])["stored_sha256"],
                         {self.asset["id"]: self.asset["sha256"]})
        recipe["preview"]["stored_sha256"][self.asset["id"]] = self.asset["source_sha256"]
        with self.assertRaisesRegex(BundleError, "stored PNG identity"):
            validate_preview(recipe["preview"], recipe["asset_ids"], [self.asset])

    def test_recipe_pair_must_have_opposite_alpha_modes(self):
        companion = self.add_opaque_companion()
        recipe = self.recipe(companion)
        companion["mode"] = "RGBA"
        with self.assertRaisesRegex(BundleError, "RGB material with an RGBA"):
            validate_preview(recipe["preview"], recipe["asset_ids"], [self.asset, companion])

    def test_strict_recipe_fields_prevent_silent_defaults(self):
        changes = [
            lambda recipe: recipe["preview"].pop("seam_guides"),
            lambda recipe: recipe["preview"].update(opacity=40),
            lambda recipe: recipe["preview"].update(scale_percent=True),
            lambda recipe: recipe["preview"].update(scale_percent=4),
            lambda recipe: recipe["preview"].update(scale_percent=151),
            lambda recipe: recipe["preview"].update(scale_percent=10**1000),
            lambda recipe: recipe["preview"].update(repeats=1.5),
            lambda recipe: recipe["preview"].update(ink_opacity_percent=-1),
            lambda recipe: recipe["preview"].update(ink_opacity_percent=float("inf")),
            lambda recipe: recipe["preview"].update(fit_to_viewport=1),
            lambda recipe: recipe["preview"].update(background="unknown"),
            lambda recipe: recipe["preview"].update(companion_id=recipe["preview"]["primary_id"]),
            lambda recipe: recipe["preview"]["stored_sha256"].update({"test_pack:other": "0" * 64}),
            lambda recipe: recipe.update(asset_ids=["sample"]),
        ]
        for number, change in enumerate(changes):
            recipe = self.recipe()
            change(recipe)
            with self.subTest(case=number), self.assertRaises(BundleError):
                validate_preview(recipe["preview"], recipe["asset_ids"])

    def test_integral_json_number_spellings_match_browser_schema_semantics(self):
        recipe = self.recipe()
        recipe["schema_version"] = 1.0
        recipe["preview"].update(schema_version=1.0, repeats=2.0, scale_percent=75.0, ink_opacity_percent=0.0)
        path = self.root / "recipe.json"
        path.write_text(json.dumps(recipe), encoding="utf-8")
        document = read_selection_document(path)
        for field in ("schema_version", "repeats", "scale_percent", "ink_opacity_percent"):
            self.assertIs(type(document["preview"][field]), int)
        self.assertEqual(document["preview"]["ink_opacity_percent"], 0)

    def test_optional_ink_scale_and_colour_survive_without_changing_sources(self):
        companion = self.add_opaque_companion()
        recipe = self.recipe(companion)
        recipe["preview"].update(ink_scale_percent=50.0, ink_color="#A1B2C3")
        export_bundle(self.root, self.output, [self.asset, companion], selection_metadata=recipe)
        with zipfile.ZipFile(self.output) as archive:
            preserved = json.loads(archive.read("selection.json"))["preview"]
            self.assertEqual(preserved["ink_scale_percent"], 50)
            self.assertIs(type(preserved["ink_scale_percent"]), int)
            self.assertEqual(preserved["ink_color"], "#a1b2c3")
            self.assertEqual(archive.read(self.path), self.raw)
        self.assertTrue(verify_bundle(self.output)["preview_preserved"])

    def test_ink_extensions_are_bounded_and_legacy_defaults_remain_implicit(self):
        recipe = self.recipe()
        parsed = validate_preview(recipe["preview"], recipe["asset_ids"])
        self.assertNotIn("ink_scale_percent", parsed)
        self.assertNotIn("ink_color", parsed)
        for field, bad in (("ink_scale_percent", 24), ("ink_scale_percent", 401), ("ink_scale_percent", True),
                           ("ink_scale_percent", 50.5), ("ink_color", "#abc"), ("ink_color", "red"),
                           ("ink_color", 123456), ("ink_color", "#12345g")):
            preview = {**recipe["preview"], field: bad}
            with self.subTest(field=field, value=bad), self.assertRaises(BundleError):
                validate_preview(preview, recipe["asset_ids"])
        defaults = validate_preview({**recipe["preview"], "ink_scale_percent": 100, "ink_color": None}, recipe["asset_ids"])
        self.assertEqual(defaults["ink_scale_percent"], 100)
        self.assertIsNone(defaults["ink_color"])

    def test_rehashed_archive_cannot_change_recipe_source_binding(self):
        export_bundle(self.root, self.output, [self.asset], selection_metadata=self.recipe())
        def mutate(members, manifest):
            self.change_json(members, "selection.json", lambda obj: obj["preview"]["stored_sha256"].update({self.asset["id"]: "0" * 64}))
        altered = self.rewrite_bundle(mutate)
        with self.assertRaisesRegex(BundleError, "stored PNG identity"):
            verify_bundle(altered)

    def test_legacy_plain_selection_still_exports_without_a_recipe(self):
        metadata = {"schema_version": 1, "title": "Legacy notes", "asset_ids": [self.asset["source_id"]]}
        result = export_bundle(self.root, self.output, [self.asset], selection_metadata=metadata)
        self.assertFalse(result["preview_preserved"])
        with zipfile.ZipFile(self.output) as archive:
            self.assertEqual(json.loads(archive.read("selection.json")),
                             {"schema_version": 1, "title": "Legacy notes", "asset_ids": [self.asset["id"]]})

    def test_review_sidecar_and_normalized_observations_survive_export(self):
        review = self.add_review_provenance()
        export_bundle(self.root, self.output, [self.asset])
        with zipfile.ZipFile(self.output) as archive:
            self.assertEqual(archive.read("provenance/reviews/fixture.json"), review.read_bytes())
            selected = json.loads(archive.read("catalog.json"))["assets"][0]
            self.assertEqual(selected["review"], self.asset["review"])
        self.assertTrue(verify_bundle(self.output)["verified"])

    def test_changed_review_blocks_export_before_output_creation(self):
        review = self.add_review_provenance()
        review.write_text("Changed review", encoding="utf-8")
        with self.assertRaisesRegex(BundleError, "Review sidecar SHA-256 mismatch"):
            export_bundle(self.root, self.output, [self.asset])
        self.assertFalse(self.output.exists())

    def test_rehashed_sidecar_cannot_silently_change_catalogued_caveats(self):
        self.add_review_provenance()
        export_bundle(self.root, self.output, [self.asset])
        def mutate(members, manifest):
            path = "provenance/reviews/fixture.json"
            self.change_json(members, path, lambda obj: obj["assets"][0].update(repeat_caveat="Different observations"))
            checksum = sha(members[path])
            self.change_json(members, "catalog.json", lambda obj: obj["assets"][0]["review"].update(sha256=checksum))
        altered = self.rewrite_bundle(mutate)
        with self.assertRaisesRegex(BundleError, "notes differ"):
            verify_bundle(altered)

    def test_review_cannot_be_rebound_to_another_stored_source(self):
        self.add_review_provenance()
        export_bundle(self.root, self.output, [self.asset])
        def mutate(members, manifest):
            path = "provenance/reviews/fixture.json"
            self.change_json(members, path, lambda obj: obj["assets"][0].update(stored_sha256="0" * 64))
            checksum = sha(members[path])
            self.change_json(members, "catalog.json", lambda obj: obj["assets"][0]["review"].update(sha256=checksum, stored_sha256="0" * 64))
        altered = self.rewrite_bundle(mutate)
        with self.assertRaisesRegex(BundleError, "does not identify the selected stored PNG"):
            verify_bundle(altered)

    def test_original_bytes_patterns_and_provenance_survive_export(self):
        result = export_bundle(self.root, self.output, [self.asset], include_pat=True)
        self.assertEqual((result["asset_count"], result["pat_count"]), (1, 1))
        with zipfile.ZipFile(self.output) as archive:
            self.assertEqual(archive.read(self.path), self.raw)
            self.assertEqual(archive.read("gimp_patterns/test_pack/sample.pat"), self.pattern)
            self.assertEqual(archive.read(f"provenance/{self.pack}/catalog.jsonl"), (self.root / self.pack / "catalog.jsonl").read_bytes())
            for info in archive.infolist():
                self.assertEqual(info.date_time, (1980, 1, 1, 0, 0, 0))
            manifest = json.loads(archive.read("manifest.json"))
            self.assertFalse(manifest["production_approved"])
            for member in manifest["members"]:
                self.assertEqual(sha(archive.read(member["path"])), member["sha256"])
        self.assertEqual((self.root / self.path).read_bytes(), self.raw)

    def test_export_is_reproducible_across_output_name_and_source_mtime(self):
        export_bundle(self.root, self.output, [self.asset], include_pat=True)
        import os
        os.utime(self.root / self.path, (1700000000, 1700000000))
        second = self.root / "second.zip"
        export_bundle(self.root, second, [self.asset], include_pat=True)
        self.assertEqual(self.output.read_bytes(), second.read_bytes())

    def test_existing_output_requires_explicit_replace(self):
        self.output.write_bytes(b"owner data")
        with self.assertRaisesRegex(BundleError, "already exists"):
            export_bundle(self.root, self.output, [self.asset])
        self.assertEqual(self.output.read_bytes(), b"owner data")
        export_bundle(self.root, self.output, [self.asset], replace=True)
        self.assertTrue(verify_bundle(self.output)["verified"])

    def test_corrupt_source_does_not_replace_existing_output(self):
        self.output.write_bytes(b"existing archive")
        (self.root / self.path).write_bytes(b"corrupt PNG")
        with self.assertRaisesRegex(BundleError, "Source SHA-256 mismatch"):
            export_bundle(self.root, self.output, [self.asset], replace=True)
        self.assertEqual(self.output.read_bytes(), b"existing archive")
        self.assertFalse(list(self.root.glob("*.tmp")))

    def test_bad_pat_manifest_fails_without_creating_archive(self):
        bad = deepcopy(self.asset)
        bad["pat"]["sha256"] = "0" * 64
        with self.assertRaisesRegex(BundleError, "Rebuilt PAT SHA-256 mismatch"):
            export_bundle(self.root, self.output, [bad], include_pat=True)
        self.assertFalse(self.output.exists())
        self.assertFalse(list(self.root.glob(".*.tmp")))

    def test_png_only_asset_does_not_acquire_invented_pat_provenance(self):
        no_pat = {**self.asset, "pat": None}
        for key in ("pat_filename", "pat_display_name", "pat_sha256"):
            self.source_row.pop(key)
        (self.root / self.pack / "catalog.jsonl").write_text(json.dumps(self.source_row) + "\n", encoding="utf-8")
        export_bundle(self.root, self.output, [no_pat], include_pat=True)
        with zipfile.ZipFile(self.output) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            self.assertEqual(manifest["pat_count"], 0)
            self.assertEqual(manifest["pat_unavailable"], [no_pat["id"]])
            self.assertIn(b"no original PAT manifest", archive.read("README.md"))

    def test_metadata_schema_versions_cannot_be_silently_ignored(self):
        export_bundle(self.root, self.output, [self.asset])
        for path in ("catalog.json", "selection.json"):
            for value in (2, True, None):
                with self.subTest(path=path, value=value):
                    altered = self.rewrite_bundle(lambda members, manifest: self.change_json(members, path, lambda obj: obj.update(schema_version=value)))
                    with self.assertRaisesRegex(BundleError, "schema_version"):
                        verify_bundle(altered)

    def test_metadata_duplicate_keys_are_rejected_after_rehashing(self):
        export_bundle(self.root, self.output, [self.asset])
        def mutate(members, manifest):
            text = members["selection.json"].decode().rstrip()
            members["selection.json"] = (text[:-1] + ', "schema_version": 1}').encode()
        altered = self.rewrite_bundle(mutate)
        with self.assertRaisesRegex(BundleError, "Duplicate JSON key"):
            verify_bundle(altered)

    def test_orphan_pat_record_is_rejected_even_with_consistent_hashes_and_count(self):
        export_bundle(self.root, self.output, [self.asset], include_pat=True)
        def mutate(members, manifest):
            name = "gimp_patterns/test_pack/orphan.pat"
            members[name] = self.pattern
            manifest["members"].append({"path": name, "bytes": len(self.pattern), "sha256": sha(self.pattern), "role": "reconstructed_pat", "asset_id": self.asset["id"]})
            manifest["pat_count"] += 1
        altered = self.rewrite_bundle(mutate)
        with self.assertRaisesRegex(BundleError, "unreferenced PAT"):
            verify_bundle(altered)

    def test_catalog_cannot_promote_an_asset_or_change_its_stage(self):
        export_bundle(self.root, self.output, [self.asset])
        for update, error in ((dict(production_approved=True), "production approval"),
                              (dict(stage="heavilyrefined"), "maturity stage"),
                              (dict(quality="mediumqual; approved"), "quality differs"),
                              (dict(pack="invented"), "identity")):
            with self.subTest(update=update):
                altered = self.rewrite_bundle(lambda members, manifest: self.change_json(members, "catalog.json", lambda obj: obj["assets"][0].update(update)))
                with self.assertRaisesRegex(BundleError, error):
                    verify_bundle(altered)

    def test_selected_hash_must_agree_with_original_catalog_provenance(self):
        export_bundle(self.root, self.output, [self.asset])
        path = f"provenance/{self.pack}/catalog.jsonl"
        altered = self.rewrite_bundle(lambda members, manifest: self.change_json(members, path, lambda obj: obj.update(sha256="0" * 64)))
        with self.assertRaisesRegex(BundleError, "differs from source provenance"):
            verify_bundle(altered)

    def test_pat_metadata_cannot_be_removed_or_invented(self):
        export_bundle(self.root, self.output, [self.asset])
        altered = self.rewrite_bundle(lambda members, manifest: self.change_json(members, "catalog.json", lambda obj: obj["assets"][0].update(pat=None)))
        with self.assertRaisesRegex(BundleError, "lost original PAT"):
            verify_bundle(altered)

    def test_png_only_export_does_not_list_unrequested_patterns_as_unavailable(self):
        export_bundle(self.root, self.output, [self.asset], include_pat=False)
        with zipfile.ZipFile(self.output) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            self.assertFalse(manifest["pat_requested"])
            self.assertEqual(manifest["pat_unavailable"], [])
        altered = self.rewrite_bundle(lambda members, manifest: manifest.update(pat_unavailable=[self.asset["id"]]))
        with self.assertRaisesRegex(BundleError, "pat_unavailable"):
            verify_bundle(altered)

    def test_requested_pat_cannot_be_omitted_from_catalog(self):
        export_bundle(self.root, self.output, [self.asset], include_pat=True)
        altered = self.rewrite_bundle(lambda members, manifest: self.change_json(members, "catalog.json", lambda obj: obj["assets"][0].update(archive_pat_path=None)))
        with self.assertRaisesRegex(BundleError, "Requested PAT is missing"):
            verify_bundle(altered)

    def test_requested_pat_marker_must_be_boolean(self):
        export_bundle(self.root, self.output, [self.asset])
        for value in (1, "false", None):
            with self.subTest(value=value):
                altered = self.rewrite_bundle(lambda members, manifest: manifest.update(pat_requested=value))
                with self.assertRaisesRegex(BundleError, "pat_requested"):
                    verify_bundle(altered)

    def test_metadata_roles_are_not_arbitrary_labels(self):
        export_bundle(self.root, self.output, [self.asset])
        def mutate(members, manifest):
            next(row for row in manifest["members"] if row["path"] == "README.md")["role"] = "provenance"
        altered = self.rewrite_bundle(mutate)
        with self.assertRaisesRegex(BundleError, "Provenance member"):
            verify_bundle(altered)

    def test_symlink_archive_members_are_rejected_without_extraction(self):
        export_bundle(self.root, self.output, [self.asset])
        altered = self.root / "symlink.zip"
        with zipfile.ZipFile(self.output) as original, zipfile.ZipFile(altered, "w") as archive:
            for info in original.infolist():
                if info.filename == self.path:
                    info.external_attr = 0o120777 << 16
                archive.writestr(info, original.read(info.filename))
        with self.assertRaisesRegex(BundleError, "regular file"):
            verify_bundle(altered)

    def test_generation_prompts_and_records_survive_export_byte_for_byte(self):
        metadata = self.add_generation_provenance()
        export_bundle(self.root, self.output, [self.asset])
        with zipfile.ZipFile(self.output) as archive:
            self.assertEqual(archive.read(f"provenance/{self.pack}/metadata/generation.json"), metadata.read_bytes())
        self.assertTrue(verify_bundle(self.output)["verified"])

    def test_changed_generation_record_blocks_export_before_output_creation(self):
        metadata = self.add_generation_provenance()
        metadata.write_text("changed\n", encoding="utf-8")
        with self.assertRaisesRegex(BundleError, "Generation metadata SHA-256 mismatch"):
            export_bundle(self.root, self.output, [self.asset])
        self.assertFalse(self.output.exists())

    def test_generation_prompt_is_bound_to_source_record_beyond_file_hash(self):
        self.add_generation_provenance()
        export_bundle(self.root, self.output, [self.asset])
        def mutate(members, manifest):
            generation_path = f"provenance/{self.pack}/metadata/generation.json"
            self.change_json(members, generation_path, lambda obj: obj["assets"][0].update(prompt="A different prompt"))
            new_hash = sha(members[generation_path])
            self.change_json(members, f"provenance/{self.pack}/catalog.jsonl", lambda obj: obj.update(generation_metadata_sha256=new_hash))
            self.change_json(members, "catalog.json", lambda obj: obj["assets"][0].update(generation_metadata_sha256=new_hash))
        altered = self.rewrite_bundle(mutate)
        with self.assertRaisesRegex(BundleError, "Generation prompt differs"):
            verify_bundle(altered)

    def test_archive_tampering_is_detected(self):
        export_bundle(self.root, self.output, [self.asset])
        altered = self.root / "altered.zip"
        with zipfile.ZipFile(self.output) as original, zipfile.ZipFile(altered, "w") as out:
            for name in original.namelist():
                data = original.read(name)
                out.writestr(name, data[:-1] + b"!" if name == self.path else data)
        with self.assertRaisesRegex(BundleError, "SHA-256 mismatch"):
            verify_bundle(altered)

    def test_invalid_deflate_reports_a_clean_error_without_changing_files(self):
        export_bundle(self.root, self.output, [self.asset])
        original = self.output.read_bytes()
        # Exercise both the initial manifest read and a streamed member read.
        for name in ("manifest.json", "catalog.json"):
            with self.subTest(member=name):
                data = bytearray(original)
                with zipfile.ZipFile(self.output) as archive:
                    info = archive.getinfo(name)
                    self.assertEqual(info.compress_type, zipfile.ZIP_DEFLATED)
                    name_size, extra_size = struct.unpack_from("<HH", data, info.header_offset + 26)
                payload = info.header_offset + 30 + name_size + extra_size
                data[payload] = 0xff  # DEFLATE's reserved block type 3.
                altered = self.root / f"bad-{name}.zip"
                altered.write_bytes(data)
                before = {path.relative_to(self.root): path.read_bytes()
                          for path in self.root.rglob("*") if path.is_file()}
                with self.assertRaisesRegex(BundleError, "Invalid bundle archive"):
                    verify_bundle(altered)
                for options in ([], ["--json"]):
                    result = subprocess.run(
                        [sys.executable, str(ROOT / "tools/export_bundle.py"), "--verify", str(altered), *options],
                        capture_output=True, text=True,
                    )
                    self.assertEqual(result.returncode, 1)
                    self.assertEqual(result.stdout, "")
                    self.assertIn("ERROR: Invalid bundle archive", result.stderr)
                    self.assertNotIn("Traceback", result.stderr)
                after = {path.relative_to(self.root): path.read_bytes()
                         for path in self.root.rglob("*") if path.is_file()}
                self.assertEqual(before, after)

    def test_unlisted_members_and_duplicate_names_are_rejected(self):
        export_bundle(self.root, self.output, [self.asset])
        with zipfile.ZipFile(self.output, "a") as archive:
            archive.writestr("unexpected.txt", b"not in manifest")
        with self.assertRaisesRegex(BundleError, "missing from its manifest"):
            verify_bundle(self.output)

    def test_unknown_or_duplicate_selection_ids_are_not_silently_accepted(self):
        path = self.root / "selection.json"
        for value in ({"schema_version": True, "asset_ids": ["id"]},
                      {"schema_version": 1, "asset_ids": []},
                      {"schema_version": 1, "asset_ids": ["id", "id"]},
                      {"schema_version": 1, "asset_ids": [False]}, []):
            with self.subTest(value=value):
                path.write_text(json.dumps(value), encoding="utf-8")
                with self.assertRaises(BundleError):
                    read_selection(path)
        path.write_text(json.dumps({"schema_version": 1, "asset_ids": ["test_pack:sample"]}), encoding="utf-8")
        self.assertEqual(read_selection(path), ["test_pack:sample"])

    def test_empty_export_creates_no_output_directory(self):
        target = self.root / "new" / "empty.zip"
        with self.assertRaisesRegex(BundleError, "No assets"):
            export_bundle(self.root, target, [])
        self.assertFalse(target.parent.exists())

    def test_unsafe_archive_names_are_rejected(self):
        for name in ("../asset.png", "/asset.png", "C:/asset.png", "a\\b.png", "a//b.png", "a/./b", "con.txt", "trailing./x", "NUL", "a\n.txt"):
            with self.subTest(name=name):
                with self.assertRaises(BundleError):
                    checked_member(name)

    def test_provenance_symlink_escape_is_rejected(self):
        other = self.root / "outside"
        other.mkdir()
        external = other / "note.md"
        external.write_text("external note", encoding="utf-8")
        readme = self.root / self.pack / "README.md"
        readme.unlink()
        # Relative root placed below the external file creates a real escape.
        with tempfile.TemporaryDirectory() as separate:
            remote = Path(separate) / "external.md"
            remote.write_text("external", encoding="utf-8")
            try:
                readme.symlink_to(remote)
            except OSError:
                self.skipTest("Symbolic links unavailable")
            with self.assertRaisesRegex(BundleError, "escapes"):
                export_bundle(self.root, self.output, [self.asset])

    def test_concurrent_destination_is_not_clobbered(self):
        import os
        actual_link = os.link

        def race(source, destination):
            Path(destination).write_bytes(b"arrived while exporting")
            return actual_link(source, destination)

        with patch("export_bundle.os.link", side_effect=race):
            with self.assertRaisesRegex(BundleError, "appeared during export"):
                export_bundle(self.root, self.output, [self.asset])
        self.assertEqual(self.output.read_bytes(), b"arrived while exporting")


if __name__ == "__main__":
    unittest.main()
