# Continue a preview as an OpenRaster drawing

Export a source-bound preview recipe to an editable `.ora` drawing with
separate **Ink**, **Material** and **Backdrop** raster layers. OpenRaster is a
layered image exchange format. Creating and checking this export needs Python
and Pillow; it does not require an installed image editor.

From the repository root:

```sh
python -m pip install -r requirements.txt
python tools/export_ora.py --recipe examples/previews/celadon-grid.json --output dist/celadon-grid.ora
python tools/export_ora.py --verify dist/celadon-grid.ora
```

Use **Save preview recipe** in the browser for your own composition, then pass
that JSON file to `--recipe`. A plain selection or colour palette does not
describe a drawing and is rejected. The source PNG identities recorded in the
recipe must still match the catalogue and actual stored files.

Open the resulting drawing in an editor with OpenRaster support. The
[format's application list](https://www.openraster.org/) includes GIMP, Krita,
MyPaint and Scribus; that list is not a claim that this repository has tested
every editor or version. Native qualification is described in the
[GIMP guide](native-gimp.md).

## Choose a drawing format

| Need | OpenRaster | Native GIMP XCF |
| --- | --- | --- |
| Export without an installed editor | Python and Pillow suffice | Requires GIMP 3 and its Python batch interpreter |
| Editable raster material, ink and backdrop | Yes | Yes |
| Change ink strength after export | Layer opacity remains separate | Layer opacity remains separate |
| Retain original sources | Exact PNG container bytes are used by hidden source layers | Hidden layers retain complete unscaled decoded RGBA pixels |
| Native seam guides | Positions retained in recipe/render metadata | Nonprinting GIMP guides |
| Retain the exact recipe | `slopaterial/recipe.json` inside the archive | Persistent image metadata |
| Verify the original export | Archive, provenance, recipe, stack and pixel checks | Native GIMP save/reopen checks before publication |

See [editable GIMP drawings](editable-drawings.md) for the XCF workflow. Both
formats use the same bounded renderer, so source geometry, tint and saved
scale resolve consistently.

## How the drawing is constructed

The primary source sets the canvas. Its rounded rendered tile dimensions are
multiplied by the saved repeat count. An opaque material and transparent ink
each retain their own source-pixel scale, even when their original dimensions
differ. They repeat from the top-left and crop at the canvas edge.

Shared scale applies to both sources; the independent ink multiplier applies
only to the RGBA source. Positive half-up rounding produces at least one pixel
per dimension. **Fit** remains viewport metadata: the export uses the saved
manual percentage because a portable drawing has no browser viewport.

An ink tint replaces RGB while retaining alpha before explicit bilinear
resampling. Ink opacity is stored on the layer. The rendered ink PNG does not
have that opacity baked into its alpha, so changing the layer strength later
has the expected meaning. All drawing layers use normal source-over blending.
Visible layers are raster repeats, not live pattern generators; export a new
recipe to change the source scale or repeat count.

The hidden **Original source tiles (hidden)** group keeps complete original
PNG files without resizing or re-encoding their containers. These tiles may
extend outside the drawing canvas. Their decoded pixels, alpha and stored
checksums are verified. The original repository files are unchanged.

Paper, white, dark and checker backgrounds are actual editable backdrop
layers. Hiding the backdrop can reveal transparency in an ink-only drawing.
A checkerboard is painted into this layer; it is not an editor's
transparency-display setting.

The flattened preview uses 8-bit encoded-RGB source-over. Effective alpha is
rounded half-up when applying an integer opacity percentage. Editors may use
different working colour spaces or floating-point rounding, so their live
composite is not promised to match every flattened preview pixel. Source and
individual layer pixel identities remain separately checkable.

**GIMP 3.0.4 changes the live composite on import.** Native checks of the
celadon grid, ink-only checkerboard and graphite/light-grid examples retained
every source and layer pixel, but GIMP's default Auto compositing space gave
maximum RGB-channel differences of 11, 21 and 42 levels out of 255 compared
with their embedded previews. That last difference is visually significant.
Alpha remained exact. In a controlled in-memory check, explicitly choosing
non-linear RGB compositing reduced each maximum to one level, consistent with
different opacity rounding. The original archives were not modified.

Use the [XCF exporter](editable-drawings.md) when the explicit non-linear GIMP
setup matters. The installed OpenRaster importer does not read a colour-space
extension or import the custom recipe/provenance files as image metadata.
No opaque pre-compositing or opacity baking is used to hide this difference.

## What travels with the artwork

An OpenRaster file is a ZIP container. This exporter includes:

- The standard layer stack, layer PNGs, a complete `mergedimage.png`, and an
  undecorated thumbnail no larger than 256 × 256 pixels.
- The exact input JSON bytes at `slopaterial/recipe.json`.
- A selected source catalogue with stages, stored/original hashes, dimensions,
  original PAT identities where present, generation information, and attached
  source-bound visual reviews.
- Original source catalogue and README files, stage notes, generation records
  and applicable review sidecars under `provenance/`.
- A receipt at `slopaterial/manifest.json` recording member hashes and sizes,
  rendering settings, decoded layer identities and unused selection IDs.

Only the primary source and optional companion become layers. Additional IDs
in a selection are recorded as unused. Source maturity is retained; exporting
does not approve a material for production or establish new licensing terms.

Another editor can rewrite image data or discard custom metadata when saving.
Keep the original export and source recipe if you need this receipt. The
verifier checks the original Slopaterial export profile; it is not a general
OpenRaster validator or a validator for edited documents.

## Verification and output protection

`--verify` needs no original checkout or installed editor. It reads members
without extracting paths, rejects duplicate/unsafe names and XML document
types or entities, checks member inventory and hashes, and binds sources to
their retained catalogues, generation records and reviews. It validates the
recipe against those original PNG identities.

The checker then decodes the retained originals and recreates each visible
layer from the recipe. It compares all RGBA pixels, dimensions, layer order,
placement, opacity and hidden-source visibility, then recomposes the merged
image and thumbnail. A changed layer does not pass merely because its manifest
hash was changed too. These integrity checks are not an authorship signature;
a SHA-256 receipt does not identify who created a document.

Each source, rendered tile and canvas is limited to 32 million pixels and
8192 pixels on either side. Oversized recipes fail without silently changing
the drawing scale. The archive profile allows at most 128 members and 768 MiB
of stored or expanded content; JSON/XML/provenance members are limited to 1 MiB.

An existing destination is preserved unless `--replace` is explicit:

```sh
python tools/export_ora.py --recipe saved-preview.json --output dist/drawing.ora --replace --json
```

The tool creates a private staged file, verifies it fully, and publishes it
only after all checks pass. Failed rendering or verification preserves an
existing output. Outputs inside source maturity folders, symlinks, reserved
filenames and case-insensitive name collisions are rejected. Identical source,
recipe and provenance inputs produce identical bytes with the same rendering
dependencies; fixed ZIP timestamps avoid time-dependent output.

## Format references

The writer follows the OpenRaster 0.0.6 baseline's
[file layout](https://www.openraster.org/baseline/file-layout-spec.html) and
[layer-stack specification](https://www.openraster.org/baseline/layer-stack-spec.html).
The first entry is the exact uncompressed MIME identifier. Layers are listed
top-first, the root stack has no group attributes, and the hidden original
group uses explicit isolation and visibility. The receipt and provenance
files do not change the baseline layer semantics.
