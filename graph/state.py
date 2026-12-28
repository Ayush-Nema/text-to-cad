from __future__ import annotations

from typing import List, TypedDict, Dict, Any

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

    # general path: LLM-written design module (build() only, no __main__ block)
    design_code: str

    # output of compile/export node
    design_path: str
    step_path: str
    stl_path: str
    metrics: Dict[str, Any]
    compile_failed: bool

    # routing / UI
    needs_clarification: bool
    clarification_questions: List[Dict[str, Any]]

    # populated when the system cannot fulfill the request (out-of-scope or spec-
    # generation failure). main.py prints these uniformly.
    unsupported_aspects: List[str]
    suggested_alternatives: List[str]

    # failure advisor: plain explanation + prompts to try next (see make_advise_node)
    advice: Dict[str, Any]
