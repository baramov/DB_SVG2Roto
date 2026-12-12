# DB SVG2Roto

A toolset for Foundry Nuke. Converts SVG files into editable Roto shapes.

<p align="center"><img width="2400" height="1500" alt="DB_SVG2Roto" src="https://github.com/user-attachments/assets/b8e0038c-4be8-4dae-a19b-904b281daaa2" /></p>

---

## Core Features

- **Full path support:** `<path>`, `<rect>` (including rounded corners), `<circle>`, `<ellipse>`, `<line>`, `<polyline>` and `<polygon>`. Path data covers `M L H V C S Q T A Z` in both absolute and relative form, with implicit command repetition, concatenated numbers and minified arc flags such as `a40 20 0 01160 0`.
- **Real holes:** every contour of a compound path becomes its own shape, and a hole carries the `minus` blend mode so it subtracts itself out of the matte. Both `fill-rule="nonzero"` (winding direction) and `fill-rule="evenodd"` (nesting depth) are honoured. `hole_mode="contour"` offers the other reading instead: a hole is walked into the contour around it, which reveals the element below but leaves a visible cut in the outline.
- **Document structure:** nested `<g>` elements become layers, `transform` (translate, scale, rotate, skew, matrix) is baked into the points, `<use>` resolves references through both `href` and `xlink:href` including groups inside `<defs>`, and overlapping elements keep their paint order.
- **Styling:** `<style>` blocks with tag, class and id selectors, inline `style`, presentation attributes, inheritance, `opacity`, `fill-opacity`, `stroke-opacity`, `display: none` and `visibility: hidden`. All 147 SVG 1.1 colour keywords plus `#rgb`, `#rgba`, `#rrggbb`, `#rrggbbaa`, `rgb()`, `rgba()`, `hsl()` and `hsla()` with per component percentages.
- **Strokes:** expanded into filled outlines by default, honouring `stroke-width` and `stroke-linecap`, where a closed subpath produces a proper ring. `stroke-linejoin` is approximated: the miter limit is respected, but round and bevel joins become flat corners. `stroke_mode="spline"` keeps the centreline as an open spline with a width instead, which is far lighter to work with and lets Nuke draw the joins.
- **Placement:** one SVG unit per pixel by default, or `contain`, `cover` and `stretch` to map the viewBox onto the node format. `preserveAspectRatio` alignment is honoured.
- **Robustness:** malformed path data stops with a warning instead of raising or hanging, invalid colours fall back to black with a warning, and features that cannot be converted are reported rather than silently dropped.

---

## Installation

1. Download the latest version from the **[Releases page](https://github.com/baramov/DB_SVG2Roto/releases)**.
2. Place the entire `DB_SVG2Roto` folder (containing `db_svg2roto.py` and `menu.py`) into your `.nuke` directory.
3. Add the line below to your **`~/.nuke/init.py`**:

```python
nuke.pluginAddPath('./DB_SVG2Roto')
```

`menu.py` is loaded from the same directory as `db_svg2roto.py`, so both files have to stay together.

---

## Usage

After restarting Nuke, a new **`DB Tools`** menu will appear in the top menu bar. Under **`DB Tools -> DB SVG 2 Roto -> SVG 2 Roto`** you get a file browser.

- **With a Roto selected:** the shapes are added to that node.
- **With nothing (or several nodes) selected:** a new `Roto` node is created and labelled with the SVG file name.
- Shapes use the colours from the SVG, so they are visible when the node `output` is switched from `alpha` to `rgba`. The default `alpha` output is what a matte needs.
- Anything that could not be converted is collected and shown in a message box when the conversion finishes.

The converter can also be called from the Script Editor or from another script:

```python
import db_svg2roto

db_svg2roto.svg_to_nuke_roto("/path/to/graphic.svg")
print(db_svg2roto.get_warnings())
```

### Parameters

| Parameter | Default | Meaning |
| --- | --- | --- |
| `svg_path` | `None` | File to read. A file browser is shown when it is omitted. |
| `node_class` | `"Roto"` | `"Roto"` or `"RotoPaint"`. Ignored when a selection is reused. |
| `fit_mode` | `"none"` | `"none"` for one SVG unit per pixel, `"contain"`, `"cover"` or `"stretch"` to map the viewBox onto the node format. |
| `flip_y` | `True` | Mirror the Y axis, which SVG needs because it counts downwards. |
| `reuse_selection` | `True` | Add shapes to the selected Roto instead of creating a node. An existing node is only reused when exactly one is selected. |
| `stroke_mode` | `"outline"` | `"outline"` expands strokes into filled contours. `"spline"` keeps the centreline and draws it as an open spline with a width, which needs far fewer points but leaves joins and caps to Nuke. `"none"` drops strokes. |
| `hole_mode` | `"subtract"` | `"subtract"` cuts holes with the minus blend mode, which keeps every contour as its own editable shape but also removes everything composited before the hole, so layered artwork flattens. `"contour"` walks each hole into the contour containing it instead, which preserves layering at the cost of a visible cut in the shape outline. |

---

## Limitations

- `clipPath`, `mask`, `filter`, gradients, patterns, `text`, embedded images, `foreignObject`, `<symbol>` and `stroke-dasharray` are not converted. The geometry that can be converted is still converted, and a warning names each missing feature.
- A hole that is not fully inside its contour is not handled properly, and a warning is reported. With `hole_mode="subtract"` the matte goes negative around it, with `"contour"` the contour self-intersects and may fill incorrectly. This only happens with partly overlapping subpaths under `fill-rule="evenodd"`.
- With `stroke_mode="outline"` (the default) strokes are expanded into filled outlines, and `stroke-linejoin` is approximated: round and bevel joins become flat corners. With `stroke_mode="spline"` the centreline stays an open spline, but joins and caps are Nuke's own and the SVG stroke options are ignored.
- `transform` matrices are baked into control point positions, which keeps the geometry exact but means the shape has no editable transform left.
- Fill contours are always closed. Open splines only survive through the serialised curve flags, which the converter writes after building the shape; `stroke_mode="spline"` uses this for strokes.

---

## Testing

The repository ships a fixture harness that drives Nuke in terminal mode. Each fixture runs in its own process, so a hanging parser is caught by a timeout instead of blocking the run.

```bash
python3 tests/run_tests.py
python3 tests/run_tests.py --case=hole_evenodd
python3 tests/run_tests.py --case=hole_evenodd --dump
python3 tests/run_tests.py --nuke=/Applications/Nuke17.0v4/Nuke17.0v4.app/Contents/MacOS/Nuke17.0
```

The driver locates Nuke from `--nuke`, then `NUKE_BIN`, then `nuke` on `PATH`, then the newest installed macOS application bundle. Each fixture checks control point positions, tangents, shape attributes, feather centres, rendered alpha and colour samples taken through `Node.sample()`, expected warnings, and that every command registered in `menu.py` points at a function that exists.

An offline unit suite pins the pure code (path parser, primitives, colours, styles, transforms, geometry, curve-script rewrite, SVG walk) without Nuke, replaying golden snapshots captured from the current behaviour:

```bash
python3 -B -m unittest discover -s tests/unit
```

The goldens live in `tests/unit/data/`. To re-pin them deliberately: run `tests/unit/capture_curvescript.py` and `tests/unit/capture_walk.py` under Nuke (raw curve serialisations and the descriptor trees of every fixture), then `python3 -B tests/unit/capture_golden.py` and `python3 -B tests/unit/capture_extra.py` offline. Review every diff.

---

## Compatibility

- Verified on **Nuke 15.2v9 and 17.0v4** on macOS. The code has no platform specific paths, but other systems have not been tested.
- Requires Python 3, which means Nuke 13.0 or later. Older Nuke builds with Python 2 are not supported.
- No external Python packages: the SVG parser is built on the standard library only.
