"""Native qualification protocol failures and source/profile isolation.

The real, optional integration command is tools/verify_gimp.py. These tests do
not install GIMP or treat mocked observations as native compatibility evidence.
"""
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from verify_gimp import (GimpVerificationError, _find_gimp, _isolated_environment,
                         _prepare_resources, _run_native, validate_native_response)


class NativeResponseTests(unittest.TestCase):
    def setUp(self):
        self.expected = {
            "patterns": [{"name": "Partial alpha", "width": 2, "height": 1, "channels": 4,
                          "rgba_bytes": 8, "rgba_sha256": hashlib.sha256(bytes((18, 22, 24, 0, 8, 9, 10, 188))).hexdigest()}],
            "palettes": [{"name": "Étude", "columns": 2, "color_count": 2, "colormap_color_count": 2,
                          "rgb_bytes": [1, 2, 3, 4, 5, 6], "entry_names": ["Shell — ivory", "Trim — brass"]}],
        }
        self.observed = {"schema_version": 1, "status": "pass", "gimp_version": "3.0.4", **deepcopy(self.expected)}

    def test_complete_native_observations_are_required(self):
        validate_native_response(self.expected, self.observed, "3.0.4")
        cases = [({}, "schema"), ({**self.observed, "status": "fail", "error": "PAT not loaded"}, "PAT not loaded"),
                 ({**self.observed, "gimp_version": "3.2.0"}, "version"),
                 ({**self.observed, "patterns": []}, "inventory"),
                 ({**self.observed, "palettes": [None]}, "records")]
        for response, message in cases:
            with self.subTest(message=message), self.assertRaisesRegex(GimpVerificationError, message):
                validate_native_response(self.expected, response, "3.0.4")

    def test_native_pixel_geometry_channels_and_digest_mismatches_fail(self):
        for field, value in (("width", 1), ("height", 2), ("channels", 3), ("rgba_bytes", 6),
                             ("rgba_sha256", "0" * 64), ("name", "Renamed"), ("width", 2.0)):
            observed = deepcopy(self.observed)
            observed["patterns"][0][field] = value
            with self.subTest(field=field, value=value), self.assertRaises(GimpVerificationError):
                validate_native_response(self.expected, observed, "3.0.4")

    def test_palette_rgb_unicode_names_order_and_columns_must_match(self):
        changes = (("rgb_bytes", [1, 2, 3, 4, 5, 7]), ("entry_names", ["Trim — brass", "Shell — ivory"]),
                   ("entry_names", ["Shell - ivory", "Trim — brass"]), ("columns", 0),
                   ("color_count", 1), ("colormap_color_count", 1))
        for field, value in changes:
            observed = deepcopy(self.observed)
            observed["palettes"][0][field] = value
            with self.subTest(field=field), self.assertRaisesRegex(GimpVerificationError, field):
                validate_native_response(self.expected, observed, "3.0.4")

    def test_duplicate_native_names_cannot_hide_a_missing_pattern(self):
        expected = deepcopy(self.expected)
        expected["patterns"].append({**expected["patterns"][0], "name": "Second pattern"})
        observed = deepcopy(self.observed)
        observed["patterns"].append(dict(observed["patterns"][0]))
        with self.assertRaisesRegex(GimpVerificationError, "duplicate"):
            validate_native_response(expected, observed, "3.0.4")


class NativeIsolationTests(unittest.TestCase):
    def test_profile_environment_does_not_reuse_or_modify_owner_settings(self):
        original = {"GIMP3_DIRECTORY": "/owner/gimp", "GIMP3_DATADIR": "/owner/materials", "HOME": "/owner", "PATH": "/bin"}
        with tempfile.TemporaryDirectory() as temporary, patch.dict(os.environ, original, clear=True):
            directory = Path(temporary)
            environment = _isolated_environment(directory)
            self.assertEqual(dict(os.environ), original)
            self.assertEqual(environment["HOME"], "/owner")
            self.assertNotIn("GIMP3_DATADIR", environment)
            for name in ("GIMP3_DIRECTORY", "GIMP3_CACHEDIR", "GIMP3_TEMPDIR", "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME"):
                self.assertTrue(Path(environment[name]).is_relative_to(directory))
                self.assertTrue(Path(environment[name]).is_dir())

    def test_success_exit_without_batch_response_is_a_failure(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            environment = _isolated_environment(directory)
            fake = subprocess.CompletedProcess(["gimp"], 0, "batch command executed successfully", "")
            with patch("gimp_runtime.subprocess.run", return_value=fake), self.assertRaisesRegex(GimpVerificationError, "no native result"):
                _run_native("gimp", directory, environment, {"patterns": [], "palettes": []}, 10)
            request = json.loads((directory / "request.json").read_text())
            self.assertEqual(set(request), {"pattern_names", "palette_names"})

    def test_engine_absence_unsupported_version_and_timeout_are_explicit(self):
        with patch("gimp_runtime.shutil.which", return_value=None), self.assertRaisesRegex(GimpVerificationError, "not found"):
            _find_gimp(None, {})
        old = subprocess.CompletedProcess(["gimp"], 0, "GNU Image Manipulation Program version 2.10.38", "")
        with patch("gimp_runtime.shutil.which", return_value="/engine/gimp"), patch("gimp_runtime.subprocess.run", return_value=old):
            with self.assertRaisesRegex(GimpVerificationError, "requires GIMP 3"):
                _find_gimp("gimp", {})
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            environment = _isolated_environment(directory)
            with patch("gimp_runtime.subprocess.run", side_effect=subprocess.TimeoutExpired("gimp", 1)):
                with self.assertRaisesRegex(GimpVerificationError, "exceeded 1 seconds"):
                    _run_native("gimp", directory, environment, {"patterns": [], "palettes": []}, 1)

    def test_versioned_gimp_three_is_not_masked_by_generic_gimp_two(self):
        binaries = {"gimp-console": "/engine/gimp-console", "gimp-console-3.0": "/engine/gimp-console-3.0"}
        def version(arguments, **kwargs):
            number = "3.0.4" if arguments[0].endswith("3.0") else "2.10.38"
            return subprocess.CompletedProcess(arguments, 0, "GNU Image Manipulation Program version " + number, "")
        with patch("gimp_runtime.shutil.which", side_effect=binaries.get), patch("gimp_runtime.subprocess.run", side_effect=version):
            engine, number, _ = _find_gimp(None, {})
            self.assertTrue(engine.endswith("gimp-console-3.0"))
            self.assertEqual(number, "3.0.4")
            with self.assertRaisesRegex(GimpVerificationError, "requires GIMP 3"):
                _find_gimp("gimp-console", {})

    def test_staged_resources_are_exact_copies_and_bind_the_native_expectations(self):
        with tempfile.TemporaryDirectory() as temporary:
            root, work = Path(temporary) / "repository", Path(temporary) / "native"
            root.mkdir(); work.mkdir()
            pixels = bytes((18, 22, 24, 0, 18, 22, 24, 188, 7, 11, 19, 255, 1, 2, 3, 64))
            source = root / "partial.png"
            Image.frombytes("RGBA", (2, 2), pixels).save(source)
            original = source.read_bytes()
            name = "Partial alpha"
            encoded_name = name.encode("utf-8") + b"\0"
            pat = struct.pack(">6I", 24 + len(encoded_name), 1, 2, 2, 4, 0x47504154) + encoded_name + pixels
            asset = {"id": "fixture:partial", "path": "partial.png", "sha256": hashlib.sha256(original).hexdigest(),
                     "source_sha256": "a" * 64,
                     "dimensions": [2, 2], "mode": "RGBA", "pat": {"display_name": name, "sha256": hashlib.sha256(pat).hexdigest()}}
            expected = _prepare_resources(root, work, [asset], [])
            self.assertEqual(source.read_bytes(), original)
            self.assertEqual((work / "profile/patterns/slopaterial-png-0000.png").read_bytes(), original)
            self.assertEqual((work / "profile/patterns/slopaterial-pat-0000.pat").read_bytes(), pat)
            self.assertEqual([item["rgba_sha256"] for item in expected["patterns"]], [hashlib.sha256(pixels).hexdigest()] * 2)
            self.assertEqual([item["channels"] for item in expected["patterns"]], [4, 4])
            self.assertEqual(expected["patterns"][0]["stored_png_sha256"], hashlib.sha256(original).hexdigest())
            self.assertEqual(expected["patterns"][0]["original_source_sha256"], "a" * 64)
            bad = dict(asset, sha256="0" * 64)
            with self.assertRaisesRegex(GimpVerificationError, "PNG SHA-256 mismatch"):
                _prepare_resources(root, Path(temporary) / "second", [bad], [])
            self.assertEqual(source.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
