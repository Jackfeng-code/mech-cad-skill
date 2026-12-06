# 命令行检查

## 工具链探测

在 Skill 根目录运行，使用实际执行建模或校验的 Python。

```sh
python scripts/detect_env.py
python scripts/detect_env.py --refresh
python scripts/detect_env.py --no-cache
```

首次扫描写入用户级 JSON。缓存结构和已记录程序路径有效时，即使改用其他解释器调用，也可返回 `cache_hit: true`。其中 `python_env.executable` 和 `packages` 描述生成该结果时的环境。安装或卸载工具及 Python 包后用 `--refresh` 更新。`--no-cache` 忽略已存登记，只扫描，仍读取自定义搜索目录环境变量。Windows 默认使用 `%LOCALAPPDATA%/cad-modeling-standards/env_cache.json`，其余系统或 Windows 缺少该变量时使用 `~/.config/cad-modeling-standards/env_cache.json`。可用 `CAD_STANDARDS_ENV_CACHE` 指定仓库外的文件。缓存不可写时仍输出 JSON 并返回 0，`diagnostics` 提示后续操作。缓存和探测 JSON 含本机路径，留在本机。

推荐方案依据包可见性、命令路径或注册表记录，调用时仍需验证工具可用。用户显式指定的引擎优先，探测不到先刷新复核。Python 建模及校验与 FreeCAD 或外部 CAD 分别独立启动，只以公共坐标、单位 mm 的 STEP/STL 文件交接。禁止把 FreeCAD 内置 Python 加入系统 `PYTHONPATH`。

Windows 通过 PATH、卸载注册表和本地盘符前两层目录查找 FreeCADCmd、OpenSCAD 及带 `pyvenv.cfg` 的虚拟环境。浅层扫描跳过系统目录、顶层隐藏目录和目录联接，自动查找共用 2 秒预算。当前解释器缺少 CAD 包时，浅层发现的虚拟环境与 Conda 环境记录、已激活的环境和 Windows Python Launcher 合并去重，最多试探 12 个现有解释器，每次上限 3 秒。

`cad_executable` 和 `cad_packages` 描述选中的 Python CAD 环境。调用时将探测返回的路径作为独立进程的可执行文件，例如 PowerShell 中运行 `& $probe.python_env.cad_executable scripts/check.py seat.step`，其中 `$probe` 是解析后的探测 JSON，`cad_executable` 须非空。STEP 推荐要求该环境同时能看到 NumPy。

扫描也检查当前目录及上两层的 `.venv` / `venv`。可用 `CAD_STANDARDS_SEARCH_DIRS` 补充浅层搜索目录，Windows 用分号分隔，macOS/Linux 用冒号分隔。以下命令使用示意路径，运行时替换成自己的目录或可执行文件。

```sh
python scripts/detect_env.py --add-dir "./portable-tools" --add-dir "./python-envs"
python scripts/detect_env.py --set-python "./.venv/bin/python"
python scripts/detect_env.py --set-tool "freecadcmd=./portable-tools/FreeCAD/bin/FreeCADCmd"
```

Windows 的虚拟环境解释器通常为 `.venv/Scripts/python.exe`，外部工具也可用 `--set-tool openscad=PATH` 登记。显式登记会重扫并写用户缓存，`--set-python` 返回已登记环境的包版本。切到其他项目时，可在项目目录用 `--refresh` 更新自动发现结果。JSON 始终含 `diagnostics` 数组，每项给出 `code`、`level`、`message` 和 `hint`。若缓存被沙箱拦截，可在普通终端用 `--refresh` 初始化后重新登记。

## 模型检查

用已有 NumPy 读取 ASCII/二进制 STL。SciPy 可选，用于凸体线性规划精查。缺少 SciPy 时用 NumPy 窄相。STEP 优先使用可选的 `build123d`，导入库失败时回退到 `cadquery`。两个后端都无法导入时返回 REVIEW（退出码 2）。不得自动安装。每个文件一个零件，保持公共装配坐标，STL 无单位须确认 mm。相对输入优先查当前工作目录，不存在时回退到 Skill 根目录，也可传绝对路径。示例从 Skill 根目录运行。

```sh
python scripts/check.py body.stl cover.stl
python scripts/check.py bracket.stl --process FDM --material PETG --wall 1.6 --width 0.4 --loaded --z-tension
python scripts/check.py seat.step --process CNC --material 6061 --corner 3 2.5
python scripts/check.py slide.stl rail.stl --fit 10.4 10.0 0.3
python scripts/render_views.py body.stl cover.stl --out assembly_4view.png
python tests/selftest.py
```

- 不指定工艺只查几何。工艺和材料成对传入，每次只对同一工况运行。混合件先分开查制造条件，再按公共坐标查装配。打印方向不同于装配方向时另导出打印姿态；打印检查假定每个零件最低 Z 为床面，多文件 FDM 运行会单列该提示。
- 自动检查有限坐标、退化面、边两两反向配对及有向体积。精确边配对失败时，在 1e-5 mm 欧氏距离内尝试焊接顶点，仅影响边表和壳体连通性。法向、体积与干涉仍使用原始坐标。小于焊接容差的真实缝隙须在 CAD 中复核。多分离壳体判 FAIL，非凸单壳体可通过基础体检。单壳体约定也会拒绝含独立内腔边界壳体的 STL。FDM 用外法线找偏离竖直壁超过 45° 的下表面，排除贴床面。支撑、桥接可行性需复核。
- `--wall` 是图纸或测量得到的最小壁厚，`--width` 默认 0.4，`--loaded` 按 4 道校验。`--z-tension` 显式报告层向风险。`--corner` 为内角半径与刀半径。内角小于刀半径判 FAIL，等于刀半径至 1.1 倍以下判 REVIEW，达到 1.1 倍判 PASS。`--fit` 为孔下限、轴上限、要求的正直径间隙，适用于间隙副。全部按 mm 输入。这些声明值未从网格提取。
- 先判 AABB 分离，间距下界不等于真实最近距离。闭合凸网格用全部面的半空间和线性规划求公共内切球，正半径说明穿透，半径不代表穿透深度。数值保护带 0.000001 mm。STL 凸性未确认或缺 SciPy 时，按单面 AABB 筛选三角形，检查横穿、接触及实体包含。证实共用内部时判 FAIL，只有接触或边界重合证据时判 REVIEW。两件总面数平方超过 800 万时跳过 STL 窄相，混合格式的重叠对也保留待复核。
- STEP 检查单实体有效性及包围盒。包围盒相交或近接时，OCCT 计算公共体积，超过 1e-9 mm³ 判 FAIL。否则计算最小距离，超过 0.000001 mm 判 PASS，其余接触或近接判 REVIEW。STEP 的打印朝向待复核，可另导出打印姿态 STL 检查悬空。
- 0 PASS 表示已执行项通过，1 FAIL 表示干涉、声明违规或模型错误，2 REVIEW 表示接触、疑点、缺能力或参数错误。失败优先，保留所有逐项记录。RESULT 的 checked 列出执行项，unchecked 列出跳过、无法判定或能力范围外的项目。预期过盈仍会报告干涉，按设计清单人工复核。
- 不覆盖自交穷举、内部空腔真实性、自动最薄壁、实际强度、连续扫掠及公差全组合。单件通过不代表装配通过。分别验证装入路径、极限姿态和中间位置，离散采样无法排除采样点间碰撞。

## 装配四视图

`render_views.py` 通过 NumPy 与 Matplotlib 的 Agg 后端输出主视图、俯视图、右视图和等轴测图。前三个视图分别从 −Y、+Z、+X 观察，仅显示投影平面坐标。输入 STL 须使用相同的装配坐标和 mm，零件颜色对应文件图例。输入路径优先查当前目录，再回退到 Skill 根目录。相对输出路径写入当前目录。缺少绘图库时提示并返回 2。

随逐件 STL 一同交付总装配文件（引擎支持时）和四视图 PNG。四视图采用三角面深度排序，复杂遮挡或相交区域以 CAD 视图和几何检查结果复核。
