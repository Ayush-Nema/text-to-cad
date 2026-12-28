.PHONY: help install serve start stop run bench test graph clean

PORT   ?= 8000
MODEL  ?= gpt-5.4-mini
MODELS ?= $(MODEL)
SEEDS  ?= 0

help:  ## List targets
	@grep -E '^[a-z]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  make %-8s %s\n", $$1, $$2}'

install:  ## Install dependencies (incl. dev group)
	uv sync --dev

serve:  ## Web UI with auto-reload: make serve [PORT=8000]
	uv run uvicorn app.server:app --reload --port $(PORT)

start:  ## Web UI (no reload) and open it in the browser once it's up
	@(for i in $$(seq 60); do curl -s -o /dev/null localhost:$(PORT) && exec open http://localhost:$(PORT); sleep 0.5; done) &
	uv run uvicorn app.server:app --port $(PORT)

stop:  ## Stop the web UI started by serve/start on PORT (only this app's server, nothing else on the port)
	@pkill -f "uvicorn app.server:app.*--port $(PORT)" && echo "Stopped the server on port $(PORT)." || echo "No server running on port $(PORT)."

run:  ## CLI build: make run PROMPT="..." [MODEL=...]
	uv run python main.py --model $(MODEL) $(if $(PROMPT),--prompt "$(PROMPT)")

bench:  ## Benchmark: make bench [MODELS=a,b] [SEEDS=0,1] [CASE=id-or-prefix]
	uv run python -m bench.runner --models $(MODELS) --seeds $(SEEDS) $(if $(CASE),--case $(CASE))

test:  ## Run tests (pytest is fetched on the fly; it isn't a project dependency)
	uv run --with pytest python -m pytest -q tests

graph:  ## Redraw graph.png (needs internet: renders via mermaid.ink)
	uv run python -m graph.visualize

clean:  ## Remove Python caches
	find . -name __pycache__ -not -path './.venv/*' -prune -exec rm -rf {} +
