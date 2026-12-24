# EasyCAD Studio 案例库（Examples & Showcase）

本目录收录 EasyCAD Studio 的默认开箱示例，以及在原生工作台内由 AI 从零自主生成、经确定性 B-Rep 几何与运动学核验的典型工程案例（含完整参数化源码、渲染四视图与实例化 STEP）。

> **隔离说明**：EasyCAD 的 AI 设计沙箱只在独立临时任务目录运行，不会读取仓库中的 `examples/`，因此可放心用于开源展示与离线复现，不影响盲测基准。

---

## 案例总览

| 案例 | 目录 | 零件实例 | 运动副 / 自由度 | 建模模式 | STEP |
| --- | --- | :---: | :---: | :---: | :---: |
| **12 工位相位联动曲柄滑块系统** | [12-station-reciprocating/](12-station-reciprocating/) | **260**（15 种共享定义） | 271 副（36 转动 + 12 移动）· 12 闭环 · 11 耦合 · **1 DOF** | 模块化（18 文件） | [model.step](12-station-reciprocating/model.step) (2.45 MB) |
| **六轴工业机械臂及平行夹爪** | [6dof-industrial-robot/](6dof-industrial-robot/) | **43** | 42 副 · **8 DOF**（J1–J6 + 双指夹爪） | 模块化（34 文件） | [model.step](6dof-industrial-robot/model.step) (3.41 MB) |
| **紧凑型工装摇臂压紧机构** | [rocker-clamp-fixture/](rocker-clamp-fixture/) | **8** | 3 副 · **1 DOF**（摇臂转轴 + 限位挡块） | 单文件 `model.py` | [model.step](rocker-clamp-fixture/model.step) (0.81 MB) |
| **人体工学轻量化电竞鼠标** | [ergonomic-gaming-mouse/](ergonomic-gaming-mouse/) | **20** | 外观曲面装配（自由曲面放样 + 分件） | 单文件 `model.py` | 源码一键重建（原 STEP 27 MB 未入库） |
| **前下控制臂总成（默认示例）** | [arm.py](arm.py) | **10** | 汽车底盘控制臂 + 衬套 + 球销 | 单文件 `arm.py` | [control-arm.step](control-arm.step) (3.25 MB) |

---

## 1. 12 工位相位联动曲柄滑块系统（260 件 · 12 闭环 · 1 DOF）

[进入案例目录 →](12-station-reciprocating/)

- 沿 Z 轴等距排列 12 套曲柄滑块闭环机构（中心距 80 mm，曲柄偏心距 25 mm，连杆中心距 100 mm，相邻工位 30° 相位差）。
- 15 种共享零件定义（底座、框架、轴承支座、6002 轴承、曲柄轴/盘、偏心销、连杆与铜衬套、滑块、双导轨、挡圈与 M6/M10 紧固件），87 个全局参数，估算整机质量 38.19 kg。
- 经独立评估器 [eval_12station_benchmark.py](../tests/benchmarks/eval_12station_benchmark.py) 对 0～360° 全周期 × 12 工位共 **4,332 个运动位置点** 校验，全部通过（最大误差 `0.000000 mm`，每工位行程 `50.000 mm`）。

![12 工位相位联动曲柄滑块四视图](12-station-reciprocating/preview.png)

---

## 2. 六轴工业机械臂及平行夹爪（43 件 · 8 DOF）

[进入案例目录 →](6dof-industrial-robot/)

- 完整 34 文件模块化工程（`skeleton.py` + `parts/*.py` + `assembly.py`），涵盖底座铸件、航插接口板、J1–J6 RV 减速器与伺服电机壳体、带侧壁减重加强筋槽的大臂主体、腕部结构、末端电动平行双指夹爪及 M5/M8/M12 紧固件。
- 支持多自由度联调与单件增量改型。

![六轴工业机械臂四视图](6dof-industrial-robot/preview.png)

---

## 3. 紧凑型工装摇臂压紧机构（8 件 · 1 DOF）

[进入案例目录 →](rocker-clamp-fixture/)

- 单文件参数化建模：带安装孔底板、对称双立柱支耳、黄铜转轴销、带减重槽主摇臂、压紧橡胶垫、操作手柄与后端机械限位挡块，含转动副与机械硬限位干涉验证。

![紧凑型工装摇臂压紧机构四视图](rocker-clamp-fixture/preview.png)

---

## 4. 人体工学轻量化电竞鼠标（20 件 · 自由曲面）

[进入案例目录 →](ergonomic-gaming-mouse/)

- 演示复杂自由曲面放样与多件外观分件：掌托上壳、左右独立主按键、侧键、滚轮与亮黑中岛、DPI 指示灯、底壳中框及脚贴（完整 `model.py` 可直接在 EasyCAD 中重建实体与 STEP）。

![人体工学轻量化电竞鼠标四视图](ergonomic-gaming-mouse/preview.png)
