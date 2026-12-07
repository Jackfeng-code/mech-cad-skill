[English](README.md) | **简体中文**

# 三维建模工程规范

面向非标机械正向设计和 2D 图纸复刻验收的建模引擎无关 [Agent Skill](https://agentskills.io/specification)。帮助 AI 生成的零件真正能打印、能加工，提高首次装配成功率。

- **GB/T 与公制**。优先采用标准紧固件，默认 mm、右手坐标系和 +Z 打印构建方向。
- **可重复的几何检查**。检查 STEP/STL 干涉，并用射线抽检闭合单壳 STL 的壁厚。
- **无界面出图**。生成装配四视图 PNG，支持用 `--section` 按平面精确裁剪出剖视图。

## 适用场景

用于非标支架、壳体、夹具等零件的正向设计，复核 FDM/CNC 可制造性、装配接口和工具空间，或在交付前对照 2D 图纸核查关键特征。[建模实操范式](skills/cad-modeling-standards/references/modeling-patterns.md)涵盖基准驱动、布尔鲁棒性和特征顺序。

| 工具 | 协作方式 |
| --- | --- |
| build123d 或 CadQuery | 参数化建模并导出零件，使用探测到的 CAD Python 做 STEP 校验。 |
| FreeCAD 或其他 CAD 引擎 | 独立进程运行，通过公共装配坐标和 mm 的 STEP/STL 交接。禁止把 FreeCAD 内置 Python 加入共享 `PYTHONPATH`。 |

### 能力边界

- 复杂多剖视铸件仍需在 CAD 中人工复核。剖切 PNG 用于视觉验收，切口保持开放。v1.5.0 暂不含自动 2D 出图和 FEA 强度分析。
- STEP 需要可用后端。STL 干涉检查受几何和候选面数预算限制。壁厚抽检仅给出近似反向壁之间的采样最小值，可能漏掉极窄薄区。
- **所有 GB/T 参考表均带 `[待核验]` 标记。** 出图或采购前须核实现行标准正式原文。

## 安装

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

在 Codex 中输入 `$cad-modeling-standards` 调用。其他兼容客户端使用各自的技能导入位置。参见 [Codex 技能目录说明](https://developers.openai.com/api/reference/cli)。

## 快速命令

从仓库根目录运行，将示例文件名替换为实际导出件。STL 检查需要 Python 和 NumPy，PNG 渲染需要 Matplotlib。SciPy 可选，STEP 检查需要 build123d 或 CadQuery。探测到独立 CAD 环境时，用返回的 `cad_executable` 执行 STEP 检查命令。

```sh
python skills/cad-modeling-standards/scripts/detect_env.py --no-cache
python skills/cad-modeling-standards/scripts/check.py bracket.stl --measure-wall --process FDM --material PETG
python skills/cad-modeling-standards/scripts/check.py body.step cover.step
python skills/cad-modeling-standards/scripts/render_views.py body.stl cover.stl --out out/assembly_4view.png
python skills/cad-modeling-standards/scripts/render_views.py body.stl cover.stl --section y=0 --out out/assembly_section_y.png
python skills/cad-modeling-standards/tests/selftest.py
```

探测脚本省略 `--no-cache` 时可使用用户级缓存。登记方式、状态判据和交付流程见[命令参考](skills/cad-modeling-standards/references/check.md)。v1.5.0 已在独立 CAD Python 中通过 **59/59** 项回归，包括 STEP 干涉、分离和接触用例。[完整日志](skills/cad-modeling-standards/tests/selftest.log)

## 效果展示

预留实测渲染图位置。

<!-- 补齐下列文件后，将占位改为可见 Markdown 图片：
![回转装配四视图](docs/assets/rotary_4view.png)
![闸阀装配剖切图](docs/assets/gate_valve_section.png)
-->

| 待展示效果 | 图片路径 |
| --- | --- |
| 回转装配四视图 | `docs/assets/rotary_4view.png` |
| 闸阀装配剖切图 | `docs/assets/gate_valve_section.png` |

## 仓库结构

<details>
<summary>完整目录树</summary>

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

## 路线图

**v1.5.0 已完成** · 快速打样与正式交付模式、读图复刻验收、建模实操范式、STEP/STL 干涉检查、STL 壁厚抽检、无界面四视图与剖切。

**后续规划**

- `check_motion.py` 标准化运动扫掠校验。
- 机器可读 GB/T JSON 与常见机电外购件包络库。
- 用 FreeCAD TechDraw 自动生成 3D→2D 工程图。
- 无头切片器 CLI 闭环验证与打印机校准档案。
- 轻量化 FEA 与 `MechAgent-Bench`。

[MIT 协议](LICENSE)
