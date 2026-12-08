# Find materials from the command line

`tools/catalog.py` searches all texture packs with Python 3.10 or later. Basic
catalog access uses the Python standard library: it does not require Pillow,
NumPy, a server, network access or an API key. You can run the script from any
working directory; it locates the repository from its own location.

```sh
python tools/catalog.py search brass
python tools/catalog.py search 'gray steel'
python tools/catalog.py search '"satin brass"'
python tools/catalog.py search 'grid -dot' --alpha yes
python tools/catalog.py list --category metals --stage mediumqual
python tools/catalog.py list --tag tileable --tag alpha-ink --format paths
python tools/catalog.py list --near-color "#648a6a" --limit 6
python tools/catalog.py show material_texture_pack_02:01_Satin_Brass
python tools/catalog.py stats
python tools/catalog.py collections
python tools/catalog.py collection warm-workstation --format paths
```

The examples above use a POSIX shell or PowerShell. In Windows Command Prompt,
use double quotes around multiword queries, such as `search "gray steel"`.

## Search and filtering

Every unquoted query word must match. A quoted phrase must appear as consecutive
words in one field. Prefix a word with `-` to exclude it. If the entire query
starts with `-`, put `--` before it: `search -- -black`. Matching ignores case,
normalizes underscores and punctuation to word boundaries, and uses a small
explicit set of spelling and material aliases. For example, `aluminum` finds
`aluminium`, `gray` finds `grey`, and `anodized` finds `anodised`.

This is deterministic text retrieval, not an embedding model or a claim that
material meaning has been independently assessed. Names rank above tags and
generic category descriptions. Source descriptions remain unchanged.

| Option | Behaviour |
| --- | --- |
| `--stage` | Exact maturity folder: `roughref`, `roughref/somewhatrefined`, `mediumqual`, or `heavilyrefined`. Repeat to include several stages. |
| `--category` | Exact catalog category. Repeat for an OR selection. |
| `--pack` | Pack directory name, such as `material_texture_pack_02`. Repeat for an OR selection. |
| `--kind` | Source material kind, such as `metal` or `alpha-ink`. Repeat for an OR selection. |
| `--tag` | Require an exact tag. Repeated tags must all be present. |
| `--alpha yes` | Select RGBA overlays. `--alpha no` selects RGB fills. Default: `any`. |
| `--limit N` | Return at most N matches. Zero means no results. |
| `--near-color HEX` | Rank supplied base colours near `#RGB` or `#RRGGBB`; `--near-colour` is an alias. Missing base colours are omitted. |
| `--sort` | `relevance` (default), `name`, `id`, `category`, or `stage`; with a colour target, omit this option or use `color`. |
| `--format` | `table` (default), `json`, `jsonl`, `paths`, or the portable `selection` envelope. |

An unknown category, kind, pack or tag reports the available choices and exits
with status 2. A valid search with no matching assets normally exits with status 0,
with an empty JSON array or no JSONL/path lines when that format is selected.
The `selection` format requires at least one match and exits with status 2 for
an empty result. Invalid
JSON, unsafe paths, inconsistent stage labels and malformed metadata also exit
with status 2. `--root /path/to/slopaterial` goes **before** the subcommand when
reading a different checkout.

[Colour matching](color-matching.md) applies the existing query and filters
first, ranks the supplied `base_rgb` values with the fixed
`oklab-euclidean-v1` method, and then applies the limit. Its results retain the
`authored` or `approximate` basis and add a `color_match` annotation only to
fresh result copies. Original metadata and index exports are unchanged.
An explicit conflicting sort is an error; `--sort color` without a target is
also an error. This is a retrieval aid based on supplied colours, not a
measurement of full-texture appearance or material quality.

## Save search results as a portable selection

`--format selection` writes the same schema-v1 ID envelope accepted by the
gallery, ZIP exporter and GPL palette exporter. It retains the search result
order, including nearest-colour order, without copying asset records into the
selection. These redirection examples use a POSIX shell or Windows Command
Prompt:

```sh
python tools/catalog.py search metal --near-color "#648a6a" --limit 6 --format selection > near-green.json
python tools/export_bundle.py --selection near-green.json --output dist/near-green.zip
python tools/export_palette.py --selection near-green.json --name "Near green" --output dist/near-green.gpl
```

Use the gallery's **Open recipe** control to load this JSON as a selection.
It does not contain a preview composition. Optional `retrieval` metadata
records the query, applied filters, sort, requested limit, and target/method
when colour search is active. That context describes how the list was found;
the gallery keeps its current browsing filters and sort. ZIP `selection.json`
retains the context and declared ID order. GPL swatches use that order, skipping
entries without a supplied base colour as described in the [palette guide](palettes.md).

Selection output is UTF-8 JSON with a nonempty `asset_ids` array. An empty
search, including `--limit 0`, reports a clear error, exits with status 2 and
writes no JSON. Run the consuming command only after the search succeeds;
shell redirection itself may create an empty file on failure. Use ordinary
`--format json` when an empty array is the desired result.

All catalog JSON and JSONL written to standard output use UTF-8 without a
byte-order mark, independently of Python's configured output code page. This
keeps Unicode query context and review notes intact in redirected output.
UTF-8 selection files with a leading byte-order mark, as saved by some text
editors, are also accepted by the gallery and the ZIP and GPL selection readers.

The format rejects more than 10,000 IDs or more than 1 MiB of serialized JSON,
matching the existing consumers' limits. It never silently truncates a result.
Unknown IDs added to a saved file are rejected by the import/export consumers.

## Exact identity and provenance

Each normalized identifier combines a pack name and the original source ID:

```text
material_texture_pack_02:01_Satin_Brass
```

`show` accepts that identifier, a unique original source ID, or the complete
repository-relative PNG path. Ambiguous source IDs are rejected and the
namespaced alternatives are listed.

There is one deliberate difference between the historical JSONL and the shared
normalized schema. In the source JSONL, `sha256` means the **original imported
source checksum**; an exceptional `stored_sha256` records the bytes actually
committed. In normalized output:

| Field | Meaning |
| --- | --- |
| `sha256` | Bytes of the PNG actually stored in the repository. |
| `source_sha256` | Original imported PNG bytes, retained separately. |
| `decoded_rgb_sha256` | Pixel-array checksum for the single pale-concrete container re-encode; otherwise null. |
| `transport_note` | Original explanation of that lossless re-encode; otherwise null. |

This makes the ordinary download/hash workflow unambiguous while retaining the
source exception. The source JSONL, PNGs and original metadata are never
rewritten by catalog access.

`has_alpha` describes the recorded mode (`RGBA`), not a fresh examination of the
pixels. `base_rgb` keeps the pack's supplied colour and `base_rgb_basis` says
whether it is an approximate reference value or an authored material base.
These are neither measured reflectance nor a claim of colour calibration.

## Shared index for tools and the gallery

```sh
python tools/catalog.py export --output exports/catalog.json
python tools/catalog.py validate
```

Export is deterministic: it contains no export-time timestamp, machine-specific absolute
paths or source rewriting. Repeating the same export leaves identical bytes.
It refuses a different existing output unless `--force` is supplied, refuses
symlink output files, and always refuses output under the authoritative maturity
folders. Output filenames must end in `.json`.

The schema-v1 envelope contains `schema_version`, `title`, `asset_count`,
`production_approved`, `source_catalogs`, `packs`, `collections`, and `assets`. Each source
catalog records its repository path, SHA-256 and asset count. Each asset exposes
these field groups:

| Group | Fields |
| --- | --- |
| Identity | `id`, `source_id`, `title` |
| Routing | `pack`, `pack_title`, `pack_path`, `catalog_path`, `stage`, `category`, `kind` |
| Retrieval | `description`, `tags` |
| PNG | `path` (repository-relative), `source_path` (pack-relative), `dimensions`, `mode`, `has_alpha`, `base_rgb`, `base_rgb_basis` |
| Provenance | `quality`, `production_approved`, `provenance`, `sha256`, `source_sha256`, `decoded_rgb_sha256`, `transport_note` |
| Recorded generation | Nullable `generation_metadata_path` (repository-relative), `generation_metadata_sha256`, `prompt_sha256`, `generated_at`, `generator` |
| Source-bound visual notes | Nullable `review`, with observed repeat/scale caveats, explicit AI-assisted review kind, date/method/limits, stored PNG identity and sidecar path/SHA-256 |
| Original GIMP pattern | `pat`: null, or `filename`, `display_name`, `sha256`, `rebuild` (repository-relative) |
| Recorded repeat diagnostics | `seam`: `left_right_mae`, `top_bottom_mae`, `left_right_ratio`, `top_bottom_ratio`, nullable `mean_interior_left_right` and `mean_interior_top_bottom`, `assessment` |

All paths use `/` on every operating system. The gallery's generated JavaScript
embeds the same index so the browser can work directly from a downloaded
checkout without fetching JSON over HTTP.

For Python consumers:

```python
from pathlib import Path
from tools.catalog import build_index, load_catalog, resolve_asset, select_assets, safe_asset_path

root = Path("/path/to/slopaterial")
assets = load_catalog(root)
chosen = select_assets(assets, "brass", stages=["mediumqual"], alpha=False)
nearby = select_assets(assets, "metal", near_color="#648a6a", limit=5)
asset = resolve_asset(assets, "01_Satin_Brass")
png = safe_asset_path(root, asset["path"])
index = build_index(root)
```

`load_catalog` validates JSONL structure, duplicate keys and IDs, source paths,
supported image modes, checksum syntax, stage consistency and PAT metadata.
Source PNGs must stay within their own pack even through symlinks. Original
packs retain their 10/46 entry counts; add future work in a separately named
pack. New catalogs are discovered beneath the existing maturity folders and
must carry their own provenance.

New reference packs can supply a consistent `pack_title` on every source row.
When generation records are present, their JSON path must remain inside the
pack and all five generation fields must be supplied together. The timestamp
is the recorded source-generation date, not the time an index is exported.
Selection bundles preserve the referenced generation JSON, verify its exact
checksum, and match each selected source to its recorded prompt, generator and
date. Basic catalog loading checks metadata structure and containment; it does
not substitute for the integrity verifier's content checks.

Optional [`reviews/`](../reviews/README.md) sidecars attach observations to exact
stored source bytes. `load_reviews(root, assets=assets)` exposes the validated
entries; `load_catalog` and `build_index` attach the corresponding nullable
`review` to each asset. The loader rejects an unknown ID, stale stored SHA,
duplicate active assessment, unsafe path or invented production acceptance.
Review notes leave all source descriptions and maturity labels unchanged.
Bundles retain and verify the exact review sidecar. The review field is
descriptive evidence for the stated inspection, not an automatic quality grade.

`load_collections(root, assets=assets)` validates the optional curated palettes
in [`collections/`](../collections/README.md). Each collection contains exact
asset IDs, composition roles and usage notes, plus its source path and checksum
in the generated index. These suggestions do not change source material
metadata or acceptance. A checkout without a collections directory remains
valid and produces an empty `collections` array.

`validate` does **not** decode PNGs, recompute hashes, test tiling or reconstruct
PAT files. Use the [integrity and export tools](pipeline.md) for those checks.
Every imported asset remains a reference or candidate. A good numeric seam
score, a `seamless` filename, or a `mediumqual` folder is not production
acceptance; the gallery repeat view supports the required visual judgement.

## Catalog regression checks

```sh
python -m unittest discover -s tests -p 'test_catalog*.py' -v
```

These checks exercise real retrieval and provenance, malformed manifests,
traversal and symlink rejection, duplicate IDs and output names, finite numeric
metadata, output preservation, execution without site-packages, and failure
handling with Python assertions disabled (`-O`).
