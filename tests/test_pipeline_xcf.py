"""Editable recipe geometry, alpha handling, reopen gates, and publication."""
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from export_xcf import (GROUP_NAME, XcfError, backdrop, export_xcf, output_path, prepare_resources,
                        publish_xcf, read_recipe, render_plan, repeat_tile, tint_ink, validate_reopened_xcf)
from drawing import DrawingError, prepare_resources as prepare_drawing


def assets():
    return [{"id": "fixture:material", "title": "Material", "mode": "RGB", "dimensions": [30, 10], "sha256": "1" * 64},
            {"id": "fixture:ink", "title": "Ink", "mode": "RGBA", "dimensions": [20, 20], "sha256": "2" * 64}]


def preview(items, **changes):
    value = {"schema_version": 1, "primary_id": items[0]["id"], "companion_id": items[1]["id"],
             "stored_sha256": {item["id"]: item["sha256"] for item in items}, "repeats": 3,
             "scale_percent": 15, "fit_to_viewport": False, "background": "paper",
             "ink_opacity_percent": 42, "seam_guides": True, "ink_scale_percent": 150, "ink_color": "#4a675d"}
    value.update(changes)
    return value


def observed_fixture(request):
    def record(wanted):
        return {**{field: wanted[field] for field in ("name", "width", "height", "rgba_bytes", "rgba_sha256")},
                "group": False, "visible": True, "opacity": float(wanted["opacity"]), "offsets": [0, 0],
                "mode": "normal", "blend_space": "auto", "composite_space": "rgb-non-linear"}
    return {"schema_version": 1, "status": "pass", "gimp_version": "3.0.4", "canvas": request["canvas"],
            "precision": "u8-non-linear", "guides": request["guides"],
            "layers": [record(item) for item in reversed(request["layers"])] +
                      [{"name": GROUP_NAME, "group": True, "visible": False,
                        "children": [record(item) for item in request["originals"]]}],
            "parasites": [{field: item[field] for field in ("name", "bytes", "sha256", "persistent")}
                          for item in request["parasites"]]}


class XcfGeometryTests(unittest.TestCase):
    def test_independent_tiles_keep_native_ratios_and_positive_half_up_rounding(self):
        items = assets()
        plan = render_plan(preview(items), items)
        self.assertEqual(plan["material"]["tile"], [5, 2])
        self.assertEqual(plan["ink"]["tile"], [5, 5])
        self.assertEqual(plan["canvas"], [15, 6])
        self.assertEqual(plan["guides"], {"horizontal": [2, 4], "vertical": [5, 10]})

    def test_primary_ink_controls_canvas_and_fit_does_not_change_saved_geometry(self):
        items = assets()
        settings = preview(items, primary_id=items[1]["id"], companion_id=items[0]["id"])
        manual = render_plan(settings, items)
        fitted = render_plan({**settings, "fit_to_viewport": True}, items)
        self.assertEqual(manual["canvas"], [15, 15])
        self.assertEqual(fitted["canvas"], manual["canvas"])
        self.assertFalse(fitted["fit_applied"])
        self.assertTrue(fitted["fit_to_viewport"])

    def test_single_layers_default_ink_scale_and_canvas_bound(self):
        items = assets()
        for primary in items:
            settings = preview(items, primary_id=primary["id"], companion_id=None,
                               stored_sha256={primary["id"]: primary["sha256"]})
            del settings["ink_scale_percent"]
            del settings["ink_color"]
            plan = render_plan(settings, items)
            self.assertEqual(plan["ink_scale_percent"], 100)
            self.assertIsNone(plan["material"] if primary["mode"] == "RGBA" else plan["ink"])
        items[1]["dimensions"] = [1024, 1024]
        huge = preview(items, primary_id=items[1]["id"], companion_id=items[0]["id"], scale_percent=150, ink_scale_percent=400)
        with self.assertRaisesRegex(XcfError, "exceeds.*lower"):
            render_plan(huge, items)

    def test_tint_preserves_alpha_and_does_not_modify_original_pixels(self):
        pixels = bytes((18, 22, 24, 0, 18, 22, 24, 64, 8, 9, 10, 188, 1, 2, 3, 255))
        original = Image.frombytes("RGBA", (2, 2), pixels)
        tinted = tint_ink(original, "#b04a2f")
        self.assertEqual(original.tobytes(), pixels)
        self.assertEqual(tinted.getchannel("A").tobytes(), bytes((0, 64, 188, 255)))
        self.assertEqual(tinted.convert("RGB").tobytes(), bytes((176, 74, 47)) * 4)
        self.assertEqual(tint_ink(original, None).tobytes(), pixels)

    def test_repeats_crop_at_canvas_edge_without_applying_alpha_twice(self):
        values = [(18, 22, 24, 188), (1, 2, 3, 0), (9, 8, 7, 64), (255, 254, 253, 255)]
        tile = Image.new("RGBA", (2, 2)); tile.putdata(values)
        rendered = repeat_tile(tile, (3, 5))
        for y in range(5):
            for x in range(3):
                self.assertEqual(rendered.getpixel((x, y)), values[(y % 2) * 2 + x % 2])

    def test_checker_colours_period_and_phase_match_gallery(self):
        image = backdrop((23, 19), "checker")
        light, dark = (242, 242, 236, 255), (217, 221, 211, 255)
        for position, colour in (((0, 0), light), ((5, 5), light), ((15, 5), dark), ((5, 15), dark),
                                 ((15, 15), light), ((20, 0), light)):
            self.assertEqual(image.getpixel(position), colour)
        self.assertEqual(backdrop((1, 1), "paper").getpixel((0, 0)), (238, 232, 218, 255))


class XcfResourceTests(unittest.TestCase):
    def fixture(self, directory):
        root, work = directory / "repository", directory / "work"
        root.mkdir(); work.mkdir()
        items = []
        for index, mode in enumerate(("RGB", "RGBA")):
            path = root / f"source-{index}.png"
            colour = (30, 50, 70) if mode == "RGB" else (18, 22, 24, 188)
            Image.new(mode, (2, 2), colour).save(path)
            sha = hashlib.sha256(path.read_bytes()).hexdigest()
            items.append({"id": f"fixture:source{index}", "title": f"Source {index}", "path": path.name,
                          "mode": mode, "dimensions": [2, 2], "sha256": sha, "source_sha256": sha,
                          "stage": "roughref", "quality": "reference only"})
        settings = preview(items, scale_percent=100, ink_scale_percent=100)
        recipe = {"schema_version": 1, "asset_ids": [item["id"] for item in items], "preview": settings}
        raw = (json.dumps(recipe, indent=2).replace("\n", "\r\n") + "\r\n").encode()
        request, metadata = prepare_resources(root, work, raw, recipe, items, render_plan(settings, items), "3.0.4")
        return root, work, items, raw, request, metadata

    def test_originals_and_exact_recipe_bytes_survive_preparation(self):
        with tempfile.TemporaryDirectory() as temporary:
            root, _, items, raw, request, metadata = self.fixture(Path(temporary))
            for item, original in zip(items, request["originals"]):
                self.assertEqual(hashlib.sha256((root / item["path"]).read_bytes()).hexdigest(), item["sha256"])
                with Image.open(original["path"]) as image:
                    self.assertEqual(list(image.size), item["dimensions"])
                    expected = (30, 50, 70, 255) if item["mode"] == "RGB" else (18, 22, 24, 188)
                    self.assertEqual(image.getpixel((0, 0)), expected)
            self.assertEqual(Path(request["parasites"][0]["path"]).read_bytes(), raw)
            self.assertEqual(metadata["recipe_sha256"], hashlib.sha256(raw).hexdigest())
            self.assertEqual(request["layers"][-1]["opacity"], 42)

    def test_changed_source_cannot_reach_native_import(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            root, _, items, raw, _, _ = self.fixture(directory)
            source = root / items[0]["path"]
            source.write_bytes(source.read_bytes() + b"altered")
            work = directory / "changed"; work.mkdir()
            settings = preview(items)
            recipe = {"schema_version": 1, "asset_ids": [item["id"] for item in items], "preview": settings}
            with self.assertRaisesRegex(XcfError, "SHA-256 differs"):
                prepare_resources(root, work, raw, recipe, items, render_plan(settings, items), "3.0.4")
            self.assertEqual(list(work.iterdir()), [])

    def test_shared_renderer_is_format_neutral_and_cannot_replace_source_bindings(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            root, _, items, raw, _, _ = self.fixture(directory)
            recipe = json.loads(raw)
            plan = render_plan(recipe["preview"], items)
            work = directory / "neutral"; work.mkdir()
            prepared = prepare_drawing(root, work, raw, recipe, items, plan)
            self.assertEqual(set(prepared), {"canvas", "layers", "originals", "guides", "metadata"})
            self.assertEqual([layer["role"] for layer in prepared["layers"]], ["backdrop", "material", "ink"])
            self.assertEqual([source["asset_id"] for source in prepared["originals"]], recipe["asset_ids"])
            self.assertEqual(prepared["metadata"]["render"], plan)
            self.assertNotIn("gimp_version", prepared["metadata"])
            self.assertNotIn("parasites", prepared)
            with self.assertRaisesRegex(DrawingError, "bindings"):
                prepare_drawing(root, work, raw, recipe, items, plan, producer={"sources": "overridden"})

    def test_native_reopen_must_preserve_layers_sources_metadata_and_properties(self):
        with tempfile.TemporaryDirectory() as temporary:
            _, _, _, _, request, _ = self.fixture(Path(temporary))
            observed = observed_fixture(request)
            observed["layers"][0]["opacity"] += 0.0000005
            validate_reopened_xcf(request, observed, "3.0.4")
            changes = [lambda x: x.update(status="fail"), lambda x: x.update(canvas=[1, 1]),
                       lambda x: x.update(gimp_version="3.2.0"), lambda x: x["layers"][0].update(opacity=43),
                       lambda x: x["layers"][0].update(composite_space="rgb-linear"),
                       lambda x: x["layers"][-1].update(visible=True),
                       lambda x: x["layers"][-1]["children"][0].update(rgba_sha256="0" * 64),
                       lambda x: x["parasites"][0].update(sha256="0" * 64), lambda x: x["parasites"].pop(),
                       lambda x: x.update(guides={"horizontal": [], "vertical": []})]
            for change in changes:
                altered = deepcopy(observed); change(altered)
                with self.subTest(change=change), self.assertRaises(XcfError):
                    validate_reopened_xcf(request, altered, "3.0.4")

    def test_plain_selection_is_rejected_with_useful_message(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "selection.json"
            path.write_text('{"schema_version":1,"asset_ids":["fixture:material"]}')
            with self.assertRaisesRegex(XcfError, "saved preview recipe"):
                read_recipe(Path(temporary), path)


class XcfPublicationTests(unittest.TestCase):
    def test_source_directories_aliases_symlinks_and_existing_files_are_preserved(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for stage in ("roughref", "mediumqual", "heavilyrefined"):
                with self.assertRaisesRegex(XcfError, "source maturity"):
                    output_path(root, root / stage / "drawing.xcf")
            existing = root / "Drawing.xcf"; existing.write_bytes(b"owner file")
            with self.assertRaisesRegex(XcfError, "already exists"):
                output_path(root, existing)
            with self.assertRaisesRegex(XcfError, "case-insensitive"):
                output_path(root, root / "drawing.xcf", replace=True)
            self.assertEqual(existing.read_bytes(), b"owner file")
            link = root / "linked.xcf"
            try:
                link.symlink_to(existing)
            except (OSError, NotImplementedError):
                return
            with self.assertRaisesRegex(XcfError, "symbolic"):
                output_path(root, link, replace=True)
            self.assertTrue(link.is_symlink())
            self.assertEqual(existing.read_bytes(), b"owner file")

    def test_atomic_publication_rejects_racing_outputs_and_preserves_failed_replacements(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, output = root / "staged.bin", root / "drawing.xcf"
            source.write_bytes(b"complete verified XCF")
            real_link = os.link
            def race(original, target):
                Path(target).write_bytes(b"racing owner file")
                return real_link(original, target)
            with patch("export_xcf.os.link", side_effect=race), self.assertRaisesRegex(XcfError, "appeared"):
                publish_xcf(root, source, output, replace=False)
            self.assertEqual(output.read_bytes(), b"racing owner file")
            with patch("export_xcf.os.replace", side_effect=OSError("disk failure")), self.assertRaises(OSError):
                publish_xcf(root, source, output, replace=True)
            self.assertEqual(output.read_bytes(), b"racing owner file")
            digest = publish_xcf(root, source, output, replace=True)
            self.assertEqual(output.read_bytes(), source.read_bytes())
            self.assertEqual(digest, hashlib.sha256(source.read_bytes()).hexdigest())
            self.assertEqual(sorted(path.name for path in root.iterdir()), ["drawing.xcf", "staged.bin"])

    def test_output_cannot_replace_the_recipe_even_with_replace(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary); recipe = root / "recipe.xcf"
            recipe.write_bytes(b"input recipe")
            with patch("export_xcf.find_gimp") as engine, self.assertRaisesRegex(XcfError, "input recipe"):
                export_xcf(root, recipe, recipe, replace=True)
            engine.assert_not_called()
            self.assertEqual(recipe.read_bytes(), b"input recipe")


if __name__ == "__main__":
    unittest.main()
