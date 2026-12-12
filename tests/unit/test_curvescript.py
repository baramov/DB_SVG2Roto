"""Characterisation of the curves-knob serialisation rewrite.

The golden pairs are real Nuke serialisations (captured once under Nuke 17 by
capture_curvescript.py) rewritten by the CURRENT code. This is the safety net
for the riskiest function in the converter: unbalanced braces here used to
SIGSEGV Nuke on reload. Comparison is byte-exact — string surgery has no
tolerance budget.
"""

import json
import os
import unittest

import seam

m = seam.converter
CURVE_DIR = os.path.join(seam.DATA_DIR, "curvescript")


def payloads():
    for file_name in sorted(os.listdir(CURVE_DIR)):
        if file_name.endswith(".json"):
            with open(os.path.join(CURVE_DIR, file_name), encoding="utf-8") as handle:
                yield file_name, json.load(handle)


class TestRewriteGolden(unittest.TestCase):
    def test_closed(self):
        for name, payload in payloads():
            with self.subTest(name):
                self.assertEqual(m._rewrite_curves(payload["raw"]),
                                 payload["expected_closed"])

    def test_open(self):
        for name, payload in payloads():
            with self.subTest(name):
                self.assertEqual(
                    m._rewrite_curves(payload["raw"], payload["open_shapes"]),
                    payload["expected_open"])

    def test_structural_invariants(self):
        for name, payload in payloads():
            for variant in ("expected_closed", "expected_open"):
                text = payload[variant]
                with self.subTest(name, variant=variant):
                    self.assertEqual(text.count("{"), text.count("}"),
                                     "unbalanced braces")
                    self.assertIn("idem", text)
                    self.assertIn("{px", text)
                    # One main curve per shape: the empty feather curve is gone.
                    self.assertEqual(text.count("{cc"),
                                     text.count("{curvegroup "))

    def test_open_spline_invariants(self):
        for name, payload in payloads():
            if not payload["open_shapes"]:
                continue
            text = payload["expected_open"]
            with self.subTest(name):
                self.assertIn("{px 1", text)
                self.assertIn("osbe 0 osee 0", text)
                self.assertIn("{{a osw {{1 1}} osf {{1 0}}}", text)
                for shape_name in payload["open_shapes"]:
                    header = "{curvegroup %s " % shape_name
                    start = text.index(header) + len(header)
                    flags = int(text[start:text.index(" ", start)])
                    self.assertTrue(flags & m._OPEN_SPLINE_FLAG,
                                    "group open bit missing on %s" % shape_name)


class TestBraceEnd(unittest.TestCase):
    def test_nested(self):
        self.assertEqual(m._brace_end("{a{b}c}", 0), 7)

    def test_offset_start(self):
        self.assertEqual(m._brace_end("x{a}", 1), 4)

    def test_unbalanced_runs_to_end(self):
        self.assertEqual(m._brace_end("{a", 0), 2)

    def test_empty(self):
        self.assertEqual(m._brace_end("", 0), 0)


class TestRewriteEdgeCases(unittest.TestCase):
    def test_no_curvegroup_is_untouched(self):
        text = "{root {layer foo}}"
        self.assertEqual(m._rewrite_curves(text), text)

    def test_empty_text(self):
        self.assertEqual(m._rewrite_curves(""), "")

    def test_empty_point_list_keeps_the_group(self):
        # A curvegroup whose main curve has no point entries: the point list
        # is left alone, the feather still collapses, braces stay balanced.
        text = ("{curvegroup S 512 bezier\n"
                "{{cc\n{f 8192}\n{p {}}}\n"
                "{cc\n{f 8192}\n{p {}}}}\n"
                "{tx {a opc 1}}}")
        out = m._rewrite_curves(text)
        self.assertEqual(out.count("{"), out.count("}"))
        self.assertIn("idem", out)
        self.assertIn("{p {}}", out)

    def test_short_point_entries_are_skipped(self):
        text = ("{curvegroup S 512 bezier\n"
                "{{cc\n{f 8192}\n{p x41880000\n{1}\n{2 3}\n{4 5}\n{6 7}}} idem}\n"
                "{tx {a opc 1}}}")
        out = m._rewrite_curves(text)
        self.assertEqual(out.count("{"), out.count("}"))
        # The one-token entry is dropped, the pairs are normalised.
        self.assertNotIn("{1}\n", out)
        self.assertIn("{2 3}", out)


if __name__ == "__main__":
    unittest.main()
