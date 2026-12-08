#!/usr/bin/env python3
"""Rebuild exact original GIMP patterns with safe selection and verification.

Pillow is required. Existing differing files are preserved unless --replace
is deliberately supplied. Unselected files are never removed. Run --help
for selection, dry-run, verification-only, and machine-readable reports.
"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tools"))
from material_pipeline import patterns_main
from pattern_io import build_pat

# Preserve the encoding helper used by the original import script.
build = build_pat


if __name__ == "__main__":
    raise SystemExit(patterns_main())
