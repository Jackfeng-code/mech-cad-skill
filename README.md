**English** | [简体中文](README_CN.md)

# CAD Modeling Standards

[![CI](https://github.com/Jackfeng-code/mech-cad-skill/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Jackfeng-code/mech-cad-skill/actions/workflows/ci.yml)

**Catch assembly clashes and thin walls in AI-generated parts before you print or machine them.** This [Agent Skill](https://agentskills.io/specification) checks STEP/STL assemblies for interference and samples wall thickness on closed, single-shell STL parts.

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

- **Metric (GB/T & ISO)** fasteners and fits, with relevant metric DIN references. An explicit standard choice takes priority. Otherwise Chinese requests default to GB/T, and English requests default to ISO and applicable DIN. Geometry uses mm, right-handed coordinates, and +Z as the default print direction.
- **Headless visual QA** with four-view PNGs and plane-clipped views via `--section`.

## When to use

Use the Skill to design a custom bracket, housing, or fixture, check FDM/CNC manufacturability, review interfaces and tool access, or compare key features against a drawing before delivery. [Modeling patterns](skills/cad-modeling-standards/references/modeling-patterns.md) covers datum-driven layouts, robust Boolean operations, and feature order.

| Tool | How it fits |
| --- | --- |
| build123d or CadQuery | Build and export parametric parts. Use the detected CAD Python for STEP checks. |
| FreeCAD or another CAD engine | Run independently and exchange STEP/STL files in mm and common assembly coordinates. Keep FreeCAD's bundled Python out of the shared `PYTHONPATH`. |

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

## Quick commands

Run from the repository root with your exported files. STL checks need Python and NumPy. Matplotlib is required for PNG rendering, SciPy is optional, and STEP checks use build123d or CadQuery. Run the STEP command with the `cad_executable` reported by the detector when it identifies a separate CAD environment.

```sh
python skills/cad-modeling-standards/scripts/detect_env.py --no-cache
python skills/cad-modeling-standards/scripts/check.py bracket.stl --measure-wall --process FDM --material PETG
python skills/cad-modeling-standards/scripts/check.py body.step cover.step
python skills/cad-modeling-standards/scripts/check_motion.py --fixed frame.stl --moving arm.stl --joint rotate --axis 0,0,1 --range 0,90 --steps 19
python skills/cad-modeling-standards/scripts/render_views.py body.stl cover.stl --out out/assembly_4view.png
python skills/cad-modeling-standards/scripts/render_views.py body.stl cover.stl --section y=0 --out out/assembly_section_y.png
python skills/cad-modeling-standards/tests/selftest.py
```

Motion checks sample a single rotary or linear joint. Collisions between sampled poses can be missed. [Motion-check options and exit codes](skills/cad-modeling-standards/references/check.md#运动扫掠检查)

The detector can reuse a user-level cache when called without `--no-cache`. For registration options, status meanings, and delivery checks, see the [command reference](skills/cad-modeling-standards/references/check.md). The accepted v1.5.0 run passed **59/59 cases** in a standalone CAD Python, including the three STEP interference, separation, and contact cases. [Self-test log](skills/cad-modeling-standards/tests/selftest.log)

## PCB assembly views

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
├── README_CN.md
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
    ├── references/
    │   ├── check.md
    │   ├── cnc.md
    │   ├── fdm.md
    │   ├── features.md
    │   ├── inserts.md
    │   ├── modeling-patterns.md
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
    │   └── render_views.py
    └── tests/
        ├── selftest.py
        └── selftest.log
```

</details>

## Roadmap

See [CHANGELOG.md](CHANGELOG.md) for release history.

- Machine-readable GB/T JSON and envelope models for commonly purchased electromechanical components.
- Automated 3D-to-2D engineering drawings with FreeCAD TechDraw.
- Headless slicer CLI verification and printer calibration profiles.
- Lightweight FEA and `MechAgent-Bench`.

[MIT License](LICENSE)
