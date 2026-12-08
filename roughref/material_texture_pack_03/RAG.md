# RAG — Workshop Surface References

**Routing:** first-pass references in `roughref/material_texture_pack_03`, not production-approved textures. Eight opaque 1254×1254 RGB PNGs, generated 2026-12-08. See [pack notes](README.md), [catalog](catalog.jsonl), and [exact prompts](metadata/generation.json).

| Search intent | Source | Useful distinctions |
|---|---|---|
| Dark weathered steel, blue-grey abrasion, restrained rust | [Oxidized blue steel](source_png/oxidized_blue_steel.png) | Fine granular metal, no bolts or plate geometry |
| Celadon glaze, pale sage ceramic, delicate crazing | [Celadon crazed ceramic](source_png/celadon_crazed_ceramic.png) | Fine organic crackle; not a regular tile/grout grid |
| Brown phenolic, pressed paper laminate, vintage electrical housing | [Walnut phenolic fibre](source_png/walnut_phenolic_fibre.png) | Resin/fibre structure rather than timber grain |
| Felt pad, acoustic lining, warm grey wool, matted fibre | [Warm grey pressed felt](source_png/warm_grey_pressed_felt.png) | Non-woven appearance rather than knitted rows |
| Leather grip, russet upholstery, pebbled grain | [Russet pebbled leather](source_png/russet_pebbled_leather.png) | Fine grain without stitched seams or object-specific details |
| Recycled rag paper, ivory drawing sheet, long pale fibres | [Ivory recycled rag paper](source_png/ivory_recycled_rag_paper.png) | Quiet light ground without printed grid or aged stains |
| Copper patina, verdigris, teal-green industrial weathering | [Muted verdigris copper](source_png/muted_verdigris_copper.png) | Diffuse mineral colour rather than polished metallic reflection |
| Carbon composite, diagonal twill, graphite weave | [Charcoal carbon twill](source_png/charcoal_carbon_twill.png) | Fine regular weave with a visible top/bottom phase jump; requires edge refinement for broad repeats |

**Selection guidance:** use hue, brightness, grain frequency and composition role to choose a reference. Keep shading and object volume on separate layers. Recorded edge diagnostics describe these delivered images; repeat quality still requires visual review at the intended scale. No material label implies measured mechanical or optical properties.

The [pack's visual review notes](README.md#visual-review-notes) record per-material scale and repetition limitations. Weathering clouds and broad laminate patches repeat visibly over large fields; fine ceramic, paper, felt and leather detail changes markedly when reduced.

