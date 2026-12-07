**English** | [简体中文](README_CN.md)

# CAD Modeling Standards

An engine-agnostic [Agent Skill](https://agentskills.io/specification) for designing custom mechanical parts from scratch and reviewing 3D reproductions of 2D engineering drawings. It helps AI-generated designs go from CAD to parts you can print, machine, and fit together on the first assembly.

- **GB/T and metric** with standard fasteners, mm, right-handed coordinates, and +Z as the default print direction.
- **Deterministic geometry checks** for STEP/STL interference, plus ray-cast wall-thickness sampling on closed, single-shell STL parts.
- **Headless visual QA** with four-view PNGs and plane-clipped views via `--section`.

## When to use

Use the Skill to design a custom bracket, housing, or fixture, check FDM/CNC manufacturability, review interfaces and tool access, or compare key features against a drawing before delivery. [Modeling patterns](skills/cad-modeling-standards/references/modeling-patterns.md) covers datum-driven layouts, robust Boolean operations, and feature order.

| Tool | How it fits |
| --- | --- |
| build123d or CadQuery | Build and export parametric parts. Use the detected CAD Python for STEP checks. |
| FreeCAD or another CAD engine | Run independently and exchange STEP/STL files in mm and common assembly coordinates. Keep FreeCAD's bundled Python out of the shared `PYTHONPATH`. |

### Limits

- Complex castings with multiple section views still need manual review in CAD. Section PNGs support visual inspection, with open cut surfaces. Automatic 2D drawing generation and FEA strength analysis are outside v1.5.0.
- STEP checks require an available backend. STL interference checks are subject to geometry and candidate-pair limits. Ray casting reports the thinnest sampled span between roughly opposing faces and may miss narrow regions.
- **All GB/T reference tables carry `[待核验]` (verification pending).** Check against the official standard before issuing drawings or purchasing parts.

## Install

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

In Codex, invoke `$cad-modeling-standards`. For another compatible client, use its Skill import location. See the [Codex skill directory guide](https://developers.openai.com/api/reference/cli).

## Quick commands

Run from the repository root with your exported files. STL checks need Python and NumPy. Matplotlib is required for PNG rendering, SciPy is optional, and STEP checks use build123d or CadQuery. Run the STEP command with the `cad_executable` reported by the detector when it identifies a separate CAD environment.

```sh
python skills/cad-modeling-standards/scripts/detect_env.py --no-cache
python skills/cad-modeling-standards/scripts/check.py bracket.stl --measure-wall --process FDM --material PETG
python skills/cad-modeling-standards/scripts/check.py body.step cover.step
python skills/cad-modeling-standards/scripts/render_views.py body.stl cover.stl --out out/assembly_4view.png
python skills/cad-modeling-standards/scripts/render_views.py body.stl cover.stl --section y=0 --out out/assembly_section_y.png
python skills/cad-modeling-standards/tests/selftest.py
```

The detector can reuse a user-level cache when called without `--no-cache`. For registration options, status meanings, and delivery checks, see the [command reference](skills/cad-modeling-standards/references/check.md). The accepted v1.5.0 run passed **59/59 cases** in a standalone CAD Python, including the three STEP interference, separation, and contact cases. [Self-test log](skills/cad-modeling-standards/tests/selftest.log)

## View gallery

Preview slots for future renders.

<!-- Replace with live Markdown images after adding the corresponding files:
![Rotary assembly four-view render](docs/assets/rotary_4view.png)
![Gate valve section render](docs/assets/gate_valve_section.png)
-->

| Planned preview | Asset to add |
| --- | --- |
| Rotary assembly in four views | `docs/assets/rotary_4view.png` |
| Gate valve section | `docs/assets/gate_valve_section.png` |

## Repository layout

<details>
<summary>Complete directory tree</summary>

```text
.
├── .gitignore
├── LICENSE
├── README.md
├── README_CN.md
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
    │   └── render_views.py
    └── tests/
        ├── selftest.py
        └── selftest.log
```

</details>

## Roadmap

**v1.5.0 complete** — Quick prototyping and formal delivery modes, drawing reconstruction QA, modeling patterns, STEP/STL interference checks, sampled STL wall thickness, and headless four-view and section rendering.

**Planned**

- `check_motion.py` for standardized motion swept-volume checks.
- Machine-readable GB/T JSON and envelope models for commonly purchased electromechanical components.
- Automated 3D-to-2D engineering drawings with FreeCAD TechDraw.
- Headless slicer CLI verification and printer calibration profiles.
- Lightweight FEA and `MechAgent-Bench`.

[MIT License](LICENSE)
