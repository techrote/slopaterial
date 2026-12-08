# Export material colours to GIMP

The working collections suggest combinations of textures. Their catalogued base
colours can also become ordinary GIMP colour swatches for sketching and filling
flat shapes. `tools/export_palette.py` creates a `.gpl` palette using the exact
RGB values already recorded in the catalogs.

These values are illustration guides. Pack 02 records authored base colours;
rough references record approximate colours. A swatch is not a measured surface
colour, a replacement for texture grain, or evidence of production acceptance.
The exporter labels authored and approximate values separately and preserves
every source image and maturity stage.

## Ready-made palette files

The offline gallery includes these `.gpl` downloads. Keep the full extracted
repository when browsing; each file contains the same source comments, roles,
ordered RGB values and selection digest as the command-line export.
Choose a working palette in the gallery, then **Download GIMP colours** to save
its file directly, including while browsing offline.

| Working palette | Colour swatches | Ink sources omitted |
| --- | ---: | ---: |
| [Amber signal](../gallery/palettes/amber-signal.gpl) | 5 | 1 |
| [Celadon workbench](../gallery/palettes/celadon-workbench.gpl) | 5 | 1 |
| [Cool instrument panel](../gallery/palettes/cool-instrument-panel.gpl) | 5 | 1 |
| [Olive field equipment](../gallery/palettes/olive-field-equipment.gpl) | 5 | 1 |
| [Patinated instrument](../gallery/palettes/patinated-instrument.gpl) | 5 | 1 |
| [Technical drawing](../gallery/palettes/technical-drawing.gpl) | 2 | 4 |
| [Warm workstation](../gallery/palettes/warm-workstation.gpl) | 5 | 1 |

The gallery builder verifies the source PNG identities before creating these
files. `python tools/build_gallery.py --check` compares the downloadable GPL
bytes with the current collection and catalog values. The same small UTF-8
content is embedded in the gallery data for reliable offline downloads, even
when a browser ignores forced downloads of local file links. It does not read
or modify the original PNGs.

## Export a working collection

From the repository root:

```sh
python tools/catalog.py collections
python tools/export_palette.py --collection warm-workstation --output exports/warm-workstation.gpl
```

The palette preserves the collection's asset order and suggested roles. The
warm-workstation collection produces five swatches and skips its transparent
microdot overlay, which has no catalogued base colour. The technical-drawing
collection supplies two paper colours and skips four separate ink overlays.
Different materials with identical RGB values remain separate named swatches.

Use a selection downloaded from the browser for a custom palette:

```sh
python tools/export_palette.py --selection selection.json --name "My material colours" --output exports/my-material-colours.gpl
```

Selection order is preserved. Curated collection JSON files are also accepted
by `--selection`, including their role labels. Missing, unknown, or duplicate
asset IDs fail rather than silently disappearing. Entries without a base RGB
value are explicitly listed as skipped; an entirely colourless selection fails
without creating a palette.

The command needs Python's standard library only. It checks the selected PNG
bytes against their stored hashes and checks any recorded generation metadata;
it does not open or transform image pixels.

## Import in GIMP

Open **Windows → Dockable Dialogs → Palettes**, open the dialog's context menu,
and choose **Import Palette**. Select the exported palette file. GIMP's own
[Palettes dialog documentation](https://docs.gimp.org/3.0/en/gimp-palette-dialog.html)
describes native `.gpl` import and the palette-folder refresh workflow.

GPL version 2 stores UTF-8 names and 8-bit sRGB triples; it cannot store alpha.
The exporter follows the official
[GIMP Palette format specification](https://developer.gimp.org/core/standards/gpl/)
and writes LF line endings on every platform. `--columns` accepts the format's
0–255 display hint; the default `0` allows a flowing layout. No ICC colour
conversion or physical calibration is applied to the catalogued RGB values.

Every GPL includes comments identifying its source asset IDs, paths, PNG hashes,
maturity stages, colour provenance, and any skipped selections. These comments
travel with the file. The `.gpl` suffix denotes the palette format and does not
change the source material's licensing terms.

## Preserve existing work

Existing palette files are preserved unless `--replace` is supplied. The new
palette is fully validated before atomic publication. Source maturity folders,
Git data, symlink destinations, and case-insensitive filename conflicts cannot
be used as output destinations. A failed source or selection check leaves an
existing output untouched.

```sh
python tools/export_palette.py --collection warm-workstation --output exports/warm-workstation.gpl --replace
```

For a machine-readable record, add `--json`. It reports swatch order, RGB and
hex values, source hashes, provenance labels, skipped IDs, and the final GPL
checksum. This provides the useful metadata without requiring an extra sidecar.

```sh
python tools/export_palette.py --collection olive-field-equipment --output exports/olive.gpl --json
```

The regression tests independently parse the output using the published text
grammar, check curated order and Unicode names, exercise the command without
site packages, and verify source/output preservation on failures. Native GIMP
UI import should still be checked in the intended editor environment.
