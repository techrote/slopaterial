# Slopaterial material browser

Open `index.html` in a current desktop or mobile browser. The checked-in gallery
works directly from a downloaded checkout (`file://`) and from a static web
server. No account, package manager, build step, CDN, network request or backend
is required to browse. Keep the gallery beside the maturity folders so original
PNG links remain valid.

## Browse and inspect

- Search material names, colours, descriptions and tags. Partial words are useful
  while typing (for example, `brus` finds brushed surfaces). Every word must match;
  quoted phrases stay together and `-word` excludes a term.
  Common spelling variants such as `gray` / `grey`, `aluminum` / `aluminium`
  and `fiber` / `fibre` find the same materials.
- Filter by collection, family, material/transparent ink, and maturity. Sort by
  name, family, collection or approximate source colour brightness.
- Enable **Match base colour** to rank the current results near a colour picked
  visually or entered as `#RGB` / `#RRGGBB`. It compares the catalogued base
  values using [fixed OKLab distance](../docs/color-matching.md); transparent
  ink has no base-colour value and is excluded while matching. Search and
  filters remain active. Uncheck it to restore your ordinary sort. Cards label
  approximate values, and a copied URL retains the colour target.
- Open any card for a 1 × 1, 2 × 2 or 3 × 3 repeat. **Fit** shows the arrangement;
  **100%** maps each source pixel to one CSS pixel. Browser display scaling can
  still affect physical screen pixels.
- Pair opaque materials with transparent ink or give an ink pattern a base
  material. At **Ink size 100%**, both layers share the same source-pixel scale;
  different source tile dimensions therefore repeat at different intervals.
  Change **Ink size** from 25% to 400% to adjust linework spacing independently
  of material grain. Seam guides follow the primary texture only.
- Choose the source ink colour, white, dark graphite or a custom colour. A tint
  keeps the source transparency and affects only the preview. **Reset ink**
  restores its source colour, 100% size and 100% strength.
- Preview backgrounds, scale, tint and ink strength do not change PNG downloads.
  Downloads link directly to the canonical source file and the inspector shows
  its stored SHA-256, original provenance and any import re-encode exception.
  Some browsers ignore forced downloads for local `file://` links; in that case
  the PNG opens in a separate tab and **Save image as** keeps the same source.

The card images are derived 320-pixel previews, not replacement source assets.
Fine grain and linework should be judged in the full source inspector. Numerical
seam ratios help find suspicious joins but do not certify visual quality.
`roughref` remains unverified; `mediumqual` remains a candidate. No production
promotion, license or PBR measurement is implied.

For new generated references, **Provenance & source identity** also links the
recorded generation prompt and metadata when supplied by that source catalog.
The original prompt checksum, generator and generation date stay visible; this
record does not imply that the pixels can be deterministically regenerated.

When a source has an attached **AI-assisted visual review**, its inspector shows
the dated repeat and scale caveats with a link to the review record. These notes
are bound to the stored source hash and retain their method and limits; they do
not promote the source or imply production approval.

## Preview recipes

In the inspector, **Save preview recipe** keeps the primary texture, companion
layer, repeats, scale, backdrop, ink size, colour, strength and seam guides in a small JSON
file. **Open recipe** restores those settings and adds the referenced textures
to your selection. Stored source identities must match the current catalog;
invalid imports preserve the current preview and selected IDs.

The same file selects originals for the bundle exporter. Its preview is retained
in the archive's `selection.json`, which the browser can reopen in a matching
full checkout. No source PNG is transformed. See the [format and workflow
guide](../docs/preview-recipes.md) and [starter recipes](../examples/previews/README.md).

The command-line [OpenRaster](../docs/openraster.md) and
[native GIMP XCF](../docs/editable-drawings.md) exporters turn the same recipe
into separate editable drawing layers. Both use the saved manual scale;
Fit remains a browser viewport setting.

## Working palettes

The curated palette cards are starting combinations for a drawing: a base
surface, restrained accents and compatible ink. Choose a palette to browse its
members; ordinary search and filters can narrow that view further. Choosing a
different palette resets those search filters so all of its members are shown.
**Show all materials** removes only the palette filter.

An active palette includes its intended use and notes. The inspector describes
each texture's suggested role within that palette. **Add palette to selection**
adds the complete combination, including members hidden by your current search.
**Save palette JSON** writes the catalog's palette recipe, which works directly
with the bundle exporter. Its information comes from the source recipe in
`collections/`; JSON formatting may differ. These are
curatorial suggestions and do not change a source's maturity or provenance.

**Download GIMP colours** saves that combination's ready-made `.gpl` colour
palette. It retains the catalogued RGB values, material names and roles, with
authored and approximate colours labelled. The note beside the actions states
the swatch count; transparent ink entries have no base RGB and are omitted.
See [GIMP palette import and export](../docs/palettes.md).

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
This file is a recipe, not a download of the textures. **Open selection or recipe** merges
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

## Optional browser regression suite

The application has no runtime dependencies. Its optional browser tests install
separately from the core Python tools:

```sh
python -m pip install -r requirements-browser.txt
python -m playwright install chromium firefox
python tests/browser_gallery.py --browser chromium --browser firefox
```

The runner starts an isolated temporary localhost server and new disposable
browser contexts. Each engine runs the same scenarios over HTTP and directly
from `file://` with networking disabled from the start: browsing and filters,
source-scale repeats, mixed-size layers, relative ink scale, visible tint pixels,
bounded tint canvas memory, exact source PNG bytes, selection JSON
export/reimport and persistence, keyboard/focus/deep links, curated palettes,
preview-recipe save/reopen with failure-state preservation, and mobile layout
with the provenance exception. It never uses a person's open
browser session. It also rejects unexpected external network requests and page
JavaScript errors.

Reports and screenshots go to `build/browser-check/` by default. Use
`--output /path/to/evidence` for a different destination. The JSON report records
browser and Playwright versions, the SHA-256 of the tested gallery files, each
scenario's outcome and any failure detail. Source files changing during the run
fail qualification. Missing requested browsers fail by default;
`--allow-missing-browsers` explicitly records them as skipped for local diagnosis.
Optional `--chromium-executable` and `--firefox-executable` accept compatible
installed engines; use a matching Playwright build for Firefox.

Some local-file browsers open PNGs in their image viewer instead of respecting
the anchor's `download` attribute. The suite accepts this documented path only
for `file://`, verifies the image tab's exact canonical source URL and response
SHA-256, and keeps the inspector open. HTTP downloads are checked as downloads.
Selections and palette JSON use Blob downloads in both modes.
