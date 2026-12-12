"""Characterisation of viewBox resolution and the fit mapping."""

import unittest

import seam

m = seam.converter
GOLDEN = seam.load_golden("viewport_golden.json")


class TestViewportGolden(unittest.TestCase):
    def test_golden(self):
        for case in GOLDEN["cases"]:
            with self.subTest(case["name"]):
                root = seam.fixture_root(case["name"])
                viewbox = m._viewbox(root)
                seam.assert_matches(self, list(viewbox), case["viewbox"])
                for fit in case["fits"]:
                    with self.subTest(fit=fit["fit_mode"], flip_y=fit["flip_y"]):
                        seam.reset_warnings()
                        viewport = m._Viewport(
                            tuple(case["viewbox"]), root.get("preserveAspectRatio"),
                            200.0, 200.0, fit["fit_mode"], fit["flip_y"])
                        seam.assert_matches(self,
                                            [viewport.scale_x, viewport.scale_y],
                                            fit["scale"])
                        seam.assert_matches(self,
                                            [viewport.offset_x, viewport.offset_y],
                                            fit["offset"])
                        probes = [(0.0, 0.0),
                                  (case["viewbox"][2], case["viewbox"][3]),
                                  (case["viewbox"][0], case["viewbox"][1]),
                                  (case["viewbox"][2] * 0.5, case["viewbox"][3] * 0.25)]
                        got = [list(viewport.to_nuke(x, y)) for x, y in probes]
                        seam.assert_matches(self, got, fit["points"])
                        self.assertEqual(m.get_warnings(), fit["warnings"])


class TestViewportSemantics(unittest.TestCase):
    def test_none_is_one_unit_per_pixel_flipped(self):
        viewport = m._Viewport((0.0, 0.0, 100.0, 100.0), None,
                               200.0, 200.0, "none", True)
        self.assertEqual(viewport.to_nuke(0.0, 0.0), (0.0, 100.0))
        self.assertEqual(viewport.to_nuke(100.0, 100.0), (100.0, 0.0))

    def test_no_flip_keeps_svg_orientation(self):
        viewport = m._Viewport((0.0, 0.0, 100.0, 100.0), None,
                               200.0, 200.0, "none", False)
        self.assertEqual(viewport.to_nuke(10.0, 20.0), (10.0, 20.0))

    def test_viewbox_offset_is_subtracted(self):
        viewport = m._Viewport((50.0, 60.0, 100.0, 100.0), None,
                               200.0, 200.0, "none", True)
        self.assertEqual(viewport.to_nuke(50.0, 60.0), (0.0, 100.0))

    def test_contain_centres_by_default(self):
        viewport = m._Viewport((0.0, 0.0, 100.0, 50.0), None,
                               200.0, 200.0, "contain", True)
        self.assertEqual((viewport.scale_x, viewport.scale_y), (2.0, 2.0))
        self.assertEqual(viewport.to_nuke(0.0, 0.0), (0.0, 150.0))

    def test_stretch_ignores_aspect(self):
        viewport = m._Viewport((0.0, 0.0, 100.0, 50.0), None,
                               200.0, 200.0, "stretch", True)
        self.assertEqual((viewport.scale_x, viewport.scale_y), (2.0, 4.0))

    def test_unknown_fit_mode_warns_and_falls_back(self):
        seam.reset_warnings()
        viewport = m._Viewport((0.0, 0.0, 100.0, 100.0), None,
                               200.0, 200.0, "bogus", True)
        self.assertEqual((viewport.scale_x, viewport.scale_y), (1.0, 1.0))
        self.assertTrue(any("unknown fit mode" in w for w in m.get_warnings()))


if __name__ == "__main__":
    unittest.main()
