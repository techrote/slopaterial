"""OpenRaster interoperability, retained pixels, tamper detection and safe writes."""
import hashlib
import io
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
import zipfile

from PIL import Image, PngImagePlugin

from tools.catalog import load_catalog
from tools.export_ora import (CATALOG, GROUP_NAME, MANIFEST, RECIPE, OraError,
                              export_ora, output_path, verify_ora)

ROOT = Path(__file__).resolve().parents[1]


def sha(data):
    return hashlib.sha256(data).hexdigest()


class OpenRasterTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.directory = Path(self.temporary.name)
        self.root = self.directory / "library"
        self.pack = self.root / "roughref/fixture_pack"
        self.pack.mkdir(parents=True)
        (self.root / "roughref/readme.md").write_text("# Rough reference\n", encoding="utf-8")
        (self.pack / "README.md").write_text("# Synthetic OpenRaster fixture\n", encoding="utf-8")
        rows = []
        for name, mode, size in (("surface", "RGB", (3, 2)), ("ink", "RGBA", (2, 2))):
            image = Image.new(mode, size, (30, 50, 70) if mode == "RGB" else (5, 9, 13, 0))
            if mode == "RGBA":
                image.putdata([(5, 9, 13, value) for value in (0, 64, 188, 255)])
            metadata = PngImagePlugin.PngInfo()
            metadata.add_text("FixtureNote", "Original container bytes must survive")
            source = self.pack / f"{name}.png"
            image.save(source, pnginfo=metadata)
            rows.append({"id": name, "path": source.name, "category": "fixture", "description": "Synthetic test source",
                         "tags": ["fixture"], "dimensions": list(size), "mode": mode, "sha256": sha(source.read_bytes()),
                         "quality": "roughref; synthetic test, not accepted", "provenance": "Generated regression fixture",
                         "seam": {"edge_lr_mae": 0, "edge_tb_mae": 0,
                                  "edge_lr_relative_to_interior": 0, "edge_tb_relative_to_interior": 0}})
        (self.pack / "catalog.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
        self.assets = load_catalog(self.root)
        self.by_id = {asset["id"]: asset for asset in self.assets}
        self.recipe = {"schema_version": 1, "title": "A small café study",
                       "asset_ids": ["fixture_pack:surface", "fixture_pack:ink"],
                       "preview": {"schema_version": 1, "primary_id": "fixture_pack:surface", "companion_id": "fixture_pack:ink",
                                   "stored_sha256": {asset["id"]: asset["sha256"] for asset in self.assets},
                                   "repeats": 2, "scale_percent": 100, "fit_to_viewport": True,
                                   "background": "paper", "ink_opacity_percent": 42, "seam_guides": True,
                                   "ink_scale_percent": 100, "ink_color": "#b04a2f"}}
        self.recipe_path = self.directory / "recipe.json"
        self.write_recipe()
        self.output = self.directory / "drawing.ora"
        self.originals = {asset["id"]: (self.root / asset["path"]).read_bytes() for asset in self.assets}

    def tearDown(self):
        self.temporary.cleanup()

    def write_recipe(self):
        # Exact CRLF bytes and Unicode are part of the receipt, not reformatted.
        self.raw_recipe = (json.dumps(self.recipe, ensure_ascii=False, indent=2).replace("\n", "\r\n") + "\r\n").encode()
        self.recipe_path.write_bytes(self.raw_recipe)

    def export(self):
        return export_ora(self.root, self.recipe_path, self.output)

    def rewrite(self, change, name="altered.ora"):
        with zipfile.ZipFile(self.output) as archive:
            infos = archive.infolist()
            members = {info.filename: archive.read(info.filename) for info in infos}
        manifest = json.loads(members[MANIFEST])
        change(members, manifest)
        members[MANIFEST] = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode()
        result = self.directory / name
        with zipfile.ZipFile(result, "w") as archive:
            for info in infos:
                if info.filename in members:
                    archive.writestr(info, members.pop(info.filename))
            for path, data in members.items():
                archive.writestr(path, data)
        return result

    @staticmethod
    def update_receipt(members, manifest, name, data):
        members[name] = data
        row = next(row for row in manifest["members"] if row["path"] == name)
        row.update(bytes=len(data), sha256=sha(data))

    def test_baseline_layout_editable_opacity_and_exact_original_containers(self):
        report = self.export()
        self.assertEqual(report["canvas"], [6, 4])
        self.assertEqual(report["visible_layer_count"], 3)
        self.assertEqual(report["original_tile_count"], 2)
        self.assertEqual(report["recipe_sha256"], sha(self.raw_recipe))
        with self.output.open("rb") as stream:
            header = stream.read(30)
            self.assertEqual(header[:4], b"PK\x03\x04")
            self.assertEqual(struct.unpack_from("<H", header, 8)[0], 0)
            name_length, extra_length = struct.unpack_from("<HH", header, 26)
            self.assertEqual(stream.read(name_length), b"mimetype")
            stream.read(extra_length)
            self.assertEqual(stream.read(16), b"image/openraster")
        with zipfile.ZipFile(self.output) as archive:
            self.assertEqual(archive.namelist()[0], "mimetype")
            self.assertEqual(archive.read(RECIPE), self.raw_recipe)
            xml = ET.fromstring(archive.read("stack.xml"))
            self.assertEqual(xml.attrib, {"version": "0.0.6", "w": "6", "h": "4"})
            stack = xml.find("stack")
            self.assertEqual(stack.attrib, {})
            self.assertEqual([item.tag for item in stack], ["layer", "layer", "layer", "stack"])
            self.assertEqual([item.get("src") for item in stack[:3]], ["data/ink.png", "data/material.png", "data/backdrop.png"])
            self.assertEqual(stack[0].get("opacity"), "0.42")
            self.assertEqual(stack[-1].get("name"), GROUP_NAME)
            self.assertEqual(stack[-1].get("visibility"), "hidden")
            self.assertEqual(stack[-1].get("isolation"), "isolate")
            for index, identifier in enumerate(self.recipe["asset_ids"]):
                self.assertEqual(archive.read(f"data/original-{index}.png"), self.originals[identifier])
            with Image.open(io.BytesIO(archive.read("data/ink.png"))) as image:
                self.assertEqual([image.getpixel((x, y)) for y in range(2) for x in range(2)],
                                 [(176, 74, 47, alpha) for alpha in (0, 64, 188, 255)])
            with Image.open(io.BytesIO(archive.read("mergedimage.png"))) as image:
                for y in range(4):
                    for x in range(6):
                        alpha = ((0, 64, 188, 255)[(y % 2) * 2 + x % 2] * 42 + 50) // 100
                        expected = tuple((top * alpha + bottom * (255 - alpha) + 127) // 255
                                         for top, bottom in zip((176, 74, 47), (30, 50, 70))) + (255,)
                        self.assertEqual(image.getpixel((x, y)), expected)
            self.assertEqual(archive.read("mergedimage.png"), archive.read("Thumbnails/thumbnail.png"))
        self.assertTrue(verify_ora(self.output)["verified"])
        for asset in self.assets:
            self.assertEqual((self.root / asset["path"]).read_bytes(), self.originals[asset["id"]])

    def test_same_inputs_are_deterministic_and_verification_needs_no_source_checkout(self):
        self.export()
        second = self.directory / "second.ora"
        export_ora(self.root, self.recipe_path, second)
        self.assertEqual(self.output.read_bytes(), second.read_bytes())
        for asset in self.assets:
            (self.root / asset["path"]).unlink()
        self.recipe_path.unlink()
        self.assertTrue(verify_ora(second)["verified"])

    def test_ink_primary_and_single_source_keep_canvas_and_original_inventory(self):
        self.recipe["preview"].update(primary_id="fixture_pack:ink", companion_id="fixture_pack:surface",
                                      scale_percent=50, ink_scale_percent=150, background="checker")
        self.write_recipe()
        self.assertEqual(self.export()["canvas"], [4, 4])
        self.output.unlink()
        self.recipe["asset_ids"] = ["fixture_pack:ink"]
        self.recipe["preview"]["companion_id"] = None
        del self.recipe["preview"]["stored_sha256"]["fixture_pack:surface"]
        self.write_recipe()
        report = self.export()
        self.assertEqual(report["visible_layer_count"], 2)
        self.assertEqual(report["original_tile_count"], 1)

    def test_actual_pixels_are_checked_after_a_forged_layer_receipt(self):
        self.export()

        def change(members, manifest):
            image = Image.new("RGBA", (6, 4), (250, 0, 0, 255))
            buffer = io.BytesIO(); image.save(buffer, format="PNG")
            self.update_receipt(members, manifest, "data/material.png", buffer.getvalue())
            next(row for row in manifest["layers"] if row["role"] == "material")["rgba_sha256"] = sha(image.tobytes())

        changed = self.rewrite(change)
        with self.assertRaisesRegex(OraError, "pixels differ from the retained source"):
            verify_ora(changed)

    def test_stack_order_opacity_visibility_and_merged_preview_are_not_trusted(self):
        self.export()
        for field, value in (("opacity", "0.43"), ("x", "1"), ("visibility", "hidden")):
            def change(members, manifest, field=field, value=value):
                root = ET.fromstring(members["stack.xml"])
                root.find("stack/layer").set(field, value)
                self.update_receipt(members, manifest, "stack.xml", ET.tostring(root))
            with self.subTest(field=field), self.assertRaisesRegex(OraError, "layer order, opacity"):
                verify_ora(self.rewrite(change))

        def reveal(members, manifest):
            root = ET.fromstring(members["stack.xml"])
            root.find("stack/stack").set("visibility", "visible")
            self.update_receipt(members, manifest, "stack.xml", ET.tostring(root))
        with self.assertRaisesRegex(OraError, "hidden-group semantics"):
            verify_ora(self.rewrite(reveal))

        def flatten(members, manifest):
            self.update_receipt(members, manifest, "mergedimage.png", members["data/material.png"])
        with self.assertRaisesRegex(OraError, "merged image differs"):
            verify_ora(self.rewrite(flatten))

    def test_xml_entities_path_traversal_duplicates_and_unlisted_members_fail(self):
        self.export()

        def entity(members, manifest):
            data = b'<!DOCTYPE image [<!ENTITY x "unexpected">]>' + members["stack.xml"].split(b"?>", 1)[1]
            self.update_receipt(members, manifest, "stack.xml", data)
        with self.assertRaisesRegex(OraError, "document types or entities"):
            verify_ora(self.rewrite(entity))
        for name in ("../outside.txt", "data/INK.png", "unlisted.txt"):
            def extra(members, manifest, name=name):
                members[name] = b"unexpected"
            with self.subTest(name=name), self.assertRaises(ValueError):
                verify_ora(self.rewrite(extra))

    def test_mimetype_is_physically_first_and_uncompressed(self):
        self.export()
        prefixed = self.directory / "prefixed.ora"
        prefixed.write_bytes(b"unexpected prefix" + self.output.read_bytes())
        # ZIP readers accept this prefix and adjust local-header offsets. The
        # OpenRaster profile still requires its MIME entry at the beginning.
        with zipfile.ZipFile(prefixed) as archive:
            self.assertEqual(archive.namelist()[0], "mimetype")
        with self.assertRaisesRegex(OraError, "First member"):
            verify_ora(prefixed)
        compressed = self.directory / "compressed-mime.ora"
        with zipfile.ZipFile(self.output) as source, zipfile.ZipFile(compressed, "w") as target:
            for info in source.infolist():
                data = source.read(info.filename)
                if info.filename == "mimetype":
                    info.compress_type = zipfile.ZIP_DEFLATED
                target.writestr(info, data)
        with self.assertRaisesRegex(OraError, "First member"):
            verify_ora(compressed)

    def test_broken_deflate_stream_reports_a_controlled_verification_error(self):
        self.export()
        with zipfile.ZipFile(self.output) as archive:
            info = archive.getinfo("stack.xml")
            self.assertEqual(info.compress_type, zipfile.ZIP_DEFLATED)
            offset = info.header_offset
        data = bytearray(self.output.read_bytes())
        name_length, extra_length = struct.unpack_from("<HH", data, offset + 26)
        payload = offset + 30 + name_length + extra_length
        data[payload] = 0xff  # Reserved DEFLATE block type, before any XML parse.
        broken = self.directory / "broken-deflate.ora"
        broken.write_bytes(data)
        with self.assertRaisesRegex(OraError, "Invalid Slopaterial OpenRaster archive"):
            verify_ora(broken)

    def test_source_and_recipe_hash_binding_survive_consistent_receipt_edits(self):
        self.export()

        def recipe_change(members, manifest):
            value = json.loads(members[RECIPE])
            value["preview"]["stored_sha256"]["fixture_pack:surface"] = "0" * 64
            data = json.dumps(value).encode()
            self.update_receipt(members, manifest, RECIPE, data)
            manifest["recipe_sha256"] = sha(data)
        with self.assertRaisesRegex(ValueError, "stored PNG identity"):
            verify_ora(self.rewrite(recipe_change))

        def source_change(members, manifest):
            data = members["data/original-0.png"] + b"changed original container"
            self.update_receipt(members, manifest, "data/original-0.png", data)
        with self.assertRaisesRegex(OraError, "original PNG differs from source provenance"):
            verify_ora(self.rewrite(source_change))

    def test_failed_export_and_no_clobber_leave_owner_output_intact(self):
        self.output.write_bytes(b"owner drawing")
        with self.assertRaisesRegex(OraError, "already exists"):
            self.export()
        source = self.root / self.by_id["fixture_pack:surface"]["path"]
        source.write_bytes(source.read_bytes() + b"changed")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            export_ora(self.root, self.recipe_path, self.output, replace=True)
        self.assertEqual(self.output.read_bytes(), b"owner drawing")
        source.write_bytes(self.originals["fixture_pack:surface"])
        export_ora(self.root, self.recipe_path, self.output, replace=True)
        self.assertTrue(verify_ora(self.output)["verified"])
        self.assertEqual(list(self.directory.glob(".slopaterial-ora-*")), [])

    def test_source_folders_case_collisions_reserved_names_and_symlinks_fail(self):
        for path in (self.root / "roughref/drawing.ora", self.directory / "CON.ora", self.directory / "CON .ora",
                     self.directory / "drawing.ora.", self.directory / "bad\\name.ora"):
            with self.subTest(path=path), self.assertRaises(OraError):
                output_path(self.root, path)
        (self.directory / "DRAWING.ora").write_bytes(b"owner")
        with self.assertRaisesRegex(OraError, "case-insensitive"):
            output_path(self.root, self.output)
        target = self.directory / "owner.txt"; target.write_bytes(b"owner")
        link = self.directory / "linked.ora"
        try:
            link.symlink_to(target)
        except OSError as exc:
            self.skipTest(f"Symbolic links unavailable: {exc}")
        with self.assertRaisesRegex(OraError, "symbolic link"):
            output_path(self.root, link, replace=True)
        self.assertEqual(target.read_bytes(), b"owner")

    def test_output_created_during_verification_is_preserved(self):
        actual_verify = verify_ora

        def create_owner(path):
            result = actual_verify(path)
            self.output.write_bytes(b"owner appeared")
            return result

        with patch("tools.export_ora.verify_ora", side_effect=create_owner):
            with self.assertRaisesRegex(OraError, "already exists"):
                self.export()
        self.assertEqual(self.output.read_bytes(), b"owner appeared")
        self.assertEqual(list(self.directory.glob(".slopaterial-ora-*")), [])

    def test_cli_export_and_standalone_verification_are_machine_readable(self):
        command = [sys.executable, str(ROOT / "tools/export_ora.py"), "--root", str(self.root),
                   "--recipe", str(self.recipe_path), "--output", str(self.output), "--json"]
        completed = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(completed.returncode, 0, completed.stderr + completed.stdout)
        self.assertEqual(json.loads(completed.stdout)["status"], "pass")
        completed = subprocess.run([sys.executable, str(ROOT / "tools/export_ora.py"), "--verify", str(self.output), "--json"],
                                   capture_output=True, text=True)
        self.assertEqual(completed.returncode, 0, completed.stderr + completed.stdout)
        self.assertTrue(json.loads(completed.stdout)["verified"])


if __name__ == "__main__":
    unittest.main()
