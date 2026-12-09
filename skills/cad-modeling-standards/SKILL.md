---
name: cad-modeling-standards
description: >-
  Design, modify, or audit manufacturable mechanical parts and assemblies with an adaptive CAD harness for build123d,
  CadQuery, FreeCAD, OpenSCAD, SolidWorks, and Siemens NX (UG). Use deterministic GB/T and ISO/DIN standard lookup,
  FDM/CNC DFM, STEP/STL static interference, wall-thickness and motion audits, and four-view and section rendering.
---

# CAD Modeling Standards v1.7

## Adaptive Startup

- On first use in a session, run `python "<skill_root>/scripts/harness.py" env`. Reuse the cached result. Run with `--refresh` when tools change, are registered, or a recorded tool fails.
- Respect the user's explicit modeling or drawing engine. Otherwise choose using `capability_matrix` and `recommended_workflow`. If the chosen engine is missing or discovery reports diagnostics, explain the search scope and registration options. [CAD Engine Pipelines](references/pipelines.md) · [Discovery and registration](references/check.md#工具链探测)
- Use `python_env.cad_executable`, when available, to launch standalone Python CAD and STEP audits. Run external CAD and Python CAD/QA in separate processes. Exchange only STEP/STL in shared assembly coordinates and mm. Never add FreeCAD's bundled Python to `PYTHONPATH`.

## Process and Datum Declaration

- Before modeling, declare each part's process, material and grade, mm units, right-handed coordinates and datums, build or setup direction, loads and motion, and fit target. Use known conditions. When process or material is missing for a precision fit, a high-load part, or a job with clear process ambiguity such as metal/CNC work, ask and pause final solid definition. Parameter and risk notes can proceed.
- For routine rapid prototypes with no specified process, state the default assumption `FDM + PLA (0.4 mm nozzle, +Z)`, substituting the user's material if specified. Proceed with the first model and `harness.py audit`. End the delivery with one sentence offering to switch process or material and recalculate compensation.
- Calibrate PETG separately. Print along +Z by default and record the assembly-to-print transform. Use the FDM rules and consult their process differences for SLA or SLS. [FDM rules](references/fdm.md)
- For CNC, clear print compensation and reselect tolerance grades, cutter and workholding by function. Regenerate and recheck affected parts. For mixed processes, calculate the limits on both sides of each interface. [CNC rules](references/cnc.md)

### 2D Drawings and Sketches

- Follow projection markings. If absent, start with first-angle projection and record uncertainties. List the primary datum, envelope, critical holes, slots, threads, tolerances and ambiguous callouts. Close the dimension chain before building.
- Reproduce nominal drawing dimensions and record process risks separately. Apply and itemize compensation only when the user requests adaptation for prototyping, redesign, or a new design.
- For complex cavities or models reconstructed from sections, use `--section` and verify the corresponding drawing view and cut plane. Check each boss, rib, hole and slot before delivery.

## Deterministic Standards

- First run `python "<skill_root>/scripts/harness.py" std ... --json` for fasteners, clearance holes, counterbores, countersinks, bearings, pins, heat-set inserts and ISO 286-2 fits. Use `fastener`, `hole`, `bearing`, `pin`, `insert` or `fit`. Read references as needed for process guidance or details outside the lookup. Cross-check selections at mating interfaces.
- Use the user's explicit standard. Otherwise default Chinese input to GB/T and English input to ISO and applicable metric DIN. Pass `--std gbt` or `--std iso` explicitly where supported. Use the selected edition's dimensions and disclose differences such as GB/T 152.3 versus DIN 974-1 for ISO 4762 screw heads. Record standard numbers and editions in drawings and the BOM. [Counterbore comparison](references/gbt-152-3.md)
- Check company standards and supplier specifications before formal drawings, critical fits or purchasing. Select commodity parts such as heat-set inserts and MR bearings using supplier drawings and measured dimensions. Validate inserts with test coupons. Never assign fabricated GB/T or ISO numbers. [Insert guidance](references/inserts.md)

## From Interfaces to Solids

1. Define separate components, shared assembly coordinates and degrees of freedom. Derive hole patterns, registers and mating surfaces from primary plane A, center axis B and clocking feature C, for example `x_i = x_B + (i - (n-1)/2) * pitch`.
2. Prefer off-the-shelf metric fasteners, bearings, guides, and pins over custom plastic equivalents unless the user explicitly asks for monolithic printed threads or pivots. Size parts for load and consolidate diameters, lengths and tools.
3. Keep nominal and measured values, functional clearance and process compensation distinct. Record the source of `OD_ref` in `D_model = OD_ref + 2*c_rad + delta_D`. Apply compensation once across CAD and the slicer.
4. Build the main solid, load path and interfaces before structural root fillets and ribs. Recheck net sections after holes and slots. Add cosmetic edge breaks last, away from mating surfaces. Protect shoulders, datums and seals. Prefer 45° chamfers at print-bed edges.
5. Check cantilever roots, material around holes, broad thin walls and abrupt section changes. Follow the load path when widening sections, relocating holes, adding ribs or tapering transitions. Recheck tool access and motion clearance.
6. Shape joint and link ends with arcs concentric to the pivot and taper the outline along the load path. Use the same radii where practical to avoid stacked block and plate silhouettes.
7. Fillet continuous vertical non-mating edges, chamfer bed-facing edges and lower overhangs at 45°, and blend rib roots with radii of 0.5T–1T (T is rib thickness). Use rounded slots and compact drive pockets where wall thickness and stiffness permit.

Use the feature library for interface construction and the modeling patterns for skeletons, Boolean failures, feature history and complex mechanisms. [Feature library](references/features.md) · [Modeling patterns](references/modeling-patterns.md)

### Actuator Interfaces

- For motion mechanisms such as arms, grippers, gimbals and linear stages, default to a powered design when the actuator is unspecified. Include the drive cavity and the transmission, spline or horn interface. Prefer bilateral or bearing support to limit cantilever loading and wear. Use a manual friction lock only when requested.
- Start with `lookup_std.py actuator <model> --json` or `harness.py std actuator <model> --json`. Independently select suitable parts beyond the catalog and complete the design. Check manufacturer drawings where available and flag any critical envelopes that need physical verification in the BOM and delivery notes.
- Require passing `harness.py audit` checks for fabricated parts and their assembly, including STL closure, wall thickness, interference and sampled travel for applicable joints. Use STEP for solid interference when available and STL companions for mesh checks.

## Assembly and Disassembly

- Separate locating from fastening. Use registers or pins for alignment, clearance holes for fastener passage, and asymmetry to prevent reversed assembly. After locating on a plane, consider a round pin and a slot relieved along the line joining the pins. Check the remaining degrees of freedom.
- For press fits, check maximum interference, insertion force and removal access. For clearance fits, compute `Cmin = hole_min − shaft_max` and `Cmax = hole_max − shaft_min`. For moving parts, budget position error, tilt, thermal change and deflection. Check full travel, endpoints and intermediate extremes.
- Evaluate the actual insertion and reverse removal order. Reserve space for screws, washers, wrench insertion and swing, screwdrivers and pin extraction. Check whether earlier parts block holes.

## DFM Screening

FDM starting points apply to PLA/PETG, a 0.4 mm nozzle, 0.4 mm line width and 0.2 mm layers. Redesign below the suggested limits or provide validation.

| Item | Acceptance and action |
| --- | --- |
| FDM walls | Ordinary walls ≥3 line widths (1.2 mm). Loaded zones start at ≥4 (1.6 mm), then check strength. |
| FDM clearance per side | Coupon starting ranges in mm are 0–0.10 for static mating, 0.15–0.25 for removable and 0.25–0.40 for moving fits. Calibrate interference separately. |
| FDM overhang and load | Check supports or bridging when a downward face deviates more than 45° from vertical. Check layer separation under principal Z tension. |
| CNC pocket corners | Vertical inside radius R ≥ cutter radius. Prefer margin, avoid sharp corners and check flute length and holder access. |
| CNC fits | Default to hole-basis H7 for 1–120 mm. Recalculate from limit deviations and exclude print compensation. [Fit table](references/gbt-1800-2.md) |

## Critical Anti-patterns

Never use magic coordinates, merge moving parts, locate with bolt clearance holes, overconstrain with multiple tight pins or datums, mask zero thickness with overlapping Booleans, fillet every edge into functional surfaces, mix radial and diametral compensation, invent standards for commodity parts, or treat AABB overlap as proof of penetration.

## Unified Audit Checklist

- **Rapid prototyping (default)** requires declared process and material, datum-driven modeling, an actual audit and visual review of the four views. Use `--measure-wall` as needed on critical FDM parts. Report only key parameters, changes, measured `audit` results, and risks that need review. Keep the wording brief.
- **Formal delivery** applies to released drawings, outside manufacturing or requested full review. Perform the full DFA review and verify standards, editions and limit dimensions. Record evidence and retests in the six-column report. [Reporting template](references/check.md#命名与报告)
- [ ] Run `python "<skill_root>/scripts/harness.py" audit ...` from the model directory. Resolve inputs from the working directory before the skill root. Export each part in assembly coordinates and use one geometry format per assembly audit. Pass matching process and material when checking manufacturing conditions. [Audit and export details](references/pipelines.md#downstream-checks-and-fallback)
- [ ] Record process, material, datums, parameter sources, specs and review items for each part. Regenerate and check linked holes after parameter changes. Check walls, overhangs, layer direction or toolpaths, cutter radius and workholding. Record the thinnest location and its threshold.
- [ ] Recalculate limit fits and verify tool envelopes, assembly and removal sequences, allowed contacts and intentional interference. Sample rotary or linear motion and revisit endpoints and narrow clearances. Check for collisions between samples. [Motion options](references/check.md#运动扫掠检查)
- [ ] Deliver a full assembly file when the engine supports it, plus per-part STL for visual four-view review. Use `--section` for complex cavities, threaded engagement or nested fits. For high-face-count assemblies with full STEP interference verified, check each STL for closure and applicable FDM overhangs and use `harness.py render` to make assembly views. The duplicate STL pairwise check is optional in that case.
- [ ] Use `snake_case` for model and view filenames. Use snake_case English filenames in the delivery manifest, BOM, and report (include Chinese functional names when delivering in Chinese). State missing backends, skipped checks and coverage gaps. Rerun affected parts and all mating interfaces after local edits. Require assembly-wide evidence for assembly acceptance.

```sh
python "<skill_root>/scripts/harness.py" audit body.stl cover.stl --process FDM --material PLA --measure-wall --out-dir out/mesh --section y=0
python "<skill_root>/scripts/harness.py" audit frame.step arm.step --motion-fixed frame.step --motion-moving arm.step --joint rotate --axis 0,0,1 --range 0,90 --steps 19 --out-dir out/step
```
