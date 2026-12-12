"""Capture an extended input corpus for the mutation gate.

    python3 -B tests/unit/capture_extra.py

The original goldens pin the pre-refactoring behaviour on the fixtures. This
corpus EXTENDS the inputs (arc flag combinations, primitive attribute
defaults, the full hue circle, synthetic walk documents, geometry helper
probes) to kill boundary and default-value mutants. Captured from the current
code, whose equivalence to the baseline is already established by the
fixture goldens and the Nuke harness. Review every diff when re-running.
"""

import json
import os
import sys
import xml.etree.ElementTree as ET

sys.dont_write_bytecode = True

import seam

m = seam.converter


def dump(name, payload):
    path = os.path.join(seam.DATA_DIR, name)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=1, sort_keys=True)
    print("wrote %s (%d bytes)" % (name, os.path.getsize(path)))


ARCS = [
    "M0 0 A 40 20 0 0 0 160 0",
    "M0 0 A 40 20 0 0 1 160 0",
    "M0 0 A 40 20 0 1 0 160 0",
    "M0 0 A 40 20 0 1 1 160 0",
    "M0 0 A 40 20 90 0 1 160 0",
    "M0 0 A 40 20 360 0 1 160 0",
    "M0 0 A 40 20 -30 1 0 160 0",
    "M0 0 A 5 5 0 0 1 100 0",
    "M0 0 A 50 50 0 0 1 100 0",
    "M0 0 A 40 1 0 0 1 160 0",
    "M0 0 A 1e-7 1e-7 0 0 1 10 0",
    "M0 0 a 40 20 0 0 1 160 0 a 40 20 0 0 1 -160 0",
    "M0 0 A 40 20 0 0 1 160 0 A 40 20 0 0 1 0 0",
    "M0 0 A 40 20 0 0 1 0 0.0001",
    "M10 20 A 30 60 45 1 1 -50 80",
    "M0 0 A 4 4 0 0 1 10 0",
    "M0 0 A 2 2 0 0 1 1 0",
    "M0 0 A 40 20 30 0 1 100 50",
]

PRIMITIVES = [
    ("circle", {"r": "10"}),
    ("circle", {}),
    ("circle", {"cx": "5", "r": "10"}),
    ("ellipse", {"rx": "10", "ry": "5"}),
    ("ellipse", {"ry": "5"}),
    ("ellipse", {"cx": "5", "cy": "6", "rx": "10", "ry": "5"}),
    ("line", {"x2": "10", "y2": "10"}),
    ("line", {}),
    ("line", {"x1": "1", "y1": "2"}),
    ("rect", {"width": "10", "height": "10"}),
    ("rect", {"width": "10", "height": "10", "rx": "3"}),
    ("rect", {"width": "10", "height": "10", "ry": "3"}),
    ("rect", {"width": "10%", "height": "10%"}),
    ("rect", {"x": "5", "y": "6", "width": "10", "height": "10", "rx": "20", "ry": "20"}),
    ("rect", {"height": "10"}),
    ("rect", {}),
    ("rect", {"width": "0.5", "height": "10"}),
    ("rect", {"width": "10", "height": "0"}),
    ("rect", {"width": "10", "height": "10", "rx": "10%"}),
    ("rect", {"width": "10"}),
    ("rect", {"width": "10", "height": "0.5"}),
    ("rect", {"width": "10", "height": "10", "ry": "10%"}),
    ("rect", {"x": "10%", "y": "10%", "width": "10", "height": "10"}),
    ("circle", {"cx": "10%", "cy": "10%", "r": "10%"}),
    ("ellipse", {"cx": "10%", "cy": "10%", "rx": "10%", "ry": "10%"}),
    ("line", {"x1": "10%", "y1": "10%", "x2": "20%", "y2": "20%"}),
    ("polyline", {"points": "1 2 3 4 5 6"}),
    ("polygon", {"points": "1 2 3 4 5 6"}),
]

HSL_INPUTS = (
    ["hsl(%d, 100%%, 50%%)" % hue
     for hue in [0, 30, 60, 90, 120, 150, 180, 210, 240, 270, 300, 324, 350, 360, -30, 720]]
    + ["hsl(0, 0%, 50%)", "hsl(120, 0%, 25%)", "hsl(0, 100%, 0%)",
       "hsl(0, 100%, 100%)", "hsl(210, 50%, 25%)", "hsl(210, 50%, 75%)",
       "hsla(324, 100%, 50%, 0.25)", "hsl(30, 100, 50)", "hsl(324, 1, 0.5)"]
)

WALK_SVGS = [
    ("use_xlink",
     '<svg xmlns="http://www.w3.org/2000/svg" '
     'xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 100 100">'
     '<defs><rect id="r" width="20" height="10" fill="red"/></defs>'
     '<use xlink:href="#r"/></svg>', {}),
    ("use_href_xy",
     '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
     '<defs><rect id="r" width="20" height="10"/></defs>'
     '<use href="#r" x="5" y="7"/></svg>', {}),
    ("use_percent",
     '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
     '<defs><rect id="r" width="20" height="10"/></defs>'
     '<use href="#r" x="10%" y="20%"/></svg>', {}),
    ("use_missing",
     '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
     '<use href="#nope"/><rect width="10" height="10"/></svg>', {}),
    ("use_group",
     '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
     '<defs><g id="gg"><rect width="20" height="10"/><circle cx="50" cy="50" r="5"/></g></defs>'
     '<use href="#gg" x="10"/></svg>', {}),
    ("stroke_defaults",
     '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
     '<path d="M0 0 L50 0" stroke="red" stroke-width="4"/>'
     '<path d="M0 20 L50 20 Z" stroke="blue" stroke-width="6"/></svg>', {}),
    ("stroke_spline_defaults",
     '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
     '<path d="M0 0 Q 25 30 50 0" stroke="red" stroke-width="4"/></svg>',
     {"stroke_mode": "spline"}),
    ("stroke_none_mode",
     '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
     '<path d="M0 0 L50 0" stroke="red" stroke-width="4"/></svg>',
     {"stroke_mode": "none"}),
    ("stroke_zero_width",
     '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
     '<path d="M0 0 L50 0" stroke="red" stroke-width="0"/></svg>', {}),
    ("visibility_collapse",
     '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
     '<rect width="10" height="10" visibility="collapse"/>'
     '<rect x="20" width="10" height="10"/></svg>', {}),
    ("group_opacity_invalid",
     '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
     '<g opacity="bogus"><rect width="10" height="10"/></g>'
     '<g opacity="0.5"><rect x="20" width="10" height="10"/></g></svg>', {}),
    ("display_on_shape",
     '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
     '<rect width="10" height="10" display="none"/>'
     '<rect x="20" width="10" height="10"/></svg>', {}),
    ("empty_group",
     '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
     '<g/><g id="named"/><rect width="10" height="10"/></svg>', {}),
    ("fill_rule_inherit",
     '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
     '<g fill-rule="evenodd">'
     '<path d="M0 0 H100 V100 H0 Z M25 25 H75 V75 H25 Z"/></g></svg>', {}),
    ("fill_rule_contour",
     '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
     '<path fill-rule="evenodd" d="M0 0 H100 V100 H0 Z M25 25 H75 V75 H25 Z"/></svg>',
     {"hole_mode": "contour"}),
    ("fill_opacity_zero",
     '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
     '<rect width="10" height="10" fill-opacity="0"/>'
     '<rect x="20" width="10" height="10" opacity="0"/></svg>', {}),
    ("skew_transform",
     '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
     '<g transform="skewX(10) translate(5)"><rect width="20" height="10"/></g>'
     '<rect transform="skewY(-15)" x="40" width="20" height="10"/></svg>', {}),
    ("miter_limit_style",
     '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
     '<path d="M0 0 L50 0 L50 50" fill="none" stroke="red" stroke-width="10" '
     'stroke-linejoin="miter" stroke-miterlimit="1.5"/>'
     '<path d="M0 60 L50 60 L50 90" fill="none" stroke="blue" stroke-width="10" '
     'stroke-linejoin="miter" stroke-miterlimit="bogus"/></svg>', {}),
    ("orphan_holes_contour",
     '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
     '<path fill="red" fill-rule="evenodd" '
     'd="M 0 0 H 100 V 100 H 0 Z M 90 90 H -10 V -10 H 90 Z"/></svg>',
     {"hole_mode": "contour"}),
    ("nested_contour_reordered",
     '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
     '<path fill="red" fill-rule="evenodd" '
     'd="M 80 80 H 120 V 120 H 80 Z M 20 20 H 180 V 180 H 20 Z '
     'M 50 50 H 150 V 150 H 50 Z"/></svg>',
     {"hole_mode": "contour"}),
    ("tiny_hole_contour",
     '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
     '<path fill="red" fill-rule="evenodd" '
     'd="M0 0 H100 V100 H0 Z M50 50 H50.5 V50.5 H50 Z"/></svg>',
     {"hole_mode": "contour"}),
    ("two_segment_contour",
     '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
     '<path fill="red" d="M0 0 L10 0 Z"/></svg>', {}),
    ("overflow_contour",
     '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 300 300">'
     '<path fill="#000000" fill-rule="evenodd" '
     'd="M 20 20 H 180 V 180 H 20 Z M 100 100 H 260 V 260 H 100 Z"/></svg>',
     {"hole_mode": "contour"}),
    ("sharp_miter_default_limit",
     '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
     '<path d="M0 0 L10 0 L0.97 -4.29" fill="none" stroke="red" '
     'stroke-width="8"/></svg>', {}),
    ("degenerate_first_subpath_stroke",
     '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
     '<path d="M0 0 L0 0 M10 10 L50 10" fill="none" stroke="blue" '
     'stroke-width="4"/></svg>', {}),
    ("sharp_miter_explicit_limit",
     '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
     '<path d="M0 0 L10 0 L0.97 -4.29" fill="none" stroke="red" '
     'stroke-width="8" stroke-miterlimit="1.5"/></svg>', {}),
    ("sharp_miter_bogus_limit",
     '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
     '<path d="M0 0 L10 0 L0.97 -4.29" fill="none" stroke="red" '
     'stroke-width="8" stroke-miterlimit="bogus"/></svg>', {}),
]


def capture():
    arcs = []
    for d in ARCS:
        seam.reset_warnings()
        arcs.append({"d": d,
                     "subpaths": seam.subpaths_to_json(m._parse_svg_path_d(d)),
                     "warnings": m.get_warnings()})

    primitives = []
    for tag, attrib in PRIMITIVES:
        seam.reset_warnings()
        primitives.append({
            "tag": tag, "attrib": attrib, "svg_w": 200.0, "svg_h": 200.0,
            "subpaths": seam.subpaths_to_json(
                m._shape_element_to_subpaths(tag, attrib, 200.0, 200.0)),
            "warnings": m.get_warnings()})

    colors = []
    for value in HSL_INPUTS:
        seam.reset_warnings()
        result = m._parse_color(value)
        colors.append({"input": value,
                       "result": list(result) if result is not None else None,
                       "warnings": m.get_warnings()})

    walks = []
    for name, svg_text, options in WALK_SVGS:
        seam.reset_warnings()
        root = ET.fromstring(svg_text)
        viewport = m._Viewport(m._viewbox(root), root.get("preserveAspectRatio"),
                               100.0, 100.0, options.get("fit_mode", "none"),
                               options.get("flip_y", True))
        progress = m._Progress("extra", m._count_shape_elements(root))
        conv = m._Conversion(root, viewport,
                             options.get("hole_mode", "subtract"),
                             options.get("stroke_mode", "outline"), progress)
        descriptor = m._layer_descriptor(name + ".svg")
        root_style = m._get_computed_style(root, {}, conv.css_rules)
        m._walk_element(conv, root, descriptor, m.IDENTITY_MATRIX, root_style)
        walks.append({"name": name, "svg": svg_text, "options": options,
                      "descriptor": seam.jsonable(descriptor),
                      "warnings": m.get_warnings()})

    closest = []
    straight = [m.CubicSeg.from_line((0.0, 0.0), (10.0, 0.0))]
    tiny = [m.CubicSeg.from_line((0.0, 0.0), (0.5, 0.0))]
    degenerate = [m.CubicSeg.from_line((5.0, 5.0), (5.0, 5.0))]
    curved = [m.CubicSeg((0.0, 0.0), (0.0, 10.0), (10.0, 10.0), (10.0, 0.0))]
    for label, contour, point in [
        ("straight_mid", straight, (3.0, 4.0)),
        ("straight_before", straight, (-5.0, 1.0)),
        ("straight_after", straight, (15.0, 1.0)),
        ("tiny_project", tiny, (0.25, 1.0)),
        ("degenerate", degenerate, (5.0, 8.0)),
        ("curved_top", curved, (5.0, 7.5)),
        ("curved_side", curved, (9.0, 5.0)),
    ]:
        found = m._closest_on_contour(contour, point)
        closest.append({"name": label,
                        "contour": seam.segments_to_json(contour),
                        "point": list(point),
                        "result": [found[0], found[1], found[2]]})

    bridges = []
    outer = [(0.0, 0.0), (100.0, 0.0), (100.0, 100.0), (0.0, 100.0)]
    hole = [(45.0, 40.0), (55.0, 40.0), (55.0, 50.0), (45.0, 50.0)]
    blocker = [(40.0, 10.0), (60.0, 10.0), (60.0, 20.0), (40.0, 20.0)]
    far_hole = [(80.0, 80.0), (90.0, 80.0), (90.0, 90.0), (80.0, 90.0)]
    ring = [(30.0, 30.0), (70.0, 30.0), (70.0, 70.0), (30.0, 70.0)]
    for label, out_pts, hole_pts, obstacles in [
        ("plain", outer, hole, [outer, hole]),
        ("blocked", outer, hole, [outer, hole, blocker]),
        ("far_corner", outer, far_hole, [outer, far_hole]),
        ("enclosed_hole", outer, hole, [outer, hole, ring]),
        ("asymmetric", [(0.0, 0.0), (200.0, 0.0), (200.0, 50.0), (0.0, 50.0)],
         [(10.0, 10.0), (20.0, 10.0), (20.0, 20.0), (10.0, 20.0)], None),
    ]:
        if obstacles is None:
            obstacles = [out_pts, hole_pts]
        pair = m._choose_bridge(out_pts, hole_pts, obstacles)
        bridges.append({"name": label, "outer": out_pts, "hole": hole_pts,
                        "obstacles": obstacles, "result": list(pair)})

    miters = []
    for label, n1, n2, half_w, join, limit in [
        ("right_angle", (0.0, 1.0), (1.0, 0.0), 4.0, "miter", 4.0),
        ("sharp_clamped", (0.0, 1.0), (0.99, 0.14), 4.0, "miter", 2.0),
        ("straight", (0.0, 1.0), (0.0, 1.0), 4.0, "miter", 4.0),
        ("opposite", (0.0, 1.0), (0.0, -1.0), 4.0, "miter", 4.0),
        ("bevel", (0.0, 1.0), (1.0, 0.0), 4.0, "bevel", 4.0),
        ("round", (0.0, 1.0), (1.0, 0.0), 4.0, "round", 4.0),
    ]:
        miters.append({"name": label, "n1": list(n1), "n2": list(n2),
                       "half_w": half_w, "linejoin": join, "miter_limit": limit,
                       "result": list(m._miter_offset(n1, n2, half_w, join, limit))})

    dump("extra_golden.json", {"arcs": arcs, "primitives": primitives,
                               "colors": colors, "walks": walks,
                               "closest": closest, "bridges": bridges,
                               "miters": miters})


if __name__ == "__main__":
    capture()
