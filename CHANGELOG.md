# Changelog

## v1.8.0

- Slimmed `SKILL.md` to 52 lines with zero duplication around five core pillars: fast toolchain discovery, cross-category architecture and industrial shaping (including physically validated open-source precedent lookup and one-piece enclosures), off-the-shelf reference solids with closed axial chains and simplified threadless fasteners, single-shell deterministic audits (preserving functional travel and process clearances), and native CAD deliverables matching the user's software.
- Hardened `detect_env.py` with strict shared/per-call timeouts and fair drive-interleaved two-level venv scanning so Windows discovery never hangs and reliably finds independent CAD venvs (such as `D:\CAD_Tools\cad_env\Scripts\python.exe`) plus `win32com` readiness when SolidWorks is installed.
- Updated `harness.py` to automatically forward `.step`/`.stp` checks in `audit`, `verify`, and `motion` to the cached `cad_executable` (with `CAD_HARNESS_REEXEC=1` recursion guard), explicitly flag `BACKEND_SKIPPED` when no STEP backend is available, accept `audit --json`, forward `--obstacle` to both checks and views, and dispatch `harness.py sw`.
- Unified `lookup_std.py pin --std {gbt,iso}` and enriched all five catalog actuators (`MG996R`, `SG90`, `MG90S`, `STS3215`, `NEMA17`) in `data/standards.json` with `axial_chain_mm` and `cable_exit` data.
- Upgraded `check.py` with read-only multi-solid/multi-shell `--obstacle` support (same-format validated, AABB-prefiltered for multi-solid STEP), bidirectional `assembly_connectivity` isolated-part checks (`> 2.0 mm` REVIEW), CNC default metal wall floor (`0.8 mm`, overridable via `--wall`; documented in `references/cnc.md`), Top-5 spatially deduplicated `thin_regions` with configurable `--wall-samples`, and FDM connected-patch overhang filtering (`area < 4 mm²` AND `span < 4 mm` with raw metrics preserved).
- Added optional `scripts/sw_bridge.py` and updated `references/pipelines.md` for lightweight per-part STEP→`.SLDPRT` conversion (immediate `CloseDoc` memory release, `3D Interconnect` disabled and restored in `try...finally`, explicit `Transform2` in metres after `AddComponent5` + `UnfixComponent`, dynamic `.asmdot` lookup), native `InterferenceDetectionManager` JSON reports, and locale-independent `swStandardViews_e` captures.
- Upgraded `render_views.py` with stepped industrial semantic colors, dual-light hemisphere shading with subtle specular highlights, `--dual-iso` front-right/rear-left showcase views, `--explode` orthogonal-axis auto explosion, and `--explode-plan` hierarchical coaxial exploded views with dashed trace lines and ISO 6433 magnetic-line numbered callout balloons; fixed legend clipping via role grouping under `--palette semantic --clean` and dynamic column wrapping in non-clean/`indexed` modes; defaulted `harness.py audit` four-view PNGs to `--palette semantic --clean`.
- Added Windows Antigravity physical-copy (no cross-drive Junction) installation notes to `README.md` and `README.en.md`, removed empty root `out/`, and expanded dual-environment regression tests (`95/95` minimal Python, `102/102` standalone CAD Python).

## v1.7.1

- Added a five-model actuator catalog and `harness.py std actuator` for mounting envelopes, interfaces, sources, and FDM fit allowances.
- Defaulted motion mechanisms to powered designs and documented independent component selection beyond the catalog.
- Documented joint profiles, edge treatments, rib transitions, and compact cavities. Added semantic colors, grouped legends, and `--clean` rendering while retaining the indexed palette.
- Added a blind A/B comparison of two 4-DOF desktop-arm designs, with sampled wall-thickness results and views rendered from the 36-solid Skill-assisted assembly.
- Documented Google Antigravity desktop installation and skill invocation in both READMEs.

## v1.7.0

- Added an adaptive capability matrix for build123d, CadQuery, FreeCADCmd, OpenSCAD, SolidWorks, and Siemens NX / UG, with recommended workflows and STL-only fallback.
- Added deterministic metric lookup through `data/standards.json` and `lookup_std.py`, including GB/T and DIN counterbore differences, supplier insert data, and limit fits.
- Added `harness.py` as the unified CLI for discovery, standards lookup, static checks, motion checks, and rendering. Its `audit` command writes a combined JSON report and optional views.
- Reworked `SKILL.md` as an English core with bilingual standards routing, process and datum requirements, and the unified audit workflow.
- Added a lightweight `pyproject.toml` with `uv` extras for minimal STL QA, build123d, and CadQuery. Updated both READMEs and refreshed the self-test evidence.

## v1.6.0

- Added per-pixel depth testing for STL faces and feature edges, plus PCB assembly and section previews.
- Added `check.py --json` with versioned check records, numeric measurements, and the existing exit codes.
- Added Skills CLI installation commands to the English and Chinese READMEs.
- Added metric GB/T and ISO/DIN selection to the skill, including language-based defaults, cross-references and counterbore differences across the existing 12 tables, and supplier-based heat-set insert examples.
- Added `check_motion.py` for sampled single-joint STL/STEP collision checks, contact handling, and JSON motion reports.

## v1.5.1

- Added a reproducible PCB enclosure fit demo with STL and STEP fixtures covering interference, contact, and clearance.
- Made STL self-test expectations work with both the SciPy and NumPy paths. Added Python 3.12 CI for the self-test and demo with NumPy and Matplotlib as the only direct dependencies.
- Updated the English and Chinese READMEs with measured PCB fit results, a reproduction command, and the Codex Skills documentation link.

## v1.5.0

- Added quick prototyping and formal delivery modes, modeling patterns, and sectional review for 2D drawing reconstruction.
- Added ray-cast wall-thickness sampling for closed, single-shell STL parts and section options for headless four-view rendering.
