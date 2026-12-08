"""GPL interoperability fixtures, selection order, and source/output safety."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from catalog import load_catalog, load_collections
from export_palette import PaletteError, build_palette, export_palette, select_palette


def read_gpl_independently(data):
    """Minimal test reader following the published GIMP v2 text grammar."""
    text = data.decode("utf-8")
    lines = text.split("\n")
    if lines[0] != "GIMP Palette" or not lines[1].startswith("Name: "):
        raise ValueError("Invalid GPL header")
    columns = int(lines[2].removeprefix("Columns: "))
    if not 0 <= columns <= 255:
        raise ValueError("Invalid column count")
    colours = []
    for line in lines[3:]:
        if not line or line.startswith("#"):
            continue
        match = re.fullmatch(r"\s*(\d+)\s+(\d+)\s+(\d+)(?:\s+(.*))?", line)
        if not match:
            raise ValueError("Invalid colour row")
        rgb = tuple(int(match.group(index)) for index in (1, 2, 3))
        if not all(0 <= channel <= 255 for channel in rgb):
            raise ValueError("Invalid colour component")
        colours.append((rgb, (match.group(4) or "").strip()))
    return {"name": lines[1][6:], "columns": columns, "colours": colours}


class PaletteExportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.assets, cls.metadata = select_palette(ROOT, collection="warm-workstation")

    def test_utf8_lf_roundtrip_preserves_curated_order_roles_and_rgb(self):
        data, report = build_palette(self.assets, name="Étude — warm workstation", columns=5, roles=self.metadata["roles"], selection_metadata=self.metadata)
        parsed = read_gpl_independently(data)
        expected = [asset for asset in self.assets if asset["base_rgb"] is not None]
        self.assertEqual(parsed["name"], "Étude — warm workstation")
        self.assertEqual(parsed["columns"], 5)
        self.assertEqual([rgb for rgb, _ in parsed["colours"]], [tuple(asset["base_rgb"]) for asset in expected])
        self.assertEqual([swatch["id"] for swatch in report["swatches"]], [asset["id"] for asset in expected])
        self.assertIn("Main shell", parsed["colours"][0][1])
        self.assertIn("approximate base", parsed["colours"][0][1])
        self.assertIn("authored base", parsed["colours"][1][1])
        self.assertEqual(report["skipped_count"], 1)
        self.assertEqual(report["skipped"][0]["id"], "material_texture_pack_02:01_Sparse_Microdot")
        self.assertNotIn(b"\r", data)
        self.assertTrue(data.endswith(b"\n"))
        self.assertEqual(data, build_palette(self.assets, name="Étude — warm workstation", columns=5, roles=self.metadata["roles"], selection_metadata=self.metadata)[0])

    def test_all_curated_collections_supply_useful_colours(self):
        assets = load_catalog(ROOT)
        by_id = {asset["id"]: asset for asset in assets}
        for collection in load_collections(ROOT, assets=assets):
            with self.subTest(collection=collection["id"]):
                selected = [by_id[identifier] for identifier in collection["asset_ids"]]
                data, report = build_palette(selected, name=collection["title"])
                self.assertGreater(report["swatch_count"], 0)
                self.assertEqual(len(read_gpl_independently(data)["colours"]), report["swatch_count"])

    def test_selection_json_order_is_preserved_and_alias_duplicates_fail(self):
        with tempfile.TemporaryDirectory() as temporary:
            selection = Path(temporary) / "selection.json"
            ids = [self.assets[2]["id"], self.assets[0]["id"]]
            selection.write_text(json.dumps({"schema_version": 1, "asset_ids": ids}), encoding="utf-8")
            selected, _ = select_palette(ROOT, selection=selection)
            self.assertEqual([asset["id"] for asset in selected], ids)
            selection.write_text(json.dumps({"schema_version": 1, "asset_ids": [self.assets[2]["id"], self.assets[2]["source_id"]]}), encoding="utf-8")
            with self.assertRaisesRegex(PaletteError, "same asset"):
                select_palette(ROOT, selection=selection)
            selection.write_text('{"schema_version":1,"schema_version":1,"asset_ids":[]}', encoding="utf-8")
            with self.assertRaisesRegex(PaletteError, "Duplicate selection JSON"):
                select_palette(ROOT, selection=selection)

    def test_transparent_only_selection_does_not_write_or_invent_black(self):
        ink = next(asset for asset in self.assets if asset["base_rgb"] is None)
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "ink.gpl"
            with self.assertRaisesRegex(PaletteError, "No selected asset"):
                export_palette(ROOT, output, [ink], name="Ink only")
            self.assertFalse(output.exists())

    def test_aliases_in_selection_roles_are_canonicalized(self):
        asset = self.assets[2]
        with tempfile.TemporaryDirectory() as temporary:
            selection = Path(temporary) / "selection.json"
            value = {"schema_version": 1, "asset_ids": [asset["source_id"]], "roles": [{"asset_id": asset["source_id"], "role": "Chosen trim"}]}
            selection.write_text(json.dumps(value), encoding="utf-8")
            selected, metadata = select_palette(ROOT, selection=selection)
            self.assertEqual(metadata["roles"], {asset["id"]: "Chosen trim"})
            data, _ = build_palette(selected, name="Alias selection", roles=metadata["roles"])
            self.assertIn("Chosen trim", read_gpl_independently(data)["colours"][0][1])
            value["roles"].append({"asset_id": asset["id"], "role": "Duplicate alias"})
            selection.write_text(json.dumps(value), encoding="utf-8")
            with self.assertRaisesRegex(PaletteError, "duplicate role assignments"):
                select_palette(ROOT, selection=selection)

    def test_nonfinite_json_extras_are_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            selection = Path(temporary) / "selection.json"
            for value in ("NaN", "Infinity", "-Infinity"):
                selection.write_text('{"schema_version":1,"asset_ids":["01_Satin_Brass"],"extra":' + value + '}', encoding="utf-8")
                with self.subTest(value=value), self.assertRaisesRegex(PaletteError, "non-finite"):
                    select_palette(ROOT, selection=selection)

    def test_control_character_injection_bad_columns_and_channels_fail(self):
        for name in ("Injected\n255 0 0 extra", "Header\rName: evil", "Null\0name"):
            with self.subTest(name=name), self.assertRaises(PaletteError):
                build_palette(self.assets, name=name)
        for columns in (-1, 256, True, 3.5):
            with self.subTest(columns=columns), self.assertRaises(PaletteError):
                build_palette(self.assets, name="Safe", columns=columns)
        for rgb in ([0, 256, 1], [-1, 0, 0], [True, 0, 0], [0, 1]):
            asset = deepcopy(self.assets[0])
            asset["base_rgb"] = rgb
            with self.subTest(rgb=rgb), self.assertRaises(PaletteError):
                build_palette([asset], name="Safe")

    def test_same_rgb_for_distinct_materials_is_not_silently_deduplicated(self):
        first, second = deepcopy(self.assets[0]), deepcopy(self.assets[1])
        second["base_rgb"] = list(first["base_rgb"])
        data, report = build_palette([second, first], name="Distinct materials")
        self.assertEqual(report["swatch_count"], 2)
        self.assertEqual([swatch["id"] for swatch in report["swatches"]], [second["id"], first["id"]])
        self.assertEqual(len(read_gpl_independently(data)["colours"]), 2)

    def test_existing_output_is_preserved_until_explicit_replace(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "warm.gpl"
            output.write_bytes(b"owner palette")
            with self.assertRaisesRegex(PaletteError, "already exists"):
                export_palette(ROOT, output, self.assets, name="Warm")
            self.assertEqual(output.read_bytes(), b"owner palette")
            report = export_palette(ROOT, output, self.assets, name="Warm", replace=True)
            self.assertEqual(report["sha256"], hashlib.sha256(output.read_bytes()).hexdigest())
            self.assertEqual(len(read_gpl_independently(output.read_bytes())["colours"]), 5)

    def test_corrupt_source_cannot_replace_owner_output(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "warm.gpl"
            output.write_bytes(b"owner palette")
            assets = deepcopy(self.assets)
            assets[-1]["sha256"] = "0" * 64
            with self.assertRaisesRegex(PaletteError, "source PNG SHA-256 mismatch"):
                export_palette(ROOT, output, assets, name="Warm", replace=True)
            self.assertEqual(output.read_bytes(), b"owner palette")

    def test_source_directories_symlinks_and_case_collisions_are_rejected(self):
        with self.assertRaisesRegex(PaletteError, "source maturity folders"):
            export_palette(ROOT, ROOT / "roughref/new-palette.gpl", self.assets, name="Unsafe")
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            (folder / "WARM.gpl").write_bytes(b"owner palette")
            with self.assertRaisesRegex(PaletteError, "case-insensitive"):
                export_palette(ROOT, folder / "warm.gpl", self.assets, name="Warm")
            target = folder / "outside.txt"
            target.write_bytes(b"owner file")
            link = folder / "linked.gpl"
            try:
                link.symlink_to(target)
            except OSError as exc:
                self.skipTest(f"Symbolic links unavailable: {exc}")
            with self.assertRaisesRegex(PaletteError, "symbolic link"):
                export_palette(ROOT, link, self.assets, name="Warm", replace=True)
            self.assertEqual(target.read_bytes(), b"owner file")

    def test_cli_named_collection_produces_parseable_palette_and_json(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "palette.gpl"
            command = [sys.executable, "-S", str(ROOT / "tools/export_palette.py"), "--collection", "technical-drawing", "--output", str(output), "--json"]
            process = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
            report = json.loads(process.stdout)
            self.assertEqual(report["swatch_count"], 2)
            self.assertEqual(report["skipped_count"], 4)
            self.assertEqual(len(read_gpl_independently(output.read_bytes())["colours"]), 2)


if __name__ == "__main__":
    unittest.main()
