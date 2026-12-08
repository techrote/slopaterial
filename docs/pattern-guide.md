# Use and inspect the transparent ink patterns

The twelve original [Pack 02 ink overlays](../mediumqual/material_texture_pack_02/fill_patterns/)
are 1024 × 1024 RGBA PNGs. Their visible marks use one near-black colour,
**RGB (18, 22, 24), or `#121618`**, and alpha **188/255** (about **73.73%**).
All remaining pixels have alpha zero. These values are measured from the
unchanged PNGs, not inferred from their names or thumbnails.

Every overlay has a smaller exact native pixel repeat inside its 1024-pixel
canvas. The table below records the shortest horizontal and vertical cyclic
periods, measured independently. This establishes that each whole-image join
reproduces transitions already present inside that image. It does not grant
artistic acceptance, production approval, physical scale, or good appearance
after arbitrary resampling. The assets remain `mediumqual` candidates.

## Exact native periods

Each pattern name links to its authoritative source PNG. Horizontal means a
translation in the x direction; vertical means a translation in the y direction.
A period of 1 means the pattern is constant along that axis. The two periods
describe a repeating rectangle and do not claim the smallest possible oblique
lattice cell.

| Source pattern | Horizontal period | Vertical period | Repeats across the 1024 × 1024 PNG | Pixels with nonzero alpha |
| --- | ---: | ---: | --- | ---: |
| [Sparse Microdot](../mediumqual/material_texture_pack_02/fill_patterns/01_Sparse_Microdot_Ink_Transparent.png) | 32 px | 32 px | 32 × 32 | 2.05% |
| [Dense Halftone Dot](../mediumqual/material_texture_pack_02/fill_patterns/02_Dense_Halftone_Dot_Ink_Transparent.png) | 16 px | 16 px | 64 × 64 | 14.45% |
| [45 Degree Hatch](../mediumqual/material_texture_pack_02/fill_patterns/03_45_Degree_Hatch_Ink_Transparent.png) | 32 px | 32 px | 32 × 32 | 6.25% |
| [45 Degree Crosshatch](../mediumqual/material_texture_pack_02/fill_patterns/04_45_Degree_Crosshatch_Ink_Transparent.png) | 32 px | 32 px | 32 × 32 | 12.11% |
| [Fine Pinstripe](../mediumqual/material_texture_pack_02/fill_patterns/05_Fine_Pinstripe_Ink_Transparent.png) | 16 px | 1 px | 64 × 1024 | 12.50% |
| [Fine Scanline](../mediumqual/material_texture_pack_02/fill_patterns/06_Fine_Scanline_Ink_Transparent.png) | 1 px | 16 px | 1024 × 64 | 12.50% |
| [Technical Square Grid](../mediumqual/material_texture_pack_02/fill_patterns/07_Technical_Square_Grid_Ink_Transparent.png) | 64 px | 64 px | 16 × 16 | 6.15% |
| [Rhombus Grid](../mediumqual/material_texture_pack_02/fill_patterns/08_Rhombus_Grid_Ink_Transparent.png) | 64 px | 32 px | 16 × 32 | 6.05% |
| [Offset Dot Grid](../mediumqual/material_texture_pack_02/fill_patterns/09_Offset_Dot_Grid_Ink_Transparent.png) | 64 px | 64 px | 16 × 16 | 5.32% |
| [Irregular Stipple](../mediumqual/material_texture_pack_02/fill_patterns/10_Irregular_Stipple_Ink_Transparent.png) | 128 px | 128 px | 8 × 8 | 5.05% |
| [Tight Chevrons](../mediumqual/material_texture_pack_02/fill_patterns/11_Tight_Chevrons_Ink_Transparent.png) | 64 px | 64 px | 16 × 16 | 3.12% |
| [Small Woven Check](../mediumqual/material_texture_pack_02/fill_patterns/12_Small_Woven_Check_Ink_Transparent.png) | 16 px | 16 px | 64 × 64 | 26.95% |

The coverage column counts the support of the ink. It is neither average alpha
nor an estimate of perceived darkness. For example, Small Woven Check marks
about 26.95% of the pixels, and each marked pixel is still only 73.73% opaque.

## Choose a scale and background deliberately

Start at **100% source pixels** in the gallery inspector, with a light surface
or plain light background. Compare that view with the final intended display
size. A fit-to-window thumbnail can conceal a break, blur a narrow line, or
create a different apparent density through sampling. The 16-pixel patterns
and fine lines are especially sensitive to reduction. If the final design has
moire or flickering line weights, adjust the scale in the destination editor
and inspect the actual exported result.

The near-black ink has little contrast against a similarly dark base. On a
light base it darkens the marked pixels; on a darker-than-ink base it can
slightly lighten them. Lowering overlay opacity reduces the difference further.
A 100% overlay-opacity setting preserves the source alpha of 188; it does not
turn the ink fully opaque. In an ordinary alpha composite, effective alpha is
the source alpha multiplied by the additional layer opacity. A 40% setting,
for example, gives about 29.49% effective opacity at a marked pixel.

Use a lighter base, recolour a derived copy, or choose a different overlay when
the marks need more contrast. Keep the original source PNG unchanged. Colour
management and blending options in the destination editor can change the
rendered result, so judge contrast there as well as in the browser.

The stipple pattern is irregular **within a 128 × 128 pixel motif**. That exact
motif repeats eight times in each direction inside the stored PNG. It is useful
as a repeatable stipple fill, but a large field can expose the repeated dot
arrangement. Its name should not be interpreted as nonrepeating random noise.

Rhombus Grid has different horizontal and vertical periods. Pinstripe and
Scanline are constant along one direction. These directional properties are
part of their design; the PNG's square canvas does not imply an isotropic mark.
Rotate or rescale a working copy only after checking the intended orientation
and output sampling.

## What the exact proof establishes

[`tools/analyze_patterns.py`](../tools/analyze_patterns.py) reads only the twelve
original Pack 02 overlays. For each PNG it first verifies the stored SHA-256
from the normalized catalog, decodes its native 1024 × 1024 RGBA pixels, and
compares the alpha channel at divisors of each axis length in increasing order.
The first candidate for which **every** corresponding alpha value is equal is
accepted as the minimum period.
The least cyclic period must divide the axis length, so checking the divisors
is sufficient. There are only eleven candidates per 1024-pixel axis.

The analyzer separately checks every nontransparent pixel's RGB value. All
twelve current sources use the constant colour `(18, 22, 24)`. Constant visible
colour plus periodic alpha proves the same native ink repeat when composited
on a constant background. RGB hidden under alpha zero does not affect that
proof. For a future multicolour input, alpha periodicity alone would be
insufficient; the reusable helper reports that limitation instead of asserting
a visible colour repeat.

For all twelve originals, each period is smaller than 1024 and divides it
exactly. Therefore a transition from pixel 1023 to pixel 0 has an identical
counterpart at an internal period boundary. There is no unique whole-PNG join
introduced by repeating the canvas. This is stronger than a low average edge
difference, which can miss a localized defect, but still cannot decide whether
the pattern's repeated motif is attractive at the chosen size.

These diagnostics do not assess a paired material's continuity, the appearance
of a multiscale composition, an application's resampling, or a physical repeat
size. No source image, historical catalog, seam score, or maturity folder is
changed by the analysis.

## Reproduce the measurements

With the Python dependencies from [`requirements.txt`](../requirements.txt)
installed, run from the repository root:

```sh
python tools/analyze_patterns.py
python tools/analyze_patterns.py > pattern-analysis.json
python -m unittest discover -s tests -p test_pattern_analysis.py -v
```

The JSON includes exact alpha histograms, source paths and SHA-256 values,
minimum axis periods, repeat counts, visible colour checks and limitations.
It is deterministic and contains no absolute paths or run-time timestamps.
The command writes only to standard output; redirection is optional and should
use a new report filename. `--root /path/to/slopaterial` inspects another
checkout. An invalid or changed source fails with status 2.

The regression cases include a one-pixel alpha change that destroys both short
periods, a cropped pattern whose motif no longer divides the canvas, hidden RGB
that should not affect compositing, and a visible colour change for which an
alpha-only proof would be misleading.
