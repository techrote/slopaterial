#!/usr/bin/env python3
"""Turn a source-bound gallery preview recipe into an editable GIMP 3 XCF.

The export contains separate raster layers, hidden unscaled source tiles, and
persistent recipe/provenance metadata. Original source files are never changed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import sys
import tempfile

if __package__:
    from .drawing import (DrawingError as XcfError, read_recipe, render_plan, repeat_tile, tint_ink, backdrop,
                          _save_layer, prepare_resources as _prepare_drawing_resources)
    from .export_bundle import json_bytes
    from .gimp_runtime import GimpRuntimeError, find_gimp, isolated_environment, run_batch
else:
    from drawing import (DrawingError as XcfError, read_recipe, render_plan, repeat_tile, tint_ink, backdrop,
                         _save_layer, prepare_resources as _prepare_drawing_resources)
    from export_bundle import json_bytes
    from gimp_runtime import GimpRuntimeError, find_gimp, isolated_environment, run_batch

ROOT = Path(__file__).resolve().parents[1]
WORKER = Path(__file__).resolve().with_name("_gimp_xcf_worker.py")
RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
GROUP_NAME = "Original source tiles (hidden)"


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise XcfError(message)


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _file_digest(path: Path) -> str:
    result = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            result.update(block)
    return result.hexdigest()


def prepare_resources(root: Path, directory: Path, raw_recipe: bytes, recipe: dict,
                      assets: list[dict], plan: dict, version: str) -> tuple[dict, dict]:
    prepared = _prepare_drawing_resources(root, directory, raw_recipe, recipe, assets, plan,
                                         producer={"generator": "Slopaterial layered XCF exporter", "gimp_version": version})
    layers, originals, metadata = prepared["layers"], prepared["originals"], prepared["metadata"]
    metadata["notes"].append("Native guides do not paint lines into the artwork; source maturity is unchanged.")
    comment = ("Slopaterial drawing setup\n\n" + "\n".join(metadata["notes"]) + "\n\n"
               + json_bytes(metadata).decode("utf-8")).encode("utf-8") + b"\0"
    parasites = []
    for index, (name, data) in enumerate((("slopaterial-preview-recipe", raw_recipe),
                                         ("slopaterial-render-metadata", json_bytes(metadata)),
                                         ("gimp-comment", comment))):
        path = directory / f"metadata-{index}.bin"
        path.write_bytes(data)
        parasites.append({"name": name, "path": str(path), "bytes": len(data), "sha256": _digest(data), "persistent": True})
    request = {"schema_version": 1, "canvas": plan["canvas"], "layers": layers, "originals": originals,
               "guides": plan["guides"], "parasites": parasites, "output": str(directory / "drawing.xcf")}
    return request, metadata


def validate_reopened_xcf(request: dict, observed: dict, version: str) -> None:
    _require(isinstance(observed, dict) and type(observed.get("schema_version")) is int
             and observed["schema_version"] == 1, "Invalid native XCF response schema")
    _require(observed.get("status") == "pass", f"Native XCF creation/reopen failed: {observed.get('error', 'incomplete response')}")
    _require(observed.get("gimp_version") == version, "XCF batch engine version differs from the selected GIMP")
    _require(observed.get("canvas") == request["canvas"] and observed.get("precision") == "u8-non-linear",
             "Reopened XCF canvas or 8-bit non-linear precision differs")
    _require(observed.get("guides") == request["guides"], "Reopened XCF guides differ from the recipe")
    actual_layers = observed.get("layers")
    _require(isinstance(actual_layers, list) and len(actual_layers) == len(request["layers"]) + 1,
             "Reopened XCF layer inventory differs")

    def compare_layer(wanted: dict, actual: dict) -> None:
        _require(isinstance(actual, dict) and actual.get("group") is False and actual.get("visible") is True,
                 "Reopened raster layer type or visibility differs")
        for field in ("name", "width", "height", "rgba_bytes", "rgba_sha256"):
            _require(type(actual.get(field)) is type(wanted[field]) and actual[field] == wanted[field],
                     f"Reopened layer {wanted['name']!r}: {field} differs")
        opacity = actual.get("opacity")
        _require(type(opacity) in (int, float) and math.isfinite(opacity)
                 and abs(opacity - wanted["opacity"]) <= 0.00001,
                 f"Reopened layer {wanted['name']!r}: opacity differs")
        _require(actual.get("offsets") == [0, 0] and actual.get("mode") == "normal"
                 and actual.get("composite_space") == "rgb-non-linear",
                 f"Reopened layer {wanted['name']!r}: placement or compositing differs")

    for wanted, actual in zip(reversed(request["layers"]), actual_layers[:-1]):
        compare_layer(wanted, actual)
    group = actual_layers[-1]
    _require(isinstance(group, dict) and group.get("group") is True and group.get("visible") is False
             and group.get("name") == GROUP_NAME, "Original source group is missing or visible")
    children = group.get("children")
    _require(isinstance(children, list) and len(children) == len(request["originals"]), "Hidden original source inventory differs")
    for wanted, actual in zip(request["originals"], children):
        compare_layer(wanted, actual)
    metadata = observed.get("parasites")
    _require(isinstance(metadata, list) and len(metadata) == len(request["parasites"]), "Reopened XCF metadata inventory differs")
    for wanted, actual in zip(request["parasites"], metadata):
        _require(isinstance(actual, dict) and all(actual.get(field) == wanted[field] for field in ("name", "bytes", "sha256", "persistent")),
                 f"Reopened XCF lost or changed metadata {wanted['name']!r}")


def output_path(root: Path, output: Path, *, replace: bool = False) -> Path:
    output = Path(output).expanduser().absolute()
    requested_name = output.name
    _require(output.suffix.lower() == ".xcf", "Output must have an .xcf extension")
    _require(not requested_name.startswith(".") and requested_name.rstrip(" .") == requested_name
             and requested_name.split(".")[0].upper() not in RESERVED
             and not any(ord(character) < 32 or character in '<>:"|?*\\' for character in requested_name),
             "XCF output filename must be portable and unambiguous")
    _require(not output.is_symlink(), "XCF output must not be a symbolic link")
    resolved = output.resolve()
    for protected in ("roughref", "mediumqual", "heavilyrefined", ".git"):
        _require(not resolved.is_relative_to((root / protected).resolve()), "XCF output must not be inside source maturity folders or Git data")
    if resolved.parent.exists():
        _require(resolved.parent.is_dir(), "XCF output parent is not a directory")
        for entry in resolved.parent.iterdir():
            _require(entry.name.casefold() != requested_name.casefold() or entry.name == requested_name,
                     "XCF output collides with an existing filename on case-insensitive filesystems")
    _require(not resolved.exists() or (replace and resolved.is_file()), "XCF output already exists; use --replace deliberately or choose another name")
    return resolved


def publish_xcf(root: Path, source: Path, output: Path, *, replace: bool) -> str:
    """Publish only the complete, reopened file, preserving previous outputs."""
    output = output_path(root, output, replace=replace)
    output.parent.mkdir(parents=True, exist_ok=True)
    digest = _file_digest(source)
    descriptor, temporary_name = tempfile.mkstemp(prefix=".slopaterial-xcf-", suffix=".tmp", dir=output.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as target, source.open("rb") as original:
            shutil.copyfileobj(original, target)
            target.flush()
            os.fsync(target.fileno())
        _require(_file_digest(temporary) == digest, "Staged XCF copy failed its checksum check")
        output_path(root, output, replace=replace)
        if replace:
            os.replace(temporary, output)
        else:
            try:
                os.link(temporary, output)
            except FileExistsError as exc:
                raise XcfError("XCF output appeared during export and was preserved") from exc
    finally:
        temporary.unlink(missing_ok=True)
    return digest


def export_xcf(root: Path, recipe_path: Path, output: Path, *, replace: bool = False,
               executable: str | None = None, timeout: int = 180) -> dict:
    root = Path(root).resolve()
    _require(type(timeout) is int and 1 <= timeout <= 3600, "Timeout must be 1..3600 seconds")
    destination = output_path(root, output, replace=replace)
    _require(destination != Path(recipe_path).resolve(), "XCF output must not overwrite its input recipe")
    raw, recipe, assets = read_recipe(root, recipe_path)
    plan = render_plan(recipe["preview"], assets)
    with tempfile.TemporaryDirectory(prefix="slopaterial-xcf-") as temporary:
        directory = Path(temporary)
        environment = isolated_environment(directory)
        engine, version, version_output = find_gimp(executable, environment)
        request, metadata = prepare_resources(root, directory, raw, recipe, assets, plan, version)
        observed, diagnostics = run_batch(engine, directory, environment, request, WORKER, timeout=timeout, no_data=True)
        try:
            validate_reopened_xcf(request, observed, version)
        except XcfError as exc:
            raise GimpRuntimeError(str(exc), diagnostics) from exc
        staged = Path(request["output"])
        _require(staged.is_file() and staged.stat().st_size > 13, "Native worker did not produce an XCF file")
        with staged.open("rb") as stream:
            _require(stream.read(9) == b"gimp xcf ", "Native output has an invalid XCF signature")
        digest = publish_xcf(root, staged, destination, replace=replace)
    return {"schema_version": 1, "status": "pass", "output": str(destination), "sha256": digest,
            "bytes": destination.stat().st_size, "gimp_version": version, "gimp_version_output": version_output,
            "canvas": plan["canvas"], "visible_layer_count": len(request["layers"]),
            "original_tile_count": len(request["originals"]), "recipe_sha256": _digest(raw),
            "render_metadata": metadata,
            "expected_layers": [{key: value for key, value in item.items() if key != "path"} for item in request["layers"]],
            "expected_originals": [{key: value for key, value in item.items() if key != "path"} for item in request["originals"]],
            "native_reopen": observed, "native_diagnostics": diagnostics}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT, help="Repository root (default: this checkout)")
    parser.add_argument("--recipe", required=True, type=Path, help="Source-bound preview JSON saved by the gallery")
    parser.add_argument("--output", required=True, type=Path, help="New editable .xcf file")
    parser.add_argument("--replace", action="store_true", help="Replace an existing XCF only after the new file reopens and verifies")
    parser.add_argument("--gimp", help="Installed GIMP 3 console executable")
    parser.add_argument("--timeout", type=int, default=180, help="Native batch timeout in seconds (default: 180)")
    parser.add_argument("--json", action="store_true", help="Emit complete source, rendering, and native reopen evidence")
    args = parser.parse_args(argv)
    try:
        report = export_xcf(args.root, args.recipe, args.output, replace=args.replace, executable=args.gimp, timeout=args.timeout)
    except (OSError, ValueError, ImportError) as exc:
        report = {"status": "fail", "error": str(exc)}
        if isinstance(exc, GimpRuntimeError) and exc.diagnostics:
            report["native_diagnostics"] = exc.diagnostics
        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
        else:
            print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
    else:
        print(f"PASS: {report['output']} — {report['canvas'][0]}×{report['canvas'][1]}, "
              f"{report['visible_layer_count']} drawing layers and {report['original_tile_count']} hidden original tiles.")
        print(f"Reopened and verified in GIMP {report['gimp_version']}. SHA-256: {report['sha256']}")
        if report["native_diagnostics"]["stderr"].strip():
            print("Native startup/shutdown diagnostics were emitted; use --json to retain them.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
