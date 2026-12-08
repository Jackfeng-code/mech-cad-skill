# 命令行检查

## 工具链探测

在 Skill 根目录运行，使用实际执行建模或校验的 Python。

```sh
python scripts/detect_env.py
python scripts/detect_env.py --refresh
python scripts/detect_env.py --no-cache
```

首次扫描写入用户级 JSON。缓存结构和已记录程序路径有效时，即使改用其他解释器调用，也可返回 `cache_hit: true`。其中 `python_env.executable` 和 `packages` 描述生成该结果时的环境。安装或卸载工具及 Python 包后用 `--refresh` 更新。`--no-cache` 忽略已存登记，只扫描，仍读取自定义搜索目录环境变量。Windows 默认使用 `%LOCALAPPDATA%/cad-modeling-standards/env_cache.json`，其余系统或 Windows 缺少该变量时使用 `~/.config/cad-modeling-standards/env_cache.json`。可用 `CAD_STANDARDS_ENV_CACHE` 指定仓库外的文件。缓存不可写时仍输出 JSON 并返回 0，`diagnostics` 提示后续操作。缓存和探测 JSON 含本机路径，留在本机。

同一会话首次开工运行一次探测，后续沿用结果。用户安装或登记新工具，或已记录工具调用失败时才用 `--refresh` 重跑。推荐方案依据包可见性、命令路径或注册表记录，调用时仍需验证工具可用。用户显式指定的引擎优先。首次未发现指定工具时说明探测范围，并给出登记命令。Python 建模及校验与 FreeCAD 或外部 CAD 分别独立启动，只以公共坐标、单位 mm 的 STEP/STL 文件交接。禁止把 FreeCAD 内置 Python 加入系统 `PYTHONPATH`。

Windows 通过 PATH、卸载注册表和本地盘符前两层目录查找 FreeCADCmd、OpenSCAD 及带 `pyvenv.cfg` 的虚拟环境。浅层扫描跳过系统目录、顶层隐藏目录和目录联接，自动查找共用 4 秒预算。当前解释器缺少 CAD 包时，浅层发现的虚拟环境与 Conda 环境记录、已激活的环境和 Windows Python Launcher 合并去重，最多试探 12 个现有解释器，每次上限 3 秒。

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
- 先判 AABB 分离，间距下界不等于真实最近距离。闭合凸网格用全部面的半空间和线性规划求公共内切球，正半径说明穿透，半径不代表穿透深度。数值保护带 0.000001 mm。STL 凸性未确认或缺 SciPy 时，先在零件 AABB 交集内筛选候选三角面，再检查横穿、接触及实体包含。证实共用内部时判 FAIL，只有接触或边界重合证据时判 REVIEW。候选面数乘积超过 200 万时跳过 STL 窄相，混合格式的重叠对也保留待复核。
- STEP 检查单实体有效性及包围盒。包围盒相交或近接时，OCCT 计算公共体积，超过 1e-9 mm³ 判 FAIL。否则计算最小距离，超过 0.000001 mm 判 PASS，其余接触或近接判 REVIEW。STEP 的打印朝向待复核，可另导出打印姿态 STL 检查悬空。
- 多件高面数装配已用 STEP 后端完成全量实体干涉精查时，STL 可逐件检查闭合与适用的 FDM 悬空，并生成四视图，省去整套 STL 两两窄相干涉。
- 0 PASS 表示已执行项通过，1 FAIL 表示干涉、声明违规或模型错误，2 REVIEW 表示接触、疑点、缺能力或参数错误。失败优先，保留所有逐项记录。RESULT 的 checked 列出执行项，unchecked 列出跳过、无法判定或能力范围外的项目。预期过盈仍会报告干涉，按设计清单人工复核。
- 不覆盖自交穷举、内部空腔真实性、可证明的全局最小壁厚、实际强度、连续扫掠及公差全组合。单件通过不代表装配通过。分别验证装入路径、极限姿态和中间位置，离散采样无法排除采样点间碰撞。

### JSON 报告

```sh
python scripts/check.py body.stl cover.stl --json
python scripts/check.py bracket.stl --measure-wall --process FDM --material PETG --json
```

`--json` 将一份 UTF-8 兼容的 JSON 对象写入 stdout，诊断消息另写 stderr。退出码仍为 0 PASS、1 FAIL、2 REVIEW。参数错误也会返回 REVIEW 报告。省略 `--json` 时沿用文本输出。

- `schema_version` 固定为 `1`。`status` 与 `exit_code` 为总判定。`inputs` 按参数顺序记录路径，`process` 和 `material` 未指定时为 `null`。
- `checks` 按执行顺序保留每项判定。`target` 是带输入序号的文件名数组，全局规则用空数组。`category` 标识检查类型，`detail` 提供可读说明。`metrics` 按检查类型携带测量值或限值，无数据时为空对象。
- `checked` 和 `unchecked` 是与文本模式 `RESULT` 含义一致的已排序字符串数组。仅参数或依赖诊断时，两数组为空。

下方是 `checks` 中一条壁厚记录。

```json
{
  "status": "PASS",
  "target": ["1:bracket.stl"],
  "category": "wall_measurement",
  "detail": "1:bracket.stl measured_min_wall_mm=1.6 at_mm=(2, 3, 0) FDM_minimum_mm=1.2",
  "metrics": {
    "measured_min_wall_mm": 1.6,
    "at_mm": [2, 3, 0],
    "FDM_minimum_mm": 1.2
  }
}
```

## STL 壁厚抽检

```sh
python scripts/check.py bracket.stl --measure-wall
python scripts/check.py bracket.stl --measure-wall --wall 1.5
python scripts/check.py bracket.stl --measure-wall --process FDM --material PETG --width 0.4 --loaded
```

- 仅测闭合单壳 STL。超过 50,000 面或采样未找到合格对壁时返回 REVIEW，STEP 留待在实体模型内测量。拓扑检查失败的网格照常报错，不测壁厚。
- 最多均匀取 600 个三角面质心。沿内法线偏置 0.0001 mm 后发射射线，检查首个出口，出口与起点法向点积须小于 −0.7，约为夹角大于 135°。该过滤排除许多侧面与倒角假薄壁，离散采样仍可能漏掉狭小薄区、极细锐边或不近似平行的壁。
- `measured_min_wall_mm` 和 `at_mm=(x, y, z)` 给出采样最小值与起点坐标。无阈值时报告实测值。FDM 默认按三道线宽、`--loaded` 按四道线宽独立比较。提供 `--wall` 时还将该值作为实测阈值，原有 FDM 的 `declared wall` 独立显示。实测比相应阈值低超过 0.000001 mm 时判 FAIL。

## 装配四视图

`render_views.py` 通过 NumPy 与 Matplotlib 的 Agg 后端输出主视图、俯视图、右视图和等轴测图。前三个视图分别从 −Y、+Z、+X 观察，仅显示投影平面坐标。输入 STL 须使用相同的装配坐标和 mm，零件颜色对应文件图例。输入路径优先查当前目录，再回退到 Skill 根目录。相对输出路径写入当前目录。缺少绘图库时提示并返回 2。

随逐件 STL 一同交付总装配文件（引擎支持时）和四视图 PNG。四视图逐像素比较三角面深度，只显示可见表面和特征边。干涉判定仍以几何检查结果为准。

复杂腔体、螺纹啮合或嵌套配合可运行 `python scripts/render_views.py body.stl cover.stl --out assembly_section_y.png --section y=0` 额外出图。按剖切平面精确裁剪保留指定一侧，`y=0` 保留 y≥0，`-z=45` 保留 z≤45，切口保持开放。

按 2D 剖面复刻时核对图纸的观察方向和剖面位置。若固定四视角无法直接对齐，可对仅供出图的副本统一变换方向，再生成同视角剖视图。按原图逐项核对凸台、筋、孔槽的存在与位置。

## 运动扫掠检查

`check_motion.py` 对单个转动副或移动副进行离散扫掠。`--fixed` 与 `--moving` 各至少接收一个公共装配坐标下的 STL 或 STEP 零件，模型单位为 mm。运动组各件按同一刚体变换移动，每个姿态逐对检查运动件与静止件。组内配合另用静态检查复核。相对输入路径与 `check.py` 的查找规则相同。

```sh
python scripts/check_motion.py --fixed frame.stl stop.stl --moving arm.stl --joint rotate --axis 0,0,1 --origin -10,0,0 --range -45,45 --steps 19
python scripts/check_motion.py --fixed rail.stl --moving slider.stl --joint translate --axis 1,0,0 --range 0,30 --steps 31 --allow-contact
python scripts/check_motion.py --fixed housing.step --moving flap.step --joint rotate --axis 0,1,0 --range 0,90 --json
```

- `--axis` 为归一化前的非零轴向量。旋转按右手定则绕 `--origin` 所给的中心进行，默认中心为 `0,0,0`。平移沿轴向移动，单位为 mm，旋转单位为度。所有行程值均相对输入模型的姿态，支持负值及反向行程。
- `--steps` 默认 11，最少 2，均匀采样并包含起止端点。**相邻采样点之间可能存在极窄的瞬时碰撞**。靠近止挡、窄间隙或快速掠过的部位时，加密相关区间再复核。
- STL 路径仅需 NumPy，SciPy 可选。STEP 使用独立 CAD Python 中的 build123d 或 CadQuery，重叠或近接的 STEP 对使用 OCCT 精查。混用格式时，包围盒分离可判通过，重叠或近接留待复核。
- **0 PASS** 表示采样姿态通过。**1 FAIL** 表示至少有一个采样姿态证实穿透。**2 REVIEW** 表示存在未放行的接触或近接、无效输入、缺后端或未能判定的零件对。已证实的穿透优先于其他待复核项。`--allow-contact` 放行有明确接触判据的结果，保留 STL 窄相歧义、混合格式和求解未完成的 REVIEW。
- `--json` 输出单份 `schema_version: 1` 报告。`samples` 按采样顺序记录姿态及逐对状态，序号从 1 开始。`first_collision` 与 `worst_case` 记录零件对、姿态及可用指标。最严重碰撞优先比较 STEP 相交体积，再比较凸体共享球半径，无数值或同值时取首次出现，两类数值分别比较。无异常零件对时，`worst_case` 为 `null`。输入或后端问题见 `diagnostics`，覆盖情况见 `checked` 和 `unchecked`。文本和 JSON 使用相同退出码。

## 命名与报告

- 模型与视图的主文件名使用小写英文、数字及下划线组成的 `snake_case`，禁用中文、空格和其他特殊符号。
- 多件装配建议加两位序号，如 `01_base_plate.stl` 和 `02_bearing_housing.stl`。单件可用 `part_name.step` 或 `part_name.stl`。
- 总装用 `assembly.step` 或引擎对应的总装扩展名，四视图用 `assembly_4view.png`。交付清单、BOM 和报告使用“英文文件名（中文功能名）”，如 `01_base_plate.stl（底座）`。

快速打样简报给出改动、实测与待复核项。改倒角或孔径等局部微调须复测受影响零件及所有关联配合界面。

正式交付、外发加工或完整评审使用下面的六列表。记录选用的 GB/T、ISO 或 DIN 版次、表号、适用范围和极限尺寸，标明企业标准或供方规格及实测证据。

|对象|工况|实测或推导值|限值|通过／失败／待复核|修正与复测|
|---|---|---|---|---|---|
|英文文件名（中文功能名）|工艺、材料、姿态或装配阶段|数值、单位、位置及来源|阈值与依据|状态及未覆盖项|修改内容、复测证据与结果|
