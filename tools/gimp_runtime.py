"""Shared optional GIMP 3 batch execution in a temporary, isolated profile."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess


class GimpRuntimeError(ValueError):
    """The optional engine is unavailable or did not complete its batch work."""

    def __init__(self, message: str, diagnostics: dict | None = None):
        super().__init__(message)
        self.diagnostics = diagnostics or {}


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise GimpRuntimeError(message)


def isolated_environment(directory: Path) -> dict[str, str]:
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


def find_gimp(executable: str | None, environment: dict[str, str]) -> tuple[str, str, str]:
    candidates = [executable] if executable else ["gimp-console-3.0", "gimp-3.0", "gimp-console", "gimp"]
    selected = next((path for name in candidates if (path := shutil.which(name))), None)
    _require(selected is not None, "GIMP 3 was not found; install GIMP with its Python batch interpreter separately, or pass --gimp PATH")
    try:
        result = subprocess.run([selected, "--version"], env=environment, capture_output=True,
                                text=True, encoding="utf-8", errors="replace", timeout=15, check=False)
    except subprocess.TimeoutExpired as exc:
        raise GimpRuntimeError("GIMP did not answer --version within 15 seconds") from exc
    _require(result.returncode == 0, f"GIMP --version failed: {result.stderr.strip()}")
    version = re.search(r"\bversion\s+(\d+\.\d+\.\d+(?:[-+][^\s]+)?)", result.stdout)
    _require(version is not None and version[1].startswith("3."),
             f"This optional check requires GIMP 3; engine reported {result.stdout.strip()!r}")
    return str(Path(selected).resolve()), version[1], result.stdout.strip()


def _unique_object(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        _require(key not in result, f"Duplicate field in native result: {key}")
        result[key] = value
    return result


def _invalid_constant(value: str) -> None:
    raise GimpRuntimeError(f"Non-finite number in native result: {value}")


def run_batch(executable: str, directory: Path, environment: dict[str, str], request: dict,
              worker: Path, *, timeout: int, no_data: bool = False) -> tuple[dict, dict]:
    """Run a trusted local worker with JSON input and require its JSON result.

    ``directory`` must be a fresh temporary directory owned by the caller.
    Resource paths are isolated even when ``no_data`` is false; that case is
    used by the native pattern/palette qualification command.
    """
    input_path, output_path = directory / "request.json", directory / "response.json"
    _require(not output_path.exists(), "Native batch work directory already has a result")
    input_path.write_text(json.dumps(request, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
    gimprc = directory / "profile" / "gimprc"
    gimprc.write_text('(pattern-path "${gimp_dir}/patterns")\n'
                      '(palette-path "${gimp_dir}/palettes")\n', encoding="utf-8")
    system_gimprc = directory / "system-gimprc"
    system_gimprc.write_text("# Isolated Slopaterial native batch work.\n", encoding="utf-8")
    environment = dict(environment, SLOPATERIAL_GIMP_PROBE=str(worker),
                       SLOPATERIAL_GIMP_INPUT=str(input_path), SLOPATERIAL_GIMP_OUTPUT=str(output_path))
    command = "import os, runpy; runpy.run_path(os.environ['SLOPATERIAL_GIMP_PROBE'], run_name='__main__')"
    arguments = [executable, "--new-instance", "--no-interface", "--no-fonts", "--no-splash",
                 "--console-messages", "--stack-trace-mode=never", "--system-gimprc", str(system_gimprc),
                 "--gimprc", str(gimprc), "--batch-interpreter=python-fu-eval", "--batch", command, "--quit"]
    if no_data:
        arguments.insert(1, "--no-data")
    try:
        result = subprocess.run(arguments, env=environment, capture_output=True, text=True,
                                encoding="utf-8", errors="replace", timeout=timeout, check=False)
    except subprocess.TimeoutExpired as exc:
        raise GimpRuntimeError(f"GIMP native check exceeded {timeout} seconds") from exc
    diagnostics = {"exit_code": result.returncode, "stdout": result.stdout, "stderr": result.stderr}
    if result.returncode != 0:
        raise GimpRuntimeError(f"GIMP exited with code {result.returncode}", diagnostics)
    if not output_path.is_file():
        raise GimpRuntimeError("GIMP produced no native result; check that its python-fu-eval batch interpreter is available", diagnostics)
    try:
        _require(output_path.stat().st_size <= 10 * 1024 * 1024, "Native result exceeds 10 MiB")
        response = json.loads(output_path.read_text(encoding="utf-8"), object_pairs_hook=_unique_object,
                              parse_constant=_invalid_constant)
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise GimpRuntimeError(f"GIMP produced invalid result JSON: {exc}", diagnostics) from exc
    return response, diagnostics
