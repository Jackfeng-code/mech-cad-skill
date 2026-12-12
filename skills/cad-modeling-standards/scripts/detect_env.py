"""Discover local CAD tools and keep the result in a user-level cache."""
import argparse
from importlib import metadata, util
import json
import os
from pathlib import Path
import platform
import re
import shutil
import stat
import subprocess
import sys
from itertools import chain, islice
from tempfile import NamedTemporaryFile
from time import monotonic


SCHEMA_VERSION = 3
CACHE_ENV = "CAD_STANDARDS_ENV_CACHE"
SEARCH_ENV = "CAD_STANDARDS_SEARCH_DIRS"
PACKAGES = ("numpy", "scipy", "matplotlib", "build123d", "cadquery")
CAD_BACKENDS = ("build123d", "cadquery")
MAX_PYTHON_PROBES = 12
DISCOVERY_SECONDS = 4.0
MAX_SUBPROCESS_SECONDS = 2.0
REGISTRY_SECONDS = 0.8
DRIVE_SCAN_SECONDS = 1.2
DRIVE_SKIP = frozenset(("windows", "users", "programdata", "$recycle.bin",
                        "system volume information", "recovery", "perflogs", "msocache"))
TOOLS = ("freecadcmd", "openscad", "solidworks", "nx")
REGISTERABLE_TOOLS = ("freecadcmd", "openscad", "nx")
NX_ENV = ("UGII_BASE_DIR", "UGII_ROOT_DIR")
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


def load_cache(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def read_cache(data, env_dirs):
    try:
        if type(data["schema_version"]) is not int or data["schema_version"] != SCHEMA_VERSION:
            return None
        if data["search_dirs_env"] != env_dirs or not isinstance(data["diagnostics"], list):
            return None
        if data.get("_nx_search_env") != nx_search_env():
            return None
        python = data["python_env"]
        if not isinstance(python["version"], str) or not isinstance(python["executable"], str):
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
        return True
    except OSError as exc:
        print(f"Skipping cache write ({type(exc).__name__}); probe result is available.",
              file=sys.stderr)
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
    return False


def diagnose(items, code, level, message, hint):
    items.append({"code": code, "level": level, "message": message, "hint": hint})


def file_exists(path):
    try:
        return path.is_file()
    except OSError:
        return False


def shallow_glob(path, pattern):
    try:
        return sorted(path.glob(pattern))
    except OSError:
        return []


def user_path(value):
    return Path(os.path.expandvars(value)).expanduser().absolute()


def recorded_paths(values):
    return [value for value in values if isinstance(value, str) and Path(value).is_absolute()]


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


def uninstall_records(registry, deadline):
    for hive in (registry.HKEY_LOCAL_MACHINE, registry.HKEY_CURRENT_USER):
        for prefix in ("SOFTWARE", r"SOFTWARE\WOW6432Node"):
            if monotonic() >= deadline:
                return
            key = prefix + r"\Microsoft\Windows\CurrentVersion\Uninstall"
            try:
                access = registry.KEY_READ | registry.KEY_WOW64_64KEY
                with registry.OpenKey(hive, key, 0, access) as parent:
                    for index in range(registry.QueryInfoKey(parent)[0]):
                        if monotonic() >= deadline:
                            return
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
        icon = re.sub(r",\s*-?\d+\s*$", "", row.get("DisplayIcon", ""))
        for text, is_icon in ((row.get("InstallLocation", ""), False), (icon, True)):
            path = Path(os.path.expandvars(text.strip().strip('"')))
            if path.is_absolute():
                yield path.parent if is_icon else path


def child_dirs(parent, deadline):
    try:
        with os.scandir(parent) as children:
            for entry in children:
                if monotonic() >= deadline:
                    return
                try:
                    if not entry.is_dir(follow_symlinks=False):
                        continue
                    if os.name == "nt" and (entry.stat(follow_symlinks=False).st_file_attributes
                                           & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                        continue
                    yield Path(entry.path)
                except OSError:
                    continue
    except OSError:
        pass


def drive_candidates(drives, deadline):
    """Inspect at most two directory levels, sharing one deadline fairly across drives."""
    tools, pythons = {}, []
    interpreter = "Scripts/python.exe" if os.name == "nt" else "bin/python"
    per_drive_level1 = []

    def inspect_folder(folder):
        name = folder.name.casefold()
        for product, tool in (("freecad", "freecadcmd"), ("openscad", "openscad")):
            if tool not in tools and name.startswith(product):
                path = next((p for p in tool_files(tool, folder) if file_exists(p)), None)
                if path is not None:
                    tools[tool] = path
        if (not freecad_directory(folder) and file_exists(folder / "pyvenv.cfg")
                and file_exists(folder / interpreter)):
            pythons.append(folder / interpreter)

    for drive in drives:
        if monotonic() >= deadline:
            return tools, pythons
        children = []
        for folder in child_dirs(drive, deadline):
            name = folder.name.casefold()
            if name.startswith(".") or name in DRIVE_SKIP:
                continue
            inspect_folder(folder)
            children.append(folder)
        if children:
            # Prefer non-system-program directories first so custom CAD tool folders are visited early.
            children.sort(key=lambda p: p.name.casefold().startswith("program files"))
            per_drive_level1.append(children)

    # Interleave level-1 folders across drives so a crowded C:\ cannot starve D:\ or E:\.
    depth1_parents = []
    max_len = max((len(group) for group in per_drive_level1), default=0)
    for index in range(max_len):
        for group in per_drive_level1:
            if index < len(group):
                depth1_parents.append(group[index])

    for parent in depth1_parents:
        if monotonic() >= deadline:
            return tools, pythons
        for folder in child_dirs(parent, deadline):
            inspect_folder(folder)
    return tools, pythons


def tool_files(tool, folder):
    if tool == "freecadcmd":
        yield folder / "bin" / "FreeCADCmd.exe"
        yield folder / "FreeCADCmd.exe"
    else:
        for directory in (folder, folder / "bin"):
            yield directory / "openscad.com"
            yield directory / "openscad.exe"


def install_candidates(tool, records):
    if os.name == "nt":
        product = {"freecadcmd": "FreeCAD", "openscad": "OpenSCAD"}[tool]
        for folder in installed_directories(product, records):
            yield from tool_files(tool, folder)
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


def portable_tool_candidates(tool, roots):
    product = "freecad" if tool == "freecadcmd" else "openscad"
    for root in roots:
        folders = [root, *(p for p in shallow_glob(root, "*") if p.name.casefold().startswith(product))]
        for folder in folders:
            yield from tool_files(tool, folder)
            if tool == "freecadcmd":
                for path in shallow_glob(folder / "bin", "FreeCADCmd*"):
                    if path.suffix.lower() in ("", ".exe"):
                        yield path
                yield folder / "bin" / "freecadcmd"
                yield folder / "Contents/MacOS/FreeCADCmd"
            else:
                yield folder / "bin" / "openscad"
                yield folder / "openscad"
                if folder.name.casefold().startswith("openscad"):
                    if folder.suffix.lower() == ".appimage":
                        yield folder
                    yield folder / "Contents/MacOS/OpenSCAD"


def find_tool(tool, records, roots, deadline):
    names = ("freecadcmd", "FreeCADCmd", "freecad-cmd") if tool == "freecadcmd" else (
        ("openscad.com", "openscad.exe", "openscad") if os.name == "nt" else ("openscad",))
    on_path = (Path(found) for name in names if (found := shutil.which(name)))
    for candidate in chain(portable_tool_candidates(tool, roots), on_path,
                           install_candidates(tool, records)):
        if monotonic() >= deadline:
            return None
        if file_exists(candidate) and (os.name == "nt" or os.access(candidate, os.X_OK)):
            return candidate.absolute()
    return None


def remaining_budget(deadline, cap=MAX_SUBPROCESS_SECONDS):
    if deadline is None:
        return cap
    remaining = deadline - monotonic()
    if remaining <= 0.05:
        return 0.0
    return min(cap, remaining)


def command_output(command, timeout):
    if timeout is None or timeout <= 0:
        return None
    env = os.environ.copy()
    for key in ("PYTHONPATH", "PYTHONHOME"):
        env.pop(key, None)
    try:
        result = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                errors="replace", timeout=timeout, env=env,
                                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result if result.returncode == 0 else None


def tool_version(path, timeout):
    if timeout <= 0:
        return None
    result = command_output([str(path), "--version"], timeout=timeout)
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


def nx_search_env():
    return [os.environ.get(key, "").strip().strip('"') for key in NX_ENV]


def nx_install_roots(records):
    for value in nx_search_env():
        if value:
            yield user_path(value)
    if os.name == "nt":
        for key in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)"):
            if value := os.environ.get(key):
                for vendor in ("Siemens", "Siemens Digital Industries Software", "UGS"):
                    yield from shallow_glob(Path(value) / vendor, "NX*")
    for row in records:
        name = row.get("DisplayName", "").strip()
        if re.match(r"(?:(?:Siemens(?: Digital Industries Software)?|UGS)\s+)?NX(?:$|\s*\d)",
                    name, re.IGNORECASE):
            yield from installed_directories(name, (row,))
        elif "unigraphics" in name.casefold():
            yield from installed_directories(name, (row,))


def find_nx(records, roots, deadline):
    names = ("run_journal.exe", "ugraf.exe") if os.name == "nt" else ("run_journal", "ugraf")
    evidence = None
    folders = chain(roots, (child for root in roots for child in shallow_glob(root, "NX*")),
                    nx_install_roots(records),
                    (Path(found).parent for name in names if (found := shutil.which(name))))
    for folder in folders:
        for directory in (folder, folder / "NXBIN", folder / "UGII",
                          folder.parent / "NXBIN", folder.parent / "UGII"):
            if monotonic() >= deadline:
                return evidence
            for index, name in enumerate(names):
                candidate = directory / name
                if file_exists(candidate) and (os.name == "nt" or os.access(candidate, os.X_OK)):
                    if index == 0:
                        return candidate.absolute()
                    evidence = evidence or candidate.absolute()
    return evidence


def nx_journal(path):
    return bool(path) and Path(path).stem.casefold() != "ugraf"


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


def project_pythons(anchor):
    for base in (anchor, *islice(anchor.parents, 2)):
        for name in (".venv", "venv"):
            yield from environment_python(base / name)


def freecad_directory(path):
    return any("freecad" in part.casefold() for part in path.parts)


def freecad_python(path):
    try:
        return freecad_directory(path) or freecad_directory(path.resolve())
    except (OSError, RuntimeError):
        return True


def python_candidates(disk_pythons, roots=(), deadline=None):
    for key in ("VIRTUAL_ENV", "CONDA_PREFIX"):
        if os.environ.get(key):
            yield from environment_python(Path(os.environ[key]))
    yield from project_pythons(Path.cwd())
    for root in roots:
        for prefix in (root, *shallow_glob(root, "*")):
            yield from environment_python(prefix)
    # Prioritize shallowly discovered venvs (e.g. D:\CAD_Tools\cad_env) before global launchers.
    yield from disk_pythons
    home = Path.home()
    for anchor in dict.fromkeys((Path.cwd(), CHECKOUT, home)):
        for name in (".venv", "venv"):
            yield from environment_python(anchor / name)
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
        budget = remaining_budget(deadline, cap=1.5)
        if launcher and budget > 0:
            result = command_output([str(Path(launcher).absolute()), "-0p"], timeout=budget)
            if result is not None:
                yield from launcher_paths(result.stdout + "\n" + result.stderr)


def unique_pythons(candidates):
    # Preserve the invoked path because a venv executable may link to its base Python.
    seen = {os.path.normcase(os.path.abspath(sys.executable))}
    for path in candidates:
        if not path.is_absolute():
            continue
        key = os.path.normcase(os.path.abspath(path))
        if key not in seen:
            seen.add(key)
            if file_exists(path) and not freecad_python(path):
                yield path


def select_cad_python(packages, disk_pythons, roots=(), deadline=None):
    names = (*CAD_BACKENDS, "numpy")
    available = {name: packages[name]["installed"] for name in names}
    if any(available[name] for name in CAD_BACKENDS):
        return sys.executable, available, 1
    code = ("import importlib.util as u, json; "
            f"print(json.dumps({{name: u.find_spec(name) is not None for name in {names!r}}}))")
    checked = 1
    candidates = python_candidates(disk_pythons, roots) if deadline is None else python_candidates(
        disk_pythons, roots, deadline=deadline)
    for path in islice(unique_pythons(candidates), MAX_PYTHON_PROBES):
        timeout = 3 if deadline is None else remaining_budget(deadline, cap=MAX_SUBPROCESS_SECONDS)
        if timeout <= 0:
            break
        checked += 1
        result = command_output([str(path), "-I", "-B", "-c", code], timeout=timeout)
        if result is None:
            continue
        try:
            found = json.loads(result.stdout)
            if (all(isinstance(found[name], bool) for name in names)
                    and any(found[name] for name in CAD_BACKENDS)):
                return str(path), found, checked
        except (ValueError, KeyError, TypeError):
            continue
    return None, available, checked


def probe_registered_python(path):
    # Import only this script's standard-library helpers in the other interpreter.
    code = ("import json, runpy, sys; m=runpy.run_path(sys.argv[1]); "
            "print(json.dumps({n: m['package_info'](n) for n in m['PACKAGES']}))")
    result = command_output([str(path), "-I", "-B", "-c", code, str(Path(__file__).resolve())],
                            timeout=3)
    if result is not None:
        try:
            packages = json.loads(result.stdout)
            if all(isinstance(packages[name]["installed"], bool)
                   and (packages[name]["version"] is None
                        or isinstance(packages[name]["version"], str)) for name in PACKAGES):
                return packages
        except (ValueError, KeyError, TypeError):
            pass
    return None


def scan(settings, env_dirs, registered_packages=None):
    packages = {name: package_info(name) for name in PACKAGES}
    roots = tuple(Path(value) for value in dict.fromkeys(settings["extra_search_dirs"] + env_dirs))
    issues = []
    start = monotonic()
    deadline = start + DISCOVERY_SECONDS
    records = ()
    if os.name == "nt":
        import winreg

        records = tuple(uninstall_records(winreg, min(deadline, start + REGISTRY_SECONDS)))
    paths = {}
    for name in TOOLS[:2]:
        pinned_tool = settings["registered_tools"].get(name)
        if pinned_tool and file_exists(Path(pinned_tool)):
            paths[name] = Path(pinned_tool)
            continue
        if pinned_tool:
            diagnose(issues, "registered_tool_unavailable", "warning",
                     f"The registered {name} executable was inaccessible. Automatic discovery was run.",
                     f"Reconnect it and run --refresh, or replace it with --set-tool {name}=PATH.")
        paths[name] = find_tool(name, records, roots, deadline)
    drive_deadline = min(deadline, monotonic() + DRIVE_SCAN_SECONDS)
    disk_tools, disk_pythons = drive_candidates(windows_drives(), drive_deadline)
    tools = {}
    for name, path in paths.items():
        path = path or disk_tools.get(name)
        if path and str(path) == settings["registered_tools"].get(name):
            timeout = remaining_budget(deadline, cap=MAX_SUBPROCESS_SECONDS)
        else:
            timeout = remaining_budget(deadline, cap=1.5)
        tools[name] = {"installed": path is not None, "executable": str(path) if path else None,
                       "version": tool_version(path, timeout) if path else None}
    sw_installed = solidworks_registered()
    tools["solidworks"] = {"installed": sw_installed, "executable": None, "version": None,
                           "win32com": util.find_spec("win32com") is not None if sw_installed else False}
    pinned_nx = settings["registered_tools"].get("nx")
    nx = Path(pinned_nx) if pinned_nx and file_exists(Path(pinned_nx)) else None
    if nx is None:
        if pinned_nx:
            diagnose(issues, "registered_tool_unavailable", "warning",
                     "The registered nx executable was inaccessible. Automatic discovery was run.",
                     "Reconnect it and run --refresh, or replace it with --set-tool nx=PATH.")
        nx = find_nx(records, roots, deadline)
    tools["nx"] = {"installed": nx is not None, "executable": str(nx) if nx else None, "version": None}
    pinned = settings["registered_python"]
    if pinned and registered_packages is None and file_exists(Path(pinned)) and not freecad_python(Path(pinned)):
        registered_packages = probe_registered_python(pinned)
    if registered_packages is not None:
        cad_executable = pinned
        cad_packages = {name: registered_packages[name]["installed"] for name in (*CAD_BACKENDS, "numpy")}
        checked = 1
    else:
        if pinned:
            diagnose(issues, "registered_python_unavailable", "warning",
                     "The registered CAD interpreter could not be used. Automatic discovery was run.",
                     "Reconnect the directory and run --refresh, or replace it with --set-python.")
        cad_executable, cad_packages, checked = select_cad_python(packages, disk_pythons, roots, deadline=deadline)
    if not any(cad_packages[name] for name in CAD_BACKENDS):
        diagnose(issues, "missing_cad_python", "warning",
                 f"No build123d or cadquery discovered in {checked} inspected Python interpreter(s).",
                 "Use --add-dir or --set-python to register a custom CAD environment.")
    if not tools["freecadcmd"]["installed"]:
        diagnose(issues, "missing_freecadcmd", "warning", "FreeCADCmd was not discovered.",
                 "Add the portable executable's folder to PATH or use --add-dir or --set-tool freecadcmd=PATH.")
    modeling = next((name for name in CAD_BACKENDS if cad_packages[name]), None)
    step = modeling
    if modeling is None:
        modeling = next((name for name in ("openscad", "solidworks") if tools[name]["installed"]),
                        None)
    return {
        "schema_version": SCHEMA_VERSION,
        **settings,
        "search_dirs_env": env_dirs,
        "diagnostics": issues,
        "python_env": {"executable": sys.executable, "version": platform.python_version(),
                       "packages": packages, "cad_executable": cad_executable,
                       "cad_packages": cad_packages,
                       "registered_package_versions": (
                           {name: info["version"] for name, info in registered_packages.items()}
                           if registered_packages is not None else None)},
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


def describe_workflow(data):
    python = data["python_env"]
    tools = data["external_tools"]
    pipeline = data["recommended_pipeline"]
    numpy = python["packages"]["numpy"]["installed"]
    stl = ["stl_interference", "wall_thickness", "motion_sweep"] if numpy else []
    render = bool(pipeline["views_render"])
    step = bool(pipeline["step_check"])
    matrix = {}
    engines = {
        "build123d": ("headless_python", True), "cadquery": ("headless_python", True),
        "freecadcmd": ("headless_cli", True), "openscad": ("headless_cli", False),
        "solidworks": ("macro_or_com", True), "nx": ("journal_cli", True),
        "stl_only": ("none", False),
    }
    for engine, (mode, exports_step) in engines.items():
        if engine in CAD_BACKENDS:
            available = python["cad_packages"][engine]
        elif engine == "stl_only":
            available = numpy
        else:
            available = tools[engine]["installed"]
        checks, notes = [], []
        if not available:
            notes.append("Engine or required dependency was not discovered.")
        else:
            checks.extend(stl)
            if exports_step and step:
                checks.append("step_interference")
            if render:
                checks.append("views_4view_section")
        if not numpy:
            notes.append("The launcher Python needs NumPy for STL checks.")
        if not render:
            notes.append("The launcher Python needs NumPy and Matplotlib for STL views.")
        if exports_step and not step:
            notes.append("STEP checks require standalone build123d or CadQuery with NumPy; export STL for mesh QA.")
        if not exports_step:
            notes.append("STL handoff uses tessellated geometry; STEP interference is unavailable.")
        if engine == "nx" and available and not nx_journal(tools[engine]["executable"]):
            mode = "none"
            notes.append("ugraf proves installation only; locate run_journal to enable batch modeling.")
        if engine == "solidworks" and available and tools[engine].get("win32com") is False:
            notes.append("Install pywin32 in the launcher Python to enable automated SolidWorks packaging (sw_bridge.py).")
        matrix[engine] = {"available": available, "modeling_mode": mode,
                          "export_formats": ["step", "stl"] if exports_step else ["stl"],
                          "supported_checks": checks, "degradation_notes": notes}

    engine = next((name for name in (*CAD_BACKENDS, "freecadcmd", "nx", "solidworks", "openscad")
                   if matrix[name]["available"] and matrix[name]["modeling_mode"] != "none"), "stl_only")
    handoff = "step" if step and "step" in matrix[engine]["export_formats"] else "stl"
    qa_python = python["cad_executable"] if handoff == "step" else python["executable"] if numpy else None
    scripts = SKILL / "scripts"
    workflow = {
        "modeling": engine,
        "handoff_format": handoff,
        "qa_command": ([qa_python, str(scripts / "check.py"), "--json",
                        f"part_a.{handoff}", f"part_b.{handoff}"] if qa_python else None),
        "render_command": ([python["executable"], str(scripts / "render_views.py"), "part_a.stl",
                            "part_b.stl", "--out", "assembly_4view.png"] if render else None),
        "limitations": [*matrix[engine]["degradation_notes"],
                        "Use one file per part in common mm coordinates; export STL companions for views.",
                        "Motion sweeps are sampled. Verify unsampled positions, assembly access and strength separately."],
    }
    return {"capability_matrix": matrix, "recommended_workflow": workflow}


def update_settings(args, parser, saved):
    def saved_paths(value):
        return recorded_paths(value) if isinstance(value, list) else []

    directories = saved_paths(saved.get("extra_search_dirs"))
    python = saved_paths([saved.get("registered_python")])
    tools = saved.get("registered_tools")
    tools = ({name: tools[name] for name in REGISTERABLE_TOOLS if name in tools
              and saved_paths([tools[name]])} if isinstance(tools, dict) else {})
    for value in args.add_dir:
        path = user_path(value)
        try:
            exists = path.is_dir()
        except OSError:
            exists = False
        if not exists:
            parser.error("--add-dir requires an existing directory")
        directories.append(str(path))
    registered_packages = None
    if args.set_python is not None:
        path = user_path(args.set_python)
        if not file_exists(path) or freecad_python(path):
            parser.error("--set-python requires an existing standalone Python executable")
        registered_packages = probe_registered_python(path)
        if registered_packages is None:
            parser.error("--set-python interpreter probe failed")
        python = [str(path)]
    for value in args.set_tool:
        name, separator, executable = value.partition("=")
        if not separator or name not in REGISTERABLE_TOOLS or not executable:
            parser.error("--set-tool requires freecadcmd=PATH, openscad=PATH or nx=PATH")
        path = user_path(executable)
        if not file_exists(path):
            parser.error("--set-tool requires an existing executable file")
        tools[name] = str(path)
    return ({"extra_search_dirs": list(dict.fromkeys(directories)),
             "registered_python": python[0] if python else None,
             "registered_tools": tools}, registered_packages)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--refresh", action="store_true", help="rescan and update the cache")
    mode.add_argument("--no-cache", action="store_true", help="scan without reading or writing cache")
    parser.add_argument("--add-dir", action="append", default=[], metavar="DIR",
                        help="persist an additional shallow search directory")
    parser.add_argument("--set-python", metavar="PATH", help="persist and probe a CAD Python")
    parser.add_argument("--set-tool", action="append", default=[], metavar="NAME=PATH",
                        help="persist a FreeCADCmd, OpenSCAD or NX executable")
    args = parser.parse_args()
    registering = bool(args.add_dir or args.set_python is not None or args.set_tool)
    if args.no_cache and registering:
        parser.error("registration requires cache access")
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
    saved = load_cache(path) if path is not None else {}
    env_dirs = list(dict.fromkeys(str(user_path(value.strip()))
                                 for value in os.environ.get(SEARCH_ENV, "").split(os.pathsep)
                                 if value.strip()))
    data = read_cache(saved, env_dirs) if not args.refresh and not registering else None
    hit = data is not None
    if not hit:
        settings, registered_packages = update_settings(args, parser, saved)
        data = scan(settings, env_dirs, registered_packages)
        if not args.no_cache and (path is None or not write_cache(path, {**data, "_nx_search_env": nx_search_env()})):
            diagnose(data["diagnostics"], "cache_write_blocked", "warning",
                     "The user cache could not be written. Registrations from this run were not saved.",
                     "Run --refresh in a regular terminal to initialize the cache, then retry registration if needed.")
    result = {key: value for key, value in data.items() if key != "_nx_search_env"}
    print(json.dumps({**result, **describe_workflow(result), "cache_hit": hit}, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
