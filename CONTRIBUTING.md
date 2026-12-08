# Contributing to Slopaterial

Useful contributions include new material references, better composition
palettes, honest repeat assessments, and improvements to the offline browser
or export tools. Keep each contribution reproducible and explain what it helps
someone draw.

## Choose the right place

| Contribution | Where to start |
| --- | --- |
| New generated material sources | A new pack directly under `roughref/`; follow [reference-pack intake](docs/reference-packs.md). |
| An additional artistic refinement pass | `roughref/somewhatrefined/`; retain the earlier source and record the relationship. The generated-reference intake tool does not register refinement passes. |
| Observed repeat or scale limitations | A [source-bound review](reviews/README.md) that identifies the exact PNG digest and the review method. |
| A small group of materials for a drawing | A [working palette](collections/README.md) with meaningful roles and usage notes. |
| A repeatable material/ink setup | A [preview recipe](docs/preview-recipes.md) with current stored source hashes. |
| Browser or pipeline improvements | `gallery/`, `tools/` and the relevant tests in `tests/`. |

The maturity folders describe the state of the artwork. A generated first pass
belongs in `roughref`; a numerical seam check does not establish visual quality.
Follow the existing [stage notes](RAG.md#stages-and-authoritative-routing) when
proposing a move. Record the actual assessment behind a maturity change.

## Add sources without losing their history

Keep the generator's delivered PNG bytes. Record the exact prompt, actual
generator, date, and a concrete description in the pack's generation metadata.
The intake command measures the delivered dimensions, mode, approximate colour,
source digest and boundary diagnostics; it does not rewrite image pixels.

Use portable names and a new pack directory. The original Packs 01 and 02 are
fixed historical imports. Their source files, historical checksums and original
PAT identities are retained as evidence. A new image or refinement needs its
own identity rather than replacing a historical file under the same name.

Add a pack README explaining the intended use and visible limitations, plus a
retrieval guide where useful. State the actual source and known terms; do not
infer ownership, a blanket license, seamlessness or measured PBR properties
from a filename or generator response.

For a generated-reference pack, replace the example path with your new pack:

```sh
python -m pip install -r requirements.txt
python tools/catalog_reference_pack.py roughref/material_texture_pack_04
python tools/catalog_reference_pack.py roughref/material_texture_pack_04 --check
python tools/verify_import.py
python tools/build_gallery.py
```

Commit the new sources, their metadata and catalog, useful pack notes, and the
rebuilt gallery data and thumbnails together. Keep temporary exports in `dist/`
or outside the checkout.

## Review at the scale of a drawing

Open the offline gallery and inspect a single tile, a 2×2 repeat, and the same
material at its intended drawing scale. Compare Fit with 100%; a tiny thumbnail
can hide a join or make a fine pattern disappear. Use seam guides to locate the
boundary, then judge the repeat with guides off.

Describe what you actually observed: a directional grain interruption, a
repeating cloud, a colour jump, disappearing hairlines, or a useful quiet fill.
For transparent ink, try a light and a dark backdrop and check both original
and reduced scale. Keep the review method explicit—an AI-assisted visual note
is not a human acceptance decision. The [pattern guide](docs/pattern-guide.md)
explains the existing ink periods and limits of numerical diagnostics.

Reviews bind to stored PNG bytes, not merely an asset title. If the image
changes, reassess it under its new identity. Palette and preview metadata should
also refer to stable namespaced IDs rather than ambiguous short names.

## Change the browser or tools

The checked-in gallery must continue working from an extracted repository via
`file://`. It uses local scripts, local previews and native browser controls.
Keep network access optional; source exports and recipes must remain usable
without a service account. Preview scaling or tint must not alter original
downloads.

Catalog search uses only the Python standard library. Image, PAT and native
GIMP operations have separate optional dependencies. Keep that distinction so
scripts can query metadata without installing a rendering stack.

Exporters should reject inconsistent inputs before publishing an output, retain
source identities and relevant provenance, and protect an existing destination
unless the caller explicitly requests replacement. Add a focused regression
when fixing a concrete defect; avoid tests that merely repeat the implementation.

Run the checks relevant to the change. The normal cross-platform verification
set is:

```sh
python tools/verify_import.py
python mediumqual/material_texture_pack_02/tools/verify_assets.py
python tools/catalog_reference_pack.py roughref/material_texture_pack_03 --check
python tools/build_gallery.py --check
python -m unittest discover -s tests -v
python -O -m unittest discover -s tests -v
node --test tests/test_gallery_core.cjs tests/test_gallery_bundle.cjs
```

The optional [browser qualification](gallery/README.md#optional-browser-regression-suite)
exercises real file pickers, downloads, keyboard navigation and responsive
workflows in Chromium and Firefox. The optional [native GIMP check](docs/native-gimp.md)
loads actual resources using an isolated temporary GIMP profile. Report which
engines and operating systems you exercised; distinguish a local result from
the Windows and Linux CI results.

## Make the change easy to review

Explain the problem or drawing use, the resulting behaviour, and the relevant
verification in the pull request. For visible changes, include a useful before
and after view at the same scale. For generated assets, link their recorded
prompts and review notes. For an exporter, show that an independent reader can
open or verify its output.

Call out material limitations that remain. Small, accurate evidence is more
useful than a broad quality claim. Keep unrelated generated archives, local
profiles, caches and personal settings out of the contribution.
