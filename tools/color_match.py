"""Rank supplied base colours without decoding, recolouring or certifying images.

``oklab-euclidean-v1`` fixes Björn Ottosson's 2021-01-25 direct sRGB matrices,
the sRGB transfer function and ordinary Euclidean distance in OKLab. See
docs/color-matching.md for references, numerical rules and limitations.
"""
from __future__ import annotations

from copy import deepcopy
import math
import re
from typing import Sequence


METHOD = "oklab-euclidean-v1"
DISTANCE_SCALE = 1_000_000_000
_HEX = re.compile(r"#(?:[0-9A-Fa-f]{3}|[0-9A-Fa-f]{6})\Z")
_ASSET_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*:[A-Za-z0-9][A-Za-z0-9_.-]*\Z")


class ColorMatchError(ValueError):
    """A target colour, asset identity or ranking option is not supported."""


def parse_color(value: object) -> tuple[int, int, int]:
    """Read #RGB, #RRGGBB, or three integer sRGB channels in 0..255.

    RGB tuples/lists use byte values, never normalized floats. Alpha syntax,
    named colours, booleans and implicit clipping are deliberately unsupported.
    """
    if isinstance(value, str) and _HEX.fullmatch(value):
        digits = value[1:]
        if len(digits) == 3:
            digits = "".join(channel * 2 for channel in digits)
        return tuple(int(digits[offset:offset + 2], 16) for offset in (0, 2, 4))
    if (isinstance(value, (tuple, list)) and len(value) == 3
            and all(type(channel) is int and 0 <= channel <= 255 for channel in value)):
        return tuple(value)
    raise ColorMatchError("colour must be #RGB, #RRGGBB, or three integer sRGB channels from 0 to 255")


def _linear_channel(channel: int) -> float:
    value = channel / 255.0
    return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4


def srgb_to_oklab(rgb: object) -> tuple[float, float, float]:
    """Convert an 8-bit sRGB colour to the fixed v1 OKLab coordinates (L 0..1).

    Coefficients: https://bottosson.github.io/posts/oklab/ (2021-01-25 update).
    The author makes the conversion code available in the public domain.
    Positive byte inputs keep LMS nonnegative; pow(x, 1/3) is therefore safe.
    Keep the order of these operations in other implementations of v1.
    """
    red, green, blue = (_linear_channel(channel) for channel in parse_color(rgb))
    long = 0.4122214708 * red + 0.5363325363 * green + 0.0514459929 * blue
    medium = 0.2119034982 * red + 0.6806995451 * green + 0.1073969566 * blue
    short = 0.0883024619 * red + 0.2817188376 * green + 0.6299787005 * blue
    long_root = long ** (1.0 / 3.0)
    medium_root = medium ** (1.0 / 3.0)
    short_root = short ** (1.0 / 3.0)
    return (
        0.2104542553 * long_root + 0.7936177850 * medium_root - 0.0040720468 * short_root,
        1.9779984951 * long_root - 2.4285922050 * medium_root + 0.4505937099 * short_root,
        0.0259040371 * long_root + 0.7827717662 * medium_root - 0.8086757660 * short_root,
    )


def rank_by_color(assets: Sequence[dict], target: object, limit: int | None = None) -> list[dict]:
    """Return independent copies, nearest supplied base colour first.

    Assets without base_rgb are omitted. Distance is rounded half up to 1e-9;
    equal keys use the exact ASCII namespaced ID, independent of input order.
    A color_match annotation is added only to these copies, never the source
    records. The existing authored/approximate base_rgb_basis is retained.
    """
    target_rgb = parse_color(target)
    target_lab = srgb_to_oklab(target_rgb)
    target_hex = "#" + "".join(f"{channel:02x}" for channel in target_rgb)
    if limit is not None and (type(limit) is not int or limit < 0):
        raise ColorMatchError("limit must be a non-negative integer")
    seen = set()
    ranked = []
    for asset in assets:
        if not isinstance(asset, dict):
            raise ColorMatchError("colour ranking requires normalized asset dictionaries")
        identifier = asset.get("id")
        if not isinstance(identifier, str) or not _ASSET_ID.fullmatch(identifier):
            raise ColorMatchError("colour ranking requires ASCII namespaced asset IDs")
        if identifier.casefold() in seen:
            raise ColorMatchError(f"duplicate asset ID for colour ranking: {identifier}")
        seen.add(identifier.casefold())
        if asset.get("base_rgb") is None:
            continue
        if not isinstance(asset["base_rgb"], (tuple, list)):
            raise ColorMatchError(f"{identifier}: base_rgb must contain three integer channels")
        try:
            lightness, red_green, blue_yellow = srgb_to_oklab(asset["base_rgb"])
        except ColorMatchError as exc:
            raise ColorMatchError(f"{identifier}: invalid base_rgb: {exc}") from exc
        delta_l = lightness - target_lab[0]
        delta_a = red_green - target_lab[1]
        delta_b = blue_yellow - target_lab[2]
        distance = math.sqrt(delta_l * delta_l + delta_a * delta_a + delta_b * delta_b)
        units = math.floor(distance * DISTANCE_SCALE + 0.5)
        ranked.append((units, identifier, asset))
    ranked.sort(key=lambda item: (item[0], item[1]))
    results = []
    for units, _, asset in ranked[:limit]:
        copied = deepcopy(asset)
        copied["color_match"] = {"method": METHOD, "target_rgb": list(target_rgb),
                                 "target_hex": target_hex, "distance_oklab": units / DISTANCE_SCALE}
        results.append(copied)
    return results
