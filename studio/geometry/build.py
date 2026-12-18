"""Evaluate a model or import a STEP in the isolated worker. Emit geometry only."""

import inspect
import json
import re
from pathlib import Path

from build123d import Compound, Shape, export_step, import_step

from .exchange import export_design, read_named_step
from .materials import DEFAULT_MATERIAL_ID, resolve_material
from .mesh import mesh, part_fingerprint, save

shapes = {}
parts = []
paths = {}
original_roots = []


def output_tree():
    # Preserve the input occurrence paths for existing leaves. New shapes are
    # siblings unless the author assigned a group path when publishing them.
    remaining = {p["key"]: p for p in parts}

    def keep(node):
        if not node["children"]:
            if node["key"] in remaining and node["key"] not in paths:
                remaining.pop(node["key"])
                return node
            return None
        children = [result for child in node["children"] if (result := keep(child))]
        return {**node, "children": children} if children else None

    roots = [result for root in original_roots if (result := keep(root))]
    if len(roots) == 1 and roots[0]["children"]:
        container = roots[0]["children"]
    else:
        container = roots
    branches = {}
    keys = set()

    def remember(nodes):
        for node in nodes:
            keys.add(node["key"])
            remember(node["children"])

    remember(roots)
    serial = 0
    for key in remaining:
        target = container
        path = ()
        for name in paths.get(key, ()):
            path += (name,)
            if path not in branches:
                serial += 1
                while f"@group{serial}" in keys:
                    serial += 1
                branches[path] = dict(key=f"@group{serial}", label=name, children=[])
                target.append(branches[path])
            target = branches[path]["children"]
        target.append(dict(key=key, children=[]))
    if len(roots) > 1 and len(original_roots) <= 1:
        return [dict(key="@root", label="装配", children=roots)]
    return roots


def assembly_shape(node):
    if not node["children"]:
        return shapes[node["key"]]
    return Compound(label=node["label"], children=[assembly_shape(child) for child in node["children"]])


def show(key, shape, label=None, color="#91a3b2", *, group=None, role="solid", material=None):
    if not isinstance(key, str) or not re.fullmatch("[A-Za-z][A-Za-z0-9_-]{0,79}", key) or key in shapes:
        raise ValueError(f"零件标识需唯一，采用英文、数字、横线或下划线 {key}")
    if role not in ("solid", "reference"):
        raise ValueError("role 仅支持 solid 或 reference")
    if role == "solid":
        if not isinstance(shape, Shape) or not shape.solids() or not shape.is_valid:
            raise ValueError(f"{key} 未生成有效实体")
    else:
        if not isinstance(shape, Shape) or not shape.faces():
            raise ValueError(f"{key} 参考几何缺少可显示的面")
    preset = resolve_material(material)
    material_id = preset["id"]
    if material is not None and color == "#91a3b2":
        color = preset["color"]
    if not isinstance(color, str) or not re.fullmatch("#[a-fA-F0-9]{6}", color):
        raise ValueError("颜色应为 #rrggbb")
    if group:
        paths[key] = [group] if isinstance(group, str) else list(group)
    box = shape.bounding_box()
    shape.label = key
    diameters = mesh(shape, f"p-{key}.json")
    shapes[key] = shape
    bodies = shape.solids()
    parts.append(
        dict(
            key=key,
            label=str(label or key),
            color=color,
            material=material_id,
            role=role,
            lo=list(box.min),
            hi=list(box.max),
            volume=sum(abs(b.volume) for b in bodies),
            diameters=diameters,
            solids=len(bodies),
            fingerprint=part_fingerprint(shape),
            topology=2,
        )
    )
    save("state.json", dict(parts=parts, roots=output_tree(), pairs=[], complete=False))
    return shape


def open_viewer_step():
    from build123d import Location

    root = read_named_step("../view.step")

    def visit(node, parent, address):
        if node.children:
            children = []
            for i, child in enumerate(node.children):
                item = visit(child, parent * node.location, f"{address}-{i + 1}")
                if item:
                    children.append(item)
            if not children:
                return None
            return dict(key=address, label=node.label or "装配", children=children)
        part = node.moved(parent)
        if not part.faces():
            return None
        key = f"part{len(parts) + 1}"
        color = "#899cae"
        if node.color:
            rgb = list(node.color)[:3]
            if max(rgb) - min(rgb) > 0.03 or min(rgb) < 0.82:
                color = "#" + "".join(f"{min(255, max(0, round(x * 255))):02x}" for x in rgb)
        diameters = mesh(part, f"p-{key}.json")
        box = part.bounding_box()
        bodies = part.solids()
        parts.append(
            dict(
                key=key,
                label=node.label or f"零件 {len(parts) + 1}",
                color=color,
                material=DEFAULT_MATERIAL_ID,
                role="solid" if bodies else "reference",
                lo=list(box.min),
                hi=list(box.max),
                solids=len(bodies),
                volume=sum(abs(b.volume) for b in bodies),
                diameters=diameters,
                fingerprint=part_fingerprint(part),
            )
        )
        return dict(key=key, children=[])

    # import_step adds a synthetic wrapper for independent roots. Preserve
    # those as a forest so no artificial assembly can ever be selected.
    tree = visit(root, Location(), "node1")
    if not tree:
        raise ValueError("文件中没有可显示的面或实体")
    roots = [tree]
    if root.children:
        from OCP.STEPControl import STEPControl_Reader

        reader = STEPControl_Reader()
        reader.ReadFile("../view.step")
        if reader.NbRootsForTransfer() > 1:
            roots = tree["children"]
    save("report.json", dict(parts=parts, roots=roots, complete=True))


def build(inspect_pair=None):
    settings = Path("../design.json")
    if settings.is_file():
        original_roots.extend(json.loads(settings.read_bytes())["roots"])
    pairs = []
    if Path("../view.step").is_file():
        open_viewer_step()
        return
    if Path("../snapshot.step").is_file():
        # Legacy revisions: index their archived STEP without rerunning any design code.
        parts_from_step = import_step("../snapshot.step").children
        counts = {}
        for child in parts_from_step:
            if not re.fullmatch("[A-Za-z][A-Za-z0-9_-]{0,79}", child.label) or child.label in counts:
                raise ValueError("已存 STEP 零件标识无法匹配")
            mesh(child, f"p-{child.label}.json")
            counts[child.label] = len(child.solids())
        save("report.json", counts)
        return
    ns = {"show": show, "__name__": "__main__"}
    exec(compile(Path("../model.py").read_text(), "model.py", "exec"), ns)
    if not shapes:
        result = ns.get("result")
        if result is None and callable(ns.get("build")):
            params = {
                k: v.get("value") if isinstance(v, dict) else v for k, v in ns.get("PARAMS", {}).items()
            }
            result = ns["build"](params) if inspect.signature(ns["build"]).parameters else ns["build"]()
        if isinstance(result, dict):
            for key, part in result.items():
                show(key, part)
        elif result is not None:
            show("body", result, getattr(result, "label", None) or "主体")
    if not shapes:
        raise ValueError("没有实体。可调用 show('body', shape)，或返回 result / build()。")
    if inspect_pair is not None:
        for i, a in enumerate(shapes):
            for b in list(shapes)[:i]:
                pairs.append(inspect_pair(shapes, b, a, len(pairs), True))
    roots = output_tree()
    products = [assembly_shape(node) for node in roots]
    assembly = products[0] if len(products) == 1 else Compound(children=products)
    if settings.is_file():
        export_design(assembly, {part["key"]: part for part in parts})
    else:
        export_step(assembly, "model.step")
    loaded = import_step("model.step")
    exchange = dict(
        expected=sum(p["solids"] for p in parts if p.get("role", "solid") == "solid"),
        read=len(loaded.solids()),
        valid=loaded.is_valid,
    )
    report = dict(parts=parts, roots=roots, pairs=pairs, exchange=exchange, complete=True)
    if "ASSEMBLY" in ns:
        try:
            report["definition"] = json.loads(json.dumps(ns["ASSEMBLY"], allow_nan=False))
        except (ValueError, TypeError):
            report["definition"] = None
    if "CHECKS" in ns:
        try:
            report["requirements"] = json.loads(json.dumps(ns["CHECKS"], allow_nan=False))
        except (ValueError, TypeError, OverflowError):
            report["requirements"] = None
    save("report.json", report)
