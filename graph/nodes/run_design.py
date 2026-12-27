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
        bb = shape.BoundingBox()
        return {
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
