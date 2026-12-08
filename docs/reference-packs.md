# Register a new generated-reference pack

`tools/catalog_reference_pack.py` turns recorded generation metadata and actual
PNG files into a deterministic `catalog.jsonl`. It reads images to measure
them and never resizes, crops, recolours, converts, or rewrites the originals.
Every registered asset remains `roughref` and unapproved for production.

Use a new direct child of `roughref/`, with this layout:

```text
roughref/material_texture_pack_03/
  metadata/generation.json
  source_png/oxidized_blue_steel.png
  source_png/...
```

The metadata records the actual tool, date, prompt, and description for each
image. It does not establish ownership or licensing terms. A minimal example:

```json
{
  "schema_version": 1,
  "title": "Workshop Surface References",
  "generation_date": "2026-12-08",
  "tool": "The image-generation tool actually used",
  "asset_status": "roughref; initial generated references",
  "assets": [{
    "id": "oxidized_blue_steel",
    "filename": "oxidized_blue_steel.png",
    "category": "metals",
    "kind": "weathered-metal",
    "description": "A concise description of the visible material.",
    "tags": ["metals", "steel", "weathered"],
    "prompt": "The exact prompt submitted to the generator.",
    "generated_at": "2026-12-08",
    "generator": "The image-generation tool actually used"
  }]
}
```

`source_png/` must contain exactly the listed files. IDs and filenames must be
unique, including case differences, and use portable ASCII names. Images must
be single-frame RGB or RGBA PNGs at least 2 × 2 pixels. Unsupported modes are
reported rather than silently converted. Missing or unlisted originals,
duplicate JSON keys, incomplete prompt records, symlink inputs, traversal, and
attempts to rewrite the original packs or promote maturity are rejected.

From the repository root:

```sh
python tools/catalog_reference_pack.py roughref/material_texture_pack_03
python tools/catalog_reference_pack.py roughref/material_texture_pack_03 --check
```

The first command creates `catalog.jsonl` only when it does not exist. `--check`
recomputes its exact expected bytes and fails on drift without changing files.
After a deliberate metadata or source addition, use `--replace` to update the
generated catalog. A failed build preserves the previous catalog. The fixed
destination is always `catalog.jsonl`; the tool cannot target an image file.
`--root PATH` selects a different checkout, and `--json` returns a compact
machine-readable result with a nonzero exit status on failure.

Rows include stored PNG SHA-256, actual dimensions and mode, an approximate
mean colour, raw cross-edge and interior-neighbour measurements, the exact
generation-metadata SHA-256, and the UTF-8 prompt SHA-256. Approximate RGBA
colours weight visible RGB by alpha; fully transparent images have no mean
colour. Raw seam metrics retain all channels and are descriptive diagnostics,
not evidence of a visually acceptable repeat. No seam score upgrades an asset.

The metadata hash deliberately covers the exact JSON file, including its
formatting. Changing that record requires a deliberate catalog rebuild even if
the PNG bytes are unchanged. `verify_import.py` additionally binds normalized
generation provenance to the stored metadata file, unique asset record,
filename, prompt, generator, and date.

After adding a pack, run source verification and rebuild the browser with the
repository's normal build command. Keep its README and retrieval guide beside
the assets so a selection bundle carries useful usage and provenance notes.

```sh
python tools/verify_import.py
python -m unittest discover -s tests -p 'test_pipeline_reference_pack.py' -v
```
