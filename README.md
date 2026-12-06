# 三维建模工程规范

`cad-modeling-standards` 是一个建模引擎无关的 Agent Skill，用于机械零件与装配体的设计和审查。标准件与机加工配合优先采用 GB/T，尺寸单位为 mm，使用右手坐标系，打印默认沿 +Z 逐层构建。规范涵盖 FDM、CNC、装配定位、工艺补偿和导出模型的静态检查。

> **工程免责声明 · `[待核验]`**
>
> 带此标记的数值仅供设计初选。出图或采购前，必须核对现行 GB/T 正式原文、表号、适用范围和极限尺寸，并记录查证依据。脚本结果仅覆盖报告所列检查项。

## 目录

```text
skills/cad-modeling-standards/
├── SKILL.md           Skill 入口
├── agents/            Codex 展示与调用配置
├── references/        工艺规范、标准件表和校验说明
├── scripts/check.py   静态几何及工艺约束检查
└── tests/             回归脚本和验收日志
```

## 安装

在 Codex 中，可将整个 `skills/cad-modeling-standards` 目录复制到用户级 `~/.agents/skills/`，或目标项目的 `.agents/skills/`。以下命令在本仓库根目录运行，将 Skill 链接到用户级路径。

**Windows PowerShell**

```powershell
$skillRoot = Join-Path $HOME '.agents/skills'
New-Item -ItemType Directory -Force -Path $skillRoot | Out-Null
New-Item -ItemType Junction -Path (Join-Path $skillRoot 'cad-modeling-standards') -Target (Resolve-Path './skills/cad-modeling-standards').Path
```

**macOS / Linux**

```sh
mkdir -p "$HOME/.agents/skills"
ln -s "$(pwd -P)/skills/cad-modeling-standards" "$HOME/.agents/skills/"
```

已有同名目录时先核对其指向，以免重复安装。安装后可在 Codex 中输入 `$cad-modeling-standards`。其他兼容客户端按各自的导入流程选择完整 Skill 文件夹，或复制到该客户端的技能目录。相关文档见 [Codex 技能目录](https://developers.openai.com/api/reference/cli)和 [Agent Skills 规范](https://agentskills.io/specification)。

## 快速运行

从仓库根目录探测本机工具链。默认首次扫描并写用户级缓存，后续优先读缓存。安装新工具后用 `--refresh`，只扫描用 `--no-cache`。

```sh
python skills/cad-modeling-standards/scripts/detect_env.py
python skills/cad-modeling-standards/scripts/detect_env.py --refresh
python skills/cad-modeling-standards/scripts/detect_env.py --no-cache
```

缓存位于仓库外。Windows 使用 `%LOCALAPPDATA%/cad-modeling-standards/env_cache.json`，macOS、Linux 及缺少该变量的 Windows 使用 `~/.config/cad-modeling-standards/env_cache.json`。可通过 `CAD_STANDARDS_ENV_CACHE` 指定仓库外路径。缓存不可写时仍输出探测 JSON。用户显式指定的工具优先。Python 与 FreeCAD 或外部 CAD 独立运行，通过公共坐标、单位 mm 的 STEP/STL 文件交接。

便携包和自定义环境可通过 `CAD_STANDARDS_SEARCH_DIRS` 指定搜索目录，使用系统路径分隔符。持久登记使用 `--add-dir DIR`、`--set-python PATH` 或 `--set-tool freecadcmd=PATH`（也支持 `openscad=PATH`）。结果中的 `diagnostics` 给出未发现工具或缓存不可写的原因和下一步命令。示例见[工具链探测](skills/cad-modeling-standards/references/check.md#工具链探测)。

从本仓库根目录运行。检查 STL 需要 Python 和 NumPy。SciPy 可选，用于凸体精查。STEP 检查优先使用可选的 `build123d`，缺少时回退到 `cadquery`。两个后端都无法导入时，STEP 检查返回 REVIEW（退出码 2）。

```sh
python skills/cad-modeling-standards/scripts/check.py body.stl cover.stl
python skills/cad-modeling-standards/scripts/check.py bracket.stl --process FDM --material PETG --wall 1.6
python skills/cad-modeling-standards/scripts/render_views.py body.stl cover.stl --out assembly_4view.png
python skills/cad-modeling-standards/tests/selftest.py
```

将示例 STL 文件名替换为实际导出的模型路径。每个文件包含一个零件，装配模型使用共同坐标和 mm。四视图 PNG 用于人工验收，需要可选的 Matplotlib。回归测试自动生成并清理临时文件，安装 `build123d` 后也会测试 STEP 干涉、分离和接触。检查参数及退出码见[校验说明](skills/cad-modeling-standards/references/check.md)。

本项目采用 [MIT 协议](LICENSE)。
