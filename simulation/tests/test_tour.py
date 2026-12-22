"""The newcomer tour runs every layer and exits cleanly."""

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT)]

from simulation.tour import STEPS, main  # noqa: E402


def test_tour_covers_every_layer_and_passes(capsys):
    assert len(STEPS) == 9
    assert main([]) == 0
    out = capsys.readouterr().out
    assert out.count("[ok,") == 9 and "FAILED" not in out
    assert "SYNTHETIC / ILLUSTRATIVE / provenance: simulated" in out
    assert "ROUTINE_READINESS -> ENHANCED_ASSESSMENT" in out
    assert "synthetic ids, not human authorisations" in out


def test_walkthrough_names_every_tour_command():
    text = (ROOT / "docs/walkthrough.md").read_text(encoding="utf-8")
    for _title, command, _step in STEPS:
        script = command.split()[1] if command.startswith("python simulation") else None
        if script:
            assert script in text, script
