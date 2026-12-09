# Changelog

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
