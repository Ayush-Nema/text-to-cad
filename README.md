Text to CAD design
====================

# Setup virtual environment
- Install `uv`: `curl -LsSf https://astral.sh/uv/install.sh | sh`

```commandline
uv venv
source .venv/bin/activate
uv sync
```

## Install dependencies from a group

- install from `dev` block

```commandline
uv sync --dev
```

- install from different group

```commandline
uv sync --group group_name
```

## Add dependency to group

- `dev`

```commandline
uv add --dev package_name
```

- create a new group

```commandline
uv add --goup group_name ruff
```
# Web UI

```commandline
uv run uvicorn app.server:app --port 8000
```

Open http://localhost:8000. Every pipeline step (spec, validate, repair, codegen, compile) streams into the right-hand panel as it runs; the built part opens in the 3D viewer with STEP/STL/.py downloads. Run files land in `output/runs/<id>/`.
