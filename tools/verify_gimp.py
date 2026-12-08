#!/usr/bin/env python3
"""Optionally qualify PNG/PAT patterns and GPL palettes in an installed GIMP 3.

Uses only a temporary profile and copied resources. No packages are installed,
source images are never changed, and the owner's GIMP settings are not loaded.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time

if __package__:
    from .catalog import load_catalog, load_collections, safe_asset_path
    from .export_palette import build_palette
    from .pattern_io import build_pat
else:
    from catalog import load_catalog, load_collections, safe_asset_path
    from export_palette import build_palette
    from pattern_io import build_pat

ROOT = Path(__file__).resolve().parents[1]
PROBE = Path(__file__).resolve().with_name("_gimp_native_probe.py")


class GimpVerificationError(ValueError):
    """A native resource check failed or the required engine is unavailable."""

    def __init__(self, message: str, diagnostics: dict | None = None):
        super().__init__(message)
        self.diagnostics = diagnostics or {}


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise GimpVerificationError(message)


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _isolated_environment(directory: Path) -> dict[str, str]:
    """Do not inherit a personal GIMP profile, resource override, or cache."""
    environment = os.environ.copy()
    for name in ("GIMP3_DATADIR", "GIMP3_LOCALEDIR", "GIMP3_PLUGINDIR", "GIMP3_SYSCONFDIR",
                 "GIMP_BATCH_INTERPRETER"):
        environment.pop(name, None)
    paths = {"GIMP3_DIRECTORY": "profile", "GIMP3_CACHEDIR": "cache", "GIMP3_TEMPDIR": "tmp",
             "XDG_CONFIG_HOME": "config", "XDG_CACHE_HOME": "cache", "XDG_DATA_HOME": "data"}
    for name, relative in paths.items():
        path = directory / relative
        path.mkdir(parents=True, exist_ok=True)
        environment[name] = str(path)
    environment.update(LC_ALL="C", PYTHONUTF8="1")
    return environment


def _find_gimp(executable: str | None, environment: dict[str, str]) -> tuple[str, str, str]:
    candidates = [executable] if executable else ["gimp-console", "gimp-console-3.0", "gimp-3.0", "gimp"]
    selected = next((path for name in candidates if (path := shutil.which(name))), None)
    _require(selected is not None, "GIMP 3 was not found; install GIMP with its Python batch interpreter separately, or pass --gimp PATH")
    try:
        result = subprocess.run([selected, "--version"], env=environment, capture_output=True,
                                text=True, encoding="utf-8", errors="replace", timeout=15, check=False)
    except subprocess.TimeoutExpired as exc:
        raise GimpVerificationError("GIMP did not answer --version within 15 seconds") from exc
    _require(result.returncode == 0, f"GIMP --version failed: {result.stderr.strip()}")
    version = re.search(r"\bversion\s+(\d+\.\d+\.\d+(?:[-+][^\s]+)?)", result.stdout)
    _require(version is not None and version[1].startswith("3."),
             f"This optional check requires GIMP 3; engine reported {result.stdout.strip()!r}")
    return str(Path(selected).resolve()), version[1], result.stdout.strip()


def _prepare_resources(root: Path, directory: Path, assets: list[dict], collections: list[dict]) -> dict:
    from PIL import Image

    pattern_directory = directory / "profile" / "patterns"
    palette_directory = directory / "profile" / "palettes"
    pattern_directory.mkdir(parents=True)
    palette_directory.mkdir(parents=True)
    expected_patterns = []
    for index, asset in enumerate(assets):
        source = safe_asset_path(root, asset["path"])
        data = source.read_bytes()
        _require(_digest(data) == asset["sha256"], f"{asset['id']}: source PNG SHA-256 mismatch")
        with Image.open(io.BytesIO(data)) as image:
            image.load()
            _require(image.format == "PNG" and image.mode in ("RGB", "RGBA"),
                     f"{asset['id']}: native qualification expects an RGB/RGBA PNG")
            _require(list(image.size) == asset["dimensions"] and image.mode == asset["mode"],
                     f"{asset['id']}: actual PNG dimensions or mode differ from catalogue")
            width, height = image.size
            rgba_sha256 = _digest(image.convert("RGBA").tobytes())
            source_channels = len(image.getbands())
        # Unique temporary basenames avoid ambiguity between future packs.
        png_name = f"slopaterial-png-{index:04d}.png"
        copy = pattern_directory / png_name
        copy.write_bytes(data)
        common = {"asset_id": asset["id"], "source_path": asset["path"], "source_sha256": asset["sha256"],
                  "width": width, "height": height, "rgba_bytes": width * height * 4,
                  "rgba_sha256": rgba_sha256}
        expected_patterns.append({**common, "kind": "png", "name": png_name, "channels": source_channels})
        if asset.get("pat"):
            pat = asset["pat"]
            encoded = build_pat(copy, pat["display_name"])
            _require(_digest(encoded) == pat["sha256"], f"{asset['id']}: reconstructed PAT SHA-256 mismatch")
            (pattern_directory / f"slopaterial-pat-{index:04d}.pat").write_bytes(encoded)
            expected_patterns.append({**common, "kind": "pat", "name": pat["display_name"],
                                      "channels": 4, "pat_sha256": pat["sha256"]})
    expected_palettes = []
    by_id = {asset["id"]: asset for asset in assets}
    for index, collection in enumerate(collections):
        selected = [by_id[identifier] for identifier in collection["asset_ids"]]
        roles = {item["asset_id"]: item["role"] for item in collection["roles"]}
        data, palette = build_palette(selected, name=collection["title"], roles=roles,
                                      selection_metadata={"selection_sha256": collection["sha256"]})
        (palette_directory / f"slopaterial-palette-{index:04d}.gpl").write_bytes(data)
        expected_palettes.append({"collection_id": collection["id"], "name": palette["name"],
                                  "columns": palette["columns"], "color_count": palette["swatch_count"],
                                  "colormap_color_count": palette["swatch_count"],
                                  "rgb_bytes": [channel for swatch in palette["swatches"] for channel in swatch["rgb"]],
                                  "entry_names": [swatch["name"] for swatch in palette["swatches"]],
                                  "skipped_without_base_colour": palette["skipped_count"],
                                  "gpl_sha256": _digest(data)})
    for kind, resources in (("pattern", expected_patterns), ("palette", expected_palettes)):
        names = [resource["name"] for resource in resources]
        _require(len(names) == len(set(names)), f"Native {kind} display names are not unique")
    _require(bool(expected_patterns), "No source patterns were selected")
    return {"patterns": expected_patterns, "palettes": expected_palettes}


def _run_native(executable: str, directory: Path, environment: dict[str, str], expected: dict,
                timeout: int) -> tuple[dict, dict]:
    input_path, output_path = directory / "request.json", directory / "response.json"
    input_path.write_text(json.dumps({"pattern_names": [item["name"] for item in expected["patterns"]],
                                     "palette_names": [item["name"] for item in expected["palettes"]]},
                                    ensure_ascii=False) + "\n", encoding="utf-8")
    # Explicit files also prevent a system gimprc from adding other user paths.
    gimprc = directory / "profile" / "gimprc"
    gimprc.write_text('(pattern-path "${gimp_dir}/patterns")\n'
                      '(palette-path "${gimp_dir}/palettes")\n', encoding="utf-8")
    system_gimprc = directory / "system-gimprc"
    system_gimprc.write_text("# Isolated Slopaterial native resource check.\n", encoding="utf-8")
    environment = dict(environment, SLOPATERIAL_GIMP_PROBE=str(PROBE),
                       SLOPATERIAL_GIMP_INPUT=str(input_path), SLOPATERIAL_GIMP_OUTPUT=str(output_path))
    command = "import os, runpy; runpy.run_path(os.environ['SLOPATERIAL_GIMP_PROBE'], run_name='__main__')"
    arguments = [executable, "--new-instance", "--no-interface", "--no-fonts", "--no-splash",
                 "--console-messages", "--stack-trace-mode=never", "--system-gimprc", str(system_gimprc),
                 "--gimprc", str(gimprc), "--batch-interpreter=python-fu-eval", "--batch", command, "--quit"]
    try:
        result = subprocess.run(arguments, env=environment, capture_output=True, text=True,
                                encoding="utf-8", errors="replace", timeout=timeout, check=False)
    except subprocess.TimeoutExpired as exc:
        raise GimpVerificationError(f"GIMP native check exceeded {timeout} seconds") from exc
    diagnostics = {"exit_code": result.returncode, "stdout": result.stdout, "stderr": result.stderr}
    if result.returncode != 0:
        raise GimpVerificationError(f"GIMP exited with code {result.returncode}", diagnostics)
    if not output_path.is_file():
        raise GimpVerificationError("GIMP produced no native result; check that its python-fu-eval batch interpreter is available", diagnostics)
    try:
        _require(output_path.stat().st_size <= 10 * 1024 * 1024, "Native result exceeds 10 MiB")
        response = json.loads(output_path.read_text(encoding="utf-8"))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise GimpVerificationError(f"GIMP produced invalid result JSON: {exc}", diagnostics) from exc
    return response, diagnostics


def validate_native_response(expected: dict, observed: dict, version: str) -> None:
    """Require actual engine observations, not just a successful process exit."""
    _require(isinstance(observed, dict) and type(observed.get("schema_version")) is int
             and observed["schema_version"] == 1, "Invalid native response schema")
    _require(observed.get("status") == "pass", f"Native GIMP probe failed: {observed.get('error', 'incomplete response')}")
    _require(observed.get("gimp_version") == version, "Batch engine version differs from the selected GIMP executable")
    fields = {"patterns": ("name", "width", "height", "channels", "rgba_bytes", "rgba_sha256"),
              "palettes": ("name", "columns", "color_count", "colormap_color_count", "rgb_bytes", "entry_names")}
    for kind, properties in fields.items():
        records = observed.get(kind)
        _require(isinstance(records, list) and len(records) == len(expected[kind]), f"Native {kind} inventory is incomplete")
        _require(all(isinstance(record, dict) for record in records), f"Invalid native {kind} records")
        names = [record.get("name") for record in records]
        _require(all(isinstance(name, str) for name in names) and len(names) == len(set(names)),
                 f"Native {kind} inventory has duplicate or invalid names")
        by_name = {record["name"]: record for record in records}
        for wanted in expected[kind]:
            actual = by_name.get(wanted["name"])
            _require(actual is not None, f"GIMP did not report {kind} resource {wanted['name']!r}")
            for field in properties:
                _require(type(actual.get(field)) is type(wanted[field]) and actual[field] == wanted[field],
                         f"Native {kind} {wanted['name']!r}: {field} differs from the source/serialized resource")


def verify_gimp(root: Path = ROOT, *, executable: str | None = None, timeout: int = 180) -> dict:
    """Load all catalogue PNGs, available historical PATs, and curated GPLs."""
    _require(type(timeout) is int and 1 <= timeout <= 3600, "Timeout must be 1..3600 seconds")
    root = Path(root).resolve()
    started_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="slopaterial-gimp-") as temporary:
        directory = Path(temporary)
        environment = _isolated_environment(directory)
        engine, version, version_output = _find_gimp(executable, environment)
        assets = load_catalog(root)
        collections = load_collections(root, assets=assets)
        expected = _prepare_resources(root, directory, assets, collections)
        observed, diagnostics = _run_native(engine, directory, environment, expected, timeout)
        try:
            validate_native_response(expected, observed, version)
        except GimpVerificationError as exc:
            exc.diagnostics = diagnostics
            raise
    return {"schema_version": 1, "status": "pass", "gimp_version": version,
            "gimp_version_output": version_output, "executable": engine,
            "observed_at": started_at, "platform": platform.system(), "architecture": platform.machine(),
            "scope": "Native GIMP 3 resource loading, names, dimensions, channels, and exact pixel/colour values",
            "profile": "temporary isolated profile, removed after the check",
            "source_png_count": len(assets),
            "pat_count": sum(item["kind"] == "pat" for item in expected["patterns"]),
            "palette_count": len(expected["palettes"]),
            "palette_swatch_count": sum(item["color_count"] for item in expected["palettes"]),
            "observed_seconds": round(time.monotonic() - started, 3),
            "patterns": expected["patterns"], "palettes": expected["palettes"],
            "native_observations": observed, "native_diagnostics": diagnostics}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT, help="Repository root (default: this checkout)")
    parser.add_argument("--gimp", help="Installed GIMP 3 console executable; no package installation is attempted")
    parser.add_argument("--timeout", type=int, default=180, help="Native batch timeout in seconds (default: 180)")
    parser.add_argument("--json", action="store_true", help="Emit full evidence and native diagnostics as JSON")
    args = parser.parse_args(argv)
    try:
        report = verify_gimp(args.root, executable=args.gimp, timeout=args.timeout)
    except (OSError, ValueError, ImportError) as exc:
        report = {"status": "fail", "error": str(exc)}
        if isinstance(exc, GimpVerificationError) and exc.diagnostics:
            report["native_diagnostics"] = exc.diagnostics
        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
        else:
            print(f"FAIL: {exc}", file=sys.stderr)
            if report.get("native_diagnostics", {}).get("stderr"):
                print(report["native_diagnostics"]["stderr"].strip(), file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
    else:
        print(f"PASS: GIMP {report['gimp_version']} loaded {report['source_png_count']} PNG patterns, "
              f"{report['pat_count']} historical PATs, and {report['palette_count']} GPL palettes "
              f"with {report['palette_swatch_count']} exact ordered swatches.")
        if report["native_diagnostics"]["stderr"].strip():
            print("Native startup/shutdown diagnostics were emitted; use --json to retain them.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
