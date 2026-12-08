"""Generate disposable CAD fixtures and exercise the real CLI from another cwd."""
from importlib.util import find_spec, module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
CHECK = HERE.parent / "scripts" / "check.py"
MOTION = HERE.parent / "scripts" / "check_motion.py"
RENDER = HERE.parent / "scripts" / "render_views.py"
DETECT = HERE.parent / "scripts" / "detect_env.py"


def cube(x, side=10):
    pts = [(x + i * side, j * side, k * side)
           for k in (0, 1) for i, j in ((0, 0), (1, 0), (1, 1), (0, 1))]
    quads = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4),
             (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
    return [[pts[i] for i in face] for a, b, c, d in quads
            for face in ((a, b, c), (a, c, d))]


def l_prism(dx=0, dy=0, dz=0, scale=1):
    outline = [(0, 0), (4, 0), (4, 1), (1, 1), (1, 4), (0, 4)]
    vertices = [(dx + x * scale, dy + y * scale, dz + z * scale)
                for z in (0, 2) for x, y in outline]
    planar = [(0, 1, 3), (1, 2, 3), (0, 3, 5), (3, 4, 5)]
    faces = [tuple(reversed(face)) for face in planar]
    faces += [tuple(i + 6 for i in face) for face in planar]
    for i in range(6):
        j = (i + 1) % 6
        faces.extend(((i, j, j + 6), (i, j + 6, i + 6)))
    return [[vertices[i] for i in face] for face in faces]


def subdivide(faces, rounds):
    def midpoint(a, b):
        return tuple((x + y) / 2 for x, y in zip(a, b))

    for _ in range(rounds):
        refined = []
        for a, b, c in faces:
            ab, bc, ca = midpoint(a, b), midpoint(b, c), midpoint(c, a)
            refined.extend(((a, ab, ca), (ab, b, bc), (ca, bc, c), (ab, bc, ca)))
        faces = refined
    return faces


def write(path, faces, binary=False):
    if binary:
        with path.open("wb") as f:
            f.write(struct.pack("<80sI", b"solid binary", len(faces)))
            for a, b, c in faces:
                f.write(struct.pack("<12fH", 0, 0, 0, *a, *b, *c, 0))
    else:
        with path.open("w", encoding="ascii") as f:
            f.write("solid part\n")
            for face in faces:
                f.write("facet normal 0 0 0\nouter loop\n")
                for p in face:
                    f.write("vertex %g %g %g\n" % p)
                f.write("endloop\nendfacet\n")
            f.write("endsolid part\n")


def run(folder, names, code, token, *options, cwd_relative=False):
    print("CASE", *names, *options)
    files = names if cwd_relative else [str((folder / n).relative_to(HERE.parent)) for n in names]
    proc = subprocess.run([sys.executable, "-B", str(CHECK), *files, *options],
                          cwd=folder, capture_output=True, text=True)
    print(proc.stdout, end="")
    print("exit=", proc.returncode, sep="")
    status = {0: "PASS", 1: "FAIL", 2: "REVIEW"}[code]
    if (proc.returncode != code or f"RESULT {status} " not in proc.stdout or token not in proc.stdout
            or " checked=" not in proc.stdout or " unchecked=" not in proc.stdout):
        raise AssertionError((token, proc.stdout, proc.stderr))
    return proc.stdout


def json_case(folder, names, code, token, *options):
    text = run(folder, names, code, token, *options)
    print("CASE --json", *names, *options)
    proc = subprocess.run([sys.executable, "-B", str(CHECK), *names, *options, "--json"],
                          cwd=folder, capture_output=True, text=True)
    result = json.loads(proc.stdout)
    status = {0: "PASS", 1: "FAIL", 2: "REVIEW"}[code]
    assert proc.returncode == result["exit_code"] == code, (proc.stdout, proc.stderr)
    assert result["schema_version"] == 1 and result["status"] == status
    assert result["inputs"] == names
    for attribute in ("process", "material"):
        option = "--" + attribute
        expected = options[options.index(option) + 1] if option in options else None
        assert result[attribute] == expected
    lines = text.splitlines()
    summary = lines[-1].split()
    for field, token in zip(("checked", "unchecked"), summary[2:], strict=True):
        assert token == field + "=" + ",".join(result[field])
    assert [f"{item['status']} {item['detail']}" for item in result["checks"]] == [
        line for line in lines if line.startswith(("PASS ", "FAIL ", "REVIEW "))]
    labels = {f"{i}:{name}" for i, name in enumerate(names, 1)}
    for item in result["checks"]:
        assert set(item) == {"status", "target", "category", "detail", "metrics"}
        assert item["category"] in {"geometry", "pair", "wall_measurement"}
        assert set(item["target"]) <= labels and isinstance(item["metrics"], dict)
    print(f"PASS JSON schema_version=1 status={status} exit={code}")
    return result


def json_cases(folder):
    clear = json_case(folder, ["base.stl", "clear.stl"], 0, "gap_lower_bound_mm=2")
    assert clear["checks"][-1]["target"] == ["1:base.stl", "2:clear.stl"]
    assert clear["checks"][-1]["metrics"]["gap_lower_bound_mm"] == 2
    hit = json_case(folder, ["base.stl", "hit.stl"], 1, "interference")
    assert hit["checks"][-1]["status"] == "FAIL" and hit["checks"][-1]["category"] == "pair"
    touch = json_case(folder, ["base.stl", "touch.stl"], 2, "near contact")
    assert "pair_1_2_resolution" in touch["unchecked"]
    wall = json_case(folder, ["base.stl"], 0, "measured_min_wall_mm=10",
                     "--measure-wall", "--process", "FDM", "--material", "PLA")
    measured = wall["checks"][-1]
    assert measured["category"] == "wall_measurement" and measured["target"] == ["1:base.stl"]
    assert abs(measured["metrics"]["measured_min_wall_mm"] - 10) < 1e-6
    assert len(measured["metrics"]["at_mm"]) == 3 and "wall_extraction" in wall["checked"]
    assert abs(measured["metrics"]["FDM_minimum_mm"] - 1.2) < 1e-9
    print("CASE --json invalid option combination")
    proc = subprocess.run([sys.executable, "-B", str(CHECK), "base.stl", "--json", "--process", "CNC"],
                          cwd=folder, capture_output=True, text=True)
    result = json.loads(proc.stdout)
    assert proc.returncode == result["exit_code"] == 2 and result["status"] == "REVIEW"
    assert result["checks"][0]["category"] == "arguments" and result["checked"] == []
    print("PASS invalid option combination returned JSON, exit=2")
    return 5


def occlusion_case(folder):
    if find_spec("matplotlib") is None:
        print("SKIP occlusion pixel case: Matplotlib unavailable")
        return 0
    import numpy as np
    from matplotlib.image import imread

    print("CASE render_views.py sloped backing with near and hidden boards")
    # From above, the sloping 12 mm plate covers both boards. At the near
    # board's center its local depth is farther away, while its triangle's
    # centroid is nearer. Sorting the faces by centroid hides the near board.
    slope = [[(x, y, x + z / 12 - 1) for x, y, z in face] for face in cube(0, 12)]
    write(folder / "slope.stl", slope, binary=True)
    for name, start in (("near", 1.5), ("hidden", 7.5)):
        board = [[(x + start, y + 1.25, z + 2.25) for x, y, z in face] for face in cube(0, 1.25)]
        write(folder / f"{name}.stl", board, binary=True)
    output = folder / "occlusion.png"
    proc = subprocess.run([sys.executable, "-B", str(RENDER), "slope.stl", "near.stl",
                           "hidden.stl", "--out", output.name], cwd=folder, capture_output=True, text=True)
    assert proc.returncode == 0, (proc.stdout, proc.stderr)
    image = np.rint(imread(output)[:, :, :3] * 255).astype(int)
    top = image[:image.shape[0] // 2, image.shape[1] // 2:]
    # The 45-degree plate gives a uniform shaded base colour in the top view.
    rear = np.rint(np.array([88, 121, 145]) * (0.62 + 0.38 / np.sqrt(2))).astype(int)
    ys, xs = np.where(np.max(np.abs(top - rear), axis=2) <= 1)
    assert len(xs) > 1000

    def pixel(x, y):
        return (round(ys.max() - y / 12 * np.ptp(ys)), round(xs.min() + x / 12 * np.ptp(xs)))

    row, col = pixel(2.125, 1.875)
    assert np.allclose(top[row, col], [162, 173, 183], atol=1), top[row, col]
    top_row, left = pixel(7.3, 2.65)
    bottom_row, right = pixel(8.95, 1.1)
    hidden = top[top_row:bottom_row + 1, left:right + 1]
    assert np.all(np.abs(hidden - rear) <= 1), "Hidden board face or edge became visible"
    print("PASS near board center is visible and hidden board has no visible edges")
    return 1



def motion_run(folder, code, *options, json_output=False):
    print("CASE check_motion.py", *options)
    status = {0: "PASS", 1: "FAIL", 2: "REVIEW"}[code]
    proc = subprocess.run([sys.executable, "-B", str(MOTION), *options,
                           *(["--json"] if json_output else [])],
                          cwd=folder, capture_output=True, text=True, timeout=90)
    assert proc.returncode == code, (proc.stdout, proc.stderr)
    if json_output:
        result = json.loads(proc.stdout)
        assert result["schema_version"] == 1 and result["status"] == status and result["exit_code"] == code
        assert "between_samples" in result["unchecked"] and result["limitation"]
        print(f"PASS motion JSON status={status} exit={code}")
        return result
    assert f"RESULT {status} checked=" in proc.stdout and "Discrete poses only" in proc.stdout
    print(proc.stdout, end="")
    return proc.stdout


def motion_cases(folder):
    def put(name, start, sizes):
        solid = [[tuple(origin + size * coord for origin, size, coord in zip(start, sizes, vertex))
                  for vertex in face] for face in cube(0, 1)]
        write(folder / name, solid, binary=True)

    put("motion-arm.stl", (3, -0.5, 0), (6, 1, 1.5))
    put("motion-clear.stl", (15, 15, 0.25), (1.5, 1.5, 1))
    put("motion-obstacle.stl", (2.25, 4.45, 0.25), (1.5, 1.5, 1))
    arm = ("--moving", "motion-arm.stl", "--joint", "rotate", "--axis", "0,0,3")
    clear = motion_run(folder, 0, "--fixed", "motion-clear.stl", *arm, "--range", "0,90")
    assert "steps=11" in clear and "samples=11 pass=11 fail=0 review=0" in clear

    collision = motion_run(folder, 1, "--fixed", "motion-obstacle.stl", *arm,
                           "--range", "0,120", "--steps", "13", json_output=True)
    samples = collision["samples"]
    assert [sample["position"] for sample in samples] == list(range(0, 121, 10))
    assert samples[0]["status"] == samples[-1]["status"] == "PASS"
    hits = [sample["position"] for sample in samples if sample["status"] == "FAIL"]
    assert 60 in hits and all(50 <= value <= 70 for value in hits), hits
    first = collision["first_collision"]
    assert first["position"] == hits[0] and first["moving"] == "1:motion-arm.stl"
    worst = collision["worst_case"]
    assert worst["position"] in hits and worst["fixed"] == "1:motion-obstacle.stl"
    print("PASS rotation collided at sampled angles:", hits)

    put("motion-rail.stl", (0, 0, 0), (20, 1, 2))
    put("motion-slider.stl", (1, 1, 0.25), (2, 1, 1))
    slide = ("--fixed", "motion-rail.stl", "motion-rail.stl", "--moving",
             "motion-slider.stl", "motion-slider.stl", "--joint", "translate",
             "--axis", "1,0,0", "--range", "0,10", "--steps", "3")
    review = motion_run(folder, 2, *slide)
    assert "AABB contact or near contact" in review
    allowed = motion_run(folder, 0, *slide, "--allow-contact", json_output=True)
    records = [pair for sample in allowed["samples"] for pair in sample["pairs"]]
    assert len(records) == 12 and all(pair["contact_allowed"] and pair["status"] == "PASS" for pair in records)
    assert {key for key in allowed["checked"] if key.startswith("pair_")} == {
        "pair_1_1", "pair_1_2", "pair_2_1", "pair_2_2"}

    put("motion-offset-arm.stl", (-7, -10.5, 2), (6, 1, 1.5))
    put("motion-offset-hit.stl", (-5.55, -7.75, 2.25), (1.5, 1.5, 1))
    offset = ("--fixed", "motion-offset-hit.stl", "--moving", "motion-offset-arm.stl",
              "--joint", "rotate", "--origin", "-10,-10,2", "--range", "-45,45", "--steps", "7")
    negative = motion_run(folder, 1, *offset, "--axis", "-0,0,-2", json_output=True)
    assert negative["joint"] == "rotate" and negative["axis"] == [0, 0, -1]
    assert negative["origin"] == [-10, -10, 2] and negative["range"] == [-45, 45]
    assert negative["unit"] == "deg" and negative["steps"] == 7 and not negative["allow_contact"]
    assert negative["samples"][0]["position"] == -45 and negative["samples"][-1]["position"] == 45
    assert negative["samples"][1]["status"] == "FAIL" and negative["samples"][-1]["status"] == "PASS"
    invalid = motion_run(folder, 2, *offset, "--axis", "0,0,0", json_output=True)
    assert not invalid["samples"] and invalid["diagnostics"][0]["target"] == "arguments"
    return 6


def motion_step_case(folder):
    try:
        from build123d import Solid, export_step
    except ImportError:
        try:
            import cadquery as cq
        except ImportError:
            print("SKIP 1 STEP motion case: build123d and CadQuery unavailable")
            return 0
        box = cq.Workplane("XY").box(2, 2, 2, centered=False)
        cq.exporters.export(box, str(folder / "motion-fixed.step"))
        cq.exporters.export(box.translate((-5, 0, 0)), str(folder / "motion-moving.step"))
    else:
        box = Solid.make_box(2, 2, 2)
        assert export_step(box, str(folder / "motion-fixed.step"))
        assert export_step(box.translate((-5, 0, 0)), str(folder / "motion-moving.step"))
    result = motion_run(folder, 1, "--fixed", "motion-fixed.step", "--moving", "motion-moving.step",
                        "--joint", "translate", "--axis", "1,0,0", "--range", "0,10",
                        "--steps", "3", "--allow-contact", json_output=True)
    assert [sample["status"] for sample in result["samples"]] == ["PASS", "FAIL", "PASS"]
    assert result["first_collision"]["position"] == result["worst_case"]["position"] == 5
    assert abs(result["worst_case"]["metrics"]["volume_mm3"] - 8.0) < 1e-6
    assert not result["worst_case"]["contact_allowed"]
    print("PASS STEP motion overlap at 5 mm, volume 8 mm3")
    return 1


def step_cases(folder):
    if find_spec("build123d") is None:
        print("SKIP 5 STEP cases: build123d unavailable")
        return 0
    from build123d import Solid, export_step

    base = Solid.make_box(4, 1, 2).fuse(Solid.make_box(1, 4, 2))
    probe = Solid.make_box(1, 1, 1)
    for name, solid in (("step-base", base),
                        ("step-hit", probe.translate((0.5, 2, 0.5))),
                        ("step-clear", probe.translate((1.25, 2, 0.5))),
                        ("step-touch", probe.translate((1, 2, 0.5)))):
        assert export_step(solid, str(folder / f"{name}.step")), name
    # All probe boxes overlap the base AABB in all axes.
    run(folder, ["step-base.step", "step-hit.step"], 1, "STEP interference volume_mm3=0.5")
    run(folder, ["step-base.step", "step-clear.step"], 0, "STEP separated minimum_distance_mm=0.25")
    run(folder, ["step-base.step", "step-touch.step"], 2, "STEP contact or near contact minimum_distance_mm=0")
    unsupported = run(folder, ["step-base.step"], 2, "wall measurement only supports STL", "--measure-wall")
    assert "checked=geometry_for_1 unchecked=" in unsupported and "wall_extraction" in unsupported
    print("CASE --json malformed STEP keeps stdout parseable")
    (folder / "invalid.step").write_text("invalid STEP fixture\n", encoding="ascii")
    proc = subprocess.run([sys.executable, "-B", str(CHECK), "invalid.step", "--json"],
                          cwd=folder, capture_output=True, text=True)
    result = json.loads(proc.stdout)
    assert result["exit_code"] == proc.returncode in (1, 2)
    assert result["checks"][0]["category"] == "geometry"
    print(f"PASS malformed STEP returned a JSON geometry diagnostic, exit={proc.returncode}")
    return 5


def detection_cases(folder):
    cache = folder / "env_cache.json"

    def detect(case, hit, *options, path=cache, warning=False, search="", cwd=folder):
        print("CASE detect_env.py", case)
        env = {**os.environ, "CAD_STANDARDS_ENV_CACHE": str(path), "CAD_STANDARDS_SEARCH_DIRS": search}
        proc = subprocess.run([sys.executable, "-B", str(DETECT), *options], env=env,
                              cwd=cwd, capture_output=True, text=True, timeout=75)
        assert proc.returncode == 0, proc.stderr
        data = json.loads(proc.stdout)
        assert data["cache_hit"] is hit
        assert {"python_env", "external_tools", "recommended_pipeline", "handoff_rule"} <= data.keys()
        assert Path(data["python_env"]["executable"]).is_file()
        assert "STEP/STL" in data["handoff_rule"] and "PYTHONPATH" in data["handoff_rule"]
        assert isinstance(data["diagnostics"], list)
        assert all(set(entry) == {"code", "level", "message", "hint"}
                   and all(isinstance(value, str) and value for value in entry.values())
                   for entry in data["diagnostics"])
        issues = {item["code"]: item for item in data["diagnostics"]}
        assert ("missing_freecadcmd" in issues) != data["external_tools"]["freecadcmd"]["installed"]
        if not any(data["python_env"]["cad_packages"][n] for n in ("cadquery", "build123d")):
            assert "inspected Python" in issues["missing_cad_python"]["message"]
            assert "--set-python" in issues["missing_cad_python"]["hint"]
        if warning:
            assert "Skipping cache write" in proc.stderr
            assert any(item["code"] == "cache_write_blocked" for item in data["diagnostics"])
        print(f"PASS cache_hit={str(hit).lower()}")
        return data

    detect("first scan", False)
    stored = json.loads(cache.read_text(encoding="utf-8"))
    assert stored["schema_version"] == 3 and "cache_hit" not in stored
    detect("cache reuse", True)
    stored["external_tools"]["freecadcmd"]["executable"] = str(folder / "missing-tool")
    cache.write_text(json.dumps(stored), encoding="utf-8")
    detect("invalid executable", False)
    refreshed = json.loads(cache.read_text(encoding="utf-8"))
    path = refreshed["external_tools"]["freecadcmd"]["executable"]
    assert path is None or Path(path).is_file()
    detect("forced refresh", False, "--refresh")

    cache.write_text("{corrupt", encoding="utf-8")
    detect("no cache I/O", False, "--no-cache")
    assert cache.read_text(encoding="utf-8") == "{corrupt"
    detect("corrupt JSON", False)
    assert json.loads(cache.read_text(encoding="utf-8"))["schema_version"] >= 1

    detect("cache write unavailable", False, path=cache / "env_cache.json", warning=True)
    assert cache.is_file()

    stored = json.loads(cache.read_text(encoding="utf-8"))
    stored["schema_version"] = 2
    cache.write_text(json.dumps(stored), encoding="utf-8")
    detect("schema 2 migration", False)
    stored = json.loads(cache.read_text(encoding="utf-8"))
    assert stored["schema_version"] == 3
    stored["python_env"]["cad_executable"] = str(folder / "missing-cad-python")
    cache.write_text(json.dumps(stored), encoding="utf-8")
    detect("invalid CAD interpreter", False)
    restored = json.loads(cache.read_text(encoding="utf-8"))["python_env"]["cad_executable"]
    assert restored is None or Path(restored).is_file()
    alternate = folder / "other-python"
    alternate.touch()
    stored = json.loads(cache.read_text(encoding="utf-8"))
    stored["python_env"]["executable"] = str(alternate)
    cache.write_text(json.dumps(stored), encoding="utf-8")
    reused = detect("cross-interpreter cache reuse", True)
    assert reused["python_env"]["executable"] == str(alternate)

    portable = folder / "portable"
    fake = portable / "FreeCAD portable/bin/FreeCADCmd.exe"
    fake.parent.mkdir(parents=True)
    fake.touch()
    fake.chmod(0o755)
    transient = detect("search dirs from environment", False, "--no-cache", search=str(portable))
    assert transient["external_tools"]["freecadcmd"]["executable"] == str(fake)
    assert transient["extra_search_dirs"] == []
    registered = detect("add directory", False, "--add-dir", str(portable))
    assert registered["external_tools"]["freecadcmd"]["executable"] == str(fake)
    assert json.loads(cache.read_text(encoding="utf-8"))["extra_search_dirs"] == [str(portable)]
    cached = detect("registered directory persists", True)
    assert cached["external_tools"]["freecadcmd"]["executable"] == str(fake)

    registered = detect("register Python and tools", False, "--set-python", sys.executable,
                        "--set-tool", f"freecadcmd={fake}",
                        "--set-tool", f"openscad={sys.executable}")
    assert Path(registered["python_env"]["cad_executable"]).samefile(sys.executable)
    assert "numpy" in registered["python_env"]["registered_package_versions"]
    assert registered["external_tools"]["openscad"]["version"]
    stored = json.loads(cache.read_text(encoding="utf-8"))
    assert Path(stored["registered_python"]).samefile(sys.executable)
    assert stored["registered_tools"]["freecadcmd"] == str(fake)
    fake.unlink()
    stored["registered_python"] = str(folder / "gone-python")
    stored["python_env"]["cad_executable"] = stored["registered_python"]
    cache.write_text(json.dumps(stored), encoding="utf-8")
    recovered = detect("stale registrations rescan", False)
    assert recovered["python_env"]["cad_executable"] != stored["registered_python"]
    assert recovered["external_tools"]["freecadcmd"]["executable"] != str(fake)
    assert {"registered_python_unavailable", "registered_tool_unavailable"} <= {
        issue["code"] for issue in recovered["diagnostics"]}
    return 15


def discovery_cases(folder):
    spec = spec_from_file_location("detect_env", DETECT)
    detector = module_from_spec(spec)
    spec.loader.exec_module(detector)

    print("CASE detect_env two-level automatic portable tools and venv discovery")
    drive_d, drive_e = folder / "drive-d", folder / "drive-e"
    freecad = drive_d / "misc collection/FreeCAD portable/bin/FreeCADCmd.exe"
    openscad = drive_e / "OpenSCAD nightly/openscad.com"
    venv_bin = "Scripts/python.exe" if os.name == "nt" else "bin/python"
    venvs = [drive_d / "misc collection" / "custom-env", drive_e / "env-at-root",
             drive_d / "Users" / "skipped-env", drive_d / ".hidden" / "hidden-env",
             drive_d / "misc collection" / "deeper" / "three-level-env",
             freecad.parent.parent]
    for venv in venvs:
        (venv / venv_bin).parent.mkdir(parents=True, exist_ok=True)
        (venv / "pyvenv.cfg").touch()
        (venv / venv_bin).touch()
    for exe in (freecad, openscad):
        exe.parent.mkdir(parents=True, exist_ok=True)
        exe.touch()
    assert detector.drive_candidates((drive_d, drive_e), monotonic()) == ({}, [])
    tools, pythons = detector.drive_candidates((drive_d, drive_e), monotonic() + 2)
    assert tools == {"freecadcmd": freecad, "openscad": openscad}
    assert set(pythons) == {venv / venv_bin for venv in venvs[:2]}
    print("PASS")

    print("CASE detect_env uninstall InstallLocation and DisplayIcon")
    records = [{"DisplayName": "FreeCAD 1.0", "InstallLocation": f'"{freecad.parent.parent}"'},
               {"DisplayName": "OpenSCAD nightly", "DisplayIcon": f'"{openscad}",-2'},
               {"DisplayName": "Unrelated", "InstallLocation": str(folder)}]
    for tool, product, expected in (("freecadcmd", "FreeCAD", freecad),
                                    ("openscad", "OpenSCAD", openscad)):
        assert any(expected in detector.tool_files(tool, path)
                   for path in detector.installed_directories(product, records))
    assert list(detector.installed_directories("FreeCAD", records)) == [freecad.parent.parent]
    print("PASS")

    print("CASE detect_env bounded independent Python probes")
    candidates = [folder / f"python-{index}" for index in range(13)]
    for candidate in candidates:
        candidate.touch()
    packages = {name: {"installed": False} for name in detector.PACKAGES}
    found = {"build123d": True, "cadquery": False, "numpy": True}
    valid = subprocess.CompletedProcess([], 0, stdout=json.dumps(found))
    with patch.object(detector, "python_candidates", return_value=iter(
            [Path(sys.executable), candidates[0], *candidates])), patch.object(
            detector, "command_output", side_effect=[None, valid]) as probe:
        assert detector.select_cad_python(packages, ()) == (str(candidates[1]), found, 3)
        assert probe.call_count == 2
        assert all(call.kwargs["timeout"] == 3 for call in probe.call_args_list)
    with patch.object(detector, "python_candidates", return_value=iter(candidates)), patch.object(
            detector, "command_output", return_value=None) as probe:
        assert detector.select_cad_python(packages, ())[0] is None
        assert probe.call_count == 12
    print("PASS")

    print("CASE detect_env parent venv and FreeCAD Python exclusion")
    project = folder / "sample-project"
    anchor = project / "nested" / "deeper"
    candidate = next(detector.environment_python(project / ".venv"))
    bundled = next(detector.environment_python(folder / "FreeCAD portable"))
    for path in (candidate, bundled):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    anchor.mkdir(parents=True)
    assert list(detector.unique_pythons([bundled, *detector.project_pythons(anchor)])) == [candidate]
    assert candidate not in detector.project_pythons(anchor / "third-level")
    print("PASS")
    return 4


def main():
    with TemporaryDirectory(dir=HERE) as temp:
        folder = Path(temp)
        for name, x in (("base", 0), ("hit", 8), ("clear", 12), ("touch", 10)):
            write(folder / (name + ".stl"), cube(x), binary=name != "base")
        named_stl = (folder / "base.stl").read_text(encoding="ascii").replace("solid part", "solid 电机底座")
        for encoding in ("utf-8-sig", "gbk"):
            name = f"named-{encoding}.stl"
            (folder / name).write_bytes(named_stl.encode(encoding))
            run(folder, [name], 0, "faces=12 edges=closed")
        write(folder / "open.stl", cube(0)[:-1])
        p = [(0, 0, 0), (10, 0, 0), (0, 10, 0), (0, 0, 10)]
        faces = [[p[i] for i in f] for f in [(0, 2, 1), (0, 1, 3), (0, 3, 2), (1, 2, 3)]]
        write(folder / "tetra.stl", faces)
        write(folder / "opposite.stl", [[tuple(10 - x for x in v) for v in reversed(f)] for f in faces])
        write(folder / "two.stl", cube(0) + cube(12))
        # Match the diagnostics from the backend selected by check.py.
        try:
            from scipy.optimize import linprog
        except ImportError:
            hit_reason = "STL interference"
            separated_reason = "STL separated, narrow phase clear"
        else:
            hit_reason = "interference shared_ball_radius_mm=1"
            separated_reason = "convex separated"
        run(folder, ["base.stl", "hit.stl"], 1, hit_reason)
        run(folder, ["base.stl", "clear.stl"], 0, "gap_lower_bound_mm=2")
        run(folder, ["base.stl", "touch.stl"], 2, "near contact")
        run(folder, ["tetra.stl", "opposite.stl"], 0, separated_reason)
        run(folder, ["open.stl"], 1, "open, nonmanifold")
        run(folder, ["two.stl", "hit.stl"], 1, "multiple disconnected shells=2")
        run(folder, ["base.stl"], 1, "FAIL declared wall", "--process", "FDM", "--material",
            "PETG", "--wall", "1.2", "--loaded", "--z-tension")
        run(folder, ["base.stl"], 1, "FAIL declared inner_R", "--process", "CNC",
            "--material", "6061", "--corner", "0", "2")
        run(folder, ["base.stl"], 1, "FAIL declared diametral_Cmin", "--fit", "10", "10.1", "0.2")
        run(folder, ["opposite.stl"], 0, "overhang_faces=0", "--process", "FDM", "--material", "PLA")
        shallow = [[(10-x, 10-y, (10-z)/4) for x, y, z in reversed(f)] for f in faces]
        write(folder / "steep.stl", shallow)
        run(folder, ["steep.stl"], 2, "overhang_faces=1", "--process", "FDM", "--material", "PLA")
        write(folder / "l.stl", l_prism())
        write(folder / "l-hit.stl", l_prism(0.53, 0.37, 0.43), binary=True)
        write(folder / "l-clear.stl", l_prism(1.4, 1.4, scale=0.4))
        write(folder / "l-inside.stl", l_prism(0.2, 0.2, 0.3, 0.15))
        write(folder / "l-touch.stl", l_prism(0, 0, 2))
        run(folder, ["l.stl"], 0, "overhang_faces=0", "--process", "FDM", "--material", "PLA")
        run(folder, ["l.stl", "l-hit.stl"], 1, "transverse triangle crossing")
        run(folder, ["l.stl", "l-clear.stl"], 0, "narrow phase clear")
        run(folder, ["l.stl", "l-inside.stl"], 1, "surface sample inside other solid")
        run(folder, ["l.stl", "l-touch.stl"], 2, "near contact")
        run(folder, ["l.stl", "l.stl"], 1, "common interior sample")
        thick = run(folder, ["base.stl"], 0, "measured_min_wall_mm=10 at_mm=",
                    "--measure-wall", "--process", "FDM", "--material", "PLA")
        result = next(line for line in thick.splitlines() if line.startswith("RESULT "))
        assert "wall_extraction" in result.split(" checked=")[1].split(" unchecked=")[0].split(",")
        run(folder, ["l.stl"], 1, "measured_min_wall_mm=1 at_mm=",
            "--measure-wall", "--process", "FDM", "--material", "PLA")
        run(folder, ["tetra.stl"], 2, "wall measurement found no opposing parallel wall", "--measure-wall")
        invalid = run(folder, ["open.stl"], 1, "open, nonmanifold", "--measure-wall")
        assert "measured_min_wall_mm=" not in invalid
        dual = run(folder, ["base.stl"], 1, "declared_wall_mm=10.5",
                   "--measure-wall", "--process", "FDM", "--material", "PLA", "--loaded", "--wall", "10.5")
        assert "declared wall=10.5 minimum=1.6" in dual and "FDM_minimum_mm=1.6" in dual
        run(folder, ["base.stl"], 0, "declared_wall_mm=10", "--measure-wall", "--wall", "10")
        dense = subdivide(l_prism(), rounds=4)
        small_clear = subdivide(l_prism(1.4, 1.4, scale=0.4), rounds=3)
        small_hit = subdivide(l_prism(0.93, 1.07, 0.43, scale=0.12), rounds=3)
        # Both fixture pairs would exceed the budget even with a full-mesh product.
        assert len(dense) * min(len(small_clear), len(small_hit)) > 2_000_000
        write(folder / "dense-l.stl", dense, binary=True)
        write(folder / "dense-clear.stl", small_clear, binary=True)
        write(folder / "dense-hit.stl", small_hit, binary=True)
        run(folder, ["dense-l.stl", "dense-clear.stl"], 0, "narrow phase clear")
        run(folder, ["dense-l.stl", "dense-hit.stl"], 1, "transverse triangle crossing")
        run(folder, ["l.stl", "l-clear.stl"], 0, "local min_Z", "--process", "FDM", "--material", "PLA")
        run(folder, ["base.stl"], 2, "REVIEW declared inner_R", "--process", "CNC",
            "--material", "6061", "--corner", "2", "2")
        run(folder, ["base.stl"], 0, "PASS declared inner_R", "--process", "CNC",
            "--material", "6061", "--corner", "2.2", "2")
        # Perturb one copy of a shared vertex across a rounding-grid boundary.
        seam = cube(4.9e-6)
        x, y, z = seam[0][0]
        seam[0][0] = (x + 5e-7, y, z)
        write(folder / "seam.stl", seam, binary=True)
        run(folder, ["seam.stl"], 0, "topology_weld_mm=1e-05")
        passed = 36 + json_cases(folder) + step_cases(folder) + occlusion_case(folder)
        passed += motion_cases(folder) + motion_step_case(folder)
        for relative, options in (("assembly_4view.png", ()), ("nested/views/out.png", ()),
                                  ("assembly_section_y.png", ("--section", "y=5"))):
            output = folder / relative
            if "/" in relative:
                assert not output.parent.exists()
            print("CASE render_views.py base.stl clear.stl --out", relative, *options)
            if options:
                import numpy as np

                spec = spec_from_file_location("render_views", RENDER)
                renderer = module_from_spec(spec)
                spec.loader.exec_module(renderer)
                faces = np.array(cube(0), dtype=float)
                owners = np.full(len(faces), 7)
                clipped, clipped_owners = renderer.clip_triangles(faces, owners, 1, 5, False)
                assert len(clipped) == 14 and np.all(clipped[:, :, 1] >= 5 - 1e-9)
                assert np.any(clipped[:, :, 1] == 5) and np.all(clipped_owners == 7)
                print("PASS section vertices satisfy y >= 5")
            proc = subprocess.run([sys.executable, "-B", str(RENDER), "base.stl", "clear.stl",
                                   "--out", relative, *options], cwd=folder, capture_output=True, text=True)
            print(proc.stdout + proc.stderr, end="")
            print("exit=", proc.returncode, sep="")
            if find_spec("matplotlib") is None:
                assert proc.returncode == 2 and "Matplotlib" in proc.stderr
                assert not output.exists()
            else:
                assert proc.returncode == 0, proc.stderr
                data = output.read_bytes()
                assert len(data) > 24 and data.startswith(b"\x89PNG\r\n\x1a\n")
                width, height = struct.unpack_from(">II", data, 16)
                assert width >= 1000 and height >= 1000, (width, height)
                print(f"PNG verified: {width}x{height}, {len(data)} bytes")
        print("CASE render_views.py invalid section")
        invalid = subprocess.run([sys.executable, "-B", str(RENDER), "base.stl",
                                  "--out", "invalid.png", "--section", "q=5"],
                                 cwd=folder, capture_output=True, text=True)
        assert invalid.returncode == 2 and "expected AXIS=VALUE" in invalid.stderr
        assert not (folder / "invalid.png").exists()
        print("PASS invalid section rejected, exit=2")
    assert not folder.exists()
    with TemporaryDirectory() as outside:
        outside = Path(outside)
        assert HERE.parent not in outside.resolve().parents
        write(outside / "part.stl", cube(0))
        run(outside, ["part.stl"], 0, "RESULT PASS", cwd_relative=True)
        passed += detection_cases(outside)
        passed += discovery_cases(outside)
    assert not outside.exists()
    print(f"{passed}/{passed} cases passed, temporary models, PNG and cache removed")


if __name__ == "__main__":
    main()
