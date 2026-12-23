"""Evaluate a model or import a STEP in the isolated worker. Emit geometry only."""

import inspect
import json
import re
from pathlib import Path

from build123d import Compound, Shape, export_step, import_step
from OCP.BinTools import BinTools
from OCP.TopoDS import TopoDS_Shape

from studio.assembly.connectors import AssemblyBuilder, Connector, PartDef, define_part

from .exchange import export_design, export_instanced_step, read_named_step
from .materials import DEFAULT_MATERIAL_ID, resolve_material
from .mesh import build_part_prototype, emit_rigid_instance, mesh, part_fingerprint, save

shapes = {}
parts = []
paths = {}
original_roots = []
_part_prototypes = {}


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


def show(
    key,
    shape,
    label=None,
    color="#91a3b2",
    *,
    group=None,
    role="solid",
    material=None,
    connectors=None,
    part_def=None,
    mirror=None,
    transform=None,
    allow_interference_with=None,
    _proto=None,
):
    if not isinstance(key, str) or not re.fullmatch("[A-Za-z][A-Za-z0-9_-]{0,79}", key) or key in shapes:
        raise ValueError(f"零件标识需唯一，采用英文、数字、横线或下划线 {key}")
    if role not in ("solid", "flexible", "reference"):
        raise ValueError("role 仅支持 solid、flexible 或 reference")
    if role in ("solid", "flexible"):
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
    if _proto is not None and transform is not None and not mirror:
        diameters, fp = emit_rigid_instance(_proto, transform, shape, f"p-{key}.json")
    else:
        diameters = mesh(shape, f"p-{key}.json")
        fp = part_fingerprint(shape)
    shapes[key] = shape
    bodies = shape.solids()
    entry = dict(
        key=key,
        label=str(label or key),
        color=color,
        material=material_id,
        role=role,
        lo=list(box.min),
        hi=list(box.max),
        volume=fp["volume"] if bodies else sum(abs(b.volume) for b in bodies),
        diameters=diameters,
        solids=len(bodies),
        fingerprint=fp,
        topology=2,
    )
    if _proto is not None and transform is not None and not mirror:
        entry["mesh_ref"] = _proto["mesh_ref"]
    if connectors:
        entry["connectors"] = {
            k: (v.to_dict() if isinstance(v, Connector) else v) for k, v in connectors.items()
        }
    if part_def:
        entry["part_def"] = str(part_def)
    if mirror:
        entry["mirror"] = str(mirror)
    if transform is not None:
        entry["transform"] = [round(float(x), 8) for x in transform]
    if allow_interference_with:
        entry["allow_interference_with"] = [str(k) for k in allow_interference_with]
    parts.append(entry)
    save("state.json", dict(parts=parts, roots=output_tree(), pairs=[], complete=False))
    return shape


def _rigid_invariant_signature(part) -> tuple | None:
    """Rigid-motion-invariant geometric signature for grouping identical repeated STEP instances."""
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    bodies = part.solids()
    if not bodies:
        return None
    vprops = GProp_GProps()
    BRepGProp.VolumeProperties_s(part.wrapped, vprops)
    vol = abs(float(vprops.Mass()))
    try:
        moments = sorted(round(float(m), 1) for m in vprops.PrincipalProperties().Moments())
    except Exception:
        moments = [0.0, 0.0, 0.0]
    sprops = GProp_GProps()
    BRepGProp.SurfaceProperties_s(part.wrapped, sprops)
    area = abs(float(sprops.Mass()))
    return (
        len(bodies),
        len(part.faces()),
        len(part.edges()),
        round(vol, 2),
        round(area, 2),
        tuple(moments),
    )


def open_viewer_step():
    from build123d import Location

    root = read_named_step("../view.step")
    def_sig_map: dict[tuple, str] = {}
    def_counts: dict[str, int] = {}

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
        sig = _rigid_invariant_signature(part)
        part_def_id = None
        if sig is not None:
            part_def_id = def_sig_map.get(sig)
            if part_def_id is None:
                part_def_id = f"def_{len(def_sig_map) + 1}"
                def_sig_map[sig] = part_def_id
            def_counts[part_def_id] = def_counts.get(part_def_id, 0) + 1
        entry = dict(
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
        if part_def_id is not None:
            entry["part_def"] = part_def_id
        parts.append(entry)
        return dict(key=key, children=[])

    # import_step adds a synthetic wrapper for independent roots. Preserve
    # those as a forest so no artificial assembly can ever be selected.
    tree = visit(root, Location(), "node1")
    if not tree:
        raise ValueError("文件中没有可显示的面或实体")
    for p in parts:
        pdef = p.get("part_def")
        if pdef:
            p["instance_count"] = def_counts.get(pdef, 1)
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
    skip_step = False
    if settings.is_file():
        design_cfg = json.loads(settings.read_bytes())
        original_roots.extend(design_cfg.get("roots") or [])
        skip_step = bool(design_cfg.get("skip_step"))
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
    builder = AssemblyBuilder()
    cache_stats = {"hits": 0, "misses": 0}
    loaded_defs: dict[str, PartDef] = {}
    skeleton_ns: dict = {"Connector": Connector, "define_part": define_part}
    skeleton_file = Path("../skeleton.py")
    if skeleton_file.is_file():
        exec(compile(skeleton_file.read_text(), "skeleton.py", "exec"), skeleton_ns)

    def _emit_builder_parts(active_builder: AssemblyBuilder):
        if not active_builder.instances:
            return None
        resolved = active_builder.resolve()
        # Count non-mirrored occurrences per PartDef so shared definitions (>=2 instances) tessellate only ONCE
        rigid_def_counts: dict[str, int] = {}
        for inst in resolved["instances"].values():
            if not inst.mirror and inst.role in ("solid", "flexible"):
                slug = inst.part_def.slug
                rigid_def_counts[slug] = rigid_def_counts.get(slug, 0) + 1

        for key, inst in resolved["instances"].items():
            if key in shapes:
                continue
            mat4 = resolved["transforms"][key]
            world_conns = {}
            if inst.connectors:
                import numpy as np

                mat_np = np.asarray(mat4, dtype=np.float64).reshape(4, 4)
                world_conns = {cname: c.transformed(mat_np).to_dict() for cname, c in inst.connectors.items()}
            slug = inst.part_def.slug
            proto = None
            if not inst.mirror and rigid_def_counts.get(slug, 0) >= 2:
                proto = _part_prototypes.get(slug)
                if proto is None:
                    proto = build_part_prototype(inst.part_def.shape, slug)
                    _part_prototypes[slug] = proto
            show(
                key,
                resolved["shapes"][key],
                inst.label,
                inst.color,
                group=inst.group,
                role=inst.role,
                material=inst.material,
                connectors=world_conns,
                part_def=slug,
                mirror=inst.mirror,
                transform=mat4,
                allow_interference_with=inst.allow_interference_with,
                _proto=proto,
            )
        return resolved

    def load_part(slug: str) -> PartDef:
        if slug in loaded_defs:
            return loaded_defs[slug]
        if not isinstance(slug, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,79}", slug):
            raise ValueError(f"零件模块名无效: {slug}")
        cached_brep = Path(f"../part_cache/{slug}.brep")
        cached_meta = Path(f"../part_cache/{slug}.meta.json")
        if cached_brep.is_file() and cached_meta.is_file():
            raw = TopoDS_Shape()
            if BinTools.Read_s(raw, str(cached_brep)) and not raw.IsNull():
                meta = json.loads(cached_meta.read_bytes())
                conns = {
                    k: Connector.from_dict(v) for k, v in (meta.get("connectors") or {}).items()
                }
                pdef = PartDef(
                    slug=slug,
                    shape=Compound.cast(raw),
                    connectors=conns,
                    material=meta.get("material"),
                    color=meta.get("color", "#91a3b2"),
                    role=meta.get("role", "solid"),
                    allow_interference_with=list(meta.get("allow_interference_with") or []),
                )
                loaded_defs[slug] = pdef
                cache_stats["hits"] += 1
                return pdef

        part_file = Path(f"../parts/{slug}.py")
        if not part_file.is_file():
            raise FileNotFoundError(f"找不到零件模块 parts/{slug}.py")
        part_ns = {
            **{k: v for k, v in skeleton_ns.items() if not k.startswith("__")},
            "Connector": Connector,
            "PartDef": PartDef,
            "define_part": define_part,
            "__name__": f"parts.{slug}",
        }
        try:
            exec(compile(part_file.read_text(), f"parts/{slug}.py", "exec"), part_ns)
            pdef = part_ns.get("PART")
            if pdef is None and callable(part_ns.get("build")):
                pdef = part_ns["build"]()
            if isinstance(pdef, Shape):
                pdef = define_part(slug, pdef)
            if not isinstance(pdef, PartDef):
                raise ValueError(f"parts/{slug}.py 须定义 PART = define_part(...) 或 build() 返回 PartDef/Shape")
        except Exception:
            # Flush already-placed valid parts so the engineer still sees partial assembly progress!
            try:
                _emit_builder_parts(builder)
            except Exception:
                pass
            raise

        cache_dir = Path(".cache")
        cache_dir.mkdir(exist_ok=True)
        BinTools.Write_s(pdef.shape.wrapped, str(cache_dir / f"{slug}.brep"))
        save(
            f".cache/{slug}.meta.json",
            {
                "slug": pdef.slug,
                "connectors": {k: v.to_dict() for k, v in pdef.connectors.items()},
                "material": pdef.material,
                "color": pdef.color,
                "role": pdef.role,
                "allow_interference_with": pdef.allow_interference_with,
            },
        )
        loaded_defs[slug] = pdef
        cache_stats["misses"] += 1
        return pdef

    ns = {
        **{k: v for k, v in skeleton_ns.items() if not k.startswith("__")},
        "show": show,
        "Connector": Connector,
        "PartDef": PartDef,
        "AssemblyBuilder": AssemblyBuilder,
        "define_part": define_part,
        "load_part": load_part,
        "place": builder.place,
        "ground": builder.ground,
        "mate": builder.mate,
        "couple": builder.couple,
        "__name__": "__main__",
    }
    asm_file = Path("../assembly.py")
    if asm_file.is_file():
        exec(compile(asm_file.read_text(), "assembly.py", "exec"), ns)
    else:
        exec(compile(Path("../model.py").read_text(), "model.py", "exec"), ns)

    resolved_builder = _emit_builder_parts(builder) if builder.instances else None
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
        raise ValueError("没有实体。可调用 show('body', shape)、place()/mate()，或返回 result / build()。")
    if inspect_pair is not None:
        for i, a in enumerate(shapes):
            for b in list(shapes)[:i]:
                pairs.append(inspect_pair(shapes, b, a, len(pairs), True))
    roots = output_tree()
    expected_solids = sum(p["solids"] for p in parts if p.get("role", "solid") in ("solid", "flexible"))
    if skip_step:
        exchange = dict(expected=expected_solids, read=expected_solids, valid=True, deferred=True)
    else:
        meta_map = {part["key"]: part for part in parts}
        # Use XCAF instanced STEP writer whenever shared PartDefs exist with rigid transforms
        shared_def_counts: dict[str, int] = {}
        for p in parts:
            pd = p.get("part_def")
            if pd and not p.get("mirror") and p.get("transform"):
                shared_def_counts[pd] = shared_def_counts.get(pd, 0) + 1
        has_shared_defs = any(c >= 2 for c in shared_def_counts.values())
        def_shape_map = {slug: pd.shape for slug, pd in loaded_defs.items()}
        if builder.instances:
            for inst in builder.instances.values():
                if inst.part_def.slug not in def_shape_map:
                    def_shape_map[inst.part_def.slug] = inst.part_def.shape
        wrote_instanced = False
        if has_shared_defs and def_shape_map:
            try:
                wrote_instanced = export_instanced_step(
                    roots,
                    shapes,
                    meta_map,
                    "model.step",
                    def_shapes=def_shape_map,
                )
            except Exception:
                wrote_instanced = False
        if not wrote_instanced:
            products = [assembly_shape(node) for node in roots]
            assembly = products[0] if len(products) == 1 else Compound(children=products)
            if settings.is_file():
                export_design(assembly, meta_map)
            else:
                export_step(assembly, "model.step")
        loaded = import_step("model.step")
        exchange = dict(
            expected=expected_solids,
            read=len(loaded.solids()),
            valid=loaded.is_valid,
        )
    report = dict(parts=parts, roots=roots, pairs=pairs, exchange=exchange, complete=True)
    if asm_file.is_file() or cache_stats["hits"] or cache_stats["misses"]:
        report["cache_stats"] = cache_stats
    if resolved_builder is not None:
        report["mate_specs"] = resolved_builder["mate_specs"]
        merged_def = dict(resolved_builder["assembly"])
        if isinstance(ns.get("ASSEMBLY"), dict):
            extra = ns["ASSEMBLY"]
            merged_def["grounded"] = list(dict.fromkeys([*merged_def.get("grounded", []), *extra.get("grounded", [])]))
            merged_def["joints"] = [*merged_def.get("joints", []), *extra.get("joints", [])]
            merged_def["constraints"] = [*merged_def.get("constraints", []), *extra.get("constraints", [])]
            if extra.get("couplings"):
                merged_def["couplings"] = [*merged_def.get("couplings", []), *extra.get("couplings", [])]
        report["definition"] = json.loads(json.dumps(merged_def, allow_nan=False))
    elif "ASSEMBLY" in ns:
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
