[English](README.md) | **简体中文**

# 三维建模工程规范

[![CI](https://github.com/Jackfeng-code/mech-cad-skill/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Jackfeng-code/mech-cad-skill/actions/workflows/ci.yml)

**在打印或加工前，自动查出 AI 生成零件的装配干涉和薄壁。** 这个 [Agent Skill](https://agentskills.io/specification) 支持 STEP/STL 装配干涉检查，以及闭合单壳 STL 壁厚抽检。

![同一块电路板在三种内腔宽度下分别出现干涉、接触和间隙](examples/pcb-fit/assets/pcb-fit.png)

同一块宽 46 mm 的电路板装入 45.6 mm 内腔时，干涉体积为 **19.2 mm³**。内腔宽 46.0 mm 时，两侧刚好接触，需复核。内腔宽 46.6 mm 时，最小间隙为 **0.30 mm**。图示按名义尺寸绘制，测量值来自 STEP 检查。

在仓库根目录运行以下命令，用自带的 STL 文件复现三种判定。只需 Python 和 NumPy。

```sh
python examples/pcb-fit/demo.py
```

```text
FAIL 1:tight.stl <> 2:board.stl STL interference, transverse triangle crossing
REVIEW 1:touch.stl <> 2:board.stl STL contact or ambiguous boundary intersection
PASS 1:clear.stl <> 2:board.stl STL separated, narrow phase clear
```

三种判定全部符合预期时，示例退出码为 0。在 build123d 或 CadQuery 环境中加上 `--step` 可复核 STEP 测量值。

- **公制双标（GB/T & ISO）**。支持公制标准件及配合，涵盖适用的 DIN。优先按用户指定的标准选型。未指定时，中文输入默认 GB/T，英文输入默认 ISO 及适用的 DIN。模型采用 mm、右手坐标系和 +Z 默认打印方向。
- **无界面出图**。生成装配四视图 PNG，支持用 `--section` 按平面精确裁剪出剖视图。

## 适用场景

用于非标支架、壳体、夹具等零件的正向设计，复核 FDM/CNC 可制造性、装配接口和工具空间，或在交付前对照 2D 图纸核查关键特征。[建模实操范式](skills/cad-modeling-standards/references/modeling-patterns.md)涵盖基准驱动、布尔鲁棒性和特征顺序。

| 工具 | 协作方式 |
| --- | --- |
| build123d 或 CadQuery | 参数化建模并导出零件，使用探测到的 CAD Python 做 STEP 校验。 |
| FreeCAD 或其他 CAD 引擎 | 独立进程运行，通过公共装配坐标和 mm 的 STEP/STL 交接。禁止把 FreeCAD 内置 Python 加入共享 `PYTHONPATH`。 |

### 能力边界

- 复杂多剖视铸件仍需在 CAD 中人工复核。剖切 PNG 用于视觉验收，切口保持开放。自动 2D 出图和 FEA 强度分析仍在规划中。
- STEP 需要可用后端。STL 干涉检查受几何和候选面数预算限制。壁厚抽检仅给出近似反向壁之间的采样最小值，可能漏掉极窄薄区。
- 常用公制尺寸已完成交叉核对，参考表标明适用标准和尺寸差异。正式出图、关键配合与采购前，结合企业标准或供方规格复核。

## 安装

有 Node.js 时，可用 Skills CLI 先查看可用技能，再安装 `cad-modeling-standards`。

```sh
npx skills add Jackfeng-code/mech-cad-skill --list
npx skills add Jackfeng-code/mech-cad-skill --skill cad-modeling-standards
```

### 手动安装

在 Codex 中，可将完整的 `skills/cad-modeling-standards` 复制到用户级 `~/.agents/skills/` 或目标项目的 `.agents/skills/`。也可从仓库根目录执行以下命令建立链接，已有同名项时先核对其指向。

<details>
<summary>Windows PowerShell · 目录联接</summary>

```powershell
$skillRoot = Join-Path $HOME '.agents/skills'
New-Item -ItemType Directory -Force -Path $skillRoot | Out-Null
New-Item -ItemType Junction -Path (Join-Path $skillRoot 'cad-modeling-standards') -Target (Resolve-Path './skills/cad-modeling-standards').Path
```

</details>

<details>
<summary>macOS / Linux · 软链接</summary>

```sh
mkdir -p "$HOME/.agents/skills"
ln -s "$(pwd -P)/skills/cad-modeling-standards" "$HOME/.agents/skills/"
```

</details>

在 Codex 中输入 `$cad-modeling-standards` 调用。其他兼容客户端使用各自的技能导入位置。参见 [Codex Skills 文档](https://developers.openai.com/codex/skills)。

## 快速命令

从仓库根目录运行，将示例文件名替换为实际导出件。STL 检查需要 Python 和 NumPy，PNG 渲染需要 Matplotlib。SciPy 可选，STEP 检查需要 build123d 或 CadQuery。探测到独立 CAD 环境时，用返回的 `cad_executable` 执行 STEP 检查命令。

```sh
python skills/cad-modeling-standards/scripts/detect_env.py --no-cache
python skills/cad-modeling-standards/scripts/check.py bracket.stl --measure-wall --process FDM --material PETG
python skills/cad-modeling-standards/scripts/check.py body.step cover.step
python skills/cad-modeling-standards/scripts/check_motion.py --fixed frame.stl --moving arm.stl --joint rotate --axis 0,0,1 --range 0,90 --steps 19
python skills/cad-modeling-standards/scripts/render_views.py body.stl cover.stl --out out/assembly_4view.png
python skills/cad-modeling-standards/scripts/render_views.py body.stl cover.stl --section y=0 --out out/assembly_section_y.png
python skills/cad-modeling-standards/tests/selftest.py
```

运动检查对单自由度旋转或平移做离散姿态采样。相邻采样点之间仍可能发生瞬时碰撞。[运动检查参数与退出码](skills/cad-modeling-standards/references/check.md#运动扫掠检查)

探测脚本省略 `--no-cache` 时可使用用户级缓存。登记方式、状态判据和交付流程见[命令参考](skills/cad-modeling-standards/references/check.md)。v1.5.0 已在独立 CAD Python 中通过 **59/59** 项回归，包括 STEP 干涉、分离和接触用例。[完整日志](skills/cad-modeling-standards/tests/selftest.log)

## PCB 装配预览

四视图展示 46.6 mm 内腔外壳与电路板的实际装配位置。

![PCB 外壳与电路板的主视图、俯视图、右视图和等轴测图](examples/pcb-fit/assets/assembly_4view.png)

沿外壳中心 `y=0` 剖切后，可查看板面和内腔切边。

![沿 y=0 剖切的 PCB 外壳与电路板四视图](examples/pcb-fit/assets/assembly_section_y.png)

## 仓库结构

<details>
<summary>完整目录树</summary>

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
│   └── models/  （board、tight、touch、clear 各有 STL 和 STEP）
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

## 路线图

版本变更见 [CHANGELOG.md](CHANGELOG.md)。

- 机器可读 GB/T JSON 与常见机电外购件包络库。
- 用 FreeCAD TechDraw 自动生成 3D→2D 工程图。
- 无头切片器 CLI 闭环验证与打印机校准档案。
- 轻量化 FEA 与 `MechAgent-Bench`。

[MIT 协议](LICENSE)
