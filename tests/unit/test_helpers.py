"""Direct contract tests for the curve-script helpers and small utilities.

Crafted inputs reach the positions and branches the real serialisations
never hit (offset 0, missing blocks, duplicate blocks), which is what kills
the offset/boundary mutants of the string surgery.
"""

import unittest
import xml.etree.ElementTree as ET

import seam

m = seam.converter


class TestOpenFlagHelpers(unittest.TestCase):
    def test_set_open_flag(self):
        self.assertEqual(m._set_open_flag("512", 0, 3), "1049088")

    def test_open_curve_flags_at_offset_zero(self):
        self.assertEqual(m._open_curve_flags("{f 8192}", 0), "{f 1056768}")

    def test_open_curve_flags_without_block(self):
        self.assertEqual(m._open_curve_flags("nothing here", 0), "nothing here")

    def test_open_curve_flags_is_idempotent(self):
        once = m._open_curve_flags("{f 8192}", 0)
        self.assertEqual(m._open_curve_flags(once, 0), once)


class TestPointListHelper(unittest.TestCase):
    def test_at_offset_zero_closed(self):
        self.assertEqual(m._rewrite_point_list("{p {1 2}}", 0, 100, None),
                         "{px x41880000\n      {1 2}}")

    def test_at_offset_zero_open(self):
        self.assertEqual(m._rewrite_point_list("{p {1 2}}", 0, 100, 8.0),
                         "{px 1\n      {1 2}}")

    def test_without_points(self):
        self.assertEqual(m._rewrite_point_list("no points", 0, 100, None),
                         "no points")

    def test_centre_point_gets_width_block(self):
        text = "{p {0 0}\n{5 5}\n{9 9}}"
        out = m._rewrite_point_list(text, 0, 100, 8.0)
        self.assertIn("{{a osw {{1 1}} osf {{1 0}}}  5 5}", out)
        self.assertIn("{0 0}", out)
        self.assertIn("{9 9}", out)


class TestShapeAttributesHelper(unittest.TestCase):
    def test_at_offset_zero(self):
        self.assertEqual(m._patch_shape_attributes("{tx {a osw 5}}", 0, 100, 8.0),
                         "{tx {a osbe 0 osee 0 osw 4}}")

    def test_without_transform_is_untouched(self):
        self.assertEqual(m._patch_shape_attributes("{a osw 5}", 0, 100, 8.0),
                         "{a osw 5}")

    def test_first_transform_wins(self):
        text = "{tx {a osw 5}}{tx {a osw 9}}"
        self.assertEqual(m._patch_shape_attributes(text, 0, 100, 8.0),
                         "{tx {a osbe 0 osee 0 osw 4}}{tx {a osw 9}}")

    def test_attribute_at_group_end_is_outside(self):
        # "{a " starts exactly at group_end: outside the group, untouched.
        self.assertEqual(m._patch_shape_attributes("{tx {a osw 5}}", 0, 4, 8.0),
                         "{tx {a osw 5}}")

    def test_width_is_half_the_stroke(self):
        out = m._patch_shape_attributes("{tx {a osw 1}}", 0, 100, 0.5)
        self.assertIn("osw 0.25", out)


class TestCollapseFeatherHelper(unittest.TestCase):
    def test_adjacent_curves(self):
        self.assertEqual(m._collapse_feather("{cc{cc x}", 0, 100), "{cc idem")

    def test_negative_main_curve_is_untouched(self):
        self.assertEqual(m._collapse_feather("x{cc y}", -1, 100), "x{cc y}")

    def test_single_curve_is_untouched(self):
        self.assertEqual(m._collapse_feather("{cc x}", 0, 100), "{cc x}")

    def test_feather_at_group_end_is_outside(self):
        # The second curve starts exactly at group_end: outside, untouched.
        self.assertEqual(m._collapse_feather("{cc x}{cc y}", 0, 6),
                         "{cc x}{cc y}")


class TestCountShapeElements(unittest.TestCase):
    def test_skips_defs_and_clipping_subtrees(self):
        root = ET.fromstring(
            "<svg><defs><rect/></defs><clipPath><rect/></clipPath>"
            "<mask><rect/></mask><rect/><g><circle/></g><text/></svg>")
        self.assertEqual(m._count_shape_elements(root), 2)

    def test_empty(self):
        self.assertEqual(m._count_shape_elements(ET.fromstring("<svg/>")), 0)

    def test_nested_groups(self):
        root = ET.fromstring(
            "<svg><g><g><rect/><rect/></g><circle/></g><path/></svg>")
        self.assertEqual(m._count_shape_elements(root), 4)


class TestPointInPolyBoundaries(unittest.TestCase):
    TRIANGLE = [(0.0, 0.0), (10.0, 0.0), (5.0, 10.0)]
    SLANTED = [(0.0, 0.0), (10.0, 5.0), (5.0, 10.0)]

    def test_triangle_is_a_polygon(self):
        self.assertTrue(m._point_in_poly((5.0, 5.0), self.TRIANGLE))
        self.assertFalse(m._point_in_poly((0.0, 9.0), self.TRIANGLE))

    def test_two_vertices_are_not_a_polygon(self):
        self.assertFalse(m._point_in_poly((5.0, 5.0), self.TRIANGLE[:2]))

    def test_point_at_top_vertex_height(self):
        square = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]
        self.assertTrue(m._point_in_poly((5.0, 10.0), square))

    def test_slanted_edge_intersection(self):
        self.assertTrue(m._point_in_poly((2.0, 2.0), self.SLANTED))
        self.assertFalse(m._point_in_poly((4.5, 2.0), self.SLANTED))


class TestCrossingBoundaries(unittest.TestCase):
    """Touching is not crossing; tiny geometry still crosses properly."""

    def test_touching_at_end_is_not_crossing(self):
        self.assertFalse(m._segments_cross((0, 0), (10, 0), (5, -5), (15, 5)))

    def test_touching_at_start_is_not_crossing(self):
        self.assertFalse(m._segments_cross((10, 0), (12, 5), (5, -5), (15, 5)))

    def test_tiny_proper_crossing(self):
        self.assertTrue(m._segments_cross((0.0, 0.0), (0.1, 0.0),
                                          (0.05, -0.1), (0.05, 0.1)))

    def test_collinear_overlap_is_not_crossing(self):
        self.assertFalse(m._segments_cross((0, 0), (10, 0), (5, 0), (15, 0)))

    def test_small_side_values_still_cross(self):
        # One orientation determinant is within (0, 1], the other is not.
        self.assertTrue(m._segments_cross((0, 0), (1, 0), (0.5, 0.5), (0.5, -2)))
        self.assertTrue(m._segments_cross((0.5, 0.5), (0.5, -2), (0, 0), (1, 0)))


class TestIsStraightBoundaries(unittest.TestCase):
    def test_both_handles_degenerate(self):
        self.assertTrue(m._is_straight(m.CubicSeg((0, 0), (0, 0), (10, 0), (10, 0))))

    def test_one_degenerate_handle_is_not_straight(self):
        self.assertFalse(m._is_straight(m.CubicSeg((0, 0), (0, 0), (5, 5), (10, 0))))
        self.assertFalse(m._is_straight(m.CubicSeg((0, 0), (5, 5), (10, 0), (10, 0))))

    def test_axis_aligned_handle_offsets(self):
        self.assertFalse(m._is_straight(m.CubicSeg((0, 0), (5, 0), (10, 0), (10, 0))))
        self.assertFalse(m._is_straight(m.CubicSeg((0, 0), (0, 5), (10, 0), (10, 0))))
        self.assertFalse(m._is_straight(m.CubicSeg((0, 0), (0, 0), (10, 5), (10, 0))))
        self.assertFalse(m._is_straight(m.CubicSeg((0, 0), (0, 0), (5, 0), (10, 0))))

    def test_handle_exactly_at_eps_is_not_straight(self):
        self.assertFalse(m._is_straight(
            m.CubicSeg((0, 0), (1e-4, 0), (10, 0), (10, 0))))
        self.assertFalse(m._is_straight(
            m.CubicSeg((0, 0), (0, 0), (-1e-4, 0), (0, 0))))

    def test_small_handle_offset_is_not_straight(self):
        self.assertFalse(m._is_straight(
            m.CubicSeg((0, 0), (0.5, 0), (10, 0), (10, 0))))


class TestHslBoundaries(unittest.TestCase):
    def test_zero_saturation_is_gray(self):
        self.assertEqual(m._hsl_to_rgb(123.0, 0.0, 0.25), (0.25, 0.25, 0.25))

    def test_hue_wraps(self):
        self.assertEqual(m._hsl_to_rgb(360.0, 1.0, 0.5),
                         m._hsl_to_rgb(0.0, 1.0, 0.5))
        self.assertEqual(m._hsl_to_rgb(-120.0, 1.0, 0.5),
                         m._hsl_to_rgb(240.0, 1.0, 0.5))


if __name__ == "__main__":
    unittest.main()
