# EasyCAD Studio

[![Release](https://img.shields.io/badge/release-v1.0.0-2563eb.svg)](https://github.com/Jhonwivk/easy-cad-studio/releases/tag/v1.0.0)
[![License](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.12-3776ab.svg)](pyproject.toml)
[![TypeScript](https://img.shields.io/badge/TypeScript-5.8-3178c6.svg)](package.json)
[![Three.js](https://img.shields.io/badge/Three.js-0.174-000000.svg)](package.json)

**AI 自主设计，EasyCAD 提供确定性工程能力，工程师掌握最终决策权。**

EasyCAD Studio 是一款面向机械与结构工程师的本机三维 CAD 智能协同工作台。你可以在同一个 WebGL 2 工作台内直接打开 STEP 装配体、点选点/边/面/实体、精确测量、用自然语言驱动 AI 编写参数化 B-Rep 代码并实时增量预览、按需执行工业级自动 DMU（闭链运动学、零漏报扫掠与撞停、纯 B-Rep 自动配副、DFA 可拆装性、Exudyn 多体动力学），并一键导出 PBR 渲染图与建模演化视频。

> 📖 查看完整 1.0 更新说明：[v1.0.0 发布与更新文档](docs/RELEASE_v1.0.0.md) · [变更日志 (CHANGELOG)](CHANGELOG.md)

---

## 核心特性（v1.0.0）

### 1. 自由编程建模与隔离沙箱
- **原生工程库自由调用**：AI 在隔离任务工作区直接编写 `model.py`（`build123d`、`OCP`、`numpy`、`scipy`），不把建模步骤固化为受限指令。
- **macOS 隔离沙箱与版本保护**：所有几何计算经 `SandboxRunner` 隔离执行；修改先保存为独立候选版本，支持同视角前后对比与测量复核，仅在工程师确认采用后更新主版本。
- **内置同步核验工具桥（`easycad` CLI）**：基于任务目录文件 RPC，提供 `build`、`check`、`inspect`、`measure`、`drive`、`render`、`memory`、`dmu` 按需发现与确定性回读。

### 2. 完整思考流与建模经验记忆（Memory）
- **多步思考流完整保留**：在 Antigravity / Codex / Gemini 多引擎及中途补充转向场景下，按时间顺序完整保留并展示每条推理记录，不再覆盖为单条。
- **确认制建模经验记忆**：AI 遇到并解决建模难题后通过 `easycad memory propose` 发起提案卡片，**未经用户确认绝不写入**；确认后持久化至工程记忆库，后续建模自动检索辅助排错。

### 3. 精密三维工作台与装配展示
- **高效看模与交互**：支持正交/透视、带边/线框切换、动态 XYZ 剖切（带三维半透明剖切平面与边框）、按所选节点局部爆炸、精确 OCCT 点/线/面/体测量与内联工程改名。
- **6 类运动副专属图标与零件缩略图**：为 `rigid`、`revolute`、`slider`、`cylindrical`、`ball`、`planar` 提供可区分的矢量图标；模型树每个零件节点名称前自动渲染基于真实网格的等轴测 SVG 缩略图。

### 4. 工程材质库、PBR 实时渲染与演化视频导出
- **14 种工程材质预设**：涵盖碳钢、不锈钢、铝合金、黄铜、紫铜、钛合金、铸铁、ABS、尼龙、POM、亚克力、橡胶、碳纤维、工业陶瓷；支持 AI 建模时通过 `show(..., material=...)` 自动匹配，也支持用户在界面按零件实时切换材质/颜色（无损持久化至 `appearance.json`）。
- **实时 PBR 与高清出图**：`MeshPhysicalMaterial` + 工作室三点布光 + `RoomEnvironment` 环境反射，支持曝光/反射/阴影实时微调与 PNG 渲染图导出。
- **建模演化回放与 MP4/WebM 导出**：自动记录导入、阶段构建与候选演化节点，支持多倍速步骤回放及基于 Pillow + `ffmpeg` 的高清演化视频导出。

### 5. 工业级受控自动 DMU（Auto-DMU）
- **严格受控触发（绝不后台静默自启）**：轮末例行检查仅执行轻量静态干涉；DMU 仅在用户主动点击、点击 AI 嵌入式确认卡、或在对话中明确下达核验指令时执行。
- **CasADi 精确闭链运动学与雅可比诊断**：支持开链/多环闭链（残差 $< 10^{-6}\text{ mm}$、$< 10^{-7}\text{ rad}$）、`gear / rack_pinion / screw` 机械耦合副，以及解析雅可比 SVD 自由度（DOF）/过约束/奇异死点诊断。
- **纯 B-Rep 自动配副推断**：无需脚本或零件名猜测，仅通过 OCCT 精确曲面接触图识别外部 STEP 的候选固定座与运动副（`status: "inferred"` 待确认）。
- **Coal 零漏报扫掠与二分精确撞停**：原始凹三角网格 `BVHModelOBBRSS` $+2(\delta_a+\delta_b)$ 保守粗筛 + Lipschitz 自适应步长推进 + OCCT 布尔终审 + 二分法精确物理撞停（实测精度 $\le \pm 0.01^\circ$），支持三维全行程扫掠包络与撞停磁吸时间轴（`MotionScrubber`）。
- **DFA 可拆装性与 Exudyn 多体动力学**：核验零件无碰撞抽离通道并三维标注拆装箭头/锁死警告；由 OCCT `GProp_GProps` 精确惯量驱动 `Exudyn` 求解全行程驱动扭矩曲线与轴承支反力（与解析理论值误差 $< 0.1\%$）。

---

## 环境要求与快速开始

### 环境要求
- **操作系统**：macOS（Apple Silicon / Intel，支持本机 `SandboxRunner` 隔离）
- **Python**：`3.12` + [uv](https://docs.astral.sh/uv/)
- **Node.js**：`24+` + [pnpm](https://pnpm.io/)
- **媒体编码**：`ffmpeg` / `ffprobe`（用于演化视频导出，可通过 `brew install ffmpeg` 安装）
- **浏览器**：支持 WebGL 2 的现代浏览器

### 安装与启动

```bash
git clone https://github.com/Jhonwivk/easy-cad-studio.git
cd easy-cad-studio

# 安装后端与工业计算内核依赖（build123d / OCCT / CasADi / Coal / Exudyn）
uv sync --frozen

# 安装前端依赖
pnpm install --frozen-lockfile

# 构建前端并启动本机服务（默认 http://127.0.0.1:8767/）
pnpm dev
```

也可在已配置的 macOS 上直接双击根目录的 `启动 EasyCAD.command`。

> 仅浏览 STEP、测量、静态检查、自动配副、DMU 仿真、渲染出图和视频导出均完全本机离线运行，无需登录云端 AI；使用右侧设计副驾发起 AI 建模需本机已配置 `agy`、`codex` 或 `gemini` CLI 之一。

---

## 示例案例库（Showcase）

查看 [examples/README.md](examples/README.md) 获取完整渲染图、模块化源码与 STEP 模型：

| 案例 | 规模 | 核心特性 |
| --- | --- | --- |
| [12 工位相位联动曲柄滑块系统](examples/12-station-reciprocating/) | 260 件 / 271 副 / 12 闭环 / 1 DOF | 15 种共享定义、11 相位耦合、4,332 点 `0.000 mm` 精度 + 2.45 MB STEP |
| [六轴工业机械臂及平行夹爪](examples/6dof-industrial-robot/) | 43 件 / 42 副 / 8 DOF | 34 文件模块化装配、局部大臂改型 + 3.41 MB STEP |
| [紧凑型工装摇臂压紧机构](examples/rocker-clamp-fixture/) | 8 件 / 3 副 / 1 DOF | 单文件参数化、机械限位撞停 + 0.81 MB STEP |
| [人体工学轻量化电竞鼠标](examples/ergonomic-gaming-mouse/) | 20 件 | 自由曲面放样与外观分件完整源码 |
| [前下控制臂总成](examples/arm.py) | 10 件 | 工作台内置默认开箱示例（含 `control-arm.step`） |

---

## 工程架构

```text
easy-cad-studio/
├── studio/                     # Python 3.12 + FastAPI 后端与确定性 CAD/DMU 内核
│   ├── api/                    # HTTP/SSE 路由（design, dmu, geometry, projects, contracts）
│   ├── assembly/               # 装配关系、CasADi 求解器、B-Rep 接触图、DFA 拆装、Exudyn 动力学
│   ├── checks/                 # 静态干涉检查、轮末复核、Coal+OCCT 零漏报扫掠 DMU
│   ├── design/                 # 多引擎设计代理、会话流转、记忆库、easycad RPC 工具桥
│   ├── geometry/               # build123d 沙箱执行、STEP 读写、网格与测量、材质预设、离线渲染
│   ├── projects/               # 本机单用户工程存储、版本管理、演化视频导出
│   └── worker.py               # macOS sandbox_init 隔离计算子进程入口
├── web/                        # React 19 + TypeScript + Three.js 前端工作台
│   ├── assembly/               # 模型树、缩略图、6 类运动副图标、装配面板、DMU 时间轴
│   ├── checks/                 # 静态检查与动态 DMU 报告面板
│   ├── design/                 # 设计副驾、思考流、记忆管理、演化回放、Markdown 确认卡
│   ├── measurement/            # 独立几何测量命令面板
│   ├── viewport/               # Three.js PBR 渲染器、剖切平面、外观编辑器、DMU 3D 图层
│   └── workbench/              # 顶栏、工作台编排、选择与视口 Hooks
├── tests/                      # 后端 pytest 精度/接口测试 + 前端 Node 原生单测
├── examples/                   # 示例模型与装配脚本
└── docs/                       # 架构规范、需求文档、Auto-DMU 方案与 1.0 发布文档
```

---

## 研发验证命令

```bash
# 后端代码风格检查
uv run ruff check studio tests

# 后端全量测试（63 项，含 CasADi / Coal / OCCT / Exudyn 精度基准）
uv run pytest -q tests

# 前端单元与组件测试（30 项）
node --test tests/frontend/*.test.mjs

# 前端 TypeScript 类型检查与生产构建
pnpm build
```

---

## 文档导航

- [v1.0.0 发布与更新文档](docs/RELEASE_v1.0.0.md)
- [变更日志 (CHANGELOG.md)](CHANGELOG.md)
- [工程开发准则 (AGENTS.md)](AGENTS.md)
- [工业级自动 DMU 实施方案](docs/DMU_PLAN.md)
- [工程基础与运行边界](docs/ENGINEERING_FOUNDATION.md)
- [三维工作台需求说明](docs/WORKBENCH_REQUIREMENTS.md)
- [项目代码组织规范](docs/PROJECT_STRUCTURE.md)
- [交互布局设计](docs/PROJECT_DESIGN.md)
- [三维视图架构](docs/VIEWER_ARCHITECTURE.md)

---

## 参与贡献与许可

欢迎提交 Issue 与 Pull Request，请先阅读 [贡献指南 (CONTRIBUTING.md)](CONTRIBUTING.md) 与 [安全说明 (SECURITY.md)](SECURITY.md)。

本项目基于 [Apache License 2.0](LICENSE) 开源发布。部分图标、分段控件、视图立方体与爆炸动画逻辑经适配复用自早期 EasyCAD，详见 [LICENSE-EasyCAD](LICENSE-EasyCAD)。
