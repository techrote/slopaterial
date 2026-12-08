#!/usr/bin/env python3
"""Catalog a new rough-reference pack without changing any source image.

Read PACK/metadata/generation.json and the complete PACK/source_png inventory.
Default publication creates PACK/catalog.jsonl only when it does not exist.
Use --check to confirm reproducibility or --replace for an explicit update.
"""
from __future__ import annotations

import argparse
from datetime import date, datetime
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import sys
import tempfile

if __package__:
    from .material_pipeline import seam_metrics
else:
    from material_pipeline import seam_metrics

ROOT = Path(__file__).resolve().parents[1]
IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*\Z")
ORIGINAL_PACKS = {"material_texture_pack_01", "material_texture_pack_02"}
RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
MAX_METADATA_BYTES = 16 * 1024 * 1024


class ReferencePackError(ValueError):
    """A generation record or source inventory is incomplete or inconsistent."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ReferencePackError(message)


def _text(value: object, field: str, *, multiline: bool = False) -> str:
    _require(isinstance(value, str) and bool(value.strip()), f"{field} must be non-empty text")
    _require(not any(ord(char) < 32 and not (multiline and char in "\n\r\t") for char in value), f"{field} contains a control character")
    try:
        value.encode("utf-8")
    except UnicodeError as exc:
        raise ReferencePackError(f"{field} must be valid UTF-8 text") from exc
    return value


def _identifier(value: object, field: str) -> str:
    value = _text(value, field)
    _require(bool(IDENTIFIER.fullmatch(value)), f"{field} must be an ASCII identifier")
    _require(value.split(".")[0].upper() not in RESERVED and not value.endswith("."), f"{field} is not portable on Windows")
    return value


def _unique_object(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        _require(key not in result, f"Duplicate JSON object key: {key}")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise ReferencePackError(f"Non-standard JSON number in generation metadata: {value}")


def _pack_directory(root: Path, pack_path: str | Path) -> tuple[Path, str]:
    value = pack_path.as_posix() if isinstance(pack_path, Path) else str(pack_path)
    path = PurePosixPath(value)
    _require("\\" not in value and ":" not in value and value.split("/") == list(path.parts), "Pack must be a canonical repository-relative path")
    _require(len(path.parts) == 2 and path.parts[0] == "roughref", "New reference packs must be direct children of roughref/")
    _identifier(path.name, "Pack name")
    _require(path.name.casefold() not in ORIGINAL_PACKS | {"somewhatrefined"}, "Original packs and refinement folders cannot be rebuilt by this importer")
    directory = root.joinpath(*path.parts)
    _require(not directory.is_symlink(), "Pack directory must not be a symbolic link")
    resolved = directory.resolve()
    _require(resolved.is_relative_to(root.resolve()) and resolved.is_dir(), "Pack directory is missing or escapes the repository")
    _require((root / "roughref").resolve() == (root / "roughref").absolute(), "roughref/ must not redirect through a symbolic link")
    return resolved, path.as_posix()


def _input_file(pack: Path, relative: str) -> Path:
    candidate = pack / relative
    _require(not candidate.is_symlink(), f"Input must not be a symbolic link: {relative}")
    try:
        resolved = candidate.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise ReferencePackError(f"Missing input: {relative}") from exc
    _require(resolved.is_relative_to(pack) and resolved.is_file(), f"Input escapes its pack or is not a file: {relative}")
    return resolved


def _timestamp(value: object, field: str) -> str:
    value = _text(value, field)
    try:
        if len(value) == 10:
            parsed = date.fromisoformat(value)
            _require(parsed.isoformat() == value, f"{field} must use YYYY-MM-DD")
        else:
            datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ReferencePackError(f"{field} must be an ISO date or timestamp") from exc
    return value


def _generation_metadata(pack: Path) -> tuple[dict, str]:
    path = _input_file(pack, "metadata/generation.json")
    _require(path.stat().st_size <= MAX_METADATA_BYTES, "Generation metadata exceeds the 16 MiB limit")
    try:
        data = path.read_bytes()
        metadata = json.loads(data.decode("utf-8"), object_pairs_hook=_unique_object, parse_constant=_reject_constant)
    except (OSError, UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ReferencePackError(f"Cannot read generation metadata: {exc}") from exc
    _require(isinstance(metadata, dict) and type(metadata.get("schema_version")) is int and metadata["schema_version"] == 1, "Generation metadata requires schema_version: 1")
    _text(metadata.get("title"), "title")
    _text(metadata.get("tool"), "tool")
    _timestamp(metadata.get("generation_date"), "generation_date")
    status = _text(metadata.get("asset_status"), "asset_status")
    _require(status.split(";", 1)[0].strip() == "roughref", "Generation metadata asset_status must start with roughref")
    _require(isinstance(metadata.get("assets"), list) and bool(metadata["assets"]), "Generation metadata must list at least one asset")
    return metadata, hashlib.sha256(data).hexdigest()


def _record_fields(record: object) -> dict:
    _require(isinstance(record, dict), "Each generation asset must be an object")
    identifier = _identifier(record.get("id"), "Asset id")
    filename = _identifier(record.get("filename"), f"{identifier} filename")
    _require(filename.lower().endswith(".png"), f"{identifier}: filename must end in .png")
    fields = {
        "id": identifier, "filename": filename,
        "category": _identifier(record.get("category"), f"{identifier} category"),
        "kind": _identifier(record.get("kind"), f"{identifier} kind"),
        "description": _text(record.get("description"), f"{identifier} description"),
        "prompt": _text(record.get("prompt"), f"{identifier} prompt", multiline=True),
        "generated_at": _timestamp(record.get("generated_at"), f"{identifier} generated_at"),
        "generator": _text(record.get("generator"), f"{identifier} generator"),
    }
    tags = record.get("tags")
    _require(isinstance(tags, list), f"{identifier}: tags must be a list")
    fields["tags"] = sorted({_text(tag, f"{identifier} tag") for tag in tags} | {"reference", "not-verified-seamless", "2d-material"}, key=str.casefold)
    return fields


def _pixel_record(pack: Path, record: dict) -> dict:
    from PIL import Image, UnidentifiedImageError
    import numpy as np

    relative = f"source_png/{record['filename']}"
    path = _input_file(pack, relative)
    data = path.read_bytes()
    try:
        with Image.open(io.BytesIO(data)) as image:
            _require(image.format == "PNG" and getattr(image, "n_frames", 1) == 1, f"{relative}: expected one static PNG image")
            _require(image.mode in ("RGB", "RGBA"), f"{relative}: expected RGB or RGBA; importer does not convert images")
            _require(min(image.size) >= 2, f"{relative}: repeat diagnostics require at least 2 by 2 pixels")
            image.load()
            pixels = np.asarray(image, dtype=np.float64)
            metrics = seam_metrics(pixels)
            if image.mode == "RGBA":
                alpha = pixels[:, :, 3]
                weight = float(alpha.sum())
                mean = (pixels[:, :, :3] * alpha[:, :, None]).sum(axis=(0, 1)) / weight if weight else None
            else:
                mean = pixels.mean(axis=(0, 1))
            base_rgb = [int(round(float(channel))) for channel in mean] if mean is not None else None
            return {
                "path": relative, "dimensions": list(image.size), "mode": image.mode,
                "base_rgb_approx": base_rgb, "sha256": hashlib.sha256(data).hexdigest(),
                "seam": {
                    "seam_horizontal": round(metrics["left_right_mae"], 4),
                    "seam_vertical": round(metrics["top_bottom_mae"], 4),
                    "mean_interior_horizontal": round(metrics["mean_interior_left_right"], 4),
                    "mean_interior_vertical": round(metrics["mean_interior_top_bottom"], 4),
                    "seam_ratio_h": round(metrics["left_right_ratio"], 3),
                    "seam_ratio_v": round(metrics["top_bottom_ratio"], 3),
                },
            }
    except (OSError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
        raise ReferencePackError(f"Cannot decode {relative}: {exc}") from exc


def build_reference_catalog(root: Path, pack_path: str | Path) -> list[dict]:
    """Read exact originals and return deterministic rough-reference rows."""
    root = Path(root).resolve()
    pack, _ = _pack_directory(root, pack_path)
    metadata, metadata_sha = _generation_metadata(pack)
    numbered = re.fullmatch(r"material_texture_pack_(\d+)", pack.name)
    pack_title = f"Texture Pack {numbered.group(1)} — {metadata['title']}" if numbered else metadata["title"]
    records = [_record_fields(record) for record in metadata["assets"]]
    for field in ("id", "filename"):
        values = [record[field].casefold() for record in records]
        _require(len(values) == len(set(values)), f"Generation metadata contains duplicate or case-colliding {field} values")
    source = pack / "source_png"
    _require(source.is_dir() and not source.is_symlink() and source.resolve().is_relative_to(pack), "source_png must be a real directory inside the pack")
    expected = {record["filename"] for record in records}
    actual = {path.name for path in source.iterdir()}
    missing, unlisted = expected - actual, actual - expected
    _require(not missing, f"Missing source PNGs: {', '.join(sorted(missing))}")
    _require(not unlisted, f"Unlisted files in source_png: {', '.join(sorted(unlisted))}")
    rows = []
    for record in sorted(records, key=lambda item: item["id"].casefold()):
        pixel_record = _pixel_record(pack, record)
        rows.append({
            "id": record["id"], "category": record["category"], "kind": record["kind"],
            "description": record["description"], "tags": record["tags"], **pixel_record,
            "pack_title": pack_title,
            "quality": "roughref; generated reference; not approved for production",
            "provenance": f"{record['generator']}; {metadata['title']}; generated {record['generated_at']}. Prompt and generation record: metadata/generation.json (SHA-256 {metadata_sha}). Unmeasured 2D material reference.",
            "generation_metadata_path": "metadata/generation.json",
            "generation_metadata_sha256": metadata_sha,
            "prompt_sha256": hashlib.sha256(record["prompt"].encode("utf-8")).hexdigest(),
            "generated_at": record["generated_at"], "generator": record["generator"],
        })
    return rows


def render_catalog(rows: list[dict]) -> bytes:
    return ("\n".join(json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False) for row in rows) + "\n").encode("utf-8")


def catalog_reference_pack(root: Path, pack_path: str | Path, *, check: bool = False, replace: bool = False) -> dict:
    """Create, explicitly replace, or verify a fixed catalog.jsonl destination."""
    _require(not (check and replace), "Choose either --check or --replace")
    root = Path(root).resolve()
    pack, relative = _pack_directory(root, pack_path)
    destination = pack / "catalog.jsonl"
    _require(not destination.is_symlink(), "Catalog output must not be a symbolic link")
    _require(not destination.exists() or destination.is_file(), "Catalog output is not a regular file")
    if destination.exists() and not (check or replace):
        raise ReferencePackError("Catalog already exists; use --check to verify it or --replace for an explicit update")
    rows = build_reference_catalog(root, pack_path)
    data = render_catalog(rows)
    if check:
        _require(destination.is_file(), "Catalog is missing; create it before using --check")
        _require(destination.read_bytes() == data, "Catalog differs from the source images or generation metadata; no files changed")
        mode = "checked"
    else:
        existing = destination.exists()
        descriptor, name = tempfile.mkstemp(prefix=".catalog-", suffix=".tmp", dir=pack)
        temporary = Path(name)
        try:
            with os.fdopen(descriptor, "wb") as target:
                target.write(data)
                target.flush()
                os.fsync(target.fileno())
            _require(not destination.is_symlink(), "Catalog output became a symbolic link")
            if replace:
                os.replace(temporary, destination)
            else:
                try:
                    os.link(temporary, destination)
                except FileExistsError as exc:
                    raise ReferencePackError("Catalog appeared during generation; existing file preserved") from exc
            mode = "replaced" if existing else "created"
        finally:
            temporary.unlink(missing_ok=True)
    return {"status": "pass", "mode": mode, "pack": relative, "count": len(rows), "catalog": f"{relative}/catalog.jsonl", "sha256": hashlib.sha256(data).hexdigest(), "generation_metadata_sha256": rows[0]["generation_metadata_sha256"]}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pack", help="New pack path such as roughref/material_texture_pack_03")
    parser.add_argument("--root", type=Path, default=ROOT, help="Repository root (default: this checkout)")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="Verify exact existing catalog bytes without writing")
    mode.add_argument("--replace", action="store_true", help="Deliberately update the generated catalog")
    parser.add_argument("--json", action="store_true", help="Print a machine-readable result")
    args = parser.parse_args(argv)
    try:
        result = catalog_reference_pack(args.root, args.pack, check=args.check, replace=args.replace)
    except (ValueError, OSError, ImportError) as exc:
        if args.json:
            print(json.dumps({"status": "fail", "error": str(exc)}, ensure_ascii=False))
        else:
            print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    else:
        print(f"PASS: {result['mode']} {result['catalog']} with {result['count']} rough references")
        print(f"SHA-256: {result['sha256']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
