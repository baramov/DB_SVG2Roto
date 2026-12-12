"""Characterisation of affine transforms and viewBox alignment."""

import math
import unittest

import seam

m = seam.converter
GOLDEN = seam.load_golden("transform_golden.json")


class TestTransformGolden(unittest.TestCase):
    def test_parse(self):
        for case in GOLDEN["parse"]:
            with self.subTest(input=case["input"]):
                seam.assert_matches(self, list(m._parse_transform(case["input"])),
                                    case["matrix"])

    def test_mul(self):
        for case in GOLDEN["mul"]:
            with self.subTest(m1=case["m1"], m2=case["m2"]):
                got = m._mat_mul(tuple(case["m1"]), tuple(case["m2"]))
                seam.assert_matches(self, list(got), case["result"])

    def test_apply(self):
        for case in GOLDEN["apply"]:
            with self.subTest(matrix=case["matrix"], point=case["point"]):
                matrix = tuple(case["matrix"])
                got = m._mat_apply(matrix, tuple(case["point"]))
                seam.assert_matches(self, list(got), case["result"])
                seam.assert_matches(self, m._mat_scale_avg(matrix),
                                    case["scale_avg"])


class TestTransformSemantics(unittest.TestCase):
    def test_identity(self):
        self.assertEqual(m._parse_transform(None), m.IDENTITY_MATRIX)
        self.assertEqual(m._parse_transform(""), m.IDENTITY_MATRIX)

    def test_rotate_90(self):
        matrix = m._parse_transform("rotate(90)")
        x, y = m._mat_apply(matrix, (1.0, 0.0))
        self.assertAlmostEqual(x, 0.0)
        self.assertAlmostEqual(y, 1.0)

    def test_rotate_about_point_keeps_the_pivot(self):
        matrix = m._parse_transform("rotate(90, 10, 10)")
        x, y = m._mat_apply(matrix, (10.0, 10.0))
        self.assertAlmostEqual(x, 10.0)
        self.assertAlmostEqual(y, 10.0)

    def test_composition_order(self):
        # translate then scale: the translation is NOT scaled.
        matrix = m._parse_transform("translate(10, 20) scale(2)")
        self.assertEqual(m._mat_apply(matrix, (1.0, 1.0)), (12.0, 22.0))

    def test_scale_single_argument(self):
        matrix = m._parse_transform("scale(2)")
        self.assertEqual(m._mat_apply(matrix, (3.0, 4.0)), (6.0, 8.0))

    def test_skewx(self):
        matrix = m._parse_transform("skewX(45)")
        x, y = m._mat_apply(matrix, (0.0, 1.0))
        self.assertAlmostEqual(x, 1.0)
        self.assertAlmostEqual(y, 1.0)

    def test_average_scale(self):
        self.assertAlmostEqual(m._mat_scale_avg((2.0, 0.0, 0.0, 4.0, 0.0, 0.0)), 3.0)
        self.assertAlmostEqual(m._mat_scale_avg(m.IDENTITY_MATRIX), 1.0)


class TestAspectAlign(unittest.TestCase):
    def test_keywords(self):
        self.assertEqual(m._parse_aspect_alignment("xMinYMin meet"), (0.0, 0.0))
        self.assertEqual(m._parse_aspect_alignment("xMaxYMax slice"), (1.0, 1.0))
        self.assertEqual(m._parse_aspect_alignment("xMidYMid meet"), (0.5, 0.5))

    def test_default_is_centred(self):
        self.assertEqual(m._parse_aspect_alignment(None), (0.5, 0.5))
        self.assertEqual(m._parse_aspect_alignment("none"), (0.5, 0.5))
        self.assertEqual(m._parse_aspect_alignment("defer"), (0.5, 0.5))


if __name__ == "__main__":
    unittest.main()
