# Source-bound visual review notes

These optional sidecars make observed repeat and scale caveats visible at the
point of selection. They are **AI-assisted visual observations**, with a stated
date and method. They do not change source PNGs, historical catalog records,
maturity folders, licensing, or production acceptance.

The initial [workshop surface review](workshop-surfaces-20261208.json) covers the
eight Pack 03 references. For example, the carbon-twill entry records the visible
weave phase jump in the inspected repeat, especially across its top/bottom join.
The [original opaque surface review](original-opaque-surfaces-20261208.json)
adds notes for all 10 Pack 01 and 34 opaque Pack 02 sources. Its
[method and findings guide](../docs/original-surface-review.md) describes the
native join samples, reduced repeats and observed scale changes.
The [catalog](../tools/catalog.py) attaches these notes to the matching assets,
the gallery displays them in the inspector, and selection bundles preserve the
exact sidecar bytes in their `provenance/reviews/` folder.

## Version 1 document

Each `reviews/*.json` file has exactly these fields:

| Field | Meaning |
| --- | --- |
| `schema_version` | Integer `1`. |
| `review_kind` | `ai-assisted-visual`, explicitly identifying the kind of assessment. |
| `review_date` | A valid `YYYY-MM-DD` date on which the stated review was performed. |
| `method` | A concise account of the views and procedure actually used. |
| `limitations` | The practical scope and limits of that assessment. |
| `production_approved` | Always `false`; this format cannot grant acceptance. |
| `assets` | A nonempty list of source-bound observations. |

Each asset entry has exactly `asset_id`, `stored_sha256`, `repeat_caveat` and
`scale_caveat`. Use the exact namespaced ID and the SHA-256 of the PNG stored in
the repository. The historical original-container hash is not interchangeable
with the stored hash for the known pale-concrete re-encode. Both caveat fields
must describe observed behaviour or the specific inspection that remains
necessary; do not infer a physical material property or invent a measurement.

The normalized `asset.review` also includes the shared date, method, kind and
limitations, plus `source_path` and the SHA-256 of the review JSON itself. An
asset without a review has `review: null`. A checkout without a `reviews/`
directory is valid.

## Maintain one active review per source

Keep one active entry for each asset across the review directory. When a new
assessment supersedes an earlier one, replace that asset's current entry and
update its review date and method. Git history retains the previous assessment;
duplicate active entries are rejected rather than choosing one silently.

When source bytes change, inspect the new source and update its stored hash,
date, method and caveats together. The catalog rejects a stale or mismatched
stored hash so notes cannot be carried over to a different image accidentally.
If assets in one file need different review dates or methods, move the affected
entries into a separate sidecar. Use portable ASCII filenames containing
letters, digits, underscores, dots or hyphens, with a lowercase `.json` suffix.

Run the regular metadata and browser checks after a deliberate change:

```sh
python tools/catalog.py validate
python tools/build_gallery.py
python tools/build_gallery.py --check
```

Review loading uses only the Python standard library. It validates JSON, source
identity and sidecar paths; the source-integrity checks and bundle exporters
verify actual PNG bytes. The ZIP verifier checks that its normalized notes match
the retained sidecar and selected stored PNG identity. As with the rest of a
bundle, internal consistency establishes no independent authority for the
reviewer's observations.
