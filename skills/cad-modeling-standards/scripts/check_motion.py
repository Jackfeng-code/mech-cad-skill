"""Sample a single rigid joint for moving-to-fixed STL/STEP interference."""
import argparse
from contextlib import nullcontext
import json
from math import hypot, isfinite, radians, remainder, sin
from pathlib import Path
import sys

from check import (EXIT_CODES, FAIL, PASS, REVIEW, STEP_BACKEND_HINT, backend_diagnostics, json_metric,
                   load, load_obstacle, np, pair, resolve_input)


SEVERITY = {PASS: 0, REVIEW: 1, FAIL: 2}
LIMITATION = "Discrete poses only; collisions between adjacent samples can be missed."
OUT_OF_SCOPE = ("between_samples", "fixed_internal_pairs", "moving_internal_pairs")
# These are the contact branches of check.pair. Ambiguous STL and solver
# diagnostics are deliberately excluded from the contact waiver.
CONTACT_REASONS = {"AABB contact or near contact", "convex contact or near contact"}


class MotionParser(argparse.ArgumentParser):
    def error(self, message):
        raise argparse.ArgumentError(None, message)


def numbers(value, count):
    try:
        values = tuple(map(float, value.split(",")))
        if len(values) == count and all(map(isfinite, values)):
            return values
    except ValueError:
        pass
    raise argparse.ArgumentTypeError(f"expected {count} finite comma-separated numbers")


def sample_count(value):
    try:
        count = int(value)
        if count >= 2:
            return count
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("expected an integer >= 2")


def parse_args(argv):
    argv = list(argv)
    # argparse otherwise mistakes a negative CSV value for an option.
    for i in range(len(argv) - 1, 0, -1):
        if (argv[i - 1] in ("--axis", "--origin", "--range")
                and argv[i].startswith("-") and not argv[i].startswith("--")):
            argv[i - 1:i + 1] = [f"{argv[i - 1]}={argv[i]}"]
    parser = MotionParser(description=__doc__, epilog=LIMITATION, allow_abbrev=False)
    parser.add_argument("--fixed", required=True, nargs="+", type=Path, help="stationary STL/STEP parts")
    parser.add_argument("--moving", required=True, nargs="+", type=Path, help="STL/STEP parts that move together")
    parser.add_argument("--joint", required=True, choices=("rotate", "translate"))
    parser.add_argument("--axis", required=True, metavar="X,Y,Z", type=lambda value: numbers(value, 3))
    parser.add_argument("--origin", default=(0.0, 0.0, 0.0), metavar="X,Y,Z",
                        type=lambda value: numbers(value, 3), help="rotation pivot in mm")
    parser.add_argument("--range", required=True, metavar="START,END", type=lambda value: numbers(value, 2),
                        help="absolute angles in deg or travel in mm from the input pose")
    parser.add_argument("--steps", type=sample_count, default=11, help="sample count including both endpoints (default: 11)")
    parser.add_argument("--allow-contact", action="store_true", help="accept resolved contact or near contact")
    parser.add_argument("--json", action="store_true", help="write one JSON report to stdout")
    return parser.parse_args(argv)


MULTI_SOLID_HINTS = ("expected one valid STEP solid per file", "multiple disconnected shells", "export one solid per STL")


def load_group(paths, group, report, checked, unchecked):
    parts = []
    for i, path in enumerate(paths, 1):
        label = f"{i}:{path.name}"
        key = f"geometry_{group}_{i}"
        resolved = resolve_input(path)
        try:
            part = load(resolved, fdm=False)
        except ValueError as exc:
            if any(hint in str(exc) for hint in MULTI_SOLID_HINTS):
                try:
                    part = load_obstacle(resolved)
                except Exception as obs_exc:
                    is_skipped = STEP_BACKEND_HINT in str(obs_exc)
                    if is_skipped:
                        report["backend_skipped"] = True
                    prefix = "BACKEND_SKIPPED: " if is_skipped else ""
                    report["diagnostics"].append({"target": f"{group}:{label}", "detail": f"{prefix}{obs_exc}"})
                    unchecked.add(key)
                    part = None
                else:
                    checked.add(key)
                    if part[4]:
                        report["diagnostics"].append({"target": f"{group}:{label}", "detail": part[3]})
            else:
                report["diagnostics"].append({"target": f"{group}:{label}", "detail": str(exc)})
                unchecked.add(key)
                part = None
        except Exception as exc:  # Invalid input or unavailable optional backend.
            is_skipped = STEP_BACKEND_HINT in str(exc)
            if is_skipped:
                report["backend_skipped"] = True
            prefix = "BACKEND_SKIPPED: " if is_skipped else ""
            report["diagnostics"].append({"target": f"{group}:{label}", "detail": f"{prefix}{exc}"})
            unchecked.add(key)
            part = None
        else:
            checked.add(key)
        parts.append((i, label, part))
    return parts


def joint_transform(joint, axis, origin, value):
    if joint == "translate":
        return np.eye(3), axis * value
    angle = radians(remainder(value, 360))
    x, y, z = axis
    skew = np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]])
    change = sin(angle) * skew + 2 * sin(angle / 2) ** 2 * (np.outer(axis, axis) - np.eye(3))
    # A point p moves to R(p - origin) + origin.
    return np.eye(3) + change, -(change @ origin)


def transform_step(shape, rotation, offset):
    # Both supported importers expose the same OCCT solids used by check.pair.
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.gp import gp_Trsf

    transform = gp_Trsf()
    transform.SetValues(*np.column_stack((rotation, offset)).ravel())
    moved = BRepBuilderAPI_Transform(shape, transform).Shape()
    box = Bnd_Box()
    BRepBndLib.AddOptimal_s(moved, box, False, False)
    bounds = np.array(box.Get())
    return bounds[:3], bounds[3:], moved


def transform_part(part, rotation, offset):
    old_low, _, solid_or_planes, summary, warning, mesh, metrics = part
    if mesh is None:
        if isinstance(solid_or_planes, list):
            moved_entries = [transform_step(entry[2], rotation, offset) for entry in solid_or_planes]
            low = np.min([item[0] for item in moved_entries], axis=0)
            high = np.max([item[1] for item in moved_entries], axis=0)
            return low, high, moved_entries, summary, warning, None, metrics
        low, high, solid = transform_step(solid_or_planes, rotation, offset)
        return low, high, solid, summary, warning, None, metrics

    faces, vertices, normals = mesh
    faces = faces @ rotation.T + offset
    vertices = vertices @ rotation.T + offset
    normals = normals @ rotation.T
    low, high = vertices.min(axis=0), vertices.max(axis=0)
    planes = None
    if solid_or_planes is not None:
        # check.pair stores plane offsets relative to the current AABB minimum.
        plane_normals, old_rhs = solid_or_planes
        plane_normals = plane_normals @ rotation.T
        moved_reference = old_low @ rotation.T + offset
        planes = plane_normals, old_rhs + plane_normals @ (moved_reference - low)
    return low, high, planes, summary, warning, (faces, vertices, normals), metrics


def check_pair(moving, fixed, allow_contact):
    try:
        status, detail, metrics = pair(moving, fixed)
    except Exception as exc:  # Keep unresolved poses visible and continue the sweep.
        return REVIEW, f"solver error {exc}", {}, False
    same_format = (moving[5] is None) == (fixed[5] is None)
    contact = same_format and status == REVIEW and (
        detail in CONTACT_REASONS or "minimum_distance_mm" in metrics)
    waived = bool(allow_contact and contact)
    return (PASS if waived else status), detail, metrics, waived


def positions(start, end, steps):
    if isfinite(end - start):
        return np.linspace(start, end, steps)
    # Keep finite endpoints usable when their difference overflows.
    fraction = np.linspace(0, 1, steps)
    return (1 - fraction) * start + fraction * end


def collision_rank(case):
    metrics = case["metrics"]
    for rank, name in ((2, "volume_mm3"), (1, "shared_ball_radius_mm")):
        if metrics.get(name) is not None:
            return rank, metrics[name]
    return 0, 0


def sweep(args, report):
    try:
        values = positions(*args.range, args.steps)
    except (ValueError, OverflowError, MemoryError):
        report["diagnostics"].append({"target": "arguments", "detail": "sample count exceeds available capacity"})
        return REVIEW
    checked, unchecked = set(), set(OUT_OF_SCOPE)
    fixed = load_group(args.fixed, "fixed", report, checked, unchecked)
    moving = load_group(args.moving, "moving", report, checked, unchecked)
    expected = {f"pair_{i}_{j}" for i, _, _ in moving for j, _, _ in fixed}
    axis, origin = np.array(report["axis"]), np.array(args.origin)
    base_status = REVIEW if report["diagnostics"] else PASS
    for index, value in enumerate(values, 1):
        sample = {"index": index, "position": float(value), "status": base_status, "pairs": []}
        # Transforms always start from the imported pose; errors cannot accumulate.
        for i, moving_name, original in moving:
            if original is None:
                continue
            try:
                with np.errstate(over="raise", invalid="raise"):
                    rotation, offset = joint_transform(args.joint, axis, origin, value)
                    moved = original if value == 0 else transform_part(original, rotation, offset)
            except Exception as exc:
                moved = None
                error = f"rigid transformation unavailable: {exc}"
            for j, fixed_name, stationary in fixed:
                if stationary is None:
                    continue
                if moved is None:
                    status, detail, metrics, waived = REVIEW, error, {}, False
                else:
                    status, detail, metrics, waived = check_pair(moved, stationary, args.allow_contact)
                key = f"pair_{i}_{j}"
                if moved is not None:
                    checked.add(key)
                if status == REVIEW:
                    unchecked.add(key + "_resolution")
                record = {"moving": moving_name, "fixed": fixed_name, "status": status,
                          "detail": detail, "metrics": {key: json_metric(val) for key, val in metrics.items()},
                          "contact_allowed": waived}
                sample["pairs"].append(record)
                sample["status"] = max(sample["status"], status, key=SEVERITY.__getitem__)
                if status == PASS:
                    continue
                case = {"sample_index": index, "position": sample["position"], **record}
                if status == FAIL and report["first_collision"] is None:
                    report["first_collision"] = case
                worst = report["worst_case"]
                if (worst is None or SEVERITY[status] > SEVERITY[worst["status"]]
                        or (status == worst["status"] == FAIL and collision_rank(case) > collision_rank(worst))):
                    report["worst_case"] = case
        report["samples"].append(sample)
    report["checked"] = sorted(checked)
    report["unchecked"] = sorted(unchecked | (expected - checked))
    return max((sample["status"] for sample in report["samples"]), key=SEVERITY.__getitem__)


def write_text(report):
    if report["range"] is not None:
        start, end = report["range"]
        print(f"scope=sampled_motion joint={report['joint']} range={start:g},{end:g} "
              f"unit={report['unit']} steps={report['steps']} allow_contact={str(report['allow_contact']).lower()}")
    print(f"NOTE {report['limitation']}")
    for issue in report["diagnostics"]:
        print(f"REVIEW {issue['target']} {issue['detail']}")
    for sample in report["samples"]:
        for record in sample["pairs"]:
            if record["status"] != PASS or record["contact_allowed"]:
                suffix = " (allowed contact)" if record["contact_allowed"] else ""
                print(f"{record['status']} step={sample['index']} position={sample['position']:g} {report['unit']} "
                      f"moving={record['moving']} fixed={record['fixed']} {record['detail']}{suffix}")
    for label, case in (("first_collision", report["first_collision"]), ("worst_case", report["worst_case"])):
        if case:
            print(f"{label} step={case['sample_index']} position={case['position']:g} {report['unit']} "
                  f"moving={case['moving']} fixed={case['fixed']} {case['detail']}")
    counts = [sum(sample["status"] == status for sample in report["samples"]) for status in (PASS, FAIL, REVIEW)]
    print(f"samples={len(report['samples'])} pass={counts[0]} fail={counts[1]} review={counts[2]}")
    if report.get("backend_skipped"):
        print("WARNING BACKEND_SKIPPED: STEP motion inputs were not checked because build123d/cadquery is unavailable.",
              file=sys.stderr)
    print("RESULT", report["status"], "checked=" + ",".join(report["checked"] or ["none"]),
          "unchecked=" + ",".join(report["unchecked"]))


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    end = argv.index("--") if "--" in argv else len(argv)
    as_json = "--json" in argv[:end]
    report = {"schema_version": 1, "backend_skipped": False, "joint": None, "axis": None, "origin": [0.0, 0.0, 0.0],
              "range": None, "unit": None, "steps": None, "allow_contact": False, "inputs": {},
              "first_collision": None, "worst_case": None, "samples": [], "diagnostics": [],
              "checked": [], "unchecked": sorted((*OUT_OF_SCOPE, "motion_samples")), "limitation": LIMITATION}
    status = REVIEW
    try:
        args = parse_args(argv)
        report.update(joint=args.joint, origin=list(args.origin), range=list(args.range), steps=args.steps,
                      allow_contact=args.allow_contact, unit="deg" if args.joint == "rotate" else "mm",
                      inputs={"fixed": list(map(str, args.fixed)), "moving": list(map(str, args.moving))})
        scale = max(map(abs, args.axis))
        if not scale:
            raise argparse.ArgumentError(None, "--axis must be nonzero")
        scaled = [component / scale for component in args.axis]
        length = hypot(*scaled)
        report["axis"] = [component / length for component in scaled]
    except argparse.ArgumentError as exc:
        report["diagnostics"].append({"target": "arguments", "detail": str(exc)})
    else:
        if np is None:
            report["diagnostics"].append({"target": "dependency", "detail": "NumPy required"})
        else:
            with backend_diagnostics() if as_json else nullcontext():
                status = sweep(args, report)
    report.update(status=status, exit_code=EXIT_CODES[status])
    if as_json:
        print(json.dumps(report, allow_nan=False))
    else:
        write_text(report)
    return report["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
