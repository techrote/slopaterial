#!/usr/bin/env python3
"""Export selected, verified original textures to a reproducible ZIP archive.

The bundle contains the original PNG bytes, normalized selection metadata,
source catalogs and stage documentation. Optional GIMP PATs are rebuilt only
where an original PAT digest is available. No material is relabeled or promoted.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path, PurePosixPath
import re
import stat
import sys
import tempfile
import zipfile
import zlib

try:
    from .catalog import CatalogError, load_catalog, resolve_asset, safe_asset_path, select_assets, validate_review_document
except ImportError:
    from catalog import CatalogError, load_catalog, resolve_asset, safe_asset_path, select_assets, validate_review_document


ROOT = Path(__file__).resolve().parents[1]
BUNDLE_SCHEMA_VERSION = 1
ZIP_TIMESTAMP = (1980, 1, 1, 0, 0, 0)
MAX_SELECTION_BYTES = 1024 * 1024
MAX_MEMBER_BYTES = 64 * 1024 * 1024
MAX_BUNDLE_BYTES = 1024 * 1024 * 1024
WINDOWS_RESERVED = {"CON", "PRN", "AUX", "NUL"} | {f"{prefix}{n}" for prefix in ("COM", "LPT") for n in range(1, 10)}
SHA256_RE = re.compile(r"[0-9a-f]{64}\Z")
ASSET_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*:[A-Za-z0-9][A-Za-z0-9_.-]*\Z")
PREVIEW_FIELDS = {
    "schema_version", "primary_id", "companion_id", "stored_sha256", "repeats",
    "scale_percent", "fit_to_viewport", "background", "ink_opacity_percent", "seam_guides",
}
PREVIEW_OPTIONAL_FIELDS = {"ink_scale_percent", "ink_color"}


class BundleError(ValueError):
    """An export cannot be made without losing provenance or source integrity."""


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def json_bytes(value: object) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n").encode("utf-8")


def strict_json(data: str | bytes, context: str) -> object:
    """Reject ambiguous duplicate keys and non-standard JSON numbers."""
    def object_pairs(pairs: list[tuple[str, object]]) -> dict:
        result = {}
        for key, value in pairs:
            if key in result:
                raise BundleError(f"Duplicate JSON key in {context}: {key}")
            result[key] = value
        return result

    def constant(value: str) -> None:
        raise BundleError(f"Non-standard JSON number in {context}: {value}")

    try:
        return json.loads(data, object_pairs_hook=object_pairs, parse_constant=constant)
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise BundleError(f"Invalid JSON in {context}: {exc}") from exc


def schema_v1(value: object, context: str) -> dict:
    # JSON Schema and browser JSON parsing treat 1, 1.0 and 1e0 as the same
    # numeric value. A boolean must still never stand in for a version number.
    if not isinstance(value, dict) or type(value.get("schema_version")) not in (int, float) or value["schema_version"] != 1:
        raise BundleError(f"{context} must be an object with schema_version: 1")
    return value


def validate_preview(preview: object, asset_ids: list[str], assets: list[dict] | None = None) -> dict:
    """Validate a portable view recipe, optionally binding it to source assets."""
    preview = schema_v1(preview, "Preview")
    if not PREVIEW_FIELDS <= set(preview) or set(preview) - PREVIEW_FIELDS - PREVIEW_OPTIONAL_FIELDS:
        raise BundleError("Preview fields must match the complete version 1 recipe schema")
    if any(not isinstance(identifier, str) or not ASSET_ID_RE.fullmatch(identifier) for identifier in asset_ids):
        raise BundleError("Preview selections require exact namespaced asset IDs")
    primary, companion = preview["primary_id"], preview["companion_id"]
    if not isinstance(primary, str) or primary not in asset_ids:
        raise BundleError("Preview primary_id must name a selected asset")
    if companion is not None and (not isinstance(companion, str) or companion not in asset_ids or companion == primary):
        raise BundleError("Preview companion_id must name a different selected asset or be null")
    expected_ids = {primary} if companion is None else {primary, companion}
    hashes = preview["stored_sha256"]
    if (not isinstance(hashes, dict) or set(hashes) != expected_ids
            or any(not isinstance(value, str) or not SHA256_RE.fullmatch(value) for value in hashes.values())):
        raise BundleError("Preview stored_sha256 must contain exactly the primary and optional companion PNG digests")
    numeric_fields = [("repeats", 1, 3), ("scale_percent", 5, 150), ("ink_opacity_percent", 0, 100)]
    if "ink_scale_percent" in preview:
        numeric_fields.append(("ink_scale_percent", 25, 400))
    for field, minimum, maximum in numeric_fields:
        value = preview[field]
        if type(value) not in (int, float) or not minimum <= value <= maximum or not math.isfinite(value) or value != int(value):
            raise BundleError(f"Preview {field} must be a finite integer from {minimum} to {maximum}")
    if type(preview["fit_to_viewport"]) is not bool or type(preview["seam_guides"]) is not bool:
        raise BundleError("Preview fit_to_viewport and seam_guides must be booleans")
    if not isinstance(preview["background"], str) or preview["background"] not in ("paper", "white", "dark", "checker"):
        raise BundleError("Preview background must be paper, white, dark or checker")
    colour = preview.get("ink_color")
    if colour is not None and (not isinstance(colour, str) or re.fullmatch(r"#[0-9a-fA-F]{6}", colour) is None):
        raise BundleError("Preview ink_color must be null or a six-digit #RRGGBB colour")
    if assets is not None:
        by_id = {asset["id"]: asset for asset in assets}
        for identifier in expected_ids:
            if identifier not in by_id or hashes[identifier] != by_id[identifier].get("sha256"):
                raise BundleError(f"Preview stored PNG identity differs from selected source: {identifier}")
        if companion is not None:
            modes = [by_id[identifier].get("mode") for identifier in (primary, companion)]
            if tuple(modes) not in (("RGB", "RGBA"), ("RGBA", "RGB")):
                raise BundleError("Preview companions must pair an RGB material with an RGBA ink overlay")
    # Canonical integers make equivalent JSON number spellings deterministic.
    result = {**preview, "schema_version": 1, **{field: int(preview[field]) for field, _, _ in numeric_fields}}
    if "ink_color" in result and colour is not None:
        result["ink_color"] = colour.lower()
    return result


def validate_selection_document(value: object) -> dict:
    """Validate an ID list while retaining optional descriptive/view metadata."""
    value = schema_v1(value, "Selection")
    ids = value.get("asset_ids")
    if not isinstance(ids, list) or not ids or any(not isinstance(item, str) or not item.strip() for item in ids):
        raise BundleError("Selection asset_ids must be a nonempty list of nonempty strings")
    if len(ids) != len(set(ids)):
        raise BundleError("Selection contains duplicate asset IDs")
    result = {**value, "schema_version": 1}
    if "preview" in value:
        result["preview"] = validate_preview(value["preview"], ids)
    return result


def read_selection_document(path: Path) -> dict:
    """Read a browser selection, curated palette, or source-bound preview recipe."""
    try:
        with Path(path).open("rb") as stream:
            data = stream.read(MAX_SELECTION_BYTES + 1)
        if len(data) > MAX_SELECTION_BYTES:
            raise BundleError("Selection file exceeds the 1 MiB limit")
        value = strict_json(data, "selection")
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise BundleError(f"Cannot read selection {path}: {exc}") from exc
    return validate_selection_document(value)


def read_selection(path: Path) -> list[str]:
    """Read just the IDs, retaining the original helper's public return type."""
    return read_selection_document(path)["asset_ids"]


def prepare_selection_metadata(metadata: dict | None, assets: list[dict]) -> dict:
    """Preserve selection order and metadata while binding its IDs to the export."""
    if metadata is None:
        return {"schema_version": 1, "asset_ids": [asset["id"] for asset in assets]}
    try:
        # Snapshot only JSON data; non-finite numbers and Python-only values
        # cannot enter an otherwise valid optional metadata field.
        result = validate_selection_document(strict_json(json_bytes(metadata), "selection metadata"))
    except (TypeError, ValueError, RecursionError) as exc:
        raise BundleError(f"Invalid selection metadata: {exc}") from exc
    try:
        canonical_ids = [resolve_asset(assets, identifier)["id"] for identifier in result["asset_ids"]]
    except CatalogError as exc:
        raise BundleError(f"Selection metadata names an asset outside the export: {exc}") from exc
    if len(canonical_ids) != len(set(canonical_ids)) or set(canonical_ids) != {asset["id"] for asset in assets}:
        raise BundleError("Selection metadata must name exactly the exported assets, once each")
    result["asset_ids"] = canonical_ids
    if "preview" in result:
        result["preview"] = validate_preview(result["preview"], canonical_ids, assets)
    if len(json_bytes(result)) > MAX_SELECTION_BYTES:
        raise BundleError("Selection metadata exceeds the 1 MiB limit")
    return result


def resolve_selection(assets: list[dict], identifiers: list[str]) -> list[dict]:
    """Resolve every requested ID; never silently omit an unknown selection."""
    selected = [resolve_asset(assets, item) for item in identifiers]
    names = [asset["id"] for asset in selected]
    if len(names) != len(set(names)):
        raise BundleError("Selection names the same asset more than once")
    return sorted(selected, key=lambda asset: asset["id"])


def checked_member(name: str) -> str:
    """Make archive entry names safe on POSIX and Windows extractors."""
    path = PurePosixPath(name)
    parts = name.split("/")
    if (not name or any(char in name for char in '\\:<>"|?*') or any(ord(char) < 32 for char in name)
            or path.is_absolute() or any(part in ("", ".", "..") for part in parts)
            or any(part.endswith((" ", ".")) or part.split(".")[0].upper() in WINDOWS_RESERVED for part in parts)):
        raise BundleError(f"Unsafe archive member: {name!r}")
    return path.as_posix()


def checked_source(root: Path, name: str) -> Path:
    """Resolve documentation as well as images without allowing symlink escape."""
    checked_member(name)
    path = root / name
    try:
        resolved = path.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise BundleError(f"Missing bundle source: {name}") from exc
    if not resolved.is_relative_to(root.resolve()) or not resolved.is_file():
        raise BundleError(f"Bundle source escapes the repository or is not a file: {name}")
    return resolved


def collect_provenance_sources(root: Path, assets: list[dict]) -> dict[str, Path]:
    """Return the exact documents an export must retain for selected sources.

    The browser builder uses the same inventory to bind offline folder reads to
    the checked-in catalog. Archive paths include the provenance/ prefix.
    """
    root = Path(root).resolve()
    notes: dict[str, Path] = {}
    for asset in assets:
        pack_path = asset["pack_path"]
        for relative in (f"{pack_path}/catalog.jsonl", f"{pack_path}/README.md", f"{asset['stage']}/readme.md"):
            notes[f"provenance/{relative}"] = checked_source(root, relative)
        original_manifest = root / pack_path / "metadata/source_manifest.json"
        if original_manifest.exists():
            relative = original_manifest.relative_to(root).as_posix()
            notes[f"provenance/{relative}"] = checked_source(root, relative)
        generation_path = asset.get("generation_metadata_path")
        if generation_path is not None:
            source = checked_source(root, generation_path)
            if digest(source.read_bytes()) != asset.get("generation_metadata_sha256"):
                raise BundleError(f"Generation metadata SHA-256 mismatch: {asset['id']}")
            notes[f"provenance/{generation_path}"] = source
        review = asset.get("review")
        if review is not None:
            if not isinstance(review, dict) or not isinstance(review.get("source_path"), str):
                raise BundleError(f"Malformed source-bound review: {asset['id']}")
            review_path = review["source_path"]
            source = checked_source(root, review_path)
            if digest(source.read_bytes()) != review.get("sha256"):
                raise BundleError(f"Review sidecar SHA-256 mismatch: {asset['id']}")
            notes[f"provenance/{review_path}"] = source
    return dict(sorted(notes.items()))


def zip_info(name: str) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(checked_member(name), ZIP_TIMESTAMP)
    info.create_system = 3
    info.external_attr = 0o100644 << 16
    info.compress_type = zipfile.ZIP_DEFLATED
    return info


def bundle_readme(assets: list[dict], include_pat: bool, skipped_pat: list[str], *, has_preview: bool = False) -> bytes:
    patterns = sum(asset.get("pat") is not None for asset in assets) if include_pat else 0
    lines = [
        "# Slopaterial material selection", "",
        f"This bundle contains {len(assets)} original PNG textures and {patterns} reconstructed GIMP PAT files.",
        "PNG files retain their repository paths and bytes. Open them directly as image layers or patterns.", "",
        "## Contents", "",
        "- `catalog.json` describes exactly the selected assets, their stage, source identity and archive paths.",
        "- `manifest.json` records SHA-256 and byte size for every other archive member.",
        "- `selection.json` can be passed back to `tools/export_bundle.py` in a full Slopaterial checkout.",
        "- `provenance/` retains complete source catalogs and pack/stage notes; these catalogs also mention assets outside this selection.",
    ]
    if include_pat:
        lines.append("- `gimp_patterns/` contains reconstructed original PAT files, checked against recorded original digests.")
    if has_preview:
        lines += ["- `selection.json` also retains the source-bound preview recipe. Open it with Open recipe in the gallery of a matching full checkout.",
                  "  Scale, opacity and backdrop are view instructions; the source PNGs are unchanged."]
    lines += [
        "", "## Material status", "",
        "These are 2D colour fills and illustration references, not measured PBR maps.",
        "Rough references remain rough references; medium-quality candidates still require visual assessment at the intended scale.",
        "No production acceptance or new licensing terms are asserted by this export.", "",
        "## GIMP", "",
        "Add a chosen PNG or PAT folder in GIMP Preferences > Folders > Patterns, then refresh the Patterns dialog.",
        "For illustration, put surface textures below line art, use layer masks for shape, and keep transparent ink patterns on separate layers.",
        "Inspect repeated tiles and transparent overlays at the final drawing scale before committing to a fill.", "",
        "GIMP pattern reference: https://docs.gimp.org/3.0/en/gimp-concepts-patterns.html", "",
        "## Verify this archive", "",
        "In a full Slopaterial checkout run:", "",
        "```sh", "python tools/export_bundle.py --verify path/to/this-bundle.zip", "```", "",
        "The manifest verifies internal consistency. To establish origin, also compare the archive SHA-256 or asset hashes with a trusted source.",
    ]
    if skipped_pat:
        lines += ["", "## PNG-only selections", "",
                  "These selected assets have no original PAT manifest; their original PNGs are included without invented PAT provenance:", ""]
        lines.extend(f"- {identifier}" for identifier in skipped_pat)
    return ("\n".join(lines) + "\n").encode("utf-8")


def export_bundle(root: Path, output: Path, assets: list[dict], *, include_pat: bool = False, replace: bool = False,
                  selection_metadata: dict | None = None) -> dict:
    """Validate and publish a ZIP. Failed exports leave existing outputs intact."""
    root = root.resolve()
    output = output.absolute()
    if output.suffix.lower() != ".zip":
        raise BundleError("Output filename must end with .zip")
    if output.is_symlink():
        raise BundleError("Output must not be a symbolic link")
    if output.exists() and (not replace or not output.is_file()):
        raise BundleError(f"Output already exists: {output}; choose another name or use --replace")
    if not assets:
        raise BundleError("No assets match the selection; no archive was written")
    assets = sorted(assets, key=lambda item: item["id"])
    if len({item["id"] for item in assets}) != len(assets):
        raise BundleError("Duplicate assets in bundle selection")
    selection = prepare_selection_metadata(selection_metadata, assets)

    # Only verify chosen PNGs. Searching/exporting a small selection need not
    # decode the full library, and JSON-only operations remain dependency-free.
    originals: dict[str, Path] = {}
    for asset in assets:
        source = safe_asset_path(root, asset["path"])
        if digest(source.read_bytes()) != asset["sha256"]:
            raise BundleError(f"Source SHA-256 mismatch: {asset['id']}")
        originals[asset["path"]] = source

    notes = collect_provenance_sources(root, assets)

    skipped_pat = [asset["id"] for asset in assets if include_pat and asset.get("pat") is None]
    selected_catalog = []
    for asset in assets:
        copy = dict(asset)
        copy["archive_path"] = asset["path"]
        copy["archive_pat_path"] = (
            f"gimp_patterns/{asset['pack']}/{asset['pat']['filename']}"
            if include_pat and asset.get("pat") else None
        )
        selected_catalog.append(copy)
    static = {
        "README.md": bundle_readme(assets, include_pat, skipped_pat, has_preview="preview" in selection),
        "catalog.json": json_bytes({"schema_version": 1, "assets": selected_catalog}),
        "selection.json": json_bytes(selection),
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    temp_name: str | None = None
    records: list[dict] = []
    seen: set[str] = set()
    try:
        with tempfile.NamedTemporaryFile(prefix=f".{output.name}.", suffix=".tmp", dir=output.parent, delete=False) as temporary:
            temp_name = temporary.name
        with zipfile.ZipFile(temp_name, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
            def add(name: str, data: bytes, role: str, asset_id: str | None = None) -> None:
                name = checked_member(name)
                if name.casefold() in seen:
                    raise BundleError(f"Duplicate archive member: {name}")
                seen.add(name.casefold())
                archive.writestr(zip_info(name), data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
                record = {"path": name, "sha256": digest(data), "bytes": len(data), "role": role}
                if asset_id:
                    record["asset_id"] = asset_id
                records.append(record)

            for name, data in sorted(static.items()):
                add(name, data, "metadata")
            for name, source in sorted(notes.items()):
                add(name, source.read_bytes(), "provenance")
            for asset in assets:
                data = originals[asset["path"]].read_bytes()
                if digest(data) != asset["sha256"]:
                    raise BundleError(f"Source changed during export: {asset['id']}")
                add(asset["path"], data, "source_png", asset["id"])
                if include_pat and asset.get("pat"):
                    try:
                        from .pattern_io import build_pat
                    except ImportError:
                        from pattern_io import build_pat
                    pat = asset["pat"]
                    pattern = build_pat(originals[asset["path"]], pat["display_name"])
                    if digest(pattern) != pat["sha256"]:
                        raise BundleError(f"Rebuilt PAT SHA-256 mismatch: {asset['id']}")
                    add(f"gimp_patterns/{asset['pack']}/{pat['filename']}", pattern, "reconstructed_pat", asset["id"])
            manifest = {
                "schema_version": BUNDLE_SCHEMA_VERSION,
                "format": "slopaterial-selection",
                "asset_count": len(assets),
                "pat_count": sum(record["role"] == "reconstructed_pat" for record in records),
                "pat_requested": include_pat,
                "pat_unavailable": skipped_pat,
                "production_approved": False,
                "members": sorted(records, key=lambda row: row["path"]),
            }
            archive.writestr(zip_info("manifest.json"), json_bytes(manifest), compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
        verified = verify_bundle(Path(temp_name))
        if replace:
            os.replace(temp_name, output)
        else:
            # Atomic no-clobber publication, including a destination created
            # while this export was being built. Works on NTFS and POSIX disks.
            os.link(temp_name, output)
            os.unlink(temp_name)
        temp_name = None
        return {**verified, "output": str(output), "sha256": digest(output.read_bytes()), "bytes": output.stat().st_size}
    except FileExistsError as exc:
        raise BundleError(f"Output appeared during export; left untouched: {output}") from exc
    finally:
        if temp_name:
            Path(temp_name).unlink(missing_ok=True)


def verify_bundle(path: Path) -> dict:
    """Verify member inventory and hashes without extracting untrusted paths."""
    try:
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
            infos = archive.infolist()
            sizes = [info.file_size for info in infos]
            if any(size > MAX_MEMBER_BYTES for size in sizes) or sum(sizes) > MAX_BUNDLE_BYTES:
                raise BundleError("Archive exceeds the 64 MiB per member or 1 GiB total verification limit")
            for name in names:
                checked_member(name)
            for info in infos:
                file_type = stat.S_IFMT(info.external_attr >> 16)
                if file_type not in (0, stat.S_IFREG) or info.flag_bits & 0x1:
                    raise BundleError(f"Archive member is not an unencrypted regular file: {info.filename}")
            if len({name.casefold() for name in names}) != len(names):
                raise BundleError("Archive contains duplicate or case-colliding member names")
            if "manifest.json" not in names:
                raise BundleError("Archive does not contain manifest.json")
            if archive.getinfo("manifest.json").file_size > MAX_SELECTION_BYTES:
                raise BundleError("Bundle manifest exceeds 1 MiB")
            manifest = schema_v1(strict_json(archive.read("manifest.json"), "manifest.json"), "Bundle manifest")
            if manifest.get("format") != "slopaterial-selection":
                raise BundleError("Unsupported bundle manifest format")
            records = manifest.get("members")
            if not isinstance(records, list) or not records:
                raise BundleError("Bundle manifest has no members")
            declared: set[str] = set()
            png_count = 0
            pat_count = 0
            for record in records:
                if not isinstance(record, dict) or not isinstance(record.get("path"), str):
                    raise BundleError("Malformed manifest member")
                name = checked_member(record["path"])
                if name == "manifest.json" or name in declared:
                    raise BundleError(f"Duplicate or self-referencing manifest member: {name}")
                declared.add(name)
                role = record.get("role")
                if role not in ("metadata", "provenance", "source_png", "reconstructed_pat"):
                    raise BundleError(f"Unsupported member role: {name}")
                if role in ("source_png", "reconstructed_pat"):
                    if not isinstance(record.get("asset_id"), str) or not record["asset_id"]:
                        raise BundleError(f"Missing asset identity for member: {name}")
                elif "asset_id" in record:
                    raise BundleError(f"Non-asset member has an asset identity: {name}")
                if role == "provenance" and not name.startswith("provenance/"):
                    raise BundleError(f"Provenance member has a non-provenance path: {name}")
                if name not in names:
                    raise BundleError(f"Missing archive member: {name}")
                info = archive.getinfo(name)
                expected_bytes = record.get("bytes")
                if type(expected_bytes) is not int or expected_bytes < 0 or info.file_size != expected_bytes:
                    raise BundleError(f"Member size mismatch: {name}")
                actual = hashlib.sha256()
                with archive.open(name) as member:
                    for chunk in iter(lambda: member.read(1024 * 1024), b""):
                        actual.update(chunk)
                if actual.hexdigest() != record.get("sha256"):
                    raise BundleError(f"Member SHA-256 mismatch: {name}")
                png_count += record.get("role") == "source_png"
                pat_count += record.get("role") == "reconstructed_pat"
            if declared | {"manifest.json"} != set(names):
                raise BundleError("Archive contains members missing from its manifest")
            if (png_count < 1 or type(manifest.get("asset_count")) is not int or type(manifest.get("pat_count")) is not int
                    or png_count != manifest["asset_count"] or pat_count != manifest["pat_count"]):
                raise BundleError("Manifest asset counts do not match archive members")
            if manifest.get("production_approved") is not False:
                raise BundleError("A selection export cannot assert production approval")
            if type(manifest.get("pat_requested")) is not bool:
                raise BundleError("Manifest must record pat_requested as a boolean")
            unavailable = manifest.get("pat_unavailable")
            if not isinstance(unavailable, list) or any(not isinstance(item, str) for item in unavailable) or len(unavailable) != len(set(unavailable)):
                raise BundleError("Manifest pat_unavailable must contain unique asset IDs")
            for metadata_path in ("catalog.json", "selection.json"):
                if metadata_path not in names or archive.getinfo(metadata_path).file_size > MAX_SELECTION_BYTES:
                    raise BundleError(f"Missing or oversized {metadata_path}")
            catalog = schema_v1(strict_json(archive.read("catalog.json"), "catalog.json"), "Catalog")
            selection = validate_selection_document(strict_json(archive.read("selection.json"), "selection.json"))
            if not isinstance(catalog.get("assets"), list) or not isinstance(selection.get("asset_ids"), list):
                raise BundleError("Malformed catalog or selection metadata")
            ids = selection["asset_ids"]
            if any(not isinstance(item, str) for item in ids) or len(ids) != len(set(ids)) or len(ids) != png_count:
                raise BundleError("Selection IDs do not match the asset count")
            by_path = {record["path"]: record for record in records}
            expected_metadata = {"README.md", "catalog.json", "selection.json"}
            if {record["path"] for record in records if record["role"] == "metadata"} != expected_metadata:
                raise BundleError("Metadata roles must match README.md, catalog.json and selection.json")
            catalog_ids = []
            matched_pngs: set[str] = set()
            matched_pats: set[str] = set()
            expected_unavailable: list[str] = []
            source_catalogs: dict[str, dict[str, dict]] = {}
            for asset in catalog["assets"]:
                if not isinstance(asset, dict) or not isinstance(asset.get("id"), str):
                    raise BundleError("Malformed catalog asset")
                catalog_ids.append(asset["id"])
                _verify_asset_provenance(archive, by_path, asset, source_catalogs)
                _verify_asset_review(archive, by_path, asset)
                record = by_path.get(asset.get("archive_path"))
                if (not record or record.get("role") != "source_png" or record.get("asset_id") != asset["id"]
                        or record["sha256"] != asset.get("sha256") or asset.get("path") != asset.get("archive_path")
                        or asset["archive_path"] in matched_pngs):
                    raise BundleError(f"Catalog source does not match manifest: {asset['id']}")
                matched_pngs.add(asset["archive_path"])
                pat_path = asset.get("archive_pat_path")
                pat = asset.get("pat")
                if manifest["pat_requested"] and pat is not None:
                    expected_pat_path = f"gimp_patterns/{asset['pack']}/{pat['filename']}"
                    if pat_path != expected_pat_path:
                        raise BundleError(f"Requested PAT is missing or has an unexpected path: {asset['id']}")
                    record = by_path.get(pat_path)
                    if (not record or record.get("role") != "reconstructed_pat" or record.get("asset_id") != asset["id"]
                            or record["sha256"] != pat.get("sha256") or pat_path in matched_pats):
                        raise BundleError(f"Catalog PAT does not match manifest: {asset['id']}")
                    matched_pats.add(pat_path)
                elif pat_path is not None:
                    raise BundleError(f"Unexpected reconstructed PAT reference: {asset['id']}")
                if manifest["pat_requested"] and pat is None:
                    expected_unavailable.append(asset["id"])
            if len(catalog_ids) != len(ids) or set(catalog_ids) != set(ids):
                raise BundleError("Catalog and selection name different assets")
            if matched_pngs != {record["path"] for record in records if record["role"] == "source_png"}:
                raise BundleError("Manifest contains an unreferenced PNG")
            if matched_pats != {record["path"] for record in records if record["role"] == "reconstructed_pat"}:
                raise BundleError("Manifest contains an unreferenced PAT")
            if sorted(unavailable) != sorted(expected_unavailable):
                raise BundleError("Manifest pat_unavailable does not match the requested selection")
            if "preview" in selection:
                validate_preview(selection["preview"], ids, catalog["assets"])
            return {"asset_count": png_count, "pat_count": pat_count, "member_count": len(names),
                    "preview_preserved": "preview" in selection, "verified": True}
    except (zipfile.BadZipFile, zlib.error, KeyError, TypeError, json.JSONDecodeError, UnicodeError, RuntimeError, NotImplementedError, EOFError) as exc:
        raise BundleError(f"Invalid bundle archive: {exc}") from exc


def _verify_asset_review(archive: zipfile.ZipFile, by_path: dict[str, dict], asset: dict) -> None:
    """Bind optional visual caveats to their exact retained review and PNG."""
    review = asset.get("review")
    if review is None:
        return
    if not isinstance(review, dict) or not isinstance(review.get("source_path"), str):
        raise BundleError(f"Malformed source-bound review: {asset['id']}")
    relative = checked_member(review["source_path"])
    if PurePosixPath(relative).parent.as_posix() != "reviews" or not relative.endswith(".json"):
        raise BundleError(f"Review must name a JSON sidecar in reviews/: {asset['id']}")
    path = f"provenance/{relative}"
    record = by_path.get(path)
    if not record or record["role"] != "provenance" or record["sha256"] != review.get("sha256"):
        raise BundleError(f"Review sidecar is missing or differs from its recorded SHA-256: {asset['id']}")
    if archive.getinfo(path).file_size > MAX_SELECTION_BYTES:
        raise BundleError(f"Review sidecar exceeds 1 MiB: {asset['id']}")
    try:
        document = validate_review_document(strict_json(archive.read(path), path), path)
    except CatalogError as exc:
        raise BundleError(f"Invalid review sidecar: {exc}") from exc
    matching = next((entry for entry in document["assets"] if entry["asset_id"] == asset["id"]), None)
    if matching is None or matching["stored_sha256"] != asset.get("sha256"):
        raise BundleError(f"Review does not identify the selected stored PNG: {asset['id']}")
    expected = {field: value for field, value in document.items() if field != "assets"}
    expected.update(matching)
    expected.update(source_path=relative, sha256=record["sha256"])
    if review != expected:
        raise BundleError(f"Catalog review notes differ from their retained sidecar: {asset['id']}")


def _verify_asset_provenance(archive: zipfile.ZipFile, by_path: dict[str, dict], asset: dict, sources: dict[str, dict[str, dict]]) -> None:
    """Bind normalized selection metadata to the original catalog in the ZIP."""
    identifier = asset["id"]
    if asset.get("production_approved") is not False:
        raise BundleError(f"Catalog asset cannot assert production approval: {identifier}")
    pack, source_id, pack_path = asset.get("pack"), asset.get("source_id"), asset.get("pack_path")
    if not all(isinstance(value, str) and value for value in (pack, source_id, pack_path)):
        raise BundleError(f"Missing pack/source identity: {identifier}")
    checked_member(pack_path)
    if PurePosixPath(pack_path).name != pack or identifier != f"{pack}:{source_id}":
        raise BundleError(f"Inconsistent pack/source identity: {identifier}")
    parts = PurePosixPath(pack_path).parts
    if len(parts) < 2 or parts[0] not in ("roughref", "mediumqual", "heavilyrefined"):
        raise BundleError(f"Unknown maturity path: {identifier}")
    expected_stage = "roughref/somewhatrefined" if parts[:2] == ("roughref", "somewhatrefined") else parts[0]
    if asset.get("stage") != expected_stage:
        raise BundleError(f"Catalog maturity stage does not match source path: {identifier}")
    catalog_path = f"{pack_path}/catalog.jsonl"
    if asset.get("catalog_path") != catalog_path:
        raise BundleError(f"Catalog source path is inconsistent: {identifier}")
    name = f"provenance/{catalog_path}"
    if name not in by_path or by_path[name]["role"] != "provenance":
        raise BundleError(f"Missing original source catalog: {identifier}")
    if name not in sources:
        rows = {}
        for number, line in enumerate(archive.read(name).decode("utf-8").splitlines(), 1):
            if not line.strip():
                continue
            raw = strict_json(line, f"{name}:{number}")
            if not isinstance(raw, dict) or not isinstance(raw.get("id"), str) or raw["id"] in rows:
                raise BundleError(f"Malformed or duplicate source record: {name}:{number}")
            rows[raw["id"]] = raw
        sources[name] = rows
    raw = sources[name].get(source_id)
    if raw is None:
        raise BundleError(f"Selected asset is absent from original source catalog: {identifier}")
    raw_path = raw.get("path")
    if not isinstance(raw_path, str):
        raise BundleError(f"Invalid source path: {identifier}")
    checked_member(raw_path)
    if asset.get("path") != f"{pack_path}/{raw_path}":
        raise BundleError(f"Catalog PNG path differs from source provenance: {identifier}")
    for key in ("quality", "dimensions", "mode"):
        if asset.get(key) != raw.get(key) or key not in asset or key not in raw:
            raise BundleError(f"Catalog {key} differs from source provenance: {identifier}")
    quality = asset["quality"]
    if not isinstance(quality, str) or quality.split(";", 1)[0].strip() not in (expected_stage, expected_stage.rsplit("/", 1)[-1]):
        raise BundleError(f"Catalog quality disagrees with maturity stage: {identifier}")
    for normalized_key, source_key, fallback in (("sha256", "stored_sha256", raw.get("sha256")),
                                                  ("source_sha256", "sha256", None)):
        value = asset.get(normalized_key)
        if not isinstance(value, str) or not SHA256_RE.fullmatch(value) or value != raw.get(source_key, fallback):
            raise BundleError(f"Catalog {normalized_key} differs from source provenance: {identifier}")
    if asset.get("decoded_rgb_sha256") != raw.get("decoded_rgb_sha256"):
        raise BundleError(f"Catalog decoded pixel checksum differs from source provenance: {identifier}")
    generation_fields = ("generation_metadata_path", "generation_metadata_sha256", "prompt_sha256", "generated_at", "generator")
    if any(raw.get(field) is not None for field in generation_fields):
        raw_metadata_path = raw.get("generation_metadata_path")
        if not isinstance(raw_metadata_path, str):
            raise BundleError(f"Invalid generation metadata path: {identifier}")
        checked_member(raw_metadata_path)
        metadata_path = f"{pack_path}/{raw_metadata_path}"
        if asset.get("generation_metadata_path") != metadata_path:
            raise BundleError(f"Generation metadata path differs from source provenance: {identifier}")
        for field in generation_fields[1:]:
            if not isinstance(raw.get(field), str) or not raw[field] or asset.get(field) != raw[field]:
                raise BundleError(f"Catalog {field} differs from source provenance: {identifier}")
        if not SHA256_RE.fullmatch(raw["generation_metadata_sha256"]) or not SHA256_RE.fullmatch(raw["prompt_sha256"]):
            raise BundleError(f"Invalid generation metadata checksum: {identifier}")
        metadata_name = f"provenance/{metadata_path}"
        record = by_path.get(metadata_name)
        if not record or record["role"] != "provenance" or record["sha256"] != raw["generation_metadata_sha256"]:
            raise BundleError(f"Generation metadata is missing or differs from its recorded checksum: {identifier}")
        if archive.getinfo(metadata_name).file_size > MAX_SELECTION_BYTES:
            raise BundleError(f"Generation metadata exceeds 1 MiB: {identifier}")
        metadata = schema_v1(strict_json(archive.read(metadata_name), metadata_name), "Generation metadata")
        generation_records = metadata.get("assets")
        if not isinstance(generation_records, list) or any(not isinstance(item, dict) or not isinstance(item.get("id"), str) for item in generation_records):
            raise BundleError(f"Malformed generation asset records: {identifier}")
        generation_ids = [item["id"] for item in generation_records]
        if len({item.casefold() for item in generation_ids}) != len(generation_ids):
            raise BundleError(f"Duplicate generation asset identities: {identifier}")
        generated = next((item for item in generation_records if item["id"] == source_id), None)
        if generated is None or not isinstance(generated.get("filename"), str) or raw_path != f"source_png/{generated['filename']}":
            raise BundleError(f"Generation record does not identify the source PNG: {identifier}")
        prompt = generated.get("prompt")
        if not isinstance(prompt, str) or not prompt.strip() or digest(prompt.encode("utf-8")) != raw["prompt_sha256"]:
            raise BundleError(f"Generation prompt differs from its recorded checksum: {identifier}")
        for field in ("generated_at", "generator"):
            if generated.get(field) != raw[field]:
                raise BundleError(f"Generation {field} differs from source provenance: {identifier}")
    elif any(asset.get(field) is not None for field in generation_fields):
        raise BundleError(f"Catalog invents generation provenance: {identifier}")
    pat = asset.get("pat")
    pat_fields = ("pat_filename", "pat_display_name", "pat_sha256")
    if any(field in raw for field in pat_fields):
        if not isinstance(pat, dict):
            raise BundleError(f"Catalog has lost original PAT metadata: {identifier}")
        for key, raw_key in zip(("filename", "display_name", "sha256"), pat_fields):
            if pat.get(key) != raw.get(raw_key) or raw_key not in raw:
                raise BundleError(f"Catalog PAT metadata differs from source provenance: {identifier}")
        filename = pat.get("filename")
        if not isinstance(filename, str) or checked_member(filename) != PurePosixPath(filename).name or not filename.lower().endswith(".pat"):
            raise BundleError(f"Invalid source PAT filename: {identifier}")
    elif pat is not None:
        raise BundleError(f"Catalog invents PAT provenance: {identifier}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT, help="Slopaterial repository root")
    parser.add_argument("--output", type=Path, help="New ZIP file to write")
    parser.add_argument("--verify", type=Path, metavar="ZIP", help="Verify an existing bundle without extracting it")
    parser.add_argument("--selection", type=Path, help="Selection JSON downloaded from the gallery")
    parser.add_argument("--id", action="append", default=[], dest="identifiers", help="Asset ID; repeat for several assets")
    parser.add_argument("--query", default="", help="Search all words in descriptive metadata")
    parser.add_argument("--stage", action="append", help="Maturity stage; repeat for an OR filter")
    parser.add_argument("--category", action="append", help="Category; repeat for an OR filter")
    parser.add_argument("--pack", action="append", help="Pack name; repeat for an OR filter")
    parser.add_argument("--include-pat", action="store_true", help="Also reconstruct PATs with recorded original hashes")
    parser.add_argument("--replace", action="store_true", help="Replace an existing output only after the new archive verifies")
    parser.add_argument("--json", action="store_true", help="Print a machine-readable result")
    args = parser.parse_args(argv)
    try:
        selection_options = args.selection or args.identifiers or args.query or args.stage or args.category or args.pack
        if args.verify:
            if args.output or selection_options or args.include_pat or args.replace:
                parser.error("--verify cannot be combined with export options")
            result = verify_bundle(args.verify)
        else:
            if not args.output:
                parser.error("--output is required when exporting")
            if args.selection and args.identifiers:
                parser.error("Use --selection or --id, not both")
            assets = load_catalog(args.root)
            selection_metadata = read_selection_document(args.selection) if args.selection else None
            identifiers = selection_metadata["asset_ids"] if selection_metadata is not None else args.identifiers
            if identifiers:
                if args.query or args.stage or args.category or args.pack:
                    parser.error("Explicit asset selections cannot be combined with search filters")
                chosen = resolve_selection(assets, identifiers)
            else:
                chosen = select_assets(assets, args.query, stages=args.stage, categories=args.category, packs=args.pack)
            result = export_bundle(args.root, args.output, chosen, include_pat=args.include_pat, replace=args.replace,
                                   selection_metadata=selection_metadata)
        if args.json:
            print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        else:
            print(f"PASS: {result['asset_count']} PNGs, {result['pat_count']} PATs, {result['member_count']} archive members verified")
            if "output" in result:
                print(f"{result['output']}\nSHA-256: {result['sha256']}")
        return 0
    except (BundleError, CatalogError, OSError, ValueError, ImportError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
