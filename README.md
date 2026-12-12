**简体中文** | [English](README.en.md)

# 三维建模工程规范

[![CI](https://github.com/Jackfeng-code/mech-cad-skill/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Jackfeng-code/mech-cad-skill/actions/workflows/ci.yml)

**在打印或加工前，自动查出 AI 生成零件的装配干涉和薄壁。** 这个 [Agent Skill](https://agentskills.io/specification) 提供自适应 CAD 工具链、确定性标准查表与 STEP/STL 一键验收。

![Skill v1.8.0 桌面 4-DOF 机械臂的前右与后左双等轴测展示图](docs/assets/desktop_arm_dual_iso.png)

![桌面 4-DOF 机械臂共轴爆炸视图（含虚线装配轨迹与 ISO 6433 磁力线编号气泡）](docs/assets/desktop_arm_exploded.png)

<details>
<summary>查看工程四视图（阶梯语义配色 + 双光源）</summary>

![桌面 4-DOF 机械臂主视图、俯视图、右视图及等轴测图](docs/assets/desktop_arm_4view.png)

</details>

## 真实盲测 A/B · 4-DOF 桌面机械臂

两组均在 Google Antigravity 桌面端使用同一段简短中文需求、零预设方案独立生成。B 组加载 Skill `v1.8.0`。上方展示图由 B 组全部 28 个装配坐标 STL（11 个打印件 + 5 颗舵机 + 6 颗滚动轴承 + 6 组 GB/T 70.1 无螺纹简化紧固件）经 `harness.py render` 直接渲染输出（纯 NumPy + Matplotlib，零商业渲染器依赖）。

| 检查项 | A · 无 Skill（盲测基线） | B · Skill v1.8.0（Antigravity 实测） |
| --- | --- | --- |
| 驱动与轴向链 | 缺少外购件参考实体，未闭合轴向安装链 | 3 × MG996R + 2 × MG90S，**J1–J5 轴向链闭合**（外购驱动与硬件实装入总装） |
| 轴系支承与标准件 | **0 轴承、0 国标** | **6 颗 GB/T 276 滚动轴承**（608 / 605 / 604）+ **6 组 GB/T 70.1 简化紧固件** |
| 打印件壁厚抽样 | **4/10 个 STL 壁厚 FAIL**（< 1.2 mm），最薄 **0.52 mm** | **11/11 个 STL 壁厚 PASS**，0 FAIL，最薄 **1.30 mm** |
| 静态干涉 | 无完整总装干涉闭环 | **OCCT 176/176 对，0 干涉**（含 `--obstacle` 参考硬件与双向孤立件校验） |
| 运动扫掠 | **0 运动扫掠** | **7 组 STEP 运动扫掠全 PASS** |

两组均使用同一 `check.py --measure-wall --process FDM --material PLA` 口径逐件复核打印 STL 壁厚；B 组静态与运动检查通过 `harness.py audit` 在独立 OCCT/CAD 环境中执行。实物配合公差、结构载荷强度与采样点之间的瞬时间隙仍需在打样装配阶段实测复核。

- **公制双标（GB/T & ISO）**。支持公制标准件及配合，涵盖适用的 DIN。优先按用户指定的标准选型。未指定时，中文输入默认 GB/T，英文输入默认 ISO 及适用的 DIN。模型采用 mm、右手坐标系和 +Z 默认打印方向。
- **无界面工业出图**。采用阶梯语义配色（对称左右件同色）与双光源半球光照，支持 `--clean` 白底四视图、`--dual-iso` 双等轴测展示图、`--explode` / `--explode-plan` 共轴规范爆炸视图（含虚线轨迹与 ISO 6433 磁力线编号气泡）及 `--section` 剖视图。`--palette indexed` 可使用原有轮换配色。

## 适用场景

用于非标支架、壳体、夹具等零件的正向设计，复核 FDM/CNC 可制造性、装配接口和工具空间，或在交付前对照 2D 图纸核查关键特征。[建模实操范式](skills/cad-modeling-standards/references/modeling-patterns.md)涵盖基准驱动、布尔鲁棒性和特征顺序。

### 自适应 CAD 工具链

`harness.py env` 的 `capability_matrix` 汇报可用性、建模方式、导出格式、支持的检查及降级说明。`recommended_workflow` 给出本机推荐引擎、交接格式及验收和渲染命令。用户显式指定的引擎优先。[CAD 引擎流水线](skills/cad-modeling-standards/references/pipelines.md)

| 引擎 | 建模方式 | 交接格式 |
| --- | --- | --- |
| build123d | 无界面 Python | STEP、STL |
| CadQuery | 无界面 Python | STEP、STL |
| FreeCADCmd | 无界面命令行 | STEP、STL |
| OpenSCAD | 无界面命令行 | STL |
| SolidWorks | VBA 宏或 COM / `sw_bridge.py` 原生打包 | STEP、STL、`.SLDPRT`/`.SLDASM` |
| Siemens NX / UG | 通过 `run_journal` 执行 NX Open Journal | STEP、STL |

STL 兜底流程可接收已有网格。外部 CAD 与 Python CAD 分进程运行，按公共装配坐标和 mm 交接。禁止把 FreeCAD 内置 Python 加入 `PYTHONPATH`。STEP 校验使用探测到的 `cad_executable`。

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

### Google Antigravity 桌面端

复制完整的 `skills/cad-modeling-standards` 文件夹到以下位置之一（**Windows 下请直接实体复制文件夹，勿使用跨盘符 Junction 目录联接**，跨盘符 Junction 会被 Antigravity 技能扫描器跳过）。

- 项目级使用 `<workspace>/.agents/skills/cad-modeling-standards/`，兼容旧的 `.agent/skills/`。
- 全局使用 `~/.gemini/config/skills/cad-modeling-standards/`。

可由 Antigravity 自动匹配，也可在消息框输入 `/cad-modeling-standards` 显式调用。[Antigravity 技能文档](https://antigravity.google/docs/ide/skills/)

### 用 uv 准备 Python 环境

在克隆后的仓库根目录用 `uv` 创建 Python 3.12 的 `.venv`，并安装指定依赖组。纯 STL 校验与渲染只需 NumPy 和 Matplotlib，最小组无需 SciPy 或 OCCT。[uv 安装说明](https://docs.astral.sh/uv/getting-started/installation/)

```sh
uv sync --python 3.12 --extra minimal
```

需要 STEP 校验时，运行 `uv sync --python 3.12 --extra cad` 安装 build123d，或用 `uv sync --python 3.12 --extra cadquery` 安装 CadQuery。两组均含 SciPy。在具备对应依赖的环境中，也可以直接运行 `python` 命令。

## 快速命令

同步依赖后从仓库根目录运行。可将自带的 PCB 模型替换为保持公共装配坐标的实际导出件。`uv run --no-sync` 使用已同步的环境。

```sh
uv run --no-sync python skills/cad-modeling-standards/scripts/harness.py env
uv run --no-sync python skills/cad-modeling-standards/scripts/harness.py std hole M3 --kind counterbore --std gbt --json
uv run --no-sync python skills/cad-modeling-standards/scripts/harness.py std fit 22 --hole H7 --shaft g6 --json
uv run --no-sync python skills/cad-modeling-standards/scripts/harness.py audit examples/pcb-fit/models/clear.stl examples/pcb-fit/models/board.stl --out-dir out/pcb --section y=0
```

验收写出 `audit_report.json`，退出码 `0` 为 PASS、`1` 为 FAIL、`2` 为 REVIEW。加 `--measure-wall` 抽检 STL 壁厚。用 `--motion-fixed`、`--motion-moving`、`--joint`、`--axis`、`--range` 和 `--steps` 对单自由度旋转或平移采样，采样点之间的碰撞须另行复核。[验收示例](skills/cad-modeling-standards/references/pipelines.md#downstream-checks-and-fallback) · [运动检查参数](skills/cad-modeling-standards/references/check.md#运动扫掠检查)

`env` 沿用用户级缓存。工具变更后用 `env --refresh` 重扫，登记方式可用 `env --help` 查看。[命令参考](skills/cad-modeling-standards/references/check.md)

v1.8.0 本地回归在独立 CAD Python 中通过 **102/102**，按 GitHub Actions 的 Python 3.12 最小依赖配置通过 **95/95**；并已完成 Windows 本机 SolidWorks 2024 `sw package` / `interference` / `views` 真机冒烟验证。PCB 示例在两套环境通过，其中独立 CAD Python 也通过 `--step` 校验。[完整日志](skills/cad-modeling-standards/tests/selftest.log)

## PCB 装配预览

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
├── README.en.md
├── README_CN.md
├── pyproject.toml
├── docs/assets/  （桌面机械臂预览图）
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

## 路线图

版本变更见 [CHANGELOG.md](CHANGELOG.md)。

- 常见机电外购件包络库。
- 用 FreeCAD TechDraw 自动生成 3D→2D 工程图。
- 无头切片器 CLI 闭环验证与打印机校准档案。
- 轻量化 FEA 与 `MechAgent-Bench`。

[MIT 协议](LICENSE)
