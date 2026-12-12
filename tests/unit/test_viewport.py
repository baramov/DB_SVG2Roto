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


class TestViewboxFallback(unittest.TestCase):
    """The width/height path, which no fixture exercises (all have viewBox)."""

    def root(self, attrib):
        import xml.etree.ElementTree as ET
        return ET.Element("svg", attrib)

    def test_width_height_only(self):
        self.assertEqual(m._viewbox(self.root({"width": "800", "height": "600"})),
                         (0.0, 0.0, 800.0, 600.0))

    def test_defaults_when_missing(self):
        self.assertEqual(m._viewbox(self.root({})), (0.0, 0.0, 1920.0, 1080.0))

    def test_percentage_width_is_parsed_twice(self):
        # CURRENT BEHAVIOUR, quirk: without a viewBox the width is parsed
        # once against 1920 and again against the result, so 50% lands at
        # 480, not 960. Pinned; changing it is a behaviour change.
        self.assertEqual(m._viewbox(self.root({"width": "50%", "height": "100"})),
                         (0.0, 0.0, 480.0, 100.0))

    def test_units(self):
        self.assertEqual(m._viewbox(self.root({"width": "1in", "height": "2in"})),
                         (0.0, 0.0, 96.0, 192.0))

    def test_viewbox_wins_over_width_height(self):
        root = self.root({"width": "800", "height": "600",
                          "viewBox": "10 20 300 400"})
        self.assertEqual(m._viewbox(root), (10.0, 20.0, 300.0, 400.0))

    def test_lowercase_viewbox_spelling(self):
        root = self.root({"viewbox": "1 2 30 40"})
        self.assertEqual(m._viewbox(root), (1.0, 2.0, 30.0, 40.0))

    def test_extra_viewbox_numbers_are_ignored(self):
        root = self.root({"viewBox": "0 0 100 200 999"})
        self.assertEqual(m._viewbox(root), (0.0, 0.0, 100.0, 200.0))

    def test_percentage_height_is_parsed_twice(self):
        # Same quirk as the width: 50% of 1080 is 540, re-parsed against
        # itself it lands at 270.
        self.assertEqual(m._viewbox(self.root({"height": "50%"})),
                         (0.0, 0.0, 1920.0, 270.0))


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
