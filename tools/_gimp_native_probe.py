"""Private GIMP 3 Python batch worker for verify_gimp.py.

This worker observes native resources independently of the expected pixel and
palette values. It imports no Slopaterial encoder or catalogue code.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import traceback


def main() -> None:
    response = {"schema_version": 1, "status": "fail"}
    try:
        import gi

        gi.require_version("Gimp", "3.0")
        gi.require_version("Gegl", "0.4")
        gi.require_version("Babl", "0.1")
        from gi.repository import Babl, Gegl, Gimp

        Gegl.init(None)
        response["gimp_version"] = Gimp.version()
        request = json.loads(Path(os.environ["SLOPATERIAL_GIMP_INPUT"]).read_text(encoding="utf-8"))
        patterns = []
        for name in request["pattern_names"]:
            pattern = Gimp.Pattern.get_by_name(name)
            if pattern is None:
                raise RuntimeError(f"GIMP did not load pattern {name!r}")
            success, width, height, channels = pattern.get_info()
            if not success:
                raise RuntimeError(f"GIMP cannot inspect pattern {name!r}")
            # Zero bounding dimensions explicitly request the native size.
            buffer = pattern.get_buffer(0, 0, Babl.format("R'G'B'A u8"))
            pixels = bytes(buffer.get(Gegl.Rectangle.new(0, 0, width, height), 1.0,
                                      "R'G'B'A u8", Gegl.AbyssPolicy.NONE))
            patterns.append({"name": pattern.get_name(), "width": width, "height": height,
                             "channels": channels, "rgba_bytes": len(pixels),
                             "rgba_sha256": hashlib.sha256(pixels).hexdigest()})
            del pixels, buffer
        palettes = []
        for name in request["palette_names"]:
            palette = Gimp.Palette.get_by_name(name)
            if palette is None:
                raise RuntimeError(f"GIMP did not load palette {name!r}")
            colormap, color_count = palette.get_colormap(Babl.format("R'G'B' u8"))
            names = []
            for index in range(palette.get_color_count()):
                success, entry_name = palette.get_entry_name(index)
                if not success:
                    raise RuntimeError(f"GIMP cannot read palette entry {name!r}[{index}]")
                names.append(entry_name)
            palettes.append({"name": palette.get_name(), "columns": palette.get_columns(),
                             "color_count": palette.get_color_count(),
                             "colormap_color_count": color_count,
                             "rgb_bytes": list(colormap), "entry_names": names})
        response.update(status="pass", patterns=patterns, palettes=palettes)
    except Exception as exc:
        response.update(error=f"{type(exc).__name__}: {exc}", traceback=traceback.format_exc())
    # GIMP can return exit code zero after a failed batch command. The parent
    # therefore requires this complete response as well as a successful exit.
    Path(os.environ["SLOPATERIAL_GIMP_OUTPUT"]).write_text(
        json.dumps(response, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
