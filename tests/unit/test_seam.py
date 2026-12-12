"""The seam itself: the stub must let pure code run and stop adapter calls."""

import sys
import unittest

import seam

m = seam.converter


class TestSeam(unittest.TestCase):
    def test_converter_is_the_real_module(self):
        self.assertTrue(m.__file__.endswith("db_svg2roto.py"))

    def test_stub_rotopaint_exists(self):
        self.assertIn("nuke.rotopaint", sys.modules)

    def test_adapter_calls_fail_loudly(self):
        # svg_to_nuke_roto() without a path opens the file dialog first.
        with self.assertRaises(AssertionError):
            m.svg_to_nuke_roto()

    def test_warnings_collect_and_deduplicate(self):
        seam.reset_warnings()
        m._warn("unit seam probe")
        m._warn("unit seam probe")
        self.assertEqual(m.get_warnings(), ["unit seam probe"])
        seam.reset_warnings()
        self.assertEqual(m.get_warnings(), [])


if __name__ == "__main__":
    unittest.main()
