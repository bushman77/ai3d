"""Reusable, deterministic industrial detail recipes in local Z-up metres."""
import math

PALETTE = {
    "steel": [0.22, 0.26, 0.30, 1],
    "trim": [0.10, 0.13, 0.16, 1],
    "panel": [0.36, 0.40, 0.43, 1],
    "rubber": [0.055, 0.065, 0.075, 1],
    "hazard": [0.72, 0.39, 0.045, 1],
    "light": [0.30, 0.78, 0.90, 1],
}


def box(name, size, position, finish="steel", **extra):
    return dict(id=name, kind="box", size=size, position=position,
                color=PALETTE[finish], **extra)


def cylinder(name, radius, height, position, finish="steel", **extra):
    return dict(id=name, kind="cylinder", radius=radius, height=height,
                position=position, color=PALETTE[finish], **extra)


def lamp(name, size, position):
    return box(name, size, position, "light", emission=2.0)


def hvac():
    parts = [
        box("mount", [2.4, 1.7, .16], [0, 0, 0], "trim"),
        box("housing", [2.2, 1.5, .88], [0, 0, .16], "steel"),
        box("top", [2.28, 1.58, .08], [0, 0, 1.04], "panel"),
        box("grille", [1.9, .05, .62], [0, -.77, .29], "rubber"),
    ]
    for i in range(7):
        parts.append(box(f"louver_{i}", [1.82, .10, .045],
                         [0, -.82, .33 + i*.085], "panel"))
    for x, label in [(-.58, "a"), (.58, "b")]:
        parts.extend([
            cylinder(f"fan_{label}", .44, .10, [x, 0, 1.12], "trim"),
            cylinder(f"hub_{label}", .12, .05, [x, 0, 1.22], "panel"),
        ])
        for i in range(5):
            parts.append(box(f"fan_{label}_bar_{i}", [.70, .025, .025],
                             [x, (i-2)*.13, 1.22], "panel"))
    return parts


def cabinet():
    parts = [
        box("backplate", [.94, .10, 1.16], [0, 0, 0], "trim"),
        box("housing", [.82, .30, 1.02], [0, -.19, .07], "steel"),
        box("door", [.73, .045, .92], [0, -.36, .12], "panel"),
        box("display", [.36, .025, .20], [-.10, -.39, .73], "rubber"),
        lamp("status", [.26, .025, .055], [-.10, -.41, .80]),
        box("handle", [.055, .08, .21], [.24, -.41, .42], "trim"),
        cylinder("conduit_a", .045, .78, [-.20, -.12, 1.12], "trim"),
        cylinder("conduit_b", .045, .78, [.20, -.12, 1.12], "trim"),
    ]
    for i in range(4):
        parts.append(box(f"slot_{i}", [.40, .025, .035],
                         [0, -.39, .22 + i*.075], "rubber"))
    for x, label in [(-.20, "a"), (.20, "b")]:
        parts.append(box(f"clamp_{label}", [.15, .14, .075],
                         [x, -.12, 1.63], "panel"))
    return parts


def column():
    return [
        box("foot", [.84, .78, .20], [0, 0, 0], "trim"),
        box("upright", [.52, .48, 4.10], [0, 0, .20]),
        box("face", [.32, .08, 3.82], [0, -.26, .34], "panel"),
        box("head", [.80, .72, .20], [0, 0, 4.10], "trim"),
        box("lower_band", [.62, .58, .14], [0, 0, .55], "trim"),
        box("upper_band", [.62, .58, .14], [0, 0, 3.76], "trim"),
    ]


def canopy():
    return [
        box("beam", [3.10, 1.48, .20], [0, -.72, 2.95], "trim"),
        box("cap", [3.20, 1.58, .10], [0, -.72, 3.15], "panel"),
        box("left_bracket", [.20, .25, .60], [-1.42, -.15, 2.35]),
        box("right_bracket", [.20, .25, .60], [1.42, -.15, 2.35]),
        lamp("downlight_a", [.54, .16, .035], [-.84, -.88, 2.915]),
        lamp("downlight_b", [.54, .16, .035], [.84, -.88, 2.915]),
    ]


def sign(label):
    return [
        box("back", [3.05, .13, .52], [0, 0, 0], "trim"),
        box("face", [2.92, .035, .42], [0, -.078, .05], "rubber"),
        dict(id="letters", kind="text", text=label, size=[2.72, .26],
             position=[0, -.101, .13], color=PALETTE["light"], emission=1.5),
    ]


def exhaust():
    return [
        box("base", [.76, .76, .14], [0, 0, 0], "trim"),
        cylinder("stack", .25, .94, [0, 0, .14]),
        cylinder("collar", .31, .10, [0, 0, .89], "panel"),
        cylinder("cap", .34, .08, [0, 0, 1.08], "trim"),
    ]


def ramp():
    return [
        dict(id="slope", kind="wedge", size=[2.00, 1.20, .20],
             position=[0, -.60, 0], color=PALETTE["panel"]),
        box("left_edge", [.08, 1.20, .025], [-.96, -.60, 0], "hazard"),
        box("right_edge", [.08, 1.20, .025], [.96, -.60, 0], "hazard"),
    ]


def cargo_crate():
    parts = [box("body", [1.55, 1.15, .93], [0, 0, .08], "steel"),
             box("base", [1.66, 1.25, .12], [0, 0, 0], "trim"),
             box("lid", [1.66, 1.25, .12], [0, 0, 1.01], "panel")]
    for i, x in enumerate([-.67, .67]):
        parts.append(box(f"brace_{i}", [.12, 1.24, .92], [x, 0, .10], "trim"))
    parts.append(box("label", [.44, .025, .14], [0, -.59, .67], "hazard"))
    return parts


def transformer():
    parts = [box("plinth", [1.7, 1.4, .18], [0, 0, 0], "trim"),
             box("body", [1.35, 1.0, 1.18], [0, 0, .18]),
             box("cap", [1.5, 1.15, .10], [0, 0, 1.36], "panel")]
    for i in range(6):
        parts.append(box(f"fin_{i}", [.11, .28, .87],
                         [(i-2.5)*.22, -.61, .30], "panel"))
    for i, x in enumerate([-.42, 0, .42]):
        parts.append(cylinder(f"insulator_{i}", .13, .42, [x, 0, 1.46], "rubber"))
        parts.append(cylinder(f"terminal_{i}", .075, .12, [x, 0, 1.88], "panel"))
    return parts


def antenna():
    return [box("mount", [.75, .75, .16], [0, 0, 0], "trim"),
            cylinder("mast", .09, 2.15, [0, 0, .16], "panel"),
            box("crossbar", [1.2, .12, .12], [0, 0, 1.82], "steel"),
            box("array_a", [.25, .15, .80], [-.53, 0, 1.46], "panel"),
            box("array_b", [.25, .15, .80], [.53, 0, 1.46], "panel"),
            lamp("beacon", [.12, .12, .13], [0, 0, 2.31])]


def reception_desk():
    return [box("base", [2.3,.72,.12], [0,0,0], "trim"),
            box("body", [2.15,.65,.92], [0,0,.12]),
            box("top", [2.4,.86,.10], [0,0,1.04], "panel"),
            box("front", [1.85,.04,.64], [0,-.35,.26], "trim"),
            lamp("status", [1.2,.025,.06], [0,-.38,.75]),
            box("monitor_stand", [.20,.23,.24], [.65,.10,1.14], "trim"),
            box("monitor", [.60,.12,.38], [.65,.10,1.38], "trim"),
            lamp("screen", [.52,.025,.29], [.65,.171,1.42])]


def storage_rack():
    parts = [box(f"post_{i}", [.10,.10,2.55], [x,y,0], "trim")
             for i,(x,y) in enumerate([(-.9,-.38),(.9,-.38),(-.9,.38),(.9,.38)])]
    for i,z in enumerate([.12,.94,1.76]):
        parts.append(box(f"shelf_{i}", [1.90,.86,.10], [0,0,z], "panel"))
        for j,x in enumerate([-.46,.46]):
            parts.append(box(f"bin_{i}_{j}", [.72,.66,.52], [x,0,z+.10], "steel"))
    return parts


def workbench():
    return [box("leg_a", [.12,.65,.88], [-.86,0,0], "trim"),
            box("leg_b", [.12,.65,.88], [.86,0,0], "trim"),
            box("top", [1.95,.82,.12], [0,0,.88], "panel"),
            box("instrument", [.60,.35,.40], [-.48,.10,1.0], "steel"),
            lamp("readout", [.42,.025,.16], [-.48,-.09,1.12]),
            box("drawer", [.66,.68,.55], [.48,0,.26], "steel")]


def bunk():
    return [box("base", [1.1,2.12,.36], [0,0,0], "trim"),
            box("mattress", [.98,2.0,.18], [0,0,.36], "panel"),
            box("pillow", [.76,.39,.10], [0,.72,.54], "steel"),
            box("headboard", [1.1,.12,.85], [0,1.01,0], "steel")]


RECIPES = {"reception_desk": reception_desk, "storage_rack": storage_rack,
           "workbench": workbench, "bunk": bunk, "cargo_crate": cargo_crate, "transformer": transformer, "antenna": antenna, "hvac": hvac, "cabinet": cabinet, "column": column,
           "canopy": canopy, "exhaust": exhaust, "ramp": ramp}


def expand(parts):
    """Expand recipes into ordinary blueprint parts; local front is -Y."""
    result = []
    for p in parts:
        if not isinstance(p, dict) or p.get("kind") != "detail":
            result.append(p)
            continue
        ident = p.get("id")
        name = p.get("detail")
        pos = p.get("position")
        yaw = p.get("yaw_deg", 0)
        if (not isinstance(ident, str) or not ident or len(ident) > 40
                or not isinstance(pos, list) or len(pos) != 3
                or not all(type(v) in (int, float) and math.isfinite(v) for v in pos)
                or type(yaw) not in (int, float) or not math.isfinite(yaw)
                or "attach" in p):
            raise RuntimeError("Detail requires a short id, finite position and yaw")
        if name == "sign":
            label = p.get("label", "")
            if not isinstance(label, str) or not 1 <= len(label) <= 40 or not label.isascii() or not label.isprintable() or not label.strip():
                raise RuntimeError("Sign label must contain 1–40 printable ASCII characters")
            children = sign(label)
        elif isinstance(name, str) and name in RECIPES:
            children = RECIPES[name]()
        else:
            raise RuntimeError(f"Unknown detail: {name}")
        angle = math.radians(yaw % 360)
        c, s = math.cos(angle), math.sin(angle)
        for child in children:
            x, y, z = child["position"]
            result.append({**child, "id": f"{ident}_{child['id']}",
                           "position": [pos[0]+c*x-s*y, pos[1]+s*x+c*y, pos[2]+z],
                           "yaw_deg": yaw + child.get("yaw_deg", 0)})
    return result
