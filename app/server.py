"""Web UI: streams every graph step (start + result) to the browser over SSE.

Run:  uv run uvicorn app.server:app --reload
"""
from __future__ import annotations

import asyncio
import json
import threading
import time
import uuid
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from langchain_core.callbacks import UsageMetadataCallbackHandler
from langchain_core.messages import HumanMessage
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field

from graph.graph import build_graph
from graph.nodes.partspec import BuildStep

load_dotenv()

ROOT = Path(__file__).resolve().parent
RUNS = ROOT.parent / "output" / "runs"
# Keep in step with the model <select> in static/index.html. Pricier models (gpt-5.2+, *-pro) are left out on purpose.
ALLOWED_MODELS = {"gpt-5.4-mini", "gpt-5.4-nano", "gpt-4.1-mini", "gpt-4.1", "gpt-4o-mini", "gpt-4o"}

app = FastAPI(title="text-to-cad")


class GenerateRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=4000)
    model: str = "gpt-5.4-mini"
    seed: int = 0
    # Refinement: the part being changed, echoed back from that run's `done` event.
    base_spec: dict | None = None
    base_code: str | None = Field(None, max_length=100_000)
    base_steps: list[BuildStep] | None = Field(None, max_length=60)  # general-route parts: their feature tree


def _file_url(run_id: str, path: str | None) -> str | None:
    return f"/api/runs/{run_id}/{Path(path).name}" if path else None


def _step_payload(node: str, out: dict, run_id: str) -> dict:
    """The slice of a node's output the UI renders for that step."""
    if node in ("spec", "repair"):
        p = {
            "spec": out.get("parts_spec"),
            "clarifications": out.get("clarification_questions") or [],
            "needs_clarification": bool(out.get("needs_clarification")),
            "unsupported": out.get("unsupported_aspects") or [],
            "alternatives": out.get("suggested_alternatives") or [],
        }
        if node == "repair":
            p["attempt"] = out.get("repair_attempts", 0)
        return p
    if node == "advise":
        return {"advice": out.get("advice")}
    if node == "validate":
        return {"is_valid": bool(out.get("is_valid")), "errors": out.get("validation_errors") or []}
    if node == "codegen":
        steps = out.get("build_steps") or []
        return {"code": out.get("design_code"), "attempt": out.get("repair_attempts", 0),
                "steps": [{"label": s["label"], "op": s["op"]} for s in steps]}
    if node == "compile":
        trace = {"step_results": out.get("step_results"), "failed_step": out.get("failed_step")}
        if out.get("compile_failed"):
            return {"ok": False, "errors": out.get("validation_errors") or [], **trace}
        m = out.get("metrics") or {}
        design = m.get("design_path")
        return {
            "ok": True, **trace,
            "metrics": {k: m.get(k) for k in ("bbox_mm", "volume_mm3", "n_solids", "is_valid")},
            "source": Path(design).read_text() if design else None,
            "warnings": out.get("dfm_warnings") or [],
            "files": {k: _file_url(run_id, m.get(f"{k}_path")) for k in ("stl", "step", "design", "faces", "drawing")},
        }
    return {}


def _initial_state(req: GenerateRequest) -> dict:
    state = {"messages": [HumanMessage(content=req.prompt)]}
    if req.base_spec:
        state["base_spec"] = req.base_spec
        if req.base_code:
            state["base_code"] = req.base_code
        if req.base_steps:
            state["base_steps"] = [s.model_dump() for s in req.base_steps]
    return state


def _run_graph(req: GenerateRequest, run_id: str, emit) -> None:
    """Runs in a worker thread (the graph and LLM calls are blocking)."""
    out_dir = RUNS / run_id
    graph = build_graph(llm=ChatOpenAI(model=req.model, seed=req.seed), out_dir=str(out_dir))
    started: dict[str, tuple[float, dict]] = {}
    final: dict = {}
    usage = UsageMetadataCallbackHandler()  # sums token usage over every LLM call in the run
    t0 = time.monotonic()

    def tokens() -> dict:
        u = list(usage.usage_metadata.values())
        return {"in": sum(x.get("input_tokens", 0) for x in u), "out": sum(x.get("output_tokens", 0) for x in u)}

    def run_stats() -> dict:  # whole request: wall time and tokens, LLM calls included
        return {"elapsed_ms": int((time.monotonic() - t0) * 1000), "usage": tokens()}

    try:
        for ev in graph.stream(_initial_state(req), stream_mode="tasks", config={"callbacks": [usage]}):
            if "result" not in ev:  # task start
                started[ev["id"]] = (time.monotonic(), tokens())
                emit({"type": "step_start", "id": ev["id"], "node": ev["name"]})
                continue
            t_start, tok0 = started.pop(ev["id"], (time.monotonic(), tokens()))
            tok1 = tokens()  # steps run one at a time, so the difference is this step's usage
            step = {"type": "step_end", "id": ev["id"], "node": ev["name"], "ms": int((time.monotonic() - t_start) * 1000),
                    "tokens": {"in": tok1["in"] - tok0["in"], "out": tok1["out"] - tok0["out"]}}
            if ev.get("error"):
                emit({**step, "error": str(ev["error"])})
                continue
            out = ev["result"] or {}
            final.update(out)
            emit({**step, "data": _step_payload(ev["name"], out, run_id)})
        emit({"type": "done", **run_stats(), "ok": bool(final.get("stl_path")),
              "needs_clarification": bool(final.get("needs_clarification")),
              "spec": final.get("parts_spec"), "code": final.get("design_code"),
              "steps": final.get("build_steps") if (final.get("parts_spec") or {}).get("general_geometry") else None})
    except Exception as e:  # noqa: BLE001 - surface any failure (bad API key, network) to the UI
        emit({"type": "error", **run_stats(), "message": f"{type(e).__name__}: {e}"})


@app.post("/api/generate")
async def generate(req: GenerateRequest):
    if req.model not in ALLOWED_MODELS:
        raise HTTPException(400, f"model must be one of {sorted(ALLOWED_MODELS)}")
    run_id = uuid.uuid4().hex[:12]
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue()
    emit = lambda ev: loop.call_soon_threadsafe(queue.put_nowait, ev)  # noqa: E731

    def worker():
        _run_graph(req, run_id, emit)
        emit(None)

    threading.Thread(target=worker, daemon=True).start()

    async def events():
        yield f"data: {json.dumps({'type': 'run', 'run_id': run_id})}\n\n"
        while (ev := await queue.get()) is not None:
            yield f"data: {json.dumps(ev, default=str)}\n\n"

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache"})


@app.get("/api/runs/{run_id}/{name}")
def run_file(run_id: str, name: str):
    # Both parts come from the URL: reject anything that could escape RUNS.
    if not run_id.isalnum() or "/" in name or name.startswith("."):
        raise HTTPException(404)
    path = (RUNS / run_id / name).resolve()
    if path.parent != (RUNS / run_id).resolve() or not path.is_file():
        raise HTTPException(404)
    return FileResponse(path, filename=name)


app.mount("/", StaticFiles(directory=ROOT / "static", html=True), name="static")
