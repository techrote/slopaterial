# Starter preview recipes

Use **Open recipe** in the [material browser](../../gallery/index.html) to select
one of these JSON files. Each recipe restores a drawing setup and
adds its one or two source textures to your existing selection. The recorded stored PNG
digests bind the recipe to its source versions.

| Recipe | Drawing direction |
| --- | --- |
| [Brass technical grid](brass-technical-grid.json) | A restrained technical grid over satin brass; 28% ink strength. |
| [Blue paper crosshatch](blue-paper-crosshatch.json) | Cool rag paper with a separate crosshatch layer; 30% ink strength. |
| [Ivory paper stipple](ivory-paper-stipple.json) | Warm drawing-paper reference with independent irregular stipple; 45% ink strength. |
| [Graphite light grid](graphite-light-grid.json) | Off-white technical marks over dark polymer; 200% relative ink size and 38% strength. |
| [Celadon soft stipple](celadon-soft-stipple.json) | A muted sage stipple over pale ceramic; 75% relative ink size and 28% strength. |
| [Patina wide hatch](patina-wide-hatch.json) | Widely spaced dark green hatching over copper patina; 200% relative ink size and 30% strength. |
| [Celadon grid](celadon-grid.json) | A tinted technical grid over ceramic; the editable export uses its saved 35% scale. |
| [Ink over checkerboard](ink-first.json) | The technical grid alone at 73% strength; three repeats with the transparency backdrop visible. |

These are suggested preview settings, not new or promoted source textures. The
first six open as fitting 2 × 2 repeats. The celadon grid also opens in Fit;
the ink-only example opens at manual scale with 3 × 3 repeats. Both also serve
as [editable drawing examples](../../docs/editable-drawings.md), whose exports
use the saved manual percentage independently of the browser viewport.
**100%** switches to source-pixel inspection;
set **Ink size** to 100% as well when comparing original ink pixels. The first
three keep the source ink colour and original relative size. The next three
demonstrate independent sizing and alpha-preserving tint.

Ivory paper, celadon ceramic and copper patina are rough references whose
repeats have not been accepted for production. Their 1254-pixel tiles and the
1024-pixel ink retain different intervals. In particular, broad patina clouds
remain recognisable across a large fill. Treat these recipes as bounded drawing
panels and inspect the native sources before using a larger area.

The new compositions were visually checked in the gallery on 8 December 2026:
the graphite grid remains light against the dark field, the ceramic stipple is
subtle, and the patina hatch stays separate from the surface. This is an
AI-assisted composition check at the displayed scale, not a change to the
source reviews or maturity stages. Fit scale depends on the available viewport.

**Download recipe PNG ZIP** in the inspector packages either the starter or
your adjusted composition with its original PNGs. The same files select source
PNGs for command-line export:

```sh
python tools/export_bundle.py --selection examples/previews/brass-technical-grid.json --output brass-grid-sources.zip --include-pat
python tools/export_bundle.py --verify brass-grid-sources.zip
```

See [preview recipe format and behaviour](../../docs/preview-recipes.md) for the
source-identity contract, import checks and rendering semantics.
