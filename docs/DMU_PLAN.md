# EasyCAD Studio 工业级自动 DMU 定稿实施方案

> [!IMPORTANT]
> **已拍板的三大核心原则（定稿锁定）**
> 1. **完整一体化交付**：一次性打通「精确闭链运动学 + 零漏报连续扫掠与二分撞停 + 外部 STEP 纯几何自动配副 + DFA 可拆装性核验 + Exudyn 工程动力学 + 全套三维空间强交互 UI」，不留半成品。
> 2. **严格受控触发（不后台自动跑）**：轮末例行检查绝不静默自启 DMU。仅在**用户主动点击触发**，或 **AI 识别到机构风险后询问用户并获确认**（或用户在自然语言中明确下达运动核验指令）时执行，把算力与决策权 100% 留给工程师。
> 3. **全栈工业级内核（正确性优先）**：采用 **`OCCT (B-Rep 真值)` + `CasADi / py-slvs (精确代数约束与雅可比诊断)` + `Coal / hpp-fcl (工业级凹网格 BVH 零漏报粗筛)` + `Exudyn (正统 DAE 多体动力学)`**，所有依赖均具备 Python 3.12 Apple Silicon / Linux 原生预编译二进制包。

---

## 一、 工业级技术栈与职责边界

| 层级 | 工业级选型 (`pyproject.toml`) | 核心工程职责 | 正确性误差边界 |
|---|---|---|---|
| **几何真值与物理属性层** | `build123d` / `OCP` (OpenCASCADE) | B-Rep 精确最小距离（`BRepExtrema`）、布尔交集体积（`BRepAlgoAPI_Common`）、精确体积/质心/惯性张量（`GProp_GProps`）、圆柱/平面/球面/锥面拓扑提取 | 交集体积噪声阈值 $10^{-6}\text{ mm}^3$；表面距离机器精度 |
| **精确运动学与机构诊断层** | `casadi` + `py-slvs` (SolveSpace) | 开链/多环闭链（四连杆、曲柄滑块、并联机构）、机械耦合副（齿轮比、齿条、丝杠螺距）、解析雅可比矩阵 $J(q)$ SVD 自由度（DOF）/过约束/奇异死点诊断 | 闭链位置残差 $\|r(q)\|_\infty < 10^{-6}\text{ mm}$，角度残差 $< 10^{-7}\text{ rad}$ |
| **零漏报加速与拆装规划层** | `coal` (原 `hpp-fcl`, `BVHModel_OBBRSS`) | 原始凹三角网格（**不转凸包、不填平孔槽**）距离与碰撞粗筛；附加 $+2(\delta_a+\delta_b)$ 网格弦高安全裕度；无碰撞拆装抽离通道搜索 | **数学严格零漏报（Zero False Negatives）**；二分撞停精度 $\pm 0.01^\circ$ / $\pm 0.001\text{ mm}$ |
| **工程多体动力学层 (MBD)** | `exudyn` | 基于 DAE 微分代数方程求解驱动峰值扭矩、轴承约束反力、重力平衡姿态、弹簧-阻尼动态响应 | 力学假设（材料密度、摩擦、外载）显式单列，几何过盈一律回交 OCCT 终审 |

---

## 二、 系统架构与模块全景

按 [PROJECT_STRUCTURE.md](PROJECT_STRUCTURE.md) 规范，新增与升级模块如下：

```mermaid
flowchart TD
    subgraph Trigger["受控触发层（绝不后台静默自启）"]
        T1["用户主动点击 (装配面板 / 检查面板 / 底部时间轴 / ⌘K)"]
        T2["AI 询问卡片 -> 用户点击确认 [运行全行程 DMU]"]
        T3["用户在对话中明确要求运动/撞停/拆装/扭矩核验"]
    end

    subgraph Backend["确定性 DMU 服务端内核 (SandboxRunner 隔离执行)"]
        CG["studio/assembly/contact_graph.py · 纯 B-Rep 自动配副推断 (同轴/共面/球面/螺栓组)"]
        KS["studio/assembly/solver.py · CasADi + py-slvs 闭链求解与雅可比 DOF/死点诊断"]
        SW["studio/checks/swept_dmu.py · Coal 保守粗筛 + Lipschitz 自适应扫掠 + 二分撞停 + 包络壳"]
        DF["studio/assembly/disassembly.py · Coal + OCCT 轴向与多段拆装通道核验 (DFA)"]
        DY["studio/assembly/dynamics.py · Exudyn 驱动扭矩 / 轴承支反力 / 重力平衡求解"]
        CG -->|"确认配合"| KS
        KS --> SW
        KS --> DY
        SW --> DF
    end

    subgraph Output["持久化版本证据 (revisions/<rev>/dmu/)"]
        O1["dmu_report.json (间隙谱 d_min(q) / 精确撞停角 / 死点 / 拆装结论 / 扭矩曲线)"]
        O2["x-dmu-*.json (关键干涉帧精确 B-Rep 交集网格)"]
        O3["env-*.json (运动件全行程扫掠透明包络网格, role='reference')"]
    end

    T1 --> Backend
    T2 --> Backend
    T3 --> Backend
    Backend --> Output
```

### 核心算法规格

1. **纯 B-Rep 几何配合自动识别（`contact_graph.py`）**：
   - 扫描全部零件精确曲面：同轴圆柱面对（配合间隙带内）+ 轴向贴合端面 $\rightarrow$ 候选 `revolute`；纯同轴无轴向锁止 $\rightarrow$ `cylindrical`；法向相反共面平面 + 侧向导向面 $\rightarrow$ `slider`；多孔阵列同轴 + 大面积贴合平面 $\rightarrow$ `rigid`（螺栓组固连）；底面最大外接支撑件 $\rightarrow$ `grounded`。
   - 所有自动识别关系标记 `status: "inferred"` 并附带精确面索引依据，经用户点击确认（或用户在对话中授权 AI 确认）后写入版本关系，导入外部无脚本 STEP 即可直接跑完整 DMU。
2. **Lipschitz 自适应步长防漏检 + 二分精确撞停（`swept_dmu.py`）**：
   - 利用雅可比矩阵与各零件绕瞬心最大包络半径导出相对位移速率上界 $L_{ab}$；
   - 在位姿 $q$ 经 `Coal` 保守粗筛（阈值含 $+2\delta_{\text{mesh}}$ 弦高误差）与 `OCCT BRepExtrema` 精算得最小间隙 $d_{\min}(q)$，取绝对安全步长 $\Delta q_{\text{safe}} = \max(\Delta q_{\min}, \frac{d_{\min}(q) - \epsilon}{L_{ab}})$ 推进，**100% 杜绝薄壁挡片跨步漏检**；
   - 一旦检测到接触带或穿透，切换 Brent/二分搜索在 B-Rep 精确距离函数上收敛至 $d(q_{\text{stop}}) \in [0, 10^{-4}]\text{ mm}$，输出真实物理硬限位角度、接触件对与三维接触坐标。
3. **可装配性与拆装通道核验（`disassembly.py`）**：
   - 针对紧固件、销轴、独立子件，沿配合主轴正/反方向及正交方向执行 `Coal` 连续扫掠包围盒 + `OCCT` 关键位复核，自动判定是否存在无干涉抽离通道，检出“装入后被外壳锁死无法拆卸”的设计缺陷。
4. **正统机械动力学分析（`dynamics.py`）**：
   - 由 OCCT `GProp_GProps` 从 B-Rep 实体直接读取精确体积、质心与惯性张量，结合材料密度（默认钢 `7850 kg/m³` / 铝 `2700 kg/m³`，支持按件指定）自动构建 `Exudyn` 刚体多体系统，计算全行程驱动力矩曲线、峰值功率与铰链支反力。

---

## 三、 交互机制设计（“用户点击”或“AI 询问确认”双轨受控流）

严格落实第 2 条决策：**系统绝不在每轮建模结束后偷偷自动跑 DMU**。

```mermaid
stateDiagram-v2
    [*] --> ModelReady: 生成新候选 / 导入 STEP (仅完成轻量静态检查)
    ModelReady --> AskPrompt: AI 检测到活动运动副或未配副多件机构 (用户未显式要求 DMU)
    ModelReady --> RunningDMU: 用户主动点击「运行 DMU」按钮 / ⌘K
    ModelReady --> RunningDMU: 用户在自然语言中明确指令“跑全行程 DMU / 测撞停”

    AskPrompt --> RunningDMU: 用户点击消息内确认卡 [立即运行自动 DMU]
    AskPrompt --> Idle: 用户点击 [暂不需要] 或继续普通改模

    RunningDMU --> InteractiveReview: 生成间隙热力谱 + 底部时间轴 + 3D 标尺
    InteractiveReview --> PoseIssueRef: 用户点击异常帧 / 撞停点 -> 「引用此工况修改」
    PoseIssueRef --> ModelReady: AI 针对该精确姿态改模并复测同一工况
```

### 1. AI 询问用户的标准交互形式（非打断式确认卡）
- **规则写入工具契约**：当用户在对话中没有明确要求运动仿真/行程核验时，AI 完成几何建模与静态 `easycad check` 后直接交付模型，并在 Markdown 回复末尾输出结构化询问协议块（由前端 [AssistantMarkdown.tsx](../web/design/AssistantMarkdown.tsx) 渲染为精致的**嵌入式 DMU 询问卡片**）：
  - 若已有 `ASSEMBLY` 运动副：显示 `检测到运动机构（1 个转动副 · 0°~45°），是否执行自动 DMU 核验？` $\rightarrow$ 按钮：`[全行程干涉与撞停]` `[含拆装通道检查]` `[含驱动力矩分析]`
  - 若为无关系的外部导入 STEP：显示 `当前装配（8 件）尚未定义运动副，是否先自动识别几何配合？` $\rightarrow$ 按钮：`[自动识别配合关系]`
- **零 Token 瞬时响应**：用户点击卡片上的 `[全行程干涉与撞停]` 时，**直接调用后端确定性接口 `POST /api/dmu/run`**（秒级出真值报告并点亮底部热力谱时间轴，无需再消耗一次大模型对话等待）；只有当检出干涉且用户点击 `[让 AI 修复此干涉]` 时才发起下一轮 AI 修改。

### 2. 用户主动发起的四个原位入口
1. **左侧 `装配与机构` 面板**：顶部 `[自动识别配合]`（无关系时）与 `[运行 DMU ▾]` 按钮（支持勾选：全行程间隙与撞停 / 拆装可抽离性 / Exudyn 动力学载荷），以及单个运动副行右侧的闪电试运转图标。
2. **右侧 `工程检查` 面板**：在 `动态与行程 (DMU)` 专节未运行时显示清晰的 `未执行动态核验 · [运行自动 DMU]` 按钮（替代目前写死的“未验证完整行程”静态文字）。
3. **底部悬浮 `DMU 时间轴`**：进入任意运动副试动时，若尚未跑过全行程核验，轨道右侧显示 `[扫描全行程间隙谱]` 按钮；跑完后轨道立即升级为红/琥珀/青绿彩色热力谱并激活精准撞停吸附。
4. **全局命令面板（`⌘K`）**：一键检索执行 `DMU：全行程零漏报扫掠`、`DMU：搜索物理撞停极限`、`DMU：自动识别 STEP 配合`、`DMU：可拆装性检查`、`DMU：动力学扭矩与反力分析`。

### 3. 强交互复核与工况直引
- **物理撞停阻尼吸附**：拖动底部游标到达二分法算出的真实接触角（如 $42.18^\circ$）时自动阻尼停靠，视口高亮接触点靶标与 `止挡接触 · 0.000 mm` 等宽胶囊；按住 `Alt` 强推越界才显示红色 B-Rep 干涉实体网格。
- **姿态绑定问题引用（Pose-Bound Issue Chip）**：点击任意窄间隙或干涉帧的 `[引用修改]`，输入框自动挂载 `@DMU[主摇臂转轴=31.40° | 主摇臂↔护罩 间隙 0.62mm]`（严格绑定当前 `version`、实例 `key` 与驱动姿态角），AI 修改后可在同一角度精准复测对比。
- **状态防呆隔离**：进入 DMU 试动/回放时自动暂存并收起爆炸视图；在非零运动姿态下按 `M` 测量时，画布顶部醒目标注 `当前测量姿态：+35.00° [切回零位 0°]`。

---

## 四、 商用级 UI 与三维空间可视化规格

延续现有 **Studio Dark / Drafting Light** 精密工业视觉体系，零弹窗遮挡，全部信息原位融入画布安全区与左右悬浮 Dock：

1. **底部悬浮「DMU 运动时间轴与间隙热力谱（`MotionScrubber.tsx`）」**：
   - 位于画布底部中央（左右悬浮 Dock 之间的安全区内，高 60px 毛玻璃胶囊面板）。
   - **上半层（18px 微型曲线层）**：绘制全行程最小间隙折线图 `d_min(q)`（或切换到动力学 `驱动力矩 N·mm` 曲线），标出全局极小值谷点与止挡竖线；鼠标悬停实时浮现等宽读数 `θ = 28.40° | d_min = 1.85 mm | τ = 412 N·mm`。
   - **下半层（精密游标轨道层）**：增强版 `VernierSlider`，轨道底色按实测间隙分段着色（翠绿安全段 / 琥珀预警段 / 亮青止挡刻线 / 绯红干涉段）；左侧配 `[▶ 播放]` `[⟲ 回零]`，右侧配 `[撞停吸附 ✓]` `[扫掠包络 ◻]` `[载荷曲线 ◻]` 开关与精确角度微步输入框（支持方向键 $0.1^\circ$ 点动）。
2. **3D 视口原位空间图层（扩展 [viewport.ts](../web/viewport/viewport.ts)）**：
   - **机构空间标尺 Gizmo**：转动副显示精密细轴线 + 半透明带刻度扇弧环（标示设定行程扇区、物理撞停红线与当前指针）；移动副显示精密毫米刻度导轨；耦合副（齿轮/丝杠）显示联动传动比标签。
   - **动态最近点激光连线 + 等宽胶囊**：实时连接当前姿态下最近点对 $P_a \leftrightarrow P_b$（双端十字靶标 + 高对比虚线 + 悬浮等宽胶囊 `最小间隙 2.14 mm`）；干涉态叠加绯红半透明真实交集网格 `x-dmu-*.json` 与 `干涉 12.6 mm³` 警示胶囊。
   - **全行程扫掠包络层**：开启 `[扫掠包络]` 后，以冰蓝低不透明度菲涅尔边缘着色叠加渲染运动件全行程包络体（复用 `role="reference"` 管线，不干扰原始零件点选）。
   - **拆装抽离箭头（DFA 模式）**：绿色实线箭头标示可无碰撞拆出方向与所需净空距离，红色锁死图标标示被阻挡零件及阻挡碰撞面。
3. **左侧 `装配与机构` 面板（升级 [assembly.tsx](../web/assembly/assembly.tsx)）**：
   - 顶部展示机构学数学诊断徽章：`DOF: 1 · 闭链残差 < 1e-7 mm`（异常时琥珀/红色提示 `过约束冲突` 或 `死点 @ 88.4°`）。
   - 外部 STEP「自动识别配合」抽屉：分组列出推断出的候选固定座、转动副、移动副、螺栓刚性组，悬停高亮对应圆柱面/贴合面，支持逐条勾选或 `[全部确认启用]`。
4. **右侧 `工程检查` 与 `设计助手` 面板（升级 [ChecksPanel.tsx](../web/checks/ChecksPanel.tsx) & [DesignPanel.tsx](../web/design/DesignPanel.tsx)）**：
   - `ChecksPanel` 新增独立折叠区 **`动态与行程 (DMU)`**：分块展示 ① 连续扫掠与物理撞停结果、② 动态目标（`dynamic_gap / stroke / hard_stop / extractable`）核对表、③ 可拆装性（DFA）清单、④ Exudyn 峰值扭矩与最大轴承反力摘要（明确附注材料密度与载荷假设）。
   - `AssistantMarkdown` 新增 **DMU 询问确认卡** 与 **可点击姿态胶囊**（`@pose[主轴=42.18°]`，点击直接驱动 3D 视口跳转定格）。

---

## 五、 API 契约与 `easycad` 工具规范

### 1. 新增 HTTP 接口（`studio/api/dmu.py`，挂载至 [app.py](../studio/app.py)）
- `POST /api/dmu/infer`：对指定 `project + version` 执行纯 B-Rep 几何接触图分析，返回候选 `ASSEMBLY`（不直接落盘覆盖，待用户点击确认）。
- `POST /api/dmu/confirm_relations`：将用户确认/微调后的配合关系保存为当前版本（或派生新候选）的正式 `ASSEMBLY` 并立即完成零位与雅可比 DOF 校核。
- `POST /api/dmu/run`：按用户勾选项（`sweep: bool`, `find_stop: bool`, `envelope: bool`, `disassembly: bool`, `dynamics: DynamicsConfig | None`）在 `SandboxRunner` 子进程中执行确定性 DMU，结果持久化至 `revisions/<rev>/dmu/dmu_report.json` 并返回前端。
- `GET /api/dmu/report`：读取指定版本已有的 DMU 报告与包络/干涉网格索引（未运行过则返回 `status: "not_run"`）。

### 2. AI 按需发现工具（[tools.py](../studio/design/tools.py) 新增 `easycad dmu`）
- 仅在用户明确要求运动/拆装/力学验证，或用户点击确认后由 AI 调用：
  - `easycad dmu --diagnose`：秒级运行雅可比 DOF、闭链残差与死点奇异诊断；
  - `easycad dmu --verify [--joint N] [--min-gap MM] [--find-stop] [--envelope]`：运行 Coal + OCCT 自适应零漏报扫掠与二分撞停搜索；
  - `easycad dmu --infer`：提取未定义配合 STEP 的几何接触图候选关系；
  - `easycad dmu --disassembly [--part KEY]`：核验零件无碰撞抽离通道；
  - `easycad dmu --dynamics --joint N [--rpm 60 | --torque 500] [--gravity 0,0,-9806.65]`：运行 Exudyn 多体动力学并返回扭矩/反力极值。

---

## 六、 一次性完整实施流水线（6 步闭环落地）

整套方案在同一开发周期内按自底向上依赖顺序一次性完成并验收：

1. **Step 1 · 工业依赖接入与精确运动学内核（`pyproject.toml`, `studio/assembly/solver.py`）**
   - 通过 `uv add coal casadi py-slvs exudyn` 锁定二进制依赖；
   - 实现开链/闭链多环精确求解、`gear / rack_pinion / screw` 耦合副、解析雅可比 $J(q)$ SVD 真实自由度/过约束/死点诊断，无缝兼容现有 [relations.py](../studio/assembly/relations.py) 数据结构。
2. **Step 2 · 纯 B-Rep 自动配副推断内核（`studio/assembly/contact_graph.py`）**
   - 基于 OCCT 精确曲面参数实现同轴圆柱、贴合平面、同心球面、多孔螺栓组刚性连接与底面支撑基座的纯几何识别与置信度证据输出。
3. **Step 3 · 零漏报连续扫掠、二分撞停与包络内核（`studio/checks/swept_dmu.py`, `review.py`）**
   - 实现 `Coal` 凹网格 $+2\delta$ 保守 BVH 粗筛、Lipschitz 自适应步长推进、Brent/二分法精确撞停搜索、关键干涉帧 B-Rep 交集网格导出、全行程参考包络网格生成，以及 `dynamic_gap / stroke / hard_stop` 声明式目标校验。
4. **Step 4 · DFA 可拆装性与 Exudyn 工程动力学内核（`studio/assembly/disassembly.py`, `dynamics.py`）**
   - 实现零件轴向/正交无碰撞拆装通道核验（`extractable`），以及基于 OCCT B-Rep 精确惯量张量的 `Exudyn` 驱动扭矩、轴承反力与重力平衡求解。
5. **Step 5 · 受控 API、AI 工具桥与商用三维强交互 UI（`studio/api/dmu.py`, `tools.py`, `web/`）**
   - 确保 [review.py](../studio/checks/review.py) 轮末检查**不自动跑 DMU**；打通 `POST /api/dmu/*` 与 `easycad dmu`；
   - 完成前端底部 `MotionScrubber.tsx`（间隙热力谱 + 折线图 + 撞停阻尼吸附）、视口空间扇弧 Gizmo + 最近点激光胶囊 + 扫掠包络层 + 拆装箭头、左侧自动配副确认抽屉、右侧 `ChecksPanel` 动态专节、带姿态问题引用 Chip 以及 `AssistantMarkdown` 中的 **AI 询问确认卡** 与可点击 `@pose` 胶囊。
6. **Step 6 · 全套回归单测与可见工作台端到端真实验收**
   - **后端精确性测试套件**：① 四连杆闭链残差 $< 10^{-6}\text{ mm}$ 与死点定位；② $0.8\text{ mm}$ 超薄挡片自适应防漏检 100% 检出与 $\pm 0.01^\circ$ 撞停精度；③ 孔轴/U 型槽凹腔旋转零假阳性；④ 锁死销轴拆装失败检出；⑤ Exudyn 单摆/摇臂解析力矩理论值对标（误差 $< 0.1\%$）。
   - **可见浏览器工作台全流程验收**：① 纯自然语言创建复杂闭链/带限位机构 $\rightarrow$ 验证轮末**未静默跑 DMU**、AI 弹出询问确认卡 $\rightarrow$ 点击确认卡秒出热力谱时间轴与撞停吸附 $\rightarrow$ 点击窄间隙帧引用给 AI 改模复测通过；② 导入外部无脚本多零件 STEP $\rightarrow$ 一键自动识别配合 $\rightarrow$ 完成全行程 DMU、拆装检查与扭矩曲线查看。
