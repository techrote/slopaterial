# Check the exports in native GIMP

The ordinary source, PAT, and bundle checks do not need GIMP. This optional
check goes further by loading the resources in an **already installed GIMP 3**
with its `python-fu-eval` batch interpreter. It never installs packages.

From the repository root, after installing the ordinary Python dependencies:

```sh
python tools/verify_gimp.py
python tools/verify_gimp.py --json > native-gimp-report.json
```

Pass an executable explicitly when GIMP is outside `PATH`:

```sh
python tools/verify_gimp.py --gimp /path/to/gimp-console-3.0 --json
```

The command discovers `gimp-console-3.0`, `gimp-3.0`, `gimp-console`, or `gimp`
in that order. GIMP 2 is rejected with a clear error. Some GIMP distributions
omit Python plug-ins; a successful process exit without a complete native
batch response is an error. `--timeout 180` sets the native batch deadline in
seconds; resource preparation and the separate version query are outside it.
`--root PATH` checks a different checkout.

## What is checked

Every catalogue PNG is copied without changing its bytes into a temporary
pattern directory. Its native width, height, channel count, and complete
8-bit RGBA pixel buffer must match the source. Opaque sources are compared
with alpha set to 255; transparency and hidden RGB values are preserved in
the comparison. Temporary PNG basenames are unique, so identical basenames
in separate future packs cannot select the wrong pattern.

Every asset with historical PAT metadata is reconstructed using its original
display name and must match its recorded PAT SHA-256 before GIMP starts.
GIMP then loads that PAT and returns its native dimensions, four channels,
display name, and RGBA buffer for an independent comparison. This does not
invent historical PAT files for packs without a PAT manifest.

Each curated collection is also exported to GPL. GIMP's palette reader must
return its exact display name, column setting, ordered Unicode swatch names,
colour count, and 8-bit sRGB values. Assets without a catalogued base colour
remain omitted as described in [the palette guide](palettes.md). The reported
swatch count includes one occurrence in each collection where it appears.

These checks establish compatibility with the **reported GIMP version**.
They do not inspect the GUI, judge the visual repeat, measure physical
material colours, or grant production approval.

## Isolation and diagnostic evidence

The command creates a fresh temporary personal GIMP directory, XDG config,
cache, and data directories. Both user and system `gimprc` paths are explicit;
pattern and palette paths point only at copied test resources. A new GIMP
instance is used, with no interface or fonts. Existing personal profiles,
resources, and settings are not loaded or modified. The temporary profile
and generated copies are removed after the check.

The JSON report records the executable, exact engine version, source and
generated resource hashes, expected and observed native values, and captured
standard output/error. Native startup and shutdown messages are retained even
when every resource check succeeds. The exit status, completed response, and
all resource comparisons must pass; a reassuring log message alone is never
accepted as proof.

On 2026-12-08, the complete 64-source library passed this command in installed
**GIMP 3.0.4** on Linux: 64 PNG patterns, 46 historical PAT patterns, and seven
GPL palettes with 32 ordered swatches. All full native pixel buffers matched.
The [complete dated evidence](verification/gimp-3.0.4-expanded-palettes-20261208.json)
records source hashes, expected and observed values, and native diagnostics.

The [earlier same-day report](verification/gimp-3.0.4-20261208.json) records
five palettes and 22 swatches, before the two workshop collections were
added. In that historical report, `source_sha256` names the stored PNG bytes.
New reports use `stored_png_sha256` and `original_source_sha256` separately,
so the pale-concrete lossless container re-encode stays explicit.
That headless installation emitted Script-Fu/display and shutdown diagnostics;
the Python resource probe completed and the GIMP process exited successfully.
This is evidence for that engine and collection, rather than a claim about
every GIMP version or desktop environment.

## Native API references

- [GIMP command-line options and profile environment](https://www.gimp.org/man/gimp.html)
- [Pattern native buffers](https://developer.gimp.org/api/3.0/libgimp/method.Pattern.get_buffer.html)
- [Palette colormap values](https://developer.gimp.org/api/3.0/libgimp/method.Palette.get_colormap.html)
- [GPL file format](https://developer.gimp.org/core/standards/gpl/)

The Python regression suite checks response validation, source-copy integrity,
missing-engine errors, and profile isolation without requiring GIMP. Run the
optional command itself when native integration evidence is needed.
