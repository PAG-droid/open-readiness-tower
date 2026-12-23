"""Every simulation-layer fixture declares itself synthetic or uncalibrated."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "simulation/fixtures"

SYNTHETIC_ONLY_DIRS = {
    "activity_graphs",
    "agents",
    "assumption_sets",
    "calibration",
    "contributed",
    "dashboard",
    "day0",
    "monte_carlo",
}
SYNTHETIC_ONLY_FILES = {
    "scenario_axes.json",
    "twin_config.json",
    "attestation_config.json",
    "behaviour_policy.json",
    "operating_policy.json",
    "allocation_policy.json",
    "authorisation_step.json",
    "fill_finish_reservation.json",
    "site_licensure_step.json",
}
ARCHETYPE_DIR = "archetypes"

# Legacy Phase 1 / Phase 2 planner fixtures that predate the simulation-layer markers.
OUT_OF_SCOPE_DIRS = {
    "readiness_benchmark": "Pre-simulation fixed-window planner benchmark fixtures.",
    "commitment_change": "Pre-simulation 100-day commitment-change demonstration fixtures.",
}
OUT_OF_SCOPE_FILES = {
    "mock_data.json": "Pre-simulation Phase 1 outbreak replay fixture.",
    "capacity_shortage.json": "Pre-simulation Phase 1 disruption replay fixture.",
    "platform_mismatch.json": "Pre-simulation Phase 1 disruption replay fixture.",
}


def test_every_fixture_directory_and_top_level_json_is_classified():
    dirs = {p.name for p in FIXTURES.iterdir() if p.is_dir() and p.name != "__pycache__"}
    known_dirs = SYNTHETIC_ONLY_DIRS | {ARCHETYPE_DIR} | set(OUT_OF_SCOPE_DIRS)
    unknown_dirs = sorted(dirs - known_dirs)
    assert unknown_dirs == [], (
        f"Unclassified fixture directory(ies) under simulation/fixtures/: {unknown_dirs}. "
        "Please classify each new directory in simulation/tests/test_fixture_markers.py."
    )

    top_files = {p.name for p in FIXTURES.iterdir() if p.is_file() and p.suffix == ".json"}
    known_files = SYNTHETIC_ONLY_FILES | set(OUT_OF_SCOPE_FILES)
    unknown_files = sorted(top_files - known_files)
    assert unknown_files == [], (
        f"Unclassified top-level fixture file(s) under simulation/fixtures/: {unknown_files}. "
        "Please classify each new file in simulation/tests/test_fixture_markers.py."
    )


def test_simulation_fixtures_declare_synthetic_only():
    targets = [FIXTURES / name for name in sorted(SYNTHETIC_ONLY_FILES)]
    for dirname in sorted(SYNTHETIC_ONLY_DIRS):
        subdir = FIXTURES / dirname
        if subdir.is_dir():
            targets.extend(sorted(subdir.rglob("*.json")))
    assert targets, "expected simulation JSON fixtures to check"

    missing = []
    for path in targets:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("synthetic_only") is not True:
            missing.append(str(path.relative_to(ROOT)))
    assert missing == [], f"Fixtures missing '\"synthetic_only\": true': {missing}"


def test_archetype_fixtures_declare_uncalibrated_source():
    targets = sorted((FIXTURES / ARCHETYPE_DIR).glob("*.json"))
    assert targets, "expected archetype JSON fixtures to check"

    bad = []
    for path in targets:
        data = json.loads(path.read_text(encoding="utf-8"))
        cal = data.get("calibration") if isinstance(data, dict) else None
        if not isinstance(cal, dict) or cal.get("source") != "uncalibrated":
            bad.append(str(path.relative_to(ROOT)))
    assert bad == [], f"Archetype fixtures missing calibration.source == 'uncalibrated': {bad}"
