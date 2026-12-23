# EasyCAD Studio 复杂装配核心架构升级开发方案

> [!IMPORTANT]
> **当前代码基线对齐（`main @ 808873c`）**
> 本稿按该提交中的实现规划增量工作。代码存在、样件通过与实际工程验收分别记录。已有工作台基础体验（多步工程过程流、Memory 经验库、14 种 PBR 工程材质与渲染导出、6 类运动副图标与树缩略图、演化视频导出）以及受控 **Auto-DMU 内核**（[solver.py](file:///Users/hairen/project/easy-cad-studio/studio/assembly/solver.py) CasADi 闭链求解、[contact_graph.py](file:///Users/hairen/project/easy-cad-studio/studio/assembly/contact_graph.py) 基础解析面配副、[swept_dmu.py](file:///Users/hairen/project/easy-cad-studio/studio/checks/swept_dmu.py) Coal 连续扫掠与二分撞停、[dynamics.py](file:///Users/hairen/project/easy-cad-studio/studio/assembly/dynamics.py) Exudyn 动力学）。
>
> **当前剩余的核心短板集中在「复杂装配的生成侧与静态装配闭环」**：[build.py](file:///Users/hairen/project/easy-cad-studio/studio/geometry/build.py) 以单文件 `model.py` 为构建入口。重点补齐多件生成、局部重建、装配定位和静态复核。现有 Auto-DMU 按任务调用，生成体验可独立验收。

**首要验收场景**　工程师从空白生成一套总成，看到各件逐步出现，选中左侧支架的安装面说“这里向外加厚 2 mm，孔轴位置保持，和壳体至少留 1 mm”。工作台应能指出改了哪一件、哪两个面之间还剩多少间隙。若空间不足，AI 给出保留安装面、局部避让或调整相邻件等可行候选，列明每项要牺牲的条件，由工程师选择后按原要求复测。

**工程形态与装配质量分别评审**　零件即使装得上，也可能与真实结构相差很大。AI 可按需读取参考件、图纸、硬点、禁布区和企业标准。对影响安装或功能的未知条件明确标出假设。第一轮就展示轮廓、截面变化、安装座、连接过渡及相关局部剖视。工程师能在原视角圈定问题并继续改。通用内核只提供几何和选择能力，行业规则来自项目资料。

---

## 一、核心痛点对标与总体架构

遵循 EasyCAD Studio 的开发准则。AI 自主选择建模方式，EasyCAD 提供工程证据，用户掌握方案取舍。面向 20～60 件总成，以下能力可独立使用。

| 要解决的问题 | 工程能力 | 用户能看到的结果 |
| --- | --- | --- |
| 造型失真、局部失败影响整稿 | 参考几何、局部试算、可选多文件和独立构建 | 成功件逐步可见，失败件可单独修订 |
| 斜向安装、左右复用及接口错位 | 零件定义与实例、镜像派生、命名连接器 | 选中具体实例，核对安装面和轴线 |
| 静态装配漏件、悬空、穿透 | 轮末四层检查及局部特写 | 找到问题零件对，改完按同一基准复测 |
| 多轮改型丢失意图 | 版本化选择、锁定、候选差异与重连恢复 | 用户能判断改动范围，保留、撤回或继续修改 |
| 已有项目复用 | XDE 实例树、引用包、几何配副候选 | 原位审阅和改型，按需进入运动验证 |

```mermaid
flowchart TD
    A["自然语言、参考资料或选中对象"] --> B["AI 自选单文件、多文件或原生库建模"]
    X["导入已有工程"] --> Y["核对实例、位置和缺件"]
    Y --> P["可交互草稿，逐件更新"]
    B --> P
    P -->|"一轮完成"| C["静态检查、用户要求及未验证项"]
    C --> D["可审阅候选，保留局部问题和证据"]
    D -->|"选中问题继续修改"| A
    D -->|"用户采用"| E["保存工程版本"]
    D -->|"需要验证运动"| F["确认机构与工况，调用 Auto-DMU"]
    F -->|"定位问题"| D
```

---

## 二、六大核心模块详细技术设计

### 模块 1：模块化多文件构建、定义/实例分离与单件增量缓存
**涉及文件**：新增 `studio/geometry/project_graph.py`，升级 [build.py](file:///Users/hairen/project/easy-cad-studio/studio/geometry/build.py)、[runner.py](file:///Users/hairen/project/easy-cad-studio/studio/geometry/runner.py)、[exchange.py](file:///Users/hairen/project/easy-cad-studio/studio/geometry/exchange.py)、[viewport.ts](file:///Users/hairen/project/easy-cad-studio/web/viewport/viewport.ts)

1. **双模式工程目录（零迁移成本）**：
   - **单文件模式**：工作目录仅存在 `model.py` 时，沿用现有单脚本路径，简单件零额外开销。
   - **模块化总成模式**：可选 `assembly.py`、`skeleton.py` 与 `parts/<slug>.py`。工程清单记录当前入口，旧工程沿用 `model.py`。两种入口并存时按版本清单加载，避免误执行遗留草稿。
2. **零件定义（`PartDef`）与实例（`Occurrence`）解耦**：
   - `define_part(slug, shape, *, connectors=None, material=None, color=None, role="solid|flexible|reference")`：每个独立零件在自身自然局部坐标系建模，仅执行 **1 次** OCCT 拓扑面边索引与三角网格生成（产出 `def-<slug>.brep` / `def-<slug>.json`）。
   - `place(part_def, key, label, *, group=None, at=None, mirror=None)`：
     - **多实例复用**：4 颗卡钳螺栓、4 只悬架衬套共享同一份网格与 B-Rep 定义，每个实例仅携带 4×4 刚体位姿矩阵；
     - **对称镜像派生**：`mirror="XZ"`（或 `"YZ"`）生成派生几何。镜像原点和主轴后重建右手正交基准，校验法向、转角正向及限位。普通重复实例共享定义，左右派生关系独立记录。
     - **XCAF 实例导出**：用嵌套子装配和重复件做 STEP 往返核验，分别比对实例数量、层级、局部及世界位姿。记录目标 CAD 和导出配置下的实测结果。
3. **按实际依赖增量构建与故障隔离**：
   - 缓存依据包括内核与构建版本、零件源码、传递依赖、实际参数、参考文件内容及网格精度。仅位姿变化时复用局部几何并更新关联检查。依赖无法确定时重新构建。构造完成的形状只能复用后续处理结果，跳过造型本身需要可独立调用且输入可追踪的构建单元。
   - **单件崩溃不拖垮整稿**：若第 18 个零件圆角报错，沙箱精确定位该零件文件与行号反馈给 AI，已成功的 17 个零件在三维视口中正常保留可见。失败件若沿用旧预览，标出来源版本并排除在本轮完成清单外。依赖该件的检查显示“待重算”。单脚本在交付首件前异常时提供错误位置与上次有效版本。

---

### 模块 2：Onshape / zCAD 式 `Mate Connector` 自动装配定位与柔性闭环兼容
**涉及文件**：新增 `studio/assembly/connectors.py`，升级 [relations.py](file:///Users/hairen/project/easy-cad-studio/studio/assembly/relations.py)、[solver.py](file:///Users/hairen/project/easy-cad-studio/studio/assembly/solver.py)、[assembly.tsx](file:///Users/hairen/project/easy-cad-studio/web/assembly/assembly.tsx)

1. **局部命名连接器（`Connector`）取代脆弱的整数 `face_index`**：
   - 每个 `Connector` 是绑定在零件局部坐标系上的正交右手基准架 `(origin, z_axis, x_axis)`：
     - **硬点直定**：`Connector(origin=(0, 0, 15), z_axis=(0, 0, 1), x_axis=(1, 0, 0))`；
     - **几何特征抓取**（面序变化后须复核，多个匹配时高亮候选供重选）：
       - `Connector.coaxial(shape, near=(x, y, z), end="top|bottom|center")`（自动提取最近圆柱/圆锥面精确轴线与端面交点）；
       - `Connector.planar(shape, near=(x, y, z), normal=(nx, ny, nz))`；
       - `Connector.spherical(shape, near=(x, y, z))`（自动提取球面精确球心）。
2. **单步 `mate()` 原语：同时完成「三维吸合摆位 + 运动副声明」**：
   ```python
   ground("cradle")
   mate("cradle", "l_front_ear", "l_control_arm", "front_bush", kind="revolute", limits=(-15, 15))
   mate("l_knuckle", "hub_spindle", "l_disc", "center_bore", kind="revolute")
   mate("l_knuckle", "caliper_lug", "l_caliper", "mount_face", kind="fastened")
   ```
   - **树分支自动求位姿**：若子实例尚未定位，直接由父子连接器变换 $T_{\text{child}} = T_{\text{parent}} \cdot C_{\text{parent}} \cdot T_{\text{offset/flip}} \cdot C_{\text{child}}^{-1}$ 计算精确世界位姿，**AI 全程零空间三角函数心算**。
   - **已定位实例**：默认核对相对位姿，保持源布置。依据关系图判断是否形成闭环。仅校验被约束的自由度，区分定位基准与实际接触面。可单独使用摆位或运动声明。
3. **柔性件语义与闭环诊断**：
   - `flexible` 标记零件属性，工程场景另行记录端点随动、等效关节或包络假设。缺少变形模型时标明覆盖范围。过盈许可绑定实例对、区域、限值和依据。
   - 位置 0.01 mm、角度 0.001 rad 作为待标定的求解容差示例，工程验收按图纸要求。闭环异常分别记录冗余、冲突或未收敛的依据，显示残差和相关接口。保留原关节及最后有效姿态，隔离受影响的试动范围。修改为固定副须经工程师明确选择，另存候选并复核自由度。
   - 左侧装配面板支持用户对任意关系一键切换运动副类型（`固连 / 转动 / 移动 / 圆柱 / 球面 / 平面`）或切换刚性组。

---

### 模块 3：B-Rep 接触图增强识别与外部多文件 STEP 工程导入
**涉及文件**：升级 [contact_graph.py](file:///Users/hairen/project/easy-cad-studio/studio/assembly/contact_graph.py)、[viewer.py](file:///Users/hairen/project/easy-cad-studio/studio/projects/viewer.py)、[projects.py](file:///Users/hairen/project/easy-cad-studio/studio/api/projects.py)、[tools.py](file:///Users/hairen/project/easy-cad-studio/studio/design/tools.py)（新增 `easycad contacts`）

1. **`contact_graph.py` 几何识别覆盖面扩展**：
   - **新增圆锥面（`GeomAbs_Cone`）配副**：锥轴承、锥销、球头锥柄同轴贴合识别；
   - **新增 NURBS 自由样条面特征还原（Surface Canonicalization）**：对外部 CAD 导出退化的 `GeomAbs_BSplineSurface` 采样网格法向与主曲率，拟合还原等效平面（法向方差 `< 1e-5`）、等效圆柱面与等效球面，以独立采样点复核距离、法向残差和覆盖范围。阈值需按模型尺度标定，近似结果仅用于候选识别，测量仍取原始几何；
   - **小气隙功能同轴识别**：除零间隙接触外，支持识别径向间隙 `0.02 ~ 1.5 mm` 内的非接触同轴旋转对（如转子与定子、间隙轴套），明确标注实测径向间隙供区分 `revolute` 与压装 `rigid`。
2. **`easycad contacts` 建模与改模交叉审计命令**：
   - AI 在修改已有零件（如扩大减振器内管或轴颈）前调用 `easycad contacts --part <key>`，获得筛选范围内的相邻实例、匹配几何和实测间隙。列明未覆盖范围。小气隙或同轴只能提示可能配合，压装与可转动关系需结合设计依据判定；
   - 对用户点选表面改型后若发生拓扑面序重排，自动按几何基准（法向、轴线、质心邻域）重绑定或提示重选，杜绝误绑错面。
3. **外部工程包导入（整装 STEP + 顶层引用目录包）**：
   - 升级 STEP XDE 读取：保留源文件的**共享零件定义、父子实例树与重复紧固件计数**（不再全部拍平为独立 `part1..partN`），支持上传含顶层总成与子件 STEP 的 `.zip` / 目录包，缺引用件时保留树节点占位并列出导入对账摘要。保留目录结构，按相对路径解析包内引用；同名、缺件、多根和单位冲突分别提示。
   - **散件与扁平数据**：已确认统一坐标的几何可按原位展示。局部坐标散件需补实例变换或让用户确认重建布置。多实体零件保留原组织，BOM 用于数量对账。
   - **与现有 DMU 衔接**：优先读取受支持的明确机构数据和既有确认记录。几何推断标明两端实例、候选类型与歧义。用户指定运动目标后，只确认影响该工况的机架、刚体组、驱动、限位与参考系。记录实测姿态、碰撞、求解异常及覆盖范围。
   - **工程持久化**：本地目录保存原始交付包、配置、定义与实例树、基准、设计源码、几何快照、确认关系及工况。供应商换版时先出差异候选，可靠匹配后继承，失效引用重新指认。跨机重开与回退需复测。

---

### 模块 4：四层静态装配核验与局部遮挡剥离特写渲染
**涉及文件**：升级 [interference.py](file:///Users/hairen/project/easy-cad-studio/studio/checks/interference.py)、[review.py](file:///Users/hairen/project/easy-cad-studio/studio/checks/review.py)、[render.py](file:///Users/hairen/project/easy-cad-studio/studio/geometry/render.py)、[ChecksPanel.tsx](file:///Users/hairen/project/easy-cad-studio/web/checks/ChecksPanel.tsx)

1. **`easycad check` 升级为四层轮末检查**。先汇总成功、失败和引用旧版的部件，核对实体有效性及参考片体用途。检查项绑定候选版本，报告通过、偏差、待核实或计算失败。局部问题可直接带入下一轮。
   - **第一层 · 实体相交**：报告实例对、实测重叠体积和交集位置。交集包围盒跨度用于定位。沿允许调整的方向试移并复测接口和相邻件，注明建议位移与验证范围。预期过盈仍显示实际值及依据。
   - **第二层 · 缺件与连接**：用用户清单或 BOM 判断漏装；分别报告未连接分量、未声明关系和最近距离。没有清单时标明完整性未知。0.5 mm 仅可作为筛选示例，邻近件同样可能漏装连接。
   - **第三层 · 接口闭合度核验（`mate_closure`）**：逐条核对已声明连接副两端的实际 B-Rep 几何是否满足声明的偏置、同轴或贴合要求（输出轴线偏心 `eccentricity_mm`、法向夹角误差 `angle_err_deg` 与安装面脱开间隙 `gap_mm`），抓出“代码声明了固连、实际安装面悬空 3 mm”的隐蔽缺陷。
   - **第四层 · 用户尺寸目标与锁定件零变动指纹核验**：延续并强化 `span / bore / axis_distance / min_gap / frozen` 精确回读，支持点击检查项直接在 3D 视口聚焦问题零件对与接口。
2. **局部接口特写渲染（`easycad render --focus`）**：
   - 扩展 [render.py](file:///Users/hairen/project/easy-cad-studio/studio/geometry/render.py)：新增 `--focus <part_key | mate:N>`、`--ghost-others`（自动将遮挡视线的非焦点外壳半透明化）以及 `iso_back`、`back`、`left`、`bottom` 完整 8 视角，让 AI 能像 zCAD 一样看清转向节背面卡钳、衬套孔位等内部连接细节。

---

### 模块 5：`easycad probe` 沙箱微探针与按需工程 Playbooks
**涉及文件**：新增 `studio/design/playbooks.py`，扩展 [tools.py](file:///Users/hairen/project/easy-cad-studio/studio/design/tools.py)

1. **`easycad probe`（草稿微探针，不污染候选历史）**：
   - 支持 `easycad probe SCRIPT.py`：在现有隔离执行环境内试算（0.2～0.8 s 为小样预期，待测）一段高风险几何构造（如变截面放样 `loft`、空间螺旋弹簧扫掠、多边形边倒圆、连接器矩阵吸合），返回实体有效性、面数、包围盒与精确报错行，避免在主工程里反复整包试错。
2. **`easycad guidance [topic]`（按需调阅的简短工程 Playbooks，保持主系统提示词极简）**：
   - `skeleton`：复杂总成如何先定全局硬点、对称基准面与零件接口清单再动手画实体；
   - `mates`：如何定义局部 `Connector`、使用 `place(..., mirror="XZ")` 对称复用以及 `mate()` 树式装配；
   - `complex_solids`：build123d 放样、扫掠（螺旋弹簧/防尘波纹套/防倾杆空间弯管）与倒圆防破面实战规范；
   - `assembly_audit`：如何结合 `easycad check` 四层报告、`easycad contacts` 与 `render --focus` 背面特写闭环修模。

---

### 模块 6：zCAD 风格内嵌核验图过程流与工作台联动
**涉及文件**：升级 [agent.py](file:///Users/hairen/project/easy-cad-studio/studio/design/agent.py)、[ThinkingBlock.tsx](file:///Users/hairen/project/easy-cad-studio/web/design/ThinkingBlock.tsx)、[DesignPanel.tsx](file:///Users/hairen/project/easy-cad-studio/web/design/DesignPanel.tsx)

1. **步骤智能聚合 + 内嵌多视角/特写核验缩略图**：
   - 在现有多步 `ThinkingStream` 基础上，支持对连续同类工具步骤折叠计数（如 `查阅工程建模指南 ×3`），展开可看每一步摘要与耗时；
   - 当 AI 调用 `easycad render` 生成总装多视图或 `--focus` 局部接口特写图时，自动将图片关联至当前过程流节点，**在右侧思考流中直接内嵌高清缩略图卡片**（点击可原图放大审阅），工程师可直观看到 AI 发现问题并自我返修的全过程。
2. **共享实例局部改型交互保护**：
   - 当用户在 3D 视口点选某个共享实例（如 4 只相同衬套中的左前衬套，或左右镜像控制臂中的左侧臂）要求修改时，明确传递所选实例键与共享关系：支持**同步更新全部共享实例**，或**仅将所选实例独立派生（fork）为单侧新定义**。用户明确“只改这里”时直接派生。若共享范围含锁定件，显示影响清单并保留锁定。
3. **多轮修改与生成进度恢复**：
   - 保存请求原文、目标版本、所选实例与局部几何、确认的长期要求、锁定范围和本轮目标。用户指向上轮草稿时明确其版本。新要求替代旧要求时保留变更记录。
   - 按任务、版本和顺序恢复已交付部件、工具摘要、核验图与最终状态。刷新重连去重，取消后迟到事件不能覆盖新稿。重试从有效结果继续。仅询问当前尺寸或姿态时直接回读。
   - 候选共享可比较的基线，保存改前改后实测值、受影响实例及未完成项。用户可以接受、回退或继续修改。

---

## 三、分阶段实施与 Git 提交路线

按模块独立提交，先运行受影响的验证集，跨层里程碑再执行完整构建和回归。以下为计划。工作台验收从第一阶段开始，每次保留输入、版本、画面和复测结果。

| 阶段 | 核心交付物 | 工作台验收 |
| --- | --- | --- |
| Phase 1 · assembly-core | 单文件兼容、多文件独立构建、实例与镜像、连接器、逐件展示与单侧改型 | 从空白生成斜置多件机构，主动让一件圆角失败；检查前序件可见、修复后轴线和镜像方向正确。改共享参数、同名外部文件和单个实例，分别核对重算范围及旧版回退 |
| Phase 2 · assembly-check | 四层静态检查、锁定复核、闭环异常定位 | 分别构造遗漏件、近邻未连接、要求贴合却脱开 2 mm、合法偏置、刚件穿透、超出许可区域的过盈及冲突闭环。检查能从报告定位，修改后复测，原关节保留 |
| Phase 3 · step-contacts | XDE 引用包、配副候选和版本复用 | 同一总成以整装、引用包、缺件包及局部散件导入。对账重复件、位姿和单位。用压装及转动配合、近似样条孔及单件球面验证歧义处理。供应商换版后复查失效基准 |
| Phase 4 · copilot-workflow | 局部试算、按需手册、特写及过程恢复 | 从视口提出局部反馈，核对工具结果与候选一致。生成中刷新、取消、重试、切换工程，核对步骤与模型版本。AI 自主选用工具，按最终结果评价 |
| Phase 5 · complex-e2e | 复杂总成和外部工程盲测 | 执行下列任务，按生成质量、修订可靠性和运动验证分别出具证据 |

### 端到端验收与历史问题

1. **首稿质量**。同样的用户原话和参考资料，分别在原生 Codex 与 EasyCAD 内置 Codex 从空白生成，记录模型、工具环境与耗时。先做前下控制臂，再做 25 件以上麦弗逊前悬架、副车架、转向齿条、防倾杆与通风盘式制动总成。隐藏来源，同视角对照整装、背面及接口剖视。工程师逐项评审截面、衬套与球头座、弹簧上下座、卡钳安装、周边包络和材质。记录缺件、失真点和返修次数。补一组跨领域机构，检验通用性。
2. **十轮迭代**。第一轮给出硬点、孔距与锁定范围。后续包含只读问答、点面修改、单侧派生、改动共享件、加圆角导致面序变化、冲突要求、候选切换、关闭重开与回退。逐轮对比要求、受影响实例和实际几何。用外包尺寸及体积相同但孔位变化的反例验证锁定保护。
3. **真实外部项目**。从顶层工程导入，核对装配位置，定向改型后按原工况验证轮毂旋转和转向。对指定测点记录参考系、目标值、实测值、阻碍位置和原因。区分离散采样、连续检查覆盖和求解失败。回到设计候选修订并复测。
4. **性能与恢复**。37 件样件分别记录首次可见、首次完整显示、单件修改、共享依赖重建、检查及导出的耗时。记录硬件、模型规模、冷暖缓存、重复次数与分布。单件热重建低于 1.5 s 为待测目标，计时从提交变更到视口出现对应新几何。

| 历史证据或待核问题 | 保留的验收要求 |
| --- | --- |
| 已有十件控制臂局部改孔与候选切换；旧基线曾因缺几何指纹显示未核实 | 重开旧工程，核实冻结件；另验从零造型。见《acceptance_report.md》 |
| Antigravity 七件工装四轮记录；零位间隙 21.9028 mm，45° 的 2.36 mm 为当时推算 | 用当前构建在指定姿态重新实测，记录最小间隙对应位置。见《complex_blind_test_report.md》 |
| 自由建模原评估列出参考片体、复杂选面、长期约定和大装配重建等问题 | 按本版十轮与规模用例逐项回归，记录适用版本。见《free_modeling_plan.md》 |
| “生成的订阅”原始现象仍待对齐 | 分别跟踪已登录 Codex 入口发起生成及工作台进度刷新重连。保留实际界面现象、引擎与任务记录，确认原问题后再关闭 |

## 四、实施前的决策与记录

- 上述函数名和目录组织是可选工程能力的设计示意，AI 可以沿用原生库和单脚本。需要改变工程约束、共享定义作用范围或关节语义时，以用户已表达的意图为准。
- 各项验收记录对应构建、输入、基线、期望值与容差、实测结果、画面及剩余缺口。首次生成和人工指导后的结果各保留一份。缺少企业标准的部位注明假设，交工程师评审。
- 本稿以本地方案为编辑源。纳入仓库及启动开发保留为后续决策。
