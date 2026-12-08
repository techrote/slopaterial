"""Exercise gallery artifacts against small real RGB/RGBA source PNGs."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from PIL import Image

from tools.build_gallery import GalleryError, build_gallery, serialize_index
from tools.catalog import load_catalog, load_collections
from tools.export_palette import build_palette


class GalleryBuilderTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        (self.root / "gallery").mkdir()
        (self.root / "gallery/index.html").write_text("<!doctype html><title>Test</title>", encoding="utf-8")
        self.pack = self.root / "roughref/test_pack"
        self.pack.mkdir(parents=True)
        (self.root / "roughref/readme.md").write_text("# Rough reference stage\n", encoding="utf-8")
        (self.pack / "README.md").write_text("# Synthetic gallery fixture\n", encoding="utf-8")
        self.rows = []
        for name, mode, size in (("surface", "RGB", (400, 200)), ("ink", "RGBA", (24, 24))):
            source = self.pack / f"{name}.png"
            image = Image.new(mode, size, (52, 83, 62, 128) if mode == "RGBA" else (52, 83, 62))
            image.save(source)
            self.rows.append({
                "id": name, "path": source.name, "category": "test", "description": "A test source",
                "tags": ["test"], "dimensions": list(size), "mode": mode,
                "sha256": hashlib.sha256(source.read_bytes()).hexdigest(), "quality": "roughref; not accepted",
                "provenance": "Generated synthetic regression fixture, not a library material",
                "seam": {"edge_lr_mae": 0, "edge_tb_mae": 0, "edge_lr_relative_to_interior": 0, "edge_tb_relative_to_interior": 0},
            })
        self.write_catalog()

    def tearDown(self):
        self.directory.cleanup()

    def write_catalog(self):
        (self.pack / "catalog.jsonl").write_text("".join(json.dumps(row) + "\n" for row in self.rows), encoding="utf-8")

    def index(self):
        script = (self.root / "gallery/catalog.js").read_text(encoding="utf-8")
        return json.loads(script.split(" = ", 1)[1].removesuffix(";\n"))

    def add_collection(self, *, ink_only=False):
        self.rows[0]["base_rgb"] = [52, 83, 62]
        self.write_catalog()
        identifiers = ["test_pack:ink"] if ink_only else ["test_pack:ink", "test_pack:surface"]
        folder = self.root / "collections"
        folder.mkdir(exist_ok=True)
        document = {"schema_version": 1, "id": "test-palette", "title": "Café panel",
                    "description": "A source-bound test palette", "production_approved": False,
                    "asset_ids": identifiers,
                    "roles": [{"asset_id": identifier, "role": "Linework" if identifier.endswith(":ink") else "Body",
                               "usage": "A synthetic regression example"} for identifier in identifiers],
                    "notes": ["No production acceptance is implied."]}
        (folder / "test-palette.json").write_text(json.dumps(document, ensure_ascii=False) + "\n", encoding="utf-8")

    def test_build_preserves_source_bytes_alpha_and_aspect_ratio(self):
        originals = {row["path"]: (self.pack / row["path"]).read_bytes() for row in self.rows}
        report = build_gallery(self.root)
        self.assertEqual(report["assets"], 2)
        index = self.index()
        self.assertEqual(index["asset_count"], 2)
        by_id = {asset["source_id"]: asset for asset in index["assets"]}
        self.assertEqual(by_id["surface"]["preview_dimensions"], [320, 160])
        self.assertEqual(by_id["ink"]["preview_dimensions"], [24, 24])
        with Image.open(self.root / "gallery" / by_id["ink"]["preview"]) as image:
            self.assertEqual(image.mode, "RGBA")
            self.assertEqual(image.getpixel((0, 0)), (52, 83, 62, 128))
        for name, original in originals.items():
            self.assertEqual((self.pack / name).read_bytes(), original)
        before = (self.root / "gallery/catalog.js").read_bytes()
        build_gallery(self.root)
        self.assertEqual((self.root / "gallery/catalog.js").read_bytes(), before)
        self.assertTrue(build_gallery(self.root, check=True)["check"])

    def test_browser_bundle_provenance_is_bound_to_exact_source_bytes(self):
        build_gallery(self.root)
        entries = self.index()["bundle"]["provenance"]
        self.assertEqual({entry["path"] for entry in entries}, {
            "roughref/test_pack/catalog.jsonl", "roughref/test_pack/README.md", "roughref/readme.md"})
        for entry in entries:
            data = (self.root / entry["path"]).read_bytes()
            self.assertEqual(entry["bytes"], len(data))
            self.assertEqual(entry["sha256"], hashlib.sha256(data).hexdigest())
            self.assertEqual(entry["archive_path"], "provenance/" + entry["path"])
            self.assertEqual(entry["packs"], ["test_pack"])
        (self.pack / "README.md").write_text("# Updated notes\n", encoding="utf-8")
        with self.assertRaisesRegex(GalleryError, "stale"):
            build_gallery(self.root, check=True)

    def test_source_checksum_failure_is_detected_before_outputs_are_written(self):
        build_gallery(self.root)
        before = {path: path.read_bytes() for path in (self.root / "gallery").rglob("*") if path.is_file()}
        self.rows[1]["sha256"] = "f" * 64
        self.write_catalog()
        with self.assertRaisesRegex(GalleryError, "SHA-256 mismatch"):
            build_gallery(self.root)
        self.assertEqual(before, {path: path.read_bytes() for path in before})

    def test_source_mode_and_dimensions_are_checked(self):
        self.rows[0]["dimensions"] = [400, 400]
        self.write_catalog()
        with self.assertRaisesRegex(GalleryError, "metadata mismatch"):
            build_gallery(self.root)
        self.assertFalse((self.root / "gallery/catalog.js").exists())

    def test_stale_catalog_and_modified_thumbnail_fail_check(self):
        build_gallery(self.root)
        catalog = self.root / "gallery/catalog.js"
        catalog.write_bytes(catalog.read_bytes() + b"// changed\n")
        with self.assertRaisesRegex(GalleryError, "stale"):
            build_gallery(self.root, check=True)
        build_gallery(self.root)
        preview = self.root / "gallery" / self.index()["assets"][0]["preview"]
        with Image.open(preview) as image:
            changed = image.copy()
        changed.putpixel((0, 0), (255, 0, 0, 255) if changed.mode == "RGBA" else (255, 0, 0))
        changed.save(preview)
        with self.assertRaisesRegex(GalleryError, "pixels do not match"):
            build_gallery(self.root, check=True)

    def test_check_does_not_write_missing_artifacts(self):
        with self.assertRaisesRegex(GalleryError, "stale or missing"):
            build_gallery(self.root, check=True)
        self.assertFalse((self.root / "gallery/previews").exists())
        self.assertFalse((self.root / "gallery/catalog.js").exists())

    def test_symlink_output_and_preview_directory_are_refused(self):
        target = self.root / "outside.js"
        target.write_text("keep me", encoding="utf-8")
        link = self.root / "gallery/catalog.js"
        try:
            link.symlink_to(target)
        except (OSError, NotImplementedError):
            self.skipTest("host does not permit symlinks")
        with self.assertRaisesRegex(GalleryError, "symlink"):
            build_gallery(self.root)
        self.assertEqual(target.read_text(), "keep me")
        link.unlink()
        (self.root / "outside").mkdir()
        (self.root / "gallery/previews").symlink_to(self.root / "outside", target_is_directory=True)
        with self.assertRaisesRegex(GalleryError, "symlink"):
            build_gallery(self.root)
        self.assertFalse(any((self.root / "outside").iterdir()))

    def test_data_script_escapes_script_delimiters_and_unicode_separators(self):
        data = serialize_index({"title": "</script>&\u2028\u2029"}).decode("utf-8")
        self.assertNotIn("</script>", data)
        self.assertNotIn("\u2028", data)
        self.assertIn("\\u003c/script\\u003e", data)
        self.assertIn("\\u2028", data)

    def test_curated_gpl_download_matches_the_cli_renderer_and_retains_roles(self):
        self.add_collection()
        originals = {row["path"]: (self.pack / row["path"]).read_bytes() for row in self.rows}
        report = build_gallery(self.root)
        collection = self.index()["collections"][0]
        download = collection["gpl"]
        data = (self.root / "gallery" / download["path"]).read_bytes()
        assets = {asset["id"]: asset for asset in load_catalog(self.root)}
        source = load_collections(self.root)[0]
        expected, _ = build_palette([assets[identifier] for identifier in source["asset_ids"]],
                                    name=source["title"],
                                    roles={role["asset_id"]: role["role"] for role in source["roles"]},
                                    selection_metadata={"selection_sha256": source["sha256"]})
        self.assertEqual(data, expected)
        self.assertEqual(download["text"].encode("utf-8"), data)
        self.assertEqual(download["sha256"], hashlib.sha256(data).hexdigest())
        self.assertEqual(download["bytes"], len(data))
        self.assertEqual((download["swatch_count"], download["skipped_count"]), (1, 1))
        self.assertEqual((report["palettes"], report["palette_swatches"]), (1, 1))
        self.assertIn("Name: Café panel", data.decode("utf-8"))
        self.assertIn("Body —", data.decode("utf-8"))
        self.assertNotIn(b"\r", data)
        self.assertTrue(build_gallery(self.root, check=True)["check"])
        for name, original in originals.items():
            self.assertEqual((self.pack / name).read_bytes(), original)

    def test_changed_or_missing_gpl_download_fails_without_writing(self):
        self.add_collection()
        build_gallery(self.root)
        path = self.root / "gallery" / self.index()["collections"][0]["gpl"]["path"]
        path.write_bytes(b"changed palette\n")
        with self.assertRaisesRegex(GalleryError, "palette is stale or changed"):
            build_gallery(self.root, check=True)
        self.assertEqual(path.read_bytes(), b"changed palette\n")
        path.unlink()
        with self.assertRaisesRegex(GalleryError, "missing or unsafe GIMP palette"):
            build_gallery(self.root, check=True)
        self.assertFalse(path.exists())

    def test_ink_only_collection_does_not_invent_a_gpl_colour(self):
        self.add_collection(ink_only=True)
        report = build_gallery(self.root)
        self.assertIsNone(self.index()["collections"][0]["gpl"])
        self.assertEqual((report["palettes"], report["palette_swatches"], report["palette_bytes"]), (0, 0, 0))
        self.assertFalse((self.root / "gallery/palettes").exists())
        self.assertTrue(build_gallery(self.root, check=True)["check"])

    def test_gpl_directory_symlink_is_rejected_before_writing(self):
        self.add_collection()
        target = self.root / "outside"
        target.mkdir()
        try:
            (self.root / "gallery/palettes").symlink_to(target, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("host does not permit symlinks")
        with self.assertRaisesRegex(GalleryError, "symlink"):
            build_gallery(self.root)
        self.assertFalse((self.root / "gallery/catalog.js").exists())
        self.assertFalse(any(target.iterdir()))


if __name__ == "__main__":
    unittest.main()
