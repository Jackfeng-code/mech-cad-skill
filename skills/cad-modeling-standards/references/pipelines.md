# CAD engine pipelines

## Common handoff

Define the process, material, assembly datum and right-handed axes before modeling. Work in millimetres. Export one file per part with the component's assembly transform applied exactly once. Keep the native model and any full assembly export for delivery. Use a known length and a datum location to verify scale and position after export. STL coordinates carry no unit metadata.

Run CAD engines and downstream QA in separate processes. Use standalone Python with build123d or CadQuery for STEP checks. Keep FreeCAD's and NX's bundled Python isolated from the QA environment. The examples use a 20 × 12 × 3 mm block at assembly coordinates (25, 0, 0). Run them in a writable project output directory.

## build123d

Use parametric sketch and part operations in a standalone CAD interpreter. Apply the assembly placement to the final shape and export both formats from it. [Export API](https://build123d.readthedocs.io/en/stable/reference/import_export.html)

```python
from build123d import Solid, Unit, export_step, export_stl

part = Solid.make_box(20, 12, 3).translate((25, 0, 0))
if not export_step(part, "part_a.step", unit=Unit.MM):
    raise RuntimeError("STEP export failed")
if not export_stl(part, "part_a.stl", tolerance=0.02, angular_tolerance=0.1):
    raise RuntimeError("STL export failed")
```

## CadQuery

Build independent workplanes or shapes, place each using the assembly datum and export the placed solid. If using an assembly object, retain its component placements in the assembly STEP and also export each placed instance separately. [Export API](https://cadquery.readthedocs.io/en/stable/importexport.html)

```python
import cadquery as cq

part = cq.Workplane("XY").box(20, 12, 3, centered=False).translate((25, 0, 0))
cq.exporters.export(part, "part_a.step")
if not part.val().exportStl("part_a.stl", tolerance=0.02, angularTolerance=0.1, relative=False):
    raise RuntimeError("STL export failed")
```

## FreeCADCmd

Build with document objects and GUI-independent workbench APIs. Recompute before exporting. Use a parametric feature's final shape when replacing the example box. Bake the occurrence transform into the exported shape or object placement. Save this script as `export_part.FCMacro` and invoke the FreeCAD command executable as shown. [Headless FreeCAD](https://reqrefusion.github.io/FreeCAD-Documentation-html/wiki/Headless_FreeCAD.html)

```python
from pathlib import Path
import FreeCAD as App
import MeshPart

out = Path.cwd()
document = App.newDocument("handoff")
block = document.addObject("Part::Box", "PartA")
block.Length, block.Width, block.Height = 20, 12, 3
block.Placement.Base = App.Vector(25, 0, 0)
document.recompute()
shape = block.Shape
shape.exportStep(str(out / "part_a.step"))
mesh = MeshPart.meshFromShape(Shape=shape, LinearDeflection=0.02,
                              AngularDeflection=0.1, Relative=False)
mesh.write(str(out / "part_a.stl"))
App.closeDocument(document.Name)
```

```sh
FreeCADCmd export_part.FCMacro
```

Check that both files were created and can be read. FreeCAD builds differ in how they load a startup file. If a build opens its console, run the script there with `exec(open("export_part.FCMacro").read())`. Use the resulting STEP in a separate QA process.

## OpenSCAD

Keep the part choice and common datum in the SCAD model, then render each part to its own STL. This pipeline has an STL handoff. OpenSCAD's CLI can override the part selector with `-D`. [OpenSCAD CLI manual](https://files.openscad.org/documentation/manual/Using_OpenSCAD_in_a_command_line_environment.html)

```openscad
part = 0;
module part_a() { translate([25, 0, 0]) cube([20, 12, 3]); }
module part_b() { translate([50, 0, 0]) cube([20, 12, 3]); }
if (part == 0) part_a();
if (part == 1) part_b();
```

```sh
openscad -o part_a.stl -D part=0 export_parts.scad
openscad -o part_b.stl -D part=1 export_parts.scad
```

## SolidWorks

Separate the **QA exchange layer** (per-part `.step`/`.stl` for `harness.py audit`) from the **user-facing native deliverable layer** (`.SLDPRT` + `.SLDASM`). Never hand a SolidWorks user a giant multi-part assembly `.step` to open directly—SolidWorks 3D Interconnect and real-time STEP healing spike CPU/RAM and leave external links.

### Recommended track: Per-part Python modeling + `sw_bridge.py` native packaging

Run `harness.py sw package` (Windows + licensed SolidWorks + `pywin32` in the launcher Python) after `harness.py audit` passes:

```sh
python "<skill_root>/scripts/harness.py" sw package 01_base.step 02_arm.step servo_mg996r.step --out-dir out/sw --assembly desktop_arm.SLDASM --json
python "<skill_root>/scripts/harness.py" sw interference out/sw/desktop_arm.SLDASM --json
python "<skill_root>/scripts/harness.py" sw views out/sw/desktop_arm.SLDASM --out-dir out/sw/views --json
```

Critical SolidWorks COM rules enforced by `scripts/sw_bridge.py` (and required in any custom `pywin32` script):

1. **Per-part conversion + immediate `CloseDoc`**: Convert each single-part `.step` silently via `LoadFile4` (hiding both `swDocPART` and `swDocASSEMBLY`, checking `doc.GetType()` so an assembly-typed multi-body STEP saves as `.SLDASM` instead of force-saving `.SLDPRT`) and immediately call `CloseDoc` before converting the next file so memory stays flat. Validate unique case-insensitive stems first because SolidWorks silently reuses same-name parts already open in memory.
2. **Temporarily disable `3D Interconnect` and restore in `try...finally`**: Disable `swMultiCAD_Enable3DInterconnect`, `swImportAutoRunImportDiagnostics`, and `swImportMultBodyAsPartData` (and map neutral assembly structure to multibody part) before `LoadFile4` so `.SLDPRT` files own native imported geometry instead of breaking when `.step` files move. Always restore all toggled/integer preferences, `CommandInProgress`, `DocumentVisible`, `Visible`, and `ActiveView.EnableGraphicsUpdate` inside `try...finally`.
3. **Never rely on `AddComponent5(..., 0, 0, 0)` for shared-coordinate alignment**: `AddComponent5` places the part's **bounding-box center** at `(X, Y, Z)` and auto-fixes the first inserted component. After insertion, check `comp.IsFixed()` → `UnfixComponent()` if needed → assign `comp.Transform2 = math_util.CreateTransform(VARIANT(VT_ARRAY | VT_R8, array16))` with column-major rotation and **meters** (`mm / 1000.0`) → `FixComponent()`. Under late-bound `pywin32`, call `_FlagAsMethod("CreateTransform")` before calling `CreateTransform` and pass `VARIANT(VT_DISPATCH, None)` (not bare `None`) to `SaveAs`/`Select4` dispatch parameters.
4. **Dynamic template lookup, lightweight resolution, and visible locale-independent views**: Query `GetUserPreferenceStringValue(swDefaultTemplateAssembly)` instead of hardcoding `.asmdot` paths; call `ResolveAllLightWeightComponents(True)` + `ForceRebuild3(False)` before `InterferenceDetectionManager`; and ensure `sw.Visible = True`, `EnableGraphicsUpdate = True`, and `GraphicsRedraw2()` when capturing views with `ShowNamedView2("", swStandardViews_e)` (e.g., `swIsometricView = 7`).

### Direct native feature-tree track (when editable SolidWorks sketches are explicitly requested)

When the user specifically asks for an editable SolidWorks feature tree, drive SolidWorks via `pywin32` COM or VBA using metric templates, convert API feature coordinates to metres (`mm / 1000.0`), and export per-part `.step`/`.stl` in shared assembly coordinates for `harness.py audit`. Always restore any modified export preferences. [SaveAs API](https://help.solidworks.com/2022/english/api/sldworksapi/solidworks.interop.sldworks`solidworks.interop.sldworks.imodeldocextension`saveas.html) · [STL preferences](https://help.solidworks.com/2013/English/Api/swconst/FileSaveAsSTLOptions.htm)

```vb
Private Sub ExportActivePart(ByVal doc As SldWorks.ModelDoc2, ByVal outputFile As String)
    Dim errors As Long, warnings As Long, saved As Boolean
    doc.ClearSelection2 True
    saved = doc.Extension.SaveAs(outputFile, swSaveAsCurrentVersion, _
                                swSaveAsOptions_Silent, Nothing, errors, warnings)
    If Not saved Or errors <> 0 Then
        Err.Raise vbObjectError + 1, "ExportActivePart", "Export failed: " & errors
    End If
    If warnings <> 0 Then Debug.Print outputFile & " warnings=" & warnings
End Sub
```

## Siemens NX / UG

Run the Python journal in the installed, licensed NX runtime. Resolve the launcher using `harness.py env` or register it with `--set-tool nx=PATH`. Discovery uses `UGII_BASE_DIR`, `UGII_ROOT_DIR`, common Windows install directories, and uninstall records. `ugraf.exe` establishes installation presence. Batch execution requires `run_journal.exe`. Discovery does not start NX or verify license checkout.

Use the metric part template and model in absolute assembly coordinates. For assembly occurrences, export solids with their occurrence transform and verify the placement on reimport. The single-solid journal below illustrates the modern `StepCreator` API. Record a STEP and an STL export with the target NX release to confirm translator settings and enum names before using it in a batch. Supply a matching STEP settings file from the local translator configuration. [NX Open Python session](https://www.youtube.com/watch?v=H6SYmr7KIGY) · [STEP creator](https://nxopencsdocumentation.thescriptingengineer.com/NX2022_1/NXOpen.StepCreator.html) · [STL creator](https://docs.tech-plm.ru/documentation/external/PL20230425447184281/en-US/custom_api/nx_open_c_plus_plus_ref/a74617.html) · [Batch journal syntax](https://inteliscience.net/wp-content/uploads/2026/11/inteliScience-NX-Open-Starter-Guide-EN.pdf#page=11)

```python
from pathlib import Path
import sys
import NXOpen
import NXOpen.Features

def main(output_dir, step_settings):
    output = Path(output_dir).resolve()
    output.mkdir(parents=True, exist_ok=True)
    session = NXOpen.Session.GetSession()
    part = session.Parts.NewBaseDisplay(str(output / "part_a.prt"), NXOpen.BasePart.Units.Millimeters)
    mark = session.SetUndoMark(NXOpen.Session.MarkVisibility.Invisible, "Build handoff part")
    block = part.Features.CreateBlockFeatureBuilder(NXOpen.Features.Feature.Null)
    try:
        block.Type = NXOpen.Features.BlockFeatureBuilder.Types.OriginAndEdgeLengths
        block.SetOriginAndLengths(NXOpen.Point3d(25.0, 0.0, 0.0), "20", "12", "3")
        block.SetBooleanOperationAndTarget(NXOpen.Features.Feature.BooleanType.Create, NXOpen.Body.Null)
        feature = block.CommitFeature()
    finally:
        block.Destroy()
    if session.UpdateManager.DoUpdate(mark):
        raise RuntimeError("NX model update failed")
    bodies = feature.GetBodies()
    save_status = part.Save(NXOpen.BasePart.SaveComponents.FalseValue,
                            NXOpen.BasePart.CloseAfterSave.FalseValue)
    save_status.Dispose()

    step = session.DexManager.CreateStepCreator()
    try:
        step.ExportAs = NXOpen.StepCreator.ExportAsOption.Ap242
        step.ExportFrom = NXOpen.StepCreator.ExportFromOption.DisplayPart
        step.SettingsFile = str(Path(step_settings).resolve())
        step.ObjectTypes.Solids = True
        step.ExportSelectionBlock.SelectionScope = NXOpen.ObjectSelector.Scope.SelectedObjects
        step.ExportSelectionBlock.SelectionComp.Add(bodies)
        step.InputFile = part.FullPath
        step.FileSaveFlag = False
        step.ProcessHoldFlag = True
        step.OutputFile = str(output / "part_a.step")
        step.Commit()
    finally:
        step.Destroy()

    stl = session.DexManager.CreateStlCreator()
    try:
        stl.ExportSelectionBlock.Add(bodies)
        stl.ChordalTol = 0.02
        stl.OutputFile = str(output / "part_a.stl")
        stl.Commit()
    finally:
        stl.Destroy()

    for filename in ("part_a.step", "part_a.stl"):
        if not (output / filename).stat().st_size:
            raise RuntimeError(f"Empty export: {filename}")

if __name__ == "__main__":
    main(*sys.argv[1:])
```

Run from an NX-configured command prompt with the full launcher path located by discovery if it is outside PATH. Start with an empty output directory. Replace the settings filename with the translator settings for the installed release.

```bat
run_journal.exe export_part.py -args out step_ap242.def
```

## Downstream checks and fallback

- STEP handoff with a standalone backend supports solid interference and separation metrics. Run an STL companion audit separately when checking mesh closure, ray-sampled wall thickness or STL views. Each assembly audit should use one geometry format per set of instances.
- With no standalone STEP backend, export STL in common mm coordinates and record STEP interference as unchecked. STL checks require NumPy. The solver can use SciPy when available and otherwise uses the NumPy path. Near contact and unresolved cases require review.
- For a single moving group use fixed and moving exports in the same format. Set the axis, origin and range in assembly coordinates. Translation uses mm and rotation uses degrees. Refine the sampling near stops or narrow clearances. Record any contact that the design allows.
- Four-view and sectional PNGs require STL inputs, NumPy and Matplotlib. Review the visual output, the unverified checks in each report, tool access, strength and assembly/disassembly sequence separately. If there is no usable modeling engine, accept existing STL files for QA when NumPy is available.
- Discovery reports an additive capability matrix and a recommended workflow. `qa_command` and `render_command` contain argv arrays or null. Replace the example part filenames with your exports. Availability records detected executables and packages. Verify actual runtime and license access before relying on an external CAD engine.

Set `SKILL_DIR` to the installed skill directory. The commands below use POSIX shell syntax. The report and any images go to `out`. Without `--out-dir` the audit writes `audit_report.json` in the current directory and skips rendering. Use a separate output directory for each concurrent audit.

```sh
python "$SKILL_DIR/scripts/harness.py" env --no-cache
python "$SKILL_DIR/scripts/harness.py" std hole M3 --kind counterbore --std iso --json
python "$SKILL_DIR/scripts/harness.py" std fit 22 --hole H7 --shaft g6 --json
python "$SKILL_DIR/scripts/harness.py" audit part_a.stl part_b.stl --process FDM --material PLA \
    --measure-wall --motion-fixed part_a.stl --motion-moving part_b.stl --joint translate \
    --axis 1,0,0 --range 0,5 --steps 11 --out-dir out --section y=6
```

Exit codes are 0 for PASS, 1 for FAIL and 2 for REVIEW. A failing child takes precedence over a review. A report only lists PNGs produced by that run. Choose a STEP-capable interpreter for an audit with STEP inputs. The standalone scripts are also available through `env`, `std`, `verify`, `motion` and `render`.

The standard lookup reads the skill's reference tables. For ISO countersinks it returns reference identifiers and no dimensions. For absent sizes such as bearing `6200` it exits with code 2. Use the source edition shown in each result, and confirm supplier dimensions for commodity inserts.
