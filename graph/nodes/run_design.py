"""Subprocess entry point: run a design file's build(), export STEP + STL, print metrics as JSON.

Usage: python -I run_design.py <design.py> <out_dir> <part_name> [steps.json]
With steps.json (the general route's feature tree) the steps run one by one and each is checked;
design.py is the same statements rendered as one build(), for download.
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


def _hole_groups(shape: cq.Shape) -> list:
    """Round holes as groups of faces: a hole is a full-circle, concave cylindrical surface (one or
    more faces on the same axis and radius). Each group: r, axis d, axis point o, faces, ..."""
    import math
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Cylinder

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
        g = groups.setdefault(key, {"r": r, "d": d, "o": o, "sweep": 0.0, "t": [], "faces": [],
                                    "radial": radial.normalized()})
        g["sweep"] += u1 - u0
        g["faces"].append(f)
        g["t"] += [(cq.Vector(v.toTuple()) - o).dot(d) for v in f.Vertices()]
    # a partial arc is a fillet or a sector cut, not a hole
    return [g for g in groups.values() if g["sweep"] >= 2 * math.pi - 1e-3 and g["t"]]


def measure_holes(shape: cq.Shape) -> list:
    """Every round hole in the solid: [{"diameter": mm, "through": bool}]. A hole is through when
    the material is open just past both of its ends (probed near its wall, so a counterbore's wide
    part, which ends on a shoulder, reads as blind while its narrow bore reads as through)."""
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.gp import gp_Pnt
    from OCP.TopAbs import TopAbs_OUT

    def outside(pt: cq.Vector) -> bool:
        c = BRepClass3d_SolidClassifier(shape.wrapped, gp_Pnt(pt.x, pt.y, pt.z), 1e-6)
        return c.State() == TopAbs_OUT

    holes = []
    for g in _hole_groups(shape):
        eps = max(0.05, 0.01 * g["r"])
        near_wall = g["o"] + g["radial"] * (0.95 * g["r"])
        ends = (min(g["t"]) - eps, max(g["t"]) + eps)
        through = all(outside(near_wall + g["d"] * t) for t in ends)
        holes.append({"diameter": round(2 * g["r"], 4), "through": through})
    return sorted(holes, key=lambda h: (h["diameter"], h["through"]))


def _min_thickness(shape: cq.Shape, faces: list, n: int = 8) -> tuple:
    """Thinnest material behind the given faces: from an n x n grid of points on each face, a ray goes
    into the solid along the inward normal; the shortest distance to where it leaves the solid wins.
    Returns (mm, [x, y, z] of that point) or (inf, None).
    shortcut: grid sampling along normals, so it can overstate the minimum by a few percent and miss
    a thin spot smaller than the grid spacing; use a medial-axis / distance-field method if that bites."""
    from OCP.BRepClass import BRepClass_FaceClassifier
    from OCP.BRepGProp import BRepGProp_Face
    from OCP.BRepTools import BRepTools
    from OCP.gp import gp_Dir, gp_Lin, gp_Pnt, gp_Pnt2d, gp_Vec
    from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector
    from OCP.TopAbs import TopAbs_IN

    rays = IntCurvesFace_ShapeIntersector()
    rays.Load(shape.wrapped, 1e-6)
    best, at = float("inf"), None
    for f in faces:
        u0, u1, v0, v1 = BRepTools.UVBounds_s(f.wrapped)
        surface = BRepGProp_Face(f.wrapped)  # normals follow the face's orientation: outward
        for i in range(n):
            for j in range(n):
                u, v = u0 + (u1 - u0) * (i + 0.5) / n, v0 + (v1 - v0) * (j + 0.5) / n
                if BRepClass_FaceClassifier(f.wrapped, gp_Pnt2d(u, v), 1e-7).State() != TopAbs_IN:
                    continue  # outside the face's trimmed boundary
                p, normal = gp_Pnt(), gp_Vec()
                surface.Normal(u, v, p, normal)
                if normal.Magnitude() < 1e-12:
                    continue
                rays.Perform(gp_Lin(p, gp_Dir(normal.Reversed())), 1e-4, 1e9)
                hits = [rays.WParameter(k) for k in range(1, rays.NbPnt() + 1)]
                if hits and min(hits) < best:
                    best, at = min(hits), [round(p.X(), 2), round(p.Y(), 2), round(p.Z(), 2)]
    return best, at


def measure_dfm(shape: cq.Shape) -> dict:
    """Manufacturability measurements: the thinnest wall away from holes, and for each hole the
    material between its wall and the nearest edge or other hole (its web)."""
    holes = _hole_groups(shape)
    hole_faces = {f.hashCode() for g in holes for f in g["faces"]}
    wall, at = _min_thickness(shape, [f for f in shape.Faces() if f.hashCode() not in hole_faces])
    webs = []
    for g in holes:
        web, web_at = _min_thickness(shape, g["faces"], n=16)  # denser: the web is at one angle around the hole
        if web != float("inf"):
            webs.append({"diameter": round(2 * g["r"], 4), "web_mm": round(web, 3), "at": web_at})
    return {"min_wall_mm": None if wall == float("inf") else round(wall, 3), "min_wall_at": at, "hole_webs": webs}


def _export_drawing(shape: cq.Shape, path: Path, title: str, holes) -> None:
    # The runner is started with -I (no script dir on sys.path), so load the sibling module by path.
    import importlib.util
    spec = importlib.util.spec_from_file_location("drawing", Path(__file__).with_name("drawing.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.export_drawing(shape, path, title, holes)


class StepFailed(Exception):
    def __init__(self, step: int, message: str, results: list):
        super().__init__(message)
        self.step, self.results = step, results


def _as_shape(part):
    shape = part.findSolid() if isinstance(part, cq.Workplane) else part
    if not isinstance(shape, cq.Shape):
        raise TypeError(f"`part` must be a cq.Workplane or Shape, got {type(part).__name__}")
    return shape


def run_steps(steps: list):
    """Execute the steps in one namespace, checking the solid after each. Returns (shape, per-step results);
    raises StepFailed naming the first step that broke the part."""
    import math
    ns: dict = {"cq": cq, "math": math}
    results, prev_vol = [], 0.0
    for i, step in enumerate(steps, 1):
        name = f"[step {i}: {step['label']}]"
        try:
            exec(compile(step["code"], f"<step {i}>", "exec"), ns)  # noqa: S102 - source passed check_source
            if "part" not in ns:
                raise NameError("the step must leave the current solid in the variable `part`")
            shape = _as_shape(ns["part"])
        except Exception as e:  # noqa: BLE001 - reported back so only this step is redone
            line = next((f.lineno for f in reversed(traceback.extract_tb(e.__traceback__)) if f.filename == f"<step {i}>"), None)
            where = f" (line {line} of the step)" if line else ""
            raise StepFailed(i, f"{name} {type(e).__name__}: {e}{where}", results)
        bb, vol, n = shape.BoundingBox(), shape.Volume(), len(shape.Solids())
        results.append({"label": step["label"], "op": step["op"], "n_solids": n, "volume_mm3": round(vol, 2),
                        "bbox_mm": [round(bb.xlen, 3), round(bb.ylen, 3), round(bb.zlen, 3)]})
        problem = None
        if n != 1:
            pieces = "; ".join(
                f"piece {k}: x {b.xmin:.2f}..{b.xmax:.2f}, y {b.ymin:.2f}..{b.ymax:.2f}, z {b.zmin:.2f}..{b.zmax:.2f}"
                for k, b in enumerate((sol.BoundingBox() for sol in shape.Solids()[:4]), 1))
            problem = (f"the part is {n} separate solids after this step; bodies that only touch or float apart "
                       f"do not fuse, so make each new body overlap the part. Where they are ({pieces}): move the "
                       "new body so its extents overlap the part's by a little")
        elif not shape.isValid():
            problem = "the solid is invalid after this step (bad geometry from the kernel)"
        elif step["op"] == "add" and vol <= prev_vol * (1 + 1e-6) + 1e-6:
            problem = "an add step added no material: the new body misses the part or lies inside it"
        elif step["op"] == "cut" and vol >= prev_vol * (1 - 1e-6):
            problem = "a cut step removed no material: the cutter misses the part (check its position and depth sign)"
        if problem:
            raise StepFailed(i, f"{name} {problem}", results)
        prev_vol = vol
    return shape, results


def main(design: Path, out_dir: Path, part_name: str, steps_path: Path | None = None) -> dict:
    step_results = None
    try:
        if steps_path:
            shape, step_results = run_steps(json.loads(steps_path.read_text()))
        else:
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
        try:
            dfm = measure_dfm(shape)
        except Exception as e:  # noqa: BLE001 - advisory only; reported so a skipped check is visible
            dfm = {"error": f"{type(e).__name__}: {e}"}
        drawing = out_dir / f"{part_name}.drawing.svg"
        try:
            _export_drawing(shape, drawing, part_name, holes)
        except Exception:  # noqa: BLE001 - optional output; never fail a good build over it
            drawing = None
        bb = shape.BoundingBox()
        return {
            "steps": step_results,
            "holes": holes,
            "dfm": dfm,
            "drawing_path": str(drawing) if drawing else None,
            "faces_path": str(faces) if faces else None,
            "ok": True,
            "step_path": str(step),
            "stl_path": str(stl),
            "is_valid": shape.isValid(),
            "n_solids": len(shape.Solids()),
            "bbox_mm": [round(bb.xlen, 4), round(bb.ylen, 4), round(bb.zlen, 4)],
            "volume_mm3": round(shape.Volume(), 4),
        }
    except StepFailed as e:
        return {"ok": False, "error": str(e), "failed_step": e.step, "steps": e.results}
    except Exception as e:  # noqa: BLE001 - every failure is reported back to the repair loop
        return {"ok": False, "error": f"{_error_label(design, e)}{type(e).__name__}: {e}"}


if __name__ == "__main__":
    print(json.dumps(main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), sys.argv[3],
                          Path(sys.argv[4]).resolve() if len(sys.argv) > 4 else None)))
