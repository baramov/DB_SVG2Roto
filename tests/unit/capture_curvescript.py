"""Capture raw curves serialisation for the offline rewrite tests.

    Nuke17.0 -t -q tests/unit/capture_curvescript.py

Writes tests/unit/data/curvescript/<fixture>.json holding the curves knob
script BEFORE _rewrite_curves touches it, plus the open_shapes map the
converter passed. The expected rewritten strings are computed offline by
capture_golden.py, so the golden pair is always produced by the current code.

Re-run only when the fixtures change, and review the diff: these strings are
the characterisation baseline for the serialisation surgery.
"""

import json
import os
import sys

sys.dont_write_bytecode = True

import nuke  # noqa: F401  (real Nuke, required)

UNIT_DIR = os.path.dirname(os.path.abspath(__file__))
TESTS_DIR = os.path.dirname(UNIT_DIR)
if TESTS_DIR not in sys.path:
    sys.path.insert(0, TESTS_DIR)

import nuke_checks

# Representative trees: plain shapes, minus-blend holes, banded contours,
# open splines, stroke outlines, nested groups with transforms, paint order,
# and a file that also produces warnings.
CASES = [
    "basic_shapes",
    "hole_evenodd",
    "backdrop_contour",
    "stroke_spline",
    "strokes",
    "transform_use_css",
    "zorder",
    "stress",
]


def main():
    out_dir = os.path.join(UNIT_DIR, "data", "curvescript")
    os.makedirs(out_dir, exist_ok=True)

    module = nuke_checks.db_svg2roto
    original = module._normalise_feather_curves
    captured = {}

    def spy(knob, open_shapes=None):
        captured["raw"] = knob.toScript(False)
        captured["open_shapes"] = dict(open_shapes or {})
        original(knob, open_shapes)

    module._normalise_feather_curves = spy
    try:
        for name in CASES:
            case = nuke_checks.CASES[name]
            width, height = case["format"]
            nuke_checks.reset_scene(width, height)
            options = dict(case.get("options", {}))
            options.setdefault("fit_mode", "none")
            svg_path = os.path.join(nuke_checks.SVG_DIR, name + ".svg")
            captured.clear()
            nuke_checks.convert(svg_path, options)
            if "raw" not in captured:
                print("MISS %s: normalisation was never reached" % name, flush=True)
                return 2
            payload = {"raw": captured["raw"],
                       "open_shapes": captured["open_shapes"]}
            with open(os.path.join(out_dir, name + ".json"), "w",
                      encoding="utf-8") as handle:
                json.dump(payload, handle, indent=1)
            print("captured %s (%d bytes, %d open shapes)"
                  % (name, len(payload["raw"]), len(payload["open_shapes"])),
                  flush=True)
    finally:
        module._normalise_feather_curves = original
    return 0


if __name__ == "__main__":
    sys.exit(main())
