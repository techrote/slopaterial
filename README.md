# Slopaterial

**Material references, surface fills and transparent ink for illustration.**

64 texture sources: **52 opaque surfaces**, **12 transparent ink patterns**, and **seven curated working palettes**. Browse the library, inspect repeats, try ink over a material, and collect the original files for your drawing.

## Open the material browser

1. Download and extract the **complete repository ZIP**, or clone the repository. Keep its folders together.
2. On **Windows**, double-click [`000BROWSE.bat`](000BROWSE.bat). On any desktop, open [`gallery/index.html`](gallery/index.html) in a browser. Linux and macOS also have [`000BROWSE.sh`](000BROWSE.sh).
3. Search for a material or choose a working palette. Open a texture to inspect its repeat and provenance.

**Browsing needs no installation, Python, server, account, or network connection.** The checked-in browser and thumbnails work directly from an extracted folder. GitHub's file viewer displays the HTML source; download and extract the files to run the browser.

The browser includes:

- Search, material-family and maturity filters, light-to-dark sorting, and nearby base-colour matching.
- Native-pixel zoom, 1×1 / 2×2 / 3×3 repeats, seam guides, and transparent ink over material or paper, with independent ink size and colour.
- Original PNG downloads, source checksums, generation provenance, and recorded repeat diagnostics.
- Saved selections that persist in your browser, source-bound preview recipes, and seven reusable [working palettes](collections/README.md) with GIMP colour downloads.
- Verified PNG ZIP downloads directly in the browser, including source notes, generation records and applicable visual reviews.

Preview controls change only the display. Source downloads retain the stored PNG bytes. See the [browser guide](gallery/README.md) and [practical material workflow](docs/using-materials.md).

For the transparent ink sources, the [pattern guide](docs/pattern-guide.md) lists exact native repeat periods and practical scale and contrast advice.

## What's in the library

| Pack | Stage | Contents | Useful for |
|---|---|---|---|
| [Texture Pack 01](roughref/material_texture_pack_01/README.md) | Rough reference | 10 generated 1254×1254 RGB surfaces | Retro beige plastic, paper, aluminium, rubber, concrete and optical colour |
| [Texture Pack 02](mediumqual/material_texture_pack_02/README.md) | Medium-quality candidate | 34 material fills + 12 transparent ink patterns, 1024×1024 | Periodically generated surfaces, technical hatching, grids and exact original GIMP PAT reconstruction |
| [Workshop Surface References / Pack 03](roughref/material_texture_pack_03/README.md) | Rough reference | 8 generated 1254×1254 RGB surfaces | Oxidized steel, ceramic, phenolic fibre, felt, leather, rag paper, copper patina and carbon twill |

The folder-stage notes remain authoritative: [`roughref`](roughref/readme.md), [`roughref/somewhatrefined`](roughref/somewhatrefined/readme.md), [`mediumqual`](mediumqual/readme.md), and [`heavilyrefined`](heavilyrefined/readme.md). New generated references start in `roughref`. No asset has been promoted to production readiness by these tools.

These are **2D colour fills**, not measured normal, roughness, displacement or other PBR maps. A small seam score is a useful diagnostic, not a guarantee of an attractive repeat. Check the material at your intended scale.

## Collect a selection or a palette

In **Selection**, choose **Download PNG ZIP** to collect several originals without installing Python. When browsing an extracted folder, choose that complete repository folder once through the file picker. The browser reads only the files needed for your export, checks their recorded sizes and SHA-256 values, and builds the archive locally. A hosted gallery reads the matching sources from its own site. See the [browser export guide](docs/browser-bundles.md) for the workflow and limits.

For a particular material and ink setup, the inspector's **Download recipe PNG ZIP** keeps those originals with the exact preview recipe as `selection.json`. Reopen that file later to restore the composition.

The command-line exporter additionally reconstructs original GIMP PATs and supports scripted selections. For those image tools, install **Python 3.10 or later** and the optional dependencies:

```sh
python -m pip install -r requirements.txt
```

Save a selection from the browser, then run from the repository folder:

```sh
python tools/export_bundle.py --selection slopaterial-selection.json --output dist/my-materials.zip
python tools/export_bundle.py --verify dist/my-materials.zip
```

Or export an existing palette and its available original GIMP patterns:

```sh
python tools/export_bundle.py --selection collections/warm-workstation.json --include-pat --output dist/warm-workstation.zip
python tools/export_palette.py --collection warm-workstation --output dist/warm-workstation.gpl
```

The ZIP keeps original PNG bytes, maturity labels, source catalogs, and recorded generation prompts. `--include-pat` rebuilds only patterns with original PAT checksum evidence: all 46 Pack 02 patterns qualify. Pack 01 and Pack 03 PNGs remain usable directly as GIMP patterns. The GPL file contains the palette's catalogued base colours; it is a starting colour palette, not a measured material calibration. See [exports and verification](docs/pipeline.md) and [GIMP colour palettes](docs/palettes.md).

Existing unrelated outputs are protected. Choose another filename or explicitly use `--replace` for supported exporters when replacing an earlier result is intended.

## Continue a preview in an image editor

The [starter recipes](examples/previews/README.md) include eight useful drawing
setups. Save your own recipe from the inspector, then create an editable
OpenRaster document with separate material, ink and backdrop layers:

```sh
python tools/export_ora.py --recipe saved-preview.json --output dist/drawing.ora
python tools/export_ora.py --verify dist/drawing.ora
```

[OpenRaster export](docs/openraster.md) needs Python and Pillow. It retains exact
original PNGs in a hidden source group, along with the recipe and source notes.
For native GIMP guides and image metadata, [export an XCF](docs/editable-drawings.md)
using an installed GIMP 3:

```sh
python tools/export_xcf.py --recipe saved-preview.json --output dist/drawing.xcf
```

Both formats preserve editable ink strength and use the saved manual scale;
the browser's Fit setting depends on its viewport. Export checks finish before
an output is published, and source maturity stays with the drawing.

## Search from scripts

Catalog search uses Python's standard library; no Pillow, NumPy or internet service is required.

```sh
python tools/catalog.py search "brass"
python tools/catalog.py search "paper -grid" --stage roughref
python tools/catalog.py list --near-color "#648a6a" --limit 6
python tools/catalog.py list --near-color "#648a6a" --limit 6 --format selection > nearby-materials.json
python tools/catalog.py show material_texture_pack_02:01_Satin_Brass
python tools/catalog.py collections
python tools/catalog.py export --output dist/catalog.json
```

Read [`RAG.md`](RAG.md) for semantic routing and [the catalog guide](docs/catalog.md) for filters, quoted phrases, exclusions, JSON output and the Python API. Asset IDs are namespaced by pack, so similarly named materials remain distinct.

[Colour matching](docs/color-matching.md) ranks the supplied base colours near a target hex value using a fixed OKLab method. Authored and approximate colour values remain labelled; texture character and repeat quality still need visual inspection.

Open `nearby-materials.json` in the browser to keep the ranked results as a selection,
or pass it to the PNG ZIP and GIMP palette exporters. Empty selection results fail
clearly; use `--format json` when a script needs an empty list.

## Provenance and preservation

The original **56 imported textures are unchanged** by this development work. Of those initial files, 55 were imported byte-for-byte from their historical sources; pale concrete was already losslessly re-encoded during the original import. Its original checksum, stored checksum and decoded RGB checksum are retained separately.

The eight workshop references retain the built-in generator's original delivered PNG bytes. Their exact prompts, delivered dimensions, source SHA-256 values and generation records are committed with the pack. The [reference-pack intake tool](docs/reference-packs.md) measures and catalogs these files without altering them. No new blanket licensing terms are asserted by the import or export tools.

## Verification and contributions

```sh
python tools/verify_import.py
python mediumqual/material_texture_pack_02/tools/verify_assets.py
python tools/catalog_reference_pack.py roughref/material_texture_pack_03 --check
python tools/build_gallery.py --check
python -m unittest discover -s tests -v
node --test tests/test_gallery_core.cjs tests/test_gallery_bundle.cjs
```

Validation remains active under `python -O`. CI runs source, catalog, PAT, bundle and gallery checks on Windows and Linux. Its portable artifact is an archive of the exact tested source commit; extract it and open the Windows launcher or `gallery/index.html`.

An optional [native GIMP check](docs/native-gimp.md) loads PNG/PAT patterns and GPL palettes in an installed GIMP 3 using an isolated temporary profile. The dated evidence records exact resource identities and the engine version used; source integrity checks do not require GIMP.

After a deliberate catalog or palette change, run `python tools/build_gallery.py` and commit the regenerated index and derived previews. Original PNGs are never resized by that command. Browser automation is an optional extra described in [the browser guide](gallery/README.md). New reference submissions should follow [the reference-pack workflow](docs/reference-packs.md).

The [contribution guide](CONTRIBUTING.md) maps common changes to the appropriate folders, explains source and review records, and lists the relevant local and native checks.
