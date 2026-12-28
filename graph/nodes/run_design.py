"""Subprocess entry point: run a design file's build(), export STEP + STL, print metrics as JSON.

Usage: python -I run_design.py <design.py> <out_dir> <part_name>
Imports only cadquery + stdlib, so it works under `python -I` (no repo on sys.path).
"""
import json
import re
import runpy
import sys
import traceback
from pathlib import Path

import cadquery as cq


def _error_label(design: Path, exc: BaseException) -> str:
    """Nearest '# [label]' comment above the design-file line that raised."""
    frames = [f for f in traceback.extract_tb(exc.__traceback__) if Path(f.filename) == design]
    if not frames:
        return ""
    lines = design.read_text().splitlines()[: frames[-1].lineno]
    for line in reversed(lines):
        m = re.match(r"\s*# (\[.*\])", line)
        if m:
            return m.group(1) + " "
    return f"[line {frames[-1].lineno}] "


def _r(v, n=4):
    return [round(c, n) for c in (v.x, v.y, v.z)] if hasattr(v, "x") else round(v, n)


def _surface_info(face: cq.Face) -> dict:
    """Exact B-rep surface type and its defining dimensions, for the UI's face inspector."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Cone, GeomAbs_Cylinder, GeomAbs_Plane, GeomAbs_Sphere, GeomAbs_Torus

    info: dict = {"type": face.geomType().lower(), "area": _r(face.Area()), "center": _r(face.Center())}
    s = BRepAdaptor_Surface(face.wrapped)
    t = s.GetType()
    d = lambda ax: _r(cq.Vector(ax.Direction()))  # noqa: E731
    if t == GeomAbs_Plane:
        info["normal"] = _r(face.normalAt())
    elif t == GeomAbs_Cylinder:
        c = s.Cylinder()
        info.update(radius=_r(c.Radius()), axis=d(c.Axis()))
    elif t == GeomAbs_Cone:
        c = s.Cone()
        info.update(radius=_r(c.RefRadius()), half_angle_deg=_r(c.SemiAngle() * 57.29577951308232, 2), axis=d(c.Axis()))
    elif t == GeomAbs_Sphere:
        info["radius"] = _r(s.Sphere().Radius())
    elif t == GeomAbs_Torus:
        tor = s.Torus()
        info.update(major_radius=_r(tor.MajorRadius()), minor_radius=_r(tor.MinorRadius()), axis=d(tor.Axis()))
    return info


def export_faces(shape: cq.Shape, path: Path) -> None:
    """Per-face triangle mesh + surface info, so the viewer can pick and describe real CAD faces.
    Triangles of face i are the contiguous range ranges[i] = [first_triangle, count]."""
    bb = shape.BoundingBox()
    tol = max(bb.DiagonalLength * 5e-4, 1e-3)
    shape.mesh(tol, 0.2)  # mesh once so shared edges match between faces
    positions, indices, ranges, faces = [], [], [], []
    for f in shape.Faces():
        verts, tris = f.tessellate(tol, 0.2)  # reuses the mesh above
        base = len(positions) // 3
        ranges.append([len(indices) // 3, len(tris)])
        positions += [round(c, 4) for v in verts for c in (v.x, v.y, v.z)]
        indices += [base + i for t in tris for i in t]
        faces.append(_surface_info(f))
    path.write_text(json.dumps({"faces": faces, "ranges": ranges, "positions": positions, "indices": indices},
                               separators=(",", ":")))


def measure_holes(shape: cq.Shape) -> list:
    """Every round hole in the solid: [{"diameter": mm, "through": bool}]. A hole is a full-circle,
    concave cylindrical surface (one or more faces on the same axis and radius). It is through when
    the material is open just past both of its ends (probed near its wall, so a counterbore's wide
    part, which ends on a shoulder, reads as blind while its narrow bore reads as through)."""
    import math
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.GeomAbs import GeomAbs_Cylinder
    from OCP.gp import gp_Pnt
    from OCP.TopAbs import TopAbs_OUT

    groups: dict = {}
    for f in shape.Faces():
        s = BRepAdaptor_Surface(f.wrapped)
        if s.GetType() != GeomAbs_Cylinder:
            continue
        cyl = s.Cylinder()
        r = cyl.Radius()
        d = cq.Vector(cyl.Axis().Direction())
        if next(c for c in (d.x, d.y, d.z) if abs(c) > 1e-9) < 0:
            d = -d  # one sign per axis, so faces of the same hole group together
        o = cq.Vector(cyl.Axis().Location())
        o = o - d * o.dot(d)  # axis line's point closest to the origin
        u0, u1 = s.FirstUParameter(), s.LastUParameter()
        v0, v1 = s.FirstVParameter(), s.LastVParameter()
        p = s.Value((u0 + u1) / 2, (v0 + v1) / 2)
        p = cq.Vector(p.X(), p.Y(), p.Z())
        radial = p - o - d * (p - o).dot(d)
        if f.normalAt(p).dot(radial) >= 0:
            continue  # convex: an outer surface or a boss, not a hole
        key = (round(r, 3), *(round(c, 3) for c in (d.x, d.y, d.z)), *(round(c, 2) for c in (o.x, o.y, o.z)))
        g = groups.setdefault(key, {"r": r, "d": d, "o": o, "sweep": 0.0, "t": [], "radial": radial.normalized()})
        g["sweep"] += u1 - u0
        g["t"] += [(cq.Vector(v.toTuple()) - o).dot(d) for v in f.Vertices()]

    def outside(pt: cq.Vector) -> bool:
        c = BRepClass3d_SolidClassifier(shape.wrapped, gp_Pnt(pt.x, pt.y, pt.z), 1e-6)
        return c.State() == TopAbs_OUT

    holes = []
    for g in groups.values():
        if g["sweep"] < 2 * math.pi - 1e-3 or not g["t"]:
            continue  # partial arc: a fillet or a sector cut, not a hole
        eps = max(0.05, 0.01 * g["r"])
        near_wall = g["o"] + g["radial"] * (0.95 * g["r"])
        ends = (min(g["t"]) - eps, max(g["t"]) + eps)
        through = all(outside(near_wall + g["d"] * t) for t in ends)
        holes.append({"diameter": round(2 * g["r"], 4), "through": through})
    return sorted(holes, key=lambda h: (h["diameter"], h["through"]))


def main(design: Path, out_dir: Path, part_name: str) -> dict:
    try:
        # run_name != "__main__", so the design file's own export block doesn't run.
        part = runpy.run_path(str(design), run_name="design")["build"]()
        shape = part.findSolid() if isinstance(part, cq.Workplane) else part
        if not isinstance(shape, cq.Shape):
            return {"ok": False, "error": f"build() must return a cq.Workplane or Shape, got {type(part).__name__}"}
        step, stl = out_dir / f"{part_name}.step", out_dir / f"{part_name}.stl"
        cq.exporters.export(shape, str(step))
        cq.exporters.export(shape, str(stl))
        faces = out_dir / f"{part_name}.faces.json"
        try:
            export_faces(shape, faces)
        except Exception:  # noqa: BLE001 - optional viewer data; never fail a good build over it
            faces = None
        try:
            holes = measure_holes(shape)
        except Exception as e:  # noqa: BLE001 - reported, so a hole check never passes silently
            holes = {"error": f"{type(e).__name__}: {e}"}
        bb = shape.BoundingBox()
        return {
            "holes": holes,
            "faces_path": str(faces) if faces else None,
            "ok": True,
            "step_path": str(step),
            "stl_path": str(stl),
            "is_valid": shape.isValid(),
            "n_solids": len(shape.Solids()),
            "bbox_mm": [round(bb.xlen, 4), round(bb.ylen, 4), round(bb.zlen, 4)],
            "volume_mm3": round(shape.Volume(), 4),
        }
    except Exception as e:  # noqa: BLE001 - every failure is reported back to the repair loop
        return {"ok": False, "error": f"{_error_label(design, e)}{type(e).__name__}: {e}"}


if __name__ == "__main__":
    print(json.dumps(main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), sys.argv[3])))
