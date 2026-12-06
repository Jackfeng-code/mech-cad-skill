"""Discover local CAD tools and keep the result in a user-level cache."""
import argparse
from importlib import metadata, util
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
from tempfile import NamedTemporaryFile


SCHEMA_VERSION = 1
CACHE_ENV = "CAD_STANDARDS_ENV_CACHE"
PACKAGES = ("numpy", "scipy", "matplotlib", "build123d", "cadquery")
TOOLS = ("freecadcmd", "openscad", "solidworks")
HANDOFF_RULE = (
    "Run Python modeling and validation separately from FreeCAD or other external CAD. "
    "Exchange only STEP/STL files in common coordinates and mm. "
    "Never add FreeCAD's bundled Python to the system PYTHONPATH."
)


def cache_path():
    override = os.environ.get(CACHE_ENV)
    if override:
        return Path(override).expanduser().resolve()
    local = os.environ.get("LOCALAPPDATA") if os.name == "nt" else None
    base = Path(local) if local else Path.home() / ".config"
    return (base / "cad-modeling-standards" / "env_cache.json").resolve()


def cache_outside_repository(path):
    skill = Path(__file__).resolve().parents[1]
    root = skill.parent.parent if skill.parent.name == "skills" else skill
    return path != root and root not in path.parents


def read_cache(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if type(data["schema_version"]) is not int or data["schema_version"] != SCHEMA_VERSION:
            return None
        python = data["python_env"]
        if python["executable"] != sys.executable or python["version"] != platform.python_version():
            return None
        packages = python["packages"]
        if not all(isinstance(packages[name]["installed"], bool)
                   and (packages[name]["version"] is None
                        or isinstance(packages[name]["version"], str)) for name in PACKAGES):
            return None
        tools = data["external_tools"]
        for name in TOOLS:
            if not isinstance(tools[name]["installed"], bool):
                return None
            version = tools[name]["version"]
            if version is not None and not isinstance(version, str):
                return None
        executables = [python["executable"], *(tools[name]["executable"] for name in TOOLS)]
        if not all(p is None or isinstance(p, str) and Path(p).is_absolute()
                   and Path(p).is_file() for p in executables):
            return None
        pipeline = data["recommended_pipeline"]
        if not all(pipeline[key] in choices for key, choices in (
            ("modeling_3d", (None, "build123d", "cadquery", "openscad", "solidworks")),
            ("step_check", (None, "build123d", "cadquery")),
            ("views_render", (None, "render_views.py")),
            ("drawing_2d", (None, "freecadcmd")),
        )):
            return None
        if data["handoff_rule"] != HANDOFF_RULE:
            return None
    except (OSError, ValueError, TypeError, KeyError):
        return None
    return data


def write_cache(path, data):
    temporary = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                prefix=".env-cache-", delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(data, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        temporary.replace(path)
    except OSError as exc:
        print(f"Skipping cache write ({type(exc).__name__}); probe result is available.",
              file=sys.stderr)
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass


def package_info(name):
    installed = util.find_spec(name) is not None
    version = None
    if installed:
        try:
            version = metadata.version(name)
        except metadata.PackageNotFoundError:
            pass
    return {"installed": installed, "version": version}


def install_candidates(tool):
    if os.name == "nt":
        bases = [Path(os.environ[key]) for key in ("ProgramW6432", "ProgramFiles",
                                                   "ProgramFiles(x86)") if os.environ.get(key)]
        if os.environ.get("LOCALAPPDATA"):
            bases.append(Path(os.environ["LOCALAPPDATA"]) / "Programs")
        for base in dict.fromkeys(bases):
            if tool == "freecadcmd":
                for product in sorted(base.glob("FreeCAD*"), reverse=True):
                    yield product / "bin" / "FreeCADCmd.exe"
            else:
                for product in sorted(base.glob("OpenSCAD*"), reverse=True):
                    yield product / "openscad.com"
                    yield product / "openscad.exe"
    else:
        if sys.platform == "darwin":
            for directory in (Path("/Applications"), Path.home() / "Applications"):
                if tool == "freecadcmd":
                    yield directory / "FreeCAD.app/Contents/MacOS/FreeCADCmd"
                    yield directory / "FreeCAD.app/Contents/Resources/bin/FreeCADCmd"
                else:
                    yield directory / "OpenSCAD.app/Contents/MacOS/OpenSCAD"
        for directory in (Path("/usr/bin"), Path("/usr/local/bin"), Path("/opt/homebrew/bin"),
                          Path.home() / ".local/bin"):
            yield directory / tool
            if tool == "freecadcmd":
                yield directory / "FreeCADCmd"


def find_tool(tool):
    names = ("freecadcmd", "FreeCADCmd", "freecad-cmd") if tool == "freecadcmd" else (
        ("openscad.com", "openscad.exe", "openscad") if os.name == "nt" else ("openscad",))
    for name in names:
        found = shutil.which(name)
        if found and Path(found).is_file():
            return Path(found).absolute()
    for candidate in install_candidates(tool):
        if candidate.is_file() and (os.name == "nt" or os.access(candidate, os.X_OK)):
            return candidate.absolute()
    return None


def tool_version(path):
    env = os.environ.copy()
    for key in ("PYTHONPATH", "PYTHONHOME"):
        env.pop(key, None)
    try:
        result = subprocess.run([str(path), "--version"], capture_output=True, text=True,
                                errors="replace", timeout=5, env=env,
                                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    match = re.search(r"\b\d+(?:\.\d+){1,3}\b", result.stdout + "\n" + result.stderr)
    return match.group() if match else None


def solidworks_registered():
    if os.name != "nt":
        return False
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, "SldWorks.Application"):
            return True
    except OSError:
        return False


def scan():
    packages = {name: package_info(name) for name in PACKAGES}
    tools = {}
    for name in ("freecadcmd", "openscad"):
        path = find_tool(name)
        tools[name] = {"installed": path is not None, "executable": str(path) if path else None,
                       "version": tool_version(path) if path else None}
    tools["solidworks"] = {"installed": solidworks_registered(), "executable": None, "version": None}
    modeling = next((name for name in ("build123d", "cadquery") if packages[name]["installed"]),
                    None)
    step = modeling
    if modeling is None:
        modeling = next((name for name in ("openscad", "solidworks") if tools[name]["installed"]),
                        None)
    return {
        "schema_version": SCHEMA_VERSION,
        "python_env": {"executable": sys.executable, "version": platform.python_version(),
                       "packages": packages},
        "external_tools": tools,
        "recommended_pipeline": {
            "modeling_3d": modeling,
            "step_check": step if packages["numpy"]["installed"] else None,
            "views_render": "render_views.py" if all(packages[name]["installed"] for name in
                                                    ("numpy", "matplotlib")) else None,
            "drawing_2d": "freecadcmd" if tools["freecadcmd"]["installed"] else None,
        },
        "handoff_rule": HANDOFF_RULE,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--refresh", action="store_true", help="rescan and update the cache")
    mode.add_argument("--no-cache", action="store_true", help="scan without reading or writing cache")
    args = parser.parse_args()
    path = None
    if not args.no_cache:
        try:
            path = cache_path()
            if not cache_outside_repository(path):
                print("Skipping cache access: use a path outside the repository.", file=sys.stderr)
                path = None
        except (OSError, ValueError, RuntimeError):
            print("Skipping cache access: cache path unavailable.", file=sys.stderr)
            path = None
    data = read_cache(path) if path is not None and not args.refresh else None
    hit = data is not None
    if not hit:
        data = scan()
        if path is not None:
            write_cache(path, data)
    print(json.dumps({**data, "cache_hit": hit}, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
