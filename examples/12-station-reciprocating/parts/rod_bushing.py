"""Bronze connecting-rod bushing (连杆衬套, OD=14.0 mm, ID=10.10 mm, H=6.0 mm)."""

from build123d import Align, BuildPart, Cylinder, Locations, Mode, chamfer
import skeleton as sk


def build():
    r_out = sk.D_BUSHING_OD / 2.0   # 7.00 mm
    r_in = sk.D_BUSHING_ID / 2.0    # 5.05 mm (0.05 mm radial running clearance to Ø10 pin)
    h = sk.T_ROD                     # 6.00 mm (centered at Z=0 -> [-3, +3])

    with BuildPart() as bsh:
        Cylinder(radius=r_out, height=h, align=(Align.CENTER, Align.CENTER, Align.CENTER))
        Cylinder(
            radius=r_in,
            height=h + 1.0,
            align=(Align.CENTER, Align.CENTER, Align.CENTER),
            mode=Mode.SUBTRACT,
        )
        end_edges = bsh.edges().filter_by(lambda e: abs(abs(e.center().Z) - h / 2.0) < 0.01)
        chamfer(end_edges, length=0.25)

    connectors = {
        "center": Connector((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
    }
    return define_part(
        "rod_bushing",
        bsh.part,
        connectors=connectors,
        material="brass",
        color="#d4a84f",
    )
