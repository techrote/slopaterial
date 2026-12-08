"""Format-neutral, bounded rendering of source-bound drawing recipes.

No native editor is required. Prepared layers are bottom-to-top, while the
unscaled originals follow primary/companion order. ``originals[].path`` names
clean RGBA staging PNGs, not the original PNG container bytes; format adapters
that retain those bytes must read the verified catalogue source path instead.
"""
from __future__ import annotations

import hashlib
import io
import math
from pathlib import Path

if __package__:
    from .catalog import load_catalog, safe_asset_path
    from .export_bundle import (MAX_SELECTION_BYTES, prepare_selection_metadata, resolve_selection,
                                strict_json, validate_preview, validate_selection_document)
    from .material_pipeline import verify_generation_metadata
else:
    from catalog import load_catalog, safe_asset_path
    from export_bundle import (MAX_SELECTION_BYTES, prepare_selection_metadata, resolve_selection,
                               strict_json, validate_preview, validate_selection_document)
    from material_pipeline import verify_generation_metadata

MAX_CANVAS_PIXELS = 32_000_000
MAX_CANVAS_SIDE = 8192
BACKGROUNDS = {"paper": "#eee8da", "white": "#ffffff", "dark": "#29312e", "checker": "#f2f2ec"}


class DrawingError(ValueError):
    """A recipe cannot be rendered without changing its recorded meaning."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise DrawingError(message)


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_recipe(root: Path, path: Path) -> tuple[bytes, dict, list[dict]]:
    with Path(path).open("rb") as stream:
        raw = stream.read(MAX_SELECTION_BYTES + 1)
    _require(len(raw) <= MAX_SELECTION_BYTES, "Recipe exceeds the 1 MiB limit")
    document = validate_selection_document(strict_json(raw, "preview recipe"))
    _require("preview" in document, "An editable drawing requires a saved preview recipe, not just a selection or palette")
    selected = resolve_selection(load_catalog(root), document["asset_ids"])
    document = prepare_selection_metadata(document, selected)
    return raw, document, selected


def render_plan(preview: dict, assets: list[dict]) -> dict:
    """Resolve source-pixel geometry without depending on a browser viewport."""
    preview = validate_preview(preview, [asset["id"] for asset in assets], assets)
    by_id = {asset["id"]: asset for asset in assets}
    primary = by_id[preview["primary_id"]]
    companion = by_id.get(preview["companion_id"])
    scale, ink_scale = preview["scale_percent"], preview.get("ink_scale_percent", 100)

    def tile(asset: dict) -> list[int]:
        multiplier = ink_scale if asset["mode"] == "RGBA" else 100
        # Positive half-up rounding matches Math.round, unlike Python's round.
        return [max(1, (dimension * scale * multiplier + 5000) // 10000) for dimension in asset["dimensions"]]

    for asset in (primary, companion):
        if asset is None:
            continue
        for label, dimensions in (("Original source tile", asset["dimensions"]), ("Rendered tile", tile(asset))):
            _require(max(dimensions) <= MAX_CANVAS_SIDE and math.prod(dimensions) <= MAX_CANVAS_PIXELS,
                     f"{label} for {asset['id']} exceeds the {MAX_CANVAS_PIXELS:,}-pixel / {MAX_CANVAS_SIDE}-pixel-side limit; use a smaller source or lower the saved scale/ink scale")
    primary_tile = tile(primary)
    canvas = [dimension * preview["repeats"] for dimension in primary_tile]
    _require(max(canvas) <= MAX_CANVAS_SIDE and math.prod(canvas) <= MAX_CANVAS_PIXELS,
             f"Recipe canvas {canvas[0]}×{canvas[1]} exceeds the {MAX_CANVAS_PIXELS:,}-pixel / {MAX_CANVAS_SIDE}-pixel-side limit; lower the saved scale, ink scale, or repeat count")
    material = companion if primary["mode"] == "RGBA" else primary
    ink = primary if primary["mode"] == "RGBA" else companion
    layer = lambda asset: None if asset is None else {"asset_id": asset["id"], "tile": tile(asset)}
    guides = {"horizontal": [], "vertical": []}
    if preview["seam_guides"]:
        guides = {"horizontal": [primary_tile[1] * index for index in range(1, preview["repeats"])],
                  "vertical": [primary_tile[0] * index for index in range(1, preview["repeats"])]}
    return {"canvas": canvas, "primary_tile": primary_tile, "primary_id": primary["id"],
            "material": layer(material), "ink": layer(ink), "repeats": preview["repeats"],
            "scale_percent": scale, "ink_scale_percent": ink_scale,
            "ink_opacity_percent": preview["ink_opacity_percent"], "ink_color": preview.get("ink_color"),
            "background": preview["background"], "guides": guides, "resampling": "bilinear",
            "fit_to_viewport": preview["fit_to_viewport"], "fit_applied": False,
            "production_approved": False}


def repeat_tile(tile, size: tuple[int, int]):
    """Copy whole/partial tiles without applying alpha a second time."""
    from PIL import Image

    result = Image.new("RGBA", size)
    for y in range(0, size[1], tile.height):
        for x in range(0, size[0], tile.width):
            result.paste(tile, (x, y))
    return result


def tint_ink(image, colour: str | None):
    from PIL import Image

    if colour is None:
        return image.copy()
    tinted = Image.new("RGBA", image.size, colour)
    tinted.putalpha(image.getchannel("A"))
    return tinted


def backdrop(size: tuple[int, int], name: str):
    from PIL import Image, ImageDraw

    if name != "checker":
        return Image.new("RGBA", size, BACKGROUNDS[name])
    check = Image.new("RGBA", (20, 20), BACKGROUNDS["checker"])
    drawing = ImageDraw.Draw(check)
    drawing.rectangle((10, 0, 19, 9), fill="#d9ddd3")
    drawing.rectangle((0, 10, 9, 19), fill="#d9ddd3")
    return repeat_tile(check, size)


def _save_layer(image, path: Path, name: str, opacity: int, role: str, asset_id: str | None = None) -> dict:
    image.info.clear()
    image.save(path, format="PNG")
    return {"path": str(path), "name": name, "opacity": opacity, "role": role,
            "asset_id": asset_id, "width": image.width, "height": image.height,
            "rgba_bytes": image.width * image.height * 4, "rgba_sha256": _digest(image.tobytes())}


def prepare_resources(root: Path, directory: Path, raw_recipe: bytes, recipe: dict,
                      assets: list[dict], plan: dict, *, producer: dict[str, str] | None = None) -> dict:
    from PIL import Image

    producer = {} if producer is None else producer
    _require(isinstance(producer, dict) and all(isinstance(key, str) and key and isinstance(value, str)
             for key, value in producer.items()), "Producer metadata must be a string mapping")
    _require(not set(producer) & {"schema_version", "recipe_sha256", "sources", "render", "unused_selection_ids", "notes"},
             "Producer metadata cannot replace source or recipe bindings")
    by_id = {asset["id"]: asset for asset in assets}
    used_ids = [recipe["preview"]["primary_id"]]
    if recipe["preview"]["companion_id"]:
        used_ids.append(recipe["preview"]["companion_id"])
    originals, sources, tiles = [], [], {}
    for index, identifier in enumerate(used_ids):
        asset = by_id[identifier]
        data = safe_asset_path(root, asset["path"]).read_bytes()
        actual = _digest(data)
        _require(actual == asset["sha256"] == recipe["preview"]["stored_sha256"][identifier],
                 f"{identifier}: source PNG SHA-256 differs from the saved recipe/catalogue")
        verify_generation_metadata(root, asset)
        try:
            with Image.open(io.BytesIO(data)) as image:
                _require(image.format == "PNG" and image.mode == asset["mode"]
                         and list(image.size) == asset["dimensions"] and getattr(image, "n_frames", 1) == 1,
                         f"{identifier}: actual source format, dimensions, or mode differ from the catalogue")
                image.load()
                if asset.get("decoded_rgb_sha256"):
                    _require(_digest(image.convert("RGB").tobytes()) == asset["decoded_rgb_sha256"],
                             f"{identifier}: historical decoded RGB provenance differs")
                tiles[identifier] = image.convert("RGBA")
        except (OSError, Image.DecompressionBombError) as exc:
            raise DrawingError(f"{identifier}: cannot decode the bounded source PNG: {exc}") from exc
        original = _save_layer(tiles[identifier], directory / f"original-{index}.png",
                               "Original — " + asset["title"], 100, "original", identifier)
        originals.append(original)
        sources.append({"id": identifier, "path": asset["path"], "stored_sha256": actual,
                        "source_sha256": asset["source_sha256"], "dimensions": asset["dimensions"],
                        "mode": asset["mode"], "stage": asset["stage"], "quality": asset["quality"],
                        "production_approved": False, "unscaled_rgba_sha256": original["rgba_sha256"],
                        "decoded_rgb_sha256": asset.get("decoded_rgb_sha256"),
                        "transport_note": asset.get("transport_note"), "provenance": asset.get("provenance"),
                        "review": asset.get("review"),
                        "generation_metadata_path": asset.get("generation_metadata_path"),
                        "generation_metadata_sha256": asset.get("generation_metadata_sha256"),
                        "prompt_sha256": asset.get("prompt_sha256"),
                        "generated_at": asset.get("generated_at"), "generator": asset.get("generator")})
    size = tuple(plan["canvas"])
    layers = [_save_layer(backdrop(size, plan["background"]), directory / "backdrop.png",
                          "Backdrop — " + plan["background"], 100, "backdrop")]
    for role in ("material", "ink"):
        setting = plan[role]
        if setting is None:
            continue
        identifier = setting["asset_id"]
        source = tiles[identifier]
        tile = tint_ink(source, plan["ink_color"]) if role == "ink" else source.copy()
        tile = tile.resize(tuple(setting["tile"]), resample=Image.Resampling.BILINEAR)
        tiled = repeat_tile(tile, size)
        opacity = plan["ink_opacity_percent"] if role == "ink" else 100
        layers.append(_save_layer(tiled, directory / f"{role}.png", role.title() + " — " + by_id[identifier]["title"],
                                  opacity, role, identifier))
        del tiled, tile
    metadata = {"generator": "Slopaterial layered drawing renderer", **producer, "schema_version": 1,
                "recipe_sha256": _digest(raw_recipe), "sources": sources, "render": plan,
                "unused_selection_ids": [identifier for identifier in recipe["asset_ids"] if identifier not in used_ids],
                "notes": ["Fit is browser viewport metadata; this document uses the saved scale percentage.",
                          "Bilinear resampling may differ from browser interpolation.",
                          "Visible material/ink layers are editable raster repeats; hidden originals retain unscaled decoded source pixels."]}
    return {"canvas": plan["canvas"], "layers": layers, "originals": originals,
            "guides": plan["guides"], "metadata": metadata}
