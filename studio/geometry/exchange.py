"""Unicode STEP round trips for nested assemblies. Keep instance labels, shared defs and colours."""

import re
from pathlib import Path

import numpy as np
from build123d import Color, export_step, import_step


def _hex_to_rgb01(color_hex: str) -> tuple[float, float, float]:
    s = (color_hex or "#91a3b2").strip().lstrip("#")
    if len(s) == 6:
        try:
            return (int(s[0:2], 16) / 255.0, int(s[2:4], 16) / 255.0, int(s[4:6], 16) / 255.0)
        except ValueError:
            pass
    return (0.57, 0.64, 0.70)


def _mat4_to_gp_trsf(mat4: list[float]):
    """Convert row-major 16-float rigid 4x4 matrix (det(R) > 0) to OCCT gp_Trsf, or None if invalid/mirrored."""
    from OCP.gp import gp_Trsf

    if not isinstance(mat4, (list, tuple)) or len(mat4) != 16:
        return None
    m = np.asarray(mat4, dtype=np.float64).reshape(4, 4)
    R = m[:3, :3]
    det = float(np.linalg.det(R))
    if abs(det - 1.0) > 1e-3:
        return None
    if float(np.max(np.abs(R.T @ R - np.eye(3)))) > 1e-3:
        return None
    trsf = gp_Trsf()
    trsf.SetValues(
        float(m[0, 0]), float(m[0, 1]), float(m[0, 2]), float(m[0, 3]),
        float(m[1, 0]), float(m[1, 1]), float(m[1, 2]), float(m[1, 3]),
        float(m[2, 0]), float(m[2, 1]), float(m[2, 2]), float(m[2, 3]),
    )
    return trsf


def export_instanced_step(
    roots: list[dict],
    shapes: dict,
    metadata: dict[str, dict],
    out_path: str | Path = "model.step",
    *,
    def_shapes: dict | None = None,
) -> bool:
    """Export nested XCAF STEP preserving shared PartDef prototypes via NEXT_ASSEMBLY_USAGE_OCCURRENCE.

    Returns True when written via XCAF instanced writer; returns False to fall back to flat export.
    """
    from OCP.gp import gp_Trsf
    from OCP.Quantity import Quantity_Color, Quantity_TOC_RGB
    from OCP.STEPCAFControl import STEPCAFControl_Writer
    from OCP.STEPControl import STEPControl_AsIs
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDocStd import TDocStd_Document
    from OCP.TopLoc import TopLoc_Location
    from OCP.XCAFDoc import XCAFDoc_ColorGen, XCAFDoc_DocumentTool

    if not roots or not shapes:
        return False

    doc = TDocStd_Document(TCollection_ExtendedString("MDTV-XCAF"))
    shape_tool = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    color_tool = XCAFDoc_DocumentTool.ColorTool_s(doc.Main())

    labels: dict[bytes, bytes] = {}
    proto_labels: dict[str, object] = {}
    def_map = def_shapes or {}

    def _tok(text: str) -> str:
        token = f"ECLabel{len(labels):08d}"
        encoded = (text or "Assembly").encode("utf-16-be").hex().upper()
        labels[token.encode()] = b"'\\X2\\" + encoded.encode() + b"\\X0\\'"
        return token

    def _set_name(lbl, text: str) -> None:
        TDataStd_Name.Set_s(lbl, TCollection_ExtendedString(_tok(text)))

    def _set_color(lbl, color_hex: str) -> None:
        r, g, b = _hex_to_rgb01(color_hex)
        color_tool.SetColor(lbl, Quantity_Color(r, g, b, Quantity_TOC_RGB), XCAFDoc_ColorGen)

    def _add_node(node: dict, parent_lbl=None):
        children = node.get("children") or []
        if children:
            asm_lbl = shape_tool.NewShape()
            _set_name(asm_lbl, node.get("label") or "Assembly")
            for ch in children:
                _add_node(ch, asm_lbl)
            if parent_lbl is not None:
                comp = shape_tool.AddComponent(parent_lbl, asm_lbl, TopLoc_Location(gp_Trsf()))
                _set_name(comp, node.get("label") or "Assembly")
            return asm_lbl

        key = node.get("key")
        if key not in shapes:
            return None
        spec = metadata.get(key) or {}
        disp_name = spec.get("label") or key
        color_hex = spec.get("color") or "#91a3b2"
        pdef = spec.get("part_def")
        mirror = spec.get("mirror")
        trsf = _mat4_to_gp_trsf(spec.get("transform")) if (pdef and not mirror and pdef in def_map) else None

        if pdef and trsf is not None:
            proto_lbl = proto_labels.get(pdef)
            if proto_lbl is None:
                raw_def = def_map[pdef]
                raw_wrapped = raw_def.wrapped if hasattr(raw_def, "wrapped") else raw_def
                proto_lbl = shape_tool.AddShape(raw_wrapped, False)
                _set_name(proto_lbl, pdef)
                _set_color(proto_lbl, color_hex)
                proto_labels[pdef] = proto_lbl
            loc = TopLoc_Location(trsf)
            if parent_lbl is not None:
                comp = shape_tool.AddComponent(parent_lbl, proto_lbl, loc)
                _set_name(comp, disp_name)
                return comp
            wrap_lbl = shape_tool.NewShape()
            _set_name(wrap_lbl, disp_name)
            comp = shape_tool.AddComponent(wrap_lbl, proto_lbl, loc)
            _set_name(comp, disp_name)
            return wrap_lbl

        shp = shapes[key]
        raw_wrapped = shp.wrapped if hasattr(shp, "wrapped") else shp
        part_lbl = shape_tool.AddShape(raw_wrapped, False)
        _set_name(part_lbl, disp_name)
        _set_color(part_lbl, color_hex)
        if parent_lbl is not None:
            comp = shape_tool.AddComponent(parent_lbl, part_lbl, TopLoc_Location(gp_Trsf()))
            _set_name(comp, disp_name)
            return comp
        return part_lbl

    if len(roots) == 1:
        _add_node(roots[0], None)
    else:
        top_lbl = shape_tool.NewShape()
        _set_name(top_lbl, "Assembly")
        for r in roots:
            _add_node(r, top_lbl)

    shape_tool.UpdateAssemblies()
    writer = STEPCAFControl_Writer()
    writer.SetNameMode(True)
    writer.SetColorMode(True)
    if not writer.Transfer(doc, STEPControl_AsIs):
        return False
    target = Path(out_path)
    status = writer.Write(str(target))
    if int(status) != 1 or not target.is_file():
        return False
    encoded = re.sub(rb"'(ECLabel[0-9]{8})'", lambda m: labels.get(m[1], m[0]), target.read_bytes())
    target.write_bytes(encoded)
    return True


def export_design(assembly, metadata):
    """Write display names as STEP Unicode strings and colours as XCAF attributes.

    Temporary ASCII names keep non-ASCII labels out of the writer's narrow
    string conversion. Only complete quoted placeholders are substituted.
    """
    labels = {}

    def prepare(node):
        if node.children:
            for child in node.children:
                prepare(child)
            label = node.label or "Assembly"
        elif node.label in metadata:
            spec = metadata[node.label]
            label = spec["label"]
            node.color = Color(spec["color"])
        else:
            return
        token = f"ECLabel{len(labels):08d}"
        node.label = token
        encoded = label.encode("utf-16-be").hex().upper()
        labels[token.encode()] = b"'\\X2\\" + encoded.encode() + b"\\X0\\'"

    prepare(assembly)
    export_step(assembly, "model.step")
    path = Path("model.step")
    encoded = re.sub(rb"'(ECLabel[0-9]{8})'", lambda m: labels.get(m[1], m[0]), path.read_bytes())
    path.write_bytes(encoded)


def read_named_step(path):
    """Keep STEP wide names readable through an importer that strips non-ASCII characters."""
    data = Path(path).read_bytes()
    if b"\\X2\\" not in data:
        return import_step(path)
    names = {}
    tokens = {}

    def alias(match):
        raw = match[1]
        if len(raw) > 32768 or len(raw) % 4:
            return match[0]
        try:
            label = bytes.fromhex(raw.decode("ascii")).decode("utf-16-be")
        except ValueError:
            return match[0]
        if label not in tokens:
            token = f"ECWideName{len(names):08d}"
            tokens[label] = token
            names[token] = label
        return b"'" + tokens[label].encode() + b"'"

    safe = re.sub(rb"'\\X2\\([A-Fa-f0-9]+)\\X0\\'", alias, data)
    if not names:
        return import_step(path)
    temp = Path("read-labels.step")
    temp.write_bytes(safe)
    try:
        root = import_step(temp)
    finally:
        temp.unlink()

    def restore(node):
        if node.label in names:
            node.label = names[node.label]
        for child in node.children:
            restore(child)

    restore(root)
    return root
