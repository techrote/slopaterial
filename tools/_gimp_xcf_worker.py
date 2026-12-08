"""Private GIMP 3 worker: create, save, reopen, and inspect a layered XCF."""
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
        from gi.repository import Gegl, Gio, Gimp

        Gegl.init(None)
        request = json.loads(Path(os.environ["SLOPATERIAL_GIMP_INPUT"]).read_text(encoding="utf-8"))
        width, height = request["canvas"]
        image = Gimp.Image.new_with_precision(width, height, Gimp.ImageBaseType.RGB,
                                             Gimp.Precision.U8_NON_LINEAR)
        image.undo_disable()
        originals = Gimp.GroupLayer.new(image, "Original source tiles (hidden)")
        if not image.insert_layer(originals, None, 0):
            raise RuntimeError("Cannot add the source tile group")
        originals.set_visible(False)

        def add_layer(record: dict, parent=None) -> None:
            layer = Gimp.file_load_layer(Gimp.RunMode.NONINTERACTIVE, image,
                                         Gio.File.new_for_path(record["path"]))
            if layer is None or not image.insert_layer(layer, parent, 0):
                raise RuntimeError(f"Cannot import layer {record['name']!r}")
            if not layer.set_name(record["name"]):
                raise RuntimeError("Cannot name the imported layer")
            layer.set_visible(True)
            layer.set_offsets(0, 0)
            layer.set_mode(Gimp.LayerMode.NORMAL)
            layer.set_composite_space(Gimp.LayerColorSpace.RGB_NON_LINEAR)
            layer.set_opacity(record["opacity"])

        for record in reversed(request["originals"]):
            add_layer(record, originals)
        # Visible layers are supplied bottom-to-top and inserted at zero.
        for record in request["layers"]:
            add_layer(record)
        for position in request["guides"]["horizontal"]:
            image.add_hguide(position)
        for position in request["guides"]["vertical"]:
            image.add_vguide(position)
        for record in request["parasites"]:
            data = Path(record["path"]).read_bytes()
            parasite = Gimp.Parasite.new(record["name"], Gimp.PARASITE_PERSISTENT, data)
            if not image.attach_parasite(parasite):
                raise RuntimeError(f"Cannot attach image metadata {record['name']!r}")
        image.undo_enable()
        if not Gimp.file_save(Gimp.RunMode.NONINTERACTIVE, image,
                              Gio.File.new_for_path(request["output"]), None):
            raise RuntimeError("GIMP did not save the staged XCF")
        image.delete()
        reopened = Gimp.file_load(Gimp.RunMode.NONINTERACTIVE, Gio.File.new_for_path(request["output"]))
        if reopened is None:
            raise RuntimeError("GIMP could not reopen its saved XCF")

        def inspect_layer(layer) -> dict:
            success, x, y = layer.get_offsets()
            if not success:
                raise RuntimeError(f"Cannot inspect layer offsets: {layer.get_name()}")
            record = {"name": layer.get_name(), "group": layer.is_group(),
                      "visible": layer.get_visible(), "opacity": layer.get_opacity(),
                      "offsets": [x, y], "width": layer.get_width(), "height": layer.get_height()}
            if layer.is_group():
                record["children"] = [inspect_layer(child) for child in layer.get_children()]
            else:
                buffer = layer.get_buffer()
                pixels = bytes(buffer.get(Gegl.Rectangle.new(0, 0, layer.get_width(), layer.get_height()),
                                          1.0, "R'G'B'A u8", Gegl.AbyssPolicy.NONE))
                record.update(rgba_bytes=len(pixels), rgba_sha256=hashlib.sha256(pixels).hexdigest(),
                              mode=layer.get_mode().value_nick, blend_space=layer.get_blend_space().value_nick,
                              composite_space=layer.get_composite_space().value_nick)
            return record

        metadata = []
        for record in request["parasites"]:
            parasite = reopened.get_parasite(record["name"])
            if parasite is None:
                raise RuntimeError(f"Saved XCF lost image metadata {record['name']!r}")
            data = bytes(parasite.get_data())
            metadata.append({"name": record["name"], "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
                             "persistent": bool(parasite.get_flags() & Gimp.PARASITE_PERSISTENT)})
        guides = {"horizontal": [], "vertical": []}
        guide = reopened.find_next_guide(0)
        while guide:
            orientation = reopened.get_guide_orientation(guide)
            key = "horizontal" if orientation == Gimp.OrientationType.HORIZONTAL else "vertical"
            guides[key].append(reopened.get_guide_position(guide))
            guide = reopened.find_next_guide(guide)
        for positions in guides.values():
            positions.sort()
        response.update(status="pass", gimp_version=Gimp.version(),
                        canvas=[reopened.get_width(), reopened.get_height()],
                        precision=reopened.get_precision().value_nick,
                        layers=[inspect_layer(layer) for layer in reopened.get_layers()],
                        parasites=metadata, guides=guides)
        reopened.delete()
    except Exception as exc:
        response.update(error=f"{type(exc).__name__}: {exc}", traceback=traceback.format_exc())
    Path(os.environ["SLOPATERIAL_GIMP_OUTPUT"]).write_text(
        json.dumps(response, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
