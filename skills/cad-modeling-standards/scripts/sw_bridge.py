"""Optional SolidWorks COM bridge for per-part STEP->SLDPRT packaging, native assembly, interference, and views.

Requires Windows, a licensed SolidWorks installation, and pywin32 at runtime.
Pure-Python manifest, transform, validation, and mock-session helpers work on all platforms without pywin32.
"""
import argparse
import json
from math import isfinite
import os
from pathlib import Path
import sys


SWCONST_TYPELIB_GUID = "{4687F359-55D0-4CD3-B6CF-2EB42C11F989}"
EXIT_CODES = {"PASS": 0, "FAIL": 1, "REVIEW": 2}

# Verified defaults from SolidWorks swconst.tlb; dynamically refreshed from the local typelib at runtime.
DEFAULT_SWCONST = {
    "swDocPART": 1,
    "swDocASSEMBLY": 2,
    "swOpenDocOptions_Silent": 1,
    "swSaveAsCurrentVersion": 0,
    "swSaveAsOptions_Silent": 1,
    "swAddComponentConfigOptions_CurrentSelectedConfig": 0,
    "swFileLocationsDocumentTemplates": 6,
    "swDefaultTemplatePart": 8,
    "swDefaultTemplateAssembly": 9,
    "swImportMultBodyAsPartData": 220,
    "swImportAutoRunImportDiagnostics": 291,
    "swImportNeutralAssemblyStructureMapping": 579,
    "swImportNeutralAssemblyStructureMapping_MultibodyPart": 2,
    "swMultiCAD_Enable3DInterconnect": 691,
    "swFrontView": 1,
    "swBackView": 2,
    "swLeftView": 3,
    "swRightView": 4,
    "swTopView": 5,
    "swBottomView": 6,
    "swIsometricView": 7,
    "swTrimetricView": 8,
    "swDimetricView": 9,
}

VIEW_NAME_TO_CONST = {
    "front": "swFrontView",
    "back": "swBackView",
    "left": "swLeftView",
    "right": "swRightView",
    "top": "swTopView",
    "bottom": "swBottomView",
    "isometric": "swIsometricView",
    "trimetric": "swTrimetricView",
    "dimetric": "swDimetricView",
}

IDENTITY_ROTATION = (
    (1.0, 0.0, 0.0),
    (0.0, 1.0, 0.0),
    (0.0, 0.0, 1.0),
)


class BridgeError(RuntimeError):
    """Structured error with an explicit harness exit status (FAIL or REVIEW)."""

    def __init__(self, message, status="FAIL"):
        super().__init__(message)
        self.status = status


def load_swconst(pythoncom_mod=None):
    """Resolve SolidWorks swconst enum values from the local type library when available."""
    constants = dict(DEFAULT_SWCONST)
    if os.name != "nt":
        return constants
    try:
        import winreg
        if pythoncom_mod is None:
            import pythoncom as pythoncom_mod
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, f"TypeLib\\{SWCONST_TYPELIB_GUID}") as key:
            version = winreg.EnumKey(key, 0)
            major, minor = (int(part, 16) for part in version.split("."))
        typelib = pythoncom_mod.LoadRegTypeLib(SWCONST_TYPELIB_GUID, major, minor, 0)
        wanted = set(constants)
        for i in range(typelib.GetTypeInfoCount()):
            info = typelib.GetTypeInfo(i)
            attr = info.GetTypeAttr()
            if attr.typekind != pythoncom_mod.TKIND_ENUM:
                continue
            for j in range(attr.cVars):
                desc = info.GetVarDesc(j)
                name = info.GetNames(desc.memid)[0]
                if name in wanted:
                    constants[name] = int(desc.value)
    except Exception:
        pass
    return constants


def build_sw_transform_array(translation_mm=(0.0, 0.0, 0.0), rotation_3x3=None, scale=1.0):
    """Build the 16-double array for SolidWorks IMathUtility::CreateTransform (meters, column-major rotation)."""
    rot = IDENTITY_ROTATION if rotation_3x3 is None else rotation_3x3
    if len(rot) != 3 or any(len(row) != 3 for row in rot):
        raise BridgeError("rotation_3x3 must be a 3x3 matrix", status="FAIL")
    if len(translation_mm) != 3:
        raise BridgeError("translation_mm must contain 3 numbers [x, y, z]", status="FAIL")
    flat_rot = [float(rot[r][c]) for c in range(3) for r in range(3)]
    tx, ty, tz = (float(v) / 1000.0 for v in translation_mm)
    sc = float(scale)
    values = [*flat_rot, tx, ty, tz, sc, 0.0, 0.0, 0.0]
    if not all(isfinite(v) for v in values) or sc <= 0:
        raise BridgeError("transform contains nonfinite numbers or nonpositive scale", status="FAIL")
    return values


def normalize_package_entries(files=(), manifest_path=None):
    """Normalize input file paths, verify existence, and reject case-insensitive duplicate stems."""
    raw_entries = []
    if manifest_path is not None:
        mpath = Path(manifest_path).resolve()
        if not mpath.is_file():
            raise BridgeError(f"manifest not found: {manifest_path}", status="FAIL")
        try:
            payload = json.loads(mpath.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise BridgeError(f"invalid manifest JSON: {exc}", status="FAIL") from None
        items = payload.get("parts", payload) if isinstance(payload, dict) else payload
        if not isinstance(items, list):
            raise BridgeError("manifest must be a JSON list or an object with a 'parts' list", status="FAIL")
        base_dir = mpath.parent
        for item in items:
            if not isinstance(item, dict) or "file" not in item:
                raise BridgeError("each manifest entry must be an object with a 'file' path", status="FAIL")
            file_path = Path(item["file"])
            if not file_path.is_absolute():
                file_path = (base_dir / file_path).resolve()
            else:
                file_path = file_path.resolve()
            raw_entries.append({
                "path": file_path,
                "translation_mm": tuple(item.get("translation_mm", (0.0, 0.0, 0.0))),
                "rotation_3x3": item.get("rotation_3x3"),
                "fixed": bool(item.get("fixed", True)),
            })
    for file_arg in files:
        raw_entries.append({
            "path": Path(file_arg).resolve(),
            "translation_mm": (0.0, 0.0, 0.0),
            "rotation_3x3": None,
            "fixed": True,
        })
    if not raw_entries:
        raise BridgeError("provide at least one STEP/SLDPRT input or --manifest", status="FAIL")

    seen_stems = {}
    validated = []
    for entry in raw_entries:
        path = entry["path"]
        if not path.is_file():
            raise BridgeError(f"input file missing: {path}", status="FAIL")
        suffix = path.suffix.lower()
        if suffix not in (".step", ".stp", ".sldprt"):
            raise BridgeError(f"unsupported package input {path.name}: expected .step, .stp, or .sldprt", status="FAIL")
        stem_key = path.stem.casefold()
        if stem_key in seen_stems:
            raise BridgeError(
                f"duplicate part basename {path.stem!r} ({seen_stems[stem_key]} vs {path}); "
                "SolidWorks silently reuses same-name parts already loaded in memory",
                status="FAIL",
            )
        seen_stems[stem_key] = path
        # Validate transform numbers eagerly before launching SolidWorks.
        transform = build_sw_transform_array(entry["translation_mm"], entry["rotation_3x3"])
        validated.append({**entry, "transform_array": transform})
    return validated


def _default_variant_factory(values):
    import pythoncom
    import win32com.client

    return win32com.client.VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_R8, list(values))


def _default_byref_long():
    import pythoncom
    import win32com.client

    return win32com.client.VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)


def _flag_methods(obj, *names):
    """Prevent pywin32 late-binding from invoking COM methods eagerly inside __getattr__."""
    flag = getattr(obj, "_FlagAsMethod", None)
    if callable(flag):
        for name in names:
            flag(name)
    return obj


def _com_value(obj, name, default=None):
    """Read a COM zero-arg getter safely under both late-bound pywin32 (property-like) and Python mocks."""
    if not hasattr(obj, name):
        return default
    val = getattr(obj, name)
    if hasattr(val, "_oleobj_"):
        return val
    return val() if callable(val) else val


def _com_invoke(obj, name, *args):
    """Invoke a COM method safely across late-bound pywin32 and Python mocks."""
    if not hasattr(obj, name):
        return None
    _flag_methods(obj, name)
    member = getattr(obj, name)
    if args:
        return member(*args)
    if hasattr(member, "_oleobj_"):
        return member
    return member() if callable(member) else member


def _default_null_dispatch():
    import pythoncom
    import win32com.client

    return win32com.client.VARIANT(pythoncom.VT_DISPATCH, None)


def connect_solidworks():
    """Connect to an active or new SolidWorks COM instance on Windows."""
    if os.name != "nt":
        raise BridgeError("SolidWorks COM automation requires Windows", status="REVIEW")
    try:
        import pythoncom
        import win32com.client
    except ImportError:
        raise BridgeError("pywin32 (win32com) is required for SolidWorks COM automation", status="REVIEW") from None
    pythoncom.CoInitialize()
    try:
        sw_app = win32com.client.Dispatch("SldWorks.Application")
    except Exception as exc:
        raise BridgeError(f"unable to connect to SldWorks.Application: {exc}", status="REVIEW") from None
    if sw_app is None:
        raise BridgeError("SldWorks.Application returned None", status="REVIEW")
    return sw_app, load_swconst(pythoncom)


class SWBridgeSession:
    """Managed SolidWorks session that temporarily disables 3D Interconnect & dialogs and always restores state."""

    def __init__(self, sw_app, constants=None, *, variant_factory=None,
                 byref_long_factory=None, null_dispatch_factory=None):
        self.sw = sw_app
        self.c = dict(DEFAULT_SWCONST if constants is None else constants)
        self.variant_factory = variant_factory or _default_variant_factory
        self.byref_long_factory = byref_long_factory or _default_byref_long
        self.null_dispatch_factory = null_dispatch_factory or _default_null_dispatch
        self._saved_prefs = {}
        self._saved_int_prefs = {}
        self._saved_command_in_progress = None
        self._entered = False

    def __enter__(self):
        toggle_keys = (
            "swMultiCAD_Enable3DInterconnect",
            "swImportAutoRunImportDiagnostics",
            "swImportMultBodyAsPartData",
        )
        for key in toggle_keys:
            enum_id = self.c[key]
            try:
                self._saved_prefs[key] = bool(self.sw.GetUserPreferenceToggle(enum_id))
                self.sw.SetUserPreferenceToggle(enum_id, False)
            except Exception:
                pass
        # Prefer importing multi-body neutral STEPs into a single multi-body part document.
        try:
            map_key = "swImportNeutralAssemblyStructureMapping"
            map_id = self.c[map_key]
            self._saved_int_prefs[map_key] = int(self.sw.GetUserPreferenceIntegerValue(map_id))
            self.sw.SetUserPreferenceIntegerValue(
                map_id, self.c["swImportNeutralAssemblyStructureMapping_MultibodyPart"]
            )
        except Exception:
            pass
        try:
            self._saved_command_in_progress = bool(self.sw.CommandInProgress)
            self.sw.CommandInProgress = True
        except Exception:
            self._saved_command_in_progress = None
        self._entered = True
        return self

    def __exit__(self, exc_type, exc, tb):
        # Always restore every modified SolidWorks global setting to avoid leaving the UI broken.
        for key, original in self._saved_prefs.items():
            try:
                self.sw.SetUserPreferenceToggle(self.c[key], original)
            except Exception:
                pass
        for key, original in self._saved_int_prefs.items():
            try:
                self.sw.SetUserPreferenceIntegerValue(self.c[key], original)
            except Exception:
                pass
        for doc_type_key in ("swDocPART", "swDocASSEMBLY"):
            try:
                self.sw.DocumentVisible(True, self.c[doc_type_key])
            except Exception:
                pass
        if self._saved_command_in_progress is not None:
            try:
                self.sw.CommandInProgress = self._saved_command_in_progress
            except Exception:
                pass
        self._entered = False
        return False

    def _close_doc(self, doc):
        if doc is None:
            return
        try:
            title = _com_value(doc, "GetTitle", "")
            if title:
                self.sw.CloseDoc(title)
        except Exception:
            pass

    def _save_as(self, doc, destination):
        errors = self.byref_long_factory()
        warnings = self.byref_long_factory()
        ext = _flag_methods(doc.Extension, "SaveAs")
        saved = ext.SaveAs(
            str(destination),
            self.c["swSaveAsCurrentVersion"],
            self.c["swSaveAsOptions_Silent"],
            self.null_dispatch_factory(),
            errors,
            warnings,
        )
        err_val = getattr(errors, "value", errors) if not isinstance(errors, int) else errors
        if not saved or (isinstance(err_val, int) and err_val != 0):
            raise BridgeError(f"SolidWorks SaveAs failed for {destination} (errors={err_val})", status="FAIL")

    def convert_step_to_sldprt(self, step_path, out_dir):
        """Convert one STEP file to native .SLDPRT (or .SLDASM if imported as an assembly) and close immediately."""
        out_dir = Path(out_dir).resolve()
        out_dir.mkdir(parents=True, exist_ok=True)
        import_data = None
        try:
            import_data = self.sw.GetImportFileData(str(step_path))
            if import_data is not None and hasattr(import_data, "MapConfigurationData"):
                import_data.MapConfigurationData = False
        except Exception:
            import_data = None

        doc = None
        try:
            for doc_type_key in ("swDocPART", "swDocASSEMBLY"):
                try:
                    self.sw.DocumentVisible(False, self.c[doc_type_key])
                except Exception:
                    pass
            errors = self.byref_long_factory()
            doc = self.sw.LoadFile4(str(step_path), "r", import_data, errors)
            if doc is None:
                err_val = getattr(errors, "value", errors)
                raise BridgeError(f"LoadFile4 returned None for {step_path} (errors={err_val})", status="FAIL")
            doc_type = _com_value(doc, "GetType", self.c["swDocPART"])
            doc_type = int(doc_type) if doc_type is not None else self.c["swDocPART"]
            if doc_type == self.c["swDocASSEMBLY"]:
                target = out_dir / f"{Path(step_path).stem}.SLDASM"
            elif doc_type == self.c["swDocPART"]:
                target = out_dir / f"{Path(step_path).stem}.SLDPRT"
            else:
                raise BridgeError(
                    f"LoadFile4 imported {step_path} as unsupported document type {doc_type}",
                    status="FAIL",
                )
            self._save_as(doc, target)
            return target
        finally:
            self._close_doc(doc)
            for doc_type_key in ("swDocPART", "swDocASSEMBLY"):
                try:
                    self.sw.DocumentVisible(True, self.c[doc_type_key])
                except Exception:
                    pass

    def _discover_template_in_dirs(self):
        candidates = []
        try:
            raw_dirs = self.sw.GetUserPreferenceStringListValue(self.c["swFileLocationsDocumentTemplates"])
        except Exception:
            raw_dirs = ""
        search_dirs = [Path(item.strip()) for item in str(raw_dirs or "").split(";") if item.strip()]
        if os.name == "nt":
            prog_data = Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "SOLIDWORKS"
            if prog_data.is_dir():
                for release_dir in sorted(prog_data.glob("SOLIDWORKS*"), reverse=True):
                    tpl_dir = release_dir / "templates"
                    if tpl_dir.is_dir():
                        search_dirs.append(tpl_dir)
        for directory in search_dirs:
            if not directory.is_dir():
                continue
            for path in sorted(directory.glob("*.asmdot")):
                if path.is_file():
                    candidates.append(path)
        if not candidates:
            return None
        # Prefer standard assembly templates (gb_assembly / Assembly / 装配体) over specialized ones.
        candidates.sort(key=lambda p: (
            0 if any(tok in p.stem.casefold() for tok in ("gb_assembly", "assembly", "装配体")) else 1,
            len(p.name),
        ))
        return str(candidates[0])

    def _resolve_assembly_template(self, override=None):
        if override:
            path = Path(override).expanduser().resolve()
            if not path.is_file():
                raise BridgeError(f"specified assembly template not found: {path}", status="REVIEW")
            return str(path)
        raw = str(self.sw.GetUserPreferenceStringValue(self.c["swDefaultTemplateAssembly"]) or "").strip()
        if raw and not raw.startswith("~") and Path(raw).is_file():
            return raw
        # SolidWorks returns '~BLANK_ASSY_TEMPLATE.asmdot' or '' when default templates were not explicitly saved.
        if not raw or raw.startswith("~"):
            discovered = self._discover_template_in_dirs()
            if discovered:
                return discovered
        raise BridgeError(
            f"SolidWorks default assembly template (.asmdot) is missing or invalid ({raw!r}); "
            "configure Tools > Options > Default Templates or pass --template PATH",
            status="REVIEW",
        )

    def _select_component(self, doc, comp):
        if hasattr(comp, "Select4"):
            _flag_methods(comp, "Select4")
            comp.Select4(False, self.null_dispatch_factory(), False)
            return
        name = _com_value(comp, "Name2", "")
        ext = _flag_methods(doc.Extension, "SelectByID2")
        ext.SelectByID2(name, "COMPONENT", 0.0, 0.0, 0.0, False, 0, self.null_dispatch_factory(), 0)

    def package_assembly(self, entries, out_dir, assembly_name="assembly.SLDASM", template=None, keep_open=False):
        """Convert STEP inputs per-part and assemble into a native .SLDASM using explicit Transform2 placement."""
        out_dir = Path(out_dir).resolve()
        parts_dir = out_dir / "parts"
        parts_dir.mkdir(parents=True, exist_ok=True)
        template_path = self._resolve_assembly_template(template)

        resolved_parts = []
        for entry in entries:
            src = entry["path"]
            if src.suffix.lower() in (".step", ".stp"):
                part_path = self.convert_step_to_sldprt(src, parts_dir)
            else:
                part_path = src
            resolved_parts.append({**entry, "sldprt": part_path})

        asm_path = out_dir / assembly_name
        asm = self.sw.NewDocument(template_path, 0, 0, 0)
        if asm is None:
            raise BridgeError(f"NewDocument failed with template {template_path}", status="FAIL")

        view = None
        prev_graphics = None
        try:
            try:
                view = asm.ActiveView
                if view is not None and hasattr(view, "EnableGraphicsUpdate"):
                    prev_graphics = bool(view.EnableGraphicsUpdate)
                    view.EnableGraphicsUpdate = False
            except Exception:
                view = None

            math_util = _flag_methods(_com_invoke(self.sw, "GetMathUtility"), "CreateTransform")
            _flag_methods(asm, "AddComponent5", "UnfixComponent", "FixComponent", "EditRebuild3")
            placed = []
            for item in resolved_parts:
                # Open the part/sub-assembly silently first so AddComponent5 resolves it cleanly without UI prompts.
                open_err = self.byref_long_factory()
                open_warn = self.byref_long_factory()
                comp_doc_type = (self.c["swDocASSEMBLY"] if Path(item["sldprt"]).suffix.lower() == ".sldasm"
                                 else self.c["swDocPART"])
                part_doc = self.sw.OpenDoc6(
                    str(item["sldprt"]),
                    comp_doc_type,
                    self.c["swOpenDocOptions_Silent"],
                    "",
                    open_err,
                    open_warn,
                )
                try:
                    comp = asm.AddComponent5(
                        str(item["sldprt"]),
                        self.c["swAddComponentConfigOptions_CurrentSelectedConfig"],
                        "",
                        False,
                        "",
                        0.0,
                        0.0,
                        0.0,
                    )
                    if comp is None:
                        raise BridgeError(f"AddComponent5 failed for {item['sldprt']}", status="FAIL")
                    # First inserted component is auto-fixed by SolidWorks; unfix before writing Transform2.
                    if _com_value(comp, "IsFixed", False):
                        self._select_component(asm, comp)
                        _com_invoke(asm, "UnfixComponent")
                    math_trsf = math_util.CreateTransform(self.variant_factory(item["transform_array"]))
                    comp.Transform2 = math_trsf
                    if item["fixed"]:
                        self._select_component(asm, comp)
                        _com_invoke(asm, "FixComponent")
                    placed.append({
                        "source": str(item["path"]),
                        "sldprt": str(item["sldprt"]),
                        "fixed": item["fixed"],
                        "translation_mm": list(item["translation_mm"]),
                    })
                finally:
                    self._close_doc(part_doc)

            _com_invoke(asm, "EditRebuild3")
            self._save_as(asm, asm_path)
            return {
                "schema_version": 1,
                "command": "package",
                "status": "PASS",
                "exit_code": EXIT_CODES["PASS"],
                "assembly": str(asm_path),
                "template": template_path,
                "parts": placed,
                "restored_preferences": sorted(self._saved_prefs),
            }
        finally:
            if view is not None and prev_graphics is not None:
                try:
                    view.EnableGraphicsUpdate = prev_graphics
                except Exception:
                    pass
            if not keep_open:
                self._close_doc(asm)

    def run_interference(self, assembly_path, treat_coincidence_as_interference=False):
        """Run SolidWorks native InterferenceDetectionManager and return structured JSON."""
        path = Path(assembly_path).resolve()
        if not path.is_file():
            raise BridgeError(f"assembly file missing: {path}", status="FAIL")
        errors = self.byref_long_factory()
        warnings = self.byref_long_factory()
        doc = self.sw.OpenDoc6(
            str(path),
            self.c["swDocASSEMBLY"],
            self.c["swOpenDocOptions_Silent"],
            "",
            errors,
            warnings,
        )
        if doc is None:
            raise BridgeError(f"OpenDoc6 failed for {path}", status="FAIL")
        try:
            # Resolve lightweight components and rebuild before running native interference detection.
            if hasattr(doc, "ResolveAllLightWeightComponents"):
                _com_invoke(doc, "ResolveAllLightWeightComponents", True)
            if hasattr(doc, "ForceRebuild3"):
                _com_invoke(doc, "ForceRebuild3", False)
            else:
                _com_invoke(doc, "EditRebuild3")
            mgr = _flag_methods(doc.InterferenceDetectionManager, "GetInterferences", "Done")
            mgr.TreatCoincidenceAsInterference = bool(treat_coincidence_as_interference)
            mgr.TreatSubAssembliesAsComponents = False
            mgr.IncludeMultibodyPartInterferences = True
            mgr.MakeInterferingPartsTransparent = False
            raw = _com_invoke(mgr, "GetInterferences")
            items = []
            if raw:
                for entry in raw:
                    comps = _com_value(entry, "Components", ())
                    names = [str(_com_value(comp, "Name2", "")) for comp in (comps or ())]
                    vol_m3 = float(_com_value(entry, "Volume", 0.0))
                    items.append({"components": names, "volume_mm3": vol_m3 * 1e9})
            _com_invoke(mgr, "Done")
            status = "FAIL" if items else "PASS"
            return {
                "schema_version": 1,
                "command": "interference",
                "status": status,
                "exit_code": EXIT_CODES[status],
                "assembly": str(path),
                "interference_count": len(items),
                "interferences": items,
            }
        finally:
            self._close_doc(doc)

    def capture_views(self, model_path, out_dir, views=("isometric", "front", "top", "right")):
        """Capture standard views using locale-independent swStandardViews_e IDs."""
        path = Path(model_path).resolve()
        if not path.is_file():
            raise BridgeError(f"model file missing: {path}", status="FAIL")
        suffix = path.suffix.lower()
        doc_type = self.c["swDocASSEMBLY"] if suffix == ".sldasm" else self.c["swDocPART"]
        out_dir = Path(out_dir).resolve()
        out_dir.mkdir(parents=True, exist_ok=True)
        errors = self.byref_long_factory()
        warnings = self.byref_long_factory()
        doc = self.sw.OpenDoc6(
            str(path),
            doc_type,
            self.c["swOpenDocOptions_Silent"],
            "",
            errors,
            warnings,
        )
        if doc is None:
            raise BridgeError(f"OpenDoc6 failed for {path}", status="FAIL")
        prev_visible = None
        prev_graphics = None
        view = None
        try:
            # SolidWorks PNG export captures the active viewport; ensure window and graphics updates are visible.
            try:
                prev_visible = bool(self.sw.Visible)
                if not prev_visible:
                    self.sw.Visible = True
            except Exception:
                prev_visible = None
            try:
                view = doc.ActiveView
                if view is not None and hasattr(view, "EnableGraphicsUpdate"):
                    prev_graphics = bool(view.EnableGraphicsUpdate)
                    view.EnableGraphicsUpdate = True
            except Exception:
                view = None

            outputs = {}
            for name in views:
                key = name.strip().lower()
                if key not in VIEW_NAME_TO_CONST:
                    raise BridgeError(f"unknown view {name!r}; expected one of {', '.join(VIEW_NAME_TO_CONST)}", status="FAIL")
                view_id = self.c[VIEW_NAME_TO_CONST[key]]
                doc.ShowNamedView2("", view_id)
                _com_invoke(doc, "ViewZoomtofit2")
                _com_invoke(doc, "GraphicsRedraw2")
                image_path = out_dir / f"{path.stem}_{key}.png"
                self._save_as(doc, image_path)
                outputs[key] = str(image_path)
            return {
                "schema_version": 1,
                "command": "views",
                "status": "PASS",
                "exit_code": EXIT_CODES["PASS"],
                "model": str(path),
                "outputs": outputs,
            }
        finally:
            if view is not None and prev_graphics is not None:
                try:
                    view.EnableGraphicsUpdate = prev_graphics
                except Exception:
                    pass
            if prev_visible is not None:
                try:
                    self.sw.Visible = prev_visible
                except Exception:
                    pass
            self._close_doc(doc)


def parse_args(argv):
    parser = argparse.ArgumentParser(description="SolidWorks COM bridge for native .SLDPRT/.SLDASM packaging and QA.")
    sub = parser.add_subparsers(dest="command", required=True)

    pkg = sub.add_parser("package", help="convert per-part STEPs to .SLDPRT and assemble into a native .SLDASM")
    pkg.add_argument("files", nargs="*", type=Path, help="per-part STEP or SLDPRT files in common assembly coordinates")
    pkg.add_argument("--manifest", type=Path, help="optional JSON manifest with per-part transforms in mm")
    pkg.add_argument("--out-dir", required=True, type=Path, help="output directory for parts/ and assembly.SLDASM")
    pkg.add_argument("--assembly", default="assembly.SLDASM", help="output assembly filename (default: assembly.SLDASM)")
    pkg.add_argument("--template", type=Path, help="override default SolidWorks .asmdot assembly template")
    pkg.add_argument("--keep-open", action="store_true", help="leave the assembled .SLDASM open in SolidWorks")
    pkg.add_argument("--json", action="store_true", help="write JSON report to stdout")

    inter = sub.add_parser("interference", help="run SolidWorks InterferenceDetectionManager on an assembly")
    inter.add_argument("assembly", type=Path, help="path to .SLDASM assembly")
    inter.add_argument("--coincidence", action="store_true", help="treat coincident faces as interference")
    inter.add_argument("--json", action="store_true", help="write JSON report to stdout")

    views = sub.add_parser("views", help="capture locale-independent standard PNG views")
    views.add_argument("model", type=Path, help="path to .SLDASM or .SLDPRT")
    views.add_argument("--out-dir", required=True, type=Path, help="output directory for view PNGs")
    views.add_argument("--views", nargs="+", default=["isometric", "front", "top", "right"],
                       choices=tuple(VIEW_NAME_TO_CONST), help="standard views to capture")
    views.add_argument("--json", action="store_true", help="write JSON report to stdout")

    return parser.parse_args(argv)


def emit(report, as_json):
    if as_json:
        print(json.dumps(report, indent=2, ensure_ascii=True, allow_nan=False))
    else:
        status = report["status"]
        detail = report.get("detail") or report.get("assembly") or report.get("model") or ""
        print(f"SW_BRIDGE {status} | {report.get('command', 'sw')} | {detail}")


def main(argv=None):
    args = parse_args(sys.argv[1:] if argv is None else argv)
    try:
        if args.command == "package":
            entries = normalize_package_entries(args.files, manifest_path=args.manifest)
            sw_app, constants = connect_solidworks()
            with SWBridgeSession(sw_app, constants) as session:
                report = session.package_assembly(
                    entries, args.out_dir, assembly_name=args.assembly,
                    template=args.template, keep_open=args.keep_open,
                )
        elif args.command == "interference":
            if not Path(args.assembly).is_file():
                raise BridgeError(f"assembly file missing: {args.assembly}", status="FAIL")
            sw_app, constants = connect_solidworks()
            with SWBridgeSession(sw_app, constants) as session:
                report = session.run_interference(args.assembly, treat_coincidence_as_interference=args.coincidence)
        else:
            if not Path(args.model).is_file():
                raise BridgeError(f"model file missing: {args.model}", status="FAIL")
            sw_app, constants = connect_solidworks()
            with SWBridgeSession(sw_app, constants) as session:
                report = session.capture_views(args.model, args.out_dir, views=args.views)
    except BridgeError as exc:
        report = {
            "schema_version": 1,
            "command": args.command,
            "status": exc.status,
            "exit_code": EXIT_CODES[exc.status],
            "detail": str(exc),
        }
        emit(report, args.json)
        return report["exit_code"]
    except Exception as exc:
        report = {
            "schema_version": 1,
            "command": args.command,
            "status": "REVIEW",
            "exit_code": EXIT_CODES["REVIEW"],
            "detail": f"unexpected SolidWorks COM error: {exc}",
        }
        emit(report, args.json)
        return report["exit_code"]
    emit(report, args.json)
    return report["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
