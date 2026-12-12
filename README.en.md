[简体中文](README.md) | **English**

# CAD Modeling Standards

[![CI](https://github.com/Jackfeng-code/mech-cad-skill/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Jackfeng-code/mech-cad-skill/actions/workflows/ci.yml)

**Catch assembly clashes and thin walls in AI-generated parts before you print or machine them.** This [Agent Skill](https://agentskills.io/specification) combines an adaptive CAD harness, deterministic standards lookup, and STEP/STL audits.

![Skill v1.8.0 desktop 4-DOF arm shown in side-by-side front-right and rear-left isometric views](docs/assets/desktop_arm_dual_iso.png)

![Coaxial exploded assembly view of the desktop 4-DOF arm with dashed trace lines and ISO 6433 magnetic-line callout balloons](docs/assets/desktop_arm_exploded.png)

<details>
<summary>Engineering four-view drawing (stepped semantic palette + dual-light shading)</summary>

![Desktop 4-DOF arm with front, top, right, and isometric views](docs/assets/desktop_arm_4view.png)

</details>

## Blind A/B benchmark · 4-DOF desktop arm

Both design runs used the same brief Chinese prompt in Google Antigravity desktop with zero preset geometry or architecture. The Skill (`v1.8.0`) was loaded only in Group B. The visuals above are rendered directly from all 28 assembly-position STLs of Group B (11 printed parts + 5 servos + 6 rolling bearings + 6 threadless simplified GB/T 70.1 fastener sets) via `harness.py render` using pure NumPy and Matplotlib.

| Check | A · No Skill (baseline) | B · Skill v1.8.0 (Antigravity run) |
| --- | --- | --- |
| Actuators & axial chain | No off-the-shelf reference solids; axial stack unclosed | 3 × MG996R + 2 × MG90S with **J1–J5 axial stacks closed** (actuators & hardware modeled into assembly) |
| Joint bearings & standards | **0 bearings, 0 standards** | **6 × GB/T 276 rolling bearings** (608 / 605 / 604) + **6 × GB/T 70.1 simplified fastener sets** |
| Sampled print wall thickness | **4/10 STL parts FAIL** (< 1.2 mm), minimum **0.52 mm** | **11/11 STL parts PASS**, 0 FAIL, minimum **1.30 mm** |
| Static interference | No full-assembly clash closure | **OCCT 176/176 pairs, 0 interferences** (including `--obstacle` hardware & bidirectional connectivity) |
| Sampled travel | **0 motion sweeps** | **7 STEP motion sweeps all PASS** |

Both groups were audited per unique printed STL with the same `check.py --measure-wall --process FDM --material PLA` command; Group B static and motion checks ran via `harness.py audit` in a standalone OCCT/CAD Python environment. Physical fit tolerances, structural load capacity, and unsampled travel between discrete steps still require physical verification during prototyping.

- **Metric (GB/T & ISO)** fasteners and fits, with relevant metric DIN references. An explicit standard choice takes priority. Otherwise Chinese requests default to GB/T, and English requests default to ISO and applicable DIN. Geometry uses mm, right-handed coordinates, and +Z as the default print direction.
- **Headless industrial visual QA** with stepped role-based colors (matching symmetric left/right pairs) and dual-light hemisphere shading, supporting `--clean` four-views, `--dual-iso` front-right/rear-left showcase views, `--explode` / `--explode-plan` coaxial exploded views (with dashed trace lines and ISO 6433 magnetic-line callout balloons), and `--section` plane clipping. Use `--palette indexed` for the original cycling palette.

## When to use

Use the Skill to design a custom bracket, housing, or fixture, check FDM/CNC manufacturability, review interfaces and tool access, or compare key features against a drawing before delivery. [Modeling patterns](skills/cad-modeling-standards/references/modeling-patterns.md) covers datum-driven layouts, robust Boolean operations, and feature order.

### Adaptive CAD toolchain

`harness.py env` reports availability, modeling mode, export formats, supported checks and fallback notes in `capability_matrix`. `recommended_workflow` gives the engine, handoff format and QA and rendering commands for the current environment. The user's explicit engine choice takes priority. [CAD engine pipelines](skills/cad-modeling-standards/references/pipelines.md)

| Engine | Modeling mode | Handoff formats |
| --- | --- | --- |
| build123d | Headless Python | STEP, STL |
| CadQuery | Headless Python | STEP, STL |
| FreeCADCmd | Headless CLI | STEP, STL |
| OpenSCAD | Headless CLI | STL |
| SolidWorks | VBA macro or COM / `sw_bridge.py` native packaging | STEP, STL, `.SLDPRT`/`.SLDASM` |
| Siemens NX / UG | NX Open journal CLI via `run_journal` | STEP, STL |

The STL-only fallback accepts existing meshes. Run external CAD and Python CAD in separate processes, using mm and common assembly coordinates at handoff. Keep FreeCAD's bundled Python out of `PYTHONPATH`. Use the detected `cad_executable` for STEP audits.

### Limits

- Complex castings with multiple section views still need manual review in CAD. Section PNGs support visual inspection, with open cut surfaces. Automatic 2D drawing generation and FEA strength analysis remain on the roadmap.
- STEP checks require an available backend. STL interference checks are subject to geometry and candidate-pair limits. Ray casting reports the thinnest sampled span between roughly opposing faces and may miss narrow regions.
- The cross-checked metric tables identify the applicable standards and dimensional differences. Verify company requirements or supplier specifications before issuing drawings, specifying critical fits, or purchasing parts.

## Install

Use the Skills CLI with Node.js. List the available skills, then install `cad-modeling-standards`.

```sh
npx skills add Jackfeng-code/mech-cad-skill --list
npx skills add Jackfeng-code/mech-cad-skill --skill cad-modeling-standards
```

### Manual installation

Copy the complete `skills/cad-modeling-standards` folder into `~/.agents/skills/` for Codex user scope or `.agents/skills/` in the target project. From the repository root, you can also link the folder using either command below. Check any existing same-name entry before creating a link.

<details>
<summary>Windows PowerShell · directory junction</summary>

```powershell
$skillRoot = Join-Path $HOME '.agents/skills'
New-Item -ItemType Directory -Force -Path $skillRoot | Out-Null
New-Item -ItemType Junction -Path (Join-Path $skillRoot 'cad-modeling-standards') -Target (Resolve-Path './skills/cad-modeling-standards').Path
```

</details>

<details>
<summary>macOS / Linux · symbolic link</summary>

```sh
mkdir -p "$HOME/.agents/skills"
ln -s "$(pwd -P)/skills/cad-modeling-standards" "$HOME/.agents/skills/"
```

</details>

In Codex, invoke `$cad-modeling-standards`. For another compatible client, use its Skill import location. See the [Codex Skills guide](https://developers.openai.com/codex/skills).

### Google Antigravity desktop

Copy the complete `skills/cad-modeling-standards` folder to one of these locations (**on Windows, copy the folder physically instead of creating a cross-drive Junction**, because cross-drive Junctions are skipped by Antigravity's skill scanner).

- Project scope uses `<workspace>/.agents/skills/cad-modeling-standards/`. The legacy `.agent/skills/` folder is also supported.
- Global scope uses `~/.gemini/config/skills/cad-modeling-standards/`.

Antigravity can select the skill automatically. Enter `/cad-modeling-standards` in the message box to invoke it explicitly. [Antigravity agent skills](https://antigravity.google/docs/ide/skills/)

### Python environment with uv

From a repository checkout, use `uv` to create `.venv` with Python 3.12 and install the selected extra. STL checking and rendering need only NumPy and Matplotlib. The minimal extra runs without SciPy or OCCT. [uv installation](https://docs.astral.sh/uv/getting-started/installation/)

```sh
uv sync --python 3.12 --extra minimal
```

For STEP checks, use `uv sync --python 3.12 --extra cad` for build123d or `uv sync --python 3.12 --extra cadquery` for CadQuery. Each includes SciPy. Direct `python` commands also work in an environment with the corresponding dependencies.

## Quick commands

Run from the repository root after syncing the chosen extra. Replace the bundled PCB models with your own files in shared assembly coordinates as needed. `uv run --no-sync` uses the synced environment.

```sh
uv run --no-sync python skills/cad-modeling-standards/scripts/harness.py env
uv run --no-sync python skills/cad-modeling-standards/scripts/harness.py std hole M3 --kind counterbore --std iso --json
uv run --no-sync python skills/cad-modeling-standards/scripts/harness.py std fit 22 --hole H7 --shaft g6 --json
uv run --no-sync python skills/cad-modeling-standards/scripts/harness.py audit examples/pcb-fit/models/clear.stl examples/pcb-fit/models/board.stl --out-dir out/pcb --section y=0
```

The audit writes `audit_report.json` with exit codes `0` (PASS), `1` (FAIL), and `2` (REVIEW). Add `--measure-wall` to sample STL walls. Pass `--motion-fixed`, `--motion-moving`, `--joint`, `--axis`, `--range`, and `--steps` to sample a rotary or linear joint. Check for collisions between samples separately. [Audit examples](skills/cad-modeling-standards/references/pipelines.md#downstream-checks-and-fallback) · [Motion options](skills/cad-modeling-standards/references/check.md#运动扫掠检查)

`env` reuses a user-level cache. Use `env --refresh` when tools change and `env --help` for registration options. [Command reference](skills/cad-modeling-standards/references/check.md)

The v1.8.0 local regression passed **102/102** cases in standalone CAD Python and **95/95** with the Python 3.12 minimal dependency profile used by GitHub Actions, plus live Windows SolidWorks 2024 smoke verification for `sw package`, `interference`, and `views`. The PCB demo passed in both environments, including `--step` in CAD Python. [Self-test log](skills/cad-modeling-standards/tests/selftest.log)

## PCB assembly views

![PCB fit in three enclosure widths, showing interference, contact, and clearance](examples/pcb-fit/assets/pcb-fit.png)

The same 46 mm board overlaps the walls of a 45.6 mm cavity by **19.2 mm³**. In a 46.0 mm cavity it touches both sides and needs review. A 46.6 mm cavity leaves a **0.30 mm** minimum gap. The drawing shows nominal geometry, and the measurements come from the STEP check.

From the repository root, reproduce all three decisions using the bundled STL files with Python and NumPy.

```sh
python examples/pcb-fit/demo.py
```

```text
FAIL 1:tight.stl <> 2:board.stl STL interference, transverse triangle crossing
REVIEW 1:touch.stl <> 2:board.stl STL contact or ambiguous boundary intersection
PASS 1:clear.stl <> 2:board.stl STL separated, narrow phase clear
```

The demo exits with code 0 when all three decisions match. Run it with `--step` in a build123d or CadQuery environment to verify the STEP measurements.

The four views show the 46.6 mm enclosure and the board at their assembly positions.

![PCB enclosure and board in front, top, right, and isometric views](examples/pcb-fit/assets/assembly_4view.png)

The `y=0` section opens the enclosure at its center so the board and cavity edges are visible.

![PCB enclosure with an open section at y=0](examples/pcb-fit/assets/assembly_section_y.png)

## Repository layout

<details>
<summary>Repository tree</summary>

```text
.
├── .github/workflows/ci.yml
├── .gitignore
├── CHANGELOG.md
├── LICENSE
├── README.md
├── README.en.md
├── README_CN.md
├── pyproject.toml
├── docs/assets/  (desktop-arm preview PNGs)
├── examples/pcb-fit/
│   ├── demo.py
│   ├── generate.py
│   ├── plot.py
│   ├── assets/
│   │   ├── assembly_4view.png
│   │   ├── assembly_section_y.png
│   │   ├── pcb-fit.png
│   │   └── pcb-fit.svg
│   └── models/  (board, tight, touch, clear in STL and STEP)
└── skills/cad-modeling-standards/
    ├── SKILL.md
    ├── agents/
    │   └── openai.yaml
    ├── data/
    │   └── standards.json
    ├── references/
    │   ├── check.md
    │   ├── cnc.md
    │   ├── fdm.md
    │   ├── features.md
    │   ├── inserts.md
    │   ├── modeling-patterns.md
    │   ├── pipelines.md
    │   ├── gbt-70-1.md
    │   ├── gbt-70-2.md
    │   ├── gbt-70-3.md
    │   ├── gbt-97-1.md
    │   ├── gbt-119-1.md
    │   ├── gbt-119-2.md
    │   ├── gbt-152-2.md
    │   ├── gbt-152-3.md
    │   ├── gbt-1800-2.md
    │   ├── gbt-276.md
    │   ├── gbt-5277.md
    │   └── gbt-6170.md
    ├── scripts/
    │   ├── detect_env.py
    │   ├── check.py
    │   ├── check_motion.py
    │   ├── harness.py
    │   ├── lookup_std.py
    │   ├── render_views.py
    │   └── sw_bridge.py
    └── tests/
        ├── selftest.py
        └── selftest.log
```

</details>

## Roadmap

See [CHANGELOG.md](CHANGELOG.md) for release history.

- Envelope models for commonly purchased electromechanical components.
- Automated 3D-to-2D engineering drawings with FreeCAD TechDraw.
- Headless slicer CLI verification and printer calibration profiles.
- Lightweight FEA and `MechAgent-Bench`.

[MIT License](LICENSE)
