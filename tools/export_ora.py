#!/usr/bin/env python3
"""Export and verify a source-bound, editable OpenRaster drawing.

The writer uses the OpenRaster 0.0.6 baseline for its visible raster layers.
The verifier intentionally accepts only this exporter's bounded document
profile; it is not a general validator for documents made by other editors.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile
import zlib

if __package__:
    from .catalog import safe_asset_path
    from .drawing import (MAX_CANVAS_PIXELS, MAX_CANVAS_SIDE, backdrop, prepare_resources,
                          read_recipe, render_plan, repeat_tile, tint_ink)
    from .export_bundle import (MAX_SELECTION_BYTES, _verify_asset_provenance, _verify_asset_review,
                                checked_member, collect_provenance_sources, json_bytes, schema_v1,
                                strict_json, validate_preview, validate_selection_document, zip_info)
else:
    from catalog import safe_asset_path
    from drawing import (MAX_CANVAS_PIXELS, MAX_CANVAS_SIDE, backdrop, prepare_resources,
                         read_recipe, render_plan, repeat_tile, tint_ink)
    from export_bundle import (MAX_SELECTION_BYTES, _verify_asset_provenance, _verify_asset_review,
                               checked_member, collect_provenance_sources, json_bytes, schema_v1,
                               strict_json, validate_preview, validate_selection_document, zip_info)

ROOT = Path(__file__).resolve().parents[1]
PROFILE = "slopaterial-openraster-v1"
MANIFEST = "slopaterial/manifest.json"
RECIPE = "slopaterial/recipe.json"
CATALOG = "slopaterial/catalog.json"
GROUP_NAME = "Original source tiles (hidden)"
MAX_MEMBERS = 128
MAX_PNG_BYTES = MAX_CANVAS_PIXELS * 4 + 4 * 1024 * 1024
MAX_ARCHIVE_BYTES = 768 * 1024 * 1024
RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
NOTES = [
    "Separate raster layers retain editable ink opacity; source files are unchanged.",
    "The hidden original layers contain the exact stored PNG bytes, including alpha.",
    "Fit is browser viewport metadata; this document uses the saved manual scale.",
    "Derived layers use bilinear resampling. The merged preview uses 8-bit source-over in encoded RGB.",
    "Guide positions are retained in recipe/render metadata; OpenRaster has no baseline native guide field.",
    "Source maturity is unchanged. No production approval or new blanket licence is implied.",
    "This receipt verifies the original export. Another editor may drop custom metadata or rewrite PNGs when saving.",
]


class OraError(ValueError):
    """An OpenRaster drawing does not satisfy this exporter's document profile."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise OraError(message)


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _file_digest(path: Path) -> str:
    result = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            result.update(chunk)
    return result.hexdigest()


def output_path(root: Path, output: Path, *, replace: bool = False) -> Path:
    output = Path(output).expanduser().absolute()
    name = output.name
    _require(output.suffix.lower() == ".ora", "Output must have an .ora extension")
    _require(not name.startswith(".") and name.rstrip(" .") == name
             and name.split(".")[0].rstrip(" .").upper() not in RESERVED
             and not any(ord(char) < 32 or char in '<>:"|?*\\' for char in name),
             "OpenRaster output filename must be portable and unambiguous")
    _require(not output.is_symlink(), "OpenRaster output must not be a symbolic link")
    resolved = output.resolve()
    for protected in ("roughref", "mediumqual", "heavilyrefined", ".git"):
        _require(not resolved.is_relative_to((root / protected).resolve()),
                 "OpenRaster output must not be inside source maturity folders or Git data")
    if resolved.parent.exists():
        _require(resolved.parent.is_dir(), "OpenRaster output parent is not a directory")
        for entry in resolved.parent.iterdir():
            _require(entry.name.casefold() != name.casefold() or entry.name == name,
                     "OpenRaster output collides with an existing filename on case-insensitive filesystems")
    _require(not resolved.exists() or (replace and resolved.is_file()),
             "OpenRaster output already exists; choose another name or use --replace deliberately")
    return resolved


def _png_bytes(image) -> bytes:
    stream = io.BytesIO()
    image.info.clear()
    image.save(stream, format="PNG")
    return stream.getvalue()


def _decode_png(data: bytes, name: str, *, dimensions: list[int] | None = None, mode: str | None = None):
    from PIL import Image

    _require(len(data) <= MAX_PNG_BYTES and data[:8] == b"\x89PNG\r\n\x1a\n"
             and len(data) >= 33 and data[12:16] == b"IHDR" and data[24] == 8,
             f"{name}: expected a bounded 8-bit PNG")
    try:
        with Image.open(io.BytesIO(data)) as source:
            _require(source.format == "PNG" and source.mode in ("RGB", "RGBA")
                     and getattr(source, "n_frames", 1) == 1,
                     f"{name}: expected one RGB/RGBA PNG frame")
            _require(max(source.size) <= MAX_CANVAS_SIDE
                     and source.width * source.height <= MAX_CANVAS_PIXELS,
                     f"{name}: decoded PNG exceeds the drawing pixel limit")
            _require(dimensions is None or list(source.size) == dimensions, f"{name}: PNG dimensions differ")
            _require(mode is None or source.mode == mode, f"{name}: PNG mode differs")
            source.load()
            return source.convert("RGBA")
    except (OSError, Image.DecompressionBombError) as exc:
        raise OraError(f"{name}: cannot decode PNG: {exc}") from exc


def composite_layer(bottom, layer, opacity: int):
    """Composite the thumbnail/merged preview; keep the actual layer unbaked."""
    from PIL import Image

    _require(type(opacity) is int and 0 <= opacity <= 100, "Layer opacity must be an integer percentage")
    top = layer.copy()
    if opacity != 100:
        top.putalpha(top.getchannel("A").point([(value * opacity + 50) // 100 for value in range(256)]))
    return Image.alpha_composite(bottom, top)


def _thumbnail(image):
    from PIL import Image

    thumbnail = image.copy()
    thumbnail.thumbnail((256, 256), Image.Resampling.LANCZOS)
    return thumbnail


def stack_xml(canvas: list[int], layers: list[dict], originals: list[dict]) -> bytes:
    image = ET.Element("image", {"version": "0.0.6", "w": str(canvas[0]), "h": str(canvas[1])})
    stack = ET.SubElement(image, "stack")

    def add(parent, row):
        ET.SubElement(parent, "layer", {"name": row["name"], "src": row["path"], "x": "0", "y": "0",
                                       "opacity": f"{row['opacity'] / 100:.2f}", "visibility": "visible",
                                       "composite-op": "svg:src-over"})

    for row in reversed(layers):
        add(stack, row)
    group = ET.SubElement(stack, "stack", {"name": GROUP_NAME, "visibility": "hidden", "opacity": "1.00",
                                          "composite-op": "svg:src-over", "isolation": "isolate"})
    for row in originals:
        add(group, row)
    ET.indent(image, space="  ")
    return ET.tostring(image, encoding="utf-8", xml_declaration=True) + b"\n"


def _xml_signature(raw: bytes):
    _require(len(raw) <= MAX_SELECTION_BYTES, "Layer stack XML exceeds 1 MiB")
    _require(b"<!DOCTYPE" not in raw.upper() and b"<!ENTITY" not in raw.upper(),
             "Layer stack XML must not contain document types or entities")
    try:
        root = ET.fromstring(raw.decode("utf-8"))
    except (ET.ParseError, UnicodeError) as exc:
        raise OraError(f"Invalid layer stack XML: {exc}") from exc

    def signature(element, depth=0):
        _require(depth <= 4 and len(element) <= 8, "Unexpected layer stack nesting or inventory")
        _require(not (element.text or "").strip() and not (element.tail or "").strip(),
                 "Unexpected layer stack text")
        return element.tag, sorted(element.attrib.items()), [signature(child, depth + 1) for child in element]

    return signature(root)


def _layer_record(prepared: dict, path: str) -> dict:
    return {**{key: value for key, value in prepared.items() if key != "path"}, "path": path}


def _write_drawing(root: Path, destination: Path, raw: bytes, recipe: dict, assets: list[dict], prepared: dict) -> None:
    from PIL import Image

    plan = prepared["metadata"]["render"]
    used_ids = [recipe["preview"]["primary_id"]]
    if recipe["preview"]["companion_id"]:
        used_ids.append(recipe["preview"]["companion_id"])
    by_id = {asset["id"]: asset for asset in assets}
    used_assets = [by_id[identifier] for identifier in used_ids]
    layers = [_layer_record(row, f"data/{row['role']}.png") for row in prepared["layers"]]
    originals = [_layer_record(row, f"data/original-{index}.png") for index, row in enumerate(prepared["originals"])]
    members = []
    seen = set()
    merged = Image.new("RGBA", tuple(plan["canvas"]))
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        def add(name: str, data: bytes, role: str, asset_id: str | None = None, *, stored=False):
            name = checked_member(name)
            _require(name.casefold() not in seen, f"Duplicate OpenRaster member: {name}")
            seen.add(name.casefold())
            info = zip_info(name)
            info.compress_type = zipfile.ZIP_STORED if stored else zipfile.ZIP_DEFLATED
            archive.writestr(info, data)
            row = {"path": name, "bytes": len(data), "sha256": _digest(data), "role": role}
            if asset_id is not None:
                row["asset_id"] = asset_id
            members.append(row)

        add("mimetype", b"image/openraster", "standard", stored=True)
        add("stack.xml", stack_xml(plan["canvas"], layers, originals), "standard")
        for row, source in zip(layers, prepared["layers"]):
            data = Path(source["path"]).read_bytes()
            add(row["path"], data, "layer", row["asset_id"])
            image = _decode_png(data, row["path"], dimensions=plan["canvas"], mode="RGBA")
            merged = composite_layer(merged, image, row["opacity"])
        for row, asset in zip(originals, used_assets):
            data = safe_asset_path(root, asset["path"]).read_bytes()
            _require(_digest(data) == asset["sha256"], f"Source changed during OpenRaster export: {asset['id']}")
            add(row["path"], data, "original", asset["id"])
        add("mergedimage.png", _png_bytes(merged), "standard")
        add("Thumbnails/thumbnail.png", _png_bytes(_thumbnail(merged)), "standard")
        add(RECIPE, raw, "recipe")
        add(CATALOG, json_bytes({"schema_version": 1, "assets": used_assets}), "catalog")
        for name, source in collect_provenance_sources(root, used_assets).items():
            add(name, source.read_bytes(), "provenance")
        manifest = {"schema_version": 1, "format": PROFILE, "production_approved": False,
                    "recipe_sha256": _digest(raw), "render": plan, "layers": layers, "originals": originals,
                    "unused_selection_ids": [identifier for identifier in recipe["asset_ids"] if identifier not in used_ids],
                    "notes": NOTES, "members": sorted(members, key=lambda row: row["path"])}
        encoded = json_bytes(manifest)
        _require(len(encoded) <= MAX_SELECTION_BYTES, "OpenRaster manifest exceeds 1 MiB")
        archive.writestr(zip_info(MANIFEST), encoded)


def verify_ora(path: Path) -> dict:
    """Check this exporter's receipt, source binding, pixels and layer semantics.

    Read members in place without extracting paths. No installed editor or
    original checkout is required. These are integrity checks, not signatures
    establishing who authored a document.
    """
    from PIL import Image

    try:
        _require(Path(path).stat().st_size <= MAX_ARCHIVE_BYTES, "OpenRaster archive exceeds 768 MiB")
        with zipfile.ZipFile(path) as archive:
            infos = archive.infolist()
            names = [info.filename for info in infos]
            _require(1 <= len(infos) <= MAX_MEMBERS, "OpenRaster member count exceeds the profile limit")
            _require(len({name.casefold() for name in names}) == len(names), "Duplicate or case-colliding OpenRaster members")
            _require(sum(info.file_size for info in infos) <= MAX_ARCHIVE_BYTES, "OpenRaster expanded size exceeds 768 MiB")
            for info in infos:
                checked_member(info.filename)
                _require(info.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                         and not info.flag_bits & 1 and stat.S_IFMT(info.external_attr >> 16) in (0, stat.S_IFREG),
                         f"Unsupported, encrypted or non-regular OpenRaster member: {info.filename}")
                limit = MAX_PNG_BYTES if info.filename.endswith(".png") else MAX_SELECTION_BYTES
                _require(info.file_size <= limit, f"OpenRaster member exceeds its size limit: {info.filename}")
            _require(names[0] == "mimetype" and infos[0].header_offset == 0 and infos[0].compress_type == zipfile.ZIP_STORED
                     and archive.read("mimetype") == b"image/openraster", "First member must be the exact uncompressed OpenRaster mimetype")
            _require(MANIFEST in names, "This is not a Slopaterial OpenRaster export: missing receipt")
            manifest = schema_v1(strict_json(archive.read(MANIFEST), MANIFEST), "OpenRaster receipt")
            _require(manifest.get("format") == PROFILE and manifest.get("production_approved") is False,
                     "Unsupported OpenRaster receipt profile or maturity claim")
            records = manifest.get("members")
            _require(isinstance(records, list) and 1 <= len(records) < MAX_MEMBERS, "Invalid OpenRaster receipt inventory")
            by_path = {}
            for row in records:
                _require(isinstance(row, dict) and isinstance(row.get("path"), str), "Malformed OpenRaster member record")
                name = checked_member(row["path"])
                _require(name not in by_path and name != MANIFEST and name in names, f"Duplicate, self-referencing or missing receipt member: {name}")
                _require(row.get("role") in ("standard", "layer", "original", "recipe", "catalog", "provenance"),
                         f"Unsupported OpenRaster member role: {name}")
                _require(type(row.get("bytes")) is int and row["bytes"] == archive.getinfo(name).file_size,
                         f"OpenRaster member size differs: {name}")
                digest = hashlib.sha256()
                with archive.open(name) as member:
                    for block in iter(lambda: member.read(1024 * 1024), b""):
                        digest.update(block)
                _require(digest.hexdigest() == row.get("sha256"), f"OpenRaster member SHA-256 differs: {name}")
                by_path[name] = row
            _require(set(by_path) | {MANIFEST} == set(names), "OpenRaster has members absent from its receipt")
            for role, expected in (("standard", {"mimetype", "stack.xml", "mergedimage.png", "Thumbnails/thumbnail.png"}),
                                   ("recipe", {RECIPE}), ("catalog", {CATALOG})):
                _require({name for name, row in by_path.items() if row["role"] == role} == expected,
                         f"OpenRaster {role} member inventory differs")
            _require(all(name.startswith("provenance/") for name, row in by_path.items() if row["role"] == "provenance"),
                     "OpenRaster provenance member has an unexpected path")
            raw = archive.read(RECIPE)
            _require(_digest(raw) == manifest.get("recipe_sha256"), "OpenRaster recipe identity differs")
            recipe = validate_selection_document(strict_json(raw, RECIPE))
            _require("preview" in recipe, "OpenRaster recipe has no preview")
            catalog = schema_v1(strict_json(archive.read(CATALOG), CATALOG), "OpenRaster source catalog")
            assets = catalog.get("assets")
            _require(isinstance(assets, list) and 1 <= len(assets) <= 2
                     and all(isinstance(asset, dict) and isinstance(asset.get("id"), str) for asset in assets),
                     "OpenRaster source catalog must identify one or two source tiles")
            used_ids = [recipe["preview"]["primary_id"]]
            if recipe["preview"]["companion_id"]:
                used_ids.append(recipe["preview"]["companion_id"])
            _require([asset["id"] for asset in assets] == used_ids, "OpenRaster source order differs from primary/companion order")
            preview = validate_preview(recipe["preview"], recipe["asset_ids"], assets)
            source_catalogs = {}
            for asset in assets:
                _verify_asset_provenance(archive, by_path, asset, source_catalogs)
                _verify_asset_review(archive, by_path, asset)
                dimensions = asset.get("dimensions")
                _require(isinstance(dimensions, list) and len(dimensions) == 2
                         and all(type(value) is int and value > 0 for value in dimensions)
                         and asset.get("mode") in ("RGB", "RGBA") and isinstance(asset.get("title"), str),
                         "OpenRaster source dimensions, mode or title are invalid")
            plan = render_plan(preview, assets)
            _require(manifest.get("render") == plan, "OpenRaster render plan differs from its source-bound recipe")
            _require(manifest.get("unused_selection_ids") == [identifier for identifier in recipe["asset_ids"] if identifier not in used_ids],
                     "OpenRaster unused selection metadata differs")
            layers, originals = manifest.get("layers"), manifest.get("originals")
            expected_roles = ["backdrop"] + [role for role in ("material", "ink") if plan[role] is not None]
            _require(isinstance(layers, list) and len(layers) == len(expected_roles)
                     and all(isinstance(row, dict) for row in layers), "OpenRaster visible layer inventory differs")
            _require(isinstance(originals, list) and len(originals) == len(assets)
                     and all(isinstance(row, dict) for row in originals), "OpenRaster hidden source inventory differs")
            tiles = {}
            for index, (row, asset) in enumerate(zip(originals, assets)):
                name = f"data/original-{index}.png"
                _require(row.get("path") == name and row.get("role") == "original" and row.get("asset_id") == asset["id"]
                         and row.get("name") == "Original — " + asset["title"] and row.get("opacity") == 100,
                         "OpenRaster hidden source identity or layer properties differ")
                _require(name in by_path and by_path[name]["role"] == "original" and by_path[name].get("asset_id") == asset["id"]
                         and by_path[name]["sha256"] == asset["sha256"], "OpenRaster original PNG differs from source provenance")
                decoded = _decode_png(archive.read(name), name, dimensions=asset["dimensions"], mode=asset["mode"])
                _check_pixels(row, decoded)
                if asset.get("decoded_rgb_sha256"):
                    _require(_digest(decoded.convert("RGB").tobytes()) == asset["decoded_rgb_sha256"],
                             "OpenRaster historical decoded RGB provenance differs")
                tiles[asset["id"]] = decoded
            by_id = {asset["id"]: asset for asset in assets}
            merged = Image.new("RGBA", tuple(plan["canvas"]))
            for row, role in zip(layers, expected_roles):
                identifier = None if role == "backdrop" else plan[role]["asset_id"]
                expected_name = "Backdrop — " + plan["background"] if role == "backdrop" else role.title() + " — " + by_id[identifier]["title"]
                opacity = plan["ink_opacity_percent"] if role == "ink" else 100
                name = f"data/{role}.png"
                _require(row.get("path") == name and row.get("role") == role and row.get("asset_id") == identifier
                         and row.get("name") == expected_name and type(row.get("opacity")) is int and row["opacity"] == opacity,
                         "OpenRaster drawing layer identity or properties differ")
                _require(name in by_path and by_path[name]["role"] == "layer" and by_path[name].get("asset_id") == identifier,
                         "OpenRaster layer receipt differs")
                decoded = _decode_png(archive.read(name), name, dimensions=plan["canvas"], mode="RGBA")
                _check_pixels(row, decoded)
                if role == "backdrop":
                    expected = backdrop(tuple(plan["canvas"]), plan["background"])
                else:
                    tile = tint_ink(tiles[identifier], plan["ink_color"]) if role == "ink" else tiles[identifier].copy()
                    tile = tile.resize(tuple(plan[role]["tile"]), Image.Resampling.BILINEAR)
                    expected = repeat_tile(tile, tuple(plan["canvas"]))
                _require(_digest(expected.tobytes()) == row["rgba_sha256"], f"{name}: layer pixels differ from the retained source and recipe")
                merged = composite_layer(merged, decoded, opacity)
                del expected, decoded
            for role, rows in (("layer", layers), ("original", originals)):
                _require({name for name, row in by_path.items() if row["role"] == role} == {row["path"] for row in rows},
                         f"Unreferenced OpenRaster {role} PNG")
            expected_stack = stack_xml(plan["canvas"], layers, originals)
            _require(_xml_signature(archive.read("stack.xml")) == _xml_signature(expected_stack),
                     "OpenRaster layer order, opacity, placement or hidden-group semantics differ")
            flattened = _decode_png(archive.read("mergedimage.png"), "mergedimage.png", dimensions=plan["canvas"], mode="RGBA")
            _require(flattened.tobytes() == merged.tobytes(), "OpenRaster merged image differs from its editable layers")
            thumb = _thumbnail(merged)
            thumb_data = archive.read("Thumbnails/thumbnail.png")
            _require(thumb_data[28] == 0, "OpenRaster thumbnail must not be interlaced")
            actual_thumb = _decode_png(thumb_data, "Thumbnails/thumbnail.png", dimensions=list(thumb.size), mode="RGBA")
            _require(actual_thumb.tobytes() == thumb.tobytes(), "OpenRaster thumbnail differs from the merged image")
            return {"schema_version": 1, "status": "pass", "format": PROFILE, "verified": True,
                    "canvas": plan["canvas"], "visible_layer_count": len(layers), "original_tile_count": len(originals),
                    "member_count": len(names), "recipe_sha256": manifest["recipe_sha256"],
                    "source_ids": used_ids, "production_approved": False}
    except (zipfile.BadZipFile, zlib.error, KeyError, TypeError, IndexError, UnicodeError, ET.ParseError,
            RuntimeError, NotImplementedError, EOFError) as exc:
        raise OraError(f"Invalid Slopaterial OpenRaster archive: {exc}") from exc


def _check_pixels(row: dict, image) -> None:
    _require(all(type(row.get(key)) is int for key in ("width", "height", "rgba_bytes"))
             and [row["width"], row["height"]] == list(image.size)
             and row["rgba_bytes"] == image.width * image.height * 4
             and row.get("rgba_sha256") == _digest(image.tobytes()),
             f"{row.get('path', 'PNG')}: decoded layer dimensions or pixel identity differ")


def export_ora(root: Path, recipe_path: Path, output: Path, *, replace: bool = False) -> dict:
    root = Path(root).resolve()
    destination = output_path(root, output, replace=replace)
    _require(destination != Path(recipe_path).resolve(), "OpenRaster output must not overwrite its input recipe")
    raw, recipe, assets = read_recipe(root, recipe_path)
    plan = render_plan(recipe["preview"], assets)
    destination.parent.mkdir(parents=True, exist_ok=True)
    staged = None
    try:
        with tempfile.TemporaryDirectory(prefix="slopaterial-ora-") as temporary:
            prepared = prepare_resources(root, Path(temporary), raw, recipe, assets, plan)
            descriptor, name = tempfile.mkstemp(prefix=".slopaterial-ora-", suffix=".tmp", dir=destination.parent)
            os.close(descriptor)
            staged = Path(name)
            _write_drawing(root, staged, raw, recipe, assets, prepared)
            report = verify_ora(staged)
            digest = _file_digest(staged)
            size = staged.stat().st_size
            output_path(root, destination, replace=replace)
            if replace:
                os.replace(staged, destination)
            else:
                try:
                    os.link(staged, destination)
                except FileExistsError as exc:
                    raise OraError("OpenRaster output appeared during export and was preserved") from exc
            return {**report, "output": str(destination), "sha256": digest, "bytes": size}
    finally:
        if staged is not None:
            staged.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--recipe", type=Path, help="Source-bound preview recipe saved by the browser")
    action.add_argument("--verify", type=Path, metavar="DRAWING.ora", help="Verify an original Slopaterial OpenRaster export")
    parser.add_argument("--root", type=Path, default=ROOT, help="Repository root for exporting (default: this checkout)")
    parser.add_argument("--output", type=Path, help="New editable .ora file")
    parser.add_argument("--replace", action="store_true", help="Replace an existing output only after the new drawing verifies")
    parser.add_argument("--json", action="store_true", help="Emit a machine-readable integrity report")
    args = parser.parse_args(argv)
    if args.recipe is not None and args.output is None:
        parser.error("--recipe requires --output")
    if args.verify is not None and (args.output is not None or args.replace):
        parser.error("--verify cannot be combined with --output or --replace")
    try:
        report = verify_ora(args.verify) if args.verify else export_ora(args.root, args.recipe, args.output, replace=args.replace)
    except (OSError, ValueError, ImportError) as exc:
        if args.json:
            print(json.dumps({"status": "fail", "error": str(exc)}, ensure_ascii=False))
        else:
            print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
    else:
        print(f"PASS: {report['canvas'][0]}×{report['canvas'][1]}, {report['visible_layer_count']} drawing layers, "
              f"{report['original_tile_count']} exact original PNGs; source, recipe and pixels verified.")
        if "output" in report:
            print(f"{report['output']}\nSHA-256: {report['sha256']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
