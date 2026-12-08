#!/usr/bin/env python3
"""Search, inspect and export Slopaterial's source catalogs using Python alone.

The JSONL beside each pack remains authoritative. This module normalizes the
two historical formats without changing PNGs or treating a maturity label as
production acceptance. It deliberately does not decode images or verify their
bytes; use tools/material_pipeline.py for those more expensive checks.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import date
import hashlib
import json
import math
import os
from pathlib import Path, PurePosixPath
import re
import shlex
import sys
import tempfile
import unicodedata
from typing import Iterable, Sequence

if __package__:
    from .color_match import ColorMatchError, rank_by_color
else:
    from color_match import ColorMatchError, rank_by_color


DEFAULT_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_VERSION = 1
MAX_REVIEW_BYTES = 1024 * 1024
MAX_SELECTION_BYTES = 1024 * 1024
MAX_SELECTION_ASSETS = 10000
STAGES = ("roughref", "roughref/somewhatrefined", "mediumqual", "heavilyrefined")
_HEX256 = re.compile(r"[0-9a-f]{64}\Z")
_IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*\Z")
_WINDOWS_RESERVED = {"CON", "PRN", "AUX", "NUL"} | {f"{prefix}{number}" for prefix in ("COM", "LPT") for number in range(1, 10)}
_PACK_METADATA = {
    "material_texture_pack_01": {
        "title": "Texture Pack 01",
        "provenance": "ChatGPT-assisted image-generation outputs from Techrote IO texture session, 2026-11-07",
        "assessment": "unverified-reference",
        "expected_count": 10,
    },
    "material_texture_pack_02": {
        "title": "Texture Pack 02",
        "provenance": "Algorithmically generated periodic 2D texture illustrations following the Techrote IO line-art material brief, 2026-11-07; not measured material captures",
        "assessment": "periodic-candidate",
        "expected_count": 46,
    },
}

# These are small, explicit spelling/material aliases, not an embedding model.
# The original words still score above an alias match.
_SYNONYM_GROUPS = (
    ("aluminium", "aluminum"),
    ("grey", "gray"),
    ("fibre", "fiber"),
    ("fibreboard", "fiberboard"),
    ("colour", "color"),
    ("anodised", "anodized"),
    ("plastic", "plastics", "polymer", "poly"),
    ("metal", "metals"),
    ("fabric", "textile", "cloth"),
    ("transparent", "alpha", "overlay"),
    ("crosshatch", "crosshatching"),
)
_ALIASES = {word: frozenset(group) for group in _SYNONYM_GROUPS for word in group}


class CatalogError(ValueError):
    """An invalid manifest, unsupported selection or unsafe file reference."""


def _fail(message: str, context: str = "") -> None:
    raise CatalogError(f"{context}: {message}" if context else message)


def _text(value: object, field: str, context: str, *, allow_empty: bool = False) -> str:
    if not isinstance(value, str) or (not allow_empty and not value.strip()):
        _fail(f"{field} must be a non-empty string", context)
    if any(ord(char) < 32 for char in value):
        _fail(f"{field} must not contain control characters", context)
    try:
        value.encode("utf-8")
    except UnicodeError:
        _fail(f"{field} must contain valid Unicode text", context)
    return value


def _digest(value: object, field: str, context: str) -> str:
    if not isinstance(value, str) or not _HEX256.fullmatch(value):
        _fail(f"{field} must contain 64 lowercase SHA-256 hexadecimal characters", context)
    return value


def _relative_path(value: object, field: str, context: str) -> PurePosixPath:
    value = _text(value, field, context)
    # Backslashes and drive prefixes would behave differently on Windows.
    # Reject URL syntax as well: every asset is a repository-local file.
    parts = value.split("/")
    if any(char in value for char in '\\:<>"|?*') or value.startswith("/") or any(part in ("", ".", "..") for part in parts):
        _fail(f"{field} must be a canonical relative POSIX path without traversal", context)
    if any(part.endswith((" ", ".")) or part.split(".")[0].upper() in _WINDOWS_RESERVED for part in parts):
        _fail(f"{field} contains a filename that is not portable to Windows", context)
    return PurePosixPath(value)


def _contained_file(root: Path, relative: PurePosixPath, context: str) -> Path:
    root = root.resolve()
    candidate = root.joinpath(*relative.parts)
    try:
        resolved = candidate.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        _fail(f"missing or unreadable file {relative}: {exc}", context)
    if not resolved.is_relative_to(root) or not resolved.is_file():
        _fail(f"file escapes its permitted directory or is not a regular file: {relative}", context)
    return resolved


def safe_asset_path(root: Path | str, relative_path: str) -> Path:
    """Resolve an existing repository-relative PNG, including symlink checks."""
    relative = _relative_path(relative_path, "path", "asset")
    if relative.suffix.lower() != ".png":
        _fail("path must name a PNG file", "asset")
    return _contained_file(Path(root), relative, "asset")


def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            _fail(f"duplicate JSON object key {key!r}")
        result[key] = value
    return result


def _parse_json(line: str, context: str) -> dict:
    try:
        value = json.loads(line, object_pairs_hook=_reject_duplicate_keys,
                           parse_constant=lambda value: _fail(f"non-standard JSON number {value}"))
    except (ValueError, RecursionError) as exc:
        _fail(f"invalid JSON: {exc}", context)
    if not isinstance(value, dict):
        _fail("each catalog line must be an object", context)
    return value


def _number(value: object, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        _fail(f"{field} must be a finite, non-negative number")
    try:
        finite = math.isfinite(value)
    except OverflowError:
        finite = False
    if not finite:
        _fail(f"{field} must be a finite, non-negative number")
    return value


def normalize_seam(raw: object, stage: str = "roughref") -> dict:
    """Normalize recorded seam scores; do not recalculate or certify them.

    Left/right compares the first and last columns. Top/bottom compares the
    first and last rows. Historical ratios use their original denominators;
    they are useful diagnostics, not a guarantee of acceptable visual repeats.
    """
    if not isinstance(raw, dict):
        _fail("seam must be an object")
    old = "edge_lr_mae" in raw
    names = {
        "left_right_mae": "edge_lr_mae" if old else "seam_horizontal",
        "top_bottom_mae": "edge_tb_mae" if old else "seam_vertical",
        "left_right_ratio": "edge_lr_relative_to_interior" if old else "seam_ratio_h",
        "top_bottom_ratio": "edge_tb_relative_to_interior" if old else "seam_ratio_v",
    }
    result = {name: _number(raw.get(source), f"seam.{source}") for name, source in names.items()}
    for name, source in (
        ("mean_interior_left_right", "mean_interior_horizontal"),
        ("mean_interior_top_bottom", "mean_interior_vertical"),
    ):
        result[name] = None if source not in raw else _number(raw[source], f"seam.{source}")
    # Only known Pack 02 provenance warrants the periodic-candidate label;
    # the pack normalizer below sets it explicitly. A folder alone never does.
    result["assessment"] = "unverified-reference"
    return result


def _stage_for_catalog(relative: PurePosixPath) -> str:
    parts = relative.parts
    if parts[:2] == ("roughref", "somewhatrefined"):
        return "roughref/somewhatrefined"
    if not parts or parts[0] not in ("roughref", "mediumqual", "heavilyrefined"):
        _fail(f"catalog is outside the supported maturity folders: {relative}")
    return parts[0]


def _normalize_row(raw: dict, root: Path, catalog_relative: PurePosixPath, line_number: int) -> dict:
    context = f"{catalog_relative}:{line_number}"
    pack_path = catalog_relative.parent
    pack = pack_path.name
    if not _IDENTIFIER.fullmatch(pack):
        _fail("pack directory name must be an ASCII identifier", context)
    stage = _stage_for_catalog(catalog_relative)
    source_id = _text(raw.get("id"), "id", context)
    if not _IDENTIFIER.fullmatch(source_id):
        _fail("id must contain only ASCII letters, digits, underscores, dots and hyphens", context)
    source_path = _relative_path(raw.get("path"), "path", context)
    if source_path.suffix.lower() != ".png":
        _fail("path must name a PNG file", context)
    # Check the narrower pack boundary, not just the repository boundary.
    _contained_file(root.joinpath(*pack_path.parts), source_path, context)
    path = (pack_path / source_path).as_posix()
    category = _text(raw.get("category"), "category", context)
    if not _IDENTIFIER.fullmatch(category):
        _fail("category must be an ASCII identifier", context)
    kind = _text(raw.get("kind", category), "kind", context)
    description = _text(raw.get("description"), "description", context)
    quality = _text(raw.get("quality"), "quality", context)
    if quality.split(";", 1)[0].strip() not in (stage, stage.rsplit("/", 1)[-1]):
        _fail(f"quality label must agree with its maturity folder ({stage})", context)
    tags = raw.get("tags")
    if not isinstance(tags, list) or any(not isinstance(tag, str) or not tag.strip() for tag in tags):
        _fail("tags must be a list of non-empty strings", context)
    tags = sorted(set(_text(tag, "tags[]", context) for tag in tags), key=str.casefold)
    dimensions = raw.get("dimensions")
    if not isinstance(dimensions, list) or len(dimensions) != 2 or any(type(side) is not int or side < 1 for side in dimensions):
        _fail("dimensions must contain two positive integers", context)
    mode = raw.get("mode")
    if mode not in ("RGB", "RGBA"):
        _fail("mode must be RGB or RGBA", context)
    source_sha = _digest(raw.get("sha256"), "sha256", context)
    stored_sha = _digest(raw.get("stored_sha256", source_sha), "stored_sha256", context)
    decoded_sha = raw.get("decoded_rgb_sha256")
    transport_note = raw.get("transport_note")
    if source_sha != stored_sha:
        decoded_sha = _digest(decoded_sha, "decoded_rgb_sha256", context)
        transport_note = _text(transport_note, "transport_note", context)
        if mode != "RGB":
            _fail("decoded_rgb_sha256 exceptions require RGB source mode", context)
    elif decoded_sha is not None or transport_note is not None:
        _fail("a decoded-pixel exception requires distinct source and stored hashes", context)
    base_rgb = raw.get("base_rgb", raw.get("base_rgb_approx"))
    if base_rgb is not None and (not isinstance(base_rgb, list) or len(base_rgb) != 3 or any(type(channel) is not int or not 0 <= channel <= 255 for channel in base_rgb)):
        _fail("base_rgb must be null or three integer channels from 0 to 255", context)
    metadata = _PACK_METADATA.get(pack, {})
    default_pack_title = metadata.get("title", re.sub(r"^material_texture_pack_(\d+)$", r"Texture Pack \1", pack).replace("_", " "))
    pack_title = _text(raw.get("pack_title", default_pack_title), "pack_title", context)
    if "title" in metadata and pack_title != metadata["title"]:
        _fail("original pack title must remain unchanged", context)
    generation_fields = ("generation_metadata_path", "generation_metadata_sha256", "prompt_sha256", "generated_at", "generator")
    generation = dict.fromkeys(generation_fields)
    if any(field in raw for field in generation_fields):
        metadata_path = _relative_path(raw.get("generation_metadata_path"), "generation_metadata_path", context)
        if metadata_path.suffix.lower() != ".json":
            _fail("generation_metadata_path must name a JSON file", context)
        _contained_file(root.joinpath(*pack_path.parts), metadata_path, context)
        generation = {
            "generation_metadata_path": (pack_path / metadata_path).as_posix(),
            "generation_metadata_sha256": _digest(raw.get("generation_metadata_sha256"), "generation_metadata_sha256", context),
            "prompt_sha256": _digest(raw.get("prompt_sha256"), "prompt_sha256", context),
            "generated_at": _text(raw.get("generated_at"), "generated_at", context),
            "generator": _text(raw.get("generator"), "generator", context),
        }
    provenance = _text(raw.get("provenance", metadata.get("provenance")), "provenance", context)
    try:
        seam = normalize_seam(raw.get("seam"), stage)
    except CatalogError as exc:
        _fail(str(exc), context)
    seam["assessment"] = metadata.get("assessment", "unverified-reference")
    pat = None
    pat_fields = ("pat_filename", "pat_display_name", "pat_sha256", "pat_rebuild")
    if any(field in raw for field in pat_fields):
        filename = _relative_path(raw.get("pat_filename"), "pat_filename", context)
        if len(filename.parts) != 1 or filename.suffix.lower() != ".pat":
            _fail("pat_filename must be a single .pat filename", context)
        rebuild = _relative_path(raw.get("pat_rebuild"), "pat_rebuild", context)
        _contained_file(root.joinpath(*pack_path.parts), rebuild, context)
        pat = {
            "filename": filename.as_posix(),
            "display_name": _text(raw.get("pat_display_name"), "pat_display_name", context),
            "sha256": _digest(raw.get("pat_sha256"), "pat_sha256", context),
            "rebuild": (pack_path / rebuild).as_posix(),
        }
    title = re.sub(r"^\d+[_ -]+", "", source_id).replace("_", " ")
    title = re.sub(r"^seamless ", "", title, flags=re.IGNORECASE)
    title = re.sub(r" texture$", "", title, flags=re.IGNORECASE)
    if title.islower():
        title = title[0].upper() + title[1:]
    return {
        "id": f"{pack}:{source_id}",
        "source_id": source_id,
        "title": title,
        "pack": pack,
        "pack_title": pack_title,
        "pack_path": pack_path.as_posix(),
        "catalog_path": catalog_relative.as_posix(),
        "stage": stage,
        "category": category,
        "kind": kind,
        "description": description,
        "tags": tags,
        "path": path,
        "source_path": source_path.as_posix(),
        "dimensions": dimensions,
        "mode": mode,
        "has_alpha": mode == "RGBA",
        "base_rgb": base_rgb,
        "base_rgb_basis": "approximate" if "base_rgb_approx" in raw else ("authored" if base_rgb is not None else None),
        "quality": quality,
        "production_approved": False,
        "sha256": stored_sha,
        "source_sha256": source_sha,
        "decoded_rgb_sha256": decoded_sha,
        "transport_note": transport_note,
        "pat": pat,
        "seam": seam,
        "provenance": provenance,
        **generation,
    }


def _read_catalogs(root: Path | str) -> tuple[list[dict], list[dict]]:
    root = Path(root).resolve()
    if not root.is_dir():
        _fail(f"repository root is not a directory: {root}")
    paths = []
    for stage in ("roughref", "mediumqual", "heavilyrefined"):
        folder = root / stage
        if folder.is_dir():
            paths.extend(folder.rglob("catalog.jsonl"))
    paths.sort(key=lambda path: path.relative_to(root).as_posix())
    if not paths:
        _fail(f"no catalog.jsonl files found in the maturity folders under {root}")
    assets, source_catalogs = [], []
    identifiers, source_paths, pack_names = set(), set(), set()
    for path in paths:
        relative = _relative_path(path.relative_to(root).as_posix(), "catalog path", "catalog")
        _contained_file(root, relative, relative.as_posix())
        pack = relative.parent.name
        if pack.casefold() in pack_names:
            _fail(f"pack directory name is not unique: {pack}")
        pack_names.add(pack.casefold())
        try:
            content = path.read_bytes()
            lines = content.decode("utf-8").splitlines()
        except (OSError, UnicodeError) as exc:
            _fail(f"cannot read UTF-8 catalog: {exc}", relative.as_posix())
        count = 0
        pat_names = set()
        pack_title = None
        for number, line in enumerate(lines, 1):
            if not line.strip():
                continue
            raw = _parse_json(line, f"{relative}:{number}")
            asset = _normalize_row(raw, root, relative, number)
            if pack_title is not None and asset["pack_title"] != pack_title:
                _fail("pack_title must be consistent across all rows", f"{relative}:{number}")
            pack_title = asset["pack_title"]
            if asset["id"].casefold() in identifiers:
                _fail(f"duplicate asset id {asset['id']}", f"{relative}:{number}")
            if asset["path"].casefold() in source_paths:
                _fail(f"duplicate asset path {asset['path']}", f"{relative}:{number}")
            if asset["pat"]:
                pat_name = asset["pat"]["filename"].casefold()
                if pat_name in pat_names:
                    _fail(f"duplicate PAT filename {asset['pat']['filename']}", f"{relative}:{number}")
                pat_names.add(pat_name)
            identifiers.add(asset["id"].casefold())
            source_paths.add(asset["path"].casefold())
            assets.append(asset)
            count += 1
        if not count:
            _fail("catalog contains no assets", relative.as_posix())
        expected = _PACK_METADATA.get(pack, {}).get("expected_count")
        if expected is not None and count != expected:
            _fail(f"original pack requires {expected} assets, found {count}; use a new pack for additions", relative.as_posix())
        source_catalogs.append({"path": relative.as_posix(), "sha256": hashlib.sha256(content).hexdigest(), "pack": pack, "count": count})
    return sorted(assets, key=lambda asset: asset["id"].casefold()), source_catalogs


def load_catalog(root: Path | str = DEFAULT_ROOT) -> list[dict]:
    """Load and structurally validate all packs without decoding PNGs."""
    assets = _read_catalogs(root)[0]
    _attach_reviews(root, assets)
    return assets


def build_index(root: Path | str = DEFAULT_ROOT) -> dict:
    """Return the reproducible schema-v1 envelope shared by CLI and gallery."""
    assets, sources = _read_catalogs(root)
    _attach_reviews(root, assets)
    packs = []
    for source in sources:
        first = next(asset for asset in assets if asset["pack"] == source["pack"])
        packs.append({"id": source["pack"], "title": first["pack_title"], "path": first["pack_path"], "stage": first["stage"], "count": source["count"]})
    return {
        "schema_version": SCHEMA_VERSION,
        "title": "Slopaterial material library",
        "asset_count": len(assets),
        "production_approved": False,
        "source_catalogs": sources,
        "packs": sorted(packs, key=lambda pack: pack["id"]),
        "collections": load_collections(root, assets=assets),
        "assets": assets,
    }


def validate_review_document(value: object, context: str = "review") -> dict:
    """Validate review notes without accepting a quality grade or source change.

    This filesystem-independent validator is also used by the bundle verifier.
    Asset existence and current stored SHA bindings are checked by load_reviews.
    """
    fields = {"schema_version", "review_kind", "review_date", "method", "limitations", "production_approved", "assets"}
    if not isinstance(value, dict) or set(value) != fields or type(value.get("schema_version")) is not int or value["schema_version"] != 1:
        _fail("review must contain exactly the version 1 fields", context)
    if value["review_kind"] != "ai-assisted-visual":
        _fail("review_kind must explicitly identify an ai-assisted-visual review", context)
    if value["production_approved"] is not False:
        _fail("a review cannot grant production approval", context)
    reviewed_on = _text(value["review_date"], "review_date", context)
    try:
        if date.fromisoformat(reviewed_on).isoformat() != reviewed_on:
            raise ValueError("not a canonical ISO date")
    except ValueError:
        _fail("review_date must be a valid YYYY-MM-DD date", context)
    for field in ("method", "limitations"):
        _text(value[field], field, context)
    entries = value["assets"]
    if not isinstance(entries, list) or not entries:
        _fail("review assets must be a nonempty list", context)
    seen = set()
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != {"asset_id", "stored_sha256", "repeat_caveat", "scale_caveat"}:
            _fail("review asset entries must contain exact identity, stored SHA and both caveats", context)
        identifier = _text(entry["asset_id"], "asset_id", context)
        parts = identifier.split(":")
        if len(parts) != 2 or any(not _IDENTIFIER.fullmatch(part) for part in parts):
            _fail("review asset_id must be an exact namespaced ID", context)
        if identifier.casefold() in seen:
            _fail("duplicate review asset ID", context)
        seen.add(identifier.casefold())
        _digest(entry["stored_sha256"], "stored_sha256", context)
        for field in ("repeat_caveat", "scale_caveat"):
            _text(entry[field], field, context)
    return value


def load_reviews(root: Path | str = DEFAULT_ROOT, *, assets: Sequence[dict] | None = None) -> list[dict]:
    """Read optional source-bound visual notes, with one active review per asset."""
    root = Path(root).resolve()
    folder = root / "reviews"
    if not folder.exists():
        return []
    if not folder.is_dir() or not folder.resolve().is_relative_to(root):
        _fail("reviews must be a directory inside the repository")
    by_id = {asset["id"]: asset for asset in (_read_catalogs(root)[0] if assets is None else assets)}
    results, seen, filenames = [], set(), set()
    candidates = [path for path in folder.iterdir() if path.suffix.casefold() == ".json"]
    for path in sorted(candidates, key=lambda item: item.name.casefold()):
        relative = _relative_path(path.relative_to(root).as_posix(), "review path", "review")
        context = relative.as_posix()
        if path.suffix != ".json" or not _IDENTIFIER.fullmatch(path.stem) or path.name.casefold() in filenames:
            _fail("review filenames must be unique portable identifiers", context)
        filenames.add(path.name.casefold())
        source = _contained_file(folder, PurePosixPath(path.name), context)
        try:
            with source.open("rb") as stream:
                content = stream.read(MAX_REVIEW_BYTES + 1)
            if len(content) > MAX_REVIEW_BYTES:
                _fail("review exceeds the 1 MiB limit", context)
            document = validate_review_document(_parse_json(content.decode("utf-8"), context), context)
        except (OSError, UnicodeError) as exc:
            _fail(f"cannot read review: {exc}", context)
        shared = {field: value for field, value in document.items() if field != "assets"}
        checksum = hashlib.sha256(content).hexdigest()
        for entry in document["assets"]:
            identifier = entry["asset_id"]
            if identifier not in by_id:
                _fail(f"review names an unknown asset: {identifier}", context)
            if entry["stored_sha256"] != by_id[identifier]["sha256"]:
                _fail(f"review stored SHA is stale or belongs to another source: {identifier}", context)
            if identifier in seen:
                _fail(f"multiple active reviews for {identifier}; supersede the existing record explicitly", context)
            seen.add(identifier)
            results.append({**shared, **entry, "source_path": context, "sha256": checksum})
    return sorted(results, key=lambda review: review["asset_id"])


def _attach_reviews(root: Path | str, assets: list[dict]) -> None:
    reviews = {review["asset_id"]: review for review in load_reviews(root, assets=assets)}
    for asset in assets:
        asset["review"] = reviews.get(asset["id"])


def load_collections(root: Path | str = DEFAULT_ROOT, *, assets: Sequence[dict] | None = None) -> list[dict]:
    """Load curated, selection-compatible palettes and validate their members.

    Collection roles describe suggested illustration uses. They do not alter
    source metadata, add physical material properties, or grant acceptance.
    """
    root = Path(root).resolve()
    folder = root / "collections"
    if not folder.exists():
        return []
    if not folder.is_dir() or not folder.resolve().is_relative_to(root):
        _fail("collections must be a directory inside the repository")
    by_id = {asset["id"]: asset for asset in (load_catalog(root) if assets is None else assets)}
    collections = []
    ids = set()
    for path in sorted(folder.glob("*.json"), key=lambda item: item.name.casefold()):
        relative = _relative_path(path.relative_to(root).as_posix(), "collection path", "collection")
        _contained_file(root, relative, relative.as_posix())
        try:
            content = path.read_bytes()
            raw = _parse_json(content.decode("utf-8"), relative.as_posix())
        except (OSError, UnicodeError) as exc:
            _fail(f"cannot read collection: {exc}", relative.as_posix())
        context = relative.as_posix()
        if type(raw.get("schema_version")) is not int or raw["schema_version"] != 1:
            _fail("collection schema_version must be 1", context)
        identifier = _text(raw.get("id"), "id", context)
        if not _IDENTIFIER.fullmatch(identifier) or identifier != path.stem or identifier.casefold() in ids:
            _fail("collection id must be unique and match its filename", context)
        ids.add(identifier.casefold())
        title = _text(raw.get("title"), "title", context)
        description = _text(raw.get("description"), "description", context)
        members = raw.get("asset_ids")
        if not isinstance(members, list) or not members or any(not isinstance(member, str) or member not in by_id for member in members):
            _fail("asset_ids must contain existing, fully namespaced catalog IDs", context)
        if len(members) != len(set(members)):
            _fail("collection contains duplicate asset IDs", context)
        roles = raw.get("roles")
        if not isinstance(roles, list) or len(roles) != len(members):
            _fail("each collection asset requires one role and usage note", context)
        normalized_roles = []
        role_ids = set()
        for role in roles:
            if not isinstance(role, dict) or not isinstance(role.get("asset_id"), str):
                _fail("roles must contain objects with asset_id, role and usage", context)
            asset_id = role["asset_id"]
            if asset_id not in members or asset_id in role_ids:
                _fail("each role must reference a different collection asset", context)
            role_ids.add(asset_id)
            normalized_roles.append({"asset_id": asset_id, "role": _text(role.get("role"), "role", context),
                                     "usage": _text(role.get("usage"), "usage", context)})
        notes = raw.get("notes")
        if not isinstance(notes, list) or not notes:
            _fail("collection must include usage notes", context)
        notes = [_text(note, "notes[]", context) for note in notes]
        if raw.get("production_approved") is not False:
            _fail("curated collections cannot assert production approval", context)
        collections.append({"schema_version": 1, "id": identifier, "title": title, "description": description,
                            "asset_ids": members, "roles": normalized_roles, "notes": notes,
                            "production_approved": False, "source_path": relative.as_posix(),
                            "sha256": hashlib.sha256(content).hexdigest()})
    return collections


def _words(text: str) -> list[str]:
    return re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", text).casefold())


def _search_parts(query: str) -> list[tuple[str, bool]]:
    try:
        chunks = shlex.split(query)
    except ValueError as exc:
        _fail(f"invalid search query: {exc}")
    result = []
    for chunk in chunks:
        excluded = chunk.startswith("-") and len(chunk) > 1
        normalized = " ".join(_words(chunk[1:] if excluded else chunk))
        if normalized:
            result.append((normalized, excluded))
    return result


def _match_score(asset: dict, term: str) -> int:
    fields = (
        (asset["title"], 12),
        (asset["source_id"], 10),
        (" ".join(asset["tags"]), 6),
        (asset["category"], 5),
        (asset["kind"], 5),
        (asset["description"], 2),
        (asset["pack_title"], 1),
    )
    best = 0
    term_words = term.split()
    for value, weight in fields:
        words = _words(value)
        normalized = " ".join(words)
        if f" {term} " in f" {normalized} ":
            best = max(best, weight)
        else:
            for offset in range(len(words) - len(term_words) + 1):
                if all(word == target or word in _ALIASES.get(target, frozenset())
                       for word, target in zip(words[offset:offset + len(term_words)], term_words)):
                    best = max(best, max(1, weight - 2))
                    break
    return best


def _selection_values(values: Iterable[str] | None) -> set[str] | None:
    if values is None:
        return None
    if isinstance(values, str):
        values = [values]
    return {str(value).casefold() for value in values}


def select_assets(
    assets: Sequence[dict], query: str = "", *, stages: Iterable[str] | None = None,
    categories: Iterable[str] | None = None, packs: Iterable[str] | None = None,
    kinds: Iterable[str] | None = None, tags: Iterable[str] | None = None,
    alpha: bool | None = None, limit: int | None = None, sort_by: str | None = None,
    near_color: object = None,
) -> list[dict]:
    """Filter and rank without changing assets; repeated tags are all required.

    Query terms are ANDed; quoted phrases stay together; ``-word`` excludes.
    Category, stage, pack and kind selectors are ORed within their own group.
    Names and titles rank above generic descriptions, with explicit aliases
    for common UK/US spelling differences. An empty query selects all assets.
    With near_color, filters run first, supplied base colours determine order,
    and limit runs last. These results are copies annotated with color_match.
    """
    if limit is not None and (type(limit) is not int or limit < 0):
        _fail("limit must be a non-negative integer")
    if alpha is not None and type(alpha) is not bool:
        _fail("alpha must be true, false or null")
    if sort_by is None:
        sort_by = "color" if near_color is not None else "relevance"
    if sort_by not in ("relevance", "name", "id", "category", "stage", "color"):
        _fail(f"unknown sort order {sort_by!r}")
    if sort_by == "color" and near_color is None:
        _fail("sort color requires --near-color (near_color in Python)")
    if near_color is not None and sort_by != "color":
        _fail("--near-color requires colour ordering; omit --sort or use --sort color")
    terms = _search_parts(query)
    filters = {"stage": _selection_values(stages), "category": _selection_values(categories), "pack": _selection_values(packs), "kind": _selection_values(kinds)}
    required_tags = _selection_values(tags)
    results = []
    for asset in assets:
        if any(values is not None and asset[field].casefold() not in values for field, values in filters.items()):
            continue
        if alpha is not None and asset["has_alpha"] != alpha:
            continue
        if required_tags is not None and not required_tags.issubset({tag.casefold() for tag in asset["tags"]}):
            continue
        score = 0
        for term, excluded in terms:
            match = _match_score(asset, term)
            if (excluded and match) or (not excluded and not match):
                break
            score += match
        else:
            results.append((score, asset))
    if near_color is not None:
        try:
            return rank_by_color([asset for _, asset in results], near_color, limit=limit)
        except ColorMatchError as exc:
            _fail(str(exc))
    def key(result: tuple[int, dict]) -> tuple:
        score, asset = result
        tie = (asset["title"].casefold(), asset["id"].casefold())
        if sort_by == "relevance":
            return (-score, *tie)
        if sort_by == "name":
            return tie
        if sort_by == "stage":
            return (STAGES.index(asset["stage"]), *tie)
        return (asset[sort_by].casefold(), *tie)
    results.sort(key=key)
    return [asset for _, asset in results[:limit]] if limit is not None else [asset for _, asset in results]


def resolve_asset(assets: Sequence[dict], identifier: str) -> dict:
    """Find an exact global id, unique source id, or repository-relative path."""
    key = identifier.casefold()
    matches = [asset for asset in assets if key in (asset["id"].casefold(), asset["source_id"].casefold(), asset["path"].casefold())]
    if not matches:
        _fail(f"no asset matches {identifier!r}; use search to find its id")
    if len(matches) > 1:
        _fail(f"ambiguous asset {identifier!r}; use one of: {', '.join(asset['id'] for asset in matches)}")
    return matches[0]


def _json(data: object) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"


def _write_index(path: Path, serialized: str, root: Path, force: bool) -> None:
    """Atomically write generated JSON without touching authoritative packs."""
    if path.suffix.lower() != ".json":
        _fail("export output must end in .json")
    if path.is_symlink():
        _fail("export output must not be a symlink")
    destination = path.resolve()
    for folder in ("roughref", "mediumqual", "heavilyrefined"):
        if destination.is_relative_to((root / folder).resolve()):
            _fail("export output must be outside the authoritative maturity folders")
    content = serialized.encode("utf-8")
    if destination.exists():
        if not destination.is_file():
            _fail(f"export output is not a regular file: {destination}")
        if destination.read_bytes() == content:
            return
        if not force:
            _fail(f"output already exists: {destination}; use --force to replace a generated index")
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=destination.parent, prefix=f".{destination.name}.", suffix=".tmp", delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(content)
        if force:
            os.replace(temporary, destination)
        else:
            try:
                os.link(temporary, destination)
            except FileExistsError:
                _fail(f"output appeared during export and was left untouched: {destination}")
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _write_json_text(serialized: str) -> None:
    """Keep redirected machine-readable output UTF-8, independent of locale.

    Text-only streams such as StringIO still receive text for embedded callers.
    Real stdout uses its binary buffer to avoid code-page conversion and BOMs.
    """
    binary = getattr(sys.stdout, "buffer", None)
    if binary is None:
        sys.stdout.write(serialized)
    else:
        sys.stdout.flush()
        binary.write(serialized.encode("utf-8"))
        binary.flush()


def _print_assets(assets: Sequence[dict], format_name: str) -> None:
    if format_name == "json":
        _write_json_text(_json(list(assets)))
    elif format_name == "jsonl":
        for asset in assets:
            _write_json_text(json.dumps(asset, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n")
    elif format_name == "paths":
        for asset in assets:
            print(asset["path"])
    else:
        if not assets:
            print("No matching assets.")
            return
        widths = [max(len(asset[field]) for asset in assets) for field in ("id", "stage", "category")]
        color_search = "color_match" in assets[0]
        if color_search:
            match = assets[0]["color_match"]
            print(f"Target {match['target_hex']}; {match['method']}. Lower distance is nearer.\n"
                  "Uses authored/approximate base colours, not measured texture appearance.\n")
        for asset in assets:
            suffix = ""
            if color_search:
                base_hex = "#" + "".join(f"{channel:02x}" for channel in asset["base_rgb"])
                suffix = f"  {base_hex}  {asset['base_rgb_basis']}  d={asset['color_match']['distance_oklab']:.9f}"
            print("  ".join(asset[field].ljust(width) for field, width in zip(("id", "stage", "category"), widths)) + suffix + f"  {asset['title']}")
        print(f"\n{len(assets)} asset(s); maturity labels do not imply production acceptance.")


def _add_filters(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--stage", action="append", choices=STAGES, help="repeat to select several maturity stages")
    parser.add_argument("--category", action="append", help="repeat to select several categories")
    parser.add_argument("--pack", action="append", help="pack directory name; repeatable")
    parser.add_argument("--kind", action="append", help="material kind; repeatable")
    parser.add_argument("--tag", action="append", help="require this tag; repeat for AND matching")
    parser.add_argument("--alpha", choices=("yes", "no", "any"), default="any", help="select transparent overlays or opaque fills")
    parser.add_argument("--limit", type=int, help="maximum number of results, including zero")
    parser.add_argument("--near-color", "--near-colour", metavar="#RGB", help="rank supplied base colours near #RGB or #RRGGBB; omits missing colours")
    parser.add_argument("--sort", choices=("relevance", "name", "id", "category", "stage", "color"),
                        help="default: relevance, or color with --near-color")


def _select_cli(assets: list[dict], args: argparse.Namespace) -> list[dict]:
    for argument, field in (("category", "category"), ("pack", "pack"), ("kind", "kind"), ("tag", "tags")):
        values = getattr(args, argument)
        known = {value.casefold() for asset in assets for value in (asset[field] if field == "tags" else [asset[field]])}
        if values:
            unknown = [value for value in values if value.casefold() not in known]
            if unknown:
                _fail(f"unknown {argument}: {', '.join(unknown)}; available: {', '.join(sorted(known))}")
    return select_assets(assets, getattr(args, "query", "") or "", stages=args.stage, categories=args.category, packs=args.pack,
                         kinds=args.kind, tags=args.tag, alpha={"yes": True, "no": False, "any": None}[args.alpha],
                         limit=args.limit, sort_by=args.sort, near_color=args.near_color)


def _selection_cli(assets: Sequence[dict], args: argparse.Namespace) -> str:
    """Serialize the existing portable selection format in retrieval order."""
    if not assets:
        _fail("selection output requires at least one matching asset; use --format json for an empty result")
    if len(assets) > MAX_SELECTION_ASSETS:
        _fail("selection exceeds the gallery's 10000-asset limit; narrow the filters or set --limit")
    retrieval = {"sort": args.sort or ("color" if args.near_color is not None else "relevance")}
    query = getattr(args, "query", "") or ""
    if query:
        retrieval["query"] = query
    filters = {}
    for name in ("stage", "category", "pack", "kind", "tag"):
        values = getattr(args, name)
        if values is not None:
            filters[name] = sorted(_selection_values(values))
    if args.alpha != "any":
        filters["alpha"] = args.alpha == "yes"
    if filters:
        retrieval["filters"] = filters
    if args.limit is not None:
        retrieval["limit"] = args.limit
    if args.near_color is not None:
        match = assets[0]["color_match"]
        retrieval["color_match"] = {key: match[key] for key in ("method", "target_rgb", "target_hex")}
    document = {"schema_version": 1, "asset_ids": [asset["id"] for asset in assets], "retrieval": retrieval}
    serialized = _json(document)
    if len(serialized.encode("utf-8")) > MAX_SELECTION_BYTES:
        _fail("selection exceeds the exporters' 1 MiB limit; shorten the query or narrow the results")
    return serialized


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT, help="repository root (default: relative to this script)")
    sub = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (("list", "list assets and apply exact filters"), ("search", "search words, quoted phrases, and -exclusions")):
        command = sub.add_parser(name, help=help_text)
        if name == "search":
            command.add_argument("query", help="quote multiword queries in your shell")
        _add_filters(command)
        command.add_argument("--format", choices=("table", "json", "jsonl", "paths", "selection"), default="table")
    show = sub.add_parser("show", help="show one exact asset's metadata")
    show.add_argument("identifier")
    sub.add_parser("collections", help="list curated working palettes")
    collection = sub.add_parser("collection", help="show a curated palette or its asset paths")
    collection.add_argument("identifier")
    collection.add_argument("--format", choices=("json", "paths"), default="json")
    export = sub.add_parser("export", help="emit the complete deterministic schema-v1 index")
    export.add_argument("--output", type=Path, help="write JSON to this file instead of stdout")
    export.add_argument("--force", action="store_true", help="replace a different generated JSON file; source folders are always protected")
    sub.add_parser("validate", help="validate structure, stage labels and local paths (not pixel data)")
    sub.add_parser("stats", help="summarize packs, categories and alpha modes")
    args = parser.parse_args(argv)
    try:
        if args.command == "export":
            serialized = _json(build_index(args.root))
            if args.output:
                _write_index(args.output, serialized, args.root, args.force)
            else:
                _write_json_text(serialized)
            return 0
        assets = load_catalog(args.root)
        if args.command in ("list", "search"):
            selected = _select_cli(assets, args)
            if args.format == "selection":
                _write_json_text(_selection_cli(selected, args))
            else:
                _print_assets(selected, args.format)
        elif args.command == "show":
            _write_json_text(_json(resolve_asset(assets, args.identifier)))
        elif args.command in ("collections", "collection"):
            collections = load_collections(args.root, assets=assets)
            if args.command == "collections":
                for item in collections:
                    print(f"{item['id']}  {item['title']}  ({len(item['asset_ids'])} assets)")
            else:
                found = [item for item in collections if item["id"].casefold() == args.identifier.casefold()]
                if not found:
                    _fail(f"unknown collection {args.identifier!r}; use collections to list available IDs")
                item = found[0]
                if args.format == "paths":
                    _print_assets([resolve_asset(assets, identifier) for identifier in item["asset_ids"]], "paths")
                else:
                    _write_json_text(_json(item))
        elif args.command == "validate":
            collections = load_collections(args.root, assets=assets)
            print(f"PASS: {len(assets)} catalog records, {len(collections)} collections and {sum(asset['review'] is not None for asset in assets)} source-bound reviews; valid metadata and contained file paths. PNG bytes/pixels not checked.")
        elif args.command == "stats":
            print(f"{len(assets)} assets; {sum(asset['has_alpha'] for asset in assets)} transparent overlays; {sum(bool(asset['pat']) for asset in assets)} reconstructible original PAT files")
            for field in ("pack", "stage", "category"):
                print(f"\n{field.capitalize()}:")
                for name, count in sorted(Counter(asset[field] for asset in assets).items()):
                    print(f"  {name}: {count}")
        return 0
    except BrokenPipeError:
        return 0
    except (CatalogError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
