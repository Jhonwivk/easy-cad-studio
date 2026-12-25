"""Task-local synchronous verification tools and file-based RPC bridge for the design agent.
Inputs: workspace requests under work/.easycad/rpc/ and the active task's model.py / revisions.
Outputs: deterministic OCCT geometry evidence, static checks, kinematics and multi-view renders.
Non-goals: prescribing modelling steps, loosening workspace-write sandboxing, or adopting revisions.
"""

from __future__ import annotations

import json
import math
import os
import re
import stat
import sys
import tempfile
import time
from pathlib import Path
from threading import Event, Lock, Thread
from uuid import uuid4

import numpy as np

from studio.assembly.relations import drive as solve_drive
from studio.assembly.solver import solve_multi_pose
from studio.checks.review import compute_interface_drifts, evaluate_hardpoints, prepare_targets
from studio.design.memory import list_memories, search_memories
from studio.design.playbooks import get_playbook, list_playbooks
from studio.geometry.materials import MATERIAL_PRESET_LIST
from studio.geometry.measure import angle_between, axis_distance, enclosed_area, minimum_distance
from studio.geometry.project_graph import (
    collect_project_files,
    is_modular_workspace,
    project_fingerprint,
    project_mtime_signature,
)
from studio.geometry.render import DEFAULT_VIEWS, VIEWS, render_views
from studio.geometry.runner import SandboxRunner
from studio.projects.storage import write_json
from studio.projects.workspace import summarize_revision_diff

TOOL_SPECS: dict[str, dict] = {
    "build": {
        "summary": "在隔离沙箱中同步执行 model.py 或 assembly.py，实时更新工作台三维预览并返回几何摘要（默认跳过耗时的中间全量 STEP 往返以提速，会话结束自动补齐完整 STEP 导出；超 30 件自动精简总览）。",
        "usage": "easycad build [--force] [--fast | --step] [--verbose]",
        "args": {
            "--force": "即使源码与上次构建相同也重新计算",
            "--fast": "快速迭代构建（跳过中间全量 STEP 导出回读；CLI 默认开启）",
            "--step": "立即执行完整 STEP 导出与回读核验（适合定稿前显式核验 STEP）",
            "--verbose": "即使零件超过 30 件也输出每个实例的完整摘要与连接器",
        },
        "units": "长度 mm，体积 mm³，直径 mm",
        "output": "revision, reused, part_count, parts, exchange, assembly, requirements_declared",
        "example": "easycad build",
    },
    "check": {
        "summary": "同步运行静态实体干涉求交与 CHECKS 要求实测；若 model.py 有改动则先自动构建。",
        "usage": "easycad check [--force] [--min-gap MM]",
        "args": {"--force": "强制重新执行静态干涉检查", "--min-gap": "可选；列出未接触但间隙小于该值的零件对 (mm)"},
        "units": "重叠体积 mm³（> 1e-6 记为重叠），间隙 mm",
        "output": "revision, status, total, excluded, tested, unknown, invalid, overlaps (含 penetration_mm/separation_mm), expected_overlaps, floating_parts, mate_closure, targets, tight_clearances, interface_drifts, recheck",
        "example": "easycad check",
    },
    "contacts": {
        "summary": "基于 OCCT 解析曲面与 NURBS 拟合扫描装配几何接触图，并分析指定零件的邻件、接口、共享定义实例与运动影响范围。",
        "usage": "easycad contacts [--part KEY]",
        "args": {
            "--part": "可选；指定零件 key 时返回该零件的几何邻件、声明配合、共享 part_def 同族实例与受影响运动副",
        },
        "units": "mm / deg",
        "output": "revision, grounded, inferred_joints, 或 part 级修改影响分析",
        "example": "easycad contacts --part arm_left",
    },
    "inspect": {
        "summary": "读取零件拓扑与精确几何参数（面/边/实体索引、法向、轴线、直径、面积、边长、包围盒）。",
        "usage": "easycad inspect [--part KEY] [--kind summary|faces|edges|solids] [--limit N]",
        "args": {
            "--part": "零件 key；省略时返回全部零件的拓扑计数与摘要",
            "--kind": "summary（默认）| faces | edges | solids",
            "--limit": "最多返回条数（1~2000，默认 40）",
        },
        "units": "坐标与长度 mm，面积 mm²，体积 mm³",
        "output": "revision, parts 或 part 详细拓扑列表",
        "example": "easycad inspect --part base --kind faces --limit 20",
    },
    "measure": {
        "summary": "对当前几何（或指定运动副驱动姿态）执行精确 OCCT 测量：最小距离（distance）、轴心距（axis_distance）、夹角（angle）或闭合轮廓面积（enclosed）。",
        "usage": "easycad measure [--op distance|axis_distance|angle|enclosed] [--joint INDEX --value NUMBER] TARGET [TARGET ...]",
        "args": {
            "--op": "distance（默认）| axis_distance（两圆柱/圆边中心距）| angle（面/轴夹角）| enclosed（闭合边面积）",
            "--joint": "可选；ASSEMBLY.joints 中的 0-based 运动副序号（需与 --value 同用，在驱动后的精确姿态下测量）",
            "--value": "可选；相对零位的驱动值（转动副为 deg，移动副为 mm）",
            "TARGET": "引用格式：key | key:face:N | key:edge:N | key:vertex:N | key:solid:N",
        },
        "units": "长度/距离 mm，角度 deg，面积 mm²",
        "output": "revision, op, pose(可选), distance_mm / angle_deg / area_mm2",
        "example": "easycad measure --op distance --joint 0 --value 45 stop_block rocker_arm",
    },
    "drive": {
        "summary": "按 ASSEMBLY 中声明的运动副试动求解刚体姿态（支持单副或 --drivers 多自由度耦合），或加 --sweep 在行程范围内多姿态抽检干涉与精确最小间隙。",
        "usage": "easycad drive (--joint INDEX (--value NUMBER | --sweep [--steps 5] [--clearance a:b,c:d]) | --drivers 0:15,1:20) [--graceful]",
        "args": {
            "--joint": "ASSEMBLY.joints 中的 0-based 序号",
            "--value": "相对零位的驱动值（转动副为度 deg，移动副为 mm）",
            "--drivers": "多自由度耦合驱动，逗号分隔 idx:val（例如 0:15,1:20 同时驱动上跳与转向）",
            "--graceful": "闭链过约束冲突时降级放开冲突闭环副并显式报告 degraded_joints",
            "--sweep": "沿 limits 行程均匀采样多姿态并检测运动干涉",
            "--steps": "行程采样点数（2~721，默认 5；例如 361 可按 1° 步长采样 0~360°）",
            "--clearance": "仅配合 --sweep；逗号分隔的零件对（如 stop_block:rocker_arm,stop_block:handle），返回各姿态精确 OCCT 最小间隙与全行程最小值",
        },
        "units": "转动副 deg，移动副 mm，位移 translation_mm (mm)，重叠 overlap_mm3 (mm³)，间隙 distance_mm (mm)",
        "output": "moved_parts 或 sweep 采样干涉与 clearance_summary 结果",
        "example": "easycad drive --joint 0 --sweep --steps 11 --clearance stop_block:rocker_arm",
    },
    "render": {
        "summary": "渲染当前几何的多视角正交/等轴测 PNG 图片到工作目录并内联推送至思考流，支持局部聚焦放大与周边半透明虚化。",
        "usage": "easycad render [--views iso,front,right,top] [--parts k1,k2] [--focus KEY|mate:N] [--ghost-others] [--overlaps] [--out preview.png]",
        "args": {
            "--views": f"逗号分隔的 1-4 个视角，可选: {', '.join(VIEWS)}",
            "--parts": "逗号分隔的零件 key 子集；省略时渲染全部零件",
            "--focus": "可选；聚焦放大目标（零件 key、逗号分隔多 key 或 mate:N / joint:N）",
            "--ghost-others": "配合 --focus 使用，将其余零件虚化保留上下文",
            "--overlaps": "若最近一次 check 检出重叠，红色高亮叠加重叠实体",
            "--out": "输出到工作目录的 PNG 文件名（默认 preview.png）",
        },
        "units": "比例尺 mm，像素 px",
        "output": "revision, path, image_url, views, parts, focus, ghost_others, overlaps_highlighted, width, height, bounds_mm",
        "example": "easycad render --views iso,front --focus hub_left --ghost-others --out focus.png",
    },
    "probe": {
        "summary": "在隔离沙箱中运行独立几何微探针脚本（验证扫掠/放样/圆角/Connector 等），不创建版本或修改当前模型。",
        "usage": "easycad probe SCRIPT.py",
        "args": {
            "SCRIPT.py": "工作目录内的 Python 探测脚本文件名（可赋值 RESULT 返回结构化证据）",
        },
        "units": "mm / deg",
        "output": "stdout, result",
        "example": "easycad probe test_fillet.py",
    },
    "guidance": {
        "summary": "按需查阅通用复杂装配与工程建模最佳实践指南（模块化结构、Mate Connector、复杂实体、四层核验、DMU 闭环）。",
        "usage": "easycad guidance [skeleton|mates|complex_solids|assembly_audit|dmu_loop]",
        "args": {
            "TOPIC": "可选主题名；省略时列出全部可用指南主题与摘要",
        },
        "units": "无",
        "output": "topics 列表或单主题完整指南 body",
        "example": "easycad guidance mates",
    },
    "sim": {
        "summary": "在隔离沙箱中自由运行自定义工程仿真脚本（直接调用 build123d/OCP/casadi/coal/exudyn/scipy/numpy），并可选通过 publish_dmu() / save_dmu_mesh() 将结果曲线与三维包络挂回工作台展示。",
        "usage": "easycad sim SCRIPT.py",
        "args": {
            "SCRIPT.py": "工作目录内的 Python 脚本文件名（禁止路径穿越）",
        },
        "units": "mm / deg / N / N·mm / kg（按脚本约定并在 RESULT 中标明单位与假设）",
        "output": "revision, stdout, result, dmu_published, meshes",
        "example": "easycad sim wheel_rate.py",
    },
    "dmu": {
        "summary": "执行工业级 DMU 数字样机分析：支持一键核验 (--diagnose/--verify/--infer [--probe]/--disassembly/--dynamics) 与算例级全生命周期管理 (mechanism/study/sensor/rule/run/compare/envelope/report/tool-access)，结果同步写入 DMU 工作区。",
        "usage": "easycad dmu (--diagnose | --verify [...] | --infer [--probe] | mechanism | study (list|show|create|update) [...] | sensor add [...] | rule add [...] | run --study ID [--precision fast|standard|exact] [--mode hard_stop|full_path|extrema_search] | compare --base RUN_A --target RUN_B | envelope --run ID --parts a,b [--level L3] [--offset 15] [--mount-keepout] | report --run ID | tool-access --part KEY --origin x,y,z --axis dx,dy,dz)",
        "args": {
            "--diagnose": "秒级运行解析雅可比 SVD 自由度、过约束、闭链残差与死点诊断",
            "--verify": "执行 Coal 凹网格粗筛 + Lipschitz 自适应防漏检扫掠与二分精确撞停",
            "--joint": "可选；ASSEMBLY.joints 中的 0-based 运动副序号",
            "--min-gap": "可选；目标最小动态间隙 (mm)，低于该值的零件对列入 tight_clearances",
            "--max-step": "可选；扫掠最大步长（转动副 deg / 移动副 mm），如 1 表示至少每 1° 一帧",
            "--coupled": "可选；逗号分隔的多个运动副序号，按网格检查组合姿态（如上跳×转向）",
            "--grid": "可选；组合工况每个运动副的采样数（3~41，默认 9）",
            "--find-stop": "开启二分法精确物理撞停搜索",
            "--envelope": "生成运动件全行程扫掠参考包络网格",
            "--infer": "基于纯 B-Rep 几何接触图推断外部 STEP 的候选配合关系（加 --probe 追加正反向运动链微动核验）",
            "--probe": "配合 --infer 使用：对候选运动副做正反双向运动链微动与限位边界验证（绝不因单向碰撞误判固定）",
            "--disassembly": "执行 DFA 无碰撞拆装抽离通道核验",
            "--part": "可选；仅核验指定零件的拆装通道或工具可达性目标件",
            "--dynamics": "运行 Exudyn 多体动力学计算驱动扭矩与轴承支反力",
            "--rpm": "可选；稳态转速 (RPM)",
            "--torque": "可选；外加负载扭矩 (N·mm)",
            "--gravity": "可选；重力加速度向量 mm/s²，默认 0,0,-9806.65",
            "study": "算例管理：study list | study show --study ID | study create [--name N] [--file study.json] | study update --study ID --file patch.json",
            "sensor": "动态测量传感器：sensor add --study ID --kind KIND --name NAME [--part-a A] [--part-b B] [--expr EXPR]",
            "rule": "工程规则库：rule add --study ID --kind KIND --name NAME [--code CLR-01] [--part-a A --part-b B] [--min 5.0] [--max 35.0]",
            "run": "执行不可变算例记录：run --study ID [--precision fast|standard|exact] [--mode hard_stop|full_path|extrema_search] [--incremental]",
            "compare": "跨版本/跨算例复验对比（含锁定硬点与行程防作弊审计）：compare --base RUN_1 --target RUN_2",
            "envelope": "三级安全运动包络（L3 导出标准 STEP 并可挂载为设计禁入区）：envelope --run RUN_ID --parts a,b [--level L1|L2|L3] [--offset 15] [--mount-keepout]",
            "tool-access": "扳手扇区/套筒操作空间可达性核查：tool-access --part KEY --origin x,y,z --axis dx,dy,dz [--tool wrench_sector|socket]",
        },
        "units": "角度 deg，位移/间隙 mm，体积 mm³，力 N，力矩 N·mm，功率 W",
        "output": "diagnosis / sweeps / inferred / disassembly / dynamics 结构化真值证据",
        "example": "easycad dmu --verify --joint 0 --find-stop --envelope",
    },
    "relations": {
        "summary": "查看或无损写入/确认当前版本的装配关系（ASSEMBLY：grounded/joints/constraints/couplings），尤其适用于外部导入 STEP 不改原几何直接建立可驱动运动学模型。",
        "usage": "easycad relations (show | set FILE.json)",
        "args": {
            "show": "返回当前有效版本的完整装配关系与诊断摘要",
            "set": "读取工作目录内的 JSON 文件，经严格校验后写入当前版本 dmu/assembly_override.json（不改动原始几何）并立即用于 drive/dmu",
        },
        "units": "角度 deg，位移 mm",
        "output": "revision, assembly, diagnosis",
        "example": "easycad relations set relations.json",
    },
    "bom": {
        "summary": "回读当前版本的结构化零件 BOM（按共享定义聚合数量、材质、单件与合计体积/估算质量）及全局设计参数摘要。",
        "usage": "easycad bom",
        "args": {},
        "units": "长度 mm，体积 mm³，质量 kg（按内置材质密度估算）",
        "output": "revision, total_instances, unique_definitions, items, parameters",
        "example": "easycad bom",
    },
    "memory": {
        "summary": "查阅已确认的建模经验记忆，或在遇到并解决问题后向用户发起新增记忆确认请求（未经确认不自动写入）。",
        "usage": "easycad memory (list [--limit N] | search [QUERY ...] [--query TEXT] [--limit N] | propose --title TEXT --problem TEXT --solution TEXT [--tags a,b])",
        "args": {
            "list": "列出已确认保存的建模经验记忆",
            "search": "按关键词检索相关建模经验记忆",
            "propose": "总结问题与解决经验，向用户提交待确认的记忆提案（仅在用户确认后持久化）",
            "--title": "propose 时的简短标题",
            "--problem": "propose 时遇到的问题描述",
            "--solution": "propose 时的有效解决方法",
            "--tags": "propose 时的逗号分隔标签（可选）",
        },
        "units": "无",
        "output": "list/search 返回 items；propose 返回 status='pending' 的 proposal",
        "example": "easycad memory search fillet",
    },
    "help": {
        "summary": "列出全部可用命令，或查看指定命令的参数、单位与示例。",
        "usage": "easycad help [COMMAND]",
        "args": {"COMMAND": "可选命令名"},
        "units": "无",
        "output": "命令清单或单命令完整说明",
        "example": "easycad help measure",
    },
}

HELP_TOPICS: dict[str, dict] = {
    "model": {
        "summary": "单文件 model.py 或模块化工程（skeleton.py + parts/*.py + assembly.py）编写与发布约定。",
        "details": (
            '通过 show("key", shape, "名称", "#91a3b2", material="aluminum") 发布实体，每次调用与保存脚本都会实时增量推送到工作台三维视口预览。'
            '复杂多件装配推荐拆分为模块化工程：skeleton.py（全局参数与硬点）、parts/<slug>.py（单零件局部坐标系 define_part 与 Connector 接口）、assembly.py（load_part / place / mirror / mate 自动装配），自动启用单零件 B-Rep 增量缓存与错误隔离（见 easycad help modular）。'
            '可按工程特性指定内置材质预设 material（运行 easycad help materials 查看全部 14 种预设），未显式传 color 时自动采用预设颜色。'
            '需要子装配时加 group="名称" 或 group=["上层","下层"]；参考包络面/片体传 role="reference"；弹性密封/软管/防尘套/衬套传 role="flexible"（不报硬干涉）。'
            "key 须唯一且以英文字母开头。也可赋值 result 或定义 build() 返回实体或字典。已导入 STEP 的项目目录下有 input.step 可直接复用。"
        ),
    },
    "modular": {
        "summary": "复杂装配模块化工程规范：skeleton.py + parts/<slug>.py + assembly.py + Mate Connector 自动装配与镜像复用。",
        "layout": {
            "skeleton.py": "共享参数与硬点（仅纯 Python/math/numpy），改单零件无需全量重算",
            "parts/<slug>.py": '定义 build() -> define_part(slug, shape, connectors={"mount": Connector.coaxial(shape, ...)}, material="steel", role="solid|flexible")',
            "assembly.py": '调用 load_part("slug")、place("key", part, label="名称", group=[...], mirror="YZ")、ground("key")、mate(a, conn_a, b, conn_b, kind="fastened|revolute|slider|cylindrical|ball|planar", offset=0, rotate_deg=0, flip=False, limits=[lo, hi])',
        },
        "notes": "Connector 支持直接构造 Connector(origin, z_axis, x_axis) 或从实体精确提取 Connector.coaxial(shape, near=..., axis=..., end='center|top|bottom') / Connector.planar(shape, near=..., normal=...) / Connector.spherical(shape, near=...)。place(..., mirror='YZ'|'XZ'|'XY') 自动镜像实体与全部 Connector。",
    },
    "materials": {
        "summary": "内置工程材质预设库及 show(..., material=...) 用法。",
        "presets": [
            {
                "id": p["id"],
                "name": p["name"],
                "category": p["category"],
                "color": p["color"],
                "density": p["density"],
            }
            for p in MATERIAL_PRESET_LIST
        ],
        "notes": '在 show("key", shape, "名称", material="brass") 中传入预设 ID；未传 color 时自动采用预设颜色，显式传 color 可覆盖颜色。',
    },
    "assembly": {
        "summary": "model.py 顶层 ASSEMBLY 运动副与装配约束声明格式。",
        "schema": {
            "grounded": ["固定件key"],
            "joints": [
                {
                    "kind": "rigid|revolute|slider|cylindrical|ball|planar",
                    "a": "父件key",
                    "b": "子件key",
                    "label": "名称",
                    "origin": [0, 0, 0],
                    "axis": [0, 0, 1],
                    "limits": [-45, 45],
                }
            ],
            "constraints": [
                {
                    "kind": "coaxial|coincident|parallel|perpendicular|distance",
                    "a": "实例A",
                    "b": "实例B",
                    "label": "名称",
                    "face_a": 0,
                    "face_b": 0,
                    "value": 0,
                }
            ],
        },
        "notes": "轴和中心用原始装配世界坐标（mm），单自由度限位相对零位（度或 mm），未知时省略；无依据不得虚构约束。",
    },
    "checks": {
        "summary": "model.py 顶层 CHECKS 自动实测要求声明格式。",
        "schema": [
            {"keys": ["实例A", "实例B"], "mm": 3.0},
            {"keys": ["实例"], "axis": "X|Y|Z", "mm": 120.0, "tolerance": 0.1},
            {"kind": "bore", "keys": ["实例"], "mm": 16.0, "tolerance": 0.05, "near": [0, 0, 0]},
            {
                "kind": "axis_distance",
                "keys": ["实例A", "实例B"],
                "mm": 70.0,
                "tolerance": 0.05,
                "near_a": [-35, 0, 0],
                "near_b": [35, 0, 0],
            },
            {"kind": "frozen", "keys": ["受保护实例"]},
        ],
        "notes": "仅记录用户明确给出的最小间隙、XYZ 外形、孔径、轴心距或冻结保护要求，未指定公差时省略 tolerance。",
    },
}

_SAFE_PNG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,60}\.png$")
_REQ_FILE = re.compile(r"^req-([0-9a-f]{16,32})\.json$")
_TARGET_REF = re.compile(r"^([A-Za-z][A-Za-z0-9_-]{0,79})(?::(face|edge|vertex|solid):([0-9]{1,6}))?$")

_CLI_TEMPLATE = '''"""Task-local EasyCAD verification CLI. Pure stdlib; communicates via workspace RPC files."""

import json
import os
import sys
import time
from pathlib import Path
from uuid import uuid4

SPECS = __SPECS_JSON__
TOPICS = __TOPICS_JSON__


def show_help(name=None):
    if name:
        if name in SPECS:
            print(json.dumps({"ok": True, "command": name, **SPECS[name]}, ensure_ascii=False, indent=2))
            return 0
        if name in TOPICS:
            print(json.dumps({"ok": True, "topic": name, **TOPICS[name]}, ensure_ascii=False, indent=2))
            return 0
        print(
            json.dumps(
                {"ok": False, "error": f"未知命令或主题: {name}", "commands": list(SPECS), "topics": list(TOPICS)},
                ensure_ascii=False,
            )
        )
        return 1
    summary = {k: {"summary": v["summary"], "usage": v["usage"]} for k, v in SPECS.items()}
    topics = {k: v["summary"] for k, v in TOPICS.items()}
    print(
        json.dumps(
            {
                "ok": True,
                "commands": summary,
                "topics": topics,
                "tip": "运行 easycad help <command|topic> 查看详细参数、单位或格式",
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def parse_args(argv):
    if not argv or argv[0] in ("-h", "--help", "help"):
        return ("help", {"command": argv[1] if len(argv) > 1 and argv[0] == "help" else None})
    cmd = argv[0]
    rest = argv[1:]
    if cmd not in SPECS:
        raise ValueError(f"未知命令: {cmd}，可运行 easycad help 查看可用命令")
    if any(a in ("-h", "--help") for a in rest):
        return ("help", {"command": cmd})
    params = {}
    i = 0
    positionals = []
    while i < len(rest):
        tok = rest[i]
        if tok in (
            "--force",
            "--fast",
            "--step",
            "--verbose",
            "--overlaps",
            "--ghost-others",
            "--sweep",
            "--graceful",
            "--diagnose",
            "--verify",
            "--find-stop",
            "--envelope",
            "--infer",
            "--probe",
            "--incremental",
            "--mount-keepout",
            "--disassembly",
            "--dynamics",
        ):
            params[tok[2:]] = True
            i += 1
        elif tok.startswith("--") and "=" in tok:
            key, val = tok[2:].split("=", 1)
            params[key] = val
            i += 1
        elif tok.startswith("--"):
            key = tok[2:]
            if i + 1 >= len(rest):
                raise ValueError(f"参数 {tok} 缺少取值")
            params[key] = rest[i + 1]
            i += 2
        else:
            positionals.append(tok)
            i += 1
    if positionals:
        params["targets"] = positionals
    return (cmd, params)


def rpc_call(rpc_dir, cmd, params):
    req_id = uuid4().hex
    req_tmp = rpc_dir / f"req-{req_id}.json.tmp"
    req_path = rpc_dir / f"req-{req_id}.json"
    res_path = rpc_dir / f"res-{req_id}.json"
    payload = json.dumps({"id": req_id, "cmd": cmd, "params": params}, ensure_ascii=False)
    req_tmp.write_text(payload, encoding="utf-8")
    os.replace(req_tmp, req_path)
    deadline = time.monotonic() + 620.0
    while time.monotonic() < deadline:
        if res_path.is_file():
            try:
                data = json.loads(res_path.read_bytes())
            except Exception:
                time.sleep(0.03)
                continue
            try:
                res_path.unlink()
            except OSError:
                pass
            return data
        time.sleep(0.03)
    try:
        req_path.unlink()
    except OSError:
        pass
    return {"ok": False, "error": "等待 EasyCAD 核验服务响应超时"}


def main():
    try:
        cmd, params = parse_args(sys.argv[1:])
    except ValueError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1
    if cmd == "help":
        return show_help(params.get("command"))
    rpc_dir = Path(__file__).resolve().parent.parent / "rpc"
    if not rpc_dir.is_dir():
        print(json.dumps({"ok": False, "error": "RPC 目录不可用"}, ensure_ascii=False))
        return 1
    res = rpc_call(rpc_dir, cmd, params)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
'''


def install_cli(work: Path) -> Path:
    """Install the self-contained easycad CLI and RPC folder inside the disposable task workdir."""
    base = work / ".easycad"
    bin_dir = base / "bin"
    rpc_dir = base / "rpc"
    bin_dir.mkdir(parents=True, exist_ok=True)
    rpc_dir.mkdir(parents=True, exist_ok=True)

    cli_py = bin_dir / "cli.py"
    code = _CLI_TEMPLATE.replace("__SPECS_JSON__", json.dumps(TOOL_SPECS, ensure_ascii=False)).replace(
        "__TOPICS_JSON__", json.dumps(HELP_TOPICS, ensure_ascii=False)
    )
    cli_py.write_text(code, encoding="utf-8")

    wrapper = bin_dir / "easycad"
    py = sys.executable.replace("'", "'\"'\"'")
    wrapper.write_text(
        f'#!/bin/sh\nexec \'{py}\' -IB "$(dirname "$0")/cli.py" "$@"\n',
        encoding="utf-8",
    )
    wrapper.chmod(wrapper.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return bin_dir


def _part_summary(part: dict) -> dict:
    lo = part.get("lo") or [0, 0, 0]
    hi = part.get("hi") or [0, 0, 0]
    row = {
        "key": part["key"],
        "label": part.get("label", part["key"]),
        "role": part.get("role", "solid"),
        "bounds_mm": [lo, hi],
        "size_mm": [round(hi[i] - lo[i], 5) for i in range(3)],
        "volume_mm3": round(part["volume"], 5) if "volume" in part else None,
        "diameters_mm": part.get("diameters", []),
        "solids": part.get("solids"),
    }
    if part.get("part_def"):
        row["part_def"] = part["part_def"]
    if part.get("mirror"):
        row["mirror"] = part["mirror"]
    if part.get("connectors"):
        row["connectors"] = part["connectors"]
    return row


def _parse_ref(token: str) -> tuple[str, str, int]:
    match = _TARGET_REF.fullmatch(token.strip())
    if not match:
        raise ValueError(f"无效几何引用: {token}（应为 key 或 key:face|edge|vertex|solid:N）")
    key, kind, idx = match.groups()
    return (key, kind or "part", int(idx) if idx is not None else 0)


def _parse_clearance_pairs(spec: str | list | None, valid_keys: set[str]) -> list[tuple[str, str]]:
    if not spec:
        return []
    pairs: list[tuple[str, str]] = []
    if isinstance(spec, str):
        tokens = [t.strip() for t in spec.split(",") if t.strip()]
        if tokens and all(":" not in t for t in tokens):
            if len(tokens) != 2:
                raise ValueError("--clearance 格式应为 partA:partB 或 partA:partB,partC:partD")
            raw_pairs = [(tokens[0], tokens[1])]
        else:
            raw_pairs = []
            for tok in tokens:
                parts = [p.strip() for p in tok.split(":")]
                if len(parts) != 2 or not parts[0] or not parts[1]:
                    raise ValueError(f"无效 --clearance 零件对: {tok}（应为 partA:partB）")
                raw_pairs.append((parts[0], parts[1]))
    elif isinstance(spec, list):
        raw_pairs = []
        for item in spec:
            if not isinstance(item, (list, tuple)) or len(item) != 2:
                raise ValueError("clearance 列表每项必须是 [partA, partB]")
            raw_pairs.append((str(item[0]).strip(), str(item[1]).strip()))
    else:
        raise ValueError("无效 --clearance 参数")

    seen: set[tuple[str, str]] = set()
    for a, b in raw_pairs:
        for k in (a, b):
            if k not in valid_keys:
                raise ValueError(f"找不到实体零件 {k}；可用零件: {', '.join(sorted(valid_keys))}")
        if a == b:
            raise ValueError(f"间隙测量不能选择同一零件: {a}")
        if (a, b) not in seen:
            seen.add((a, b))
            pairs.append((a, b))
    return pairs


def _geometry_dir(root: Path, ident: str) -> Path:
    folder = root / ident
    picking = folder / "picking-v2"
    if picking.is_dir():
        return picking
    return folder / "geometry"


class ToolSession:
    """Host-side synchronous handler for task-local verification RPC calls."""

    def __init__(
        self,
        *,
        root: Path,
        work: Path,
        context: dict,
        initial_source: str,
        original: Path | None,
        stop: Event,
        progress,
        initial_revision: str | None = None,
        finish_pending: bool = False,
    ) -> None:
        self.root = root
        self.work = work
        self.rpc_dir = work / ".easycad" / "rpc"
        self.model_path = work / "model.py"
        self.context = context
        self.initial_source = initial_source
        self.original = original
        self.stop = stop
        self.progress = progress

        self.base_revision: str | None = context.get("revision") or None
        self.revision: str | None = initial_revision
        self.cache_dir: Path = root / ".part_cache"
        init_sig = project_fingerprint(work)
        self.last_built_source: str = init_sig or initial_source
        self.finish_pending: bool = finish_pending
        self.build_error: str = ""

        self._last_report: dict | None = None
        self._last_check_rev: str | None = None
        self._last_check: dict | None = None
        self._last_contacts_rev: str | None = None
        self._last_contacts: dict | None = None
        self._step_seq = 0
        self._live_lock = Lock()
        self._live_thread: Thread | None = None
        self._live_cancel: Event | None = None
        self._live_code: str = ""
        self._live_attempted_source: str = self.last_built_source
        self._live_ready_code: str = ""
        self._live_ready_rev: str | None = None
        self._live_ready_report: dict | None = None
        self._observed_mtime_ns: tuple[tuple[str, int], ...] = project_mtime_signature(work)
        self._observed_since: float = 0.0
        self._scratch = tempfile.TemporaryDirectory(prefix="easycad-check-")

    def _next_step_id(self, prefix: str) -> str:
        self._step_seq += 1
        return f"{prefix}-{self._step_seq}"

    def _cancel_live_preview(self, *, join_same_code: str | None = None) -> None:
        thread = None
        cancel = None
        with self._live_lock:
            if self._live_thread is not None and self._live_thread.is_alive():
                thread = self._live_thread
                if join_same_code is None or self._live_code != join_same_code:
                    cancel = self._live_cancel
        if cancel is not None:
            cancel.set()
        if thread is not None:
            thread.join(timeout=600.0 if cancel is None else 5.0)

    def close(self) -> None:
        self._cancel_live_preview()
        self._scratch.cleanup()

    def tick_live_preview(self) -> None:
        """Debounced watcher on model.py or modular project files: silently streams 3D previews on save."""
        if self.stop.is_set():
            return
        sig_mtime = project_mtime_signature(self.work)
        if not sig_mtime:
            return
        now = time.monotonic()
        if sig_mtime != self._observed_mtime_ns:
            self._observed_mtime_ns = sig_mtime
            self._observed_since = now
            with self._live_lock:
                if self._live_thread is not None and self._live_thread.is_alive() and self._live_cancel:
                    self._live_cancel.set()
            return
        if self._observed_since <= 0.0 or (now - self._observed_since) < 0.32:
            return
        with self._live_lock:
            if self._live_thread is not None and self._live_thread.is_alive():
                return
        self._observed_since = 0.0
        try:
            source_sig, code, project_files = self._read_workspace_sources()
        except Exception:
            return
        if not source_sig or source_sig == self.last_built_source or source_sig == self._live_attempted_source:
            return
        self._live_attempted_source = source_sig
        try:
            if project_files:
                for rel, content in project_files.items():
                    compile(content, rel, "exec")
            else:
                compile(code, "model.py", "exec")
        except SyntaxError:
            return

        cancel = Event()
        step_id = self._next_step_id("live")
        ident = uuid4().hex

        def _worker() -> None:
            def publish(report, ident=ident):
                if cancel.is_set() or self.stop.is_set():
                    return
                plist = report.get("parts") or []
                labels = [p.get("label") or p["key"] for p in plist]
                keys = [p["key"] for p in plist]
                done_flag = bool(report.get("complete"))
                self.progress(
                    status=f"实时建模 · 已生成 {len(plist)} 件" if not done_flag else f"实时预览已就绪 ({len(plist)} 件)",
                    preview={"id": ident, "report": report},
                    step={
                        "id": step_id,
                        "kind": "preview",
                        "title": "实时生成三维几何",
                        "detail": (
                            f"{len(plist)} 件：" + "、".join(labels[-3:])
                            if labels
                            else "正在计算 B-Rep 实体"
                        ),
                        "parts": keys[-4:],
                        "state": "done" if done_flag else "running",
                    },
                )

            try:
                self.progress(
                    step={
                        "id": step_id,
                        "kind": "preview",
                        "title": "实时生成三维几何",
                        "detail": "检测到脚本保存，正在增量试算",
                        "state": "running",
                    }
                )
                report = SandboxRunner().run(
                    code,
                    self.root / ident,
                    cancel,
                    publish,
                    original=self.original,
                    structure=self.context.get("tree"),
                    design=True,
                    project_files=project_files,
                    cache_dir=self.cache_dir,
                    skip_step=True,
                )
                if cancel.is_set() or self.stop.is_set():
                    return
                exchange = report.get("exchange") or {}
                if not exchange.get("valid") or exchange.get("expected") != exchange.get("read"):
                    return
                baseline = self.context.get("input_revision")
                if baseline:
                    write_json(self.root / ident / "inputs.json", {"input_revision": baseline})
                with self._live_lock:
                    self._live_ready_code = source_sig
                    self._live_ready_rev = ident
                    self._live_ready_report = report
                    self.revision = ident
                    self._last_report = report
            except Exception:
                # Silent draft failure: never flash errors or disturb prior valid preview while AI is mid-edit.
                return

        with self._live_lock:
            self._live_cancel = cancel
            self._live_code = source_sig
            self._live_thread = Thread(target=_worker, daemon=True)
            self._live_thread.start()

    def _read_model_source(self) -> str:
        if self.model_path.is_symlink():
            raise ValueError("设计文件必须为普通文件")
        if not self.model_path.is_file():
            return ""
        if self.model_path.stat().st_size > 2_000_000:
            raise ValueError("模型源码过大")
        return self.model_path.read_text(encoding="utf-8")

    def _read_workspace_sources(self) -> tuple[str, str, dict[str, str] | None]:
        """Return (fingerprint, entry_code, project_files_or_None)."""
        if is_modular_workspace(self.work):
            files = collect_project_files(self.work)
            entry_code = files.get("assembly.py") or files.get("model.py") or ""
            if not entry_code.strip():
                return ("", "", files)
            return (project_fingerprint(self.work), entry_code, files)
        code = self._read_model_source()
        if not code.strip():
            return ("", "", None)
        return (project_fingerprint(self.work), code, None)

    def needs_final_step_export(self) -> bool:
        """True if the current latest revision skipped full STEP export/readback (`--fast` or live preview)."""
        if not self.revision:
            return False
        try:
            rep = self._load_report(self.revision)
        except Exception:
            return False
        return bool((rep.get("exchange") or {}).get("deferred"))

    def has_unbuilt_changes(self) -> bool:
        sig, _, _ = self._read_workspace_sources()
        if not sig:
            return False
        if self.finish_pending:
            return True
        if self._live_ready_rev and sig == self._live_ready_code:
            return False
        return sig != self.last_built_source

    def _load_report(self, ident: str) -> dict:
        if ident == self.revision and self._last_report is not None:
            rep = self._last_report
        else:
            path = self.root / ident / "geometry" / "report.json"
            if not path.is_file():
                raise ValueError(f"找不到版本 {ident} 的几何报告")
            rep = json.loads(path.read_bytes())
        ov_path = self.root / ident / "dmu" / "assembly_override.json"
        if ov_path.is_file() and not ov_path.is_symlink():
            try:
                override = json.loads(ov_path.read_bytes())
                if isinstance(override, dict):
                    rep = dict(rep)
                    rep["assembly"] = override
                    rep["assembly_overridden"] = True
            except Exception:
                pass
        return rep

    def _active_revision(self, *, auto_build: bool = True) -> tuple[str, dict]:
        if auto_build and self.has_unbuilt_changes():
            self.build(force=False, fast=True)
        ident = self.revision or self.base_revision
        if not ident:
            raise ValueError("当前尚无已构建几何，请先编写 model.py 或 assembly.py 并运行 easycad build")
        return ident, self._load_report(ident)

    def build(self, *, force: bool = False, fast: bool = False, verbose: bool = False) -> dict:
        source_sig, code, project_files = self._read_workspace_sources()
        if not source_sig:
            raise ValueError("model.py 或 assembly.py 为空，无法构建几何")
        if not force:
            self._cancel_live_preview(join_same_code=source_sig)
        else:
            self._cancel_live_preview()
        if not force and self.revision and not self.finish_pending and source_sig == self.last_built_source:
            report = self._load_report(self.revision)
            if fast or not (report.get("exchange") or {}).get("deferred"):
                return self._build_response(self.revision, report, reused=True, verbose=verbose)
        with self._live_lock:
            if not force and not self.finish_pending and self._live_ready_rev and source_sig == self._live_ready_code:
                live_rep = self._live_ready_report or self._load_report(self._live_ready_rev)
                if fast or not (live_rep.get("exchange") or {}).get("deferred"):
                    ident = self._live_ready_rev
                    report = live_rep
                    self._live_ready_code = ""
                    self.finish_pending = False
                    self.last_built_source = source_sig
                    self.revision = ident
                    self.build_error = ""
                    self._last_report = report
                    self._last_check_rev = None
                    self._last_check = None
                    self._last_contacts_rev = None
                    self._last_contacts = None
                    ex = report.get("exchange") or {}
                    self.progress(
                        status="已完成几何构建",
                        preview={"id": ident, "report": report},
                        step={
                            "id": self._next_step_id("build"),
                            "kind": "build",
                            "title": "确认 B-Rep 实体预览" if ex.get("deferred") else "确认 B-Rep 实体与 STEP 回读",
                            "detail": f"{len(report.get('parts') or [])} 件 · "
                            + ("快速预览就绪" if ex.get("deferred") else f"STEP {ex.get('read', 0)}/{ex.get('expected', 0)} 一致"),
                            "parts": [p["key"] for p in (report.get("parts") or [])[-4:]],
                            "state": "done",
                            "duration_ms": 1,
                        },
                    )
                    return self._build_response(ident, report, reused=False, verbose=verbose)

        self.finish_pending = False
        self.last_built_source = source_sig
        self.revision = None
        self.build_error = ""
        self._last_report = None
        self._last_check_rev = None
        self._last_check = None
        self._last_contacts_rev = None
        self._last_contacts = None

        ident = uuid4().hex
        step_id = self._next_step_id("build")
        think_build_id = f"think-{step_id}"
        self.progress(
            status="正在生成几何",
            thinking_entry={
                "id": think_build_id,
                "title": "生成三维实体预览",
                "text": "正在计算 B-Rep 实体…",
                "active": True,
                "group_key": "build",
            },
            step={
                "id": step_id,
                "kind": "build",
                "title": "构建精确 B-Rep 实体",
                "detail": "启动沙箱几何内核",
                "state": "running",
            },
        )

        def publish(report, ident=ident):
            plist = report.get("parts") or []
            labels = [p.get("label") or p["key"] for p in plist]
            ex = report.get("exchange") or {}
            cs = report.get("cache_stats") or {}
            done_flag = bool(report.get("complete"))
            cache_note = (
                f" · 缓存命中 {cs.get('hits', 0)}/{cs.get('hits', 0) + cs.get('misses', 0)}"
                if (done_flag and (cs.get("hits") or cs.get("misses")))
                else ""
            )
            detail_text = (
                f"{len(plist)} 件 · STEP {ex.get('read', len(plist))}/{ex.get('expected', len(plist))}{cache_note}"
                if done_flag
                else (f"已上屏 {len(plist)} 件：" + "、".join(labels[-3:]) if labels else "正在计算")
            )
            self.progress(
                status=f"已生成 {len(plist)} 件" if not done_flag else "已完成几何计算",
                preview={"id": ident, "report": report},
                thinking_entry={
                    "id": think_build_id,
                    "title": "生成三维实体预览",
                    "text": detail_text,
                    "active": not done_flag,
                    "group_key": "build",
                },
                step={
                    "id": step_id,
                    "kind": "build",
                    "title": "构建精确 B-Rep 实体",
                    "detail": detail_text,
                    "parts": [p["key"] for p in plist[-4:]],
                    "state": "done" if done_flag else "running",
                },
            )

        try:
            report = SandboxRunner().run(
                code,
                self.root / ident,
                self.stop,
                publish,
                original=self.original,
                structure=self.context.get("tree"),
                design=True,
                project_files=project_files,
                cache_dir=self.cache_dir,
                skip_step=fast,
            )
            exchange = report["exchange"]
            if not exchange["valid"] or exchange["expected"] != exchange["read"]:
                raise ValueError("STEP 回读与生成的实体不一致")
            self.revision = ident
            self._last_report = report
            baseline = self.context.get("input_revision")
            if baseline:
                write_json(self.root / ident / "inputs.json", {"input_revision": baseline})
            return self._build_response(ident, report, reused=False, verbose=verbose)
        except Exception as exc:
            self.build_error = str(exc)[-1200:]
            err_line = next((ln.strip() for ln in reversed(self.build_error.splitlines()) if ln.strip()), "构建失败")
            self.progress(
                status="几何计算出错，等待 AI 修正",
                thinking_entry={
                    "id": think_build_id,
                    "title": "生成三维实体预览",
                    "text": f"构建异常，准备自愈：{err_line[:60]}",
                    "active": False,
                    "group_key": "build",
                },
                step={
                    "id": step_id,
                    "kind": "build",
                    "title": "几何构建异常 · 等待自愈",
                    "detail": err_line[:52],
                    "state": "error",
                },
            )
            raise

    def _build_response(self, ident: str, report: dict, *, reused: bool, verbose: bool = False) -> dict:
        raw_parts = report.get("parts") or []
        total_parts = len(raw_parts)
        if total_parts > 60 and not verbose:
            def_counts: dict[str, dict] = {}
            all_lo = [float("inf"), float("inf"), float("inf")]
            all_hi = [float("-inf"), float("-inf"), float("-inf")]
            for p in raw_parts:
                lo = p.get("lo") or [0, 0, 0]
                hi = p.get("hi") or [0, 0, 0]
                for ax in range(3):
                    if lo[ax] < all_lo[ax]:
                        all_lo[ax] = lo[ax]
                    if hi[ax] > all_hi[ax]:
                        all_hi[ax] = hi[ax]
                dkey = p.get("part_def") or p["key"]
                rec = def_counts.get(dkey)
                if rec is None:
                    def_counts[dkey] = {
                        "part_def": dkey,
                        "count": 1,
                        "sample_key": p["key"],
                        "sample_label": p.get("label", p["key"]),
                        "role": p.get("role", "solid"),
                        "volume_mm3": round(float(p.get("volume") or 0.0), 4),
                    }
                else:
                    rec["count"] += 1
            compact_parts = [_part_summary(p) for p in raw_parts[:20]]
            for row in compact_parts:
                row.pop("connectors", None)
            asm = report.get("assembly")
            compact_asm = (
                {
                    "grounded": asm.get("grounded") or [],
                    "joint_count": len(asm.get("joints") or []),
                    "constraint_count": len(asm.get("constraints") or []),
                    "coupling_count": len(asm.get("couplings") or []),
                    "diagnosis": asm.get("diagnosis"),
                    "issues": asm.get("issues") or [],
                    "unlinked_count": len(asm.get("unlinked") or []),
                }
                if isinstance(asm, dict)
                else asm
            )
            out = {
                "revision": ident,
                "reused": reused,
                "units": {"length": "mm", "volume": "mm3"},
                "part_count": total_parts,
                "assembly_bounds_mm": [
                    [round(x, 4) for x in all_lo],
                    [round(x, 4) for x in all_hi],
                ],
                "part_definitions": list(def_counts.values()),
                "parts": compact_parts,
                "parts_truncated": total_parts - len(compact_parts),
                "parts_note": "大装配已自动精简输出前 20 件与定义汇总；单件完整拓扑/连接器请运行 easycad inspect --part KEY 或 easycad build --verbose",
                "exchange": report.get("exchange"),
                "assembly": compact_asm,
                "requirements_declared": len(report.get("requirements") or []),
            }
        else:
            out = {
                "revision": ident,
                "reused": reused,
                "units": {"length": "mm", "volume": "mm3"},
                "part_count": total_parts,
                "parts": [_part_summary(p) for p in raw_parts],
                "exchange": report.get("exchange"),
                "assembly": report.get("assembly"),
                "requirements_declared": len(report.get("requirements") or []),
            }
        if report.get("cache_stats"):
            out["cache_stats"] = report["cache_stats"]
        if report.get("mate_specs") and (total_parts <= 60 or verbose):
            out["mate_specs"] = report["mate_specs"]
        return out

    def check(self, *, force: bool = False, min_gap: float = 0.0) -> dict:
        ident, report = self._active_revision(auto_build=True)
        if not force and not min_gap and self._last_check_rev == ident and self._last_check is not None:
            return dict(self._last_check, reused=True)

        parts = [p for p in report.get("parts") or [] if p.get("role", "solid") in ("solid", "flexible")]
        if not parts:
            raise ValueError("当前版本没有可检查的实体")
        geo = _geometry_dir(self.root, ident)
        files = {p["key"]: geo / f"p-{p['key']}.brep" for p in parts}
        flex_override = {str(k) for k in (self.context.get("flexible_parts") or []) if isinstance(k, str)}
        part_roles = {
            p["key"]: ("flexible" if p["key"] in flex_override else p.get("role", "solid"))
            for p in parts
        }
        allow_interference = [
            [p["key"], other]
            for p in parts
            for other in (p.get("allow_interference_with") or [])
        ]
        for ex in self.context.get("exempt_overlaps") or []:
            if isinstance(ex, dict) and ex.get("a") and ex.get("b"):
                allow_interference.append([str(ex["a"]), str(ex["b"])])
        base_report = None
        if self.base_revision:
            try:
                base_report = self._load_report(self.base_revision)
            except Exception:
                base_report = None
        rows, unread, baseline_fps = prepare_targets(
            report,
            locked=self.context.get("locked") or [],
            baseline_report=base_report,
            baseline_dir=(self.root / self.base_revision) if self.base_revision else None,
            locked_fingerprints=self.context.get("locked_fingerprints") or None,
        )
        rows = evaluate_hardpoints(rows, base_report, report)
        interface_drifts = compute_interface_drifts(base_report, report) if base_report else []
        issue = self.context.get("issue")
        focus = [issue["a"], issue["b"]] if issue else None
        spec = {
            "targets": rows,
            "focus": focus,
            "min_gap_mm": float(min_gap or 0.0),
            "interface_drifts": interface_drifts,
            "baseline_fingerprints": baseline_fps,
            "part_roles": part_roles,
            "allow_interference": allow_interference,
            "assembly": report.get("assembly"),
            "mate_specs": report.get("mate_specs"),
        }

        step_id = self._next_step_id("check")
        think_chk_id = f"think-{step_id}"
        self.progress(
            status="正在执行静态干涉与要求核验",
            thinking_entry={
                "id": think_chk_id,
                "title": "静态四层空间核验",
                "text": f"正在核验 {len(parts)} 件 · {len(rows)} 项指标…",
                "active": True,
                "group_key": "check",
            },
            step={
                "id": step_id,
                "kind": "check",
                "title": "静态干涉与尺寸核验",
                "detail": f"准备核验 {len(parts)} 件 · {len(rows)} 项指标",
                "state": "running",
            },
        )
        out = Path(self._scratch.name) / f"scan-{uuid4().hex[:10]}"

        def publish_check(prog: dict):
            if prog.get("phase") != "check":
                return
            done_p = prog.get("done", 0)
            total_p = prog.get("total", 0)
            ov_p = prog.get("overlaps", 0)
            detail = f"已核验 {done_p}/{total_p} 对 · {ov_p} 对重叠"
            self.progress(
                status=f"静态干涉核验 ({done_p}/{total_p} 对)",
                step={
                    "id": step_id,
                    "kind": "check",
                    "title": "静态干涉与尺寸核验",
                    "detail": detail,
                    "state": "running",
                },
            )

        raw = SandboxRunner().run("", out, self.stop, publish_check, inspection=(files, spec))
        status = "partial" if raw["unknown"] or raw["invalid"] else "done"

        overlaps = []
        overlap_meshes: list[Path] = []
        for pair in raw.get("pairs", []):
            if pair.get("state") == "overlap":
                entry = {
                    "a": pair["a"],
                    "b": pair["b"],
                    "overlap_mm3": round(pair["overlap"], 6),
                    "bounds_mm": pair.get("bounds"),
                }
                if pair.get("penetration_mm") is not None:
                    entry["penetration_mm"] = pair["penetration_mm"]
                if pair.get("separation_mm") is not None:
                    entry["separation_mm"] = pair["separation_mm"]
                overlaps.append(entry)
                if pair.get("mesh"):
                    mesh_file = out / "geometry" / pair["mesh"]
                    if mesh_file.is_file():
                        overlap_meshes.append(mesh_file)

        expected_overlaps = [
            {
                "a": p["a"],
                "b": p["b"],
                "overlap_mm3": round(p["overlap"], 6),
                "reason": p.get("reason", "flexible"),
            }
            for p in raw.get("expected_overlaps", [])
        ]
        floating_parts = raw.get("floating_parts", [])
        mate_closure = raw.get("mate_closure", [])

        recheck = raw.get("recheck")
        if recheck and issue:
            recheck = {k: v for k, v in recheck.items() if k != "mesh"}
            recheck["previous_overlap_mm3"] = issue.get("overlap")

        result = {
            "revision": ident,
            "reused": False,
            "status": status,
            "units": {"overlap": "mm3", "distance": "mm", "length": "mm"},
            "total": raw["total"],
            "excluded": raw["excluded"],
            "tested": raw["tested"],
            "unknown": raw["unknown"],
            "invalid": raw["invalid"],
            "unread_requirements": unread,
            "overlap_count": len(overlaps),
            "overlaps": overlaps,
            "expected_overlaps": expected_overlaps,
            "floating_parts": floating_parts,
            "mate_closure": mate_closure,
            "targets": raw.get("targets", []),
            "tight_clearances": raw.get("tight_clearances") or [],
            "interface_drifts": raw.get("interface_drifts") or [],
            "recheck": recheck,
            "part_diff": summarize_revision_diff(base_report, report) if base_report else None,
        }
        self._last_check_rev = ident
        self._last_check = result
        self._last_overlap_meshes = overlap_meshes
        targets_out = result["targets"]
        met_cnt = sum(1 for t in targets_out if t.get("met") is True)
        unclosed_cnt = sum(1 for m in mate_closure if not m.get("closed"))
        has_warn = (
            bool(overlaps)
            or bool(floating_parts)
            or unclosed_cnt > 0
            or (bool(targets_out) and met_cnt < len(targets_out))
        )
        check_detail = f"{len(overlaps)} 对重叠"
        if floating_parts:
            check_detail += f" · {len(floating_parts)} 悬空"
        if unclosed_cnt:
            check_detail += f" · {unclosed_cnt} 配合未闭合"
        if targets_out:
            check_detail += f" · {met_cnt}/{len(targets_out)} 项达标"
        if result["tight_clearances"]:
            check_detail += f" · {len(result['tight_clearances'])} 处间隙不足"
            has_warn = True
        if interface_drifts:
            check_detail += f" · {len(interface_drifts)} 处接口偏移"
            has_warn = True
        self.progress(
            status="已完成轮中核验",
            thinking_entry={
                "id": think_chk_id,
                "title": "静态四层空间核验",
                "text": check_detail,
                "active": False,
                "group_key": "check",
            },
            step={
                "id": step_id,
                "kind": "check",
                "title": "静态干涉与尺寸核验",
                "detail": check_detail,
                "state": "warn" if has_warn else "done",
            },
        )
        return result

    def contacts(self, *, part: str | None = None) -> dict:
        """Scan geometric contacts and report part-level edit impact (neighbors, mates, shared part_def)."""
        ident, report = self._active_revision(auto_build=True)
        parts_list = list(report.get("parts") or [])
        parts_map = {p["key"]: p for p in parts_list}
        if part and part not in parts_map:
            raise ValueError(f"找不到零件 {part}；可用零件: {', '.join(parts_map)}")

        if self._last_contacts_rev != ident or self._last_contacts is None:
            solid_parts = [p for p in parts_list if p.get("role", "solid") in ("solid", "flexible")]
            geo = _geometry_dir(self.root, ident)
            files = {p["key"]: geo / f"p-{p['key']}.brep" for p in solid_parts}
            if files:
                out = Path(self._scratch.name) / f"contacts-{uuid4().hex[:10]}"
                inferred = SandboxRunner().run(
                    "",
                    out,
                    self.stop,
                    inspection=(files, {"targets": [], "dmu": {"mode": "infer"}}),
                )
            else:
                inferred = {"grounded": [], "joints": [], "constraints": [], "summary": {"parts": 0, "contacts": 0}}
            self._last_contacts_rev = ident
            self._last_contacts = inferred
        else:
            inferred = self._last_contacts

        inferred_joints = list(inferred.get("joints") or [])
        assembly = report.get("assembly") or {}
        declared_joints = list(assembly.get("joints") or [])
        declared_constraints = list(assembly.get("constraints") or [])
        mate_specs = list(report.get("mate_specs") or [])

        # Group shared part_def definitions across instances
        def_groups: dict[str, list[str]] = {}
        for p in parts_list:
            pdef = p.get("part_def")
            if pdef:
                def_groups.setdefault(str(pdef), []).append(p["key"])

        if not part:
            self.progress(
                step={
                    "id": self._next_step_id("contacts"),
                    "kind": "inspect",
                    "title": "扫描装配几何接触图",
                    "detail": f"{len(parts_list)} 件 · 识别 {len(inferred_joints)} 处几何接触",
                    "state": "done",
                }
            )
            return {
                "revision": ident,
                "grounded": inferred.get("grounded") or [],
                "inferred_joints": inferred_joints,
                "summary": inferred.get("summary") or {},
                "shared_definitions": {k: v for k, v in def_groups.items() if len(v) > 1},
            }

        meta = parts_map[part]
        pdef = meta.get("part_def")
        siblings = [k for k in def_groups.get(str(pdef), []) if k != part] if pdef else []
        geo_contacts = []
        for j in inferred_joints:
            if j.get("a") == part or j.get("b") == part:
                other = j["b"] if j["a"] == part else j["a"]
                geo_contacts.append(
                    {
                        "neighbor": other,
                        "kind": j.get("kind"),
                        "label": j.get("label"),
                        "confidence": j.get("confidence"),
                        "source": j.get("source", "inferred"),
                        "fit_type": j.get("fit_type", "contact"),
                        "origin": j.get("origin"),
                        "axis": j.get("axis"),
                        "evidence": j.get("evidence") or [],
                    }
                )
        rel_joints = [
            {"index": i, **j}
            for i, j in enumerate(declared_joints)
            if j.get("a") == part or j.get("b") == part
        ]
        rel_constraints = [
            c for c in declared_constraints if c.get("a") == part or c.get("b") == part
        ]
        rel_mates = [m for m in mate_specs if m.get("a") == part or m.get("b") == part]
        direct_neighbors = sorted(
            {
                *(c["neighbor"] for c in geo_contacts),
                *(j["b"] if j["a"] == part else j["a"] for j in rel_joints),
                *(c["b"] if c["a"] == part else c["a"] for c in rel_constraints),
            }
        )
        self.progress(
            step={
                "id": self._next_step_id("contacts"),
                "kind": "inspect",
                "title": f"分析零件装配影响 ({meta.get('label') or part})",
                "detail": f"{len(direct_neighbors)} 邻件 · {len(rel_joints)} 运动副 · {len(siblings)} 共享实例",
                "parts": [part, *direct_neighbors[:3]],
                "state": "done",
            }
        )
        return {
            "revision": ident,
            "part": _part_summary(meta),
            "shared_part_def_siblings": siblings,
            "declared_joints": rel_joints,
            "declared_constraints": rel_constraints,
            "mate_specs": rel_mates,
            "geometric_contacts": geo_contacts,
            "direct_neighbors": direct_neighbors,
        }

    def inspect(self, *, part: str | None = None, kind: str = "summary", limit: int = 40) -> dict:
        ident, report = self._active_revision(auto_build=True)
        if kind not in ("summary", "faces", "edges", "solids"):
            raise ValueError("kind 仅支持 summary | faces | edges | solids")
        limit = max(1, min(int(limit), 2000))
        parts = {p["key"]: p for p in report.get("parts", [])}
        geo = _geometry_dir(self.root, ident)

        if not part:
            rows = []
            for key, meta in parts.items():
                row = _part_summary(meta)
                mesh_file = geo / f"p-{key}.json"
                if mesh_file.is_file():
                    doc = json.loads(mesh_file.read_bytes())
                    row.update(
                        faces_count=len(doc.get("faces", [])),
                        edges_count=len(doc.get("edges", [])),
                        vertices_count=len(doc.get("nodes", [])),
                    )
                rows.append(row)
            return {"revision": ident, "units": "mm / mm2 / mm3", "parts": rows}

        if part not in parts:
            raise ValueError(f"找不到零件 {part}；可用零件: {', '.join(parts)}")
        mesh_file = geo / f"p-{part}.json"
        if not mesh_file.is_file():
            raise ValueError(f"零件 {part} 缺少拓扑索引文件")
        doc = json.loads(mesh_file.read_bytes())
        base = {
            "revision": ident,
            "part": _part_summary(parts[part]),
            "counts": {
                "faces": len(doc.get("faces", [])),
                "edges": len(doc.get("edges", [])),
                "vertices": len(doc.get("nodes", [])),
                "solids": len(doc.get("solids", [])),
            },
        }
        if kind == "summary":
            face_types: dict[str, int] = {}
            cylinders = []
            for idx, (_, info) in enumerate(doc.get("faces", [])):
                ftype = info.get("type", "OTHER")
                face_types[ftype] = face_types.get(ftype, 0) + 1
                if ftype == "CYLINDER" and len(cylinders) < limit:
                    cylinders.append({"face_index": idx, **info})
            base["face_types"] = face_types
            base["cylinders"] = cylinders
            return base
        if kind == "faces":
            items = [{"face_index": i, **info} for i, (_, info) in enumerate(doc.get("faces", [])[:limit])]
            base["faces"] = items
            base["truncated"] = len(doc.get("faces", [])) > limit
            return base
        if kind == "edges":
            items = [{"edge_index": i, **edge.get("curve", {})} for i, edge in enumerate(doc.get("edges", [])[:limit])]
            base["edges"] = items
            base["truncated"] = len(doc.get("edges", [])) > limit
            return base
        base["solids"] = [{"solid_index": i, **s} for i, s in enumerate(doc.get("solids", [])[:limit])]
        base["truncated"] = len(doc.get("solids", [])) > limit
        return base

    def measure(
        self,
        *,
        op: str = "distance",
        raw_targets: list[str] | None = None,
        joint: int | None = None,
        value: float | None = None,
    ) -> dict:
        if op not in ("distance", "enclosed", "axis_distance", "angle"):
            raise ValueError("op 仅支持 distance | axis_distance | angle | enclosed")
        if (joint is None) != (value is None):
            raise ValueError("姿态测量需同时提供 --joint INDEX 和 --value NUMBER")
        if value is not None and not math.isfinite(float(value)):
            raise ValueError("--value 必须为有限数值")
        items = raw_targets or []
        if op in ("distance", "axis_distance", "angle") and len(items) != 2:
            raise ValueError(f"{op} 测量需要正好 2 个目标")
        if op == "enclosed" and not items:
            raise ValueError("enclosed 测量需要至少 1 条边引用（例如 part:edge:0）")

        ident, report = self._active_revision(auto_build=True)
        valid_keys = {p["key"] for p in report.get("parts", [])}
        geo = _geometry_dir(self.root, ident)
        refs = []
        ref_keys = []
        for tok in items:
            key, kind, index = _parse_ref(tok)
            if key not in valid_keys:
                raise ValueError(f"找不到零件 {key}；可用零件: {', '.join(sorted(valid_keys))}")
            brep = geo / f"p-{key}.brep"
            if not brep.is_file():
                raise ValueError(f"零件 {key} 缺少精确几何文件")
            refs.append((brep, kind, index))
            ref_keys.append(key)

        transforms = None
        pose_meta = None
        if joint is not None and value is not None:
            assembly = report.get("assembly")
            if not assembly:
                raise ValueError("当前模型未声明 ASSEMBLY 运动副，无法执行姿态测量")
            j_idx = int(joint)
            j_val = float(value)
            poses = solve_drive(assembly, j_idx, j_val)
            meta = (assembly.get("joints") or [])[j_idx]
            transforms = [poses.get(k) for k in ref_keys]
            pose_meta = {
                "joint": j_idx,
                "kind": meta.get("kind"),
                "label": meta.get("label"),
                "value": j_val,
                "unit": "deg" if meta.get("kind") == "revolute" else "mm",
            }

        try:
            if op == "enclosed":
                out = enclosed_area(refs)
                res = {
                    "revision": ident,
                    "op": "enclosed",
                    "area_mm2": round(out["area"], 6),
                    "targets": items,
                }
                if pose_meta is not None:
                    res["pose"] = pose_meta
                self.progress(
                    step={
                        "id": self._next_step_id("meas"),
                        "kind": "measure",
                        "title": "精确轮廓面积测量",
                        "detail": f"{res['area_mm2']:.2f} mm²",
                        "parts": list(dict.fromkeys(ref_keys)),
                        "state": "done",
                    }
                )
                return res
            if op == "axis_distance":
                out = axis_distance(refs, transforms=transforms)
                res = {
                    "revision": ident,
                    "op": "axis_distance",
                    "distance_mm": round(out["distance"], 6),
                    "angle_deg": round(out["angle_deg"], 4),
                    "points_mm": [[round(v, 6) for v in pt] for pt in out["points"]],
                    "targets": items,
                }
                if "wall_clearance" in out:
                    res["wall_clearance_mm"] = round(out["wall_clearance"], 6)
                if pose_meta is not None:
                    res["pose"] = pose_meta
                self.progress(
                    step={
                        "id": self._next_step_id("meas"),
                        "kind": "measure",
                        "title": "精确轴心距测量",
                        "detail": f"中心距 {res['distance_mm']:.3f} mm · 夹角 {res['angle_deg']:.2f}°",
                        "parts": list(dict.fromkeys(ref_keys)),
                        "state": "done",
                    }
                )
                return res
            if op == "angle":
                out = angle_between(refs, transforms=transforms)
                res = {"revision": ident, "op": "angle", **out, "targets": items}
                if pose_meta is not None:
                    res["pose"] = pose_meta
                self.progress(
                    step={
                        "id": self._next_step_id("meas"),
                        "kind": "measure",
                        "title": "精确夹角测量",
                        "detail": f"{res['angle_deg']:.3f}°",
                        "parts": list(dict.fromkeys(ref_keys)),
                        "state": "done",
                    }
                )
                return res

            out = minimum_distance(refs, transforms=transforms)
        except IndexError as exc:
            raise ValueError("所选几何索引超出范围，请先用 easycad inspect 查看有效索引") from exc
        p1, p2 = out["points"]
        delta = [round(p2[i] - p1[i], 6) for i in range(3)]
        res = {
            "revision": ident,
            "op": "distance",
            "distance_mm": round(out["distance"], 6),
            "points_mm": [[round(v, 6) for v in p1], [round(v, 6) for v in p2]],
            "delta_mm": delta,
            "targets": items,
        }
        if pose_meta is not None:
            res["pose"] = pose_meta
        pose_tag = f" (@{pose_meta['value']}{pose_meta['unit']})" if pose_meta else ""
        self.progress(
            step={
                "id": self._next_step_id("meas"),
                "kind": "measure",
                "title": f"精确最小距离测量{pose_tag}",
                "detail": f"{' ↔ '.join(items[:2])} = {res['distance_mm']:.3f} mm",
                "parts": list(dict.fromkeys(ref_keys)),
                "state": "done",
            }
        )
        return res

    def drive(
        self,
        *,
        joint: int | None = None,
        value: float | None = None,
        drivers: dict[int, float] | None = None,
        graceful: bool = False,
        sweep: bool = False,
        steps: int = 5,
        clearance: str | list | None = None,
    ) -> dict:
        ident, report = self._active_revision(auto_build=True)
        assembly = report.get("assembly")
        if not assembly:
            raise ValueError("当前模型未声明 ASSEMBLY 运动副")
        if sweep:
            if joint is None:
                raise ValueError("--sweep 需要指定 --joint INDEX")
            geo = _geometry_dir(self.root, ident)
            parts = [p for p in report.get("parts") or [] if p.get("role", "solid") in ("solid", "flexible")]
            files = {p["key"]: geo / f"p-{p['key']}.brep" for p in parts}
            if not files:
                raise ValueError("当前版本没有可抽检的实体")
            clearance_pairs = _parse_clearance_pairs(clearance, set(files))
            step_id = self._next_step_id("sweep")
            self.progress(
                status="正在执行运动行程干涉抽检",
                step={
                    "id": step_id,
                    "kind": "drive",
                    "title": f"运动副 #{int(joint)} 全行程扫掠",
                    "detail": f"采样 {int(steps)} 姿态"
                    + (f" · 监测 {len(clearance_pairs)} 对间隙" if clearance_pairs else ""),
                    "state": "running",
                },
            )
            out = Path(self._scratch.name) / f"sweep-{uuid4().hex[:10]}"
            sweep_spec: dict = {"assembly": assembly, "joint": int(joint), "steps": int(steps)}
            if clearance_pairs:
                sweep_spec["clearance_pairs"] = [[a, b] for a, b in clearance_pairs]
            spec = {
                "targets": [],
                "sweep": sweep_spec,
                "part_roles": {p["key"]: p.get("role", "solid") for p in parts},
                "allow_interference": [
                    [p["key"], other]
                    for p in parts
                    for other in (p.get("allow_interference_with") or [])
                ],
            }
            res = SandboxRunner().run("", out, self.stop, inspection=(files, spec))
            lims = res.get("limits") or [0, 0]
            unit = res.get("unit") or ""
            has_col = bool(res.get("has_collision"))
            detail_parts = [
                f"{lims[0]}~{lims[1]}{unit}",
                "检出行程干涉" if has_col else f"{len(res.get('samples') or [])} 姿态零碰撞",
            ]
            csum = res.get("clearance_summary") or []
            min_gaps = [c["min_distance_mm"] for c in csum if "min_distance_mm" in c]
            if min_gaps:
                detail_parts.append(f"最小间隙 {min(min_gaps):.2f} mm")
            self.progress(
                status="已完成行程抽检",
                thinking_entry={
                    "id": f"think-{step_id}",
                    "title": "运动行程碰撞自检",
                    "text": f"{res.get('label') or f'#{int(joint)}'} · " + " · ".join(detail_parts),
                    "active": False,
                    "group_key": "drive",
                },
                step={
                    "id": step_id,
                    "kind": "drive",
                    "title": f"运动副全行程扫掠 ({res.get('label') or f'#{int(joint)}'})",
                    "detail": " · ".join(detail_parts),
                    "state": "warn" if has_col else "done",
                },
            )
            return {"revision": ident, **res}
        if clearance:
            raise ValueError("--clearance 仅配合 --sweep 使用；单姿态精确测量请用 easycad measure --joint ... --value ...")
        if drivers:
            clean_drivers = {int(k): float(v) for k, v in drivers.items()}
            if any(not math.isfinite(v) for v in clean_drivers.values()):
                raise ValueError("--drivers 包含非有限数值")
            solved = solve_multi_pose(assembly, clean_drivers, graceful=graceful)
            poses = solved["poses_flat"]
            moved = []
            for key, flat in poses.items():
                mat = np.asarray(flat, dtype=np.float64).reshape(4, 4)
                trans = mat[:3, 3]
                trace = float(np.clip((np.trace(mat[:3, :3]) - 1.0) * 0.5, -1.0, 1.0))
                angle_deg = math.degrees(math.acos(trace))
                if np.linalg.norm(trans) > 1e-6 or angle_deg > 1e-5:
                    moved.append(
                        {
                            "key": key,
                            "translation_mm": [round(float(x), 5) for x in trans],
                            "rotation_deg": round(angle_deg, 5),
                        }
                    )
            out_multi = {
                "revision": ident,
                "drivers": clean_drivers,
                "moved_parts": moved,
                "degraded": bool(solved.get("degraded")),
                "degraded_joints": solved.get("degraded_joints") or [],
            }
            if solved.get("warning"):
                out_multi["warning"] = solved["warning"]
            self.progress(
                step={
                    "id": self._next_step_id("drive"),
                    "kind": "drive",
                    "title": f"多自由度耦合试动 ({len(clean_drivers)} 副)",
                    "detail": f"带动 {len(moved)} 件" + (" · 已降级闭环" if out_multi["degraded"] else ""),
                    "parts": [m["key"] for m in moved[:4]],
                    "state": "warn" if out_multi["degraded"] else "done",
                }
            )
            return out_multi
        if joint is None or value is None or not math.isfinite(float(value)):
            raise ValueError("drive 需要 --joint INDEX 和有限数值的 --value NUMBER、--sweep 或 --drivers")
        solved = solve_multi_pose(assembly, {int(joint): float(value)}, graceful=graceful)
        poses = solved["poses_flat"]
        joints = assembly.get("joints") or []
        meta = joints[int(joint)]
        moved = []
        for key, flat in poses.items():
            mat = np.asarray(flat, dtype=np.float64).reshape(4, 4)
            trans = mat[:3, 3]
            trace = float(np.clip((np.trace(mat[:3, :3]) - 1.0) * 0.5, -1.0, 1.0))
            angle_deg = math.degrees(math.acos(trace))
            if np.linalg.norm(trans) > 1e-6 or angle_deg > 1e-5:
                moved.append(
                    {
                        "key": key,
                        "translation_mm": [round(float(x), 5) for x in trans],
                        "rotation_deg": round(angle_deg, 5),
                    }
                )
        unit_str = "deg" if meta.get("kind") == "revolute" else "mm"
        self.progress(
            step={
                "id": self._next_step_id("drive"),
                "kind": "drive",
                "title": f"试动运动副 ({meta.get('label') or f'#{int(joint)}'})",
                "detail": f"{float(value):g} {unit_str} · 带动 {len(moved)} 件",
                "parts": [m["key"] for m in moved[:4]],
                "state": "warn" if solved.get("degraded") else "done",
            }
        )
        out_single = {
            "revision": ident,
            "joint": int(joint),
            "kind": meta.get("kind"),
            "label": meta.get("label"),
            "value": float(value),
            "unit": unit_str,
            "moved_parts": moved,
            "degraded": bool(solved.get("degraded")),
            "degraded_joints": solved.get("degraded_joints") or [],
        }
        if solved.get("warning"):
            out_single["warning"] = solved["warning"]
        return out_single

    def render(
        self,
        *,
        views: str | list[str] | None = None,
        parts: str | list[str] | None = None,
        focus: str | list[str] | None = None,
        ghost_others: bool = False,
        overlaps: bool = False,
        out: str = "preview.png",
    ) -> dict:
        if not _SAFE_PNG.fullmatch(out):
            raise ValueError("out 必须是工作目录内的普通 .png 文件名（不含路径分隔符）")
        ident, report = self._active_revision(auto_build=True)
        view_list = (
            [v.strip() for v in views.split(",") if v.strip()]
            if isinstance(views, str)
            else (list(views) if views else list(DEFAULT_VIEWS))
        )
        part_list = (
            [k.strip() for k in parts.split(",") if k.strip()]
            if isinstance(parts, str)
            else (list(parts) if parts is not None else None)
        )
        overlap_files = []
        if overlaps:
            if self._last_check_rev != ident:
                self.check(force=False)
            overlap_files = list(getattr(self, "_last_overlap_meshes", []))

        geo = _geometry_dir(self.root, ident)
        work_png = self.work / out
        info = render_views(
            geo,
            report,
            work_png,
            views=view_list,
            part_keys=part_list,
            overlap_files=overlap_files,
            focus=focus,
            ghost_others=ghost_others,
        )
        served_name = f"view-{out}"
        served_path = self.root / ident / served_name
        if served_path.exists():
            served_name = f"view-{Path(out).stem}-{uuid4().hex[:6]}.png"
            served_path = self.root / ident / served_name
        served_path.parent.mkdir(parents=True, exist_ok=True)
        served_tmp = served_path.with_suffix(".png.tmp")
        served_tmp.write_bytes(work_png.read_bytes())
        os.replace(served_tmp, served_path)
        image_url = f"/geometry/{ident}/{served_name}"

        focus_desc = f" · 聚焦 {focus}" if focus else ""
        caption = f"{' / '.join(view_list)}{focus_desc}"
        self.progress(
            step={
                "id": self._next_step_id("render"),
                "kind": "render",
                "title": "渲染多视角视觉自检图",
                "detail": f"{'/'.join(view_list)}{focus_desc} → {out}",
                "state": "done",
            },
            thinking_entry={
                "id": self._next_step_id("think-view"),
                "title": "视觉检查模型视图",
                "text": caption,
                "active": False,
                "group_key": "render",
                "images": [{"url": image_url, "caption": caption}],
            },
        )
        result = {"revision": ident, **info, "image_url": image_url}
        if focus is not None:
            result["focus"] = focus
        return result

    def probe(self, *, script: str) -> dict:
        """Execute an isolated geometry micro-probe script in SandboxRunner without touching revisions."""
        clean = str(script or "").strip()
        if not clean or clean.startswith("/") or ".." in Path(clean).parts or not clean.endswith(".py"):
            raise ValueError("probe 脚本必须是工作目录内的相对 .py 路径")
        script_path = (self.work / clean).resolve()
        if not script_path.is_relative_to(self.work.resolve()) or script_path.is_symlink() or not script_path.is_file():
            raise ValueError(f"找不到探测脚本: {clean}")
        if script_path.stat().st_size > 500_000:
            raise ValueError("探测脚本过大")
        source = script_path.read_text(encoding="utf-8")
        compile(source, clean, "exec")

        out = Path(self._scratch.name) / f"probe-{uuid4().hex[:10]}"
        probe_payload: dict = {"name": clean, "source": source}
        skel_path = self.work / "skeleton.py"
        if skel_path.is_file() and not skel_path.is_symlink() and skel_path.stat().st_size <= 200_000:
            probe_payload["skeleton"] = skel_path.read_text(encoding="utf-8")
        aux_files = collect_project_files(self.work)
        res = SandboxRunner().run(
            "",
            out,
            self.stop,
            inspection=({}, {"targets": [], "probe": probe_payload}),
            aux_files=aux_files,
        )
        self.progress(
            step={
                "id": self._next_step_id("probe"),
                "kind": "tool",
                "title": "沙箱几何微探针验证",
                "detail": clean,
                "state": "done",
            },
            thinking_entry={
                "id": self._next_step_id("think-probe"),
                "title": "在几何内核中验证局部构造",
                "text": clean,
                "active": False,
                "group_key": "probe",
            },
        )
        return {"script": clean, "stdout": res.get("stdout") or "", "result": res.get("result")}

    def guidance(self, *, topic: str | None = None) -> dict:
        """Return on-demand modeling playbook list or a specific engineering topic."""
        clean = str(topic or "").strip()
        if not clean:
            topics = list_playbooks()
            self.progress(
                thinking_entry={
                    "id": self._next_step_id("think-guide"),
                    "title": "查阅建模工程指南",
                    "text": " · ".join(t["topic"] for t in topics),
                    "active": False,
                    "group_key": "guidance",
                }
            )
            return {"topics": topics}
        doc = get_playbook(clean)
        self.progress(
            thinking_entry={
                "id": self._next_step_id("think-guide"),
                "title": "查阅建模工程指南",
                "text": f"{doc['topic']} · {doc['title']}",
                "active": False,
                "group_key": "guidance",
            }
        )
        return doc

    def memory(
        self,
        *,
        action: str,
        query: str = "",
        limit: int = 20,
        title: str = "",
        problem: str = "",
        solution: str = "",
        tags: str | list[str] | None = None,
    ) -> dict:
        act = action.strip().lower()
        lim = max(1, min(int(limit), 100))
        if act == "list":
            items = list_memories(self.root, limit=lim)
            return {"action": "list", "items": items}
        if act == "search":
            items = search_memories(self.root, query, limit=lim)
            return {"action": "search", "query": query, "items": items}
        if act == "propose":
            clean_title = title.strip()
            clean_problem = problem.strip()
            clean_solution = solution.strip()
            if not clean_title or not clean_problem or not clean_solution:
                raise ValueError("memory propose 需要非空的 --title、--problem 与 --solution")
            if isinstance(tags, str):
                clean_tags = [t.strip() for t in tags.split(",") if t.strip()]
            elif isinstance(tags, list):
                clean_tags = [str(t).strip() for t in tags if str(t).strip()]
            else:
                clean_tags = []
            proposal = {
                "id": f"memprop-{uuid4().hex[:10]}",
                "title": clean_title[:120],
                "problem": clean_problem[:2000],
                "solution": clean_solution[:2000],
                "tags": clean_tags[:12],
                "status": "pending",
            }
            self.progress(memory_proposal=proposal)
            return {
                "action": "propose",
                "proposal": proposal,
                "saved": False,
                "note": "已向用户发起保存记忆确认请求，未经用户确认不会写入持久化记忆。",
            }
        raise ValueError(f"未知 memory 子命令: {action}（支持 list | search | propose）")

    def relations(self, *, action: str, file: str | None = None) -> dict:
        """Inspect or non-destructively mount/confirm ASSEMBLY relations onto the active revision."""
        from studio.assembly import relations as asm_relations
        from studio.assembly.solver import diagnose_assembly

        act = str(action or "show").strip().lower()
        ident, report = self._active_revision(auto_build=False)
        if act == "show":
            asm = report.get("assembly") or {}
            diag = diagnose_assembly(asm) if asm else None
            return {
                "revision": ident,
                "overridden": bool(report.get("assembly_overridden")),
                "assembly": asm,
                "diagnosis": diag,
            }
        if act == "set":
            clean = str(file or "").strip()
            if not clean or clean.startswith("/") or ".." in Path(clean).parts or not clean.endswith(".json"):
                raise ValueError("relations set 需要工作目录内的相对 .json 文件路径（如 relations.json）")
            path = (self.work / clean).resolve()
            if not path.is_relative_to(self.work.resolve()) or path.is_symlink() or not path.is_file():
                raise ValueError(f"找不到装配关系文件: {clean}")
            if path.stat().st_size > 2_000_000:
                raise ValueError("装配关系文件过大")
            raw_doc = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(raw_doc, dict):
                raise ValueError("装配关系 JSON 顶层必须为对象（包含 grounded / joints / constraints / couplings）")
            clean_joints = []
            for j in raw_doc.get("joints") or []:
                if not isinstance(j, dict):
                    continue
                item = {
                    k: v
                    for k, v in j.items()
                    if k in ("a", "b", "label", "kind", "origin", "axis", "limits", "saved_limits") and v is not None
                }
                item["status"] = str(j.get("status") or "confirmed")
                clean_joints.append(item)
            clean_constraints = [
                {
                    k: v
                    for k, v in m.items()
                    if k in ("a", "b", "label", "kind", "face_a", "face_b", "value") and v is not None
                }
                for m in (raw_doc.get("constraints") or [])
                if isinstance(m, dict)
            ]
            raw_def = {
                "grounded": list(raw_doc.get("grounded") or []),
                "joints": clean_joints,
                "constraints": clean_constraints,
                "couplings": list(raw_doc.get("couplings") or []),
            }
            geo_dir = _geometry_dir(self.root, ident)
            evaluated = asm_relations.evaluate(raw_def, report.get("parts") or [], geo_dir)
            if evaluated.get("issues"):
                raise ValueError("装配关系校验失败：" + "；".join(evaluated["issues"]))
            diag = diagnose_assembly(evaluated)
            evaluated["diagnosis"] = diag

            dmu_dir = self.root / ident / "dmu"
            dmu_dir.mkdir(parents=True, exist_ok=True)
            write_json(dmu_dir / "assembly_override.json", evaluated)
            old_rep = dmu_dir / "dmu_report.json"
            if old_rep.is_file():
                old_rep.unlink()
            self._last_report = None
            updated_report = self._load_report(ident)
            self.progress(
                preview={"id": ident, "report": updated_report},
                step={
                    "id": self._next_step_id("relations"),
                    "kind": "tool",
                    "title": "挂载并校验装配运动关系",
                    "detail": f"{len(evaluated.get('joints') or [])} 副 · {len(evaluated.get('couplings') or [])} 耦合 · DOF={diag.get('dof')}",
                    "state": "warn" if diag.get("status") == "conflict" else "done",
                },
            )
            return {
                "revision": ident,
                "assembly": evaluated,
                "diagnosis": diag,
            }
        raise ValueError(f"未知 relations 子命令: {action}（支持 show | set FILE.json）")

    def bom(self) -> dict:
        """Build a structured Bill of Materials and global design parameter summary for the active revision."""
        from studio.projects.bom import build_bom_report

        ident, report = self._active_revision(auto_build=False)
        src_dir = self.work if (self.work / "skeleton.py").is_file() or (self.work / "model.py").is_file() else (self.root / ident)
        return {"revision": ident, **build_bom_report(report, src_dir)}

    def dmu(
        self,
        *,
        diagnose: bool = False,
        verify: bool = False,
        infer: bool = False,
        probe: bool = False,
        disassembly: bool = False,
        dynamics: bool = False,
        joint: int | None = None,
        min_gap: float = 0.0,
        find_stop: bool = True,
        envelope: bool = False,
        part: str | None = None,
        rpm: float = 0.0,
        torque: float = 0.0,
        gravity: str | None = None,
        max_step: float | None = None,
        coupled: str | None = None,
        grid: int = 9,
    ) -> dict:
        if not any((diagnose, verify, infer, disassembly, dynamics)):
            raise ValueError("easycad dmu 需要至少一个模式参数: --diagnose | --verify | --infer | --disassembly | --dynamics")
        ident, report = self._active_revision(auto_build=True)
        assembly = report.get("assembly") or {}
        if diagnose and not any((verify, infer, disassembly, dynamics)):
            from studio.assembly.solver import diagnose_assembly

            diag = diagnose_assembly(assembly)
            return {"revision": ident, "diagnosis": diag}

        parts = [p for p in report.get("parts") or [] if p.get("role", "solid") in ("solid", "flexible")]
        if not parts:
            raise ValueError("当前版本没有可分析的实体零件")
        geo = _geometry_dir(self.root, ident)
        files = {p["key"]: geo / f"p-{p['key']}.brep" for p in parts}
        out = Path(self._scratch.name) / f"dmu-{uuid4().hex[:10]}"

        if infer:
            res = SandboxRunner().run(
                "",
                out,
                self.stop,
                inspection=(files, {"targets": [], "dmu": {"mode": "infer", "probe": bool(probe), "parts_meta": report.get("parts") or []}}),
            )
            return {"revision": ident, "inferred": res}

        grav_vec = (0.0, 0.0, -9806.65)
        if gravity:
            toks = [float(x.strip()) for x in str(gravity).split(",") if x.strip()]
            if len(toks) != 3:
                raise ValueError("--gravity 格式应为 gx,gy,gz (mm/s²)")
            grav_vec = (toks[0], toks[1], toks[2])

        dyn_cfg = (
            {
                "rpm": float(rpm),
                "external_torque_nmm": float(torque),
                "gravity_mm_s2": list(grav_vec),
                "samples": 17,
            }
            if dynamics
            else None
        )
        dmu_spec = {
            "mode": "run",
            "assembly": assembly,
            "joint": int(joint) if joint is not None else None,
            "sweep": bool(verify),
            "find_stop": bool(find_stop),
            "envelope": bool(envelope),
            "disassembly": bool(disassembly),
            "part_keys": [part] if part else None,
            "min_gap_mm": float(min_gap),
            "max_step": float(max_step) if max_step else None,
            "coupled_joints": [int(t) for t in str(coupled).split(",") if t.strip()] if coupled else None,
            "grid_steps": int(grid),
            "dynamic_targets": [
                t
                for t in (report.get("requirements") or [])
                if isinstance(t, dict) and t.get("kind") in ("dynamic_gap", "stroke", "hard_stop")
            ],
            "parts_meta": report.get("parts") or [],
            "dynamics": dyn_cfg,
        }
        res = SandboxRunner().run(
            "",
            out,
            self.stop,
            inspection=(files, {"targets": [], "dmu": dmu_spec}),
            timeout_s=480.0,
        )
        if verify or disassembly or dynamics:
            import shutil

            dmu_dir = self.root / ident / "dmu"
            dmu_dir.mkdir(parents=True, exist_ok=True)
            geo_out = out / "geometry"
            if geo_out.is_dir():
                for child in geo_out.iterdir():
                    if child.is_file() and (child.name.startswith("x-dmu-") or child.name.startswith("env-")) and child.name.endswith(".json"):
                        shutil.copy2(child, dmu_dir / child.name)
            rep_doc = dict(res)
            rep_doc["version"] = ident
            rep_doc["generated_at"] = round(time.time(), 3)
            write_json(dmu_dir / "dmu_report.json", rep_doc)
            sweeps = res.get("sweeps") or []
            col_cnt = sum(1 for s in sweeps if s.get("has_collision"))
            worst_bits = []
            for s in sweeps:
                wo = s.get("worst_overlap")
                if isinstance(wo, dict) and wo.get("overlap_mm3"):
                    worst_bits.append(f"峰值 {wo['overlap_mm3']:.2f} mm³ @{wo.get('value')}{wo.get('unit', '')}")
            summary_txt = (
                f"{len(sweeps)} 个运动副扫掠 · "
                + (f"检出 {col_cnt} 处碰撞" + (f"（{'；'.join(worst_bits[:2])}）" if worst_bits else "") if col_cnt else "全行程零碰撞")
                if sweeps
                else "DMU 拆装/力学分析完成"
            )
            self.progress(
                thinking_entry={
                    "id": self._next_step_id("think-dmu"),
                    "title": "自动 DMU 运动与碰撞核验",
                    "text": summary_txt,
                    "active": False,
                    "group_key": "dmu",
                }
            )
        return {"revision": ident, **res}

    def dmu_workspace_cmd(self, targets: list[str], params: dict) -> dict:
        """Full AI tool bridge for DMU Workspace: mechanism, study, sensor, rule, run, compare, envelope, report & tool-access."""
        import shutil as _shutil

        from studio.dmu.compare import compare_runs
        from studio.dmu.engine import reevaluate_run_rules_and_sensors
        from studio.dmu.frames import reconstruct_full_poses_from_cache
        from studio.dmu.models import DmuRule, DmuSensor, DmuStudy
        from studio.dmu.recognition import build_mechanism_graph
        from studio.dmu.studies import (
            build_default_study,
            evaluate_run_validity,
            list_runs,
            list_studies,
            load_run_record,
            load_study,
            run_folder,
            save_run_record,
            save_study,
            summarize_run,
            update_study,
        )

        sub = str(targets[0]).strip().lower()
        act = str(targets[1]).strip().lower() if len(targets) > 1 else "list"
        project_id = str(self.context.get("project_id") or "cli_default")
        ident, report = self._active_revision(auto_build=True)

        if sub == "mechanism":
            return {"revision": ident, "project_id": project_id, "mechanism": build_mechanism_graph(report)}

        if sub == "study":
            if act == "list":
                studies = list_studies(self.root, project_id, auto_create_report=report, locked=self.context.get("locked") or [])
                runs = list_runs(self.root, project_id, current_version=ident, current_report=report)
                return {
                    "revision": ident,
                    "studies": [s.model_dump(mode="json") for s in studies],
                    "runs": [summarize_run(r) for r in runs],
                }
            if act == "show":
                sid = str(params.get("study") or (targets[2] if len(targets) > 2 else "")).strip()
                st = load_study(self.root, project_id, sid)
                if st is None:
                    raise ValueError(f"找不到算例: {sid}")
                runs = list_runs(self.root, project_id, study_id=sid, current_version=ident, current_report=report)
                return {"revision": ident, "study": st.model_dump(mode="json"), "runs": [summarize_run(r) for r in runs]}
            if act == "create":
                st = build_default_study(project_id, report, locked=self.context.get("locked") or [])
                if params.get("name"):
                    st.name = str(params["name"])[:120]
                if params.get("precision") in ("fast", "standard", "exact"):
                    st.precision = params["precision"]
                if params.get("mode") in ("hard_stop", "full_path", "extrema_search"):
                    st.analysis_mode = params["mode"]
                if params.get("file"):
                    fpath = (self.work / str(params["file"])).resolve()
                    if not fpath.is_relative_to(self.work.resolve()) or not fpath.is_file():
                        raise ValueError(f"找不到算例 JSON 文件: {params['file']}")
                    custom = json.loads(fpath.read_text(encoding="utf-8"))
                    st = DmuStudy.model_validate({**st.model_dump(mode="json"), **custom, "id": st.id, "project_id": project_id})
                save_study(self.root, st)
                return {"revision": ident, "study": st.model_dump(mode="json")}
            if act == "update":
                sid = str(params.get("study") or "").strip()
                if not sid:
                    raise ValueError("study update 需要 --study ID")
                patch: dict = {}
                if params.get("file"):
                    fpath = (self.work / str(params["file"])).resolve()
                    if not fpath.is_relative_to(self.work.resolve()) or not fpath.is_file():
                        raise ValueError(f"找不到更新 JSON 文件: {params['file']}")
                    patch.update(json.loads(fpath.read_text(encoding="utf-8")))
                for k_flag, k_field in (("name", "name"), ("precision", "precision"), ("mode", "analysis_mode")):
                    if k_flag in params:
                        patch[k_field] = params[k_flag]
                updated = update_study(self.root, project_id, sid, patch)
                return {"revision": ident, "study": updated.model_dump(mode="json")}
            raise ValueError(f"未知 study 操作: {act}")

        if sub == "sensor":
            sid = str(params.get("study") or "").strip()
            st = load_study(self.root, project_id, sid)
            if st is None:
                raise ValueError(f"找不到算例: {sid}")
            if act == "list":
                return {"study_id": sid, "sensors": [s.model_dump(mode="json") for s in st.sensors]}
            new_s = DmuSensor(
                id=str(params.get("id") or f"sens_{uuid4().hex[:6]}"),
                name=str(params.get("name") or params.get("kind") or "测量传感器"),
                kind=str(params.get("kind") or "point_distance"),  # type: ignore[arg-type]
                part_a=params.get("part-a"),
                part_b=params.get("part-b"),
                expression=params.get("expr"),
                unit=str(params.get("unit") or ("deg" if "angle" in str(params.get("kind")) or "rotation" in str(params.get("kind")) else "mm")),
            )
            sensors_list = [s.model_dump(mode="json") for s in st.sensors if s.id != new_s.id] + [new_s.model_dump(mode="json")]
            updated = update_study(self.root, project_id, sid, {"sensors": sensors_list})
            return {"study_id": sid, "sensor": new_s.model_dump(mode="json"), "study_revision": updated.study_revision}

        if sub == "rule":
            sid = str(params.get("study") or "").strip()
            st = load_study(self.root, project_id, sid)
            if st is None:
                raise ValueError(f"找不到算例: {sid}")
            if act == "list":
                return {"study_id": sid, "rules": [r.model_dump(mode="json") for r in st.rules]}
            new_r = DmuRule(
                id=str(params.get("id") or f"rule_{uuid4().hex[:6]}"),
                code=str(params.get("code") or f"R-{len(st.rules) + 1:03d}"),
                name=str(params.get("name") or "工程规则"),
                kind=str(params.get("kind") or "min_clearance"),  # type: ignore[arg-type]
                scope=str(params.get("scope") or ("pair" if params.get("part-a") and params.get("part-b") else "global")),  # type: ignore[arg-type]
                part_a=params.get("part-a"),
                part_b=params.get("part-b"),
                sensor_id=params.get("sensor"),
                min_val=float(params["min"]) if "min" in params else None,
                max_val=float(params["max"]) if "max" in params else None,
                unit=str(params.get("unit") or "mm"),
            )
            rules_list = [r.model_dump(mode="json") for r in st.rules if r.id != new_r.id] + [new_r.model_dump(mode="json")]
            updated = update_study(self.root, project_id, sid, {"rules": rules_list})
            return {"study_id": sid, "rule": new_r.model_dump(mode="json"), "rule_revision": updated.rule_revision}

        if sub == "run":
            studies = list_studies(self.root, project_id, auto_create_report=report, locked=self.context.get("locked") or [])
            sid = str(params.get("study") or (studies[0].id if studies else "")).strip()
            st = load_study(self.root, project_id, sid)
            if st is None:
                raise ValueError("找不到待执行的算例")
            if params.get("precision") in ("fast", "standard", "exact") or params.get("mode") in ("hard_stop", "full_path", "extrema_search"):
                patch_r = {}
                if params.get("precision"):
                    patch_r["precision"] = params["precision"]
                if params.get("mode"):
                    patch_r["analysis_mode"] = params["mode"]
                st = update_study(self.root, project_id, sid, patch_r)

            existing_runs = list_runs(self.root, project_id)
            seq_num = len(existing_runs) + 1
            run_id = f"run_{seq_num:03d}_{uuid4().hex[:6]}"
            seq_label = f"Run_{seq_num:03d}"
            target_dir = run_folder(self.root, project_id, run_id)

            if params.get("incremental", True):
                prev_for_study = [r for r in existing_runs if r.get("study_id") == st.id]
                if prev_for_study:
                    v_st, _ = evaluate_run_validity(prev_for_study[0], st, ident, report)
                    if v_st == "partially_stale":
                        prev_dir = run_folder(self.root, project_id, str(prev_for_study[0]["id"]))
                        if prev_dir.is_dir():
                            inc_doc = reevaluate_run_rules_and_sensors(
                                new_run_id=run_id,
                                seq_label=seq_label,
                                source_run_doc=prev_for_study[0],
                                source_run_dir=prev_dir,
                                new_run_dir=target_dir,
                                study=st,
                                version_id=ident,
                                report=report,
                                project_name=str(self.context.get("name") or "EasyCAD 工程"),
                            )
                            save_run_record(self.root, project_id, inc_doc)
                            return {"revision": ident, "run": inc_doc}

            parts = [p for p in report.get("parts") or [] if p.get("role", "solid") in ("solid", "flexible")]
            geo = _geometry_dir(self.root, ident)
            files = {p["key"]: geo / f"p-{p['key']}.brep" for p in parts}
            base_report = self._load_report(self.base_revision) if self.base_revision else None
            out = Path(self._scratch.name) / f"studyrun-{uuid4().hex[:8]}"
            dmu_spec = {
                "mode": "study_run",
                "run_id": run_id,
                "seq_label": seq_label,
                "project_id": project_id,
                "project_name": str(self.context.get("name") or "EasyCAD 工程"),
                "version_id": ident,
                "report": report,
                "study": st.model_dump(mode="json"),
                "baseline_report": base_report,
                "locked_fingerprints": self.context.get("locked_fingerprints") or {},
                "flexible_parts": self.context.get("flexible_parts") or [],
                "exempt_overlaps": self.context.get("exempt_overlaps") or [],
            }
            run_doc = SandboxRunner().run("", out, self.stop, inspection=(files, {"targets": [], "dmu": dmu_spec}))
            target_dir.mkdir(parents=True, exist_ok=True)
            geo_out = out / "geometry"
            if geo_out.is_dir():
                for child in geo_out.iterdir():
                    if child.is_file() and child.name not in ("report.json", "state.json"):
                        _shutil.copy2(child, target_dir / child.name)
            save_run_record(self.root, project_id, run_doc)
            self.progress(
                thinking_entry={
                    "id": self._next_step_id("think-study"),
                    "title": f"执行 DMU 算例 ({seq_label})",
                    "text": f"{st.name} · 工程判定: {run_doc.get('engineering_status')} · 问题 {len(run_doc.get('issues') or [])} 项",
                    "active": False,
                    "group_key": "dmu",
                }
            )
            return {"revision": ident, "run": run_doc}

        if sub == "compare":
            base_id = str(params.get("base") or "").strip()
            target_id = str(params.get("target") or "").strip()
            b_doc = load_run_record(self.root, project_id, base_id)
            t_doc = load_run_record(self.root, project_id, target_id)
            if b_doc is None or t_doc is None:
                raise ValueError("compare 需要有效的 --base RUN_A 与 --target RUN_B")
            b_ver = (b_doc.get("snapshot") or {}).get("model_version_id")
            t_ver = (t_doc.get("snapshot") or {}).get("model_version_id")
            b_rep = self._load_report(b_ver) if b_ver else None
            t_rep = self._load_report(t_ver) if t_ver else None
            return {"comparison": compare_runs(b_doc, t_doc, base_report=b_rep, target_report=t_rep)}

        if sub == "envelope":
            run_id = str(params.get("run") or "").strip()
            run_doc = load_run_record(self.root, project_id, run_id)
            if run_doc is None:
                raise ValueError(f"找不到计算记录: {run_id}")
            raw_parts_arg = str(params.get("parts") or "").strip()
            src_parts = [k.strip() for k in raw_parts_arg.split(",") if k.strip()]
            if not src_parts:
                raise ValueError("envelope 需要 --parts k1,k2")
            rdir = run_folder(self.root, project_id, run_id)
            cases = run_doc.get("cases") or []
            cid = str(params.get("case") or (cases[0]["case_id"] if cases else ""))
            posed_frames = reconstruct_full_poses_from_cache(rdir, cid)
            serial_frames = [
                {"header": hdr, "poses": {k: [float(x) for x in mat.reshape(-1)] for k, mat in poses.items()}}
                for hdr, poses in posed_frames
            ]
            parts = [p for p in report.get("parts") or [] if p.get("role", "solid") in ("solid", "flexible")]
            geo = _geometry_dir(self.root, ident)
            files = {p["key"]: geo / f"p-{p['key']}.brep" for p in parts}
            out = Path(self._scratch.name) / f"env-{uuid4().hex[:8]}"
            snap = run_doc.get("snapshot") or {}
            dmu_spec = {
                "mode": "envelope_gen",
                "run_id": run_id,
                "study_id": run_doc.get("study_id") or "",
                "case_id": cid,
                "level": str(params.get("level") or "L3").upper(),
                "source_parts": src_parts,
                "posed_frames": serial_frames,
                "safety_margin_mm": float(params.get("offset", 0.0)),
                "precision": snap.get("precision") or "standard",
                "source_version_id": ident,
                "source_geometry_hash": snap.get("geometry_hash") or "",
                "parts_meta": report.get("parts") or [],
            }
            res = SandboxRunner().run("", out, self.stop, inspection=(files, {"targets": [], "dmu": dmu_spec}))
            geo_out = out / "geometry"
            if geo_out.is_dir():
                for child in geo_out.iterdir():
                    if child.is_file() and child.name not in ("report.json", "state.json"):
                        _shutil.copy2(child, rdir / child.name)
                        if child.suffix == ".step":
                            _shutil.copy2(child, self.work / child.name)
            env_doc = {**res["envelope"], "neighbor_clearances": res.get("neighbor_clearances") or []}
            run_doc.setdefault("envelopes", []).append(env_doc)
            save_run_record(self.root, project_id, run_doc)
            return {"revision": ident, "envelope": env_doc}

        if sub == "report":
            run_id = str(params.get("run") or "").strip()
            run_doc = load_run_record(self.root, project_id, run_id)
            if run_doc is None:
                raise ValueError(f"找不到计算记录: {run_id}")
            rdir = run_folder(self.root, project_id, run_id)
            for fname in (run_doc.get("report_files") or {}).values():
                if (rdir / fname).is_file():
                    _shutil.copy2(rdir / fname, self.work / fname)
            return {"run_id": run_id, "report_files": run_doc.get("report_files"), "counts": run_doc.get("counts")}

        if sub == "tool-access":
            t_part = str(params.get("part") or "").strip()
            orig_toks = [float(x) for x in str(params.get("origin") or "0,0,0").split(",")]
            ax_toks = [float(x) for x in str(params.get("axis") or "0,0,1").split(",")]
            parts = [p for p in report.get("parts") or [] if p.get("role", "solid") in ("solid", "flexible")]
            geo = _geometry_dir(self.root, ident)
            files = {p["key"]: geo / f"p-{p['key']}.brep" for p in parts}
            out = Path(self._scratch.name) / f"tool-{uuid4().hex[:8]}"
            dmu_spec = {
                "mode": "tool_access",
                "target_part": t_part,
                "origin": orig_toks,
                "axis": ax_toks,
                "tool_kind": str(params.get("tool") or "wrench_sector"),
                "head_radius_mm": float(params.get("radius", 14.0)),
                "tool_length_mm": float(params.get("length", 95.0)),
                "sweep_deg": float(params.get("sweep-deg", 60.0)),
            }
            res = SandboxRunner().run("", out, self.stop, inspection=(files, {"targets": [], "dmu": dmu_spec}))
            return {"revision": ident, "tool_access": res}

        raise ValueError(f"未知 dmu 子命令: {sub}")

    def sim(self, *, script: str) -> dict:
        import shutil

        clean = str(script or "").strip()
        if not clean or clean.startswith("/") or ".." in Path(clean).parts or not clean.endswith(".py"):
            raise ValueError("sim 需要工作目录内的相对 .py 脚本路径（如 wheel_rate.py）")
        script_path = (self.work / clean).resolve()
        if not script_path.is_relative_to(self.work.resolve()) or script_path.is_symlink() or not script_path.is_file():
            raise ValueError(f"找不到仿真脚本: {clean}")
        if script_path.stat().st_size > 1_000_000:
            raise ValueError("仿真脚本过大")
        code = script_path.read_text(encoding="utf-8")
        ident, report = self._active_revision(auto_build=True)
        parts = [p for p in report.get("parts") or [] if p.get("role", "solid") in ("solid", "flexible")]
        if not parts:
            raise ValueError("当前版本没有可仿真的实体零件")
        geo = _geometry_dir(self.root, ident)
        files = {p["key"]: geo / f"p-{p['key']}.brep" for p in parts}
        out = Path(self._scratch.name) / f"sim-{uuid4().hex[:10]}"
        spec = {
            "targets": [],
            "sim": {
                "source": code,
                "assembly": report.get("assembly") or {},
                "report": {
                    "parts": report.get("parts") or [],
                    "assembly": report.get("assembly"),
                },
            },
        }
        aux_files = collect_project_files(self.work)
        res = SandboxRunner().run("", out, self.stop, inspection=(files, spec), aux_files=aux_files)
        published = False
        meshes = list(res.get("meshes") or [])
        if res.get("dmu_report") or meshes:
            dmu_dir = self.root / ident / "dmu"
            dmu_dir.mkdir(parents=True, exist_ok=True)
            for mname in meshes:
                src = out / "geometry" / mname
                if src.is_file():
                    shutil.copy2(src, dmu_dir / mname)
            if isinstance(res.get("dmu_report"), dict):
                rep_doc = dict(res["dmu_report"])
                rep_doc.setdefault("status", "done")
                rep_doc["version"] = ident
                rep_doc["generated_at"] = round(time.time(), 3)
                write_json(dmu_dir / "dmu_report.json", rep_doc)
                published = True
        return {
            "revision": ident,
            "script": script,
            "stdout": res.get("stdout", ""),
            "result": res.get("result"),
            "dmu_published": published,
            "meshes": meshes,
        }

    def dispatch(self, cmd: str, params: dict) -> dict:
        if cmd == "build":
            want_step = bool(params.get("step", False))
            fast_mode = False if want_step else bool(params.get("fast", True))
            return {
                "ok": True,
                **self.build(
                    force=bool(params.get("force", False)),
                    fast=fast_mode,
                    verbose=bool(params.get("verbose", False)),
                ),
            }
        if cmd == "check":
            return {
                "ok": True,
                **self.check(force=bool(params.get("force", False)), min_gap=float(params.get("min-gap", 0.0))),
            }
        if cmd == "contacts":
            return {"ok": True, **self.contacts(part=params.get("part"))}
        if cmd == "inspect":
            return {
                "ok": True,
                **self.inspect(
                    part=params.get("part"),
                    kind=str(params.get("kind", "summary")),
                    limit=int(params.get("limit", 40)),
                ),
            }
        if cmd == "measure":
            joint = int(params["joint"]) if "joint" in params else None
            value = float(params["value"]) if "value" in params else None
            return {
                "ok": True,
                **self.measure(
                    op=str(params.get("op", "distance")),
                    raw_targets=params.get("targets") or [],
                    joint=joint,
                    value=value,
                ),
            }
        if cmd == "drive":
            graceful = bool(params.get("graceful", False))
            if "drivers" in params:
                raw_drv = str(params["drivers"]).strip()
                drv_map: dict[int, float] = {}
                for tok in raw_drv.split(","):
                    tok = tok.strip()
                    if not tok:
                        continue
                    if ":" not in tok:
                        raise ValueError(f"--drivers 格式应为 idx:val,idx:val，收到: {tok}")
                    k_s, v_s = tok.split(":", 1)
                    drv_map[int(k_s.strip())] = float(v_s.strip())
                return {"ok": True, **self.drive(drivers=drv_map, graceful=graceful)}
            if "joint" not in params:
                raise ValueError("drive 需要 --joint INDEX 以及 --value NUMBER / --sweep，或 --drivers idx:val,...")
            if params.get("sweep"):
                return {
                    "ok": True,
                    **self.drive(
                        joint=int(params["joint"]),
                        sweep=True,
                        steps=int(params.get("steps", 5)),
                        clearance=params.get("clearance"),
                    ),
                }
            if "value" not in params:
                raise ValueError("drive 需要 --value NUMBER 或 --sweep")
            return {
                "ok": True,
                **self.drive(
                    joint=int(params["joint"]),
                    value=float(params["value"]),
                    graceful=graceful,
                    clearance=params.get("clearance"),
                ),
            }
        if cmd == "render":
            return {
                "ok": True,
                **self.render(
                    views=params.get("views"),
                    parts=params.get("parts"),
                    focus=params.get("focus"),
                    ghost_others=bool(params.get("ghost-others", False)),
                    overlaps=bool(params.get("overlaps", False)),
                    out=str(params.get("out", "preview.png")),
                ),
            }
        if cmd == "probe":
            targets = params.get("targets") or []
            script_name = str(params.get("script") or (targets[0] if targets else "")).strip()
            return {"ok": True, **self.probe(script=script_name)}
        if cmd == "guidance":
            targets = params.get("targets") or []
            topic = str(params.get("topic") or (targets[0] if targets else "")).strip() or None
            return {"ok": True, **self.guidance(topic=topic)}
        if cmd == "sim":
            targets = params.get("targets") or []
            script_name = str(params.get("script") or (targets[0] if targets else "")).strip()
            return {"ok": True, **self.sim(script=script_name)}
        if cmd == "relations":
            targets = params.get("targets") or []
            sub = str(targets[0] if targets else "show").strip().lower()
            fpath = str(params.get("file") or (targets[1] if len(targets) > 1 else "")).strip() or None
            return {"ok": True, **self.relations(action=sub, file=fpath)}
        if cmd == "bom":
            return {"ok": True, **self.bom()}
        if cmd == "dmu":
            targets = params.get("targets") or []
            if targets and str(targets[0]).strip().lower() in (
                "mechanism",
                "study",
                "sensor",
                "rule",
                "run",
                "compare",
                "envelope",
                "report",
                "tool-access",
            ):
                return {"ok": True, **self.dmu_workspace_cmd(targets, params)}
            return {
                "ok": True,
                **self.dmu(
                    diagnose=bool(params.get("diagnose", False)),
                    verify=bool(params.get("verify", False)),
                    infer=bool(params.get("infer", False)),
                    probe=bool(params.get("probe", False)),
                    disassembly=bool(params.get("disassembly", False)),
                    dynamics=bool(params.get("dynamics", False)),
                    joint=int(params["joint"]) if "joint" in params else None,
                    min_gap=float(params.get("min-gap", 0.0)),
                    find_stop=bool(params.get("find-stop", True)),
                    envelope=bool(params.get("envelope", False)),
                    part=params.get("part"),
                    rpm=float(params.get("rpm", 0.0)),
                    torque=float(params.get("torque", 0.0)),
                    gravity=params.get("gravity"),
                    max_step=float(params["max-step"]) if "max-step" in params else None,
                    coupled=params.get("coupled"),
                    grid=int(params.get("grid", 9)),
                ),
            }
        if cmd == "memory":
            targets = params.get("targets") or []
            if not targets:
                raise ValueError("memory 需要子命令: list | search | propose")
            sub = str(targets[0]).strip().lower()
            query = str(params.get("query") or " ".join(str(t) for t in targets[1:])).strip()
            return {
                "ok": True,
                **self.memory(
                    action=sub,
                    query=query,
                    limit=int(params.get("limit", 20)),
                    title=str(params.get("title") or ""),
                    problem=str(params.get("problem") or ""),
                    solution=str(params.get("solution") or ""),
                    tags=params.get("tags"),
                ),
            }
        raise ValueError(f"未知命令: {cmd}")

    def poll(self) -> bool:
        """Process any pending RPC request files in work/.easycad/rpc/. Returns True if any ran."""
        if not self.rpc_dir.is_dir():
            return False
        handled = False
        for entry in sorted(self.rpc_dir.iterdir()):
            match = _REQ_FILE.fullmatch(entry.name)
            if not match:
                continue
            req_id = match.group(1)
            res_tmp = self.rpc_dir / f"res-{req_id}.json.tmp"
            res_path = self.rpc_dir / f"res-{req_id}.json"
            cmd = ""
            try:
                if entry.is_symlink() or not entry.is_file() or entry.stat().st_size > 262_144:
                    raise ValueError("非法 RPC 请求文件")
                req = json.loads(entry.read_bytes())
                cmd = str(req.get("cmd", ""))
                params = req.get("params") or {}
                if not isinstance(params, dict):
                    raise ValueError("params 必须为对象")
                response = self.dispatch(cmd, params)
                encoded = json.dumps(response, ensure_ascii=False, allow_nan=False)
            except Exception as exc:
                err_payload: dict = {"ok": False, "error": str(exc)[-1200:]}
                if cmd in ("build", "check"):
                    try:
                        related = search_memories(self.root, str(exc), limit=3)
                    except Exception:
                        related = []
                    if related:
                        err_payload["related_memories"] = related
                    err_payload["memory_hint"] = (
                        "可运行 easycad memory search 查阅已保存经验；解决问题后可运行 easycad memory propose 向用户询问是否形成记忆。"
                    )
                encoded = json.dumps(err_payload, ensure_ascii=False)
            finally:
                try:
                    entry.unlink()
                except OSError:
                    pass
            res_tmp.write_text(encoded, encoding="utf-8")
            os.replace(res_tmp, res_path)
            handled = True
        return handled
