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
from itertools import islice
from tempfile import NamedTemporaryFile


SCHEMA_VERSION = 2
CACHE_ENV = "CAD_STANDARDS_ENV_CACHE"
PACKAGES = ("numpy", "scipy", "matplotlib", "build123d", "cadquery")
CAD_BACKENDS = ("build123d", "cadquery")
MAX_PYTHON_PROBES = 12
TOOLS = ("freecadcmd", "openscad", "solidworks")
SKILL = Path(__file__).resolve().parents[1]
CHECKOUT = SKILL.parent.parent if SKILL.parent.name == "skills" else SKILL
HANDOFF_RULE = (
    "Run Python modeling and validation separately from FreeCAD or other external CAD. "
    "Exchange only STEP/STL files in common coordinates and mm. "
    "Use cad_executable in a separate process for Python CAD modeling and STEP checks. "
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
    return path != CHECKOUT and CHECKOUT not in path.parents


def read_cache(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if type(data["schema_version"]) is not int or data["schema_version"] != SCHEMA_VERSION:
            return None
        python = data["python_env"]
        if python["executable"] != sys.executable or python["version"] != platform.python_version():
            return None
        if not all(isinstance(python["cad_packages"][name], bool)
                   for name in (*CAD_BACKENDS, "numpy")):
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
        executables = [python["executable"], python["cad_executable"],
                       *(tools[name]["executable"] for name in TOOLS)]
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


def windows_drives():
    if os.name != "nt":
        return ()
    from ctypes import windll
    from string import ascii_uppercase

    kernel = windll.kernel32
    mask = kernel.GetLogicalDrives()
    roots = (f"{letter}:\\" for i, letter in enumerate(ascii_uppercase) if mask & (1 << i))
    # Local disks only. Network mappings can block even on a directory listing.
    return tuple(Path(root) for root in roots if kernel.GetDriveTypeW(root) in (2, 3, 6))


def uninstall_records(registry):
    for hive in (registry.HKEY_LOCAL_MACHINE, registry.HKEY_CURRENT_USER):
        for prefix in ("SOFTWARE", r"SOFTWARE\WOW6432Node"):
            key = prefix + r"\Microsoft\Windows\CurrentVersion\Uninstall"
            try:
                access = registry.KEY_READ | registry.KEY_WOW64_64KEY
                with registry.OpenKey(hive, key, 0, access) as parent:
                    for index in range(registry.QueryInfoKey(parent)[0]):
                        try:
                            name = registry.EnumKey(parent, index)
                            with registry.OpenKey(parent, name, 0, registry.KEY_READ) as entry:
                                record = {}
                                for field in ("DisplayName", "InstallLocation", "DisplayIcon"):
                                    try:
                                        value = registry.QueryValueEx(entry, field)[0]
                                    except OSError:
                                        continue
                                    if isinstance(value, str):
                                        record[field] = value
                                yield record
                        except OSError:
                            continue
            except OSError:
                continue


def installed_directories(tool, records):
    for row in records:
        if tool.casefold() not in row.get("DisplayName", "").casefold():
            continue
        location = row.get("InstallLocation", "").strip().strip('"')
        icon = re.sub(r",\s*-?\d+\s*$", "", row.get("DisplayIcon", "")).strip().strip('"')
        if location:
            path = Path(os.path.expandvars(location))
            if path.is_absolute():
                yield path
        if icon:
            path = Path(os.path.expandvars(icon))
            if path.is_absolute():
                yield path.parent


def windows_install_candidates(tool, drives, records):
    product = {"freecadcmd": "FreeCAD", "openscad": "OpenSCAD"}[tool]
    bases = [Path(os.environ[key]) for key in ("ProgramW6432", "ProgramFiles",
                                               "ProgramFiles(x86)") if os.environ.get(key)]
    if os.environ.get("LOCALAPPDATA"):
        bases.append(Path(os.environ["LOCALAPPDATA"]) / "Programs")
    for drive in drives:
        bases.extend(drive / name for name in ("", "Program Files", "Program Files (x86)",
                                                "Software", "Apps", "Tools", "CAD"))

    registered = list(installed_directories(product, records))
    for folder in registered:
        yield from tool_files(tool, folder)
    for base in dict.fromkeys(bases):
        for folder in sorted(base.glob(product + "*"), reverse=True):
            yield from tool_files(tool, folder)


def tool_files(tool, folder):
    if tool == "freecadcmd":
        yield folder / "bin" / "FreeCADCmd.exe"
        yield folder / "FreeCADCmd.exe"
    else:
        for directory in (folder, folder / "bin"):
            yield directory / "openscad.com"
            yield directory / "openscad.exe"


def install_candidates(tool, drives, records):
    if os.name == "nt":
        yield from windows_install_candidates(tool, drives, records)
        return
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


def find_tool(tool, drives, records):
    names = ("freecadcmd", "FreeCADCmd", "freecad-cmd") if tool == "freecadcmd" else (
        ("openscad.com", "openscad.exe", "openscad") if os.name == "nt" else ("openscad",))
    for name in names:
        found = shutil.which(name)
        if found and Path(found).is_file():
            return Path(found).absolute()
    for candidate in install_candidates(tool, drives, records):
        if candidate.is_file() and (os.name == "nt" or os.access(candidate, os.X_OK)):
            return candidate.absolute()
    return None


def command_output(command, timeout):
    env = os.environ.copy()
    for key in ("PYTHONPATH", "PYTHONHOME"):
        env.pop(key, None)
    try:
        result = subprocess.run(command, capture_output=True, text=True,
                                errors="replace", timeout=timeout, env=env,
                                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result if result.returncode == 0 else None


def tool_version(path):
    result = command_output([str(path), "--version"], timeout=5)
    if result is None:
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


def launcher_paths(output):
    for line in output.splitlines():
        match = re.search(r'(?:[A-Za-z]:[\\/]|\\\\)[^\r\n]+', line)
        if match:
            yield Path(match.group().strip().rstrip('"'))


def environment_python(prefix):
    if os.name == "nt":
        yield prefix / "python.exe"  # Conda
        yield prefix / "Scripts" / "python.exe"  # venv
    else:
        yield prefix / "bin" / "python"
        yield prefix / "bin" / "python3"


def python_candidates(drives):
    for key in ("VIRTUAL_ENV", "CONDA_PREFIX"):
        if os.environ.get(key):
            yield from environment_python(Path(os.environ[key]))
    home = Path.home()
    try:
        entries = (home / ".conda" / "environments.txt").read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        entries = ""
    for entry in entries.splitlines():
        if entry.strip():
            prefix = Path(entry.strip())
            if prefix.is_absolute():
                yield from environment_python(prefix)
    if os.name == "nt":
        launcher = shutil.which("py")
        if launcher:
            result = command_output([str(Path(launcher).absolute()), "-0p"], timeout=3)
            if result is not None:
                yield from launcher_paths(result.stdout + "\n" + result.stderr)

    for anchor in dict.fromkeys((Path.cwd(), CHECKOUT, home)):
        for name in (".venv", "venv"):
            yield from environment_python(anchor / name)
    for parent in (home / ".conda/envs", home / ".virtualenvs"):
        for prefix in sorted(parent.glob("*")):
            yield from environment_python(prefix)
    bases = [home]
    for drive in drives:
        bases.extend(drive / name for name in ("", "ProgramData", "Software", "Tools", "Apps"))
    for base in dict.fromkeys(bases):
        for name in ("miniconda3", "anaconda3", "miniforge3"):
            prefix = base / name
            yield from environment_python(prefix)
            for environment in sorted((prefix / "envs").glob("*")):
                yield from environment_python(environment)
        for pattern in ("venv*", ".venv*", "*_venv"):
            for prefix in sorted(base.glob(pattern)):
                yield from environment_python(prefix)


def unique_pythons(candidates):
    # Preserve the invoked path because a venv executable may link to its base Python.
    seen = {os.path.normcase(os.path.abspath(sys.executable))}
    for path in candidates:
        if not path.is_absolute():
            continue
        key = os.path.normcase(os.path.abspath(path))
        if key not in seen:
            seen.add(key)
            try:
                if path.is_file():
                    yield path
            except OSError:
                continue


def select_cad_python(packages, drives):
    names = (*CAD_BACKENDS, "numpy")
    available = {name: packages[name]["installed"] for name in names}
    if any(available[name] for name in CAD_BACKENDS):
        return sys.executable, available
    code = ("import importlib.util as u, json; "
            f"print(json.dumps({{name: u.find_spec(name) is not None for name in {names!r}}}))")
    for path in islice(unique_pythons(python_candidates(drives)), MAX_PYTHON_PROBES):
        result = command_output([str(path), "-I", "-B", "-c", code], timeout=3)
        if result is None:
            continue
        try:
            found = json.loads(result.stdout)
            if (all(isinstance(found[name], bool) for name in names)
                    and any(found[name] for name in CAD_BACKENDS)):
                return str(path), found
        except (ValueError, KeyError, TypeError):
            continue
    return None, available


def scan():
    packages = {name: package_info(name) for name in PACKAGES}
    drives = windows_drives()
    records = ()
    if os.name == "nt":
        import winreg

        records = tuple(uninstall_records(winreg))
    cad_executable, cad_packages = select_cad_python(packages, drives)
    tools = {}
    for name in ("freecadcmd", "openscad"):
        path = find_tool(name, drives, records)
        tools[name] = {"installed": path is not None, "executable": str(path) if path else None,
                       "version": tool_version(path) if path else None}
    tools["solidworks"] = {"installed": solidworks_registered(), "executable": None, "version": None}
    modeling = next((name for name in CAD_BACKENDS if cad_packages[name]), None)
    step = modeling
    if modeling is None:
        modeling = next((name for name in ("openscad", "solidworks") if tools[name]["installed"]),
                        None)
    return {
        "schema_version": SCHEMA_VERSION,
        "python_env": {"executable": sys.executable, "version": platform.python_version(),
                       "packages": packages, "cad_executable": cad_executable,
                       "cad_packages": cad_packages},
        "external_tools": tools,
        "recommended_pipeline": {
            "modeling_3d": modeling,
            "step_check": step if cad_packages["numpy"] else None,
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
