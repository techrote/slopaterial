"""Independent binary checks for the exact historical GIMP PAT encoding."""
from pathlib import Path
import hashlib
import json
import struct
import sys
import tempfile
import unittest

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from pattern_io import PatternError, build_pat, parse_pat


class PatternIOTests(unittest.TestCase):
    def test_rgba_header_and_alpha_match_source_pixels(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "ink.png"
            pixels = bytes((10, 20, 30, 0, 40, 50, 60, 128, 70, 80, 90, 255))
            image = Image.frombytes("RGBA", (3, 1), pixels)
            image.save(source)
            image.close()
            data = build_pat(source, "Café ink")
        name = "Café ink".encode("utf-8") + b"\0"
        self.assertEqual(struct.unpack(">5I", data[:20]), (24 + len(name), 1, 3, 1, 4))
        self.assertEqual(data[20:24], b"GPAT")
        self.assertEqual(data[24:24 + len(name)], name)
        self.assertEqual(data[24 + len(name):], pixels)

    def test_all_46_original_manifest_hashes(self):
        pack = ROOT / "mediumqual/material_texture_pack_02"
        rows = [json.loads(line) for line in (pack / "catalog.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
        self.assertEqual(len(rows), 46)
        for row in rows:
            with self.subTest(asset=row["id"]):
                data = build_pat(pack / row["path"], row["pat_display_name"])
                self.assertEqual(hashlib.sha256(data).hexdigest(), row["pat_sha256"])
                parsed = parse_pat(data)
                self.assertEqual([parsed["width"], parsed["height"]], row["dimensions"])
                self.assertEqual(parsed["display_name"], row["pat_display_name"])

    def test_parser_rejects_bad_headers_and_payloads(self):
        good = struct.pack(">5I", 29, 1, 1, 1, 4) + b"GPATtest\0" + bytes((1, 2, 3, 4))
        self.assertEqual(parse_pat(good)["pixels"], bytes((1, 2, 3, 4)))
        variants = {
            "truncated": good[:-1],
            "trailing data": good + b"x",
            "magic": good[:20] + b"NOPE" + good[24:],
            "version": good[:4] + struct.pack(">I", 2) + good[8:],
            "empty width": good[:8] + struct.pack(">I", 0) + good[12:],
            "channels": good[:16] + struct.pack(">I", 5) + good[20:],
            "oversized header": struct.pack(">I", 500) + good[4:],
            "unterminated name": good[:28] + b"x" + good[29:],
            "embedded null": good[:25] + b"\0" + good[26:],
            "bad utf8": good[:24] + b"\xff" + good[25:],
        }
        for reason, data in variants.items():
            with self.subTest(reason=reason):
                with self.assertRaises(PatternError):
                    parse_pat(data)

    def test_encoder_rejects_empty_or_ambiguous_display_name_before_opening(self):
        for name in ("", " ", "one\0two", "\ud800"):
            with self.subTest(name=repr(name)):
                with self.assertRaises(PatternError):
                    build_pat(Path("not-opened.png"), name)


if __name__ == "__main__":
    unittest.main()
