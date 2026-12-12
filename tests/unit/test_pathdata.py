"""Characterisation of the path-data parser and the shape primitives.

Golden replays pin the current behaviour on every fixture plus curated edge
cases; the hand-written tests below document the semantics in readable form.
"""

import unittest

import seam

m = seam.converter
GOLDEN = seam.load_golden("pathdata_golden.json")


class TestParseDGolden(unittest.TestCase):
    def test_golden(self):
        for case in GOLDEN["parse_d"]:
            with self.subTest(case["name"]):
                seam.reset_warnings()
                subpaths = m._parse_svg_path_d(case["d"])
                seam.assert_matches(self, seam.subpaths_to_json(subpaths),
                                    case["subpaths"])
                self.assertEqual(m.get_warnings(), case["warnings"])


class TestPrimitivesGolden(unittest.TestCase):
    def test_golden(self):
        for case in GOLDEN["primitives"]:
            with self.subTest(case["name"]):
                seam.reset_warnings()
                subpaths = m._shape_element_to_subpaths(
                    case["tag"], case["attrib"], case["svg_w"], case["svg_h"])
                seam.assert_matches(self, seam.subpaths_to_json(subpaths),
                                    case["subpaths"])
                self.assertEqual(m.get_warnings(), case["warnings"])


class TestScanner(unittest.TestCase):
    def test_minified_arc_flags(self):
        # '01160' is flag 0, flag 1, then the number 160.
        scanner = m._PathScanner("01160 0")
        self.assertIs(scanner.read_flag(), False)
        self.assertIs(scanner.read_flag(), True)
        self.assertEqual(scanner.read_number(), 160.0)
        self.assertEqual(scanner.read_number(), 0.0)
        self.assertTrue(scanner.at_end())

    def test_flag_tolerates_malformed_numbers(self):
        self.assertIs(m._PathScanner("2").read_flag(), True)
        self.assertIs(m._PathScanner("0.0").read_flag(), False)

    def test_concatenated_numbers(self):
        scanner = m._PathScanner("1-2.5.5e3")
        self.assertEqual(scanner.read_number(), 1.0)
        self.assertEqual(scanner.read_number(), -2.5)
        self.assertEqual(scanner.read_number(), 500.0)

    def test_separators(self):
        scanner = m._PathScanner(" \t\r\n, ")
        self.assertTrue(scanner.at_end())
        self.assertIsNone(scanner.peek_command())

    def test_command_peek(self):
        scanner = m._PathScanner("xM")
        self.assertIsNone(scanner.peek_command())  # 'x' is not a command
        scanner.pos += 1
        self.assertEqual(scanner.peek_command(), "M")
        self.assertEqual(scanner.read_command(), "M")

    def test_errors(self):
        with self.assertRaises(m._PathDataError):
            m._PathScanner("").read_command()
        with self.assertRaises(m._PathDataError):
            m._PathScanner("abc").read_number()
        with self.assertRaises(m._PathDataError):
            m._PathScanner("").read_flag()


class TestParserSemantics(unittest.TestCase):
    def parse(self, d):
        seam.reset_warnings()
        return m._parse_svg_path_d(d)

    def test_implicit_lineto_after_moveto(self):
        subpaths = self.parse("M 1 2 3 4")
        self.assertEqual(len(subpaths), 1)
        segments, closed = subpaths[0]
        self.assertFalse(closed)
        self.assertEqual(len(segments), 1)
        self.assertEqual(segments[0].start, (1.0, 2.0))
        self.assertEqual(segments[0].end, (3.0, 4.0))
        # A straight edge carries degenerate handles, not 1/3 - 2/3 tangents.
        self.assertEqual(segments[0].control1, segments[0].start)
        self.assertEqual(segments[0].control2, segments[0].end)

    def test_relative_moveto(self):
        segments, _ = self.parse("m 1 2 3 4")[0]
        self.assertEqual(segments[0].start, (1.0, 2.0))
        self.assertEqual(segments[0].end, (4.0, 6.0))

    def test_h_and_v(self):
        segments, _ = self.parse("M5 5 H20 V30 h5 v-5")[0]
        ends = [segment.end for segment in segments]
        self.assertEqual(ends, [(20.0, 5.0), (20.0, 30.0),
                                (25.0, 30.0), (25.0, 25.0)])

    def test_closepath_adds_the_missing_edge(self):
        segments, closed = self.parse("M0 0 L10 0 L10 10 Z")[0]
        self.assertTrue(closed)
        # Two L edges plus the closing edge; moveto creates no segment.
        self.assertEqual(len(segments), 3)
        self.assertEqual(segments[-1].end, (0.0, 0.0))

    def test_closepath_at_start_adds_nothing(self):
        segments, closed = self.parse("M0 0 L0 0 Z")[0]
        self.assertTrue(closed)
        self.assertEqual(len(segments), 1)

    def test_smooth_cubic_reflects_previous_control(self):
        segments, _ = self.parse("M0 0 C 1 2 3 4 5 6 S 7 8 9 10")[0]
        self.assertEqual(segments[1].control1, (7.0, 8.0))  # 2*(5,6) - (3,4)
        self.assertEqual(segments[1].control2, (7.0, 8.0))
        self.assertEqual(segments[1].end, (9.0, 10.0))

    def test_smooth_cubic_without_previous_uses_current_point(self):
        segments, _ = self.parse("M0 0 L5 5 S 7 8 9 10")[0]
        self.assertEqual(segments[1].control1, (5.0, 5.0))

    def test_smooth_quad_reflects_previous_control(self):
        segments, _ = self.parse("M0 0 Q 5 10 10 0 T 20 0")[0]
        # Reflected control (15, -10), elevated to cubic handles.
        self.assertAlmostEqual(segments[1].control1[0], 10.0 + 2.0 / 3.0 * 5.0)
        self.assertAlmostEqual(segments[1].control1[1], 2.0 / 3.0 * -10.0)

    def test_closepath_resets_reflections(self):
        subpaths = self.parse("M0 0 C1 2 3 4 5 6 Z M5 6 S 7 8 9 10")
        segments, _ = subpaths[1]
        self.assertEqual(segments[0].control1, (5.0, 6.0))

    def test_malformed_keeps_partial_geometry(self):
        subpaths = self.parse("M0 0 L10 0 C 1 2")
        self.assertEqual(len(subpaths), 1)
        self.assertEqual(len(subpaths[0][0]), 1)
        self.assertTrue(any("invalid path data" in w for w in m.get_warnings()))

    def test_implicit_data_after_closepath_warns_and_stops(self):
        subpaths = self.parse("M0 0 L10 0 Z 5 5")
        self.assertEqual(len(subpaths), 1)
        self.assertTrue(any("after closepath" in w for w in m.get_warnings()))

    def test_explicit_command_after_closepath_starts_a_new_subpath(self):
        # Only IMPLICIT data after Z is rejected; an explicit command starts
        # a new subpath at the closed point, which is what SVG requires.
        subpaths = self.parse("M0 0 L10 0 Z L5 5")
        self.assertEqual(len(subpaths), 2)
        self.assertEqual(subpaths[1][0][0].start, (0.0, 0.0))
        self.assertEqual(m.get_warnings(), [])

    def test_numbers_without_moveto_warn_and_stop(self):
        subpaths = self.parse("10 10")
        self.assertEqual(subpaths, [])
        self.assertTrue(any("does not start with a moveto" in w
                            for w in m.get_warnings()))

    def test_leading_lineto_is_tolerated(self):
        # Current behaviour: a path starting with L draws from the origin
        # instead of warning (the moveto check only fires on bare numbers).
        subpaths = self.parse("L 10 10")
        self.assertEqual(len(subpaths), 1)
        self.assertEqual(subpaths[0][0][0].start, (0.0, 0.0))
        self.assertEqual(subpaths[0][0][0].end, (10.0, 10.0))
        self.assertEqual(m.get_warnings(), [])


if __name__ == "__main__":
    unittest.main()
