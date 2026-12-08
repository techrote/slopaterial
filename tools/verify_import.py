#!/usr/bin/env python3
"""Verify all imported source PNGs and retained provenance (Pillow)."""
from material_pipeline import verification_main


if __name__ == "__main__":
    raise SystemExit(verification_main("sources"))
