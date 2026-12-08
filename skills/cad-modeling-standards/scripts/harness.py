"""Discover, look up, verify, sweep, render or audit CAD exports in mm."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import NamedTemporaryFile, TemporaryDirectory


SCRIPTS = Path(__file__).resolve().parent
COMMANDS = {"env": "detect_env.py", "std": "lookup_std.py", "verify": "check.py",
            "motion": "check_motion.py", "render": "render_views.py"}
EXIT_CODES = {"PASS": 0, "FAIL": 1, "REVIEW": 2}
SEVERITY = {"PASS": 0, "REVIEW": 1, "FAIL": 2}
VERIFY_OPTIONS = ("process", "material", "measure_wall", "wall", "width", "loaded", "z_tension", "corner", "fit")
MOTION_OPTIONS = ("motion_fixed", "motion_moving", "joint", "axis", "origin", "range", "steps", "allow_contact")


def script_command(script, argv):
    return [sys.executable, "-B", str(SCRIPTS / script), *argv]


def audit_args(argv):
    parser = argparse.ArgumentParser(prog="harness.py audit", description="Audit exported parts in common mm coordinates.",
                                     allow_abbrev=False)
    parser.add_argument("files", nargs="+", type=Path, help="static check inputs; list these before motion options")
    static = parser.add_argument_group("static check (check.py options)")
    static.add_argument("--process", choices=("FDM", "CNC"))
    static.add_argument("--material")
    static.add_argument("--measure-wall", action="store_true")
    static.add_argument("--wall", metavar="MM")
    static.add_argument("--width", metavar="MM")
    static.add_argument("--loaded", action="store_true")
    static.add_argument("--z-tension", action="store_true")
    static.add_argument("--corner", nargs=2, metavar=("INNER_R", "TOOL_R"))
    static.add_argument("--fit", nargs=3, metavar=("HOLE_MIN", "SHAFT_MAX", "C_REQUIRED"))
    motion = parser.add_argument_group("motion sweep")
    motion.add_argument("--motion-fixed", nargs="+", metavar="FILE")
    motion.add_argument("--motion-moving", nargs="+", metavar="FILE")
    motion.add_argument("--joint", choices=("rotate", "translate"))
    motion.add_argument("--axis", metavar="X,Y,Z")
    motion.add_argument("--origin", metavar="X,Y,Z")
    motion.add_argument("--range", metavar="START,END")
    motion.add_argument("--steps", metavar="N")
    motion.add_argument("--allow-contact", action="store_true")
    output = parser.add_argument_group("report and STL views")
    output.add_argument("--out-dir", type=Path, help="write report and STL views here (default: report in cwd)")
    output.add_argument("--section", metavar="AXIS=MM", help="also render a clipped view; requires --out-dir and STL")
    # argparse can mistake a negative vector or a clipping direction for a flag.
    argv = list(argv)
    for index in range(len(argv) - 1, 0, -1):
        if (argv[index - 1] in ("--axis", "--origin", "--range", "--section")
                and argv[index].startswith("-") and not argv[index].startswith("--")):
            argv[index - 1:index + 1] = ["=".join(argv[index - 1:index + 1])]
    return parser.parse_args(argv)


def forward_options(args, names):
    argv = []
    for name in names:
        value = getattr(args, name)
        if value is None or value is False:
            continue
        flag = "--" + name.removeprefix("motion_").replace("_", "-")
        if value is True:
            argv.append(flag)
        elif isinstance(value, list):
            argv.extend([flag, *value])
        else:
            argv.append(f"{flag}={value}")
    return argv


def capture(script, argv):
    return subprocess.run(script_command(script, argv), capture_output=True, text=True, errors="replace")


def check_report(script, argv):
    try:
        proc = capture(script, ["--json", *argv])
        report = json.loads(proc.stdout)
        if (isinstance(report, dict) and report.get("schema_version") == 1
                and EXIT_CODES.get(report.get("status")) == proc.returncode == report.get("exit_code")):
            if proc.stderr.strip():
                return {**report, "stderr": proc.stderr.strip()}
            return report
        detail = f"Invalid report or exit code ({proc.returncode})"
    except (OSError, ValueError, TypeError) as exc:
        detail = str(exc)
    if "proc" in locals() and (stderr := proc.stderr.strip()):
        detail = f"{detail}: {stderr}"
    return {"status": "REVIEW", "detail": f"{script}: {detail}"}


def motion_report(args):
    if not any(getattr(args, name) for name in MOTION_OPTIONS):
        return None
    return check_report(COMMANDS["motion"], forward_options(args, MOTION_OPTIONS))


def render_image(files, path, section=None):
    options = [f"--section={section}"] if section is not None else []
    try:
        with TemporaryDirectory(dir=path.parent, prefix=".audit-render-") as temporary:
            output = Path(temporary) / path.name
            proc = capture(COMMANDS["render"], ["--out", str(output), *options, "--", *files])
            if proc.returncode == 0 and output.is_file():
                output.replace(path)
                return {"status": "PASS", "path": str(path)}
            detail = proc.stderr.strip() or f"Renderer returned {proc.returncode} without a usable PNG"
            return {"status": "FAIL" if proc.returncode == 1 else "REVIEW", "detail": detail}
    except OSError as exc:
        return {"status": "REVIEW", "detail": str(exc)}


def render_reports(args, directory):
    stls = [str(path) for path in args.files if path.suffix.lower() == ".stl"]
    reports = {}
    if args.out_dir is not None and stls:
        reports["four_view"] = render_image(stls, directory / "assembly_4view.png")
        if args.section is not None:
            reports["section"] = render_image(stls, directory / "assembly_section.png", args.section)
    elif args.section is not None:
        reports["section"] = {"status": "REVIEW", "detail": "A section requires --out-dir and an STL input"}
    return reports


def write_report(path, report):
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False,
                                prefix=".audit-report-") as stream:
            temporary = Path(stream.name)
            json.dump(report, stream, indent=2, allow_nan=False)
            stream.write("\n")
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def audit(argv):
    args = audit_args(argv)
    directory = args.out_dir if args.out_dir is not None else Path(".")
    path = directory / "audit_report.json"
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        print(f"AUDIT REVIEW | cannot create output directory: {exc}", file=sys.stderr)
        return EXIT_CODES["REVIEW"]

    static = check_report(COMMANDS["verify"], [*forward_options(args, VERIFY_OPTIONS), "--", *map(str, args.files)])
    motion = motion_report(args)
    render = render_reports(args, directory)
    statuses = {"static": static["status"]}
    if motion is not None:
        statuses["motion"] = motion["status"]
    statuses.update((name, report["status"]) for name, report in render.items())
    overall = max(statuses.values(), key=SEVERITY.__getitem__)
    outputs = {name: report["path"] for name, report in render.items() if "path" in report}
    report = {"schema_version": 1, "overall_status": overall, "exit_code": EXIT_CODES[overall],
              "static": static, "motion": motion, "render": render, "outputs": outputs}
    summary = " | ".join(f"{name}={status}" for name, status in statuses.items())
    try:
        write_report(path, report)
    except (OSError, ValueError) as exc:
        overall = max((overall, "REVIEW"), key=SEVERITY.__getitem__)
        print(f"AUDIT {overall} | {summary} | cannot write report: {exc}", file=sys.stderr)
    else:
        print(f"AUDIT {overall} | {summary} | report={path}")
    return EXIT_CODES[overall]


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] in COMMANDS:
        return subprocess.call(script_command(COMMANDS[argv[0]], argv[1:]))
    if argv and argv[0] == "audit":
        return audit(argv[1:])
    parser = argparse.ArgumentParser(description=__doc__, usage="%(prog)s {env,std,verify,motion,render,audit} ...",
                                     epilog="Run any subcommand with --help for its options.")
    parser.parse_args(argv)
    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
