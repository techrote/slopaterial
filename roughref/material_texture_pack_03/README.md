# Workshop Surface References — Texture Pack 03

Eight first-pass generated material references for retro instruments, industrial illustration and tactile drawing fills. They complement the existing colour fields with weathering, fine fibres, glaze and woven structure.

**Stage:** `roughref`. All eight are opaque RGB, **1254×1254 pixels**, preserved as the generator delivered them. The prompts requested square tiles with repeat-friendly edges; the catalog records actual dimensions and measured boundary diagnostics. Neither the prompt nor a filename establishes seamlessness.

| Source | Material intent | Typical role |
|---|---|---|
| [Oxidized blue steel](source_png/oxidized_blue_steel.png) | Charcoal blue-grey metal with muted russet oxidation | Instrument shells, worn steel fields |
| [Celadon crazed ceramic](source_png/celadon_crazed_ceramic.png) | Pale sage glaze with fine irregular crazing | Light ceramic panels, restrained background fields |
| [Walnut phenolic fibre](source_png/walnut_phenolic_fibre.png) | Warm dark resin with pressed paper-fibre traces | Vintage electrical housings, brown controls |
| [Warm grey pressed felt](source_png/warm_grey_pressed_felt.png) | Dense matte interlocked fibres | Linings, pads and soft separators |
| [Russet pebbled leather](source_png/russet_pebbled_leather.png) | Fine irregular leather grain with worn high points | Grips and upholstery fills |
| [Ivory recycled rag paper](source_png/ivory_recycled_rag_paper.png) | Pale paper tooth and occasional long fibres | Technical drawing ground, stationery |
| [Muted verdigris copper](source_png/muted_verdigris_copper.png) | Teal-green granular patina with brown traces | Aged metal fields and colour accents |
| [Charcoal carbon twill](source_png/charcoal_carbon_twill.png) | Fine diagonal woven tow structure | Composite-panel references |

## Use and assessment

Open the [material browser](../../gallery/index.html) from an extracted checkout and filter to **Workshop Surface References**. Inspect 2×2 or 3×3 repeats, then use 100% to see the delivered grain. Fine weave or paper detail can change appearance substantially at thumbnail scale. Keep transparent ink above the material on a separate layer.

These are flat 2D colour illustrations. They contain no measured physical properties or calibrated PBR channels. No image has been artistically transformed or edge-repaired after generation. Further refinement should be stored as a separate source with explicit parent provenance; preserve these first outputs.

### Visual review notes

Review on 2026-12-08 compared every source, a four-tile repeat, and a native-pixel crop across the joins. These observations describe the reviewed examples; they do not establish continuity at every edge position.

| Source | What to check at the intended drawing scale |
|---|---|
| Oxidized blue steel | Reads predominantly charcoal-grey; the blue, rust and grain are subdued, especially when reduced. |
| Celadon crazed ceramic | Hairline crazing becomes nearly invisible in reduced previews. Use a native-size view when this detail matters. |
| Walnut phenolic fibre | Broad amber/brown patches recur over a large fill. This is a resin and paper-fibre reference, not timber grain. |
| Warm grey pressed felt | Random pale fibres are busier at native size than in a fitted preview. It has no regular woven structure. |
| Russet pebbled leather | Directional fine grain has a noticeable discontinuity in the inspected join. Reduced previews flatten the grain. |
| Ivory recycled rag paper | Quiet warm ivory at fit scale; longer fibres can compete with fine linework at native size. |
| Muted verdigris copper | Large green/brown clouds recur visibly over broad fields; the inspected native join has some tonal shift. |
| Charcoal carbon twill | **Visible weave phase jump at the top/bottom join**, with a lesser left/right mismatch. Prioritize edge refinement before a broad repeating fill. Fit views change its apparent weave frequency. |

Carbon twill has the largest recorded edge-to-interior discontinuity in this pack: 3.091 left/right and 3.951 top/bottom. This supports the visual refinement priority; it is not a universal material-quality score. Older packs use different metric conventions, so compare their ratios only with the accompanying methodology.

## Generation and integrity

- Generation: **2026-12-08**, OpenAI built-in image generation, one independent prompt per source.
- Exact prompts and generation records: [`metadata/generation.json`](metadata/generation.json).
- Measured dimensions, RGB averages, edge diagnostics, source SHA-256 values and prompt-record hashes: [`catalog.jsonl`](catalog.jsonl).
- Semantic retrieval: [`RAG.md`](RAG.md).
- No original historical `.pat` files exist for this new pack. GIMP can use its PNGs directly as patterns.

Reproduce the metadata checks without writing or changing any image:

```sh
python tools/catalog_reference_pack.py roughref/material_texture_pack_03 --check
python tools/verify_import.py
```

Run these commands from the repository root. The catalog tool verifies the complete eight-file inventory against the recorded generation metadata. Exported selections retain that metadata alongside the unchanged PNG files.

