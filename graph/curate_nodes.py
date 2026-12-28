from __future__ import annotations

import json
import re
from typing import Any, List, Optional, Tuple

from pydantic import ValidationError

from graph.nodes.compiler import CADCompileError, emit_design, with_main_block
from graph.nodes.diagnose import explain
from graph.nodes.executor import run_design, verify_metrics
from graph.nodes.partspec import Advice, DesignCode, PartSpec
from graph.state import GraphState
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import BaseMessage, HumanMessage, AIMessage
from prompts import advise_prompt, codegen_prompt, partspec_prompt, partspec_repair_prompt

SPEC_RETRIES = 5


def latest_human_text(messages: List[BaseMessage]) -> str:
    for m in reversed(messages):
        if isinstance(m, HumanMessage):
            return m.content if isinstance(m.content, str) else str(m.content)
    raise ValueError("No HumanMessage found in state['messages'].")


def _structured_llm(llm: BaseChatModel, schema=PartSpec):
    # Pin temperature=0 at the node layer so determinism doesn't depend on the caller.
    return llm.bind(temperature=0).with_structured_output(schema, method="function_calling")


def _invoke_spec(structured_llm, llm_messages) -> Tuple[Optional[Any], Optional[ValidationError]]:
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
        request = latest_human_text(state.get("messages", []))
        base = state.get("base_spec")
        if base:  # refinement: edit the built part instead of starting over
            llm_messages = [
                ("system", partspec_prompt.PARTSPEC_SYSTEM_PROMPT + partspec_prompt.PARTSPEC_REFINE_RULES),
                ("human", json.dumps({"current_parts_spec": base, "change_request": request}, sort_keys=True)),
            ]
        else:
            llm_messages = [
                ("system", partspec_prompt.PARTSPEC_SYSTEM_PROMPT),
                ("human", request),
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


def safe_part_name(name: str) -> str:
    """part_name comes from the LLM and becomes a file name and a string inside
    the design file: keep it to [A-Za-z0-9_-]."""
    return re.sub(r"[^A-Za-z0-9_-]", "_", name or "")[:64] or "part"


def make_compile_export_node(out_dir: str):
    """design file (emitted from the spec, or LLM-written on the general path)
    -> subprocess build -> STEP + STL -> verify measurements against the spec."""

    def _node(state: GraphState) -> GraphState:
        spec = state.get("parts_spec")
        if not spec:
            raise ValueError("Missing state['parts_spec'] (run generate_partspec first).")
        part = safe_part_name(spec.get("part_name"))

        new_state: GraphState = dict(state)
        try:
            if spec.get("general_geometry"):
                code = state.get("design_code")
                if not code:
                    raise CADCompileError("no design code was generated")
                source = with_main_block(code, part)
            else:
                source = emit_design({**spec, "part_name": part})
            metrics = run_design(source, out_dir, part)
            problems = verify_metrics(metrics, spec)
        except CADCompileError as e:
            metrics, problems = None, [str(e)]

        if problems:
            # Replace (not append) so the repair node sees only the latest failure.
            new_state["validation_errors"] = [
                {"path": "compile", "message": msg, "severity": "error", **({"hint": h} if (h := explain(msg, spec)) else {})}
                for msg in problems
            ]
            new_state["is_valid"] = False
            new_state["compile_failed"] = True
            return new_state

        new_state["compile_failed"] = False
        new_state["metrics"] = metrics
        for key in ("design_path", "step_path", "stl_path"):
            new_state[key] = metrics[key]
        return new_state

    return _node


def _spec_source(spec: dict) -> Optional[str]:
    """build() source of a spec-route part, so a refinement that moves it to the general
    route edits code that already has every feature instead of re-deriving them from notes."""
    if spec.get("general_geometry"):
        return None
    try:
        return emit_design(spec).split('\nif __name__ == "__main__":')[0].rstrip()
    except CADCompileError:
        return None


def make_codegen_node(llm: BaseChatModel):
    """General path: the LLM writes the CadQuery build() module. Called again with
    the previous code + errors when execution or verification fails."""
    structured_llm = _structured_llm(llm, DesignCode)

    def _node(state: GraphState) -> GraphState:
        spec = state["parts_spec"]
        previous = state.get("design_code")
        payload = {
            "user_request": latest_human_text(state.get("messages", [])),
            "units": spec.get("units", "mm"),
            "design_notes": spec.get("design_notes", ""),
            "checks": spec.get("checks", {}),
        }
        if previous:
            payload["previous_code"] = previous
            payload["errors"] = [e["message"] + (f" ({e['hint']})" if e.get("hint") else "")
                                 for e in state.get("validation_errors") or []]
        elif state.get("base_spec"):  # refinement: modify the code of the part being changed
            base_code = state.get("base_code") or _spec_source(state["base_spec"])
            if base_code:
                payload["base_code"] = base_code
        llm_messages = [
            ("system", codegen_prompt.CODEGEN_SYSTEM_PROMPT),
            ("human", json.dumps(payload, sort_keys=True)),
        ]
        result, _ = _invoke_spec(structured_llm, llm_messages)

        new_state: GraphState = dict(state)
        if result is not None:
            new_state["design_code"] = result.code
        if previous:  # a retry counts against the shared repair budget
            new_state["repair_attempts"] = int(state.get("repair_attempts", 0)) + 1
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


def make_advise_node(llm: BaseChatModel):
    """Runs once when the graph gives up: turns the last errors into a plain explanation and a few
    prompts likely to succeed. Never fails the run: without advice the UI shows the raw errors."""
    structured_llm = _structured_llm(llm, Advice)

    def _node(state: GraphState) -> GraphState:
        spec = state.get("parts_spec") or {}
        payload = {
            "user_request": latest_human_text(state.get("messages", [])),
            "is_change_to_existing_part": bool(state.get("base_spec")),
            "part_spec": spec or None,
            "errors": [{k: e[k] for k in ("message", "hint") if e.get(k)}
                       for e in state.get("validation_errors") or [] if e.get("severity", "error") == "error"],
            "unsupported_aspects": state.get("unsupported_aspects") or [],
        }
        try:
            advice = structured_llm.invoke([
                ("system", advise_prompt.ADVISE_SYSTEM_PROMPT),
                ("human", json.dumps(payload, sort_keys=True, default=str)),
            ])
        except Exception:  # noqa: BLE001 - advice is optional; a failed call must not hide the real errors
            return {}
        return {"advice": advice.model_dump()}

    return _node
