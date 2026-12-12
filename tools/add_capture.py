#!/usr/bin/env python3
"""
Turn a screen saved with F8 (Control Panel: "save the screen for tests") into a test.

    tools/add_capture.py ~/.local/share/brahmin/captures/20261127-201502.png pay_caps_no_selected

copies the picture to tests/frames/<name>.png and lists what the bot read on it in tests/frames/expected.json.
Then correct the values the bot got wrong in expected.json: that is the bug, and the test fails until it's fixed.
"""
import json
import os
import shutil
import sys

# The repository, its test frames, and what each frame should read as.
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FRAMES = os.path.join(ROOT, "tests", "frames")
EXPECTED = os.path.join(FRAMES, "expected.json")


def add(png, name=None, frames=FRAMES):
    """Copy the capture into `frames` and list its readings in expected.json. Returns (file name, readings).

    Readings that failed ("error: ...") are left out. Exits when the capture is unusable or the name is taken.
    """
    name = (name or os.path.splitext(os.path.basename(png))[0]).removesuffix(".png") + ".png"
    side = os.path.splitext(png)[0] + ".json"
    with open(side, encoding="utf-8") as f:
        info = json.load(f)
    if info.get("problem"):
        raise SystemExit(f"Not usable as a test: {info['problem']}")
    readings = {k: v for k, v in info.get("readings", {}).items()
                if not (isinstance(v, str) and v.startswith("error:"))}
    expected_path = os.path.join(frames, "expected.json")
    with open(expected_path, encoding="utf-8") as f:
        expected = json.load(f)
    if name in expected:
        raise SystemExit(f"tests/frames/{name} is already listed; pick another name.")
    shutil.copyfile(png, os.path.join(frames, name))
    expected[name] = readings
    with open(expected_path, "w", encoding="utf-8") as f:
        json.dump(dict(sorted(expected.items())), f, indent=2)
        f.write("\n")
    return name, readings


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    name, readings = add(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None)
    print(f"Added tests/frames/{name}. The bot read:")
    for k, v in readings.items():
        print(f"  {k}: {json.dumps(v)}")
    print("Correct what it got wrong in tests/frames/expected.json, then run tools/check.py.")
