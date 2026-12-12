"""Discover, look up, verify, sweep, render, package or audit CAD exports in mm."""
import argparse
from importlib import util as importlib_util
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import NamedTemporaryFile, TemporaryDirectory


SCRIPTS = Path(__file__).resolve().parent
COMMANDS = {"env": "detect_env.py", "std": "lookup_std.py", "verify": "check.py",
            "motion": "check_motion.py", "render": "render_views.py", "sw": "sw_bridge.py"}
EXIT_CODES = {"PASS": 0, "FAIL": 1, "REVIEW": 2}
SEVERITY = {"PASS": 0, "REVIEW": 1, "FAIL": 2}
VERIFY_OPTIONS = ("process", "material", "measure_wall", "wall", "wall_samples",
                  "width", "loaded", "z_tension", "corner", "fit", "obstacle")
MOTION_OPTIONS = ("motion_fixed", "motion_moving", "joint", "axis", "origin", "range", "steps", "allow_contact")
REEXEC_ENV = "CAD_HARNESS_REEXEC"
STEP_SUFFIXES = (".step", ".stp")
STEP_BACKEND_HINT = "STEP needs optional build123d or cadquery"


def script_command(script, argv, executable=None):
    return [executable or sys.executable, "-B", str(SCRIPTS / script), *argv]


def has_step_inputs(paths):
    return any(Path(path).suffix.lower() in STEP_SUFFIXES for path in paths)


def current_has_step_backend():
    return any(importlib_util.find_spec(name) is not None for name in ("build123d", "cadquery"))


def cached_cad_executable():
    """Return a validated standalone CAD interpreter from env_cache.json if distinct from sys.executable."""
    if os.environ.get(REEXEC_ENV) == "1":
        return None
    override = os.environ.get("CAD_STANDARDS_ENV_CACHE")
    if override:
        path = Path(override).expanduser().resolve()
    else:
        local = os.environ.get("LOCALAPPDATA") if os.name == "nt" else None
        base = Path(local) if local else Path.home() / ".config"
        path = (base / "cad-modeling-standards" / "env_cache.json").resolve()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        candidate = data.get("python_env", {}).get("cad_executable")
    except (OSError, ValueError, AttributeError):
        return None
    if not isinstance(candidate, str) or not candidate:
        return None
    target = Path(candidate)
    if not target.is_file() or any("freecad" in part.casefold() for part in target.parts):
        return None
    if os.path.normcase(os.path.abspath(candidate)) == os.path.normcase(os.path.abspath(sys.executable)):
        return None
    return candidate


def select_step_python(paths):
    if not has_step_inputs(paths) or current_has_step_backend():
        return None
    return cached_cad_executable()


def child_env(forwarded):
    if not forwarded:
        return None
    return {**os.environ, REEXEC_ENV: "1"}


def audit_args(argv):
    parser = argparse.ArgumentParser(prog="harness.py audit", description="Audit exported parts in common mm coordinates.",
                                     allow_abbrev=False)
    parser.add_argument("files", nargs="+", type=Path, help="static check inputs; list these before motion options")
    static = parser.add_argument_group("static check (check.py options)")
    static.add_argument("--process", choices=("FDM", "CNC"))
    static.add_argument("--material")
    static.add_argument("--measure-wall", action="store_true")
    static.add_argument("--wall", metavar="MM")
    static.add_argument("--wall-samples", metavar="N")
    static.add_argument("--width", metavar="MM")
    static.add_argument("--loaded", action="store_true")
    static.add_argument("--z-tension", action="store_true")
    static.add_argument("--corner", nargs=2, metavar=("INNER_R", "TOOL_R"))
    static.add_argument("--fit", nargs=3, metavar=("HOLE_MIN", "SHAFT_MAX", "C_REQUIRED"))
    static.add_argument("--obstacle", nargs="+", action="extend", default=[], metavar="FILE",
                        help="read-only reference parts (may be multi-solid) for design-vs-obstacle interference")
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
    output.add_argument("--palette", choices=("semantic", "indexed"), default="semantic",
                        help="color palette for STL views (default: semantic)")
    output.add_argument("--clean", action=argparse.BooleanOptionalAction, default=True,
                        help="use the clean presentation layout for the four-view PNG (default: enabled)")
    output.add_argument("--json", action="store_true", help="print the audit JSON report to stdout")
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
        if value is None or value is False or value == []:
            continue
        flag = "--" + name.removeprefix("motion_").replace("_", "-")
        if value is True:
            argv.append(flag)
        elif isinstance(value, list):
            argv.extend([flag, *map(str, value)])
        else:
            argv.append(f"{flag}={value}")
    return argv


def capture(script, argv, executable=None):
    return subprocess.run(script_command(script, argv, executable=executable),
                          env=child_env(executable is not None),
                          capture_output=True, text=True, errors="replace")


def check_report(script, argv, executable=None):
    try:
        proc = capture(script, ["--json", *argv], executable=executable)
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


def motion_report(args, executable=None):
    if not any(getattr(args, name) for name in MOTION_OPTIONS):
        return None
    return check_report(COMMANDS["motion"], forward_options(args, MOTION_OPTIONS), executable=executable)


def render_image(files, path, *, palette, clean=False, section=None):
    options = ["--palette", palette]
    if clean:
        options.append("--clean")
    if section is not None:
        options.append(f"--section={section}")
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
    all_files = [*args.files, *(Path(item) for item in args.obstacle)]
    stls = [str(path) for path in all_files if path.suffix.lower() == ".stl"]
    reports = {}
    if args.out_dir is not None and stls:
        reports["four_view"] = render_image(stls, directory / "assembly_4view.png",
                                            palette=args.palette, clean=args.clean)
        if args.section is not None:
            reports["section"] = render_image(stls, directory / "assembly_section.png",
                                              palette=args.palette, section=args.section)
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


def is_backend_skipped(static, motion):
    if static.get("backend_skipped"):
        return True
    if motion and motion.get("backend_skipped"):
        return True
    if any(STEP_BACKEND_HINT in record.get("detail", "") for record in static.get("checks", [])):
        return True
    if motion and any(STEP_BACKEND_HINT in item.get("detail", "") for item in motion.get("diagnostics", [])):
        return True
    return False


def audit(argv):
    args = audit_args(argv)
    directory = args.out_dir if args.out_dir is not None else Path(".")
    path = directory / "audit_report.json"
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        print(f"AUDIT REVIEW | cannot create output directory: {exc}", file=sys.stderr)
        return EXIT_CODES["REVIEW"]

    static_inputs = [*args.files, *(Path(item) for item in args.obstacle)]
    static_python = select_step_python(static_inputs)
    static = check_report(COMMANDS["verify"],
                          [*forward_options(args, VERIFY_OPTIONS), "--", *map(str, args.files)],
                          executable=static_python)
    motion_inputs = [*(args.motion_fixed or ()), *(args.motion_moving or ())]
    motion_python = select_step_python(motion_inputs)
    motion = motion_report(args, executable=motion_python)
    render = render_reports(args, directory)
    statuses = {"static": static["status"]}
    if motion is not None:
        statuses["motion"] = motion["status"]
    statuses.update((name, report["status"]) for name, report in render.items())
    overall = max(statuses.values(), key=SEVERITY.__getitem__)
    backend_skipped = is_backend_skipped(static, motion)
    outputs = {name: report["path"] for name, report in render.items() if "path" in report}
    report = {"schema_version": 1, "overall_status": overall, "exit_code": EXIT_CODES[overall],
              "backend_skipped": backend_skipped,
              "cad_executable": static_python or motion_python,
              "static": static, "motion": motion, "render": render, "outputs": outputs}
    summary = " | ".join(f"{name}={status}" for name, status in statuses.items())
    if backend_skipped:
        summary = f"BACKEND_SKIPPED | {summary}"
    try:
        write_report(path, report)
    except (OSError, ValueError) as exc:
        overall = max((overall, "REVIEW"), key=SEVERITY.__getitem__)
        report["overall_status"] = overall
        report["exit_code"] = EXIT_CODES[overall]
        print(f"AUDIT {overall} | {summary} | cannot write report: {exc}", file=sys.stderr)
    else:
        if args.json:
            print(json.dumps(report, indent=2, allow_nan=False))
        else:
            print(f"AUDIT {overall} | {summary} | report={path}")
        if backend_skipped:
            print("WARNING BACKEND_SKIPPED: STEP inputs were not geometry-checked because no build123d/cadquery interpreter was available.",
                  file=sys.stderr)
    return EXIT_CODES[overall]


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] in COMMANDS:
        command = argv[0]
        rest = argv[1:]
        executable = None
        if command in ("verify", "motion") and "--help" not in rest and "-h" not in rest:
            executable = select_step_python(rest)
        return subprocess.call(script_command(COMMANDS[command], rest, executable=executable),
                               env=child_env(executable is not None))
    if argv and argv[0] == "audit":
        return audit(argv[1:])
    parser = argparse.ArgumentParser(description=__doc__, usage="%(prog)s {env,std,verify,motion,render,sw,audit} ...",
                                     epilog="Run any subcommand with --help for its options.")
    parser.parse_args(argv)
    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
