"""Characterisation of colour parsing.

The golden sweep covers all 147 named colours, every hex form, the functional
notations and the special values. Invalid hex digits fall through to the
unsupported-colour warning and black, like any other unparseable colour.
"""

import builtins
import unittest

import seam

m = seam.converter
GOLDEN = seam.load_golden("colors_golden.json")


class TestColorsGolden(unittest.TestCase):
    def test_golden(self):
        for case in GOLDEN["cases"]:
            with self.subTest(input=case["input"]):
                seam.reset_warnings()
                if case["error"]:
                    error_class = getattr(builtins, case["error"])
                    with self.assertRaises(error_class):
                        m._parse_color(case["input"])
                else:
                    result = m._parse_color(case["input"])
                    got = list(result) if result is not None else None
                    seam.assert_matches(self, got, case["result"])
                self.assertEqual(m.get_warnings(), case["warnings"])


class TestColorSemantics(unittest.TestCase):
    def setUp(self):
        seam.reset_warnings()

    def test_named(self):
        self.assertEqual(m._parse_color("red"), (1.0, 0.0, 0.0, 1.0))
        self.assertEqual(m._parse_color("BLUEVIOLET"),
                         (0x8A / 255.0, 0x2B / 255.0, 0xE2 / 255.0, 1.0))

    def test_rebeccapurple_is_outside_the_svg11_table(self):
        # The table holds the 147 SVG 1.1 keywords; rebeccapurple (CSS Color 4)
        # is not one of them and falls back to black with a warning.
        self.assertEqual(m._parse_color("rebeccapurple"), (0.0, 0.0, 0.0, 1.0))
        self.assertTrue(any("unsupported colour" in w for w in m.get_warnings()))

    def test_hex_forms(self):
        self.assertEqual(m._parse_color("#f00"), (1.0, 0.0, 0.0, 1.0))
        self.assertEqual(m._parse_color("#ff0000"), (1.0, 0.0, 0.0, 1.0))
        self.assertAlmostEqual(m._parse_color("#ff000080")[3], 128 / 255.0)
        self.assertAlmostEqual(m._parse_color("#f008")[3], 0x88 / 255.0)

    def test_rgb_percentages(self):
        self.assertEqual(m._parse_color("rgb(100%, 0%, 0%)"),
                         (1.0, 0.0, 0.0, 1.0))
        self.assertEqual(m._parse_color("rgb(255, 0, 0)"),
                         (1.0, 0.0, 0.0, 1.0))

    def test_rgb_clamped(self):
        self.assertEqual(m._parse_color("rgb(300, -20, 0)"),
                         (1.0, 0.0, 0.0, 1.0))

    def test_hsl(self):
        r, g, b, a = m._parse_color("hsl(120, 100%, 50%)")
        self.assertAlmostEqual(r, 0.0)
        self.assertAlmostEqual(g, 1.0)
        self.assertAlmostEqual(b, 0.0)
        self.assertEqual(a, 1.0)

    def test_hsla_alpha_percentage(self):
        self.assertAlmostEqual(m._parse_color("hsla(0, 0%, 0%, 50%)")[3], 0.5)

    def test_none_and_empty(self):
        self.assertIsNone(m._parse_color(None))
        self.assertIsNone(m._parse_color(""))
        self.assertIsNone(m._parse_color("none"))

    def test_transparent(self):
        self.assertEqual(m._parse_color("transparent"), (0.0, 0.0, 0.0, 0.0))

    def test_paint_server_warns_and_uses_black(self):
        self.assertEqual(m._parse_color("url(#g)"), (0.0, 0.0, 0.0, 1.0))
        self.assertTrue(any("paint servers" in w for w in m.get_warnings()))

    def test_currentcolor_warns_and_uses_black(self):
        self.assertEqual(m._parse_color("currentColor"), (0.0, 0.0, 0.0, 1.0))
        self.assertTrue(any("currentColor" in w for w in m.get_warnings()))

    def test_unknown_warns_and_uses_black(self):
        self.assertEqual(m._parse_color("notacolor"), (0.0, 0.0, 0.0, 1.0))
        self.assertTrue(any("unsupported colour" in w for w in m.get_warnings()))

    def test_invalid_function_warns_and_uses_black(self):
        self.assertEqual(m._parse_color("rgb(a, b, c)"), (0.0, 0.0, 0.0, 1.0))
        self.assertTrue(any("invalid colour" in w for w in m.get_warnings()))

    def test_invalid_hex_digits_warn_and_use_black(self):
        for value in ("#gg0", "#gggggg", "#12g456", "#f0g"):
            seam.reset_warnings()
            self.assertEqual(m._parse_color(value), (0.0, 0.0, 0.0, 1.0))
            self.assertTrue(any("unsupported colour" in w
                                for w in m.get_warnings()), value)


if __name__ == "__main__":
    unittest.main()
