# 命令行检查

## 工具链探测

在 Skill 根目录运行，使用实际执行建模或校验的 Python。

```sh
python scripts/harness.py env
python scripts/harness.py env --refresh
python scripts/harness.py env --no-cache
```

首次扫描写入用户级 JSON。缓存结构和已记录程序路径有效时，即使改用其他解释器调用，也可返回 `cache_hit: true`。其中 `python_env.executable` 和 `packages` 描述生成该结果时的环境。安装或卸载工具及 Python 包后用 `--refresh` 更新。`--no-cache` 忽略已存登记，只扫描，仍读取自定义搜索目录环境变量。Windows 默认使用 `%LOCALAPPDATA%/cad-modeling-standards/env_cache.json`，其余系统或 Windows 缺少该变量时使用 `~/.config/cad-modeling-standards/env_cache.json`。可用 `CAD_STANDARDS_ENV_CACHE` 指定仓库外的文件。缓存不可写时仍输出 JSON 并返回 0，`diagnostics` 提示后续操作。缓存和探测 JSON 含本机路径，留在本机。

同一会话首次开工运行一次探测，后续沿用结果。用户安装或登记新工具，或已记录工具调用失败时才用 `--refresh` 重跑。推荐方案依据包可见性、命令路径或注册表记录，调用时仍需验证工具可用。用户显式指定的引擎优先。首次未发现指定工具时说明探测范围，并给出登记命令。Python 建模及校验与 FreeCAD 或外部 CAD 分别独立启动，只以公共坐标、单位 mm 的 STEP/STL 文件交接。禁止把 FreeCAD 内置 Python 加入系统 `PYTHONPATH`。

Windows 通过 PATH、卸载注册表和本地盘符前两层目录查找 FreeCADCmd、OpenSCAD 及带 `pyvenv.cfg` 的虚拟环境。浅层扫描跳过系统目录、顶层隐藏目录和目录联接，并按盘符轮询交叉扫描（避免拥挤系统盘饿死其他盘符），注册表、扫盘和子进程探针均受严格截止时间与单次硬超时约束，绝不挂起超过 `DISCOVERY_SECONDS`。当前解释器缺少 CAD 包时，优先试探浅层发现的虚拟环境（如 `D:\CAD_Tools\cad_env\Scripts\python.exe`），再合并 Conda 环境与 Windows Python Launcher，最多试探 12 个现有解释器。若本机已注册 SolidWorks，同时检测 `win32com` 可用性以供 `sw_bridge.py` 原生打包决策。

`cad_executable` 和 `cad_packages` 描述选中的 Python CAD 环境。调用时将探测返回的路径作为独立进程的可执行文件，例如 PowerShell 中运行 `& $probe.python_env.cad_executable scripts/check.py seat.step`，其中 `$probe` 是解析后的探测 JSON，`cad_executable` 须非空。STEP 推荐要求该环境同时能看到 NumPy。

扫描也检查当前目录及上两层的 `.venv` / `venv`。可用 `CAD_STANDARDS_SEARCH_DIRS` 补充浅层搜索目录，Windows 用分号分隔，macOS/Linux 用冒号分隔。以下命令使用示意路径，运行时替换成自己的目录或可执行文件。

```sh
python scripts/harness.py env --add-dir "./portable-tools" --add-dir "./python-envs"
python scripts/harness.py env --set-python "./.venv/bin/python"
python scripts/harness.py env --set-tool "freecadcmd=./portable-tools/FreeCAD/bin/FreeCADCmd"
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
- 自动检查有限坐标、退化面、边两两反向配对及有向体积。精确边配对失败时，在 1e-5 mm 欧氏距离内尝试焊接顶点，仅影响边表和壳体连通性。法向、体积与干涉仍使用原始坐标。小于焊接容差的真实缝隙须在 CAD 中复核。多分离壳体判 FAIL，非凸单壳体可通过基础体检。单壳体约定也会拒绝含独立内腔边界壳体的 STL。FDM 用外法线识别偏离竖直壁超过 45° 的离床下表面，并按三角面邻接图聚类连通悬空斑块；仅当斑块**面积 < 4 mm² 且最大跨度 < 4 mm**（严格 AND，如小横孔顶/短倒角）时降噪不触发 `REVIEW`，同时在 JSON `metrics` 中完整保留 `raw_overhang_faces`、`overhang_patches`、`max_overhang_area_mm2` 与 `max_overhang_span_mm`。
- `--obstacle FILE...` 接收只读外部参考件（如外购电机/轴承/舵机，允许 STEP 多实体与 STL 多壳体），要求与设计件同格式（STL 配 STL、STEP 配 STEP）。障碍物跳过单壳、壁厚与悬空审计，跳过障碍物内部互检，仅执行“设计件 ↔ 障碍物”干涉/间隙检查（多体 STEP 先做子实体 AABB 粗筛；非封闭 STL 障碍物跳过 `inside_mesh` 立体角体内判定、仅做三角面横穿/接触检测并报 `REVIEW`），并在 `harness.py audit` 中一并送入语义四视图和剖视图渲染。`check_motion.py` 的 `--fixed`/`--moving` 同样兼容多实体 STEP 与多壳 STL 参考件。
- 多件装配（设计件与障碍物合计 ≥ 2 件）自动执行双向装配连通性检查（`assembly_connectivity`）：若任一设计件到其余所有零件（含障碍物）的最小间距下界 `> 2.0 mm`，或任一障碍物到所有设计件的最小间距下界 `> 2.0 mm`，报 `REVIEW` 并点名悬空/脱节件。
- `--wall` 是图纸或测量得到的最小壁厚，`--width` 默认 0.4，`--loaded` 按 4 道校验。`--z-tension` 显式报告层向风险。`--corner` 为内角半径与刀半径。内角小于刀半径判 FAIL，等于刀半径至 1.1 倍以下判 REVIEW，达到 1.1 倍判 PASS。`--fit` 为孔下限、轴上限、要求的正直径间隙，适用于间隙副。全部按 mm 输入。这些声明值未从网格提取。
- 先判 AABB 分离，间距下界不等于真实最近距离。闭合凸网格用全部面的半空间和线性规划求公共内切球，正半径说明穿透，半径不代表穿透深度。数值保护带 0.000001 mm。STL 凸性未确认或缺 SciPy 时，先在零件 AABB 交集内筛选候选三角面，再检查横穿、接触及实体包含。证实共用内部时判 FAIL，只有接触或边界重合证据时判 REVIEW。候选面数乘积超过 200 万时跳过 STL 窄相，混合格式的重叠对也保留待复核。
- STEP 检查单实体有效性及包围盒。包围盒相交或近接时，OCCT 计算公共体积，超过 1e-9 mm³ 判 FAIL。否则计算最小距离，超过 0.000001 mm 判 PASS，其余接触或近接判 REVIEW。STEP 的打印朝向待复核，可另导出打印姿态 STL 检查悬空。
- 多件高面数装配已用 `harness.py audit` 完成全量 STEP 实体干涉精查时，可逐件验收 STL 的闭合性及适用的 FDM 壁厚和悬空，再生成总装四视图，省去整套 STL 两两窄相干涉。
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
- 默认均匀取最多 1,000 个三角面质心（可用 `--wall-samples N` 调整）。沿内法线偏置 0.0001 mm 后发射射线，检查首个出口，出口与起点法向点积须小于 −0.7，约为夹角大于 135°。该过滤排除许多侧面与倒角假薄壁，离散采样仍可能漏掉狭小薄区、极细锐边或不近似平行的壁。
- `measured_min_wall_mm` 和 `at_mm=(x, y, z)` 给出采样最小值与起点坐标，`thin_regions` 同时返回空间去重（间距 ≥ 5 mm）的 Top-5 最薄区域列表，便于单轮定位全部薄壁隐患。无阈值时报告实测值。FDM 默认按三道线宽（1.2 mm）、`--loaded` 按四道线宽（1.6 mm）校核；CNC 未传 `--wall` 时默认按金属下限 `0.8 mm`（`CNC_minimum_mm`）校核，传入 `--wall` 时以声明值覆盖（如塑料件 `--wall 1.5`）。实测比相应阈值低超过 0.000001 mm 时判 FAIL。

## 装配四视图

```sh
python scripts/harness.py audit body.stl cover.stl --process FDM --material PLA --measure-wall --out-dir out --section y=0
```

`harness.py audit` 指定 `--out-dir` 后会从设计件与 `--obstacle` 的 STL 生成 `assembly_4view.png`，并支持 `--json` 将验收 JSON 直接打印到 stdout。遇到 `.step`/`.stp` 且当前 Python 无 CAD 内核时，`harness.py audit/verify/motion` 自动读取 `env_cache.json` 中的 `cad_executable` 转发执行（带 `CAD_HARNESS_REEXEC=1` 防递归保护）；若无可用后端，报告会显式标记 `backend_skipped: true` 并在终端输出 `BACKEND_SKIPPED`。`--palette {semantic,indexed}` 同时控制四视图和剖视图的配色，默认为 `semantic`。四视图默认启用 `--clean`（语义模式下始终合并角色图例防裁边，非 `--clean` 与 `indexed` 按标签长度动态折行），可用 `--no-clean` 恢复带坐标轴刻度的布局。指定 `--section AXIS=MM` 后另生成 `assembly_section.png`，剖视图始终保留毫米坐标轴和刻度。

需要向 SolidWorks 用户交付原生装配时，运行 `python scripts/harness.py sw package ... --out-dir out/sw --json` 逐件将 `.step` 转为 `.SLDPRT` 并释放内存，再生成原生 `.SLDASM`（另支持 `sw interference` 与跨语言 `sw views`）。

`render_views.py` 通过 NumPy 与 Matplotlib 的 Agg 后端输出主视图、俯视图、右视图和等轴测图。前三个视图分别从 −Y、+Z、+X 观察，仅显示投影平面坐标。输入 STL 须使用相同的装配坐标和 mm，零件颜色对应文件图例。输入路径优先查当前目录，再回退到 Skill 根目录。相对输出路径写入当前目录。缺少绘图库时提示并返回 2。

随逐件 STL 一同交付总装配文件（引擎支持时）和四视图 PNG。四视图逐像素比较三角面深度，只显示可见表面和特征边。干涉判定仍以几何检查结果为准。

复杂腔体、螺纹啮合或嵌套配合可运行 `python scripts/render_views.py body.stl cover.stl --out assembly_section_y.png --section y=0` 额外出图。按剖切平面精确裁剪保留指定一侧，`y=0` 保留 y≥0，`-z=45` 保留 z≤45，切口保持开放。

`harness.py render` 与 `render_views.py` 同时支持工业级展示与爆炸视图（采用阶梯语义配色与双光源半球光照）：

```sh
python scripts/harness.py render stl/*.stl hardware/*.stl --palette semantic --dual-iso --out assembly_dual_iso.png
python scripts/harness.py render stl/*.stl hardware/*.stl --palette semantic --explode 0.45 --out assembly_exploded_auto.png
python scripts/harness.py render stl/*.stl hardware/*.stl --palette semantic --explode-plan explode_plan.json --out assembly_exploded.png
```

- `--dual-iso` 输出并排前右（`az=45°, el=28°`）与后左（`az=225°, el=28°`）双等轴测高清展示图。
- `--explode FACTOR` 自动识别基准锚点件固定不动，其余零件强制吸附到主正交轴（`±X / ±Y / ±Z`）分离并绘制虚线轨迹与 ISO 6433 左右磁力线编号气泡。
- `--explode-plan PLAN_JSON` 按结构化清单精确指定各零件沿装拆轴的 `offset_mm`、可选父级 `parent`（子件累计偏移 = 父级累计偏移 + 自身偏移，绘制正交折线轨迹）与 `trace` 开关：

```json
{
  "view": {"az_deg": 45, "el_deg": 28},
  "parts": {
    "01_base_housing": {"offset_mm": [0, 0, 0], "trace": false},
    "02_waist_turntable": {"offset_mm": [0, 0, 48], "parent": "01_base_housing"},
    "servo_j2_mg996r": {"offset_mm": [0, -45, 0], "parent": "02_waist_turntable"}
  }
}
```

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
