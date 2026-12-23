"""On-demand modular CAD & DMU engineering playbooks discoverable via `easycad guidance`.

Inputs: optional topic name.
Outputs: concise, product-agnostic engineering recipes for complex assemblies, Mate Connectors,
robust B-Rep modeling, 4-layer auditing, and DMU closed loops.
Non-goals: hardcoding any specific product, industry template, or mandatory fixed step order.
"""

from __future__ import annotations

PLAYBOOKS: dict[str, dict[str, str]] = {
    "skeleton": {
        "title": "复杂装配模块化工程组织（Skeleton + Parts + Assembly）",
        "summary": "何时将单文件 model.py 拆分为 skeleton.py + parts/<slug>.py + assembly.py，启用单零件缓存与错误隔离。",
        "body": (
            "当装配超过 ~6 个零件、存在左右镜像/重复标准件、或需要多轮局部修改时，优先采用模块化目录：\n"
            "1. skeleton.py：仅放全局关键尺寸、硬点坐标与装配基准常量（纯 Python / math / numpy），作为单一真值源。\n"
            "2. parts/<slug>.py：每个独立零件定义 build() -> define_part(slug, shape, connectors={...}, material=..., role='solid|flexible')。\n"
            "   - 零件在自身最简单的局部坐标系（原点/主轴对齐）建模，不手算世界旋转矩阵。\n"
            "   - 任何对外装配接口（孔轴线、安装平面、球心）都通过 Connector 命名挂出。\n"
            "3. assembly.py：通过 load_part(slug) 加载零件，place(part, key, label, group=[...], mirror='YZ'|'XZ'|'XY') 实例部署，"
            "ground(key) 固定基准件，再用 mate(...) 自动计算精确世界姿态。\n"
            "4. 分批渐进上屏（强交互最佳实践）：切忌把 20+ 个零件全写完才第一次构建！先写完 skeleton.py + 第 1 个核心子装配（3~6 个基础件）与初版 assembly.py，立即运行一次 easycad build 让工程师在三维视口看到基础结构成型，再分 2~3 批追加其余子装配与紧固件（先前零件自动命中 .part_cache 毫秒复用）。\n"
            "收益：工程师可实时看着模型逐层长出；修改单个 parts/<slug>.py 仅重算该零件；若某零件报错，已构建的其余零件仍会先上屏预览。"
        ),
    },
    "mates": {
        "title": "Mate Connector 局部基准与自动装配 / 镜像对称",
        "summary": "用 Connector.coaxial / planar / spherical + place(mirror=...) + mate(...) 彻底消除手算 3D 三角坐标。",
        "body": (
            "核心 API（在 assembly.py 与 model.py 中均已注入）：\n"
            "- Connector(origin=(x,y,z), z_axis=(dx,dy,dz), x_axis=(ux,uy,uz))\n"
            "- Connector.coaxial(shape, near=(x,y,z), axis=(dx,dy,dz), end='center'|'top'|'bottom')\n"
            "- Connector.planar(shape, near=(x,y,z), normal=(nx,ny,nz))\n"
            "- Connector.spherical(shape, near=(x,y,z))\n"
            "- place(part_def, 'arm_l', '左连杆', group=['主机构', '左侧'])\n"
            "- place(part_def, 'arm_r', '右连杆', group=['主机构', '右侧'], mirror='XZ')  # 自动镜像实体与全部 Connector\n"
            "- mate(a, conn_a, b, conn_b, kind='fastened|revolute|slider|cylindrical|ball|planar', offset=0, rotate_deg=0, flip=False, limits=(lo, hi), label='...')\n"
            "- couple(kind='gear|rack_pinion|screw', joint_a=0, joint_b=1, ratio=..., radius_mm=..., pitch_mm=...)\n"
            "要点：零件外形改版时保持命名 Connector 语义不变，原有装配与运动副自动保持；若确需移动硬点，先用 easycad contacts --part KEY 评估邻件影响。"
        ),
    },
    "complex_solids": {
        "title": "复杂 B-Rep 实体稳健构造与微探针验证",
        "summary": "高可靠性处理扫掠、放样、螺旋弹簧、圆角/倒角、薄壁抽壳与布尔运算，减少 OCCT 失败。",
        "body": (
            "1. 先用 easycad probe script.py 在沙箱独立试算高风险局部特征（扫掠/放样/大圆角/螺旋），确认 valid 且包围盒正确后再写入正式零件。\n"
            "2. 扫掠截面法向必须与路径切线正交：Plane(origin=path @ 0, z_dir=path % 0)。\n"
            "3. 布尔切孔或切槽时，刀具实体两端多伸出 1~2 mm 避免共面奇异；圆角/倒角放在主布尔合并之后，半径不超过相邻最短边的 40%。\n"
            "4. 橡胶防尘套、O 型圈、波纹管、衬套等过盈柔性件声明 role='flexible'（或 allow_interference_with=[...]），避免被误报为刚体硬碰撞。\n"
            "5. 遇到反复报错时先用 easycad memory search 查阅已沉淀的建模经验；攻克新坑后用 easycad memory propose 总结复用经验。"
        ),
    },
    "assembly_audit": {
        "title": "四层静态核验、接触影响分析与聚焦视觉自检",
        "summary": "利用分离退让向量、悬空检测、配合闭合核验、contacts 影响分析与 render --focus --ghost-others 快速排错。",
        "body": (
            "1. easycad check 返回四层确定性证据：\n"
            "   - L1 刚体干涉：不仅给 overlap_mm3，还给 penetration_mm 与 separation_mm 退让向量（把 b 沿 separation_mm 移动即可消除重叠），柔性件自动归入 expected_overlaps。\n"
            "   - L2 连通与悬空件：floating_parts 列出未与固定基准连通或孤立漂浮的零件及最近邻距离。\n"
            "   - L3 配合闭合：mate_closure 核验每个声明配合的基准点误差、偏角与真实 B-Rep 间隙。\n"
            "   - L4 CHECKS 目标实测：最小间隙、XYZ 尺寸、孔径、轴心距与冻结件零变动检查。\n"
            "2. 局部修改前先运行 easycad contacts --part KEY 查看邻件、声明运动副及共享 part_def 的兄弟实例。\n"
            "3. 视觉自检：用 easycad render --views iso,front,right,top --overlaps 看全局，用 easycad render --focus KEY --ghost-others 局部放大核对关键接口。"
        ),
    },
    "dmu_loop": {
        "title": "自动化 DMU 闭环与多自由度耦合验证",
        "summary": "自由度诊断、单/多自由度耦合运动试动、全行程扫掠撞停与自主定位修复。",
        "body": (
            "1. 运动学自检：easycad dmu --diagnose 检查自由度 (DOF)、过约束数、闭链零位残差与奇异死点。\n"
            "2. 单/多自由度耦合试动：\n"
            "   - 单副行程抽检：easycad drive --joint 0 --sweep --steps 9 --clearance partA:partB\n"
            "   - 多自由度耦合姿态（如轮跳+转向）：easycad drive --drivers 0:15,1:20（闭链过约束排障可加 --graceful 查看 degraded_joints）。\n"
            "3. 全行程防漏检扫掠 / 撞停 / 拆装 / 动力学：在用户要求或确认后调用 easycad dmu --verify --find-stop --envelope --disassembly --dynamics，或用 easycad sim script.py 自定义 Exudyn/CasADi/Coal 仿真。\n"
            "4. 发现碰撞或干涉时，结合 separation_mm、撞停姿态角与包络间隙定位具体零件尺寸并局部修正，严禁静默删减约束或缩小目标行程。"
        ),
    },
}


def list_playbooks() -> list[dict[str, str]]:
    return [
        {"topic": topic, "title": info["title"], "summary": info["summary"]}
        for topic, info in PLAYBOOKS.items()
    ]


def get_playbook(topic: str) -> dict[str, str]:
    key = topic.strip().lower()
    if key not in PLAYBOOKS:
        raise ValueError(f"未知建模指南主题: {topic}；可选: {', '.join(PLAYBOOKS)}")
    info = PLAYBOOKS[key]
    return {"topic": key, "title": info["title"], "summary": info["summary"], "body": info["body"]}
