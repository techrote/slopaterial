# Portable preview recipes

A preview recipe keeps a useful material-and-ink combination together with its
view settings. It is a small JSON document; it does not flatten, recolour or
resample any source PNG. The original textures remain the deliverable.

## Save and reopen

Open a texture in the gallery, choose an optional companion layer, then adjust
repeat, scale, background, ink strength and seam guides. **Save preview recipe**
downloads `slopaterial-preview-<source-id>.json`.

The [starter recipes](../examples/previews/README.md) provide three complete
source-bound examples: brass/grid, blue paper/crosshatch and ivory paper/stipple.

**Open recipe** in the header or inspector restores that composition and adds
its textures to the current selection. The same opener accepts ordinary saved
selections and curated palette JSON. Opening those shows the selected textures
without inventing a composition. Existing selected IDs are kept in every case.

Imports are completely validated before the gallery changes its selection or
preview. Unknown assets, changed identities, unsupported versions, invalid
settings and incompatible layer pairs leave the current work intact and display
an error. A later file selection supersedes an earlier import still being read.

## Source identity

The `stored_sha256` map binds the primary texture and optional companion to the
PNG identities recorded in the current catalog. It uses **stored PNG bytes**,
not the historical original-container checksum. This distinction matters for
the pale concrete reference whose container was losslessly re-encoded during
the original import.

The browser checks this binding against its embedded catalog. It does not
re-read arbitrary local source bytes through a filesystem API. Run
`python tools/build_gallery.py --check` or the source-integrity tools to verify
that the physical PNGs still match that catalog; the bundle exporter also
verifies selected source bytes.

## Version 1 contract

The top level retains the existing selection envelope:

| Field | Meaning |
| --- | --- |
| `schema_version` | `1`, the existing selection format. |
| `asset_ids` | Unique namespaced source IDs. Must include the primary and companion; extra selected assets are allowed. |
| `title` | Optional descriptive metadata. It does not control rendering or source identity. |
| `preview` | The strict preview object described below. |

Every preview field is required. Unknown preview keys are rejected so a typo
cannot silently substitute a default. Additional top-level descriptive metadata
is permitted for compatibility with ordinary selections and curated palettes.

| Preview field | Accepted value |
| --- | --- |
| `schema_version` | `1`. |
| `primary_id` | Existing namespaced ID included in `asset_ids`. |
| `companion_id` | `null`, or an existing selected ID with the opposite alpha type from the primary. |
| `stored_sha256` | An object with exactly the primary ID and, if present, companion ID as keys. Each value is the matching 64-character lowercase stored PNG digest. |
| `repeats` | Integer `1`, `2` or `3`; applies to the primary texture. |
| `scale_percent` | Finite integer from `5` through `150`, as a percentage of native display scale. `50` means 0.5 CSS pixel per source pixel; `100` maps one source pixel to one CSS pixel. |
| `fit_to_viewport` | Boolean. When true, reopen computes a fitting scale for the current viewport; the stored percentage records the originating view. |
| `background` | `paper`, `white`, `dark` or `checker`. |
| `ink_opacity_percent` | Finite integer from `0` through `100`. |
| `seam_guides` | Boolean; guides follow the primary tile boundaries. |

The companion can be an opaque material beneath a primary ink pattern or an
ink pattern above a primary opaque material. Two opaque surfaces, two ink
patterns, repeated IDs and digest-map extras are rejected. Both layers retain
their own dimensions at the same source-pixel scale, so a 1254-pixel reference
and a 1024-pixel overlay keep different repeat intervals.

The machine-readable [JSON Schema](../schemas/preview-recipe.schema.json)
describes the document structure and bounds. Catalog-dependent checks—asset
existence, inclusion, opposite alpha types and digest equality—remain semantic
validation in the gallery and export tooling.

## Use with source bundles

The recipe's selection envelope works with the existing exporter:

```sh
python tools/export_bundle.py --selection slopaterial-preview-01_Satin_Brass.json --output preview-sources.zip --include-pat
python tools/export_bundle.py --verify preview-sources.zip
```

The PNGs in that bundle remain source files. Preview scale, opacity and backdrop
are instructions for viewing them, not new texture variants. The exporter keeps
the validated recipe in the archive's `selection.json`, preserving its preview
and descriptive metadata. Extract that file and use **Open recipe** in a matching
full Slopaterial checkout to reopen the working composition. Archive verification
rechecks the preview's IDs, source identities and material/ink compatibility.

## Regression coverage

`node --test tests/test_gallery_core.cjs` checks recipe round trips, optional
companions, strict keys, finite integer bounds, compatible alpha pairing,
source identity mismatches and missing selection IDs. The optional real-browser
suite exercises save/reopen through native file controls and confirms that
rejected recipe imports preserve both the current preview and selection.
