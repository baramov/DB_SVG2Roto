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
        # Probe the stub guards directly: calling svg_to_nuke_roto here would
        # map every mutant of the orchestrator to a test that only reaches
        # the first line.
        stub = sys.modules["nuke"]
        if not getattr(stub, "__is_stub__", False):
            self.skipTest("real nuke present")
        with self.assertRaises(AssertionError):
            stub.getFilename("Select an SVG file", "*.svg")
        with self.assertRaises(AssertionError):
            stub.createNode("Roto")

    def test_warnings_collect_and_deduplicate(self):
        seam.reset_warnings()
        m._warn("unit seam probe")
        m._warn("unit seam probe")
        self.assertEqual(m.get_warnings(), ["unit seam probe"])
        seam.reset_warnings()
        self.assertEqual(m.get_warnings(), [])

    def test_warn_emits_prefixed_console_message(self):
        stub = sys.modules["nuke"]
        if not getattr(stub, "__is_stub__", False):
            self.skipTest("real nuke present")
        seam.reset_warnings()
        del stub.warning_log[:]
        m._warn("probe message")
        self.assertEqual(stub.warning_log, ["DB SVG2Roto: probe message"])
        seam.reset_warnings()


if __name__ == "__main__":
    unittest.main()
