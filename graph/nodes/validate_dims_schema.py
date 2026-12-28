from __future__ import annotations

from typing import Any, Dict, List

from graph.nodes.compiler import (
    SUPPORTED_BASES, CADCompileError, base_bbox, pattern_points, pocket_centers, polygon_area,
)


def _add_err(errs: List[Dict[str, Any]], path: str, msg: str, severity: str = "error") -> None:
    errs.append({"path": path, "message": msg, "severity": severity})


def make_validate_partspec_node():
    """
    Rigid semantic validation for dimensions / geometry feasibility.
    Produces:
      state["is_valid"] (bool)
      state["validation_errors"] (list)
    """

    def _node(state: Dict[str, Any]) -> Dict[str, Any]:
        spec = state.get("parts_spec")

        # Spec generation failed upstream (failure already recorded in
        # state["unsupported_aspects"]); the router ends on a missing spec.
        if not spec:
            new_state = dict(state)
            new_state["is_valid"] = False
            new_state["validation_errors"] = []
            return new_state

        errs: List[Dict[str, Any]] = []

        # If the LLM declined to model the request and emitted clarifications
        # instead of geometry, skip validation: there is no geometry to check
        # and the graph routes around `compile` via `needs_clarification`.
        if state.get("needs_clarification") and not spec.get("base"):
            new_state = dict(state)
            new_state["is_valid"] = False
            new_state["validation_errors"] = []
            return new_state

        # ---- Checks (the oracle the built part is verified against) ----
        checks = spec.get("checks") or {}
        exp = checks.get("expected_bbox")
        if exp and any(float(exp.get(k, 0)) < 0 for k in ("x", "y", "z")):
            _add_err(errs, "checks.expected_bbox", "expected_bbox values must be >= 0.")
        vmin, vmax = checks.get("volume_min"), checks.get("volume_max")
        if vmin is not None and vmax is not None and vmin > vmax:
            _add_err(errs, "checks.volume_min", f"volume_min ({vmin}) exceeds volume_max ({vmax}).")

        # General path: geometry is written as code, so there is no base/features to
        # check here, but the build can only be verified if the expected size is known.
        if spec.get("general_geometry"):
            if not exp or not any(float(exp.get(k, 0)) > 0 for k in ("x", "y", "z")):
                _add_err(errs, "checks.expected_bbox",
                         "general_geometry requires checks.expected_bbox (overall size from the request).")
            if not spec.get("design_notes"):
                _add_err(errs, "design_notes", "general_geometry requires design_notes describing the part.")
            new_state = dict(state)
            new_state["validation_errors"] = errs
            new_state["is_valid"] = not any(e["severity"] == "error" for e in errs)
            return new_state

        # ---- Base validation ----
        base = spec.get("base") or {}
        btype = base.get("type")

        # Reachable when the LLM emits no base without a blocking clarification.
        if btype not in SUPPORTED_BASES:
            _add_err(errs, "base.type",
                     f"Unsupported base.type='{btype}'. Must be one of {SUPPORTED_BASES}.")
        else:
            if btype == "box":
                size = base.get("size", {}) or {}
                for k in ("x", "y", "z"):
                    v = float(size.get(k, 0))
                    if v <= 0:
                        _add_err(errs, f"base.size.{k}", f"Box dimension {k} must be > 0 (got {v}).")
                # optional warnings
                if float(base.get("radius", 0)) != 0 or float(base.get("height", 0)) != 0:
                    _add_err(errs, "base.radius|base.height",
                             "For box base, radius and height should be 0.", severity="warning")
                if base.get("profile"):
                    _add_err(errs, "base.profile",
                             "For box base, profile should be empty.", severity="warning")

            elif btype == "cylinder":
                r = float(base.get("radius", 0))
                h = float(base.get("height", 0))
                if r <= 0:
                    _add_err(errs, "base.radius", f"Cylinder radius must be > 0 (got {r}).")
                if h <= 0:
                    _add_err(errs, "base.height", f"Cylinder height must be > 0 (got {h}).")
                size = base.get("size", {}) or {}
                if any(float(size.get(k, 0)) != 0 for k in ("x", "y", "z")):
                    _add_err(errs, "base.size",
                             "For cylinder base, size.x/y/z should be 0.", severity="warning")
                if base.get("profile"):
                    _add_err(errs, "base.profile",
                             "For cylinder base, profile should be empty.", severity="warning")

            elif btype == "revolve_profile":
                prof = base.get("profile") or []
                if len(prof) < 2:
                    _add_err(errs, "base.profile",
                             f"revolve_profile: profile must have >= 2 points (got {len(prof)}).")

                rs: List[float] = []
                zs: List[float] = []
                for i, p in enumerate(prof):
                    r = float(p["r"])
                    z = float(p["z"])
                    if r < 0:
                        _add_err(errs, f"base.profile[{i}].r",
                                 f"revolve_profile: r must be >= 0 (got {r}).")
                    rs.append(r)
                    zs.append(z)

                if rs and max(rs) <= 0:
                    _add_err(errs, "base.profile", "revolve_profile: profile must include a point with r > 0.")
                if zs:
                    zmin, zmax = min(zs), max(zs)
                    if (zmax - zmin) <= 0:
                        _add_err(errs, "base.profile", "revolve_profile: profile must span nonzero z extent.")

                # optional warnings about other fields being unused
                if float(base.get("radius", 0)) != 0 or float(base.get("height", 0)) != 0:
                    _add_err(errs, "base.radius|base.height",
                             "For revolve_profile base, radius and height should be 0.", severity="warning")
                size = base.get("size", {}) or {}
                if any(float(size.get(k, 0)) != 0 for k in ("x", "y", "z")):
                    _add_err(errs, "base.size",
                             "For revolve_profile base, size.x/y/z should be 0.", severity="warning")

            elif btype == "cone":
                r_bot = float(base.get("radius", 0))
                r_top = float(base.get("top_radius", 0))
                h = float(base.get("height", 0))
                if r_bot <= 0:
                    _add_err(errs, "base.radius",
                             f"cone: bottom radius must be > 0 (got {r_bot}).")
                if r_top < 0:
                    _add_err(errs, "base.top_radius",
                             f"cone: top_radius must be >= 0 (got {r_top}).")
                if h <= 0:
                    _add_err(errs, "base.height",
                             f"cone: height must be > 0 (got {h}).")
                if r_bot > 0 and r_top == r_bot:
                    _add_err(errs, "base.top_radius",
                             "cone: top_radius == bottom radius — use cylinder instead.",
                             severity="warning")

            elif btype == "sphere":
                r = float(base.get("radius", 0))
                if r <= 0:
                    _add_err(errs, "base.radius",
                             f"sphere: radius must be > 0 (got {r}).")

            elif btype == "polygon_prism":
                n = int(base.get("n_sides", 0))
                r = float(base.get("radius", 0))
                h = float(base.get("height", 0))
                if n < 3:
                    _add_err(errs, "base.n_sides",
                             f"polygon_prism: n_sides must be >= 3 (got {n}).")
                if r <= 0:
                    _add_err(errs, "base.radius",
                             f"polygon_prism: radius must be > 0 (got {r}).")
                if h <= 0:
                    _add_err(errs, "base.height",
                             f"polygon_prism: height must be > 0 (got {h}).")

            elif btype == "extrude_2d":
                prof = base.get("profile_2d") or []
                h = float(base.get("height", 0))
                if len(prof) < 3:
                    _add_err(errs, "base.profile_2d",
                             f"extrude_2d: profile_2d must have >= 3 points (got {len(prof)}).")
                if h <= 0:
                    _add_err(errs, "base.height",
                             f"extrude_2d: height must be > 0 (got {h}).")
                pts = [(float(p["x"]), float(p["y"])) for p in prof]
                if len(pts) >= 3:
                    if polygon_area(pts) <= 1e-9:
                        _add_err(errs, "base.profile_2d",
                                 "extrude_2d: profile_2d has zero/degenerate area (collinear or self-cancelling points).")

            elif btype == "torus":
                R = float(base.get("major_radius", 0))
                r = float(base.get("minor_radius", 0))
                if R <= 0:
                    _add_err(errs, "base.major_radius",
                             f"torus: major_radius must be > 0 (got {R}).")
                if r <= 0:
                    _add_err(errs, "base.minor_radius",
                             f"torus: minor_radius must be > 0 (got {r}).")
                if R > 0 and r > 0 and r >= R:
                    _add_err(errs, "base.minor_radius",
                             f"torus: minor_radius ({r}) must be < major_radius ({R}).")

        # Bounding box for placement/depth checks
        bx, by, bz = base_bbox(base)
        if bx <= 0 or by <= 0 or bz <= 0:
            _add_err(errs, "base", "Base bounding box invalid; cannot validate feature placement.", severity="warning")
        # Spec-route features only remove material and never change the base's outer extents, so the finished
        # part's bbox IS the base's. Compared sorted, like verify_metrics (any axis order).
        if exp and bx > 0:
            e_s = sorted(float(exp.get(k) or 0) for k in "xyz")
            b_s = sorted((bx, by, bz))
            fmt3 = lambda v: " x ".join(f"{a:g}" for a in v)  # noqa: E731
            if any(e > b * 1.01 + 0.1 for e, b in zip(e_s, b_s)):
                _add_err(errs, "general_geometry",
                         f"checks.expected_bbox ({fmt3(e_s)}) is larger than the base ({fmt3(b_s)}), but spec-route "
                         "features only remove material. Raised parts (walls, uprights, ribs, gussets, bosses, hubs) "
                         "need the GENERAL route: set general_geometry=true, base=null, features=[], and describe the "
                         "whole part in design_notes.")
            elif any(e < b * 0.99 - 0.1 for e, b in zip(e_s, b_s)):
                _add_err(errs, "checks.expected_bbox",
                         f"checks.expected_bbox ({fmt3(e_s)}) is smaller than the base ({fmt3(b_s)}). Spec-route "
                         "features never shrink the base's outer size, so one of them is wrong: re-read the request "
                         "and fix the base or expected_bbox (e.g. a hexagon 20 mm across flats is 23.09 mm across "
                         "corners).")

        # Best-effort outer radius for cut_annular_sector (box: half the larger side, as an upper bound).
        rim_rmax = max(bx, by) / 2 if btype in ("revolve_profile", "cylinder", "box") else 0.0

        # ---- Feature validation ----
        features = spec.get("features", []) or []
        for i, f in enumerate(features):
            ftype = f["type"]
            path_base = f"features[{i}]"
            fid = f.get("id", "")
            prefix = path_base + (f"(id={fid})" if fid else "")

            def points_from_pattern() -> List[tuple]:
                try:
                    return pattern_points(f.get("pattern") or {"type": "single"}, (bx, by, bz), 1.0)
                except CADCompileError as e:
                    _add_err(errs, f"{path_base}.pattern", f"{prefix}: {e}")
                    return []

            # Dimension checks by feature type.
            # `cut_annular_sector` is grouped with hole-likes for shared placement
            # validation (pattern points, etc.) but it uses r_inner/r_outer
            # instead of `diameter` — skip the diameter check for it.
            if ftype in ("through_hole", "blind_hole", "counterbore", "countersink", "cut_annular_sector"):
                if ftype != "cut_annular_sector":
                    d = float(f.get("diameter", 0))
                    if d <= 0:
                        _add_err(errs, f"{path_base}.diameter", f"{prefix}: diameter must be > 0")
                else:
                    d = 0.0  # for downstream cbore/csk gates which don't apply here

                if ftype == "blind_hole":
                    depth = float(f.get("depth", 0))
                    if depth <= 0:
                        _add_err(errs, f"{path_base}.depth", f"{prefix}: blind_hole depth must be > 0")
                    # Material thickness along the drilling axis of the chosen face. A blind hole
                    # as deep as that (or deeper) comes out the far side: it is a through hole.
                    axis = str(f.get("on_face") or "+Z")[-1].lower()
                    thick = {"x": bx, "y": by, "z": bz}.get(axis, bz)
                    if 0 < thick <= depth:
                        _add_err(errs, f"{path_base}.depth",
                                 f"{prefix}: blind_hole depth ({depth}) reaches the full part thickness ({thick}) "
                                 f"along {f.get('on_face') or '+Z'}, which makes it a through hole. A blind hole "
                                 f"needs depth < {thick}; use through_hole if it should go all the way.")

                if ftype == "counterbore":
                    cb_d = float(f.get("cbore_diameter", 0))
                    cb_depth = float(f.get("cbore_depth", 0))
                    if cb_d <= d:
                        _add_err(errs, f"{path_base}.cbore_diameter", f"{prefix}: cbore_diameter must be > diameter")
                    if cb_depth <= 0:
                        _add_err(errs, f"{path_base}.cbore_depth", f"{prefix}: cbore_depth must be > 0")
                    if 0 < bz < cb_depth:
                        _add_err(errs, f"{path_base}.cbore_depth", f"{prefix}: cbore_depth exceeds thickness/height")

                if ftype == "countersink":
                    csk_d = float(f.get("csk_diameter", 0))
                    ang = float(f.get("csk_angle_deg", 82))
                    if csk_d <= d:
                        _add_err(errs, f"{path_base}.csk_diameter", f"{prefix}: csk_diameter must be > diameter")
                    if not (0 < ang < 180):
                        _add_err(errs, f"{path_base}.csk_angle_deg", f"{prefix}: angle must be between 0 and 180")

                if ftype == "cut_annular_sector":
                    r_in = float(f.get("r_inner", 0.0))
                    r_out = float(f.get("r_outer", 0.0))
                    ang = float(f.get("angle_deg", 0.0))
                    depth = float(f.get("depth", 0.0))  # 0 => through-all
                    rot = float(f.get("rotate_deg", 0.0))

                    if r_in < 0:
                        _add_err(errs, f"{path_base}.r_inner", f"{prefix}: r_inner must be >= 0 (got {r_in}).")
                    if r_out <= 0:
                        _add_err(errs, f"{path_base}.r_outer", f"{prefix}: r_outer must be > 0 (got {r_out}).")
                    if r_out <= r_in:
                        _add_err(errs, f"{path_base}.r_outer",
                                 f"{prefix}: require r_outer > r_inner (got {r_out} <= {r_in}).")

                    if not (0.0 < ang < 360.0):
                        _add_err(errs, f"{path_base}.angle_deg",
                                 f"{prefix}: angle_deg must be between 0 and 360 (got {ang}).")

                    if depth < 0:
                        _add_err(errs, f"{path_base}.depth", f"{prefix}: depth must be >= 0 (got {depth}).")
                    if depth != 0 and 0 < bz < depth:
                        _add_err(errs, f"{path_base}.depth",
                                 f"{prefix}: depth ({depth}) exceeds part thickness/height ({bz}).")

                    # If we can estimate rim outer radius, ensure r_outer doesn't exceed it
                    if f.get("on_face", "+Z") != "+Z":
                        _add_err(errs, f"{path_base}.on_face",
                                 f"{prefix}: cut_annular_sector only supports on_face='+Z'.")

                    if 0 < rim_rmax < r_out:
                        _add_err(errs, f"{path_base}.r_outer",
                                 f"{prefix}: r_outer ({r_out}) exceeds rim outer radius ({rim_rmax}).")

                    # Optional sanity: rotate_deg can be any number; warn on extreme magnitude
                    if abs(rot) > 1e6:
                        _add_err(errs, f"{path_base}.rotate_deg",
                                 f"{prefix}: rotate_deg unusually large ({rot}).", severity="warning")

                # Placement sanity: points should lie within face bounds (box-only robust check)
                pts = points_from_pattern()
                if btype == "box" and bx > 0 and by > 0:
                    for (px, py) in pts:
                        if abs(px) > bx / 2 or abs(py) > by / 2:
                            _add_err(errs, f"{path_base}.pattern", f"{prefix}: point ({px},{py}) outside face bounds")

            elif ftype == "pocket_rect":
                size = f.get("size", {}) or {}
                sx, sy = float(size.get("x", 0)), float(size.get("y", 0))
                depth = float(f.get("depth", 0))
                cr = float(f.get("corner_radius", 0))
                if sx <= 0 or sy <= 0:
                    _add_err(errs, f"{path_base}.size", f"{prefix}: pocket size x/y must be > 0")
                if depth <= 0:
                    _add_err(errs, f"{path_base}.depth", f"{prefix}: pocket depth must be > 0")
                if 0 < bz <= depth:
                    _add_err(errs, f"{path_base}.depth", f"{prefix}: pocket depth must be < thickness/height ({bz})")
                if cr < 0:
                    _add_err(errs, f"{path_base}.corner_radius", f"{prefix}: corner_radius must be >= 0")
                if cr > 0 and 2 * cr >= min(sx, sy):
                    _add_err(errs, f"{path_base}.corner_radius", f"{prefix}: corner_radius too large for pocket")

                # Placement of the pocket and each pattern copy within the face (box check)
                try:
                    centers = pocket_centers(f, (bx, by, bz), 1.0)
                except CADCompileError as e:
                    _add_err(errs, f"{path_base}.pattern", f"{prefix}: {e}")
                    centers = []
                patterned = (f.get("pattern") or {}).get("type", "single") != "single"
                hint = (" The pattern is already centered on `position`: for a row centered on the face, set "
                        "position to (0, 0) and only count/spacing in the pattern." if patterned else "")
                if btype == "box" and bx > 0 and by > 0:
                    for px, py in centers:
                        if abs(px) + sx / 2 > bx / 2 + 1e-9:
                            _add_err(errs, f"{path_base}.position.x", f"{prefix}: pocket at x={px:g} exceeds X bounds.{hint}")
                        if abs(py) + sy / 2 > by / 2 + 1e-9:
                            _add_err(errs, f"{path_base}.position.y", f"{prefix}: pocket at y={py:g} exceeds Y bounds.{hint}")
                if len(centers) > 1:  # copies must not merge into one wider cut
                    cs = sorted(centers)
                    for (x1, y1), (x2, y2) in zip(cs, cs[1:]):
                        if abs(x2 - x1) < sx and abs(y2 - y1) < sy:
                            _add_err(errs, f"{path_base}.pattern", f"{prefix}: pattern copies overlap; increase spacing")
                            break

            elif ftype == "fillet":
                r = float(f.get("radius", 0))
                if r <= 0:
                    _add_err(errs, f"{path_base}.radius", f"{prefix}: fillet radius must be > 0")
                # heuristic: radius shouldn’t exceed half smallest dimension
                if bx > 0 and by > 0 and bz > 0 and r > min(bx, by, bz) / 2:
                    _add_err(errs, f"{path_base}.radius", f"{prefix}: fillet radius too large for part")

            elif ftype == "chamfer":
                dist = float(f.get("distance", 0))
                if dist <= 0:
                    _add_err(errs, f"{path_base}.distance", f"{prefix}: chamfer distance must be > 0")
                if bx > 0 and by > 0 and bz > 0 and dist > min(bx, by, bz) / 2:
                    _add_err(errs, f"{path_base}.distance", f"{prefix}: chamfer distance too large for part")


        # Decide validity: treat "error" as blocking, "warning" as non-blocking
        blocking = [e for e in errs if e.get("severity") == "error"]
        is_valid = len(blocking) == 0

        new_state = dict(state)
        new_state["validation_errors"] = errs
        new_state["is_valid"] = is_valid
        return new_state

    return _node
