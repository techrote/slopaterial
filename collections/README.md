# Working palettes

These small selections combine existing fills for common illustration tasks.
They suggest colour relationships and layer roles based on the supplied source
previews. Every source keeps its own maturity, checksum and provenance.

| Palette | Intended use | Included directions |
| --- | --- | --- |
| [Warm workstation](warm-workstation.json) | A beige retro workstation or desk instrument | Beige ABS, brown Bakelite, muted brass, dark neoprene, ivory paper, sparse dots |
| [Cool instrument panel](cool-instrument-panel.json) | A cool blue-grey equipment panel | Blue-grey steel, cadet-blue enamel, nickel, slate canvas, off-white polymer, scanlines |
| [Olive field equipment](olive-field-equipment.json) | An illustrated field device with fabric and liner details | Olive polymer, sage enamel, green nylon, dark fibre, cork, section hatch |
| [Technical drawing](technical-drawing.json) | Paper and separate construction/section ink | Warm and cool paper options, square grid, sparse dots, hatch and crosshatch |
| [Amber signal](amber-signal.json) | Dark instrumentation with warm and cool signal accents | Smoke acrylic, amber, teal, dark titanium, pale ceramic, dense halftone |

Each JSON file contains six exact asset IDs, a description, one suggested role
and usage note per asset, and notes about the selection as a whole. Most
collections mix broad surfaces, small accents and an optional transparent ink
overlay. They provide alternatives to choose from: the technical-drawing
palette includes two papers and several ink treatments for different regions.

The acrylic, resin and polymer names describe the source's material direction.
Their PNGs are opaque RGB colour fills unless the source is explicitly an RGBA
ink pattern. No palette adds measured physical properties, a transparency map,
an emission map, licensing terms or production acceptance. Pattern spacing is
an artistic pixel design, not a calibrated drawing scale.

## Browse or export a selection

The offline gallery shows these as working palettes. You can also inspect them
without any image dependencies:

```sh
python tools/catalog.py collections
python tools/catalog.py collection warm-workstation
python tools/catalog.py collection technical-drawing --format paths
```

Each file is directly compatible with the bundle exporter's `--selection`
option. This example exports all six warm-workstation PNGs and the four
original PATs available for its Pack 02 members:

```sh
python tools/export_bundle.py --selection collections/warm-workstation.json --include-pat --output exports/warm-workstation.zip
python tools/export_bundle.py --verify exports/warm-workstation.zip
```

The two Pack 01 rough references remain PNG-only because they have no original
PAT manifest. Their lack of PAT provenance does not cause them to disappear
from the selection.

## Add or adjust a working palette

Create a separate JSON file with a unique ID that matches the filename. Follow
the existing structure and use the exact `pack:source_id` identifiers from
`tools/catalog.py show`. Keep role/usage text about the illustration's intended
composition. Include every selected asset exactly once in both `asset_ids` and
`roles`, and keep `production_approved` false.

Run `python tools/catalog.py validate` and rebuild the gallery after editing.
The catalog validator rejects stale member IDs, duplicate assignments,
mismatched filenames, incomplete notes and accidental approval claims. Source
JSON checksums are included in the generated index so a palette's content can
be identified independently of its display title.
