"""Capture golden snapshots of the converter's CURRENT pure behaviour.

    python3 -B tests/unit/capture_golden.py

Run once before refactoring (and only when deliberately re-pinning behaviour;
review every diff). Inputs come from the SVG fixtures plus curated edge cases;
outputs are whatever the current code produces, bugs included — that is the
point of characterisation. The curve-script section needs the raw Nuke
serialisations captured by capture_curvescript.py first.

Writes tests/unit/data/*.json. The unit suite replays the inputs and compares.
"""

import json
import os
import sys

sys.dont_write_bytecode = True

import seam

m = seam.converter


def dump(name, payload):
    path = os.path.join(seam.DATA_DIR, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=1, sort_keys=True)
    print("wrote %s (%d bytes)" % (name, os.path.getsize(path)))


def warnings_since_reset():
    return m.get_warnings()


# ---------------------------------------------------------------------------
# Curve script: expected rewrites of the raw Nuke serialisations
# ---------------------------------------------------------------------------

def capture_curvescript():
    src_dir = os.path.join(seam.DATA_DIR, "curvescript")
    if not os.path.isdir(src_dir):
        print("curvescript: no raw captures, run capture_curvescript.py under Nuke")
        return
    for file_name in sorted(os.listdir(src_dir)):
        if not file_name.endswith(".json"):
            continue
        path = os.path.join(src_dir, file_name)
        with open(path, encoding="utf-8") as handle:
            payload = json.load(handle)
        raw = payload["raw"]
        open_shapes = payload.get("open_shapes") or {}
        payload["expected_closed"] = m._rewrite_curves(raw)
        payload["expected_open"] = m._rewrite_curves(raw, open_shapes)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=1, sort_keys=True)
        print("curvescript: pinned %s" % file_name)


# ---------------------------------------------------------------------------
# Path data and primitives
# ---------------------------------------------------------------------------

SYNTHETIC_D = [
    ("empty", ""),
    ("spaces", "   "),
    ("no_moveto", "L 10 10"),
    ("after_closepath", "M0 0 L10 0 Z L5 5"),
    ("implicit_lineto", "M 1 2 3 4 5 6"),
    ("implicit_relative_lineto", "m 1 2 3 4"),
    ("h_v", "M5 5 H 20 V 30 h 5 v -5"),
    ("c_repeat", "M0 0 C 1 2 3 4 5 6 7 8 9 10 11 12"),
    ("s_after_c", "M0 0 C 1 2 3 4 5 6 S 7 8 9 10"),
    ("s_after_l", "M0 0 L5 5 S 7 8 9 10"),
    ("q_t", "M0 0 Q 5 10 10 0 T 20 0 T 30 0"),
    ("t_without_q", "M0 0 L5 5 T 10 0"),
    ("arc", "M0 0 A 40 20 30 0 1 160 0"),
    ("arc_minified_flags", "M0 0 a40 20 0 01160 0"),
    ("arc_same_point", "M10 10 A 5 5 0 0 1 10 10"),
    ("arc_zero_radius", "M0 0 A 0 5 0 0 1 10 0"),
    ("arc_flag_two", "M0 0 A 5 5 0 2 0 10 0"),
    ("concatenated_numbers", "M1-2L3.5.5.75"),
    ("exponents", "M1e2 2E-1 L 3 4"),
    ("truncated_c", "M0 0 C 1 2"),
    ("truncated_arc", "M0 0 A 5 5 0"),
    ("unknown_command", "M0 0 X 5 5"),
    ("z_closing_line", "M0 0 L10 0 L10 10 Z"),
    ("z_at_start", "M0 0 L0 0 Z"),
    ("two_subpaths", "M0 0 L10 0 Z M20 20 L30 20"),
    ("relative_after_z", "M10 10 l 10 0 z m 5 5 l 10 0"),
    ("dangling_command", "M0 0 L"),
    ("leading_comma", "M , 0 , 0 L 10 , 10"),
]

SYNTHETIC_PRIMITIVES = [
    ("rect_plain", "rect", {"x": "10", "y": "20", "width": "100", "height": "50"}),
    ("rect_rx_only", "rect", {"width": "100", "height": "50", "rx": "10"}),
    ("rect_ry_only", "rect", {"width": "100", "height": "50", "ry": "10"}),
    ("rect_round_clamped", "rect", {"width": "100", "height": "50", "rx": "80", "ry": "40"}),
    ("rect_zero_width", "rect", {"width": "0", "height": "50"}),
    ("rect_negative", "rect", {"width": "-10", "height": "50"}),
    ("rect_percent", "rect", {"x": "10%", "y": "25%", "width": "50%", "height": "10%"}),
    ("rect_units", "rect", {"width": "10mm", "height": "1in"}),
    ("circle", "circle", {"cx": "50", "cy": "60", "r": "25"}),
    ("circle_zero", "circle", {"r": "0"}),
    ("circle_negative", "circle", {"r": "-5"}),
    ("ellipse", "ellipse", {"cx": "50", "cy": "60", "rx": "40", "ry": "20"}),
    ("ellipse_missing_ry", "ellipse", {"rx": "40"}),
    ("line", "line", {"x1": "1", "y1": "2", "x2": "30", "y2": "40"}),
    ("line_defaults", "line", {}),
    ("polyline", "polyline", {"points": "0,0 50,0 50,50"}),
    ("polyline_single", "polyline", {"points": "1,2"}),
    ("polyline_odd", "polyline", {"points": "0 0 10 10 20"}),
    ("polygon", "polygon", {"points": "0,0 50,0 50,50"}),
    ("polygon_closed_already", "polygon", {"points": "0,0 50,0 50,50 0,0"}),
    ("polygon_empty", "polygon", {"points": ""}),
]


def capture_pathdata():
    parse_cases = []
    primitive_cases = []

    for fixture in seam.fixture_names():
        root = seam.fixture_root(fixture)
        svg_w, svg_h = seam.viewbox_size(root)
        for index, elem in enumerate(root.iter()):
            tag = seam.local_tag(elem)
            if tag == "path":
                d = elem.get("d", "")
                seam.reset_warnings()
                subpaths = m._parse_svg_path_d(d)
                parse_cases.append({
                    "name": "%s/path_%d" % (fixture, index),
                    "d": d,
                    "subpaths": seam.subpaths_to_json(subpaths),
                    "warnings": warnings_since_reset(),
                })
            elif tag in m._SHAPE_TAGS:
                seam.reset_warnings()
                subpaths = m._shape_element_to_subpaths(tag, elem.attrib, svg_w, svg_h)
                primitive_cases.append({
                    "name": "%s/%s_%d" % (fixture, tag, index),
                    "tag": tag, "attrib": dict(elem.attrib),
                    "svg_w": svg_w, "svg_h": svg_h,
                    "subpaths": seam.subpaths_to_json(subpaths),
                    "warnings": warnings_since_reset(),
                })

    for name, d in SYNTHETIC_D:
        seam.reset_warnings()
        subpaths = m._parse_svg_path_d(d)
        parse_cases.append({
            "name": "synthetic/" + name, "d": d,
            "subpaths": seam.subpaths_to_json(subpaths),
            "warnings": warnings_since_reset(),
        })

    for name, tag, attrib in SYNTHETIC_PRIMITIVES:
        seam.reset_warnings()
        subpaths = m._shape_element_to_subpaths(tag, attrib, 200.0, 200.0)
        primitive_cases.append({
            "name": "synthetic/" + name, "tag": tag, "attrib": attrib,
            "svg_w": 200.0, "svg_h": 200.0,
            "subpaths": seam.subpaths_to_json(subpaths),
            "warnings": warnings_since_reset(),
        })

    dump("pathdata_golden.json", {"parse_d": parse_cases, "primitives": primitive_cases})


# ---------------------------------------------------------------------------
# Colours
# ---------------------------------------------------------------------------

def capture_colors():
    inputs = sorted(m.NAMED_COLORS)
    inputs += [
        None, "", "   ", "none", "NONE", "transparent", "currentColor",
        "url(#gradient)", "url(#pattern)",
        "#f00", "#F00", "#f008", "#ff0000", "#FF0000", "#ff000080",
        "#gg0", "#12345", "#1234567", "#12", "#gggggg", "#12g456", "#f0g",
        "rgb(255, 0, 0)", "rgb(100%, 0%, 0%)", "rgb(255 0 0)",
        "rgba(255, 0, 0, 0.5)", "rgba(100%, 0%, 0%, 50%)",
        "rgb(300, -20, 0)", "rgb(1, 2)", "rgb(a, b, c)", "rgb()",
        "hsl(0, 100%, 50%)", "hsl(120, 100%, 50%)", "hsl(240, 100%, 50%)",
        "hsl(120, 100, 50)", "hsl(-120, 50%, 25%)",
        "hsla(240, 100%, 50%, 0.25)", "hsla(0, 0%, 0%, 50%)",
        "hsl(0, 150%, -10%)", "hsl(0)", "notacolor", "  RED  ",
    ]
    cases = []
    for value in inputs:
        seam.reset_warnings()
        # Characterisation pins crashes too: invalid hex digits currently
        # raise instead of warning (see "#gg0"). Recorded, not fixed here.
        try:
            result = m._parse_color(value)
            error = None
        except Exception as exc:
            result = None
            error = type(exc).__name__
        cases.append({
            "input": value,
            "result": list(result) if result is not None else None,
            "error": error,
            "warnings": warnings_since_reset(),
        })
    dump("colors_golden.json", {"cases": cases})


# ---------------------------------------------------------------------------
# Styles: lengths, CSS, cascade, paint
# ---------------------------------------------------------------------------

CSS_SVG = """<svg xmlns="http://www.w3.org/2000/svg">
<style>
/* a comment */
rect { fill: red; stroke: black; }
.a, .b { stroke: blue; stroke-width: 2; }
#x { fill: green; }
rect.a { fill: purple; }
</style>
<rect id="x" class="a b" fill="black" style="stroke: yellow; opacity: 0.5"/>
<circle class="b" fill="white"/>
<g fill="navy" opacity="0.4"><rect/></g>
</svg>"""


def capture_style():
    lengths = []
    for value, default, ref in [
        ("10", 0.0, 100.0), ("10px", 0.0, 100.0), ("10pt", 0.0, 100.0),
        ("1pc", 0.0, 100.0), ("10mm", 0.0, 100.0), ("1cm", 0.0, 100.0),
        ("1in", 0.0, 100.0), ("50%", 0.0, 200.0), ("", 5.0, 100.0),
        (None, 7.0, 100.0), ("abc", 3.0, 100.0), ("10em", 0.0, 100.0),
        ("-5.5e1px", 0.0, 100.0), (" 12 ", 0.0, 100.0), ("+3.5", 0.0, 100.0),
        (".5", 0.0, 100.0),
    ]:
        lengths.append({"value": value, "default": default, "ref": ref,
                        "result": m._parse_length(value, default, ref)})

    import xml.etree.ElementTree as ET
    root = ET.fromstring(CSS_SVG)
    rules = m._parse_css_styles(root)

    cascade = []
    parents = [
        {},
        {"fill": "purple", "opacity": "0.5", "stroke-width": "9",
         "visibility": "hidden", "display": "none"},
    ]
    for index, elem in enumerate(root.iter()):
        for parent in parents:
            cascade.append({
                "name": "elem_%d" % index,
                "tag": seam.local_tag(elem),
                "attrib": dict(elem.attrib),
                "parent": parent,
                "style": m._get_computed_style(elem, parent, rules),
            })

    paint = []
    for style in [
        {},
        {"fill": "red"},
        {"fill": "none", "stroke": "blue", "stroke-width": "4"},
        {"fill": "red", "opacity": "0.5", "fill-opacity": "0.5"},
        {"fill": "#ff000080", "stroke": "rgba(0,0,255,0.25)",
         "stroke-opacity": "0.5", "stroke-width": "10"},
        {"fill": "red", "opacity": "bogus", "fill-opacity": "bogus",
         "stroke": "blue", "stroke-opacity": "bogus"},
        {"stroke": "blue", "stroke-width": "50%"},
        {"stroke": "blue"},
    ]:
        for matrix in [m.IDENTITY_MATRIX, (2.0, 0.0, 0.0, 4.0, 0.0, 0.0)]:
            seam.reset_warnings()
            paint.append({"style": style, "ref_width": 200.0, "matrix": list(matrix),
                          "result": m._paint_values(style, 200.0, matrix),
                          "warnings": warnings_since_reset()})

    dump("style_golden.json", {"lengths": lengths, "css_rules": rules,
                               "cascade": cascade, "paint": paint})


# ---------------------------------------------------------------------------
# Transforms
# ---------------------------------------------------------------------------

def capture_transform():
    strings = [
        None, "", "translate(10)", "translate(10, 20)", "scale(2)",
        "scale(2, 3)", "rotate(90)", "rotate(45, 10, 10)", "skewX(30)",
        "skewY(15)", "matrix(1, 2, 3, 4, 5, 6)",
        "translate(10, 20) rotate(90) scale(2)",
        "rotate(90) translate(10, 0)", "translate() scale(2)",
        "foo(1) translate(5)", "matrix(1, 0, 0, 1)",
        "translate(1e2, -2.5)",
    ]
    cases = [{"input": s, "matrix": list(m._parse_transform(s))} for s in strings]

    products = []
    for m1 in [m.IDENTITY_MATRIX, (2.0, 0.0, 0.0, 3.0, 10.0, 20.0)]:
        for m2 in [m.IDENTITY_MATRIX, (0.0, 1.0, -1.0, 0.0, 5.0, -5.0)]:
            products.append({"m1": list(m1), "m2": list(m2),
                             "result": list(m._mat_mul(m1, m2))})

    applications = []
    for matrix in [m.IDENTITY_MATRIX, (2.0, 0.0, 0.0, 3.0, 10.0, 20.0),
                   (0.0, 1.0, -1.0, 0.0, 0.0, 0.0)]:
        for point in [(0.0, 0.0), (5.0, -7.0)]:
            applications.append({"matrix": list(matrix), "point": list(point),
                                 "result": list(m._mat_apply(matrix, point)),
                                 "scale_avg": m._mat_scale_avg(matrix)})

    dump("transform_golden.json", {"parse": cases, "mul": products,
                                   "apply": applications})


# ---------------------------------------------------------------------------
# Geometry
# ---------------------------------------------------------------------------

SQUARE = [(0.0, 0.0), (100.0, 0.0), (100.0, 100.0), (0.0, 100.0)]
SQUARE_CW = list(reversed(SQUARE))
HOLE_A = [(45.0, 40.0), (55.0, 40.0), (55.0, 50.0), (45.0, 50.0)]
HOLE_B = [(45.0, 10.0), (55.0, 10.0), (55.0, 20.0), (45.0, 20.0)]
L_SHAPE = [(0.0, 0.0), (60.0, 0.0), (60.0, 30.0), (30.0, 30.0),
           (30.0, 60.0), (0.0, 60.0)]


def element_data(tag, attrib, svg_w, svg_h):
    raw = m._shape_element_to_subpaths(tag, attrib, svg_w, svg_h)
    return [{"segments": segments, "closed": closed,
             "polygon": m._sample_subpath_points(segments, closed)}
            for segments, closed in raw]


def band_inputs(data, fill_rule):
    """Outer contours with their holes, grouped the way emit_fill groups them."""
    contours = [entry["polygon"] for entry in data]
    classification = m._classify_contours(contours, fill_rule)
    painted = [i for i, (is_hole, _) in enumerate(classification) if not is_hole]
    holes_by_parent = {}
    for index, (is_hole, depth) in enumerate(classification):
        if not is_hole or len(contours[index]) < 3:
            continue
        for candidate in painted:
            if (classification[candidate][1] == depth - 1
                    and m._point_in_poly(contours[index][0], contours[candidate])):
                holes_by_parent.setdefault(candidate, []).append(index)
                break
    cases = []
    for index in painted:
        holes = holes_by_parent.get(index, [])
        if not holes:
            continue
        outer_positive = m._signed_area(contours[index]) > 0
        hole_segments = []
        for hole in holes:
            segments = m._closed_segments(data[hole]["segments"])
            flip = outer_positive == (m._signed_area(contours[hole]) > 0)
            hole_segments.append([seam.segments_to_json(segments), flip])
        cases.append({
            "fill_rule": fill_rule,
            "contours": contours,
            "classification": classification,
            "outer_polygon": contours[index],
            "hole_polygons": [contours[h] for h in holes],
            "outer_segments": seam.segments_to_json(m._closed_segments(data[index]["segments"])),
            "hole_segments": hole_segments,
        })
    return cases


def capture_geometry():
    point_in_poly = []
    for poly in [SQUARE, L_SHAPE, SQUARE[:2], []]:
        for point in [(50.0, 50.0), (-1.0, 50.0), (0.0, 0.0), (100.0, 50.0),
                      (50.0, 0.0), (15.0, 45.0), (45.0, 15.0), (101.0, 101.0)]:
            point_in_poly.append({"point": list(point), "polygon": poly,
                                  "result": m._point_in_poly(point, poly)})

    areas = [{"polygon": poly, "result": m._signed_area(poly)}
             for poly in [SQUARE, SQUARE_CW, L_SHAPE,
                          [(0.0, 0.0), (10.0, 0.0), (0.0, 10.0)]]]

    crossings = []
    for a1, a2, b1, b2 in [
        ((0, 0), (10, 10), (0, 10), (10, 0)),
        ((0, 0), (10, 0), (5, 0), (15, 0)),
        ((0, 0), (10, 0), (10, 0), (20, 10)),
        ((0, 0), (10, 0), (0, 1), (10, 1)),
        ((0, 0), (10, 10), (5, 5), (15, 15)),
    ]:
        crossings.append({"a1": list(a1), "a2": list(a2),
                          "b1": list(b1), "b2": list(b2),
                          "result": m._segments_cross(a1, a2, b1, b2)})

    splits = []
    segment = m.CubicSeg((0.0, 0.0), (10.0, 0.0), (20.0, 10.0), (30.0, 10.0))
    for t in [0.25, 0.5, 0.75]:
        left, right = m._split_cubic(segment, t)
        splits.append({"segment": seam.segments_to_json([segment])[0],
                       "t": t, "left": seam.segments_to_json([left]),
                       "right": seam.segments_to_json([right])})
    subsegments = []
    for t0, t1 in [(0.0, 1.0), (0.0, 0.5), (0.5, 1.0), (0.2, 0.8), (0.3, 0.3)]:
        subsegments.append({"segment": seam.segments_to_json([segment])[0],
                            "t0": t0, "t1": t1,
                            "result": seam.segments_to_json(
                                [m._subsegment(segment, t0, t1)])})

    samples = []
    classify = []
    overflow = []
    bands = []
    strokes = []
    offsets = []
    beziers = []

    stroke_combos = [
        {"width": 8.0, "linecap": "butt", "linejoin": "miter", "miter_limit": 4.0},
        {"width": 12.0, "linecap": "round", "linejoin": "bevel", "miter_limit": 4.0},
        {"width": 5.0, "linecap": "square", "linejoin": "round", "miter_limit": 2.0},
    ]

    sources = []
    for fixture in seam.fixture_names():
        root = seam.fixture_root(fixture)
        svg_w, svg_h = seam.viewbox_size(root)
        for index, elem in enumerate(root.iter()):
            tag = seam.local_tag(elem)
            if tag in m._SHAPE_TAGS:
                data = element_data(tag, elem.attrib, svg_w, svg_h)
                if data:
                    sources.append(("%s/%s_%d" % (fixture, tag, index), data))

    sources.append(("synthetic/two_holes", [
        {"segments": [m.CubicSeg.from_line(SQUARE[i], SQUARE[(i + 1) % 4]) for i in range(4)],
         "closed": True, "polygon": SQUARE},
        {"segments": [m.CubicSeg.from_line(HOLE_A[i], HOLE_A[(i + 1) % 4]) for i in range(4)],
         "closed": True, "polygon": HOLE_A},
        {"segments": [m.CubicSeg.from_line(HOLE_B[i], HOLE_B[(i + 1) % 4]) for i in range(4)],
         "closed": True, "polygon": HOLE_B},
    ]))

    for name, data in sources:
        for entry_index, entry in enumerate(data):
            label = "%s/sub_%d" % (name, entry_index)
            samples.append({
                "name": label,
                "segments": seam.segments_to_json(entry["segments"]),
                "closed": entry["closed"],
                "points": entry["polygon"],
            })
            closed_segments = m._closed_segments(entry["segments"])
            for transform_name, to_nuke in [("identity", seam.identity),
                                            ("flip_y", seam.flip_y)]:
                beziers.append({
                    "name": "%s/%s" % (label, transform_name),
                    "kind": "closed",
                    "transform": transform_name,
                    "segments": seam.segments_to_json(closed_segments),
                    "points": m._bezier_points(closed_segments, to_nuke),
                })
            if entry["segments"]:
                beziers.append({
                    "name": "%s/open" % label,
                    "kind": "open",
                    "transform": "identity",
                    "segments": seam.segments_to_json(entry["segments"]),
                    "points": m._open_bezier_points(entry["segments"], seam.identity),
                })
            beziers.append({
                "name": "%s/polygon" % label,
                "kind": "polygon",
                "transform": "identity",
                "polygon": entry["polygon"],
                "points": m._polygon_points(entry["polygon"], seam.identity),
            })
            polygon = entry["polygon"]
            if len(polygon) >= 2:
                for combo in stroke_combos:
                    strokes.append(dict(
                        name=label, polygon=polygon, closed=entry["closed"],
                        result=m._build_stroke_polygons(
                            polygon, combo["width"], entry["closed"],
                            linecap=combo["linecap"], linejoin=combo["linejoin"],
                            miter_limit=combo["miter_limit"]),
                        **combo))
                left, right = m._offset_polyline(polygon, 4.0, entry["closed"])
                offsets.append({"name": label, "polygon": polygon,
                                "half_w": 4.0, "closed": entry["closed"],
                                "left": left, "right": right})

        contours = [entry["polygon"] for entry in data]
        for fill_rule in ["nonzero", "evenodd"]:
            classification = m._classify_contours(contours, fill_rule)
            classify.append({"name": name, "fill_rule": fill_rule,
                             "polygons": contours, "result": classification})
            overflow.append({"name": name, "fill_rule": fill_rule,
                             "polygons": contours,
                             "classification": classification,
                             "result": m._holes_overflow(contours, classification)})
            for case in band_inputs(data, fill_rule):
                case["name"] = name
                case["band_contour"] = m._band_contour(
                    case["outer_polygon"], case["hole_polygons"], case["contours"])
                holes = [(seam.segments_from_json(segments), flip)
                         for segments, flip in case["hole_segments"]]
                case["band_segments"] = seam.segments_to_json(m._band_segments(
                    seam.segments_from_json(case["outer_segments"]),
                    holes, case["contours"]))
                bands.append(case)

    dump("geometry_golden.json", {
        "point_in_poly": point_in_poly, "signed_area": areas,
        "segments_cross": crossings, "split_cubic": splits,
        "subsegment": subsegments, "sample": samples,
        "classify": classify, "holes_overflow": overflow,
        "bands": bands, "strokes": strokes, "offsets": offsets,
        "beziers": beziers,
    })


def capture_viewport():
    cases = []
    for fixture in seam.fixture_names():
        root = seam.fixture_root(fixture)
        viewbox = m._viewbox(root)
        entry = {"name": fixture, "viewbox": list(viewbox), "fits": []}
        for fit_mode in ["none", "contain", "cover", "stretch", "bogus"]:
            for flip_y in [True, False]:
                seam.reset_warnings()
                viewport = m._Viewport(viewbox, root.get("preserveAspectRatio"),
                                       200.0, 200.0, fit_mode, flip_y)
                probes = [(0.0, 0.0), (viewbox[2], viewbox[3]),
                          (viewbox[0], viewbox[1]), (viewbox[2] * 0.5, viewbox[3] * 0.25)]
                entry["fits"].append({
                    "fit_mode": fit_mode, "flip_y": flip_y,
                    "scale": [viewport.scale_x, viewport.scale_y],
                    "offset": [viewport.offset_x, viewport.offset_y],
                    "points": [list(viewport.to_nuke(x, y)) for x, y in probes],
                    "warnings": m.get_warnings(),
                })
        cases.append(entry)
    dump("viewport_golden.json", {"cases": cases})


def main():
    capture_curvescript()
    capture_pathdata()
    capture_colors()
    capture_style()
    capture_transform()
    capture_geometry()
    capture_viewport()
    return 0


if __name__ == "__main__":
    sys.exit(main())
