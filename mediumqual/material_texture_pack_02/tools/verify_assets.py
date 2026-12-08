#!/usr/bin/env python3
"""Verify Pack 02 stored sources and visible repeat seams (Pillow + NumPy)."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tools"))
from material_pipeline import verification_main


if __name__ == "__main__":
    raise SystemExit(verification_main("seams"))
