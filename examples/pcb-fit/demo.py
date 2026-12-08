"""Reproduce the three static-fit outcomes with the original check.py CLI."""
import argparse
from math import isclose
from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
MODELS = HERE / "models"
DEFAULT_SKILL = HERE.parents[1] / "skills" / "cad-modeling-standards"
CASES = [
    ("tight", "FAIL", 1, "volume_mm3", 19.2),
    ("touch", "REVIEW", 2, "minimum_distance_mm", 0.0),
    ("clear", "PASS", 0, "minimum_distance_mm", 0.3),
]


def check_series(scripts, fmt):
    for name, expected, code, field, value in CASES:
        check = scripts / "check.py"
        files = [MODELS / f"{part}.{fmt}" for part in (name, "board")]
        result = subprocess.run(
            [sys.executable, "-B", str(check), *map(str, files)],
            text=True, capture_output=True, timeout=120,
        )
        lines = result.stdout.splitlines()
        pair = next((line for line in lines if " <> " in line), "")
        ok = (result.returncode == code and pair.startswith(expected + " ")
              and any(line.startswith(f"RESULT {expected} ") for line in lines))
        if fmt == "step":
            found = re.search(rf"\b{field}=([-+0-9.eE]+)", pair)
            ok = ok and bool(found) and isclose(float(found[1]), value, abs_tol=1e-6)
        if not ok:
            raise SystemExit(f"Unexpected {fmt} result for {name} (expected {expected})\n"
                             + result.stdout + result.stderr)
        print(pair, flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--skill-root", type=Path, default=DEFAULT_SKILL, help="Folder containing scripts/check.py")
    p.add_argument("--step", action="store_true", help="Also verify STEP metrics with build123d or CadQuery")
    p.add_argument("--views", action="store_true", help="Render the clear case with Matplotlib")
    opts = p.parse_args()
    scripts = opts.skill_root.resolve() / "scripts"
    if not (scripts / "check.py").is_file():
        p.error("Provide --skill-root pointing to the cad-modeling-standards directory")
    check_series(scripts, "stl")
    if opts.step:
        check_series(scripts, "step")
    if opts.views:
        for filename, extra in [("assembly.png", []), ("section.png", ["--section", "y=0"])]:
            subprocess.run(
                [sys.executable, "-B", str(scripts / "render_views.py"),
                 str(MODELS / "clear.stl"), str(MODELS / "board.stl"),
                 "--out", str(HERE / "assets" / filename), *extra],
                check=True, timeout=120,
            )
    print("All expected results reproduced. Static interference only.")


if __name__ == "__main__":
    main()
