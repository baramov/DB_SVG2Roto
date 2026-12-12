"""Test seam: import the converter without Nuke.

The converter imports nuke at module level but never calls it during import,
so a stub module satisfies the import while the real pure code (path parser,
colours, styles, transforms, geometry, curve-script rewrite) runs unchanged.

The stub fails loudly on adapter calls: node creation, knobs, dialogs and
progress belong to the Nuke fixture harness (tests/run_tests.py), not here.

Import this module BEFORE anything that imports db_svg2roto:

    import seam
    m = seam.converter

Run the suite from the repository root:

    python3 -B -m unittest discover -s tests/unit -v
"""

import json
import os
import re
import sys
import types

# Repo convention: never leave __pycache__ next to the converter.
sys.dont_write_bytecode = True

UNIT_DIR = os.path.dirname(os.path.abspath(__file__))
TESTS_DIR = os.path.dirname(UNIT_DIR)
ROOT_DIR = os.path.dirname(TESTS_DIR)
MODULE_DIR = os.path.join(ROOT_DIR, "DB_SVG2Roto")
DATA_DIR = os.path.join(UNIT_DIR, "data")
SVG_DIR = os.path.join(TESTS_DIR, "svg")

_NUMBER = re.compile(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?")


def _adapter_guard(name):
    def guard(*args, **kwargs):
        raise AssertionError(
            "unit test reached the nuke adapter (nuke.%s); "
            "that behaviour is covered by tests/run_tests.py" % name)
    return guard


def install():
    """Put a stub nuke in sys.modules, unless a real one is already there."""
    existing = sys.modules.get("nuke")
    if existing is not None:
        return existing
    stub = types.ModuleType("nuke")
    stub.__is_stub__ = True
    stub.warning = lambda message: None
    for name in ("createNode", "selectedNodes", "allNodes", "delete", "root",
                 "getFilename", "message", "formats", "addFormat", "menu",
                 "ProgressTask", "Undo", "executeInMainThreadWithResult"):
        setattr(stub, name, _adapter_guard(name))
    rotopaint = types.ModuleType("nuke.rotopaint")
    stub.rotopaint = rotopaint
    sys.modules["nuke"] = stub
    sys.modules["nuke.rotopaint"] = rotopaint
    return stub


install()
if MODULE_DIR not in sys.path:
    sys.path.insert(0, MODULE_DIR)

import db_svg2roto as converter  # noqa: E402  (must follow the stub install)


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def reset_warnings():
    converter._reset_warnings()


def load_golden(name):
    with open(os.path.join(DATA_DIR, name), encoding="utf-8") as handle:
        return json.load(handle)


def segments_to_json(segments):
    return [[list(s.start), list(s.control1), list(s.control2), list(s.end)]
            for s in segments]


def segments_from_json(data):
    return [converter.CubicSeg(tuple(a), tuple(b), tuple(c), tuple(d))
            for a, b, c, d in data]


def subpaths_to_json(subpaths):
    return [[segments_to_json(segments), closed] for segments, closed in subpaths]


def subpaths_from_json(data):
    return [(segments_from_json(segments), closed) for segments, closed in data]


def fixture_root(name):
    import xml.etree.ElementTree as ET
    return ET.parse(os.path.join(SVG_DIR, name + ".svg")).getroot()


def fixture_names():
    return sorted(os.path.splitext(name)[0]
                  for name in os.listdir(SVG_DIR) if name.endswith(".svg"))


def viewbox_size(root):
    """Mirror the converter's viewBox/width/height resolution for inputs."""
    vb_str = root.get("viewBox") or root.get("viewbox")
    if vb_str:
        nums = [float(x) for x in _NUMBER.findall(vb_str)]
        return nums[2], nums[3]
    width = converter._parse_length(root.get("width"), 1920.0, 1920.0)
    height = converter._parse_length(root.get("height"), 1080.0, 1080.0)
    return width, height


def local_tag(elem):
    return elem.tag.split("}")[-1]


def identity(x, y):
    return (float(x), float(y))


def jsonable(value):
    """Tuples to lists, recursively, so descriptor trees compare to JSON."""
    if isinstance(value, dict):
        return {key: jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonable(item) for item in value]
    return value


def flip_y(x, y):
    return (float(x), 200.0 - float(y))


def assert_matches(test, got, want, tol=1e-9, path="$"):
    """Recursive comparison: numbers within tol, everything else exact.

    Goldens pin deterministic mathematics; the tolerance only absorbs
    last-ulp noise, never a real behaviour change.
    """
    if isinstance(want, dict):
        test.assertIsInstance(got, dict, path)
        test.assertEqual(sorted(got), sorted(want), path)
        for key in want:
            assert_matches(test, got[key], want[key], tol, "%s.%s" % (path, key))
    elif isinstance(want, (list, tuple)):
        test.assertIsInstance(got, (list, tuple), path)
        test.assertEqual(len(got), len(want), "%s: length" % path)
        for index, (g, w) in enumerate(zip(got, want)):
            assert_matches(test, g, w, tol, "%s[%d]" % (path, index))
    elif isinstance(want, bool) or want is None or isinstance(want, str):
        test.assertEqual(got, want, path)
    elif isinstance(want, (int, float)):
        test.assertIsInstance(got, (int, float), path)
        test.assertTrue(abs(got - want) <= tol,
                        "%s: expected %r, got %r (tol %g)" % (path, want, got, tol))
    else:
        test.assertEqual(got, want, path)
