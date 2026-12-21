"""The 'how many days?' query surface: answer content, propose-only queue, safe embedding, published copy."""

import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas"), str(ROOT / "packages/fsm_engine")]

from simulation.query.build import answer, build, main, render, text_answer  # noqa: E402


@pytest.fixture(scope="module")
def view():
    return answer(7, replicates=12)


def test_answer_covers_the_defining_question(view):
    lot = view["first_gmp_lot"]
    assert lot["label"].startswith("SYNTHETIC") and view["replicates"] == 12
    assert lot["p10"] <= lot["p50"] <= lot["p90"]
    assert sum(view["sites_used"].values()) == 12
    assert len(view["groups"]) == 9
    text = text_answer(view)
    for phrase in ("How many days", "From which sites", "What is blocking", "Decision queue"):
        assert phrase in text


def test_decision_queue_is_proposed_only_and_traceable(view):
    queue = view["decision_queue"]
    assert queue and {q["state"] for q in queue} == {"PROPOSED"}
    assert sum(g["proposals"] for g in view["groups"]) == len(queue)
    assert all(q["action_id"].startswith(view["scenario_id"]) for q in queue)


def test_page_is_deterministic_and_embeds_data_safely():
    data = build(seeds=(7,), replicates=5)
    assert render(data) == render(build(seeds=(7,), replicates=5))
    data["scenarios"][0]["label"] = "</script><script>alert(1)</script>"
    page = render(data)
    assert "</script><script>alert(1)" not in page
    payload = page.split('<script type="application/json" id="query-data">', 1)[1].split("</script>", 1)[0]
    assert json.loads(payload)["scenarios"][0]["label"].startswith("</script>")
    assert "approve" not in page.lower().replace("approval is not part", "")


def test_published_page_matches_the_generator():
    assert main(["--check", str(ROOT / "docs/query.html")]) == 0


def test_check_fails_on_a_stale_page(tmp_path):
    stale = tmp_path / "query.html"
    stale.write_text("<html>old</html>", encoding="utf-8")
    with pytest.raises(SystemExit) as exc:
        main(["--check", str(stale)])
    assert exc.value.code == 1
