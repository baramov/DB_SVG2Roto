"""Capture the descriptor tree of every fixture for the offline walk tests.

    Nuke17.0 -t -q tests/unit/capture_walk.py

Spies on _materialize to record the descriptor tree the walk builds, before
any Nuke object is created. Writes tests/unit/data/walk/<fixture>.json with
the format, the converter options and the tree. Re-run only when fixtures
change; review the diff.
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


def jsonable(value):
    if isinstance(value, dict):
        return {key: jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonable(item) for item in value]
    return value


def main():
    rebaseline = "--rebaseline" in sys.argv
    out_dir = os.path.join(UNIT_DIR, "data", "walk")
    os.makedirs(out_dir, exist_ok=True)

    module = nuke_checks.db_svg2roto
    original = module._materialize
    captured = {}

    def spy(descriptor, parent_layer, curves_knob, open_shapes):
        # _materialize recurses into layer children through the module global,
        # so the spy fires again for every nested layer: keep the FIRST call,
        # which is the root descriptor.
        if "descriptor" not in captured:
            captured["descriptor"] = jsonable(descriptor)
        original(descriptor, parent_layer, curves_knob, open_shapes)

    module._materialize = spy
    try:
        for name in sorted(nuke_checks.CASES):
            case = nuke_checks.CASES[name]
            width, height = case["format"]
            nuke_checks.reset_scene(width, height)
            options = dict(case.get("options", {}))
            options.setdefault("fit_mode", "none")
            svg_path = os.path.join(nuke_checks.SVG_DIR, name + ".svg")
            captured.clear()
            nuke_checks.convert(svg_path, options)
            if "descriptor" not in captured:
                print("MISS %s: materialize was never reached" % name, flush=True)
                return 2
            payload = {"format": [width, height], "options": options,
                       "descriptor": captured["descriptor"],
                       "warnings": nuke_checks.db_svg2roto.get_warnings()}
            out_path = os.path.join(out_dir, name + ".json")
            if os.path.isfile(out_path) and not rebaseline:
                # The descriptor baseline was captured pre-refactoring; a
                # re-capture must reproduce it exactly, only adding fields.
                # --rebaseline is for deliberate behaviour changes only.
                with open(out_path, encoding="utf-8") as handle:
                    previous = json.load(handle)
                if previous["descriptor"] != payload["descriptor"]:
                    print("MISS %s: descriptor drifted from the baseline" % name,
                          flush=True)
                    return 2
            with open(out_path, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, indent=1, sort_keys=True)
            print("captured %s" % name, flush=True)
    finally:
        module._materialize = original
    return 0


if __name__ == "__main__":
    sys.exit(main())
