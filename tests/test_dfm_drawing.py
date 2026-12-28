"""Manufacturability measurements, their warnings, and the drawing sheet: uv run python tests/test_dfm_drawing.py (or pytest)."""
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "graph" / "nodes"))
import cadquery as cq  # noqa: E402
from drawing import drawing_svg  # noqa: E402
from run_design import measure_dfm, measure_holes  # noqa: E402

from graph.nodes.executor import dfm_warnings, run_design  # noqa: E402


def near(a, b, rel=0.07):
    return abs(a - b) <= rel * b


def test_measure_dfm():
    box = cq.Workplane("XY").box(60, 40, 8).val()
    assert near(measure_dfm(box)["min_wall_mm"], 8) and measure_dfm(box)["hole_webs"] == []

    tube = cq.Workplane("XY").circle(10).circle(9.2).extrude(20).val()
    assert near(measure_dfm(tube)["min_wall_mm"], 0.8)  # the bore is a hole: its web is the 0.8 mm wall
    assert near(measure_dfm(tube)["hole_webs"][0]["web_mm"], 0.8)

    # Ø4 hole 1 mm from the edge, another well clear; a pocket leaving a 0.3 mm side wall.
    part = (cq.Workplane("XY").box(60, 40, 8).faces(">Z").workplane()
            .pushPoints([(-20, 0), (27, 0)]).hole(4)
            .faces(">Z").workplane().center(0, 15).rect(20, 9.4).cutBlind(-7.2)).val()
    dfm = measure_dfm(part)
    assert near(dfm["min_wall_mm"], 0.3)
    assert sorted(round(h["web_mm"]) for h in dfm["hole_webs"]) == [1, 8]
    w = dfm_warnings({"dfm": dfm})
    assert len(w) == 2 and "thinnest wall is 0.3 mm" in w[0] and "1 hole(s) of 4 mm" in w[1], w

    assert dfm_warnings({"dfm": measure_dfm(box)}) == []
    assert dfm_warnings({"dfm": {"error": "boom"}})[0].startswith("manufacturability checks could not run")
    assert dfm_warnings({}) == []  # metrics from before this check existed


def test_drawing():
    plate = cq.Workplane("XY").box(60, 40, 8).faces(">Z").workplane().pushPoints([(-20, 0), (20, 0)]).hole(4)
    svg = drawing_svg(plate.val(), "plate", measure_holes(plate.val()))
    texts = [t.text for t in ET.fromstring(svg).iter("{http://www.w3.org/2000/svg}text")]
    assert {"60", "40", "8", "FRONT", "TOP", "RIGHT", "plate", "HOLES: 2x \u00d84 THRU"} <= set(texts), texts
    assert any("SCALE 1:1" in t for t in texts)

    big = cq.Workplane("XY").circle(450).extrude(120).val()  # needs a reduction scale
    texts = [t.text or "" for t in ET.fromstring(drawing_svg(big, "wheel")).iter("{http://www.w3.org/2000/svg}text")]
    assert "900" in texts and "120" in texts and any("SCALE 1:10 " in t for t in texts), texts


def test_runner_outputs():
    src = 'import cadquery as cq\n\ndef build():\n    return cq.Workplane("XY").box(20, 20, 0.6)\n'
    with tempfile.TemporaryDirectory() as d:
        m = run_design(src, d, "sheet")
        assert Path(m["drawing_path"]).is_file()
        assert near(m["dfm"]["min_wall_mm"], 0.6) and "thinnest wall is 0.6 mm" in dfm_warnings(m)[0]


if __name__ == "__main__":
    test_measure_dfm()
    test_drawing()
    test_runner_outputs()
    print("ok")
