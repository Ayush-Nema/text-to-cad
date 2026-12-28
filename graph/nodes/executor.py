"""Write a design file, run it in a subprocess, and return export paths + OCCT measurements.

Design files may be LLM-written, so they never run in this process. Safety here is
best-effort only (import allowlist, banned builtins, isolated interpreter, timeout,
cwd = output dir); it is not a sandbox. shortcut: no OS-level isolation, add a
container/seccomp sandbox before exposing this to untrusted users.
"""
from __future__ import annotations

import ast
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional

from graph.nodes.compiler import CADCompileError, base_bbox, mm_scale

RUNNER = Path(__file__).with_name("run_design.py")
ALLOWED_IMPORTS = {"cadquery", "math"}
BANNED_NAMES = {"__import__", "eval", "exec", "compile", "open", "globals", "locals", "vars",
                "getattr", "setattr", "delattr", "breakpoint", "input"}
TIMEOUT_S = 120


def _is_main_guard(node: ast.AST) -> bool:
    return (isinstance(node, ast.If) and isinstance(node.test, ast.Compare)
            and isinstance(node.test.left, ast.Name) and node.test.left.id == "__name__")


def check_source(source: str) -> List[str]:
    """Static checks on a design file; returns problems (empty = OK to run).
    The `if __name__ == "__main__":` export block is exempt: the runner never executes it."""
    try:
        tree = ast.parse(source)
    except SyntaxError as e:
        return [f"SyntaxError: {e.msg} (line {e.lineno})"]
    problems = []
    nodes = [n for top in tree.body if not _is_main_guard(top) for n in ast.walk(top)]
    for n in nodes:
        mods = []
        if isinstance(n, ast.Import):
            mods = [a.name for a in n.names]
        elif isinstance(n, ast.ImportFrom):
            mods = [n.module or ""]
        for m in mods:
            if m.split(".")[0] not in ALLOWED_IMPORTS:
                problems.append(f"import of '{m}' is not allowed (only {sorted(ALLOWED_IMPORTS)})")
        if isinstance(n, ast.Name) and n.id in BANNED_NAMES:
            problems.append(f"use of '{n.id}' is not allowed")
        if isinstance(n, ast.Attribute) and n.attr.startswith("__"):
            problems.append(f"dunder attribute access '{n.attr}' is not allowed")
    if not any(isinstance(n, ast.FunctionDef) and n.name == "build" for n in tree.body):
        problems.append("design file must define a top-level build() function")
    return problems


def run_design(source: str, out_dir: str, part_name: str, steps: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """Write <out_dir>/<part_name>.py, execute it, export STEP + STL next to it.
    With steps (rendered into source by render_steps), the runner executes them one by one instead.
    Returns the runner's metrics plus design_path; raises CADCompileError on any failure, with the
    runner's result (failed_step, per-step results) on .details when it got that far."""
    out = Path(out_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    design = out / f"{part_name}.py"
    design.write_text(source)
    extra = []
    if steps is not None:
        steps_file = out / f"{part_name}.steps.json"
        steps_file.write_text(json.dumps(steps, indent=1))
        extra = [str(steps_file)]

    problems = check_source(source)
    if problems:
        raise CADCompileError("; ".join(problems))
    try:
        proc = subprocess.run(
            [sys.executable, "-I", str(RUNNER), str(design), str(out), part_name, *extra],
            cwd=out, capture_output=True, text=True, timeout=TIMEOUT_S,
        )
    except subprocess.TimeoutExpired:
        raise CADCompileError(f"design build timed out after {TIMEOUT_S}s")
    try:
        result = json.loads(proc.stdout.strip().splitlines()[-1])
    except (IndexError, json.JSONDecodeError):
        raise CADCompileError(f"design runner crashed: {proc.stderr.strip()[-500:]}")
    if not result["ok"]:
        err = CADCompileError(result["error"])
        err.details = result
        raise err
    return {**result, "design_path": str(design)}


BBOX_TOL_MM = 1.0
BBOX_TOL_REL = 0.01


def verify_metrics(metrics: Dict[str, Any], spec: Dict[str, Any]) -> List[str]:
    """Check the built solid against what the spec promised. Empty list = pass."""
    scale = mm_scale(spec.get("units", "mm"))
    problems = []
    if not metrics["is_valid"]:
        problems.append("built shape fails the OCCT validity check")
    if metrics["n_solids"] != 1:
        problems.append(f"built shape has {metrics['n_solids']} solids; expected exactly one connected solid")
    if metrics["volume_mm3"] <= 0:
        problems.append("built shape has no volume")

    observed = metrics["bbox_mm"]
    tol = lambda e: max(BBOX_TOL_MM, BBOX_TOL_REL * e)  # noqa: E731
    checks = spec.get("checks") or {}
    expected = checks.get("expected_bbox")
    if expected:
        # Requested extents, any axis order (the model may orient the part differently).
        exp = sorted((float(expected[k]) * scale for k in ("x", "y", "z")), reverse=True)
        obs = sorted(observed, reverse=True)
        if any(abs(o - e) > tol(e) for o, e in zip(obs, exp) if e > 0):
            problems.append(f"bounding box {[round(v, 2) for v in observed]} mm does not match the requested "
                            f"{[round(v, 2) for v in exp]} mm (any axis order)")
    elif spec.get("base"):
        # Spec path: features only remove material, so the base's bbox is an upper bound per axis.
        upper = base_bbox(spec["base"], scale)
        if any(o > u + tol(u) for o, u in zip(observed, upper)):
            problems.append(f"bounding box {[round(v, 2) for v in observed]} mm exceeds the base's "
                            f"{[round(v, 2) for v in upper]} mm")

    vol = metrics["volume_mm3"]
    vmin, vmax = checks.get("volume_min"), checks.get("volume_max")
    if vmin is not None and vol < vmin * scale ** 3:
        problems.append(f"volume {vol:.1f} mm^3 is below the expected minimum {vmin * scale ** 3:.1f}")
    if vmax is not None and vol > vmax * scale ** 3:
        problems.append(f"volume {vol:.1f} mm^3 is above the expected maximum {vmax * scale ** 3:.1f}")
    problems += _check_holes(metrics.get("holes"), checks.get("holes") or [], scale)
    return problems


def _hole_kind(through: bool) -> str:
    return "through" if through else "blind (not through)"


def _check_holes(measured: Any, expected: List[Dict[str, Any]], scale: float) -> List[str]:
    """Each requested hole group must be on the solid: same diameter, same through/blind, same count.
    Extra holes are allowed (a counterbore also measures as a wider blind hole)."""
    if not expected:
        return []
    if not isinstance(measured, list):
        return [f"could not measure the holes of the built shape ({(measured or {}).get('error', 'no data')})"]
    want: Counter = Counter()
    for h in expected:
        want[(float(h["diameter"]) * scale, bool(h.get("through", True)))] += int(h.get("count", 1))
    found_all = ", ".join(f"{n}x {d:g} mm {_hole_kind(t)}" for (d, t), n in
                          sorted(Counter((h["diameter"], h["through"]) for h in measured).items())) or "none"
    problems = []
    for (d, through), n in sorted(want.items()):
        tol = max(0.05, 0.01 * d)
        got = sum(1 for h in measured if abs(h["diameter"] - d) <= tol and h["through"] == through)
        if got != n:
            problems.append(f"expected {n} {_hole_kind(through)} hole(s) of {d:g} mm diameter, found {got} "
                            f"(holes on the built part: {found_all})")
    return problems


# Manufacturability rules of thumb (advisory: they never fail a build). ~1 mm is a common floor for
# FDM printing (2+ perimeters), CNC milling and molding alike; tune per process if one is targeted.
MIN_WALL_MM = 1.0
HOLE_WEB_RATIO = 0.5  # material around a hole should be at least half its diameter


def dfm_warnings(metrics: Dict[str, Any]) -> List[str]:
    """Plain-language manufacturability warnings from the runner's `dfm` measurements. Empty = none."""
    dfm = metrics.get("dfm") or {}
    if "error" in dfm:
        return [f"manufacturability checks could not run ({dfm['error']})"]
    warnings = []
    wall = dfm.get("min_wall_mm")
    if wall is not None and wall < MIN_WALL_MM:
        at = ", ".join(f"{c:g}" for c in dfm.get("min_wall_at") or [])
        warnings.append(f"thinnest wall is {wall:g} mm (near {at}), under {MIN_WALL_MM:g} mm: "
                        "it may break, warp, or not print or machine cleanly")
    thin: Dict[float, List[float]] = {}
    for h in dfm.get("hole_webs") or []:
        if h["web_mm"] < max(MIN_WALL_MM, HOLE_WEB_RATIO * h["diameter"]):
            thin.setdefault(h["diameter"], []).append(h["web_mm"])
    for d, webs in sorted(thin.items()):
        want = max(MIN_WALL_MM, HOLE_WEB_RATIO * d)
        warnings.append(f"{len(webs)} hole(s) of {d:g} mm diameter have only {min(webs):g} mm of material to the "
                        f"nearest edge or hole (aim for {want:g} mm or more): the edge may tear out or crack")
    return warnings
