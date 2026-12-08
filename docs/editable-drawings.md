# Continue a preview recipe in GIMP

Save a gallery preview as an **editable GIMP 3 XCF** with separate backdrop,
material, and ink layers. The document also keeps unscaled source pixels in
a hidden group and carries the exact recipe and source hashes with it.

For a layered exchange file that can be created without GIMP, use the
[OpenRaster exporter](openraster.md). Both formats share the same recipe
geometry and raster preparation.

Save a recipe in the gallery, then run this from the repository root:

```sh
python tools/export_xcf.py --recipe saved-preview.json --output dist/drawing.xcf
```

The command needs Pillow and an installed GIMP 3 with its Python batch
interpreter. It shares the temporary-profile isolation described in the
[native GIMP guide](native-gimp.md). `--gimp PATH` selects an installation
outside `PATH`; no packages are installed and no personal GIMP settings are
changed. Open the resulting XCF in GIMP to continue drawing.

## Try a complete example

Two of the [starter recipes](../examples/previews/README.md) demonstrate native export:

```sh
python tools/export_xcf.py --recipe examples/previews/celadon-grid.json --output dist/celadon-grid.xcf --json
python tools/export_xcf.py --recipe examples/previews/ink-first.json --output dist/ink-first.xcf --json
```

The first puts a muted green technical grid over the celadon workshop
reference. Its 878 × 878 canvas uses two primary repeats, 35% shared scale,
a 150% ink scale multiplier, and 42% ink opacity. The second isolates the ink over a checkerboard
and makes it the primary tile: three repeats at 20% shared scale and a 50% ink multiplier
produce a 306 × 306 canvas. Both retain their source stages and provenance.
These are editable illustration setups; the celadon source remains a rough
reference.

The same JSON files can be opened with **Open recipe** in the gallery. A
browser fitted view can have a different displayed size, as explained below.

## What the document contains

The visible stack contains **Ink**, **Material**, and **Backdrop**, omitting
the material or ink layer when the recipe only uses one source. Ink opacity
is a layer property, so it remains editable after export. Its alpha is not
multiplied into the pixels a second time. You can hide layers, change opacity,
or draw on new layers above the setup.

**Original source tiles (hidden)** stores each full, unscaled decoded source
tile, including transparency and hidden RGB values. Those layers can extend
beyond the drawing canvas. They remain available for copying into another
document or rebuilding a different view. The repository's PNG files are
never modified; their stored-byte hashes are checked before import. The XCF
stores decoded source pixels rather than the original PNG container bytes.

The image carries three persistent metadata records:

| Record | Contents |
| --- | --- |
| `slopaterial-preview-recipe` | The exact input JSON bytes, including original whitespace |
| `slopaterial-render-metadata` | Source identities, stored/original hashes, stages, dimensions, generation records, source-bound review caveats, resolved settings, and GIMP version |
| `gimp-comment` | A readable rendering and provenance summary for the image's comment |

`--json` prints the source/rendering details and native reopen evidence too.
Additional selection IDs outside the primary/companion pair are recorded as
unused selection entries; they do not become drawing layers.

## How view settings become layers

| Recipe setting | XCF behavior |
| --- | --- |
| Shared scale | Each source dimension is multiplied by the saved percentage, with positive half-up rounding to at least one pixel |
| Ink scale | An additional multiplier applies only to the RGBA ink tile; omission means 100% |
| Repeats | The primary tile determines the canvas: its rounded width and height times the repeat count |
| Different source dimensions | Each layer keeps its own source-pixel scale; companions repeat from the top-left and crop at the canvas edge |
| Ink tint | A six-digit colour replaces ink RGB before resampling, preserving native alpha; `null` keeps the source colours |
| Ink opacity | An editable opacity on the ink layer, from 0% to 100% |
| Backdrop | Paper, white, dark, or the gallery's 10-pixel checker squares |
| Fit to viewport | Retained as view metadata; the document uses the saved manual scale |
| Seam guides | Nonprinting GIMP guides at internal primary-tile boundaries |

**Bilinear resampling is explicit.** Browser interpolation can differ, so a
scaled XCF is not promised to be pixel-identical to a browser screenshot.
The source images, geometry, tint, and opacity settings remain bound to the
recipe. GIMP's normal layers use non-linear RGB compositing for the drawing
setup. Its floating-point opacity storage can differ from the integer recipe
percentage by a negligible rounding amount.

**Fit is viewport dependent.** In a small browser window, automatic fitting
can display tiles below the manual slider's minimum scale. A portable XCF
has no browser viewport, so it uses the recipe's saved manual percentage.
Change that percentage in a new recipe when a different canvas is needed.

The visible layers are raster repeats, not live pattern generators. Re-run
the exporter with an updated recipe to change the repeat count or source
scale while keeping a clean set of original tiles.

## Safe publication and bounds

Every source, rendered tile, and canvas is limited to 32 million pixels and
8192 pixels on either side. Oversized recipes fail clearly; the tool never
silently reduces their scale. `--timeout` sets the native batch deadline in
seconds, with a default of 180.

An existing output is preserved by default. To replace one deliberately:

```sh
python tools/export_xcf.py --recipe saved-preview.json --output dist/drawing.xcf --replace
```

The command first creates a private XCF, reopens it in GIMP, and checks every
visible and original layer's full RGBA pixels, dimensions, order, placement,
visibility, compositing, and opacity. It also checks the exact metadata bytes
and guide positions. Only a complete passing file is published. Failed native
work or failed copying leaves an existing output untouched. Symlink outputs,
case-insensitive name conflicts, and destinations inside source maturity
folders are rejected.

XCF file bytes are not promised to be deterministic across GIMP versions or
runs. The report identifies the actual output checksum, native engine, source
hashes, and preserved settings. Native resource compatibility does not grant
a material production approval or establish a seamless visual repeat.

## Qualification and API references

The checked-in examples were exported and reopened in GIMP 3.0.4 on Linux.
Both primary-layer arrangements retained their complete rendered and original
pixel buffers, editable opacity, guides, and exact recipe metadata. The
[dated native XCF evidence](verification/xcf-gimp-3.0.4-20261208.json) records
those observations. Headless startup/shutdown diagnostics are retained rather
than discarded.

- [GIMP image layers](https://developer.gimp.org/api/3.0/libgimp/func.file_load_layer.html)
- [Native file saving](https://developer.gimp.org/api/3.0/libgimp/func.file_save.html)
- [Persistent image metadata](https://developer.gimp.org/api/3.0/libgimp/ctor.Parasite.new.html)
- [Image metadata attachment](https://developer.gimp.org/api/3.0/libgimp/method.Image.attach_parasite.html)
