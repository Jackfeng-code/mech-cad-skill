"""Generate disposable CAD fixtures and exercise the real CLI from another cwd."""
from importlib.util import find_spec, module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
CHECK = HERE.parent / "scripts" / "check.py"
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


def step_cases(folder):
    if find_spec("build123d") is None:
        print("SKIP 3 STEP cases: build123d unavailable")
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
    return 3


def detection_cases(folder):
    cache = folder / "env_cache.json"

    def detect(case, hit, *options, path=cache, warning=False):
        print("CASE detect_env.py", case)
        env = {**os.environ, "CAD_STANDARDS_ENV_CACHE": str(path)}
        proc = subprocess.run([sys.executable, "-B", str(DETECT), *options], env=env,
                              cwd=folder, capture_output=True, text=True, timeout=60)
        assert proc.returncode == 0, proc.stderr
        data = json.loads(proc.stdout)
        assert data["cache_hit"] is hit
        assert {"python_env", "external_tools", "recommended_pipeline", "handoff_rule"} <= data.keys()
        assert Path(data["python_env"]["executable"]).samefile(sys.executable)
        assert "STEP/STL" in data["handoff_rule"] and "PYTHONPATH" in data["handoff_rule"]
        if warning:
            assert "Skipping cache write" in proc.stderr
        print(f"PASS cache_hit={str(hit).lower()}")

    detect("first scan", False)
    stored = json.loads(cache.read_text(encoding="utf-8"))
    assert stored["schema_version"] == 2 and "cache_hit" not in stored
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
    stored["schema_version"] = 1
    cache.write_text(json.dumps(stored), encoding="utf-8")
    detect("schema 1 migration", False)
    stored = json.loads(cache.read_text(encoding="utf-8"))
    assert stored["schema_version"] == 2
    stored["python_env"]["cad_executable"] = str(folder / "missing-cad-python")
    cache.write_text(json.dumps(stored), encoding="utf-8")
    detect("invalid CAD interpreter", False)
    restored = json.loads(cache.read_text(encoding="utf-8"))["python_env"]["cad_executable"]
    assert restored is None or Path(restored).is_file()
    return 9


def discovery_cases(folder):
    spec = spec_from_file_location("detect_env", DETECT)
    detector = module_from_spec(spec)
    spec.loader.exec_module(detector)

    print("CASE detect_env simulated cross-drive portable installs")
    drive_d, drive_e = folder / "drive-d", folder / "drive-e"
    freecad = drive_d / "Software/FreeCAD portable/bin/FreeCADCmd.exe"
    openscad = drive_e / "Program Files/OpenSCAD nightly/openscad.com"
    for exe in (freecad, openscad):
        exe.parent.mkdir(parents=True)
        exe.touch()
    assert freecad in detector.windows_install_candidates("freecadcmd", (drive_d, drive_e), [])
    assert openscad in detector.windows_install_candidates("openscad", (drive_d, drive_e), [])
    print("PASS")

    print("CASE detect_env uninstall InstallLocation and DisplayIcon")
    records = [{"DisplayName": "FreeCAD 1.0", "InstallLocation": f'"{freecad.parent.parent}"'},
               {"DisplayName": "OpenSCAD nightly", "DisplayIcon": f'"{openscad}",-2'},
               {"DisplayName": "Unrelated", "InstallLocation": str(folder)}]
    assert freecad in detector.windows_install_candidates("freecadcmd", (), records)
    assert openscad in detector.windows_install_candidates("openscad", (), records)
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
        assert detector.select_cad_python(packages, ()) == (str(candidates[1]), found)
        assert probe.call_count == 2
        assert all(call.kwargs["timeout"] == 3 for call in probe.call_args_list)
    with patch.object(detector, "python_candidates", return_value=iter(candidates)), patch.object(
            detector, "command_output", return_value=None) as probe:
        assert detector.select_cad_python(packages, ())[0] is None
        assert probe.call_count == 12
    print("PASS")
    return 3


def main():
    with TemporaryDirectory(dir=HERE) as temp:
        folder = Path(temp)
        for name, x in (("base", 0), ("hit", 8), ("clear", 12), ("touch", 10)):
            write(folder / (name + ".stl"), cube(x), binary=name != "base")
        write(folder / "open.stl", cube(0)[:-1])
        p = [(0, 0, 0), (10, 0, 0), (0, 10, 0), (0, 0, 10)]
        faces = [[p[i] for i in f] for f in [(0, 2, 1), (0, 1, 3), (0, 3, 2), (1, 2, 3)]]
        write(folder / "tetra.stl", faces)
        write(folder / "opposite.stl", [[tuple(10 - x for x in v) for v in reversed(f)] for f in faces])
        write(folder / "two.stl", cube(0) + cube(12))
        run(folder, ["base.stl", "hit.stl"], 1, "interference shared_ball_radius_mm=1")
        run(folder, ["base.stl", "clear.stl"], 0, "gap_lower_bound_mm=2")
        run(folder, ["base.stl", "touch.stl"], 2, "near contact")
        run(folder, ["tetra.stl", "opposite.stl"], 0, "convex separated")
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
        passed = 23 + step_cases(folder)
        output = folder / "assembly_4view.png"
        print("CASE render_views.py base.stl clear.stl --out", output.name)
        proc = subprocess.run([sys.executable, "-B", str(RENDER), "base.stl", "clear.stl",
                               "--out", output.name], cwd=folder, capture_output=True, text=True)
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
