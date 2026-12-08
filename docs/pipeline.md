# Source verification and GIMP pattern exports

For ordinary colour swatches, see [GIMP colour-palette exports](palettes.md).
For a new generated-reference pack, see [reference-pack registration](reference-packs.md).
To check actual pattern and palette loading in an installed GIMP 3, see
[native GIMP qualification](native-gimp.md).
To continue a source-bound gallery preview as layers, see
[editable GIMP drawing setups](editable-drawings.md) or
[OpenRaster exchange drawings](openraster.md).

The source PNGs and JSONL catalogs remain the authority. These commands verify
their contents and create derived exports; they never modify texture pixels,
move assets between maturity folders, or declare production acceptance.

Run commands from the repository root using Python 3.10 or newer. PNG and PAT
checks need Pillow. Repeat diagnostics also need NumPy. The root installation
instructions provide the supported dependency versions.

## Verify the collection

```sh
python tools/verify_import.py
python mediumqual/material_texture_pack_02/tools/verify_assets.py
```

`verify_import.py` checks every discovered pack's stored SHA-256, real PNG
format, dimensions, and colour mode. It preserves the original collection's
10 + 46 source records, including the single pale-concrete lossless PNG
re-encode and its separate decoded RGB digest. New, separately named packs
are included in integrity checks without changing those historical counts.
The retained Pack 02 source manifest is cross-checked against the catalog for
asset IDs, categories, dimensions, filenames, base colours, and seam metrics.

Every integrity condition is an explicit runtime check. Running Python with
`-O` does not disable verification. A mismatch produces a nonzero exit code
and a specific error. Missing source files, traversal outside the pack,
duplicate metadata, and invalid catalog fields also fail.

Pack 02 repeat checks recompute the recorded raw-channel edge and neighbour
measurements, respecting their original rounding. They also inspect RGBA
patterns composited over black and white. This avoids treating invisible RGB
as a visible defect or averaging a real alpha edge across four channels until
it disappears. The default edge/interior threshold remains `3.0`; the
interior denominator has a floor of one byte-value unit.

These numerical measurements do not establish a good visual repeat. Inspect
the material tiled at its intended working scale. Rough-reference packs do
not receive Pack 02's periodic-candidate assessment merely because a numeric
ratio is low.

For automation, add `--json`. Successful JSON reports have `"status":"pass"`;
failures have `"status":"fail"` and an `error` string, with exit code 1.
`--root PATH` can validate a separate checkout without changing the script.

```sh
python -O tools/verify_import.py --json
python mediumqual/material_texture_pack_02/tools/verify_assets.py --json
```

## Reconstruct original GIMP PAT files

```sh
python mediumqual/material_texture_pack_02/tools/generate_gimp_pat.py --output exported_PAT
```

The default selection reconstructs all 46 original Pack 02 patterns. Each PNG
is checked before decoding. Each RGBA PAT is then checked against its original
historical SHA-256. No historical PAT files are invented for Pack 01 or other
packs without PAT metadata.

Select a smaller set by asset ID or category. Repeat a selector to include
several values; category filters narrow the selected IDs. A bare source ID is
accepted only when it identifies exactly one asset. Use the full `pack:id`
when necessary.

```sh
python mediumqual/material_texture_pack_02/tools/generate_gimp_pat.py --category metals --output exported_metals
python mediumqual/material_texture_pack_02/tools/generate_gimp_pat.py --id material_texture_pack_02:01_Satin_Brass --id material_texture_pack_02:07_Technical_Square_Grid --output exported_selection
```

Every export includes `patterns-manifest.json`, with source paths, source and
stored PNG hashes, exact PAT hashes, dimensions, display names, and sizes.
Its bytes are deterministic for a given selection; it contains no timestamp
or machine-specific directory. This manifest can travel with the patterns.

### Existing files are preserved by default

All selected sources, reconstructed pattern hashes, and destination files are
validated before publishing anything. Existing identical files are reused
without rewriting them. Existing differing files are an error. Symbolic-link
destinations, case-insensitive filename conflicts, nonportable filenames, and
outputs inside source maturity folders or Git data are rejected.

Use `--replace` only when deliberately replacing modified export files.
Unselected files are never deleted. The export manifest describes the current
selection; if changing a selection in the same directory changes that manifest,
use a new directory or explicitly replace it.

```sh
python mediumqual/material_texture_pack_02/tools/generate_gimp_pat.py --output exported_PAT --dry-run
python mediumqual/material_texture_pack_02/tools/generate_gimp_pat.py --output exported_PAT --verify-only
python mediumqual/material_texture_pack_02/tools/generate_gimp_pat.py --output exported_PAT --replace
```

`--dry-run` performs validation and reports the proposed writes without making
the output directory. `--verify-only` checks all selected files and the manifest
already exist and are exact; it makes no changes. Both support `--json`.

Each published file is written atomically, and the manifest is published last.
A disk or permission failure during publication can leave a partial collection;
rerunning completes missing outputs while reusing exact files. This is not a
multi-file transaction. Staging the complete set needs roughly the size of the
uncompressed PAT selection in temporary storage, in addition to final output.

## Reusable Python interfaces

`tools/pattern_io.py` provides `build_pat(source_path, display_name) -> bytes`
and `parse_pat(data) -> dict`. The parser validates the GIMP v1 header, UTF-8
name, positive dimensions, channel count, and exact pixel payload length.
Encoding is deliberately separate from catalog certification: callers must
check the source PNG and expected PAT hashes.

`tools/material_pipeline.py` provides `verify_asset`, `verify_sources`,
`verify_source_manifest`, `verify_seams`, `seam_metrics`,
`visible_seam_metrics`, and `export_patterns`. It uses normalized records from
[`tools/catalog.py`](../tools/catalog.py); see [the catalog guide](catalog.md).

`tools/drawing.py` provides format-neutral `read_recipe`, `render_plan`,
`repeat_tile`, `tint_ink`, `backdrop`, and `prepare_resources`. The latter takes
`(root, directory, raw_recipe, recipe, assets, plan)` and returns `canvas`,
`layers` in bottom-to-top order, `originals` in primary/companion order,
`guides`, and `metadata`. It requires no native editor. Its original-layer
paths point to unscaled RGBA staging PNGs; adapters retaining original PNG
containers must separately copy the catalogue's verified stored bytes.

The regression suite includes an independent binary fixture with partial
alpha, all 46 historical PAT hashes, malformed headers, changed source bytes,
optimized-Python corruption checks, invisible RGB and visible alpha seams,
late-batch conflicts, explicit replacement, idempotent reruns, filename
collisions, and symlink preservation.

```sh
python -m unittest discover -s tests -p 'test_pipeline*.py' -v
```
