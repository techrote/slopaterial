# Using Slopaterial in a drawing

## Choose a surface at the working scale

Open the offline browser and start with a material family or a working palette. A surface that looks quiet in a thumbnail can become very busy when shown at native pixel size. Open the inspector, compare **Fit** with **100%**, and look at at least a 2×2 repeat before selecting a broad fill.

Use **Seam guides** to locate the joins, then turn them off to judge the pattern itself. Look for abrupt colour changes, interrupted weave or grid lines, and large motifs that repeat too obviously. A low numerical edge score does not detect every kind of visible repetition.

The inspector starts with the same **source-pixel scale** for both layers. A 1254px reference under a 1024px ink pattern therefore has a different tile period. **Ink size** can then change the ink spacing independently while preserving the material's displayed grain. Preview tint keeps the ink's alpha and lets you judge a light mark on a dark surface; source PNG downloads remain unchanged.

## Put surfaces below linework

A useful layer order is linework and labels above transparent ink, with the surface texture below both. Give the texture layer a mask to constrain its shape. Keep broad shadows and highlights on separate layers so the material fill remains reusable on differently shaped objects.

The library's surface files encode colour and texture character. Material names such as steel, enamel or carbon twill describe illustration intent; they are not measured physical surface parameters.

## Use transparent ink deliberately

The 12 Pack 02 ink sources contain near-black marks with alpha. In the inspector, choose an opaque material as the underlay or choose a paper backdrop, then lower **Ink strength** until the pattern supports the drawing rather than dominating it. At 100% strength the original ink alpha is retained; the stored marks use 188/255 alpha, not full opacity. On dark surfaces, near-black ink can become difficult to distinguish.

Fine hatching and grids may produce moiré or disappear at small display scales. Assess them at the intended output size, not only while zoomed to fit. Keep the pattern on its own layer in your editor so its scale, opacity and colour can be adjusted independently.

The [pattern guide](pattern-guide.md) lists measured native periods and explains which repeat-boundary properties have been established from the actual pixels.

## Bring files into GIMP

For a single material, download the PNG directly or open its file in the extracted repository. For a reusable set, open **Selection → Download PNG ZIP**, then choose the complete extracted repository folder when prompted. No Python installation is needed for this browser export. The ZIP preserves repository-relative PNG paths and includes provenance and a checksum manifest. The [browser export guide](browser-bundles.md) explains folder selection and mismatch handling.

GIMP accepts PNG files as patterns as well as its native PAT format. Add your chosen folder through **Preferences → Folders → Patterns**, then use **Refresh Patterns** in the Patterns dialog. GIMP's own [pattern guide](https://docs.gimp.org/3.0/en/gimp-concepts-patterns.html) and [Patterns dialog guide](https://docs.gimp.org/3.0/en/gimp-pattern-dialog.html) describe these operations.

Use the optional PAT export when you want the original Pack 02 pattern names and exact historical binary files. The exporter verifies all reconstructed PATs against their recorded SHA-256 values. New reference packs can be used as PNG patterns without inventing original-PAT provenance.

For coordinated flat colours, export a curated [GIMP colour palette](palettes.md). Those swatches use the catalog's authored or approximate base RGB values and serve as initial drawing colours.

## Keep a selection portable

The browser saves selections locally. **Save selection JSON** makes an explicit copy you can keep with a drawing or move to another computer. It stores stable asset IDs; it does not contain the PNGs. **Open selection** imports the IDs and rejects missing or malformed entries so a selection cannot silently lose materials.

When archiving a finished drawing, keep its selection JSON and exported texture ZIP together. The ZIP manifest checks internal consistency; compare its source hashes with the repository when you need to establish which source revision was used.

For a particular material/ink combination, **Save preview recipe** also records source hashes, scale, ink sizing and colour, strength, backdrop and repeat settings. The [preview recipe guide](preview-recipes.md) explains how to restore the setup in a matching checkout and retain it through the command-line bundle exporter.

