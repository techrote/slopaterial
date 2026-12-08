# Download original PNG bundles in the browser

The gallery can collect a selection into a verified ZIP without Python, a
server, or an account. It keeps the stored PNG bytes, complete source catalogs,
pack/stage notes, generation records and applicable visual-review sidecars.

## From an extracted repository

1. Extract the complete repository ZIP and keep its folders together.
2. Open `gallery/index.html` or the Windows `000BROWSE.bat` launcher.
3. Add textures with the **+** buttons, then open **Selection**.
4. Choose **Download PNG ZIP**. When asked, select the extracted repository
   folder containing `gallery`, `roughref` and `mediumqual`.
5. The browser checks each required file and starts the ZIP download. A
   **Download ZIP again** link remains available for the completed export.

The native folder picker gives the page access to the folder you choose.
Slopaterial reads only files named by the verified export plan; unrelated files
are not read or uploaded. Folder access is held only by that open page and is
requested again after a reload. The original sources are never written.

Use **Choose source folder** to replace an earlier folder choice. A cancelled
picker leaves the existing selection intact. **Cancel export** stops an active
build without producing an incomplete download or changing the saved list.

## Keep the current preview with its sources

In the texture inspector, choose **Download recipe PNG ZIP** to export the
primary texture, its optional companion and the exact preview settings together.
The archive stores that recipe as `selection.json`. Folder selection, progress,
cancellation and the completed download link appear inside the inspector.

This uses a snapshot of the preview when you press the button. Changing a
control while the export is running does not change the recipe being exported.
Your working selection and filters remain intact. Closing the inspector cancels
an unfinished recipe export; a completed ZIP remains available through the
download link in **Selection**. An unrelated selection export continues if you
open and close an inspector while it is running.

Extract `selection.json` from the completed ZIP and use **Open recipe** in a
matching checkout to restore the composition. **Save preview recipe** remains
useful when you want only the small JSON file without packaging the source PNGs.

## From a hosted gallery

The same button reads sources from the gallery's own site. There are no
third-party export services. Source size and SHA-256 must match the embedded
catalog, just as in local-folder mode. If the host omits source files, a complete
downloaded repository can be supplied through **Choose source folder**.

SHA-256 verification uses the browser's Web Crypto API. Local files, HTTPS and
localhost are supported by the tested desktop browsers; an insecure remote
HTTP context may not expose that API. In that case, open the downloaded
repository locally or use HTTPS. Browsing and individual PNG links remain
available without bundle support.

## What the ZIP contains

| Member | Purpose |
| --- | --- |
| Original repository PNG paths | The exact stored source bytes, including original transparency |
| `selection.json` | The exported asset IDs and any selection metadata supplied to the exporter |
| `catalog.json` | Selected assets, maturity, source identities and archive paths |
| `provenance/` | Complete source catalogs and required pack/stage/generation/review documents |
| `manifest.json` | SHA-256, byte size and role for every other archive member |
| `README.md` | Usage, provenance and verification instructions |

The selection button exports the current saved IDs; the inspector's recipe
button exports the preview pair and its source-bound controls. See the
[recipe workflow](preview-recipes.md). Preview colour, scale and opacity never
alter the PNGs placed in a source bundle.

The browser creates PNG-only bundles. For exact historical Pack 02 PAT files,
use the [Python exporter](pipeline.md) with `--include-pat`. No historical PAT
provenance is invented for the generated rough-reference packs. GIMP accepts
PNGs directly as patterns.

## Verification and failure handling

Before a source is added, its actual size and SHA-256 are compared with the
gallery's recorded values. Source catalogs, generation records and review
sidecars are also bound to their corresponding catalog identities. Missing,
changed, oversized or inconsistent inputs stop the build before a ZIP download
is offered. The saved selection remains available so you can choose a matching
folder and retry.

An independently implemented verifier can check a downloaded browser bundle:

```sh
python tools/export_bundle.py --verify slopaterial-selection.zip
```

That verifies archive inventory, hashes and the selected assets' relationship
to retained provenance. A self-consistent manifest is not an external trust
anchor; compare source or archive hashes with a trusted repository when origin
matters.

The ZIP uses uncompressed entries because PNGs are already compressed. Fixed
entry order, timestamps and permissions make repeated exports of the same
inputs byte-identical in the qualified browsers. Its bytes need not match the
Python exporter's separately compressed ZIP container.

## Practical limits and qualification

The browser limits each input to 64 MiB and the selected source/provenance
total to 256 MiB, with 1 MiB limits for generated JSON metadata. It holds the
selected files and final ZIP in memory; use smaller selections or the Python
exporter on a device with limited memory. Hosted downloads are read in bounded
chunks. A browser without streaming response support can use explicit local
folder mode instead. Desktop Chromium and Firefox are exercised by the
optional suite; mobile folder-picker availability depends on the browser.

```sh
python -m pip install -r requirements-browser.txt
python -m playwright install chromium firefox
python tests/browser_bundles.py --browser chromium --browser firefox
```

The suite uses an isolated copied repository in a path containing spaces and
Unicode. It checks real folder inputs, offline and HTTP downloads, source
corruption, a wrong folder, native cancel-before-change ordering, export
cancellation, readable narrow-screen errors, and
independent archive verification. `--all-assets` extends the successful export
case to the complete library. Reports identify exact gallery source hashes and
browser versions; these tests do not control an owner's browser session. ZIPs
are verified in the browser's temporary download directory and removed when
the isolated context closes. Add `--keep-downloads` to retain them beside the
report when a delivery witness is useful.

The companion `tests/browser_gallery.py` suite verifies inspector ZIPs against
the separately saved preview recipe, confirms byte-identical archived PNGs, and
checks that closing the inspector cancels only its own export.
