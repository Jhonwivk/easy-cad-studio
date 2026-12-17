"""Unicode STEP round trips for nested assemblies. Keep instance labels and colours."""

import re
from pathlib import Path

from build123d import Color, export_step, import_step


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
