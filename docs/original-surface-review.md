# Original opaque surfaces: repeat and scale observations

The 10 opaque Pack 01 references and 34 opaque Pack 02 materials were visually
reviewed on **8 December 2026**. Every source has an individual observation in
the [source-bound review sidecar](../reviews/original-opaque-surfaces-20261208.json).
The catalog attaches those notes to the exact stored PNG hash, the gallery shows
them in the inspector, and selection ZIPs retain the sidecar as provenance.
These are **AI-assisted visual observations**, not production acceptance.

The most conspicuous inspected join problems are the pastel swirl's colour
discontinuities and the Pack 01 aluminium's interrupted horizontal streaks.
The Pack 02 samples generally have quieter local joins, but repeated mottling
and changes in apparent grain under reduction still matter when drawing with
them. A quiet sampled boundary does not establish that every edge position or
display scale is acceptable.

## What was inspected

Each unchanged source PNG was checked against its stored SHA-256, then viewed
in a six-panel layout rendered in Chromium at device pixel ratio 1:

| View | Extent and purpose |
| --- | --- |
| Whole source | The complete source fitted into 256 × 256 pixels, to see the overall colour and motif. |
| Four repeats | A 2 × 2 field with each complete tile reduced to 128 × 128 pixels, to reveal recurring clouds, bands and changes in apparent pattern. |
| Native centre | A 256 × 256 source-pixel crop, without rescaling, to examine the actual local grain. |
| Native left/right join | A 256 × 256 crop crossing the vertical repeat boundary at its midpoint. |
| Native top/bottom join | A 256 × 256 crop crossing the horizontal repeat boundary at its midpoint. |
| Native corner crossing | A 256 × 256 crop containing the four source corners, with both boundaries crossing at its centre. |

Pack 01 sources are 1254 × 1254 pixels; Pack 02 sources are 1024 × 1024 pixels.
Native crops used one source pixel per device pixel. The fixed fit sizes are
part of the method: a different browser, output size or resampling method can
change how a fine pattern looks. The native edge samples cover only part of
each boundary, not its full length. The review does not establish physical
grain size, calibrated colour or the properties of an actual material.

Temporary inspection sheets were used during review; the original PNGs and
historical catalogs were not rewritten. The committed sidecar records the
date, method, limits, exact stored hashes and observations. The [review format
guide](../reviews/README.md) explains how a later assessment supersedes these
notes through Git history.

## Join problems that fit can hide

| Source | Observed behaviour | Useful drawing decision |
| --- | --- | --- |
| [Pastel holographic pearlescent swirl](../roughref/material_texture_pack_01/source_png/pastel_holographic_pearlescent_swirl.png) | The native left/right join and four-corner crossing show explicit colour steps. Large pastel lobes recur in the four-tile fit view. | Use a confined iridescent accent, or refine and inspect the boundaries before making a broad repeated fill. Native crops are smoother gradients than the colourful clouds suggested at fit. |
| [Pack 01 brushed aluminium](../roughref/material_texture_pack_01/source_png/seamless_brushed_aluminium_texture.png) | Horizontal brush streaks terminate and restart across the sampled vertical join. The small repeated view hides much of that interruption. | Keep the brush direction coherent with the illustrated panel and inspect its join at the intended size. Horizontal trim can use the reference differently from an uninterrupted large sheet. |
| [Pack 01 matte black rubber](../roughref/material_texture_pack_01/source_png/seamless_matte_black_rubber_texture.png) | Native samples show local changes in the pebbled pattern; the reduced, nearly black field hides them. No strong rectangular tonal border stood out at the reviewed fit size. | Choose grain size explicitly for a grip or pad, rather than treating the dark thumbnail as evidence that all local detail joins. |

The word `seamless` is part of several historical filenames. It does not
override the observed behaviour or certify the joins.

## Scale changes that affect composition

| Surface group | Observed behaviour | Useful drawing decision |
| --- | --- | --- |
| [Olive Nylon Weave](../mediumqual/material_texture_pack_02/materials/soft/soft__23_Olive_Nylon_Weave.png), [Slate Canvas](../mediumqual/material_texture_pack_02/materials/soft/soft__24_Slate_Canvas.png), [Natural Linen](../mediumqual/material_texture_pack_02/materials/soft/soft__25_Natural_Linen.png), [Dark Woven Fibre](../mediumqual/material_texture_pack_02/materials/soft/soft__26_Dark_Woven_Fibre.png) | A crossed native weave becomes a fine screened pattern when reduced. The nylon, canvas and dark fibre show an apparent diagonal hatch at 128 pixels per tile. Their sampled outer joins are relatively quiet. | Check the final export size for aliasing and interference with hatching or text. A changed apparent weave is a scale effect, not by itself proof of a broken outer tile edge. |
| Pack 01 [cream graph paper](../roughref/material_texture_pack_01/source_png/seamless_cream_graph_paper_grid.png) and [dot grid](../roughref/material_texture_pack_01/source_png/seamless_cream_and_blue_dot_grid.png) | Native ruling and dots are much more prominent than the fine pale screen at fit. Sampled line/dot bands broadly align, with local variations still present. | Keep the grid subordinate to the drawing. These are opaque paper images, and this inspection does not establish a calibrated measurement grid. |
| Pack 02 [metals](../mediumqual/material_texture_pack_02/materials/metals/) | Fine horizontal strokes weaken at fit, while soft bands and mottling still recur. The sampled joins show no conspicuous hard tonal step. | Use the grain direction deliberately for trim and housings. Broad bands can become unintended object shading on a large panel. |
| [Kraft Board](../mediumqual/material_texture_pack_02/materials/mineral/mineral__27_Kraft_Board.png), [Blue Grey Rag Paper](../mediumqual/material_texture_pack_02/materials/mineral/mineral__28_Blue_Grey_Rag_Paper.png), [Muted Fibreboard](../mediumqual/material_texture_pack_02/materials/mineral/mineral__29_Muted_Fibreboard.png) | Short horizontal native streaks soften into much finer grain in the small repeat view. | Check directional marks against thin strokes and labels when choosing a paper or backing ground. |
| [Fine Cork](../mediumqual/material_texture_pack_02/materials/mineral/mineral__30_Fine_Cork.png) and the mineral references | Coarse native mottling or fine grain becomes a quieter wash at fit; larger cloudy patches can remain visible and recur. | Choose the scale against the illustrated object, and check broad plain areas for repeated clouds even where local joins look quiet. |
| Dark rubber, polymer, vinyl and powder-coat references | Native grain is easier to distinguish than in their nearly flat dark thumbnails. | Inspect the intended size and contrast before adding dark ink; light markings usually separate more clearly from these dark grounds. |

The individual notes cover all 44 sources, including quiet examples such as
[Satin Brass](../mediumqual/material_texture_pack_02/materials/metals/metals__01_Satin_Brass.png)
and [Soft Limestone](../mediumqual/material_texture_pack_02/materials/mineral/mineral__33_Soft_Limestone.png).
Their restrained sampled joins are useful observations, not universal seam
guarantees. Paper and pale plastic references can be good drawing grounds when
their native texture remains subordinate to the marks.

## Material names and actual pixels

The reviewed acrylic, polycarbonate and resin sources are **opaque RGB PNGs**.
For example, [Smoke Acrylic](../mediumqual/material_texture_pack_02/materials/coatings/coatings__14_Smoke_Acrylic.png)
is a dark mottled reference and [Amber Resin](../mediumqual/material_texture_pack_02/materials/coatings/coatings__17_Amber_Resin.png)
is a warm ochre-brown one. Their names do not supply an alpha channel,
transmission map or refraction. Opacity, highlights and any transparent optical
effect belong to the composition you create from them.

Likewise, [Walnut Bakelite](../mediumqual/material_texture_pack_02/materials/coatings/coatings__09_Walnut_Bakelite.png)
shows brown cloudy mottling rather than long wood grain, and
[Red Oxide Enamel](../mediumqual/material_texture_pack_02/materials/coatings/coatings__11_Red_Oxide_Enamel.png)
has a subdued brick-red surface rather than a detailed flaking-rust structure.
Use the pixels and the source notes to select a drawing role instead of
inferring physical properties from a title.

## Use the notes while choosing a material

Open the gallery inspector to compare **Fit** with native scale and a repeated
view. Read the asset's AI-assisted repeat and scale notes alongside its recorded
diagnostics. Check the actual composition at its export size, especially for
fine weaves, grids, paper grain and large unbroken panels.

The [eight workshop references](../reviews/workshop-surfaces-20261208.json)
have a separate review with its own method, including the carbon-twill phase
jump. The [transparent-pattern guide](pattern-guide.md) documents exact native
periods for the 12 ink overlays and explains why a correct repeated boundary
does not establish that every overlay scale is visually useful. Together these
records give each current source relevant repeat or scale context without
promoting any asset's maturity or acceptance status.
