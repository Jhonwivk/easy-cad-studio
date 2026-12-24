"""Crank short shaft (曲柄短轴, nominal Ø16 mm)."""

from build123d import Align, BuildPart, Cylinder, Locations, chamfer
import skeleton as sk


def build():
    r_shaft = sk.D_SHAFT / 2.0  # 8.0 mm
    h_shaft = sk.Z_SHAFT_TOP - sk.Z_SHAFT_BOT  # 34.0 mm (-25.5 .. +8.5)
    h_shoulder = sk.Z_CRANK_BOT - sk.Z_SHAFT_SHOULDER_BOT  # 1.95 mm (-1.95 .. 0.0)

    with BuildPart() as sh:
        # Main Ø16 mm shaft from Z = -25.5 to Z = +8.5
        with Locations((0.0, 0.0, sk.Z_SHAFT_BOT)):
            Cylinder(
                radius=r_shaft,
                height=h_shaft,
                align=(Align.CENTER, Align.CENTER, Align.MIN),
            )
        # Axial locating shoulder Ø20 mm directly under crank disc (Z = -1.95 .. 0.0)
        # Sits 0.05 mm above upper bearing inner race (Z = -2.0, OD = 21.0 mm)
        with Locations((0.0, 0.0, sk.Z_SHAFT_SHOULDER_BOT)):
            Cylinder(
                radius=10.0,
                height=h_shoulder,
                align=(Align.CENTER, Align.CENTER, Align.MIN),
            )
        # Chamfer top and bottom shaft ends
        end_edges = sh.edges().filter_by(
            lambda e: abs(e.center().Z - sk.Z_SHAFT_TOP) < 0.01
            or abs(e.center().Z - sk.Z_SHAFT_BOT) < 0.01
        )
        chamfer(end_edges, length=0.6)

    connectors = {
        "axis": Connector((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
        "crank_mount": Connector((0.0, 0.0, sk.Z_CRANK_BOT), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
    }
    return define_part(
        "crank_shaft",
        sh.part,
        connectors=connectors,
        material="steel",
        color="#9aa5b4",
    )
