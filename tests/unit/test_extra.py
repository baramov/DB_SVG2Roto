"""Extended corpus replays: arc flags, primitive defaults, the hue circle,
synthetic walk documents and geometry helper probes.

Colours compare EXACTLY (tol=0): the hue sweep pins boundary values down to
the last ulp, which is what kills the piecewise-boundary mutants.
"""

import unittest
import xml.etree.ElementTree as ET

import seam

m = seam.converter
GOLDEN = seam.load_golden("extra_golden.json")


class TestArcsExtra(unittest.TestCase):
    def test_golden(self):
        for case in GOLDEN["arcs"]:
            with self.subTest(case["d"]):
                seam.reset_warnings()
                subpaths = m._parse_svg_path_d(case["d"])
                seam.assert_matches(self, seam.subpaths_to_json(subpaths),
                                    case["subpaths"])
                self.assertEqual(m.get_warnings(), case["warnings"])


class TestPrimitivesExtra(unittest.TestCase):
    def test_golden(self):
        for case in GOLDEN["primitives"]:
            with self.subTest(case["tag"], attrib=case["attrib"]):
                seam.reset_warnings()
                subpaths = m._shape_element_to_subpaths(
                    case["tag"], case["attrib"], case["svg_w"], case["svg_h"])
                seam.assert_matches(self, seam.subpaths_to_json(subpaths),
                                    case["subpaths"])
                self.assertEqual(m.get_warnings(), case["warnings"])


class TestHslExact(unittest.TestCase):
    def test_golden_exact(self):
        for case in GOLDEN["colors"]:
            with self.subTest(case["input"]):
                seam.reset_warnings()
                result = m._parse_color(case["input"])
                got = list(result) if result is not None else None
                seam.assert_matches(self, got, case["result"], tol=0.0)
                self.assertEqual(m.get_warnings(), case["warnings"])


class TestWalksExtra(unittest.TestCase):
    def test_golden(self):
        for case in GOLDEN["walks"]:
            with self.subTest(case["name"]):
                seam.reset_warnings()
                root = ET.fromstring(case["svg"])
                descriptor = seam.build_walk(root, case["options"],
                                             case["name"] + ".svg")
                seam.assert_matches(self, seam.jsonable(descriptor),
                                    case["descriptor"])
                self.assertEqual(m.get_warnings(), case["warnings"])


class TestClosestExtra(unittest.TestCase):
    def test_golden(self):
        for case in GOLDEN["closest"]:
            with self.subTest(case["name"]):
                contour = seam.segments_from_json(case["contour"])
                found = m._closest_on_contour(contour, tuple(case["point"]))
                seam.assert_matches(self, [found[0], found[1], found[2]],
                                    case["result"], tol=0.0)


class TestBridgesExtra(unittest.TestCase):
    def test_golden(self):
        for case in GOLDEN["bridges"]:
            with self.subTest(case["name"]):
                outer = [tuple(p) for p in case["outer"]]
                hole = [tuple(p) for p in case["hole"]]
                obstacles = [[tuple(p) for p in poly] for poly in case["obstacles"]]
                pair = m._choose_bridge(outer, hole, obstacles)
                self.assertEqual(list(pair), case["result"])


class TestMitersExtra(unittest.TestCase):
    def test_golden(self):
        for case in GOLDEN["miters"]:
            with self.subTest(case["name"]):
                got = m._miter_offset(tuple(case["n1"]), tuple(case["n2"]),
                                      case["half_w"], case["linejoin"],
                                      case["miter_limit"])
                seam.assert_matches(self, list(got), case["result"], tol=0.0)


if __name__ == "__main__":
    unittest.main()
