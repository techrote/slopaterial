"""Explicit source integrity checks, repeat diagnostics, and safe PAT exports.

Validation remains active under ``python -O``. Source images, historical
manifests, and maturity stages are never modified by these tools.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import io
import json
import math
import os
from pathlib import Path, PurePosixPath
import shutil
import sys
import tempfile

if __package__:
    from .catalog import CatalogError, load_catalog, normalize_seam, resolve_asset, safe_asset_path
    from .pattern_io import PatternError, build_pat, parse_pat
else:
    from catalog import CatalogError, load_catalog, normalize_seam, resolve_asset, safe_asset_path
    from pattern_io import PatternError, build_pat, parse_pat

ROOT = Path(__file__).resolve().parents[1]
PACK02 = "material_texture_pack_02"
PACK02_PATH = "mediumqual/material_texture_pack_02"
ORIGINAL_COUNTS = {"material_texture_pack_01": 10, PACK02: 46}
REENCODE_PATH = "roughref/material_texture_pack_01/source_png/seamless_pale_concrete_stone_texture.png"
MANIFEST_FILENAME = "patterns-manifest.json"


class IntegrityError(ValueError):
    """An asset, manifest, or output failed an explicit integrity check."""


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise IntegrityError(message)


def _unique_object(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        _require(key not in result, f"Duplicate JSON object key: {key}")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise IntegrityError(f"Non-standard JSON number in generation metadata: {value}")


def _image_bytes(root: Path, asset: dict) -> tuple[bytes, Path]:
    path = safe_asset_path(root, asset["path"])
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise IntegrityError(f"Cannot read {asset['path']}: {exc}") from exc
    actual = sha256(data)
    _require(actual == asset["sha256"], f"{asset['path']}: PNG SHA-256 mismatch; expected {asset['sha256']}, got {actual}")
    return data, path


def verify_generation_metadata(root: Path, asset: dict) -> bool:
    """Bind a new generated reference to its recorded prompt and source file."""
    fields = ("generation_metadata_path", "generation_metadata_sha256", "prompt_sha256", "generated_at", "generator")
    if not any(asset.get(field) is not None for field in fields):
        return False
    _require(all(isinstance(asset.get(field), str) and asset[field] for field in fields), f"{asset['path']}: generation provenance fields must be provided together")
    relative = asset["generation_metadata_path"]
    path = PurePosixPath(relative)
    _require(not path.is_absolute() and "\\" not in relative and ":" not in relative and not any(part in ("", ".", "..") for part in relative.split("/")), f"{asset['path']}: unsafe generation metadata path")
    source = (root / relative).resolve()
    _require(source.is_relative_to(root.resolve()) and source.is_file(), f"{asset['path']}: generation metadata escapes repository or is missing")
    data = source.read_bytes()
    _require(sha256(data) == asset["generation_metadata_sha256"], f"{asset['path']}: generation metadata SHA-256 mismatch")
    try:
        metadata = json.loads(data.decode("utf-8"), object_pairs_hook=_unique_object, parse_constant=_reject_constant)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise IntegrityError(f"{asset['path']}: invalid generation metadata: {exc}") from exc
    _require(isinstance(metadata, dict) and type(metadata.get("schema_version")) is int and metadata["schema_version"] == 1, f"{asset['path']}: unsupported generation metadata schema")
    records = metadata.get("assets")
    _require(isinstance(records, list) and all(isinstance(record, dict) for record in records), f"{asset['path']}: generation metadata must list asset objects")
    matches = [record for record in records if record.get("id") == asset["source_id"]]
    _require(len(matches) == 1, f"{asset['path']}: generation record is missing or duplicated")
    record = matches[0]
    _require(record.get("filename") == PurePosixPath(asset["path"]).name, f"{asset['path']}: generation record names a different PNG")
    _require(record.get("generator") == asset["generator"] and record.get("generated_at") == asset["generated_at"], f"{asset['path']}: generator or generation date differs from its record")
    prompt = record.get("prompt")
    _require(isinstance(prompt, str) and bool(prompt.strip()), f"{asset['path']}: generation prompt is missing")
    try:
        prompt_data = prompt.encode("utf-8")
    except UnicodeError as exc:
        raise IntegrityError(f"{asset['path']}: generation prompt is not valid UTF-8") from exc
    _require(sha256(prompt_data) == asset["prompt_sha256"], f"{asset['path']}: generation prompt SHA-256 mismatch")
    return True


def verify_asset(root: Path, asset: dict) -> dict:
    """Check stored PNG bytes, decoded shape/mode, and lossless provenance."""
    from PIL import Image, UnidentifiedImageError

    data, _ = _image_bytes(root, asset)
    try:
        with Image.open(io.BytesIO(data)) as image:
            _require(image.format == "PNG", f"{asset['path']}: source must be a PNG")
            _require(list(image.size) == asset["dimensions"], f"{asset['path']}: image dimensions differ from catalog")
            _require(image.mode == asset["mode"], f"{asset['path']}: image mode differs from catalog")
            image.load()
            decoded = asset.get("decoded_rgb_sha256")
            if decoded is not None:
                _require(image.mode == "RGB", f"{asset['path']}: decoded RGB provenance requires RGB pixels")
                _require(sha256(image.tobytes()) == decoded, f"{asset['path']}: decoded RGB SHA-256 mismatch")
                _require(asset["source_sha256"] != asset["sha256"], f"{asset['path']}: redundant lossless re-encode exception")
            else:
                _require(asset["source_sha256"] == asset["sha256"], f"{asset['path']}: changed source bytes require decoded pixel provenance")
    except (OSError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
        raise IntegrityError(f"{asset['path']}: cannot decode PNG: {exc}") from exc
    generation_verified = verify_generation_metadata(Path(root).resolve(), asset)
    return {
        "id": asset["id"], "path": asset["path"], "bytes": len(data),
        "sha256": asset["sha256"], "source_sha256": asset["source_sha256"],
        "dimensions": asset["dimensions"], "mode": asset["mode"],
        "source_byte_identical": asset["sha256"] == asset["source_sha256"],
        "decoded_rgb_sha256": asset.get("decoded_rgb_sha256"),
        "generation_metadata_verified": generation_verified,
    }


def verify_source_manifest(root: Path, assets: list[dict]) -> None:
    """Cross-check Pack 02 against its retained, independent source manifest."""
    relative = f"{PACK02_PATH}/metadata/source_manifest.json"
    path = (root / relative).resolve()
    _require(path.is_relative_to(root.resolve()), f"{relative}: manifest escapes repository")
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_object)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise IntegrityError(f"Cannot read {relative}: {exc}") from exc
    _require(isinstance(manifest, dict), f"{relative}: expected an object")
    for field, expected in (("total", 46), ("surface_count", 34), ("pattern_count", 12), ("tile_size_px", 1024)):
        _require(manifest.get(field) == expected, f"{relative}: {field} must remain {expected}")
    textures = manifest.get("textures")
    _require(isinstance(textures, list) and len(textures) == 46, f"{relative}: expected 46 source records")
    records = {}
    for record in textures:
        _require(isinstance(record, dict) and isinstance(record.get("name"), str), f"{relative}: invalid source record")
        _require(record["name"] not in records, f"{relative}: duplicate source record {record['name']}")
        records[record["name"]] = record
    selected = [asset for asset in assets if asset["pack"] == PACK02]
    _require(set(records) == {asset["source_id"] for asset in selected}, f"{relative}: source IDs differ from catalog")
    for asset in selected:
        record = records[asset["source_id"]]
        prefix = f"{relative}: {asset['source_id']}"
        _require(isinstance(asset.get("pat"), dict), f"{prefix}: original PAT metadata is missing")
        _require(isinstance(record.get("png"), str) and isinstance(record.get("pat"), str), f"{prefix}: source PNG and PAT paths must be strings")
        category = "fill_patterns" if record.get("category") == "fill" else record.get("category")
        for label, actual, expected in (
            ("category", category, asset["category"]),
            ("kind", record.get("kind"), asset["kind"]),
            ("dimensions", record.get("size"), asset["dimensions"]),
            ("base_rgb", record.get("base_rgb"), asset["base_rgb"]),
            ("PNG filename", PurePosixPath(record.get("png", "")).name, PurePosixPath(asset["path"]).name),
            ("PAT filename", PurePosixPath(record.get("pat", "")).name, asset["pat"]["filename"]),
        ):
            _require(actual == expected, f"{prefix}: {label} differs from catalog")
        try:
            metrics = normalize_seam(record.get("metrics"), asset["stage"])
        except (CatalogError, TypeError) as exc:
            raise IntegrityError(f"{prefix}: invalid seam metrics: {exc}") from exc
        for name in ("left_right_mae", "top_bottom_mae", "mean_interior_left_right", "mean_interior_top_bottom", "left_right_ratio", "top_bottom_ratio"):
            _require(metrics[name] == asset["seam"][name], f"{prefix}: {name} differs from catalog")


def verify_sources(root: Path = ROOT, assets: list[dict] | None = None) -> dict:
    """Verify the complete imported collection while permitting future packs."""
    root = Path(root).resolve()
    assets = load_catalog(root) if assets is None else assets
    counts = Counter(asset["pack"] for asset in assets)
    for pack, expected in ORIGINAL_COUNTS.items():
        _require(counts[pack] == expected, f"{pack}: expected {expected} imported source records, got {counts[pack]}")
    original = [asset for asset in assets if asset["pack"] in ORIGINAL_COUNTS]
    reencoded = [asset["path"] for asset in original if asset.get("decoded_rgb_sha256") is not None]
    _require(reencoded == [REENCODE_PATH], "Original collection must retain exactly its recorded pale-concrete re-encode exception")
    records = [verify_asset(root, asset) for asset in assets]
    verify_source_manifest(root, assets)
    return {
        "status": "pass", "count": len(records), "pack_counts": dict(sorted(counts.items())),
        "source_byte_identical": sum(record["source_byte_identical"] for record in records),
        "lossless_reencodes": sum(not record["source_byte_identical"] for record in records),
        "source_manifest_verified": True, "assets": records,
    }


def seam_metrics(pixels) -> dict:
    """Measure neighbour continuity in byte-value units; no quality grade."""
    import numpy as np

    values = np.asarray(pixels, dtype=np.float64)
    _require(values.ndim in (2, 3) and min(values.shape[:2]) >= 2, "Seam diagnostics require an image at least 2 by 2 pixels")
    _require(bool(np.isfinite(values).all()), "Seam diagnostics require finite pixel values")
    left_right = float(np.abs(values[:, 0] - values[:, -1]).mean())
    top_bottom = float(np.abs(values[0] - values[-1]).mean())
    interior_lr = float(np.abs(values[:, 1:] - values[:, :-1]).mean())
    interior_tb = float(np.abs(values[1:] - values[:-1]).mean())
    return {
        "left_right_mae": left_right, "top_bottom_mae": top_bottom,
        "mean_interior_left_right": interior_lr, "mean_interior_top_bottom": interior_tb,
        "left_right_ratio": left_right / max(interior_lr, 1.0),
        "top_bottom_ratio": top_bottom / max(interior_tb, 1.0),
    }


def visible_seam_metrics(image) -> dict:
    """Check alpha artwork over black and white without hidden-RGB artifacts."""
    import numpy as np

    if image.mode != "RGBA":
        return {"opaque": seam_metrics(image)}
    values = np.asarray(image, dtype=np.float64)
    alpha = values[:, :, 3:4] / 255.0
    premultiplied = values[:, :, :3] * alpha
    return {
        "over_black": seam_metrics(premultiplied),
        "over_white": seam_metrics(premultiplied + 255.0 * (1.0 - alpha)),
    }


def verify_seams(root: Path = ROOT, assets: list[dict] | None = None, max_ratio: float = 3.0) -> dict:
    """Recheck Pack 02 recorded metrics and alpha-aware visible repeats.

    Numerical continuity is a diagnostic, not proof of visual seamlessness.
    """
    from PIL import Image

    _require(type(max_ratio) in (int, float) and math.isfinite(max_ratio) and max_ratio > 0, "Maximum seam ratio must be finite and positive")
    root = Path(root).resolve()
    assets = load_catalog(root) if assets is None else assets
    selected = [asset for asset in assets if asset["pack"] == PACK02]
    _require(len(selected) == 46, "Pack 02 repeat verification requires all 46 original records")
    verify_source_manifest(root, assets)
    records = []
    for asset in selected:
        verify_asset(root, asset)
        data, _ = _image_bytes(root, asset)
        with Image.open(io.BytesIO(data)) as image:
            raw = seam_metrics(image)
            visible = visible_seam_metrics(image)
        for name, actual in raw.items():
            tolerance = 0.00051 if name.endswith("ratio") else 0.000051
            _require(abs(actual - asset["seam"][name]) <= tolerance, f"{asset['path']}: measured {name} differs from recorded rounded metric")
        for background, metrics in {"raw": raw, **visible}.items():
            ratio = max(metrics["left_right_ratio"], metrics["top_bottom_ratio"])
            _require(ratio <= max_ratio, f"{asset['path']}: {background} seam ratio {ratio:.4f} exceeds {max_ratio:g}")
        records.append({"id": asset["id"], "path": asset["path"], "raw": raw, "visible": visible})
    return {"status": "pass", "count": len(records), "max_ratio": max_ratio, "production_approved": False, "assets": records}


def _safe_filename(filename: str) -> str:
    _require(isinstance(filename, str) and filename.endswith(".pat"), "PAT filename must end in .pat")
    _require(PurePosixPath(filename).name == filename and "\\" not in filename and ":" not in filename and "\0" not in filename, f"Unsafe PAT filename: {filename!r}")
    _require(not any(ord(char) < 32 or char in '<>"|?*' for char in filename), f"Unsafe PAT filename: {filename!r}")
    _require(not filename.startswith(".") and filename.rstrip(" .") == filename, f"Unsafe PAT filename: {filename!r}")
    reserved = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
    _require(filename.split(".")[0].upper() not in reserved, f"Reserved Windows PAT filename: {filename!r}")
    return filename


def _output_directory(root: Path, output: Path) -> Path:
    output = Path(output).expanduser().absolute()
    _require(not output.is_symlink(), f"Output directory must not be a symbolic link: {output}")
    output = output.resolve()
    for protected in ("roughref", "mediumqual", "heavilyrefined", ".git"):
        _require(not output.is_relative_to((root / protected).resolve()), f"Output must not be inside source or Git data: {output}")
    _require(not output.exists() or output.is_dir(), f"Output path is not a directory: {output}")
    return output


def _destination_state(destination: Path, digest: str, replace: bool, verify_only: bool) -> str:
    _require(not destination.is_symlink(), f"Refusing symbolic-link output: {destination}")
    if destination.exists():
        _require(destination.is_file(), f"Output is not a regular file: {destination}")
        if sha256(destination.read_bytes()) == digest:
            return "reused"
        _require(replace and not verify_only, f"Output differs; preserved existing file (use --replace deliberately): {destination}")
        return "replaced"
    _require(not verify_only, f"Expected output is missing: {destination}")
    return "created"


def _publish_file(source: Path, destination: Path, digest: str, replace: bool) -> str:
    """Publish one complete file; default creation cannot overwrite a racer."""
    state = _destination_state(destination, digest, replace, False)
    if state == "reused":
        return state
    descriptor, temporary_name = tempfile.mkstemp(prefix=".slopaterial-", dir=destination.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as target, source.open("rb") as original:
            shutil.copyfileobj(original, target)
            target.flush()
            os.fsync(target.fileno())
        if replace:
            _require(not destination.is_symlink(), f"Refusing symbolic-link output: {destination}")
            os.replace(temporary, destination)
        else:
            try:
                os.link(temporary, destination)
            except FileExistsError:
                state = _destination_state(destination, digest, False, False)
        return state
    finally:
        temporary.unlink(missing_ok=True)


def export_patterns(root: Path, output: Path, assets: list[dict], *, replace: bool = False, dry_run: bool = False, verify_only: bool = False) -> dict:
    """Preflight a selection and export exact originals without silent loss.

    All source hashes and destinations are checked before publishing anything.
    Writes are individually atomic. A storage failure can leave a partial
    collection, which a rerun safely completes. The manifest is written last.
    """
    _require(not (dry_run and verify_only), "Choose either dry-run or verification-only mode")
    _require(bool(assets), "No patterns selected")
    root = Path(root).resolve()
    output = _output_directory(root, Path(output))
    files = []
    names = set()
    with tempfile.TemporaryDirectory(prefix="slopaterial-pat-") as temporary:
        staging = Path(temporary)
        for asset in sorted(assets, key=lambda item: item["id"]):
            pat = asset.get("pat")
            _require(isinstance(pat, dict), f"{asset['id']}: no original PAT manifest exists")
            filename = _safe_filename(pat["filename"])
            _require(filename.casefold() not in names, f"Duplicate PAT output filename: {filename}")
            names.add(filename.casefold())
            verify_asset(root, asset)
            data = build_pat(safe_asset_path(root, asset["path"]), pat["display_name"])
            digest = sha256(data)
            _require(digest == pat["sha256"], f"{asset['id']}: rebuilt PAT differs from original SHA-256")
            parsed = parse_pat(data)
            _require([parsed["width"], parsed["height"]] == asset["dimensions"] and parsed["channels"] == 4, f"{asset['id']}: PAT header differs from source")
            (staging / filename).write_bytes(data)
            files.append({
                "id": asset["id"], "source_path": asset["path"],
                "source_sha256": asset["source_sha256"], "stored_png_sha256": asset["sha256"],
                "filename": filename, "sha256": digest, "bytes": len(data),
                "dimensions": asset["dimensions"], "display_name": pat["display_name"],
            })
        manifest = {"schema_version": 1, "format": "gimp-pat-v1-rgba", "count": len(files), "assets": files}
        manifest_data = (json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
        (staging / MANIFEST_FILENAME).write_bytes(manifest_data)
        outputs = [(record["filename"], record["sha256"]) for record in files]
        outputs.append((MANIFEST_FILENAME, sha256(manifest_data)))
        existing = {path.name.casefold(): path.name for path in output.iterdir()} if output.is_dir() else {}
        for filename, _ in outputs:
            _require(existing.get(filename.casefold(), filename) == filename, f"Output has a case-insensitive filename collision: {filename}")
        states = [_destination_state(output / filename, digest, replace, verify_only) for filename, digest in outputs]
        if not dry_run and not verify_only:
            output.mkdir(parents=True, exist_ok=True)
            _require(not output.is_symlink(), f"Output directory became a symbolic link: {output}")
            states = [_publish_file(staging / filename, output / filename, digest, replace) for filename, digest in outputs]
    counts = Counter(states)
    return {
        "status": "pass", "mode": "dry-run" if dry_run else "verify" if verify_only else "export",
        "count": len(files), "output": str(output), "manifest": MANIFEST_FILENAME,
        "files_created": counts["created"], "files_reused": counts["reused"], "files_replaced": counts["replaced"],
        "assets": files,
    }


def _select_patterns(assets: list[dict], ids: list[str] | None, categories: list[str] | None) -> list[dict]:
    if ids:
        selected_ids = {resolve_asset(assets, identifier)["id"] for identifier in ids}
        candidates = [asset for asset in assets if asset["id"] in selected_ids]
        for asset in candidates:
            _require(asset.get("pat") is not None, f"{asset['id']}: no original PAT manifest exists")
    else:
        candidates = [asset for asset in assets if asset.get("pat") is not None]
    if categories:
        missing = sorted(set(categories) - {asset["category"] for asset in candidates})
        _require(not missing, f"Unknown or empty PAT category(s): {', '.join(missing)}")
        candidates = [asset for asset in candidates if asset["category"] in categories]
    _require(bool(candidates), "No patterns matched the selection")
    return candidates


def verification_main(kind: str, argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify material source integrity" if kind == "sources" else "Verify Pack 02 recorded and visible repeat metrics")
    parser.add_argument("--root", type=Path, default=ROOT, help="Repository root (default: this checkout)")
    parser.add_argument("--json", action="store_true", help="Print one machine-readable JSON report")
    if kind == "seams":
        parser.add_argument("--max-ratio", type=float, default=3.0, help="Maximum cross-edge / interior diagnostic ratio (default: 3)")
    args = parser.parse_args(argv)
    try:
        report = verify_sources(args.root) if kind == "sources" else verify_seams(args.root, max_ratio=args.max_ratio)
    except (ValueError, OSError) as exc:
        if args.json:
            print(json.dumps({"status": "fail", "error": str(exc)}, ensure_ascii=False))
        else:
            print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        for record in report["assets"]:
            print("PASS", record["path"])
        if kind == "sources":
            print(f"PASS: {report['count']} PNG sources; {report['source_byte_identical']} byte-identical originals, {report['lossless_reencodes']} verified lossless re-encode; source manifest consistent")
        else:
            print(f"PASS: {report['count']} Pack 02 repeats; recorded and alpha-aware visible seams verified (ratio <= {report['max_ratio']:g})")
            print("Numeric repeat checks do not imply production acceptance.")
    return 0


def patterns_main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Rebuild exact original Pack 02 GIMP patterns with source and output hash validation")
    parser.add_argument("--root", type=Path, default=ROOT, help="Repository root (default: this checkout)")
    parser.add_argument("--output", type=Path, default=Path("exported_PAT"), help="Destination directory (default: exported_PAT)")
    parser.add_argument("--id", action="append", dest="ids", help="Asset ID to export; repeat for multiple IDs")
    parser.add_argument("--category", action="append", dest="categories", help="Category to export; repeat for multiple categories")
    parser.add_argument("--replace", action="store_true", help="Deliberately replace changed outputs; unchanged files are reused")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="Validate and plan without creating an output directory")
    mode.add_argument("--verify-only", action="store_true", help="Validate existing patterns and export manifest without writing")
    parser.add_argument("--json", action="store_true", help="Print one machine-readable JSON report")
    args = parser.parse_args(argv)
    try:
        assets = _select_patterns(load_catalog(args.root), args.ids, args.categories)
        report = export_patterns(args.root, args.output, assets, replace=args.replace, dry_run=args.dry_run, verify_only=args.verify_only)
    except (ValueError, OSError) as exc:
        if args.json:
            print(json.dumps({"status": "fail", "error": str(exc)}, ensure_ascii=False))
        else:
            print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(f"PASS: {report['count']} exact original patterns; mode={report['mode']}; output={report['output']}")
        print(f"Files including manifest: {report['files_created']} new, {report['files_reused']} unchanged, {report['files_replaced']} replaced")
    return 0
