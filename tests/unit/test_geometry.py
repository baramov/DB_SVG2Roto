"""Characterisation of the geometry stage: classification, holes, strokes.

Golden replays pin the current output on fixture-derived and curated inputs.
The hand-written tests state the invariants the banded contours must keep.
"""

import unittest

import seam

m = seam.converter
GOLDEN = seam.load_golden("geometry_golden.json")

SQUARE = [(0.0, 0.0), (100.0, 0.0), (100.0, 100.0), (0.0, 100.0)]
HOLE = [(45.0, 40.0), (55.0, 40.0), (55.0, 50.0), (45.0, 50.0)]


def square_segments(poly):
    return [m.CubicSeg.from_line(poly[i], poly[(i + 1) % len(poly)])
            for i in range(len(poly))]


class TestPointInPolyGolden(unittest.TestCase):
    def test_golden(self):
        for index, case in enumerate(GOLDEN["point_in_poly"]):
            with self.subTest(index):
                got = m._point_in_poly(tuple(case["point"]),
                                       [tuple(p) for p in case["polygon"]])
                self.assertEqual(got, case["result"])


class TestSignedAreaGolden(unittest.TestCase):
    def test_golden(self):
        for index, case in enumerate(GOLDEN["signed_area"]):
            with self.subTest(index):
                got = m._signed_area([tuple(p) for p in case["polygon"]])
                seam.assert_matches(self, got, case["result"])


class TestSegmentsCrossGolden(unittest.TestCase):
    def test_golden(self):
        for index, case in enumerate(GOLDEN["segments_cross"]):
            with self.subTest(index):
                got = m._segments_cross(tuple(case["a1"]), tuple(case["a2"]),
                                        tuple(case["b1"]), tuple(case["b2"]))
                self.assertEqual(got, case["result"])


class TestSplitGolden(unittest.TestCase):
    def test_split(self):
        for case in GOLDEN["split_cubic"]:
            with self.subTest(t=case["t"]):
                segment = seam.segments_from_json([case["segment"]])[0]
                left, right = m._split_cubic(segment, case["t"])
                seam.assert_matches(self, seam.segments_to_json([left]),
                                    case["left"])
                seam.assert_matches(self, seam.segments_to_json([right]),
                                    case["right"])

    def test_subsegment(self):
        for case in GOLDEN["subsegment"]:
            with self.subTest(t0=case["t0"], t1=case["t1"]):
                segment = seam.segments_from_json([case["segment"]])[0]
                got = m._subsegment(segment, case["t0"], case["t1"])
                seam.assert_matches(self, seam.segments_to_json([got]),
                                    case["result"])


class TestSampleGolden(unittest.TestCase):
    def test_golden(self):
        for case in GOLDEN["sample"]:
            with self.subTest(case["name"]):
                segments = seam.segments_from_json(case["segments"])
                got = m._sample_subpath_points(segments, case["closed"])
                seam.assert_matches(self, got, case["points"])


class TestClassifyGolden(unittest.TestCase):
    def test_golden(self):
        for case in GOLDEN["classify"]:
            with self.subTest(case["name"], fill_rule=case["fill_rule"]):
                polygons = [[tuple(p) for p in poly] for poly in case["polygons"]]
                got = m._classify_contours(polygons, case["fill_rule"])
                seam.assert_matches(self, got, case["result"])


class TestHolesOverflowGolden(unittest.TestCase):
    def test_golden(self):
        for case in GOLDEN["holes_overflow"]:
            with self.subTest(case["name"], fill_rule=case["fill_rule"]):
                polygons = [[tuple(p) for p in poly] for poly in case["polygons"]]
                classification = [tuple(item) for item in case["classification"]]
                got = m._holes_overflow(polygons, classification)
                self.assertEqual(got, case["result"])


class TestBandsGolden(unittest.TestCase):
    def test_golden(self):
        for case in GOLDEN["bands"]:
            with self.subTest(case["name"], fill_rule=case["fill_rule"]):
                contours = [[tuple(p) for p in poly] for poly in case["contours"]]
                outer = [tuple(p) for p in case["outer_polygon"]]
                holes = [[tuple(p) for p in poly] for poly in case["hole_polygons"]]
                got = m._band_contour(outer, holes, contours)
                seam.assert_matches(self, got, case["band_contour"])

                outer_segments = seam.segments_from_json(case["outer_segments"])
                hole_segments = [(seam.segments_from_json(segments), flip)
                                 for segments, flip in case["hole_segments"]]
                got = m._band_segments(outer_segments, hole_segments, contours)
                seam.assert_matches(self, seam.segments_to_json(got),
                                    case["band_segments"])


class TestStrokesGolden(unittest.TestCase):
    def test_golden(self):
        for case in GOLDEN["strokes"]:
            with self.subTest(case["name"], width=case["width"],
                              cap=case["linecap"], join=case["linejoin"]):
                polygon = [tuple(p) for p in case["polygon"]]
                got = m._build_stroke_polygons(
                    polygon, case["width"], case["closed"],
                    linecap=case["linecap"], linejoin=case["linejoin"],
                    miter_limit=case["miter_limit"])
                seam.assert_matches(self, got, case["result"])

    def test_offsets(self):
        for case in GOLDEN["offsets"]:
            with self.subTest(case["name"]):
                polygon = [tuple(p) for p in case["polygon"]]
                left, right = m._offset_polyline(polygon, case["half_w"],
                                                 case["closed"])
                seam.assert_matches(self, [left, right],
                                    [case["left"], case["right"]])


class TestBeziersGolden(unittest.TestCase):
    def test_golden(self):
        transforms = {"identity": seam.identity, "flip_y": seam.flip_y}
        for case in GOLDEN["beziers"]:
            with self.subTest(case["name"]):
                to_nuke = transforms[case["transform"]]
                if case["kind"] == "polygon":
                    polygon = [tuple(p) for p in case["polygon"]]
                    got = m._polygon_points(polygon, to_nuke)
                else:
                    segments = seam.segments_from_json(case["segments"])
                    if case["kind"] == "closed":
                        got = m._bezier_points(segments, to_nuke)
                    else:
                        got = m._open_bezier_points(segments, to_nuke)
                seam.assert_matches(self, got, case["points"])


class TestGeometrySemantics(unittest.TestCase):
    def test_signed_area_winding(self):
        self.assertAlmostEqual(m._signed_area(SQUARE), 10000.0)
        self.assertAlmostEqual(m._signed_area(list(reversed(SQUARE))), -10000.0)

    def test_point_in_poly_basics(self):
        self.assertTrue(m._point_in_poly((50.0, 50.0), SQUARE))
        self.assertFalse(m._point_in_poly((-1.0, 50.0), SQUARE))
        self.assertFalse(m._point_in_poly((50.0, 50.0), SQUARE[:2]))

    def test_closed_segments(self):
        open_line = [m.CubicSeg.from_line((0.0, 0.0), (10.0, 0.0))]
        closed = m._closed_segments(open_line)
        self.assertEqual(len(closed), 2)
        self.assertEqual(closed[-1].end, (0.0, 0.0))
        already = square_segments(SQUARE)
        self.assertEqual(len(m._closed_segments(already)), 4)
        self.assertEqual(m._closed_segments([]), [])

    def test_is_straight(self):
        self.assertTrue(m._is_straight(m.CubicSeg.from_line((0, 0), (10, 0))))
        self.assertFalse(m._is_straight(
            m.CubicSeg((0, 0), (5, 10), (10, 10), (10, 0))))

    def test_rotate(self):
        self.assertEqual(m._rotate([1, 2, 3], 1), [2, 3, 1])
        self.assertEqual(m._rotate([1, 2, 3], 4), [2, 3, 1])
        self.assertEqual(m._rotate([], 1), [])
        segments = square_segments(SQUARE)
        rotated = m._rotate(segments, 1)
        self.assertEqual(rotated[0], segments[1])
        self.assertEqual(rotated[-1], segments[0])

    def test_nearest_index(self):
        index, distance = m._nearest_index([(0.0, 0.0), (10.0, 0.0)], (9.0, 0.0))
        self.assertEqual(index, 1)
        self.assertAlmostEqual(distance, 1.0)

    def test_dedupe_boundary_is_exclusive(self):
        # A point exactly eps away is dropped (strict >), a farther one stays.
        self.assertEqual(m._dedupe([(0.0, 0.0), (1e-6, 0.0)], 1e-6),
                         [(0.0, 0.0)])
        self.assertEqual(m._dedupe([(0.0, 0.0), (2e-6, 0.0)], 1e-6),
                         [(0.0, 0.0), (2e-6, 0.0)])
        self.assertEqual(m._dedupe([], 1e-6), [])

    def test_band_without_holes_is_a_copy(self):
        self.assertEqual(m._band_contour(SQUARE, []), SQUARE)
        segments = square_segments(SQUARE)
        self.assertEqual(m._band_segments(segments, []), segments)

    def test_band_contour_bridge_triangle(self):
        # CURRENT BEHAVIOUR, potential defect: the polygon band walks from
        # outer[slot] into the hole and returns to outer[slot+1] instead of
        # retracing the bridge, so the triangle between the two bridge edges
        # and the outer edge is excluded from the fill (area 7900, not 9900).
        # _band_segments does retrace and has no such triangle. Pinned here;
        # fixing it is a separate behaviour change.
        ring = m._band_contour(SQUARE, [HOLE])
        self.assertAlmostEqual(m._signed_area(ring), 7900.0, places=6)
        self.assertFalse(m._point_in_poly((50.0, 10.0), ring))  # in the triangle
        self.assertTrue(m._point_in_poly((50.0, 60.0), ring))

    def test_band_segments_area_invariant(self):
        # The segment band splits the outer edge and retraces the cut, so the
        # ring area is exactly outer minus hole.
        holes = [(square_segments(HOLE), True)]  # same winding -> flip
        banded = m._band_segments(square_segments(SQUARE), holes, [SQUARE, HOLE])
        polygon = m._sample_subpath_points(banded, True)
        self.assertAlmostEqual(m._signed_area(polygon), 10000.0 - 100.0, places=6)

    def test_band_segments_default_obstacles(self):
        # The default builds obstacle polygons from the outer and hole
        # segment starts, matching what callers pass explicitly.
        holes = [(square_segments(HOLE), True)]
        default = m._band_segments(square_segments(SQUARE), holes)
        explicit = m._band_segments(square_segments(SQUARE), holes,
                                    [SQUARE, HOLE])
        self.assertEqual(seam.segments_to_json(default),
                         seam.segments_to_json(explicit))

    def test_closed_stroke_makes_a_ring(self):
        outlines = m._build_stroke_polygons(SQUARE, 8.0, True)
        self.assertEqual(len(outlines), 2)
        outer, inner = m._order_ring(outlines)
        self.assertGreater(abs(m._signed_area(outer)), abs(m._signed_area(inner)))

    def test_offset_degenerate(self):
        self.assertEqual(m._offset_polyline([(0.0, 0.0)], 4.0, False), ([], []))

    def test_choose_bridge_is_clear(self):
        outer_index, hole_index = m._choose_bridge(SQUARE, HOLE, [SQUARE, HOLE])
        self.assertTrue(m._bridge_is_clear(SQUARE[outer_index], HOLE[hole_index],
                                           [SQUARE, HOLE]))

    def test_band_anchor_falls_back_when_the_cut_crosses(self):
        # A blocker spanning x 40..60 at y 10..20: the closest cut from the
        # bottom edge to the hole at (45, 40) crosses it properly, so the
        # anchor must fall back to a vertex bridge (t == 0).
        blocker = [(40.0, 10.0), (60.0, 10.0), (60.0, 20.0), (40.0, 20.0)]
        hole = square_segments(HOLE)
        index, t, anchor = m._band_anchor(square_segments(SQUARE), hole,
                                          [SQUARE, HOLE, blocker])
        self.assertEqual(t, 0.0)
        self.assertIn(anchor, HOLE)
        self.assertTrue(m._bridge_is_clear(SQUARE[index], anchor,
                                           [SQUARE, HOLE, blocker]))

    def test_band_anchor_uses_the_closest_point_when_clear(self):
        hole = square_segments(HOLE)
        index, t, anchor = m._band_anchor(square_segments(SQUARE), hole,
                                          [SQUARE, HOLE])
        self.assertEqual(anchor, (45.0, 40.0))
        self.assertAlmostEqual(t, 0.45)  # projection on the bottom edge
        self.assertEqual(index, 0)


if __name__ == "__main__":
    unittest.main()
