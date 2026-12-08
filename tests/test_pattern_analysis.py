"""Exact period proofs and cases in which alpha alone can mislead."""
import hashlib
from pathlib import Path
import sys
import tempfile
import unittest

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from analyze_patterns import PatternAnalysisError, analyze_pattern, analyze_patterns, analyze_rgba


class AlphaPeriodTests(unittest.TestCase):
    def fixture(self):
        pixels = np.zeros((12, 20, 4), dtype=np.uint8)
        pixels[1::3, 2::5, 3] = 188
        return pixels

    def test_non_power_of_two_tile_has_exact_cyclic_period(self):
        result = analyze_rgba(self.fixture())
        self.assertEqual(result["alpha_period_px"], {"x": 5, "y": 3})
        self.assertEqual(result["repeats_per_png"], {"x": 4, "y": 4})
        self.assertTrue(result["visible_period_proven"])

    def test_one_changed_ink_pixel_breaks_short_period_on_both_axes(self):
        pixels = self.fixture()
        pixels[1, 2, 3] = 187
        result = analyze_rgba(pixels)
        self.assertEqual(result["alpha_period_px"], {"x": 20, "y": 12})
        self.assertEqual(result["whole_tile_boundary_reproduced_interior"], {"x": False, "y": False})

    def test_cropped_nondividing_pattern_has_no_false_cyclic_period(self):
        pixels = self.fixture()[:, :19]
        result = analyze_rgba(pixels)
        self.assertEqual(result["alpha_period_px"], {"x": 19, "y": 3})

    def test_hidden_rgb_does_not_spoil_visible_ink_proof(self):
        pixels = self.fixture()
        pixels[0, 0, :3] = (255, 17, 93)
        result = analyze_rgba(pixels)
        self.assertTrue(result["visible_period_proven"])
        self.assertEqual(result["visible_rgb"], [0, 0, 0])

    def test_colour_change_at_visible_pixel_prevents_alpha_only_claim(self):
        pixels = self.fixture()
        pixels[1, 2, :3] = (50, 0, 0)
        result = analyze_rgba(pixels)
        self.assertEqual(result["alpha_period_px"], {"x": 5, "y": 3})
        self.assertFalse(result["visible_period_proven"])
        self.assertIsNone(result["visible_rgb"])

    def test_empty_transparency_is_trivial_not_visible_ink(self):
        result = analyze_rgba(np.zeros((2, 3, 4), dtype=np.uint8))
        self.assertEqual(result["alpha_period_px"], {"x": 1, "y": 1})
        self.assertEqual(result["nonzero_alpha_fraction"], 0)
        self.assertIsNone(result["visible_rgb"])

    def test_invalid_input_is_rejected(self):
        for pixels in (np.zeros((2, 2, 3), dtype=np.uint8), np.zeros((2, 2, 4)), np.zeros((0, 2, 4), dtype=np.uint8)):
            with self.subTest(shape=pixels.shape, dtype=pixels.dtype), self.assertRaises(PatternAnalysisError):
                analyze_rgba(pixels)

    def test_source_bytes_are_verified_before_period_measurement(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "fixture.png"
            image = Image.new("RGBA", (1024, 1024), (0, 0, 0, 0))
            image.save(path)
            image.close()
            asset = {"id": "fixture:ink", "path": "fixture.png", "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
            self.assertEqual(analyze_pattern(root, asset)["alpha_period_px"], {"x": 1, "y": 1})
            with path.open("ab") as stream:
                stream.write(b"changed")
            with self.assertRaisesRegex(PatternAnalysisError, "SHA-256 mismatch"):
                analyze_pattern(root, asset)


class OriginalPatternTests(unittest.TestCase):
    def test_all_original_periods_and_ink_levels_are_bound_to_sources(self):
        expected = [(32, 32), (16, 16), (32, 32), (32, 32), (16, 1), (1, 16),
                    (64, 64), (64, 32), (64, 64), (128, 128), (64, 64), (16, 16)]
        report = analyze_patterns(ROOT)
        self.assertEqual(len(report["assets"]), 12)
        self.assertFalse(report["production_approved"])
        for asset, (x, y) in zip(report["assets"], expected):
            with self.subTest(asset=asset["id"]):
                self.assertEqual(asset["alpha_period_px"], {"x": x, "y": y})
                self.assertEqual([entry["alpha"] for entry in asset["alpha_histogram"]], [0, 188])
                self.assertEqual(sum(entry["pixels"] for entry in asset["alpha_histogram"]), 1024 * 1024)
                self.assertEqual(asset["visible_rgb"], [18, 22, 24])
                self.assertTrue(asset["visible_period_proven"])
                self.assertEqual(asset["whole_tile_boundary_reproduced_interior"], {"x": True, "y": True})


if __name__ == "__main__":
    unittest.main()
