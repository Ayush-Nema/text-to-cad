from graph.curate_nodes import (
    make_generate_partspec_node,
    make_repair_partspec_node,
    make_compile_export_node,
    make_codegen_node,
    make_advise_node,
)
from graph.nodes.validate_dims_schema import make_validate_partspec_node
from graph.state import GraphState
from langchain_core.language_models.chat_models import BaseChatModel
from langgraph.graph import StateGraph, END


def build_graph(llm: BaseChatModel, out_dir: str = "output", max_repairs: int = 3, max_step_retries: int = 5):
    """spec -> validate -> [codegen if general_geometry] -> compile (build + export + verify).
    Failures loop back through repair (spec path, max_repairs) or codegen (general path, max_step_retries:
    a staged retry redoes only the failing step, so it is cheap and gets a larger budget)."""
    builder = StateGraph(GraphState)  # noqa

    builder.add_node("spec", make_generate_partspec_node(llm))
    builder.add_node("validate", make_validate_partspec_node())
    builder.add_node("repair", make_repair_partspec_node(llm))
    builder.add_node("codegen", make_codegen_node(llm))
    builder.add_node("compile", make_compile_export_node(out_dir=out_dir))
    builder.add_node("advise", make_advise_node(llm))  # explains a failed run; never on success
    builder.add_edge("advise", END)

    builder.set_entry_point("spec")
    builder.add_edge("spec", "validate")

    def fix_route(state: GraphState) -> str:
        general = state["parts_spec"].get("general_geometry")
        if int(state.get("repair_attempts", 0)) >= (max_step_retries if general else max_repairs):
            return "advise"
        return "codegen" if general else "repair"

    def route_after_validate(state: GraphState) -> str:
        # Blocking questions already tell the user what to do: stop. A failed spec gets advice.
        if state.get("needs_clarification"):
            return "end"
        if not state.get("parts_spec"):
            return "advise"
        if state.get("is_valid"):
            return "codegen" if state["parts_spec"].get("general_geometry") else "compile"
        return "repair" if int(state.get("repair_attempts", 0)) < max_repairs else "advise"

    builder.add_conditional_edges(
        "validate", route_after_validate,
        path_map={"compile": "compile", "codegen": "codegen", "repair": "repair", "advise": "advise", "end": END},
    )
    builder.add_edge("repair", "validate")
    builder.add_edge("codegen", "compile")

    def route_after_compile(state: GraphState) -> str:
        return fix_route(state) if state.get("compile_failed") else "end"

    builder.add_conditional_edges(
        "compile", route_after_compile,
        path_map={"repair": "repair", "codegen": "codegen", "advise": "advise", "end": END},
    )
    return builder.compile()
