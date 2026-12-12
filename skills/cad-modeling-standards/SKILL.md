---
name: cad-modeling-standards
description: >-
  Design, modify, or audit manufacturable mechanical parts and assemblies with an adaptive CAD harness for build123d,
  CadQuery, FreeCAD, OpenSCAD, SolidWorks, and Siemens NX (UG). Use deterministic GB/T and ISO/DIN standard lookup,
  FDM/CNC DFM, STEP/STL static interference, wall-thickness and motion audits, native CAD packaging, and four-view rendering.
---

# CAD Modeling Standards v1.8.0

## 1. Fast Toolchain Discovery

- Immediately after reading this file, replace `<skill_root>` with the actual directory containing this `SKILL.md` and run `python "<skill_root>/scripts/harness.py" env`. Do not substitute ad hoc probes.
- Reuse the session cache; run `harness.py env --refresh` only when tools change or fail. Respect the user's explicit CAD engine; otherwise follow `capability_matrix` and `recommended_workflow`. [CAD pipelines](references/pipelines.md) · [CLI reference](references/check.md#工具链探测)
- Run external CAD and Python QA in separate processes, exchanging STEP/STL in shared assembly coordinates and mm. Never add FreeCAD's bundled Python to `PYTHONPATH`. `harness.py audit/verify/motion` automatically forwards `.step` inputs to cached `cad_executable`.

## 2. Process, Architecture, and Industrial Shaping

- Before modeling, declare process, material, mm units, right-handed datums (primary plane A, axis B, clocking C), build/setup direction, loads, motion, and fit targets. Pause for missing process/material on precision, high-load, or metal/CNC jobs. For routine prototypes with no process specified, default to `FDM + PLA (0.4 mm nozzle, +Z)`, proceed through audit, and close with one sentence offering to switch process/material and recompute compensation.
- **Design Precedent Lookup**: Before multipart mechanisms, transmissions, housings, or fixtures, look up 1–2 physically validated open-source designs when online (e.g., `3D printable <mechanism> open source`) for topology, enclosure strategy, part count, and proportions only. Never copy unexplained dimensions or restricted drawings; derive all sizes from parametric datums. Offline, use established engineering practice.
- **Integrate and enclose**: Favor one-piece printed housings, U-shaped clevises, and ribbed mounts over thin-plate + standoff stacks. Recess drives, bearing seats, boards, and wiring inside cavities or skirts with service access and cable relief.
- **Shape along the load path**: Center joint end arcs on the pivot axis, taper outlines along loads, add rounded lightening slots where stiffness permits, fillet continuous vertical non-mating edges, apply 45° chamfers to bed-facing edges and lower overhangs, and blend rib roots at 0.5T–1T. Consult [features](references/features.md) and [patterns](references/modeling-patterns.md) only when needed.
- **2D drawings**: Follow projection markings (default first-angle), close dimension chains first, reproduce nominal dimensions unless adaptation is requested, and verify complex cavities with `--section`.

## 3. Standards, Off-the-Shelf Solids, and Axial Stack Closure

- Query `python "<skill_root>/scripts/harness.py" std <fastener|hole|bearing|pin|insert|actuator|fit> ... --json` before sizing interfaces. Default Chinese requests to `--std gbt` and English to `--std iso`/DIN; record standard numbers/editions or vendor sources in the BOM. Never fabricate standards for commodity parts. [Counterbores](references/gbt-152-3.md) · [Inserts](references/inserts.md) · [Fits](references/gbt-1800-2.md)
- Default unspecified motion mechanisms to powered designs. For primary load-bearing rotary joints, select standard rolling bearings via `harness.py std bearing` (e.g., 608-ZZ, 625-ZZ, 6808-ZZ) with bilateral support; avoid bare plastic pivots under load. Select out-of-catalog actuators independently from vendor specs and flag critical dimensions for physical verification.
- **Mandatory off-the-shelf solids & axial closure**: Whenever an assembly contains purchased actuators or bearings, include true-envelope reference solids (`servo_*`, `bearing_*`, or vendor STEPs) in the assembly, verify the full axial chain (`mounting flange -> output shaft -> horn/gear`), cable exit, and assembly/tool access before locking bracket thickness, and pass them via `--obstacle` to `harness.py audit` so they join interference, connectivity, and semantic rendering without false FDM wall/overhang failures.
- **Simplified standard fasteners**: For multipart assemblies, model key metric fasteners (e.g., GB/T 70.1 cap screws, joint pivot bolts) as threadless simplified envelope solids from `harness.py std` dimensions under `hardware/` so they participate in assembly, exploded views, and counterbore/motion clearance checks; never model true helical threads.
- Keep nominal dimensions, functional clearance, and process compensation separate (`D_model = OD_ref + 2*c_rad + delta_D`), applying compensation once. Separate locating (pins/registers) from fastening (clearance holes).

## 4. DFM Screening and Deterministic Acceptance Gate

| Process | Starting limits (redesign or validate below limit; consult [FDM](references/fdm.md) / [CNC](references/cnc.md) as needed) |
| --- | --- |
| FDM (0.4 mm nozzle, 0.2 mm layer) | Walls ≥ 1.2 mm (loaded ≥ 1.6 mm); per-side clearances 0–0.10 static / 0.15–0.25 removable / 0.25–0.40 moving; downward faces > 45° need support/bridge review; check Z-tension. |
| CNC (milling, no print comp) | Metal walls ≥ 0.8 mm (default `--measure-wall` floor), plastics ≥ 1.5 mm (`--wall 1.5`); vertical inside R ≥ tool R (prefer ≥ 1.1×); hole-basis H7 baseline. |

- **One closed single-shell solid per audit STL**: Export fabricated parts individually in shared assembly coordinates (print-plate STLs are optional extras only). Design inputs and `--obstacle` files must share one format per audit (STL+STL or STEP+STEP).
- **Mandatory audit before completion**: Run `harness.py audit` with actual `--process`, `--material`, `--measure-wall`, `--obstacle` (for reference parts), `--out-dir` (renders semantic `--clean` 4-view + `--section` when needed), and sampled motion sweeps (include relevant reference parts in `--motion-fixed`/`--motion-moving`; multi-solid reference STEPs are supported). Resolve all FAILs (walls, shells, interference), verify `backend_skipped` is `false` for STEP runs, and assess all REVIEWs (contacts, overhangs, bidirectional isolated-part alerts). Custom scripts may supplement only.
- **Never** use magic coordinates, merge moving parts, locate with bolt clearance holes, overconstrain with tight pins, mask zero thickness, fillet mating datums, mix radial/diametral compensation, treat AABB overlap as proof of penetration, or sacrifice core functional travel (such as closure range or required workspace) or squeeze moving clearances below process minimums merely to pass an interference check.

```sh
python "<skill_root>/scripts/harness.py" audit 01_base.stl 02_arm.stl --obstacle servo_mg996r.stl --process FDM --material PLA --measure-wall --out-dir out/mesh --section y=0
python "<skill_root>/scripts/harness.py" audit 01_base.step 02_arm.step --obstacle servo_mg996r.step --motion-fixed 01_base.step servo_mg996r.step --motion-moving 02_arm.step --joint rotate --axis 0,0,1 --range 0,90 --steps 19 --out-dir out/step
```

## 5. Native CAD Delivery and Reporting

- **Deliver native files for the user's CAD software**: Keep per-part `.step`/`.stl` for QA, and package native deliverables when targeting desktop CAD—for **SolidWorks**, run `python "<skill_root>/scripts/harness.py" sw package ... --out-dir out/sw` to convert parts one-by-one into `.SLDPRT` and assemble `.SLDASM` (never hand SolidWorks users a giant assembly STEP to parse live); deliver `.FCStd` for FreeCAD, `.prt` for NX, or `.py` + `.step` + `.stl` for Python/printing.
- Use `snake_case` filenames (include Chinese functional names in BOM/reports when delivering in Chinese). Deliver the four-view PNG, section PNG if needed, measured `audit` results, thinnest walls, risks/REVIEWs, and a concise BOM with standard numbers/sources and physical verification items (use the six-column table in [check.md](references/check.md#命名与报告) for formal releases).
