from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple, get_args

from graph.nodes.partspec import BaseType

SUPPORTED_BASES = get_args(BaseType)


class CADCompileError(RuntimeError):
    """Raised for CAD compile/execution failures with helpful context."""


def require(cond: bool, msg: str) -> None:
    if not cond:
        raise CADCompileError(msg)


# -----------------------
# Units / selectors
# -----------------------

def mm_scale(units: str) -> float:
    u = (units or "mm").lower()
    if u in ("mm", "millimeter", "millimeters"):
        return 1.0
    if u in ("cm", "centimeter", "centimeters"):
        return 10.0
    if u in ("m", "meter", "meters"):
        return 1000.0
    if u in ("in", "inch", "inches"):
        return 25.4
    raise CADCompileError(f"Unsupported units: {units}")


def face_selector(face: str) -> str:
    mapping = {
        "+Z": ">Z",
        "-Z": "<Z",
        "+X": ">X",
        "-X": "<X",
        "+Y": ">Y",
        "-Y": "<Y",
    }
    if face not in mapping:
        raise CADCompileError(f"Unsupported on_face: {face}. Use one of {list(mapping.keys())}")
    return mapping[face]


def face_workplane(on_face: str) -> str:
    return f'faces("{face_selector(on_face)}").workplane(centerOption="CenterOfMass")'


# -----------------------
# Pure geometry helpers (shared with the validator)
# -----------------------

def polygon_area(pts: Sequence[Tuple[float, float]]) -> float:
    """Shoelace area; 0 for collinear / self-cancelling polylines."""
    n = len(pts)
    return 0.5 * abs(sum(pts[i][0] * pts[(i + 1) % n][1] - pts[(i + 1) % n][0] * pts[i][1] for i in range(n)))


def base_bbox(base: Dict[str, Any], scale: float = 1.0) -> Tuple[float, float, float]:
    """(x, y, z) extents of the base solid; zeros when it can't be determined."""
    btype = base.get("type")
    r = float(base.get("radius", 0.0))
    h = float(base.get("height", 0.0))

    if btype == "box":
        size = base.get("size") or {}
        x, y, z = (float(size.get(k, 0.0)) for k in ("x", "y", "z"))
    elif btype == "cylinder":
        x, y, z = 2 * r, 2 * r, h
    elif btype == "polygon_prism":
        # cq's polygon() puts vertex 0 on +X: exact extents (a hex is 2r across corners in X, 2r*cos30 in Y)
        n = int(base.get("n_sides") or 0)
        if n < 3:
            return 0.0, 0.0, 0.0
        vx = [r * math.cos(2 * math.pi * k / n) for k in range(n)]
        vy = [r * math.sin(2 * math.pi * k / n) for k in range(n)]
        x, y, z = max(vx) - min(vx), max(vy) - min(vy), h
    elif btype == "cone":
        rmax = max(r, float(base.get("top_radius", 0.0)))
        x, y, z = 2 * rmax, 2 * rmax, h
    elif btype == "sphere":
        x = y = z = 2 * r
    elif btype == "torus":
        R, rm = float(base.get("major_radius", 0.0)), float(base.get("minor_radius", 0.0))
        x, y, z = 2 * (R + rm), 2 * (R + rm), 2 * rm
    elif btype == "revolve_profile":
        prof = base.get("profile") or []
        if not prof:
            return 0.0, 0.0, 0.0
        rmax = max(float(p["r"]) for p in prof)
        zs = [float(p["z"]) for p in prof]
        x, y, z = 2 * rmax, 2 * rmax, max(zs) - min(zs)
    elif btype == "extrude_2d":
        prof = base.get("profile_2d") or []
        if not prof:
            return 0.0, 0.0, 0.0
        xs = [float(p["x"]) for p in prof]
        ys = [float(p["y"]) for p in prof]
        x, y, z = max(xs) - min(xs), max(ys) - min(ys), h
    else:
        return 0.0, 0.0, 0.0
    return x * scale, y * scale, z * scale


# -----------------------
# Pattern point generation
# -----------------------

def pattern_points(
        pattern: Dict[str, Any],
        bbox: Tuple[float, float, float],
        scale: float,
) -> List[Tuple[float, float]]:
    """
    Returns list of (x,y) points in the selected face workplane.
    Assumes base solid is centered at origin.
    """
    ptype = (pattern.get("type") or "single")
    x, y, z = bbox

    if ptype == "single":
        pos = pattern.get("position", {"x": 0.0, "y": 0.0})
        return [(float(pos.get("x", 0.0)) * scale, float(pos.get("y", 0.0)) * scale)]

    if ptype == "rectangular_4":
        eo = pattern.get("edge_offset", {})
        ox = float(eo.get("x", 0.0)) * scale
        oy = float(eo.get("y", 0.0)) * scale
        require(ox >= 0 and oy >= 0, "edge_offset must be non-negative")
        require(2 * ox < x, "edge_offset.x too large for part width")
        require(2 * oy < y, "edge_offset.y too large for part height")
        hx = (x / 2.0) - ox
        hy = (y / 2.0) - oy
        return [(-hx, -hy), (-hx, hy), (hx, -hy), (hx, hy)]

    if ptype == "linear":
        count = int(pattern.get("count", 0))
        spacing = float(pattern.get("spacing", 0.0)) * scale
        axis = (pattern.get("axis") or "x").lower()
        require(count >= 1, "linear.count must be >= 1")
        require(spacing > 0 or count == 1, "linear.spacing must be > 0 when count > 1")

        total = spacing * (count - 1)
        start = -total / 2.0
        pts: List[Tuple[float, float]] = []
        for i in range(count):
            t = start + i * spacing
            pts.append((t, 0.0) if axis == "x" else (0.0, t))
        return pts

    if ptype == "circular":
        count = int(pattern.get("count", 0))
        radius = float(pattern.get("radius", 0.0)) * scale
        start_deg = float(pattern.get("start_angle_deg", 0.0))
        require(count >= 1, "circular.count must be >= 1")
        require(radius >= 0, "circular.radius must be >= 0")

        pts: List[Tuple[float, float]] = []
        for i in range(count):
            ang = math.radians(start_deg + 360.0 * i / count)
            pts.append((radius * math.cos(ang), radius * math.sin(ang)))
        return pts

    raise CADCompileError(f"Unsupported pattern type: {ptype}")



# -----------------------
# Code emission: PartSpec -> standalone CadQuery design file
# -----------------------
# The compiler doesn't build geometry in-process: it emits a design file whose
# build() returns the part, and graph/nodes/executor.py runs it in a subprocess.
# Each emitted block starts with a "# [label]" comment so runtime errors can be
# mapped back to the base/feature that raised them.

def _f(v: float) -> str:
    return repr(round(float(v), 6))


def _pt(p: Tuple[float, float]) -> str:
    return f"({_f(p[0])}, {_f(p[1])})"


def _pts(pts: Sequence[Tuple[float, float]]) -> str:
    return "[" + ", ".join(_pt(p) for p in pts) + "]"


def _emit_base(base: Dict[str, Any], scale: float) -> List[str]:
    btype = base.get("type")
    require(btype in SUPPORTED_BASES, f"Unsupported base type: {btype}")

    if btype == "revolve_profile":
        prof = base.get("profile", [])
        require(isinstance(prof, list) and len(prof) >= 2, "revolve_profile: profile must have >=2 points")
        pts = []
        for i, p in enumerate(prof):
            r = float(p.get("r", 0.0)) * scale
            z = float(p.get("z", 0.0)) * scale
            require(r >= 0, f"revolve_profile: profile[{i}].r must be >= 0")
            pts.append((r, z))
        # Close the profile onto the axis (r=0) at both ends.
        if pts[0][0] != 0.0:
            pts = [(0.0, pts[0][1])] + pts
        if pts[-1][0] != 0.0:
            pts = pts + [(0.0, pts[-1][1])]
        return [
            "# (r, z) profile drawn in XY, revolved about Y, then rotated so the axis is Z",
            "# (revolving a wire whose plane contains the axis degenerates in CadQuery).",
            f'wp = cq.Workplane("XY").polyline({_pts(pts)}).close()',
            "wp = wp.revolve(360, (0, 0, 0), (0, 1, 0)).rotate((0, 0, 0), (1, 0, 0), 90)",
        ]

    if btype == "box":
        size = base.get("size", {})
        x, y, z = (float(size.get(k, 0.0)) * scale for k in ("x", "y", "z"))
        require(x > 0 and y > 0 and z > 0, "Box size x,y,z must be > 0")
        return [f'wp = cq.Workplane("XY").box({_f(x)}, {_f(y)}, {_f(z)}, centered=True)']

    if btype == "cylinder":
        r = float(base.get("radius", 0.0)) * scale
        h = float(base.get("height", 0.0)) * scale
        require(r > 0 and h > 0, "Cylinder radius and height must be > 0")
        return [f'wp = cq.Workplane("XY").circle({_f(r)}).extrude({_f(h / 2)}, both=True)']

    if btype == "cone":
        r_bot = float(base.get("radius", 0.0)) * scale
        r_top = float(base.get("top_radius", 0.0)) * scale
        h = float(base.get("height", 0.0)) * scale
        require(r_bot > 0, "Cone bottom radius (radius) must be > 0")
        require(h > 0, "Cone height must be > 0")
        require(r_top >= 0, "Cone top_radius must be >= 0")
        return [
            "# Frustum lofted between two circles, centered on Z (a full cone uses a 1e-3 tip).",
            f'wp = cq.Workplane("XY").workplane(offset={_f(-h / 2)}).circle({_f(r_bot)})',
            f"wp = wp.workplane(offset={_f(h)}).circle({_f(r_top if r_top > 0 else 1e-3)}).loft(combine=True)",
        ]

    if btype == "sphere":
        r = float(base.get("radius", 0.0)) * scale
        require(r > 0, "Sphere radius must be > 0")
        return [f'wp = cq.Workplane("XY").sphere({_f(r)})']

    if btype == "polygon_prism":
        n = int(base.get("n_sides", 0))
        r = float(base.get("radius", 0.0)) * scale
        h = float(base.get("height", 0.0)) * scale
        require(n >= 3, f"polygon_prism: n_sides must be >= 3 (got {n})")
        require(r > 0, "polygon_prism: radius must be > 0")
        require(h > 0, "polygon_prism: height must be > 0")
        # cq polygon() takes the circumscribed-circle diameter
        return [f'wp = cq.Workplane("XY").polygon({n}, {_f(2 * r)}).extrude({_f(h / 2)}, both=True)']

    if btype == "extrude_2d":
        prof = base.get("profile_2d", []) or []
        h = float(base.get("height", 0.0)) * scale
        require(isinstance(prof, list) and len(prof) >= 3, "extrude_2d: profile_2d must have >= 3 points")
        require(h > 0, "extrude_2d: height must be > 0")
        pts = [(float(p.get("x", 0.0)) * scale, float(p.get("y", 0.0)) * scale) for p in prof]
        require(polygon_area(pts) > 0, "extrude_2d: profile_2d has zero/degenerate area")
        return [f'wp = cq.Workplane("XY").polyline({_pts(pts)}).close().extrude({_f(h / 2)}, both=True)']

    # torus
    R = float(base.get("major_radius", 0.0)) * scale
    r = float(base.get("minor_radius", 0.0)) * scale
    require(R > 0 and r > 0, "torus: major_radius and minor_radius must be > 0")
    require(r < R, f"torus: minor_radius ({r}) must be < major_radius ({R})")
    # OCCT primitive: manual revolve recipes degenerate when the wire plane contains the axis.
    return [f'wp = cq.Workplane("XY").add(cq.Solid.makeTorus({_f(R)}, {_f(r)}))']


def _optional_depth(feat: Dict[str, Any], scale: float) -> str:
    """depth=0 means through-all (CadQuery's None)."""
    depth = float(feat.get("depth") or 0.0) * scale
    require(depth >= 0, f"{feat['type']}: depth must be >= 0")
    return _f(depth) if depth else "None"


def _emit_hole_like(feat: Dict[str, Any], bbox: Tuple[float, float, float], scale: float) -> List[str]:
    ftype = feat["type"]
    d = float(feat.get("diameter", 0.0)) * scale
    require(d > 0, f"{ftype}: diameter must be > 0")
    pts = pattern_points(feat.get("pattern", {"type": "single"}), bbox, scale)
    w = f'wp.{face_workplane(feat.get("on_face", "+Z"))}.pushPoints({_pts(pts)})'

    if ftype == "through_hole":
        return [f"wp = {w}.hole({_f(d)})"]

    if ftype == "blind_hole":
        depth = float(feat.get("depth", 0.0)) * scale
        require(depth > 0, "blind_hole: depth must be > 0")
        return [f"wp = {w}.hole({_f(d)}, {_f(depth)})"]

    if ftype == "counterbore":
        cbore_d = float(feat.get("cbore_diameter", 0.0)) * scale
        cbore_depth = float(feat.get("cbore_depth", 0.0)) * scale
        require(cbore_d > d, "counterbore: cbore_diameter must be > diameter")
        require(cbore_depth > 0, "counterbore: cbore_depth must be > 0")
        return [f"wp = {w}.cboreHole({_f(d)}, {_f(cbore_d)}, {_f(cbore_depth)}, {_optional_depth(feat, scale)})"]

    # countersink
    csk_d = float(feat.get("csk_diameter", 0.0)) * scale
    csk_angle = float(feat.get("csk_angle_deg", 82.0))
    require(csk_d > d, "countersink: csk_diameter must be > diameter")
    require(0 < csk_angle < 180, "countersink: csk_angle_deg must be between 0 and 180")
    return [f"wp = {w}.cskHole({_f(d)}, {_f(csk_d)}, {_f(csk_angle)}, {_optional_depth(feat, scale)})"]


EDGE_SELECTORS = {"all": "", "vertical": '"|Z"', "top": '">Z"', "bottom": '"<Z"'}


def _emit_edge_op(feat: Dict[str, Any], scale: float) -> List[str]:
    """fillet (radius) and chamfer (distance) share edge selection."""
    ftype = feat["type"]
    size = float(feat.get("radius" if ftype == "fillet" else "distance", 0.0)) * scale
    require(size > 0, f"{ftype}: size must be > 0")
    edges = (feat.get("edges") or "vertical").lower()
    require(edges in EDGE_SELECTORS, f"{ftype}: unsupported edges selector '{edges}'")
    return [f"wp = wp.edges({EDGE_SELECTORS[edges]}).{ftype}({_f(size)})"]


def pocket_centers(feat: Dict[str, Any], bbox: Tuple[float, float, float], scale: float) -> List[Tuple[float, float]]:
    """Centers of a pocket_rect and its pattern copies: position + each pattern point."""
    pos = feat.get("position") or {}
    px, py = float(pos.get("x", 0.0)) * scale, float(pos.get("y", 0.0)) * scale
    return [(px + x, py + y) for x, y in pattern_points(feat.get("pattern") or {"type": "single"}, bbox, scale)]


def _emit_pocket_rect(feat: Dict[str, Any], bbox: Tuple[float, float, float], scale: float) -> List[str]:
    size = feat.get("size", {"x": 0.0, "y": 0.0})
    sx, sy = float(size.get("x", 0.0)) * scale, float(size.get("y", 0.0)) * scale
    depth = float(feat.get("depth", 0.0)) * scale
    require(sx > 0 and sy > 0 and depth > 0, "pocket_rect: size.x, size.y, depth must be > 0")

    corner_r = float(feat.get("corner_radius", 0.0)) * scale
    require(corner_r >= 0, "pocket_rect: corner_radius must be >= 0")
    # Reject rather than clamp, so the part never silently differs from the spec.
    require(2 * corner_r < min(sx, sy), "pocket_rect: corner_radius must be < half the smaller pocket side")

    # Round the 2D outline (not 3D edges) so only the pocket's own corners change.
    sketch = f"cq.Sketch().rect({_f(sx)}, {_f(sy)})"
    if corner_r > 0:
        sketch += f".vertices().fillet({_f(corner_r)})"
    # Negative depth cuts into the material (positive goes along the face normal, out of the part).
    pts = pocket_centers(feat, bbox, scale)
    return [f'wp = wp.{face_workplane(feat.get("on_face", "+Z"))}.pushPoints({_pts(pts)})'
            f".placeSketch({sketch}).cutBlind({_f(-depth)})"]


def _emit_cut_annular_sector(feat: Dict[str, Any], scale: float) -> List[str]:
    r_in = float(feat.get("r_inner", 0.0)) * scale
    r_out = float(feat.get("r_outer", 0.0)) * scale
    ang = float(feat.get("angle_deg", 0.0))
    rot = float(feat.get("rotate_deg", 0.0))
    require(r_in >= 0 and r_out > 0 and r_out > r_in, "cut_annular_sector: require 0 <= r_inner < r_outer")
    require(0 < ang < 360, "cut_annular_sector: angle_deg must be between 0 and 360")
    require(feat.get("on_face", "+Z") == "+Z", "cut_annular_sector: only on_face='+Z' is supported")
    depth = float(feat.get("depth", 0.0)) * scale
    cut = "cutThruAll()" if depth == 0.0 else f"cutBlind({_f(-depth)})"

    # pattern.circular(count=N) rotates each sector around Z.
    pattern = feat.get("pattern", {"type": "single"})
    ptype = pattern.get("type", "single")
    if ptype == "single":
        angles = [rot]
    elif ptype == "circular":
        n = int(pattern.get("count", 0))
        require(n >= 1, "cut_annular_sector: circular.count must be >=1")
        start = float(pattern.get("start_angle_deg", 0.0))
        angles = [rot + start + 360.0 * i / n for i in range(n)]
    else:
        raise CADCompileError(f"cut_annular_sector: only supports pattern.type 'single' or 'circular' (got {ptype})")

    def pol(r: float, deg: float) -> Tuple[float, float]:
        return r * math.cos(math.radians(deg)), r * math.sin(math.radians(deg))

    # Each sector: outer arc, radial edge, inner arc back, closed; cut from the top face.
    out = []
    for a0 in angles:
        a1, am = a0 + ang, a0 + ang / 2.0
        out.append(
            f'wp = wp.{face_workplane("+Z")}.moveTo{_pt(pol(r_out, a0))}'
            f".threePointArc({_pt(pol(r_out, am))}, {_pt(pol(r_out, a1))}).lineTo{_pt(pol(r_in, a1))}"
            f".threePointArc({_pt(pol(r_in, am))}, {_pt(pol(r_in, a0))}).close().{cut}"
        )
    return out


def emit_design(partspec: Dict[str, Any]) -> str:
    """Render a PartSpec as a standalone CadQuery script with a build() function.
    Raises CADCompileError for specs that can't be compiled."""
    scale = mm_scale(partspec.get("units", "mm"))
    base = partspec.get("base") or {}
    bbox = base_bbox(base, scale)

    body = [f"# [base type={base.get('type')}]"] + _emit_base(base, scale)
    for i, feat in enumerate(partspec.get("features", [])):
        ftype = feat.get("type")
        fid = feat.get("id", "")
        body.append(f"# [feature {i} type={ftype}" + (f" id={fid}]" if fid else "]"))
        if ftype in ("through_hole", "blind_hole", "counterbore", "countersink"):
            body += _emit_hole_like(feat, bbox, scale)
        elif ftype == "pocket_rect":
            body += _emit_pocket_rect(feat, bbox, scale)
        elif ftype in ("fillet", "chamfer"):
            body += _emit_edge_op(feat, scale)
        elif ftype == "cut_annular_sector":
            body += _emit_cut_annular_sector(feat, scale)
        else:
            raise CADCompileError(f"Unsupported feature type: {ftype}")
    return render_design(partspec.get("part_name", "part"), "\n".join("    " + ln for ln in body) + "\n    return wp")


DESIGN_MAIN = '''

if __name__ == "__main__":
    import sys
    from pathlib import Path

    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent
    part = build()
    for ext in ("step", "stl"):
        cq.exporters.export(part, str(out / f"{part_name}.{{ext}}"))
'''


def render_design(part_name: str, build_body: str) -> str:
    """Standard design file around an indented build() body."""
    return with_main_block(
        f'"""{part_name}: generated by text-to-cad. All dimensions in mm."""\n'
        f"import cadquery as cq\n\n\ndef build() -> cq.Workplane:\n{build_body}\n",
        part_name,
    )


def with_main_block(source: str, part_name: str) -> str:
    """Append the `python <part>.py [out_dir]` re-export entry point (STEP + STL)."""
    return source.rstrip() + "\n" + DESIGN_MAIN.format(part_name=part_name)
