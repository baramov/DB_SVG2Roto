"""Characterisation of the SVG walk: the descriptor tree it builds.

The goldens were captured under Nuke BEFORE the walk was lifted out of the
svg_to_nuke_roto closure (capture_walk.py spies on _materialize), so they pin
the pre-refactoring structure, naming, paint order and hole handling of every
fixture. The walk itself runs here without Nuke.
"""

import json
import os
import unittest

import seam

m = seam.converter
WALK_DIR = os.path.join(seam.DATA_DIR, "walk")


def build_descriptor(fixture, payload):
    root = seam.fixture_root(fixture)
    width, height = payload["format"]
    options = payload["options"]
    viewport = m._Viewport(m._viewbox(root), root.get("preserveAspectRatio"),
                           float(width), float(height),
                           options.get("fit_mode", "none"),
                           options.get("flip_y", True))
    progress = m._Progress("unit", m._count_shape_elements(root))
    conv = m._Conversion(root, viewport,
                         options.get("hole_mode", "subtract"),
                         options.get("stroke_mode", "outline"),
                         progress)
    descriptor = m._layer_descriptor(fixture + ".svg")
    root_style = m._get_computed_style(root, {}, conv.css_rules)
    m._walk_element(conv, root, descriptor, m.IDENTITY_MATRIX, root_style)
    return descriptor


class TestWalkGolden(unittest.TestCase):
    def test_golden(self):
        for file_name in sorted(os.listdir(WALK_DIR)):
            if not file_name.endswith(".json"):
                continue
            fixture = os.path.splitext(file_name)[0]
            with open(os.path.join(WALK_DIR, file_name), encoding="utf-8") as handle:
                payload = json.load(handle)
            with self.subTest(fixture):
                seam.reset_warnings()
                descriptor = build_descriptor(fixture, payload)
                seam.assert_matches(self, seam.jsonable(descriptor),
                                    payload["descriptor"])
                self.assertEqual(m.get_warnings(), payload["warnings"])


class TestWalkSemantics(unittest.TestCase):
    def test_paint_order_and_layers(self):
        # zorder: three overlapping rects, last one on top; the descriptor
        # children are in paint order bottom to top.
        with open(os.path.join(WALK_DIR, "zorder.json"), encoding="utf-8") as handle:
            payload = json.load(handle)
        seam.reset_warnings()
        descriptor = build_descriptor("zorder", payload)
        names = [child["name"] for child in descriptor["children"]]
        self.assertEqual(names, ["Path_1", "Path_2", "Path_3"])

    def test_hole_subtract_uses_minus_blend_in_a_fill_layer(self):
        with open(os.path.join(WALK_DIR, "hole_evenodd.json"), encoding="utf-8") as handle:
            payload = json.load(handle)
        seam.reset_warnings()
        descriptor = build_descriptor("hole_evenodd", payload)
        container = descriptor["children"][0]
        self.assertEqual(container["kind"], "layer")
        self.assertTrue(container["name"].endswith("_Fill"))
        blends = [child["blend"] for child in container["children"]]
        self.assertIn(m._HOLE_BLEND_MODE, blends)
        self.assertIn(0.0, blends)

    def test_stroke_spline_marks_open_width(self):
        with open(os.path.join(WALK_DIR, "stroke_spline.json"), encoding="utf-8") as handle:
            payload = json.load(handle)
        seam.reset_warnings()
        descriptor = build_descriptor("stroke_spline", payload)
        widths = [child.get("open_width")
                  for layer in descriptor["children"]
                  if layer["kind"] == "layer"
                  for child in layer["children"]]
        self.assertTrue(any(width is not None and width > 0 for width in widths))


if __name__ == "__main__":
    unittest.main()
