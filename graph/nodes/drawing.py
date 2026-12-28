"""Dimensioned engineering drawing of a solid as an A4 SVG sheet: front, top and right views
(third-angle, hidden lines dashed), an isometric view, overall dimensions, a hole note and a
title block. Imports only cadquery + stdlib: run_design.py loads it inside the isolated runner.
shortcut: overall dimensions and a hole table only, no hole positions or feature dimensions;
add per-hole location dimensions when users need drawings to machine from.
"""
from __future__ import annotations

from collections import Counter
from pathlib import Path
from xml.sax.saxutils import escape

import cadquery as cq

SHEET_W, SHEET_H, MARGIN, TITLE_H, GAP = 297.0, 210.0, 10.0, 16.0, 22.0
STANDARD_SCALES = (50, 20, 10, 5, 2, 1, 1 / 2, 1 / 5, 1 / 10, 1 / 20, 1 / 50, 1 / 100, 1 / 200, 1 / 500)
# (viewer direction, sheet-right direction); the projector puts sheet-up at direction x right.
VIEWS = {
    "front": ((0, -1, 0), (1, 0, 0)),
    "top": ((0, 0, 1), (1, 0, 0)),
    "right": ((1, 0, 0), (0, 1, 0)),
    "iso": ((1, -1, 1), (1, 1, 0)),
}


def project(shape: cq.Shape, view: str) -> dict:
    """Hidden-line projection: {"visible": [polyline], "hidden": [polyline]} in the view's 2D plane (mm)."""
    from OCP.BRepLib import BRepLib
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
    from OCP.HLRAlgo import HLRAlgo_Projector
    from OCP.HLRBRep import HLRBRep_Algo, HLRBRep_HLRToShape

    normal, right = VIEWS[view]
    hlr = HLRBRep_Algo()
    hlr.Add(shape.wrapped)
    hlr.Projector(HLRAlgo_Projector(gp_Ax2(gp_Pnt(), gp_Dir(*normal), gp_Dir(*right))))
    hlr.Update()
    hlr.Hide()
    h = HLRBRep_HLRToShape(hlr)
    out = {}
    for kind, compounds in (("visible", (h.VCompound(), h.OutLineVCompound())),
                            ("hidden", (h.HCompound(), h.OutLineHCompound()))):
        lines = []
        for c in compounds:
            if c.IsNull():
                continue
            BRepLib.BuildCurves3d_s(c)
            for e in cq.Shape.cast(c).Edges():
                n = 1 if e.geomType() == "LINE" else max(8, min(96, int(e.Length() / 0.5)))
                lines.append([(p.x, p.y) for p in e.positions([i / n for i in range(n + 1)])])
        out[kind] = lines
    return out


def _bounds(lines: list) -> tuple:
    pts = [p for line in lines for p in line] or [(0.0, 0.0)]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def _fmt(v: float) -> str:
    return f"{round(v, 2):g}"


def _scale_label(s: float) -> str:
    return f"{_fmt(s)}:1" if s >= 1 else f"1:{_fmt(1 / s)}"


def _path(line: list, ox: float, oy: float, umin: float, vmax: float, s: float) -> str:
    return "M" + " L".join(f"{ox + (u - umin) * s:.3f},{oy + (vmax - v) * s:.3f}" for u, v in line)


def _dim(x1: float, y1: float, x2: float, y2: float, offset: float, text: str) -> str:
    """Linear dimension between two sheet points (a horizontal or vertical pair), drawn `offset` mm
    away from them (positive = below / left), with extension lines and the value centred on it."""
    if abs(y1 - y2) < 1e-9:  # horizontal
        y = y1 + offset
        ext = f'<path class="thin" d="M{x1:.2f},{y1 + 1:.2f} V{y + 1.5:.2f} M{x2:.2f},{y2 + 1:.2f} V{y + 1.5:.2f}"/>'
        line = f'<path class="dim" d="M{x1:.2f},{y:.2f} H{x2:.2f}"/>'
        label = f'<text x="{(x1 + x2) / 2:.2f}" y="{y - 1:.2f}">{text}</text>'
    else:  # vertical
        x = x1 - offset
        ext = f'<path class="thin" d="M{x1 - 1:.2f},{y1:.2f} H{x - 1.5:.2f} M{x2 - 1:.2f},{y2:.2f} H{x - 1.5:.2f}"/>'
        line = f'<path class="dim" d="M{x:.2f},{y1:.2f} V{y2:.2f}"/>'
        cy = (y1 + y2) / 2
        label = f'<text x="{x - 1:.2f}" y="{cy:.2f}" transform="rotate(-90 {x - 1:.2f} {cy:.2f})">{text}</text>'
    return ext + line + label


def hole_note(holes) -> str:
    if not isinstance(holes, list) or not holes:
        return ""
    groups = Counter((h["diameter"], h["through"]) for h in holes)
    return "HOLES: " + ", ".join(f"{n}x \u00d8{_fmt(d)} {'THRU' if t else 'BLIND'}"
                                 for (d, t), n in sorted(groups.items()))


def drawing_svg(shape: cq.Shape, title: str, holes=None) -> str:
    views = {v: project(shape, v) for v in VIEWS}
    b = {v: _bounds(p["visible"] + p["hidden"]) for v, p in views.items()}
    size = {v: (x1 - x0, y1 - y0) for v, (x0, y0, x1, y1) in b.items()}

    # 2x2 grid: top | iso over front | right. Front/top share a column, front/right a row.
    col1 = max(size["front"][0], size["top"][0])
    col2 = max(size["right"][0], size["iso"][0])
    row1 = max(size["top"][1], size["iso"][1])
    row2 = max(size["front"][1], size["right"][1])
    avail_w, avail_h = SHEET_W - 2 * MARGIN - 3 * GAP, SHEET_H - 2 * MARGIN - TITLE_H - 3 * GAP
    fit = min(avail_w / max(col1 + col2, 1e-6), avail_h / max(row1 + row2, 1e-6))
    s = next((c for c in STANDARD_SCALES if c <= fit), fit)

    x0 = MARGIN + GAP + (avail_w - (col1 + col2) * s) / 2  # centre the grid on the sheet
    y0 = MARGIN + GAP / 2 + (avail_h - (row1 + row2) * s) / 2
    cells = {  # sheet origin (left, top) of each grid cell and its size
        "top": (x0, y0, col1, row1),
        "iso": (x0 + GAP + col1 * s, y0, col2, row1),
        "front": (x0, y0 + GAP + row1 * s, col1, row2),
        "right": (x0 + GAP + col1 * s, y0 + GAP + row1 * s, col2, row2),
    }
    body, placed = [], {}
    for v, (cx, cy, cw, ch) in cells.items():
        umin, vmin, umax, vmax = b[v]
        ox = cx + (cw - size[v][0]) * s / 2
        oy = cy + (ch - size[v][1]) * s / 2
        placed[v] = (ox, oy, ox + size[v][0] * s, oy + size[v][1] * s)
        hidden = [] if v == "iso" else views[v]["hidden"]
        body += [f'<path class="hid" d="{_path(line, ox, oy, umin, vmax, s)}"/>' for line in hidden]
        body += [f'<path class="vis" d="{_path(line, ox, oy, umin, vmax, s)}"/>' for line in views[v]["visible"]]
        if v != "iso":
            body.append(f'<text class="cap" x="{(ox + placed[v][2]) / 2:.2f}" y="{placed[v][3] + 13:.2f}">{v.upper()}</text>')

    fx0, fy0, fx1, fy1 = placed["front"]
    tx0, ty0, tx1, ty1 = placed["top"]
    body.append(_dim(fx0, fy1, fx1, fy1, 7, _fmt(size["front"][0])))  # width, under the front view
    body.append(_dim(fx0, fy0, fx0, fy1, 7, _fmt(size["front"][1])))  # height, left of the front view
    body.append(_dim(tx0, ty0, tx0, ty1, 7, _fmt(size["top"][1])))  # depth, left of the top view

    ty = SHEET_H - MARGIN - TITLE_H
    note = hole_note(holes)
    title_block = (
        f'<path class="vis" d="M{MARGIN},{ty} H{SHEET_W - MARGIN} M{SHEET_W - MARGIN - 110},{ty} V{SHEET_H - MARGIN}"/>'
        f'<text class="left big" x="{MARGIN + 3}" y="{ty + 7}">{escape(title)}</text>'
        f'<text class="left" x="{MARGIN + 3}" y="{ty + 13}">{escape(note)}</text>'
        f'<text class="left" x="{SHEET_W - MARGIN - 107}" y="{ty + 6}">UNITS: mm · SCALE {_scale_label(s)} · THIRD-ANGLE PROJECTION</text>'
        f'<text class="left" x="{SHEET_W - MARGIN - 107}" y="{ty + 12}">Generated by text-to-cad: check before manufacturing</text>'
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{SHEET_W}mm" height="{SHEET_H}mm" '
        f'viewBox="0 0 {SHEET_W} {SHEET_H}">'
        "<defs><marker id=\"a\" viewBox=\"0 0 10 10\" refX=\"10\" refY=\"5\" markerWidth=\"6\" markerHeight=\"6\" "
        "orient=\"auto-start-reverse\"><path d=\"M0,1.5 L10,5 L0,8.5z\"/></marker></defs>"
        "<style>path{fill:none;stroke:#000;stroke-linecap:round;stroke-linejoin:round}"
        ".vis{stroke-width:.35}.hid{stroke-width:.2;stroke-dasharray:1.5 1}.thin{stroke-width:.15}"
        ".dim{stroke-width:.18;marker-start:url(#a);marker-end:url(#a)}marker path{fill:#000;stroke:none}"
        "text{font:3px sans-serif;text-anchor:middle}.left{text-anchor:start}.big{font-size:4.5px;font-weight:bold}"
        ".cap{font-size:3.5px;letter-spacing:.3px}</style>"
        f'<rect width="{SHEET_W}" height="{SHEET_H}" fill="#fff"/>'
        f'<rect x="{MARGIN}" y="{MARGIN}" width="{SHEET_W - 2 * MARGIN}" height="{SHEET_H - 2 * MARGIN}" fill="none" stroke="#000" stroke-width=".5"/>'
        + "".join(body) + title_block + "</svg>"
    )


def export_drawing(shape: cq.Shape, path: Path, title: str, holes=None) -> None:
    path.write_text(drawing_svg(shape, title, holes))
