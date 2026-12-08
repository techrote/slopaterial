"""Read-only, exact alpha-period diagnostics for the twelve original ink PNGs.

The period search compares the alpha channel only. A separate constant-colour
check determines whether that alpha proof also proves visible ink periodicity.
No image resampling, source modification, or quality promotion takes place.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
from math import isqrt
from pathlib import Path
import sys

if __package__:
    from .catalog import CatalogError, load_catalog, safe_asset_path
else:
    from catalog import CatalogError, load_catalog, safe_asset_path


ROOT = Path(__file__).resolve().parents[1]
PACK = "material_texture_pack_02"


class PatternAnalysisError(ValueError):
    """A source is missing, changed, or unsuitable for these diagnostics."""


def _divisors(value: int) -> list[int]:
    lower = [candidate for candidate in range(1, isqrt(value) + 1) if value % candidate == 0]
    return sorted(set(lower + [value // candidate for candidate in lower]))


def _axis_period(alpha, axis: int) -> int:
    """Find the least cyclic axis period, using exact equality and no roll copy."""
    import numpy as np

    length = alpha.shape[axis]
    for period in _divisors(length):
        if period == length:
            return period
        before = [slice(None), slice(None)]
        after = [slice(None), slice(None)]
        before[axis] = slice(None, -period)
        after[axis] = slice(period, None)
        if np.array_equal(alpha[tuple(before)], alpha[tuple(after)]):
            return period
    raise PatternAnalysisError("No axis period found")  # The full length always qualifies.


def analyze_rgba(pixels) -> dict:
    """Measure a uint8 RGBA array without assuming that hidden RGB is visible.

    Testing divisors is sufficient for a cyclic period: the least positive
    cyclic period divides the array length. Constant visible RGB is a sufficient
    condition for the alpha period to describe the composited ink as well. For
    multicolour artwork we deliberately report only the alpha result.
    """
    import numpy as np

    values = np.asarray(pixels)
    if values.dtype != np.uint8 or values.ndim != 3 or values.shape[2] != 4 or min(values.shape[:2]) < 1:
        raise PatternAnalysisError("Expected a nonempty uint8 RGBA pixel array")
    alpha = values[:, :, 3]
    height, width = alpha.shape
    period_x = _axis_period(alpha, 1)
    period_y = _axis_period(alpha, 0)
    levels, counts = np.unique(alpha, return_counts=True)
    visible = alpha > 0
    ink = values[:, :, :3][visible]
    constant = len(ink) == 0 or bool(np.all(ink == ink[0]))
    return {
        "dimensions": [width, height],
        "alpha_period_px": {"x": period_x, "y": period_y},
        "repeats_per_png": {"x": width // period_x, "y": height // period_y},
        "whole_tile_boundary_reproduced_interior": {"x": period_x < width, "y": period_y < height},
        "alpha_histogram": [{"alpha": int(level), "pixels": int(count)} for level, count in zip(levels, counts)],
        "nonzero_alpha_fraction": round(float(np.count_nonzero(visible)) / alpha.size, 8),
        "visible_rgb_constant": constant,
        "visible_rgb": ink[0].tolist() if constant and len(ink) else None,
        "visible_period_proven": constant,
    }


def analyze_pattern(root: Path, asset: dict) -> dict:
    """Bind diagnostics to the stored bytes of an original 1024-square RGBA PNG."""
    import numpy as np
    from PIL import Image, UnidentifiedImageError

    source = safe_asset_path(root, asset["path"])
    try:
        data = source.read_bytes()
    except OSError as exc:
        raise PatternAnalysisError(f"Cannot read {asset['path']}: {exc}") from exc
    digest = hashlib.sha256(data).hexdigest()
    if digest != asset["sha256"]:
        raise PatternAnalysisError(f"{asset['path']}: stored PNG SHA-256 mismatch")
    try:
        with Image.open(io.BytesIO(data)) as image:
            if image.format != "PNG" or image.mode != "RGBA" or image.size != (1024, 1024) or getattr(image, "n_frames", 1) != 1:
                raise PatternAnalysisError(f"{asset['path']}: expected a static 1024 by 1024 RGBA PNG")
            result = analyze_rgba(np.asarray(image))
    except (OSError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
        raise PatternAnalysisError(f"Cannot decode {asset['path']}: {exc}") from exc
    return {"id": asset["id"], "path": asset["path"], "sha256": digest, **result}


def analyze_patterns(root: Path = ROOT) -> dict:
    """Inspect the twelve original ink overlays, with bounded alpha-only searches."""
    root = Path(root).resolve()
    assets = [asset for asset in load_catalog(root) if asset["pack"] == PACK and asset["category"] == "fill_patterns"]
    if len(assets) != 12 or any(asset["mode"] != "RGBA" or asset["dimensions"] != [1024, 1024] for asset in assets):
        raise PatternAnalysisError("Expected the twelve original Pack 02 RGBA ink overlays")
    return {
        "schema_version": 1,
        "method": "exact alpha equality at axis divisors in ascending order; constant visible RGB checked separately",
        "scope": "twelve original Pack 02 ink overlays at native pixel resolution",
        "production_approved": False,
        "limitations": [
            "Exact alpha periodicity proves no artistic acceptance, colour calibration, or physical scale.",
            "Visible periodicity is proved only when all nontransparent pixels share one RGB colour; hidden RGB is ignored.",
            "Resampling, background contrast, and repeated motif visibility still require review at the intended output scale.",
        ],
        "assets": [analyze_pattern(root, asset) for asset in sorted(assets, key=lambda asset: asset["id"])],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT, help="Slopaterial checkout (defaults to this script's repository)")
    args = parser.parse_args(argv)
    try:
        report = analyze_patterns(args.root)
    except (CatalogError, PatternAnalysisError, OSError, ImportError) as exc:
        print(f"Pattern analysis error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, sort_keys=True, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
