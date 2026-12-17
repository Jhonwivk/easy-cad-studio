# EasyCAD Studio 项目结构

`studio/` 是 Python 后端，`web/` 是 React 与 Three.js 前端。仓库根目录保留两个工具链的依赖清单和统一启动入口。日常工程、上传的 STEP、生成脚本、版本数据及检查结果均保存在应用目录外。

| 变更 | 后端 | 前端 |
|---|---|---|
| 工作台与用户操作 | `studio/api/` 路由及请求类型 | `web/workbench/` 和 `web/shared/` |
| 项目、版本、导入与导出 | `studio/projects/` | `web/design/Files.tsx`、`session.ts`、`review.tsx` |
| 自然语言、补充意见、轮中核验和所选对象 | `studio/design/`（含 `tools.py` 同步工具桥） | `web/design/DesignPanel.tsx` |
| 实体生成、STEP 读写、拓扑索引与多视角渲染 | `studio/geometry/`（含 `render.py`） | `web/viewport/` 渲染、拾取、观察和剖切 |
| 点线面测量 | `studio/geometry/measure.py` | `web/measurement/` |
| 装配关系、基准和试动 | `studio/assembly/` | `web/assembly/` |
| 轮末检查与问题复查 | `studio/checks/` | `web/checks/` |

## 沿一次用户修改定位代码

1. `web/main.tsx` 挂载工作台。`Workbench.tsx` 协调当前版本、视图和跨面板选择，具体菜单、装配树和检查记录由对应组件渲染。
2. `studio/app.py` 组装路由和静态资源。`api/design.py` 对照当前版本校验用户引用。`design/selection.py` 将实例路径和几何引用传给 `design/conversation.py`。对话调用 `design/agent.py`，任务工作区内提供按需发现的 `easycad` 同步核验命令（`design/tools.py`），可同步触发构建预览、静态干涉与 `CHECKS` 实测、拓扑查询、精确测距、运动副试动及多视角渲染（`geometry/render.py`），最终产物作为候选保存。
3. `geometry/runner.py` 启动独立进程，统一经过 `studio/worker.py`。生成按 `geometry/build.py` 中的规则逐件显示，几何索引、网格和 STEP 交换分别由 `geometry/mesh.py`、`geometry/exchange.py` 管理。
4. 整轮对话交付一份新候选后，`checks/review.py` 安排一次独立检查。`checks/interference.py` 读取同版索引中的原始实体，结果保存在版本目录。检查不重新运行设计脚本，不会替用户采用或删除版本。
5. 选择检查记录时，用户发出的消息只引用本版记录。服务端核对版本、检查批次和两个实例，取回原始测量值。下一稿使用相同实例标识复测，找不到某一实例时提示重新核对。

## 工程约定

- 业务模块按所属功能放置。三个入口只负责启动、装配或隔离。新功能优先复用已有服务，避免直接在入口编写业务流程。
- `tests/backend/` 放后端契约和几何回归，`tests/frontend/` 放前端交互与纯逻辑回归。真实产品验收通过可见工作台，参考[工作台需求](WORKBENCH_REQUIREMENTS.md)。
- `docs/` 放设计、需求和验收记录，`examples/` 放工程样件，`public/` 放静态资源。`dist/` 由构建生成。
- 更改工程数据时保留已采用版本和用户输入。老版本没有检查记录时可以按需检查。
