# Find a material near a colour

Colour search ranks materials by their supplied `base_rgb` values. It helps
find a starting point for a palette when you already have a target colour.
The values are **authored material bases or approximate reference colours**,
as labelled in each result. They are not calibrated measurements of a surface,
an image-wide appearance model, or a test of repeat quality.

```sh
python tools/catalog.py list --near-color "#648a6a" --limit 6
python tools/catalog.py search metal --near-colour "#becbb5" --stage mediumqual --limit 5
python tools/catalog.py list --pack material_texture_pack_03 --near-color "#373938" --format json
python tools/catalog.py list --category paper --near-color "#fff" --format paths
```

Both spellings, `--near-color` and `--near-colour`, work. Quote the colour in
your shell so its leading `#` reaches Python. Targets accept `#RGB` or
`#RRGGBB`, case-insensitively; `#abc` means `#aabbcc`. Named colours, alpha hex
values and missing `#` prefixes are rejected instead of being guessed.
Python 3.10 or later is sufficient; no image libraries or network are needed.

## How the result order works

All existing query and exact filters still apply. The sequence is:

1. Match the query words, phrases and exclusions, and the requested stage,
   category, pack, kind, tag and alpha filters.
2. Omit assets without a supplied base colour.
3. Rank the remaining values by the fixed `oklab-euclidean-v1` method.
4. Apply `--limit` to that ordered list.

Text relevance does not affect the order once colour matching is active.
Omit `--sort` or use `--sort color`; an explicit conflicting sort, including
`--sort relevance`, reports an error. Conversely, `--sort color` requires a
target. Commands without `--near-color` keep their existing behaviour.

The current transparent ink patterns have `base_rgb: null`, so they do not
appear in a colour search. Their dark source pixels are not silently assigned
as a material base colour. `--alpha yes --near-color "#fff"` therefore returns
an empty result for those patterns. Clear the colour target when looking for
ink overlays.

Table output states the target, the method and the base-colour limitation.
Each row includes its base hex, `authored` or `approximate` basis, and distance.
Lower distance means a nearer supplied value under this method. Distances
are neither percentages nor material quality grades. For the existing
`#648a6a` value, the workshop verdigris copper is first with distance zero;
Sage Enamel and Matte Zinc are nearby alternatives with different physical
appearance and repeat behaviour.

JSON and JSONL results keep the complete normalized asset and add:

```json
{
  "color_match": {
    "method": "oklab-euclidean-v1",
    "target_rgb": [100, 138, 106],
    "target_hex": "#648a6a",
    "distance_oklab": 0.0
  }
}
```

`--format paths` keeps its ordinary one-path-per-line output in the new rank
order. The annotation exists only on returned result copies. Catalog export,
the shared source index, source PNGs, original metadata and maturity labels
remain unchanged.

To reuse the ranked IDs, choose `--format selection` and save stdout as a UTF-8
JSON file. The [portable selection workflow](catalog.md#save-search-results-as-a-portable-selection)
opens it in the gallery or exports those sources as a ZIP or ordered GPL palette.
It carries compact retrieval context rather than full asset records. An empty
colour result cannot form a usable exporter selection and exits with status 2
in this format.

## Python API

```python
from tools.catalog import load_catalog, select_assets
from tools.color_match import parse_color, rank_by_color, srgb_to_oklab

assets = load_catalog()
nearest = select_assets(
    assets,
    "metal",
    stages=["mediumqual"],
    near_color="#648a6a",
    limit=5,
)

rgb = parse_color("#abc")              # (170, 187, 204)
coordinates = srgb_to_oklab(rgb)         # L, a, b; L uses the 0..1 convention
all_nearest = rank_by_color(assets, [100, 138, 106], limit=5)
```

`parse_color` and `srgb_to_oklab` accept either supported hex form or a tuple/list
of three integer byte channels from 0 through 255. Booleans, floats, missing
channels and out-of-range values are rejected. `rank_by_color` consumes
normalized asset dictionaries with unique ASCII namespaced IDs and supplied
RGB channels or null. It returns independent deep copies, including independent
nested metadata; editing a result does not change an input asset. `limit=0`
returns an empty list after validating the input. Negative, fractional or
boolean limits are rejected.

Direct module errors are `ColorMatchError`, a `ValueError` subclass. The
`select_assets` integration reports them as `CatalogError`; the catalog CLI
uses exit status 2. A valid empty search still exits with status 0.

## Fixed numerical contract

The implementation uses Björn Ottosson's
[direct linear-sRGB-to-OKLab matrices, updated on 25 January 2021](https://bottosson.github.io/posts/oklab/).
The [W3C CSS Color 4 conversion examples](https://www.w3.org/TR/2026/CRD-css-color-4-20261207/#color-conversion-code)
describe the sRGB transfer function, and its
[colour difference section](https://www.w3.org/TR/2026/CRD-css-color-4-20261207/#color-difference-OK)
describes Euclidean distance in OKLab. That pinned W3C document is a Candidate
Recommendation Draft dated 7 December 2026. Its newer distance variants are
not part of this explicitly versioned method.

For reproducible implementations:

1. Interpret each supplied byte channel as sRGB and divide it by 255.
2. Convert each channel `c` to linear light with `c / 12.92` when
   `c <= 0.04045`, otherwise `((c + 0.055) / 1.055) ** 2.4`.
3. Use the fixed direct matrices in
   [`tools/color_match.py`](../tools/color_match.py). Evaluate each three-term
   dot product in the written order, then each LMS cube root as `x ** (1 / 3)`.
   Inputs are restricted to nonnegative sRGB, so signed cube roots are not
   needed. Keep OKLab lightness on its 0..1 convention.
4. Calculate `sqrt(dL*dL + da*da + db*db)` with ordinary double-precision
   arithmetic. Use `floor(distance * 1000000000 + 0.5)` as the integer sort
   key, and divide that key by one billion for `distance_oklab`.
5. Break equal keys by the exact ASCII namespaced ID. Do not use locale-aware
   comparison, case folding or the incoming asset order for this tie.

Quantization limits insignificant floating-point ordering differences. It is
not a proof of identical arithmetic over every possible colour pair, and the
nine printed decimal places describe the algorithm's output precision rather
than the accuracy of the source colour metadata. A different conversion or
distance model must use a new method identifier rather than silently changing
v1.

## Reference fixtures and limits

[`tests/fixtures/color-matching-v1.json`](../tests/fixtures/color-matching-v1.json)
contains the coefficient contract, 16 numerical witnesses, and the complete
64-asset colour inventory from 8 December 2026 with seven full expected
rankings. Future assets may be added without changing this checkpoint subset.
The vectors and rankings were calculated independently using Python Decimal
at 60-digit precision, without importing the implementation under test.

The vectors include black, white, primaries, secondaries, middle grey, byte
values immediately below and above the sRGB transfer breakpoint, and several
mixed colours. A separate W3C sRGB → XYZ D65 → LMS → OKLab calculation provides
an additional reference route. Its higher-precision matrices differ slightly
from the fixed v1 coefficients; that check therefore has a stated tolerance.
Python and browser implementations can consume the same JSON fixtures.

```sh
python -m unittest discover -s tests -p 'test_catalog_color.py' -v
```

Choose the final material in the [gallery](../gallery/index.html) at the intended
scale and repetition. Surface detail, large colour patches, gloss cues,
transparency, neighbouring colours and display settings can all make a
nearest base-colour result look unsuitable in a composition. No distance
threshold in this tool implies colour calibration, accessibility contrast,
seamlessness or production acceptance.
