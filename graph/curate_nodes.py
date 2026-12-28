from __future__ import annotations

import json
import re
import textwrap
from typing import Any, List, Optional, Tuple

from pydantic import ValidationError

from graph.nodes.compiler import CADCompileError, emit_design
from graph.nodes.diagnose import explain
from graph.nodes.executor import dfm_warnings, run_design, verify_metrics
from graph.nodes.partspec import Advice, BuildPlan, PartSpec
from graph.nodes.steps import merge_steps, render_steps, steps_from_code
from graph.state import GraphState
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import BaseMessage, HumanMessage, AIMessage
from prompts import advise_prompt, codegen_prompt, partspec_prompt, partspec_repair_prompt

SPEC_RETRIES = 5
# Some models (gpt-5.4-mini) ask the user to approve the GENERAL route. Routes are internal, so such a
# question is re-asked once with this nudge instead of being shown.
_ROUTE_Q = re.compile(r"\b(general|spec)\b[\w\s()-]{0,25}\b(route|feature|geometry|path)", re.I)
ROUTE_NUDGE = ("Routes are internal and the user never sees them. Do not ask about routes or for permission to use "
               "one: choose SPEC or GENERAL yourself and return the complete PartSpec. Keep a clarification only if a "
               "needed dimension or fact is missing or conflicting, or the request is out of scope (REFUSE).")


def _asks_about_route(result: PartSpec) -> bool:
    blocking = [c for c in result.clarifications_needed if c.blocking]
    return bool(blocking) and all(_ROUTE_Q.search(c.question) for c in blocking)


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
        if result is not None and _asks_about_route(result):
            retry, _ = _invoke_spec(structured_llm, llm_messages + [("human", ROUTE_NUDGE)])
            result = retry or result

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
        new_state["failed_step"], new_state["step_results"] = None, None
        try:
            if spec.get("general_geometry"):
                steps = state.get("build_steps")
                if not steps:
                    raise CADCompileError("no build steps were generated")
                metrics = run_design(render_steps(part, steps), out_dir, part, steps=steps)
                new_state["step_results"] = metrics.get("steps")
            else:
                metrics = run_design(emit_design({**spec, "part_name": part}), out_dir, part)
            problems = verify_metrics(metrics, spec)
        except CADCompileError as e:
            metrics, problems = None, [str(e)]
            details = getattr(e, "details", None) or {}
            new_state["failed_step"], new_state["step_results"] = details.get("failed_step"), details.get("steps")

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
        new_state["dfm_warnings"] = dfm_warnings(metrics)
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


def _numbered(steps: List[dict]) -> List[dict]:
    return [{"step": i, **s} for i, s in enumerate(steps, 1)]


def make_codegen_node(llm: BaseChatModel):
    """General path: the LLM writes the part as ordered build steps. On a retry it sees the steps,
    what each one measured and which one failed, and rewrites only from the step it chooses on;
    on a refinement it edits or extends the existing part's steps the same way."""
    structured_llm = _structured_llm(llm, BuildPlan)

    def _node(state: GraphState) -> GraphState:
        spec = state["parts_spec"]
        previous = state.get("build_steps")
        failed = state.get("failed_step")
        payload = {
            "user_request": latest_human_text(state.get("messages", [])),
            "units": spec.get("units", "mm"),
            "design_notes": spec.get("design_notes", ""),
            "checks": spec.get("checks", {}),
        }
        kept: List[dict] = []
        if previous:
            kept = previous
            payload["previous_steps"] = _numbered(previous)
            payload["step_results"] = state.get("step_results")
            payload["failed_step"] = failed
            payload["errors"] = [e["message"] + (f" ({e['hint']})" if e.get("hint") else "")
                                 for e in state.get("validation_errors") or []]
        elif state.get("base_spec"):  # refinement: keep or edit the steps of the part being changed
            kept = state.get("base_steps") or steps_from_code(
                state.get("base_code") or _spec_source(state["base_spec"]) or "") or []
            if kept:
                payload["base_steps"] = _numbered(kept)
        llm_messages = [
            ("system", codegen_prompt.CODEGEN_SYSTEM_PROMPT),
            ("human", json.dumps(payload, sort_keys=True)),
        ]
        result, _ = _invoke_spec(structured_llm, llm_messages)

        new_state: GraphState = dict(state)
        if result is not None:
            new = [{"label": s.label, "op": s.op, "code": textwrap.dedent(s.code).strip()} for s in result.steps]
            steps = merge_steps(kept, new, result.from_step if kept else 1, failed if previous else None)
            new_state["build_steps"] = steps
            new_state["design_code"] = render_steps(safe_part_name(spec.get("part_name")), steps)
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
