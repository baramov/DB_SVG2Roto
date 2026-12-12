"""Fixture checks for DB SVG2Roto. Executed inside Nuke.

    nuke -t -q tests/nuke_checks.py --case=<fixture>
    nuke -t -q tests/nuke_checks.py --case=<fixture> --dump

Prints a PASS/FAIL report for one fixture and exits with:

    0 - all checks passed
    1 - one or more checks failed
    2 - setup problem (no such case, converter raised, etc.)

Every file in tests/svg must have a matching entry in CASES.
"""

import inspect
import os
import re
import sys
import traceback

# Keep the repository free of __pycache__ folders: importing the converter
# below would otherwise leave one next to it.
sys.dont_write_bytecode = True

import nuke
import nuke.rotopaint as rp


def _tests_dir():
    try:
        return os.path.dirname(os.path.abspath(__file__))
    except NameError:
        return os.path.dirname(os.path.abspath(sys.argv[0]))


TESTS_DIR = _tests_dir()
ROOT_DIR = os.path.dirname(TESTS_DIR)
SVG_DIR = os.path.join(TESTS_DIR, "svg")
MODULE_DIR = os.path.join(ROOT_DIR, "DB_SVG2Roto")

if MODULE_DIR not in sys.path:
    sys.path.insert(0, MODULE_DIR)

import db_svg2roto


POINT_TOLERANCE = 0.05
ALPHA_TOLERANCE = 0.02


# ---------------------------------------------------------------------------
# Node tree helpers
# ---------------------------------------------------------------------------

def iter_shapes(layer, out=None):
    """Collect shapes from a curves layer tree in depth-first order."""
    if out is None:
        out = []
    for index in range(len(layer)):
        element = layer[index]
        if type(element).__name__ == "Layer":
            iter_shapes(element, out)
        else:
            out.append(element)
    return out


def shape_points(shape):
    points = []
    for index in range(len(shape)):
        center = shape[index].center.getPosition(0)
        points.append((center[0], center[1]))
    return points


def shape_tangents(shape):
    tangents = []
    for index in range(len(shape)):
        control_point = shape[index]
        left = control_point.leftTangent.getPosition(0)
        right = control_point.rightTangent.getPosition(0)
        tangents.append(((left[0], left[1]), (right[0], right[1])))
    return tangents


def attribute(shape, name, default=0.0):
    try:
        return shape.getAttributes().getValue(0, name)
    except Exception:
        return default


def ensure_format(width, height):
    for existing in nuke.formats():
        if (existing.width() == width and existing.height() == height
                and abs(existing.pixelAspect() - 1.0) < 1e-4):
            return existing
    return nuke.addFormat("%d %d 1.0 svgtest_%dx%d" % (width, height, width, height))


def reset_scene(width, height):
    for node in nuke.allNodes():
        nuke.delete(node)
    nuke.root()["format"].setValue(ensure_format(width, height))


def convert(svg_path, options):
    """Call the converter, failing loudly when an option is not supported."""
    parameters = inspect.signature(db_svg2roto.svg_to_nuke_roto).parameters
    missing = [name for name in options if name not in parameters]
    if missing:
        raise RuntimeError(
            "converter does not accept option(s): %s" % ", ".join(sorted(missing)))
    return db_svg2roto.svg_to_nuke_roto(svg_path=svg_path, **options)


def find_converted_node():
    nodes = [n for n in nuke.allNodes() if n.Class() in ("Roto", "RotoPaint")]
    if not nodes:
        raise RuntimeError("converter did not create a Roto or RotoPaint node")
    if len(nodes) > 1:
        raise RuntimeError("converter created %d roto nodes" % len(nodes))
    return nodes[0]


# ---------------------------------------------------------------------------
# Fixtures
#
# Points are listed in the order they are appended to each shape, in Nuke
# coordinates (Y up, origin at the bottom left of the SVG viewBox). Samples are
# integer pixel centres probed through Node.sample().
# ---------------------------------------------------------------------------

CASES = {
    "basic_shapes": {
        "format": (200, 200),
        "shape_count": 2,
        "shapes": [
            {"name": "Path_1", "points": [(20, 180), (180, 180), (180, 140), (20, 140)],
             "zero_tangents": True},
            {"name": "Path_2", "points": [(100, 80), (130, 50), (100, 20), (70, 50)]},
        ],
        "samples": [(100, 160, 1.0), (100, 40, 1.0), (30, 30, 0.0), (100, 100, 0.0)],
    },

    "hole_evenodd": {
        "format": (200, 200),
        "shape_count": 2,
        "samples": [(30, 30, 1.0), (100, 100, 0.0)],
    },

    "hole_nonzero": {
        "format": (200, 200),
        "shape_count": 2,
        "samples": [(30, 30, 1.0), (100, 100, 1.0)],
    },

    "hole_nested3": {
        "format": (200, 200),
        "shape_count": 3,
        "samples": [(30, 30, 1.0), (65, 65, 0.0), (100, 100, 1.0)],
    },

    # A partly overlapping second contour: its first vertex sits inside the
    # first contour, so it is classified as a hole, but it sticks out far
    # enough that "minus" would go negative outside. Only a warning is
    # expected, the samples below avoid the broken region.
    "hole_overflow": {
        "format": (300, 300),
        "shape_count": 2,
        "warnings": ["a hole is not fully inside its outline"],
    },

    # Presentation attributes lose to rules from a <style> block, and within
    # the block a class beats a tag while an id beats a class.
    "css_cascade": {
        "format": (200, 200),
        "shape_count": 3,
        "shapes": [
            {"name": "bytag", "attributes": {"r": 0.0, "g": 1.0, "b": 0.0}},
            {"name": "byclass", "attributes": {"r": 1.0, "g": 0.0, "b": 0.0}},
            {"name": "byid", "attributes": {"r": 0.0, "g": 0.0, "b": 1.0}},
        ],
    },

    # navy, the grey spelling, rgb() with percentages and hsl().
    "colors": {
        "format": (200, 200),
        "shape_count": 4,
        "shapes": [
            {"name": "Path_1", "attributes": {"r": 0.0, "g": 0.0, "b": 0.502}},
            {"name": "Path_2", "attributes": {"r": 0.502, "g": 0.502, "b": 0.502}},
            {"name": "Path_3", "attributes": {"r": 1.0, "g": 0.0, "b": 0.0}},
            {"name": "Path_4", "attributes": {"r": 0.0, "g": 1.0, "b": 0.0}},
        ],
    },

    # display:none removes the subtree, visibility:hidden only the element and
    # a child may switch visibility back on.
    "display_visibility": {
        "format": (200, 200),
        "shape_count": 2,
        "samples": [(75, 170, 0.0), (125, 170, 1.0), (170, 170, 1.0)],
    },

    # preserveAspectRatio="xMinYMin meet" puts the viewBox against the top
    # left of the format instead of centring it.
    "aspect_align": {
        "format": (200, 200),
        "options": {"fit_mode": "contain"},
        "shape_count": 1,
        "shapes": [{
            "name": "Path_1",
            "points": [(0, 200), (200, 200), (200, 190), (0, 190)],
            "zero_tangents": True,
        }],
        "samples": [(100, 195, 1.0), (100, 100, 0.0)],
    },

    "rotopaint_node": {
        "format": (200, 200),
        "options": {"node_class": "RotoPaint"},
        "node_class": "RotoPaint",
        "shape_count": 1,
        "samples": [(100, 100, 1.0)],
    },

    # C and S. The S control point is the reflection of the previous one.
    # The straight closing edge has no handles, hence the zero tangents.
    "curve_cubic": {
        "format": (200, 200),
        "shape_count": 1,
        "shapes": [{
            "name": "Path_1",
            "points": [(10, 190), (150, 150), (100, 10)],
            "tangents": [
                ((0, 0), (40, 10)),
                ((-50, -50), (50, 50)),
                ((90, 40), (0, 0)),
            ],
        }],
    },

    # Q: control (100, 120) in SVG space becomes (70, 56.67) in Nuke space.
    "curve_quad": {
        "format": (200, 200),
        "shape_count": 1,
        "shapes": [{
            "name": "Path_1",
            "points": [(10, 10), (190, 10)],
            "tangents": [
                ((0, 0), (60, 46.67)),
                ((-60, 46.67), (0, 0)),
            ],
        }],
    },

    # Q followed by T: control (130, 100) in SVG space.
    "curve_smooth_quad": {
        "format": (200, 200),
        "shape_count": 1,
        "shapes": [{
            "name": "Path_1",
            "points": [(10, 140), (90, 140), (170, 140)],
            "tangents": [
                ((0, 0), (26.67, 26.67)),
                ((-26.67, 26.67), (26.67, -26.67)),
                ((-26.67, -26.67), (0, 0)),
            ],
        }],
    },

    # A 180 degree arc that requires the radii to be scaled up, plus a full
    # circle built from two relative arcs.
    "arcs": {
        "format": (200, 200),
        "shape_count": 2,
        "shapes": [
            {"name": "Path_1", "points": [(20, 100), (100, 140), (180, 100)]},
            {"name": "Path_2", "points": [(20, 160), (50, 190), (80, 160), (50, 130)]},
        ],
        "samples": [(100, 120, 1.0), (100, 80, 0.0), (50, 180, 1.0), (10, 160, 0.0)],
    },

    "arcflags_min": {
        "format": (200, 200),
        "shape_count": 1,
        "samples": [(100, 120, 1.0), (100, 80, 0.0)],
    },

    "malformed_trailing": {
        "format": (200, 200),
        "shape_count": 1,
        "samples": [(100, 150, 1.0), (30, 30, 0.0)],
    },

    "transform_use_css": {
        "format": (200, 200),
        "shape_count": 2,
        "shapes": [
            {"name": "r",
             "points": [(57.32, 122.68), (126.60, 82.68), (106.60, 48.04), (37.32, 88.04)],
             "zero_tangents": True,
             "attributes": {"r": 1.0, "g": 0.0, "b": 0.0}},
            {"name": "r_Stroke_1", "attributes": {"r": 0.0, "g": 0.0, "b": 1.0}},
        ],
        "samples": [(82, 85, 1.0), (10, 10, 0.0)],
    },

    "wide_viewbox": {
        "format": (400, 100),
        "shape_count": 2,
        "shapes": [
            {"name": "Path_1", "points": [(0, 100), (400, 100), (400, 80), (0, 80)],
             "zero_tangents": True},
            {"name": "Path_2", "points": [(0, 20), (400, 20), (400, 0), (0, 0)],
             "zero_tangents": True},
        ],
        "samples": [(100, 90, 1.0), (100, 10, 1.0), (100, 50, 0.0)],
    },

    "viewport_mismatch": {
        "format": (400, 100),
        "shape_count": 2,
        "shapes": [
            {"name": "Path_1", "points": [(0, 100), (400, 100), (400, 80), (0, 80)],
             "zero_tangents": True},
            {"name": "Path_2", "points": [(0, 20), (400, 20), (400, 0), (0, 0)],
             "zero_tangents": True},
        ],
        "samples": [(100, 90, 1.0), (100, 10, 1.0), (100, 50, 0.0)],
    },

    # Same drawing as "backdrop" but with holes walked into the contour, so
    # the hole reveals the white square below it instead of cutting it away.
    "backdrop_contour": {
        "format": (200, 200),
        "output": "rgba",
        "options": {"hole_mode": "contour"},
        "shape_count": 2,
        "colors": [
            (30, 30, (1.0, 0.8, 0.0)),
            (100, 100, (1.0, 1.0, 1.0)),
        ],
        "samples": [(30, 30, 1.0), (100, 100, 1.0), (5, 5, 1.0)],
    },

    # Later elements have to paint over earlier ones.
    "zorder": {
        "format": (200, 200),
        "output": "rgba",
        "shape_count": 3,
        "colors": [
            (30, 30, (0.0, 0.0, 0.0)),
            (70, 70, (1.0, 1.0, 1.0)),
            (100, 100, (1.0, 0.0, 0.0)),
        ],
    },

    # Holes subtract from what is already composited, so a hole in the yellow
    # square also removes the white backdrop below it. That is the documented
    # trade-off of using the blending mode instead of a bored contour.
    "backdrop": {
        "format": (200, 200),
        "output": "rgba",
        "shape_count": 3,
        "colors": [
            (30, 30, (1.0, 0.8, 0.0)),
            (100, 100, (0.0, 0.0, 0.0)),
        ],
        "samples": [(30, 30, 1.0), (100, 100, 0.0), (5, 5, 1.0)],
    },

    # Everything the converter cannot express should survive as geometry and
    # report a warning instead of failing: gradients, clipping, text, dashes
    # and a <use> that points at a group inside <defs>.
    "stress": {
        "format": (200, 200),
        "shape_count": 5,
        "warnings": [
            "paint servers such as gradients",
            "clipping and masking are not supported",
            "text is not converted",
            "dashed strokes are not supported",
        ],
        "samples": [
            (40, 70, 1.0), (150, 160, 1.0), (150, 80, 1.0),
            (120, 40, 1.0), (150, 40, 1.0), (100, 100, 0.0),
        ],
    },

    # The same kind of stroke kept as an open spline with a width, which is far
    # lighter than an outline: two points instead of a polygon.
    "stroke_spline": {
        "format": (200, 200),
        "options": {"stroke_mode": "spline"},
        "shape_count": 1,
        "shapes": [{
            "name": "Path_1_Stroke_1",
            "points": [(20, 100), (180, 100)],
            "zero_tangents": True,
        }],
        "samples": [(100, 100, 1.0), (100, 96, 1.0), (100, 104, 0.0)],
    },

    # A closed stroke has to become a ring: outer loop minus inner loop.
    "stroke_ring": {
        "format": (200, 200),
        "shape_count": 1,
        "samples": [(100, 160, 1.0), (100, 162, 1.0), (100, 100, 0.0), (100, 172, 0.0)],
    },

    "strokes": {
        "format": (200, 200),
        "shape_count": 3,
        "shapes": [
            {"name": "Path_1_Stroke_1", "max_points": 4},
            {"name": "Path_2_Stroke_1"},
            {"name": "Path_3_Stroke_1"},
        ],
        "samples": [
            (100, 100, 1.0), (100, 110, 0.0), (15, 100, 0.0), (25, 100, 1.0),
            (100, 160, 1.0), (47, 160, 1.0), (43, 160, 0.0),
            (75, 50, 1.0), (60, 90, 0.0),
        ],
    },
}


# ---------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------

def check_shapes(shapes, expectations, problems):
    by_name = {}
    for shape in shapes:
        by_name.setdefault(shape.name, []).append(shape)

    for index, expected in enumerate(expectations):
        if "name" in expected:
            matches = by_name.get(expected["name"])
            if not matches:
                problems.append("shape %r: missing" % expected["name"])
                continue
            shape = matches[0]
        else:
            if index >= len(shapes):
                problems.append("shape[%d]: missing (only %d shapes)"
                                % (index, len(shapes)))
                continue
            shape = shapes[index]

        label = expected.get("name", "shape[%d]" % index)
        points = shape_points(shape)
        tangents = shape_tangents(shape)

        if "points" in expected:
            wanted = expected["points"]
            if len(points) != len(wanted):
                problems.append("%s: expected %d points, got %d"
                                % (label, len(wanted), len(points)))
            else:
                for point_index, (got, want) in enumerate(zip(points, wanted)):
                    if not _close(got, want, POINT_TOLERANCE):
                        problems.append("%s point[%d]: expected %s, got %s"
                                        % (label, point_index, _fmt(want), _fmt(got)))

        if "tangents" in expected:
            wanted = expected["tangents"]
            if len(tangents) != len(wanted):
                problems.append("%s: expected %d tangents, got %d"
                                % (label, len(wanted), len(tangents)))
            else:
                for point_index, (got, want) in enumerate(zip(tangents, wanted)):
                    if not (_close(got[0], want[0], POINT_TOLERANCE)
                            and _close(got[1], want[1], POINT_TOLERANCE)):
                        problems.append(
                            "%s tangent[%d]: expected left=%s right=%s, "
                            "got left=%s right=%s"
                            % (label, point_index, _fmt(want[0]), _fmt(want[1]),
                               _fmt(got[0]), _fmt(got[1])))

        if expected.get("zero_tangents"):
            for point_index, (left, right) in enumerate(tangents):
                if not (_close(left, (0, 0), POINT_TOLERANCE)
                        and _close(right, (0, 0), POINT_TOLERANCE)):
                    problems.append(
                        "%s tangent[%d]: expected zero tangents, got left=%s right=%s"
                        % (label, point_index, _fmt(left), _fmt(right)))

        if "max_points" in expected and len(points) > expected["max_points"]:
            problems.append("%s: expected at most %d points, got %d"
                            % (label, expected["max_points"], len(points)))

        for name, want in expected.get("attributes", {}).items():
            got = attribute(shape, name)
            if abs(got - want) > 0.02:
                problems.append("%s attribute %s: expected %.3f, got %.3f"
                                % (label, name, want, got))


def _close(got, want, tolerance):
    return abs(got[0] - want[0]) <= tolerance and abs(got[1] - want[1]) <= tolerance


def _fmt(point):
    return "(%.2f, %.2f)" % (point[0], point[1])


def check_rewrite_curves(problems):
    """Exercise the serialisation rewrite on a real script.

    This is string surgery over Nuke's own save format, and getting it wrong
    used to unbalance the braces and crash Nuke on the reload, so the text is
    checked directly instead of only through the rendered result.
    """
    node = nuke.createNode("Roto")
    try:
        knob = node["curves"]
        layer = rp.Layer(knob)
        layer.name = "L"
        knob.rootLayer.append(layer)
        shape = rp.Shape(knob)
        shape.name = "S"
        for centre in [(10, 20), (30, 40)]:
            point = rp.ShapeControlPoint()
            point.center.setPosition(centre)
            point.leftTangent.setPosition((0.0, 0.0))
            point.rightTangent.setPosition((0.0, 0.0))
            shape.append(point)
        attributes = shape.getAttributes()
        attributes.set("opc", 1.0)
        attributes.set("osw", 10.0)
        layer.append(shape)
        knob.changed()
        script = knob.toScript(False)
        closed = db_svg2roto._rewrite_curves(script)
        opened = db_svg2roto._rewrite_curves(script, {"S": 8.0})
    finally:
        nuke.delete(node)

    if closed.count("{") != closed.count("}"):
        problems.append("rewrite: the closed shape left unbalanced braces")
    if closed.count("{cc") != 1:
        problems.append("rewrite: the closed shape kept %d curves instead of one"
                        % closed.count("{cc"))
    if "idem" not in closed:
        problems.append("rewrite: the empty feather curve was not replaced")
    if "{px x41880000" not in closed:
        problems.append("rewrite: the closed point head is wrong")
    if "{{{cc" in closed:
        problems.append("rewrite: the group brace got doubled")

    if opened.count("{") != opened.count("}"):
        problems.append("rewrite: the open shape left unbalanced braces")
    if "1049088" not in opened:
        problems.append("rewrite: the open flag is missing from the group header")
    if "1056768" not in opened:
        problems.append("rewrite: the open flag is missing from the curve flags")
    if "{px 1" not in opened:
        problems.append("rewrite: the open point head is wrong")
    if opened.count("{{a osw {{1 1}} osf {{1 0}}}") != 2:
        problems.append("rewrite: expected a width block on each centre point")
    if "osbe 0 osee 0" not in opened:
        problems.append("rewrite: the open spline end types are missing")
    if "osw 4" not in opened:
        problems.append("rewrite: the shape width should be half the stroke width")


def check_feather(shapes, problems):
    """Feather must be switched off on every shape.

    A new control point leaves featherCenter at the origin, and that value is
    an absolute position rather than an offset, so an enabled feather throws
    its curve into the corner of the frame.
    """
    for shape in shapes:
        if abs(shape.getAttributes().getValue(0, "fo")) > 1e-3:
            problems.append("%s: feather is still enabled" % shape.name)
            break


def check_colors(node, entries, problems):
    for x, y, want in entries:
        got = [node.sample(channel, x + 0.5, y + 0.5) for channel in ("r", "g", "b")]
        if any(abs(value - target) > 0.02 for value, target in zip(got, want)):
            problems.append(
                "colour(%d, %d): expected (%.2f, %.2f, %.2f), got (%.2f, %.2f, %.2f)"
                % (x, y, want[0], want[1], want[2], got[0], got[1], got[2]))


def check_samples(node, samples, problems):
    for x, y, want in samples:
        try:
            got = node.sample("a", x + 0.5, y + 0.5)
        except Exception as error:
            problems.append("sample(%d, %d): raised %s" % (x, y, error))
            continue
        if abs(got - want) > ALPHA_TOLERANCE:
            problems.append("sample(%d, %d): expected alpha %.2f, got %.3f"
                            % (x, y, want, got))


def check_menu_commands(problems):
    """Verify that menu.py only registers commands that actually exist."""
    menu_path = os.path.join(MODULE_DIR, "menu.py")
    if not os.path.isfile(menu_path):
        return
    source = open(menu_path, encoding="utf-8").read()
    pattern = r"addCommand\(\s*['\"][^'\"]+['\"]\s*,\s*['\"]([^'\"]+)['\"]"
    for command in re.findall(pattern, source):
        match = re.match(r"^(\w+)\.(\w+)\(\)$", command.strip())
        if not match or match.group(1) != "db_svg2roto":
            continue
        function_name = match.group(2)
        if not callable(getattr(db_svg2roto, function_name, None)):
            problems.append("menu.py runs db_svg2roto.%s(), which does not exist"
                            % function_name)


def dump_tree(node):
    def walk(layer, depth):
        for index in range(len(layer)):
            element = layer[index]
            pad = "  " * depth
            if type(element).__name__ == "Layer":
                print("%s[LAYER] %s" % (pad, element.name))
                walk(element, depth + 1)
                continue
            points = shape_points(element)
            tangents = shape_tangents(element)
            print("%s[SHAPE] %s  points=%d open=%s bm=%.2f opc=%.2f rgb=(%.2f, %.2f, %.2f)"
                  % (pad, element.name, len(points),
                     element.getFlag(rp.FlagType.eOpenFlag),
                     attribute(element, "bm"), attribute(element, "opc", 1.0),
                     attribute(element, "r"), attribute(element, "g"), attribute(element, "b")))
            for point, tangent in zip(points, tangents):
                print("%s    %s  ltan=%s rtan=%s"
                      % (pad, _fmt(point), _fmt(tangent[0]), _fmt(tangent[1])))

    walk(node["curves"].rootLayer, 0)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main(argv):
    case_name = None
    dump = False
    for argument in argv:
        if argument.startswith("--case="):
            case_name = argument[len("--case="):]
        elif argument == "--dump":
            dump = True

    if not case_name:
        print("usage: nuke -t -q tests/nuke_checks.py --case=<fixture> [--dump]")
        return 2
    if case_name not in CASES:
        print("no checks defined for fixture %r" % case_name)
        return 2

    case = CASES[case_name]
    svg_path = os.path.join(SVG_DIR, case_name + ".svg")
    if not os.path.isfile(svg_path):
        print("fixture file not found: %s" % svg_path)
        return 2

    width, height = case["format"]
    reset_scene(width, height)

    try:
        options = dict(case.get("options", {}))
        options.setdefault("fit_mode", "none")
        convert(svg_path, options)
        node = find_converted_node()
    except Exception:
        print("setup failed:")
        traceback.print_exc()
        return 2

    if dump:
        dump_tree(node)

    if case.get("output"):
        node["output"].setValue(case["output"])
        node["curves"].changed()

    problems = []
    shapes = iter_shapes(node["curves"].rootLayer)

    if "node_class" in case and node.Class() != case["node_class"]:
        problems.append("node class: expected %s, got %s"
                        % (case["node_class"], node.Class()))
    if "shape_count" in case and len(shapes) != case["shape_count"]:
        problems.append("shape count: expected %d, got %d"
                        % (case["shape_count"], len(shapes)))
    if "shapes" in case:
        check_shapes(shapes, case["shapes"], problems)
    if "samples" in case:
        check_samples(node, case["samples"], problems)
    if "colors" in case:
        check_colors(node, case["colors"], problems)
    if "warnings" in case:
        recorded = db_svg2roto.get_warnings()
        for fragment in case["warnings"]:
            if not any(fragment in message for message in recorded):
                problems.append("expected a warning containing %r, got %r"
                                % (fragment, recorded))

    check_rewrite_curves(problems)
    check_feather(shapes, problems)
    check_menu_commands(problems)

    if problems:
        print("CASE %s: FAIL" % case_name)
        for problem in problems:
            print("  - %s" % problem)
        return 1

    print("CASE %s: PASS" % case_name)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
