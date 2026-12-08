# RAG — Slopaterial retrieval / provenance guide

**Query terms:** seamless texture, material mask, GIMP layer masks, 2D surface fill, ink overlay, retro computer surfaces, CAD workstation, technical linework.

## Stages and authoritative routing

`roughref` contains first-pass generated imagery. `roughref/somewhatrefined` is for additional passes without readiness assessment. `mediumqual` contains quality candidates; do not treat this as production-certified. `heavilyrefined` is reserved for near-production assets **after** human assessment. Never infer quality from filenames such as `seamless` alone.

## Packs

- **Texture Pack 01:** [`roughref/material_texture_pack_01/RAG.md`](roughref/material_texture_pack_01/RAG.md) for 10 experimental 1254px PNG materials, first-generation art, gaps in tiling verification.
- **Texture Pack 02:** [`mediumqual/material_texture_pack_02/RAG.md`](mediumqual/material_texture_pack_02/RAG.md) for 46 mathematically periodized 1024px material and pattern fills; category routing and PAT generation instructions.
- **Workshop Surface References / Texture Pack 03:** [`roughref/material_texture_pack_03/RAG.md`](roughref/material_texture_pack_03/RAG.md) for eight 1254px generated workshop references: weathered metals, ceramic, phenolic fibre, felt, leather, rag paper and carbon twill. Exact generation prompts are retained; no seamlessness or production acceptance is asserted.

## Interactive and machine-readable access

The [offline browser](gallery/README.md) supplies search, repeat inspection, material/ink combinations, portable preview recipes and verified PNG bundles. The [catalog CLI](docs/catalog.md) normalizes all packs with stable namespaced IDs, explicit stage and source identity, and deterministic JSON. [Seven working palettes](collections/README.md) supply composition roles and selection files. [Source-bound review notes](reviews/README.md) expose observed scale and repeat caveats without changing source maturity. See the [practical material workflow](docs/using-materials.md) for using these sources in a drawing.

## Filtering and usage

When a query includes a target hex colour, use the [colour-matching workflow](docs/color-matching.md) to rank existing authored or approximate `base_rgb` values after the ordinary text and category filters. The distance is a retrieval aid, not a surface measurement or quality score. Ink records without a base colour are excluded only while a colour target is active.

Choose a tile by composition intent, material family, colour, contrast and grain frequency. For GIMP, place material PNGs below separate black line drawings, use opaque black masks with white-painted reveals, and keep transparent graphic patterns above base fill layers. Object volume/shadow should be a separate layer. `catalog.jsonl` entries can be read directly by search/RAG tools; per-category `RAG.md` provides human-readable retrieval context.

**Provenance:** Packs 01 and 02 were produced in user-directed Techrote IO line-art/material sessions, 2026-11-07; Pack 01 includes independently generated images; Pack 02 is algorithmically generated from established aesthetic direction. Pack 03 was generated through the built-in image tool during the 2026-12-08 library improvement session, with exact prompts recorded beside the sources. None is a measured PBR library. No licensing terms are created by these imports.

## Binary-import integrity

All 56 original imported texture PNGs are individually versioned in their maturity folders. See [`tools/verify_import.py`](tools/verify_import.py) for source SHA-256 verification (55 byte-identical original sources and one lossless PNG container re-encode, plus eight unchanged newly generated references). In [`roughref/material_texture_pack_01/catalog.jsonl`](roughref/material_texture_pack_01/catalog.jsonl), `sha256` is the original generator file checksum; for pale concrete, `stored_sha256` is the repository byte checksum and `decoded_rgb_sha256` is the canonical pixel-array checksum. No artistic or pixel modification was introduced.
