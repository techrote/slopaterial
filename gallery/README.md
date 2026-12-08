# Slopaterial material browser

Open `index.html` in a current desktop or mobile browser. The checked-in gallery
works directly from a downloaded checkout (`file://`) and from a static web
server. No account, package manager, build step, CDN, network request or backend
is required to browse. Keep the gallery beside the maturity folders so original
PNG links remain valid.

## Browse and inspect

- Search material names, colours, descriptions and tags. Every word must match;
  quoted phrases stay together and `-word` excludes a term.
  Common spelling variants such as `gray` / `grey`, `aluminum` / `aluminium`
  and `fiber` / `fibre` find the same materials.
- Filter by collection, family, material/transparent ink, and maturity. Sort by
  name, family, collection or approximate source colour brightness.
- Open any card for a 1 × 1, 2 × 2 or 3 × 3 repeat. **Fit** shows the arrangement;
  **100%** maps each source pixel to one CSS pixel. Browser display scaling can
  still affect physical screen pixels.
- Pair opaque materials with transparent ink or give an ink pattern a base
  material. Both layers keep the same source-pixel scale; different source tile
  dimensions therefore repeat at different intervals. Seam guides follow the
  primary texture only.
- Preview backgrounds, scale and ink strength do not change PNG downloads.
  Downloads link directly to the canonical source file and the inspector shows
  its stored SHA-256, original provenance and any import re-encode exception.

The card images are derived 320-pixel previews, not replacement source assets.
Fine grain and linework should be judged in the full source inspector. Numerical
seam ratios help find suspicious joins but do not certify visual quality.
`roughref` remains unverified; `mediumqual` remains a candidate. No production
promotion, license or PBR measurement is implied.

## Working palettes

The curated palette cards are starting combinations for a drawing: a base
surface, restrained accents and compatible ink. Choose a palette to browse its
members; ordinary search and filters can narrow that view further. Choosing a
different palette resets those search filters so all of its members are shown.
**Show all materials** removes only the palette filter.

An active palette includes its intended use and notes. The inspector describes
each texture's suggested role within that palette. **Add palette to selection**
adds the complete combination, including members hidden by your current search.
**Save palette JSON** downloads the authoritative selection recipe from
`collections/`, which works directly with the bundle exporter. These are
curatorial suggestions and do not change a source's maturity or provenance.

## Working selections

Use the **+** button on a card to keep a texture. The header's **Selection**
button filters to saved assets; selections survive normal search/filter changes.
When browser local storage is available they also survive reopening the page.
If browser policy blocks storage, the current page still works and tells you to
save a selection JSON.

**Save selection JSON** writes `slopaterial-selection.json` with this format:

```json
{
  "schema_version": 1,
  "asset_ids": ["material_texture_pack_02:01_Satin_Brass"]
}
```

The IDs feed `tools/export_bundle.py --selection ... --output selected.zip`.
This file is a recipe, not a download of the textures. **Open selection** merges
a valid selection into the current one and rejects unknown IDs instead of
silently discarding them. **Clear selection** changes only the saved list.

Search, filters and the open texture are reflected in the URL fragment. Copy the
URL to preserve that view. On a static website this can be shared; a local-file
URL only works on a machine with the same path. Selections are local to the
browser and are shared through their JSON instead.

## Regenerate or check derived files

After changing a source catalog or adding a separately cataloged pack:

```sh
python tools/build_gallery.py
python tools/build_gallery.py --check
node --test tests/test_gallery_core.cjs
python -m unittest discover -s tests -p 'test_gallery_builder.py' -v
```

Generation requires Pillow and the repository's Python catalog module. It
validates every source checksum, decoded image mode and dimensions before
writing derived thumbnails or `catalog.js`. Source PNGs and catalogs are
read-only. The generated payload embeds catalog data so `file://` does not rely
on cross-origin JSON fetching. No wall-clock timestamps or absolute paths enter
the output. `--root /path/to/slopaterial` selects another checkout.

`--check` compares the catalog payload and the decoded derived preview pixels
against the source-derived expectation. PNG container compression differences
do not cause a false failure when thumbnail pixels match. The check also detects
missing previews, changed source bytes, source metadata mismatches and stale
catalog data. It never regenerates a missing file. Generated output files and
directories must not be symlinks.

## Keyboard and accessibility

All filters, selection actions and preview controls use native form elements.
Press `/` outside an input to focus search. Dialogs support Escape, focus stays
inside them, and closing returns to the opening card when it is still visible.
Left/right arrow keys move between matching textures when focus is not in an
editing control. Repeat zoom areas support normal keyboard scrolling. Reduced
motion preferences disable hover movement. Mobile layout keeps the preview
above source information and avoids horizontal page scrolling.
