#!/usr/bin/env python3
"""Export catalogued material colours as a deterministic GIMP GPL palette.

Choose a curated --collection or a --selection JSON from the browser. Colours
remain illustration approximations; this does not sample, convert, or change
source images. GPL v2 uses 8-bit sRGB and cannot store transparency.
Format: https://developer.gimp.org/core/standards/gpl/
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile

if __package__:
    from .catalog import load_catalog, load_collections, resolve_asset, safe_asset_path
    from .material_pipeline import verify_generation_metadata
else:
    from catalog import load_catalog, load_collections, resolve_asset, safe_asset_path
    from material_pipeline import verify_generation_metadata

ROOT = Path(__file__).resolve().parents[1]
MAX_SELECTION_BYTES = 1024 * 1024
FORMAT_URL = "https://developer.gimp.org/core/standards/gpl/"
RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


class PaletteError(ValueError):
    """A palette selection or output would be ambiguous or unsafe."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise PaletteError(message)


def _line(value: object, field: str) -> str:
    _require(isinstance(value, str) and bool(value.strip()), f"{field} must be non-empty text")
    _require(not any(ord(character) < 32 or ord(character) == 127 for character in value), f"{field} must be a single line without control characters")
    try:
        value.encode("utf-8")
    except UnicodeError as exc:
        raise PaletteError(f"{field} must be valid UTF-8 text") from exc
    return value.strip()


def _unique_object(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        _require(key not in result, f"Duplicate selection JSON key: {key}")
        result[key] = value
    return result


def _reject_constant(value: str):
    raise PaletteError(f"Selection JSON must not contain non-finite values: {value}")


def select_palette(root: Path, *, collection: str | None = None, selection: Path | None = None) -> tuple[list[dict], dict]:
    """Resolve a selection in its declared order, including curated roles."""
    _require((collection is None) != (selection is None), "Choose exactly one collection or selection file")
    assets = load_catalog(root)
    if collection is not None:
        found = [item for item in load_collections(root, assets=assets) if item["id"].casefold() == collection.casefold()]
        _require(len(found) == 1, f"Unknown collection {collection!r}; use tools/catalog.py collections to list IDs")
        chosen = found[0]
        identifiers = chosen["asset_ids"]
        metadata = {
            "name": chosen["title"], "selection_kind": "collection", "selection_id": chosen["id"],
            "selection_sha256": chosen["sha256"],
            "roles": {role["asset_id"]: role["role"] for role in chosen["roles"]},
        }
    else:
        selection = Path(selection)
        _require(selection.stat().st_size <= MAX_SELECTION_BYTES, "Selection JSON exceeds the 1 MiB limit")
        try:
            data = selection.read_bytes()
            chosen = json.loads(data.decode("utf-8-sig"), object_pairs_hook=_unique_object, parse_constant=_reject_constant)
        except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
            raise PaletteError(f"Cannot read selection JSON: {exc}") from exc
        _require(isinstance(chosen, dict) and type(chosen.get("schema_version")) is int and chosen["schema_version"] == 1, "Selection requires schema_version: 1")
        identifiers = chosen.get("asset_ids")
        _require(isinstance(identifiers, list) and bool(identifiers) and all(isinstance(identifier, str) and identifier.strip() for identifier in identifiers), "Selection asset_ids must be a nonempty list of IDs")
        metadata = {"name": _line(chosen.get("title", "Slopaterial selection"), "Palette title"), "selection_kind": "selection-json", "selection_id": None, "selection_sha256": hashlib.sha256(data).hexdigest(), "roles": {}}
        # Curated JSONs are also valid selection files. Preserve declared roles
        # only when every role unambiguously names a selected asset.
        if "roles" in chosen:
            roles = chosen["roles"]
            _require(isinstance(roles, list), "Selection roles must be a list")
            for role in roles:
                _require(isinstance(role, dict) and isinstance(role.get("asset_id"), str) and bool(role["asset_id"].strip()), "Selection role must name an asset")
                _require(role["asset_id"] not in metadata["roles"], "Selection contains duplicate role assignments")
                metadata["roles"][role["asset_id"]] = _line(role.get("role"), "Swatch role")
    selected = [resolve_asset(assets, identifier) for identifier in identifiers]
    _require(len({asset["id"] for asset in selected}) == len(selected), "Selection names the same asset more than once")
    selected_ids = {asset["id"] for asset in selected}
    roles = {}
    for identifier, role in metadata["roles"].items():
        canonical = resolve_asset(assets, identifier)["id"]
        _require(canonical in selected_ids, "Selection role must name a selected asset")
        _require(canonical not in roles, "Selection contains duplicate role assignments through aliases")
        roles[canonical] = role
    metadata["roles"] = roles
    return selected, metadata


def build_palette(assets: list[dict], *, name: str, columns: int = 0, roles: dict[str, str] | None = None, selection_metadata: dict | None = None) -> tuple[bytes, dict]:
    """Format catalogued RGB values without sorting or deduplicating colours."""
    name = _line(name, "Palette name")
    _require(type(columns) is int and 0 <= columns <= 255, "GPL columns must be an integer from 0 to 255")
    _require(bool(assets), "No assets selected")
    _require(len({asset["id"] for asset in assets}) == len(assets), "Duplicate assets in palette selection")
    roles = roles or {}
    lines = ["GIMP Palette", f"Name: {name}", f"Columns: {columns}", "#",
             "# Slopaterial illustration colours; source images and maturity are unchanged.",
             "# Catalogued base colours are approximations, not measured material colours.",
             "# Authored and approximate base values are labeled separately.",
             "# The GPL format interprets these 8-bit values as sRGB; no colour calibration is implied.",
             "# Transparency is unsupported. Assets without a base colour are skipped.",
             f"# Format: {FORMAT_URL}"]
    if selection_metadata:
        selection_digest = selection_metadata.get("selection_sha256")
        _require(isinstance(selection_digest, str) and bool(re.fullmatch(r"[0-9a-f]{64}", selection_digest)), "Selection SHA-256 is invalid")
        lines.append(f"# Selection SHA-256: {selection_digest}")
    swatches, skipped = [], []
    labels = {"authored": "authored base", "approximate": "approximate base", "catalogued": "catalogued base"}
    for index, asset in enumerate(assets):
        identifier = _line(asset["id"], "Asset ID")
        _require(asset.get("production_approved") is not True, f"{identifier}: a palette export cannot assert production approval")
        rgb = asset.get("base_rgb")
        if rgb is None:
            skipped.append({"id": identifier, "selection_position": index, "reason": "no catalogued base colour"})
            continue
        _require(isinstance(rgb, list) and len(rgb) == 3 and all(type(channel) is int and 0 <= channel <= 255 for channel in rgb), f"{identifier}: base_rgb must contain three integer channels from 0 to 255")
        title = _line(asset["title"], "Asset title")
        basis = asset.get("base_rgb_basis") or "catalogued"
        _require(basis in labels, f"{identifier}: unsupported colour provenance {basis!r}")
        role = _line(roles[identifier], "Swatch role") if identifier in roles else None
        swatch_name = f"{role} — {title}" if role else title
        swatch_name += f" ({labels[basis]})"
        digest = asset.get("sha256")
        _require(isinstance(digest, str) and bool(re.fullmatch(r"[0-9a-f]{64}", digest)), f"{identifier}: invalid PNG SHA-256")
        source_path = _line(asset["path"], "Source path")
        stage = _line(asset["stage"], "Source stage")
        lines.extend(["#", f"# Asset: {identifier}", f"# Source: {source_path}", f"# Stored PNG SHA-256: {digest}", f"# Stage: {stage}; colour basis: {basis}"])
        lines.append(f"{rgb[0]:3d} {rgb[1]:3d} {rgb[2]:3d}\t{swatch_name}")
        swatches.append({"id": identifier, "selection_position": index, "name": swatch_name, "role": role, "rgb": list(rgb), "hex": "#" + "".join(f"{channel:02x}" for channel in rgb), "basis": basis, "path": source_path, "sha256": digest, "stage": stage})
    _require(bool(swatches), "No selected asset has a catalogued base colour; transparent ink patterns cannot supply an opaque swatch")
    if skipped:
        lines.extend(["#", "# Selected assets omitted because no base colour is catalogued:"])
        lines.extend(f"# {record['id']}" for record in skipped)
    result = {"name": name, "columns": columns, "swatch_count": len(swatches), "selected_count": len(assets), "skipped_count": len(skipped), "production_approved": False, "swatches": swatches, "skipped": skipped}
    return ("\n".join(lines) + "\n").encode("utf-8"), result


def _output_path(root: Path, output: Path) -> Path:
    output = Path(output).expanduser().absolute()
    requested_name = output.name
    _require(output.suffix.lower() == ".gpl", "Output filename must end in .gpl")
    _require(not output.is_symlink(), "Palette output must not be a symbolic link")
    _require(not any(ord(char) < 32 or char in '<>:"|?*' for char in output.name) and not output.name.endswith((" ", ".")) and output.name.split(".")[0].rstrip(" .").upper() not in RESERVED, "Palette output filename is not portable")
    output = output.resolve()
    for protected in ("roughref", "mediumqual", "heavilyrefined", ".git"):
        _require(not output.is_relative_to((root / protected).resolve()), "Palette output must not be inside source maturity folders or Git data")
    _require(not output.exists() or output.is_file(), "Palette output is not a regular file")
    if output.parent.is_dir():
        for entry in output.parent.iterdir():
            # Windows resolve() can canonicalize an existing basename's case.
            # Compare with what the caller requested, not that rewritten name.
            _require(entry.name.casefold() != requested_name.casefold() or entry.name == requested_name, "Palette output collides with an existing filename on case-insensitive filesystems")
    return output


def export_palette(root: Path, output: Path, assets: list[dict], *, name: str, columns: int = 0, roles: dict[str, str] | None = None, selection_metadata: dict | None = None, replace: bool = False) -> dict:
    """Verify selected sources and atomically publish one portable GPL file."""
    root = Path(root).resolve()
    output = _output_path(root, output)
    _require(replace or not output.exists(), "Palette already exists; use --replace for a deliberate update")
    for asset in assets:
        source = safe_asset_path(root, asset["path"])
        _require(hashlib.sha256(source.read_bytes()).hexdigest() == asset["sha256"], f"{asset['id']}: source PNG SHA-256 mismatch")
        verify_generation_metadata(root, asset)
    data, result = build_palette(assets, name=name, columns=columns, roles=roles, selection_metadata=selection_metadata)
    output.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name_on_disk = tempfile.mkstemp(prefix=".slopaterial-palette-", suffix=".tmp", dir=output.parent)
    temporary = Path(name_on_disk)
    try:
        with os.fdopen(descriptor, "wb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        _require(not output.is_symlink(), "Palette output became a symbolic link")
        if replace:
            os.replace(temporary, output)
        else:
            try:
                os.link(temporary, output)
            except FileExistsError as exc:
                raise PaletteError("Palette appeared during export; existing file preserved") from exc
    finally:
        temporary.unlink(missing_ok=True)
    return {"status": "pass", **result, "output": str(output), "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT, help="Repository root (default: this checkout)")
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument("--collection", help="Named curated collection, such as warm-workstation")
    choice.add_argument("--selection", type=Path, help="Gallery selection or curated collection JSON")
    parser.add_argument("--output", required=True, type=Path, help="New .gpl palette file")
    parser.add_argument("--name", help="Palette display name (default: collection title or Slopaterial selection)")
    parser.add_argument("--columns", type=int, default=0, help="GPL display columns, 0..255; 0 flows with the UI")
    parser.add_argument("--replace", action="store_true", help="Deliberately replace an existing palette after validation")
    parser.add_argument("--json", action="store_true", help="Report swatches, skipped assets and provenance as JSON")
    args = parser.parse_args(argv)
    try:
        assets, metadata = select_palette(args.root, collection=args.collection, selection=args.selection)
        result = export_palette(args.root, args.output, assets, name=args.name if args.name is not None else metadata["name"], columns=args.columns, roles=metadata["roles"], selection_metadata=metadata, replace=args.replace)
    except (ValueError, OSError) as exc:
        if args.json:
            print(json.dumps({"status": "fail", "error": str(exc)}, ensure_ascii=False))
        else:
            print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(f"PASS: {result['swatch_count']} swatches; {result['skipped_count']} selections without a base colour skipped")
        print(f"{result['output']}\nSHA-256: {result['sha256']}")
        for skipped in result["skipped"]:
            print(f"SKIP {skipped['id']}: {skipped['reason']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
