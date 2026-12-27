from __future__ import annotations

import json
from typing import List, Optional, Tuple

from pydantic import ValidationError

from graph.nodes.compiler import compile_and_export, CADCompileError
from graph.nodes.partspec import PartSpec
from graph.state import GraphState
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import BaseMessage, HumanMessage, AIMessage
from prompts import partspec_prompt, partspec_repair_prompt

SPEC_RETRIES = 5


def latest_human_text(messages: List[BaseMessage]) -> str:
    for m in reversed(messages):
        if isinstance(m, HumanMessage):
            return m.content if isinstance(m.content, str) else str(m.content)
    raise ValueError("No HumanMessage found in state['messages'].")


def _structured_llm(llm: BaseChatModel):
    # Pin temperature=0 at the node layer so determinism doesn't depend on the caller.
    return llm.bind(temperature=0).with_structured_output(PartSpec, method="function_calling")


def _invoke_spec(structured_llm, llm_messages) -> Tuple[Optional[PartSpec], Optional[ValidationError]]:
    """The LLM occasionally emits a malformed spec (e.g. base.type set to a
    feature name) and Pydantic raises. Retry a few times before giving up."""
    last_error: Optional[ValidationError] = None
    for _ in range(SPEC_RETRIES):
        try:
            return structured_llm.invoke(llm_messages), None
        except ValidationError as ve:
            last_error = ve
    return None, last_error


def _spec_state(state: GraphState, result: PartSpec) -> GraphState:
    """State update shared by generate and repair, so a repaired spec's
    clarifications route the graph exactly like a freshly generated one."""
    spec_dict = result.model_dump()
    new_state: GraphState = dict(state)
    new_state["parts_spec"] = spec_dict

    # Only BLOCKING clarifications stop the graph; non-blocking ones are
    # surfaced to the user but don't prevent compile.
    blocking = [c for c in result.clarifications_needed if c.blocking]
    new_state["needs_clarification"] = bool(blocking)
    new_state["clarification_questions"] = [c.model_dump() for c in result.clarifications_needed]

    # Out-of-scope = blocking clarification AND no base (nothing to model).
    # Surface it as `unsupported_aspects`; clarification options become
    # suggested alternatives.
    if blocking and result.base is None:
        new_state["unsupported_aspects"] = [c.question for c in blocking]
        new_state["suggested_alternatives"] = [opt for c in blocking for opt in c.options]

    # Trace visibility in LangGraph Studio
    new_state["messages"] = state.get("messages", []) + [AIMessage(content=json.dumps(spec_dict, sort_keys=True))]
    return new_state


def make_generate_partspec_node(llm: BaseChatModel):
    structured_llm = _structured_llm(llm)

    def _node(state: GraphState) -> GraphState:
        # Keep LLM input small & stable for determinism
        llm_messages = [
            ("system", partspec_prompt.PARTSPEC_SYSTEM_PROMPT),
            ("human", latest_human_text(state.get("messages", []))),
        ]
        result, last_error = _invoke_spec(structured_llm, llm_messages)

        if result is None:
            new_state: GraphState = dict(state)
            new_state["parts_spec"] = None
            new_state["needs_clarification"] = False
            err_text = str(last_error).splitlines()[0] if last_error else "unknown error"
            new_state["unsupported_aspects"] = [
                f"Spec generation produced invalid output (after retries): {err_text}"
            ]
            new_state["suggested_alternatives"] = [
                "Try rephrasing the prompt with more specific dimensions and feature names",
            ]
            new_state["is_valid"] = False
            return new_state

        return _spec_state(state, result)

    return _node


def make_compile_export_node(out_dir: str, export_step: bool = True, export_stl: bool = True):
    def _node(state: GraphState) -> GraphState:
        spec = state.get("parts_spec")
        if not spec:
            raise ValueError("Missing state['parts_spec'] (run generate_partspec first).")

        new_state: GraphState = dict(state)
        try:
            result = compile_and_export(
                parts_spec=spec,
                out_dir=out_dir,
                export_step=export_step,
                export_stl=export_stl,
            )
        except CADCompileError as e:
            # The validator passed but CadQuery raised at compile time. Surface
            # this as a validation error so the repair loop can address it.
            new_state["validation_errors"] = list(state.get("validation_errors") or []) + [
                {"path": "compile", "message": str(e), "severity": "error"}
            ]
            new_state["is_valid"] = False
            new_state["compile_failed"] = True
            return new_state

        new_state["compile_failed"] = False
        for key in ("step_path", "stl_path"):
            if result[key] is not None:
                new_state[key] = result[key]
        return new_state

    return _node


def make_repair_partspec_node(llm: BaseChatModel):
    """Repairs PartSpec using validation errors + original user request."""
    structured_llm = _structured_llm(llm)

    def _node(state: GraphState) -> GraphState:
        spec = state.get("parts_spec")
        if not spec:
            raise ValueError("Missing state['parts_spec'] for repair.")

        # Keep the input compact and deterministic
        repair_input = {
            "user_request": latest_human_text(state.get("messages", [])),
            "current_parts_spec": spec,
            "validation_errors": state.get("validation_errors", []),
            "repair_rules": {
                "minimize_changes": True,
                "prefer_clarifications_over_guessing": True
            }
        }
        llm_messages = [
            ("system", partspec_repair_prompt.PARTSPEC_REPAIR_SYSTEM_PROMPT),
            ("human", json.dumps(repair_input, sort_keys=True)),
        ]
        repaired, _ = _invoke_spec(structured_llm, llm_messages)

        # A malformed repair keeps the old spec; the attempt still counts, so
        # the loop stays bounded by max_repairs.
        new_state = _spec_state(state, repaired) if repaired is not None else dict(state)
        new_state["repair_attempts"] = int(state.get("repair_attempts", 0)) + 1
        return new_state

    return _node
