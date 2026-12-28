"""Self-check for the runner's hole measurement: uv run python tests/test_measure_holes.py (or pytest)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "graph" / "nodes"))
import cadquery as cq  # noqa: E402
from run_design import measure_holes  # noqa: E402


def plate():
    return cq.Workplane("XY").box(60, 40, 8)


def holes(wp):
    return [(h["diameter"], h["through"]) for h in measure_holes(wp.val())]


def test_measure_holes():
    assert holes(plate().faces(">Z").workplane().hole(6)) == [(6.0, True)]
    assert holes(plate().faces(">Z").workplane().hole(6, 4)) == [(6.0, False)]
    assert holes(plate().faces(">Z").workplane().hole(6, 8)) == [(6.0, True)]  # full-depth "blind" is through
    assert holes(plate().faces(">X").workplane().hole(3, 10)) == [(3.0, False)]
    pattern = plate().faces(">Z").workplane().rect(50, 30, forConstruction=True).vertices().hole(4.5)
    assert holes(pattern.edges("|Z").fillet(3)) == [(4.5, True)] * 4  # outer fillets are not holes
    assert holes(plate().faces(">Z").workplane().cboreHole(4, 8, 3)) == [(4.0, True), (8.0, False)]
    assert holes(cq.Workplane("XY").circle(10).extrude(5)) == []
    assert holes(cq.Workplane("XY").circle(10).circle(4).extrude(20)) == [(8.0, True)]


if __name__ == "__main__":
    test_measure_holes()
    print("ok")
