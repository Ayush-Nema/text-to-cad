from __future__ import annotations

from typing import Any, Dict, List, Optional, TypedDict

from langchain_core.messages import BaseMessage


class GraphState(TypedDict, total=False):
    messages: List[BaseMessage]

    # refinement: the previously built part the latest message asks to change
    base_spec: Dict[str, Any]
    base_code: str

    # output of spec node
    parts_spec: Dict[str, Any]

    # output of validation node
    is_valid: bool
    validation_errors: List[Dict[str, Any]]

    # output of repair loop control
    repair_attempts: int

    # general path: ordered build steps ({label, op, code}) and the design file rendered from them
    build_steps: List[Dict[str, Any]]
    design_code: str
    base_steps: List[Dict[str, Any]]  # refinement: the steps of the part being changed
    failed_step: Optional[int]  # 1-based step the runner stopped at, None when no step failed
    step_results: Optional[List[Dict[str, Any]]]  # per-step measurements (volume, bbox, solids)

    # output of compile/export node
    design_path: str
    step_path: str
    stl_path: str
    metrics: Dict[str, Any]
    compile_failed: bool
    dfm_warnings: List[str]  # advisory manufacturability warnings for a built part (never block it)

    # routing / UI
    needs_clarification: bool
    clarification_questions: List[Dict[str, Any]]

    # populated when the system cannot fulfill the request (out-of-scope or spec-
    # generation failure). main.py prints these uniformly.
    unsupported_aspects: List[str]
    suggested_alternatives: List[str]

    # failure advisor: plain explanation + prompts to try next (see make_advise_node)
    advice: Dict[str, Any]
