# Starter preview recipes

Use **Open recipe** in the [material browser](../../gallery/index.html) to select
one of these JSON files. Each recipe restores a material/ink composition and
adds both source textures to your existing selection. The recorded stored PNG
digests bind the recipe to its source versions.

| Recipe | Drawing direction |
| --- | --- |
| [Brass technical grid](brass-technical-grid.json) | A restrained technical grid over satin brass; 28% ink strength. |
| [Blue paper crosshatch](blue-paper-crosshatch.json) | Cool rag paper with a separate crosshatch layer; 30% ink strength. |
| [Ivory paper stipple](ivory-paper-stipple.json) | Warm drawing-paper reference with independent irregular stipple; 45% ink strength. |

These are suggested preview settings, not new or promoted source textures. All
three open as fitting 2 × 2 repeats. **100%** switches to source-pixel inspection.
The ivory paper comes from the rough-reference pack; its own tiling remains
unverified. Its 1254-pixel tile and the 1024-pixel ink retain different intervals.

The same files select source PNGs for export:

```sh
python tools/export_bundle.py --selection examples/previews/brass-technical-grid.json --output brass-grid-sources.zip --include-pat
python tools/export_bundle.py --verify brass-grid-sources.zip
```

See [preview recipe format and behaviour](../../docs/preview-recipes.md) for the
source-identity contract, import checks and rendering semantics.
