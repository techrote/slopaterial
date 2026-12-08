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
| [Celadon workbench](celadon-workbench.json) | A light workshop illustration with warm trim and a separate drawing ground | Celadon ceramic, oxidized steel, pressed felt, brass, ivory rag paper, technical grid |
| [Patinated instrument](patinated-instrument.json) | A weathered instrument illustration with distinct case, control and label regions | Verdigris copper, walnut phenolic, russet leather, nickel, milk polycarbonate, offset dots |

The supplied JSON files each contain six exact asset IDs, a description, one suggested role
and usage note per asset, and notes about the selection as a whole. Most
collections mix broad surfaces, small accents and an optional transparent ink
overlay. They provide alternatives to choose from: the technical-drawing
palette includes two papers and several ink treatments for different regions.

The two workshop palettes use seven of the new references alongside existing
materials and transparent ink. Celadon workbench uses a light sage and ivory
base with charcoal structure and narrow warm brass accents. Patinated instrument
gives the green copper and warm brown/russet regions separate roles, with pale
labels and neutral metal trim to keep the composition legible. These are
suggested colour relationships, not a prescribed stack of six layers.

Their notes retain the [source-bound visual review caveats](../reviews/README.md):
fine crazing and fibres can disappear in fit previews, copper clouds and dark
phenolic patches recur in a tiled field, and the inspected leather join
interrupts its grain. The carbon-twill reference is not suggested as a broad
fill in either palette because its reviewed repeat has a visible weave phase
jump. The [pattern guide](../docs/pattern-guide.md) explains native ink periods,
the stored semiopaque ink and background contrast.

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
python tools/catalog.py collection celadon-workbench
python tools/catalog.py collection patinated-instrument --format paths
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

Workshop selections can be exported the same way, including their exact source
generation records and review notes:

```sh
python tools/export_bundle.py --selection collections/celadon-workbench.json --include-pat --output exports/celadon-workbench.zip
python tools/export_palette.py --collection patinated-instrument --output exports/patinated-instrument.gpl
```

Celadon workbench includes two reconstructible original PATs; Patinated
instrument includes three. Each GPL export contains five catalogued base-colour
swatches, in the declared role order. The transparent ink has no opaque base
colour and is listed as skipped. See the [palette exporter guide](../docs/palettes.md)
for colour provenance and import details.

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
