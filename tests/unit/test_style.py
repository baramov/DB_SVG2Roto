"""Characterisation of lengths, the CSS cascade and paint resolution."""

import unittest
import xml.etree.ElementTree as ET

import seam

m = seam.converter
GOLDEN = seam.load_golden("style_golden.json")


class TestLengthsGolden(unittest.TestCase):
    def test_golden(self):
        for case in GOLDEN["lengths"]:
            with self.subTest(value=case["value"]):
                got = m._parse_length(case["value"], case["default"], case["ref"])
                seam.assert_matches(self, got, case["result"])


class TestCssRulesGolden(unittest.TestCase):
    def test_golden(self):
        root = ET.fromstring(CSS_SVG)
        seam.assert_matches(self, m._parse_css_styles(root), GOLDEN["css_rules"])


class TestCascadeGolden(unittest.TestCase):
    def test_golden(self):
        # Replay against the PINNED rules, so a cascade regression cannot be
        # masked by a simultaneous change in rule collection.
        rules = GOLDEN["css_rules"]
        for case in GOLDEN["cascade"]:
            with self.subTest(case["name"], parent=bool(case["parent"])):
                elem = ET.Element(case["tag"], case["attrib"])
                got = m._get_computed_style(elem, case["parent"], rules)
                seam.assert_matches(self, got, case["style"])


class TestPaintGolden(unittest.TestCase):
    def test_golden(self):
        for index, case in enumerate(GOLDEN["paint"]):
            with self.subTest(index):
                seam.reset_warnings()
                got = m._paint_values(case["style"], case["ref_width"],
                                      tuple(case["matrix"]))
                seam.assert_matches(self, got, case["result"])
                self.assertEqual(m.get_warnings(), case["warnings"])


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


class TestCascadeSemantics(unittest.TestCase):
    """Precedence, lowest first: attribute < tag < class < id < inline."""

    SVG = """<svg><style>
rect { fill: red; } .c { fill: blue; } #i { fill: green; }
</style>
<rect id="i" class="c" fill="black" style="fill: yellow"/>
<rect id="i" class="c" fill="black"/>
<rect class="c" fill="black"/>
<rect fill="black"/>
</svg>"""

    def test_precedence(self):
        root = ET.fromstring(self.SVG)
        rules = m._parse_css_styles(root)
        rects = [elem for elem in root.iter() if elem.tag == "rect"]
        fills = [m._get_computed_style(elem, {}, rules)["fill"] for elem in rects]
        self.assertEqual(fills, ["yellow", "green", "blue", "red"])

    def test_inheritance_filters(self):
        parent = {"fill": "navy", "opacity": "0.4", "display": "none",
                  "stroke-width": "7", "visibility": "hidden"}
        elem = ET.Element("rect")
        style = m._get_computed_style(elem, parent, {})
        self.assertEqual(style["fill"], "navy")
        self.assertEqual(style["stroke-width"], "7")
        self.assertEqual(style["visibility"], "hidden")
        # opacity and display are NOT inherited.
        self.assertEqual(style["opacity"], "1.0")
        self.assertNotIn("display", style)

    def test_presentation_attribute_beats_inheritance(self):
        elem = ET.Element("rect", {"fill": "red"})
        style = m._get_computed_style(elem, {"fill": "navy"}, {})
        self.assertEqual(style["fill"], "red")


class TestPaintSemantics(unittest.TestCase):
    def test_opacities_multiply(self):
        paint = m._paint_values(
            {"fill": "red", "opacity": "0.5", "fill-opacity": "0.5"},
            200.0, m.IDENTITY_MATRIX)
        self.assertAlmostEqual(paint["fill_opacity"], 0.25)

    def test_paint_alpha_folds_in(self):
        paint = m._paint_values({"fill": "#ff000080"}, 200.0, m.IDENTITY_MATRIX)
        self.assertAlmostEqual(paint["fill_opacity"], 128 / 255.0)

    def test_no_stroke(self):
        paint = m._paint_values({"fill": "red"}, 200.0, m.IDENTITY_MATRIX)
        self.assertIsNone(paint["stroke_rgb"])
        self.assertEqual(paint["stroke_opacity"], 0.0)
        self.assertEqual(paint["stroke_width"], 0.0)

    def test_stroke_width_scales_with_matrix(self):
        paint = m._paint_values({"stroke": "blue", "stroke-width": "4"},
                                200.0, (2.0, 0.0, 0.0, 4.0, 0.0, 0.0))
        self.assertAlmostEqual(paint["stroke_width"], 4.0 * 3.0)  # avg scale 3

    def test_default_fill_is_black(self):
        paint = m._paint_values({}, 200.0, m.IDENTITY_MATRIX)
        self.assertEqual(paint["fill_rgb"], (0.0, 0.0, 0.0))
        self.assertEqual(paint["fill_opacity"], 1.0)


class TestLengthSemantics(unittest.TestCase):
    def test_units(self):
        self.assertEqual(m._parse_length("1in"), 96.0)
        self.assertAlmostEqual(m._parse_length("10pt"), 13.33333)
        self.assertEqual(m._parse_length("50%", 0.0, 200.0), 100.0)

    def test_defaults(self):
        self.assertEqual(m._parse_length(None, 7.0), 7.0)
        self.assertEqual(m._parse_length("", 7.0), 7.0)
        self.assertEqual(m._parse_length("abc", 7.0), 7.0)


if __name__ == "__main__":
    unittest.main()
