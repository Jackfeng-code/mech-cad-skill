# Changelog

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
