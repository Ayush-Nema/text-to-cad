"""Plain-language explanations for build/verification failures.

CadQuery/OCCT errors such as "BRep_API: command not done" say nothing about the cause. `explain`
maps the common ones to what went wrong and what to change, using the spec for concrete numbers.
The hint goes to the repair/codegen LLM (so it can fix the cause) and to the UI (so the user can).
"""
from __future__ import annotations

import re
from typing import Any, Dict, Optional

_LABEL = re.compile(r"\[feature (\d+) type=(\w+)")
_KERNEL_FAIL = ("command not done", "StdFail_NotDone", "Standard_Failure", "BRep_API", "Standard_ConstructionError")
_HOLES = ("through_hole", "blind_hole", "counterbore", "countersink")
_EDGE_WORDS = {"all": "all edges", "vertical": "the vertical edges", "top": "the top edges", "bottom": "the bottom edges"}


def _smallest_hole_radius(spec: Dict[str, Any]) -> Optional[float]:
    radii = [float(f.get("diameter") or 0) / 2 for f in spec.get("features") or [] if f.get("type") in _HOLES]
    radii = [r for r in radii if r > 0]
    return min(radii) if radii else None


def _thickness(spec: Dict[str, Any]) -> Optional[float]:
    base = spec.get("base") or {}
    if base.get("type") == "box":
        size = base.get("size") or {}
        return min((float(size.get(k) or 0) for k in "xyz"), default=None) or None
    return float(base.get("height") or 0) or None


def _edge_op_hint(feat: Dict[str, Any], spec: Dict[str, Any]) -> str:
    kind = feat.get("type", "fillet")
    size_key = "radius" if kind == "fillet" else "distance"
    size = float(feat.get(size_key) or 0)
    edges = feat.get("edges", "vertical")
    why = [f"the {size:g} {spec.get('units', 'mm')} {kind} on {_EDGE_WORDS.get(edges, edges)} is too large for the "
           f"part, so the CAD kernel could not round those edges"]
    r_hole = _smallest_hole_radius(spec)
    rims = edges != "vertical" and r_hole
    if rims:
        why.append(f"'{edges}' edges include the rims of the {2 * r_hole:g} {spec.get('units', 'mm')} holes, "
                   f"which leave little room for a {kind} that size")
    thick = _thickness(spec)
    if thick and size >= thick / 2:
        why.append(f"it is at least half the part's {thick:g} {spec.get('units', 'mm')} thickness")
    fix = f"keep edges='{edges}' and use a smaller {size_key} (e.g. {size / 2:g})"
    if rims:
        fix += f"; only if the user agrees, edges='vertical' (which skips hole rims) can keep the {size:g}"
    return "; ".join(why) + ". Fix: " + fix + "."


def explain(message: str, spec: Optional[Dict[str, Any]]) -> Optional[str]:
    """A plain explanation + fix for one problem message, or None when the message is already clear."""
    spec = spec or {}
    m = _LABEL.search(message)
    kernel_fail = any(k in message for k in _KERNEL_FAIL)
    if m and kernel_fail:
        i, ftype = int(m.group(1)), m.group(2)
        features = spec.get("features") or []
        feat = features[i] if i < len(features) else {"type": ftype}
        if ftype in ("fillet", "chamfer"):
            return _edge_op_hint(feat, spec)
        if ftype in _HOLES:
            return ("the hole could not be cut: it probably lies partly off its face or overlaps another feature. "
                    "Fix: check its diameter and position against the face size.")
        if ftype in ("pocket_rect", "cut_annular_sector"):
            return (f"the {ftype.replace('_', ' ')} could not be cut: it is probably larger than the face or too deep. "
                    "Fix: reduce its size or depth.")
        return f"the {ftype.replace('_', ' ')} step failed in the CAD kernel. Fix: reduce its dimensions."
    if m is None and kernel_fail:
        # General route: the label is a line number, so name the usual suspects.
        return ("a CAD operation failed, most often a fillet/chamfer that is too large, a shell whose wall is too thick "
                "for the part, or a cut that misses the solid. Fix: smaller fillets, thinner walls, or check the cut.")
    if "solids; expected exactly one" in message:
        return ("the result fell apart into separate pieces: a cut splits the part, or added blocks do not overlap. "
                "Fix: make bodies overlap slightly, or keep cuts from slicing all the way across.")
    if "does not match the requested" in message:
        return ("the built part's overall size differs from the size the request implies. Fix: check which dimension "
                "goes on which axis and that every block is placed where it should be.")
    if "timed out" in message:
        return "the geometry took too long to build. Fix: fewer or simpler features (patterns, fillets)."
    if "no design code was generated" in message:
        return "the model returned no usable CadQuery code. Fix: describe the part in simpler, dimensioned steps."
    return None
