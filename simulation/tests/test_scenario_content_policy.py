"""Machine-checked guardrails for the scenario content policy (design Part VI, open question 5).

See docs/scenario-content-policy.md. Three layers:

1. Schema: the pathogen field is a closed set of coarse archetype labels, no
   other scenario-model field can carry pathogen detail, unknown labels fail.
2. Repository content scan: text files are scanned for sequence-like strings,
   accession-number formats, family-like labels outside the closed set and a
   small conservative deny-list of real pathogen names.
3. Persona prompts and agent-group outputs carry the coarse label and nothing
   more specific.

This file holds the deny-list, so it is the one file the scan skips
(``SCAN_SKIP``). Negative cases are built at runtime from obviously synthetic
repeated letters and from the deny-list itself; none is committed as a file.
The check is necessary, not sufficient: it cannot judge what pieces mean in
combination, which stays a reviewer's job.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import sys
import typing
from typing import Iterator, List, Tuple

import anyio
import pytest
from pydantic import BaseModel, ValidationError

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas"), str(ROOT / "packages/fsm_engine")]

from open_readiness_schemas.outbreak import (  # noqa: E402
    OutbreakScenario,
    PathogenArchetype,
    PathogenProfile,
    ScenarioAxes,
    ScenarioTruth,
)
from open_readiness_schemas.partners import FederationSpec  # noqa: E402
from open_readiness_schemas.simulation import RandomStreams  # noqa: E402
from simulation.agents.run_groups import EXPECTED_DIR, reports_json, run_in_process  # noqa: E402
from simulation.behaviour.ladder import Ask  # noqa: E402
from simulation.behaviour.llm_policy import build_prompt  # noqa: E402
from simulation.scenarios.generator import DEFAULT_AXES, generate_scenario, load_axes, synthetic_node_ids  # noqa: E402
from simulation.twin.federation import compose_federation, load_archetypes, sample_parameters  # noqa: E402

POLICY = "docs/scenario-content-policy.md"
ARCHETYPES = frozenset(typing.get_args(PathogenArchetype))

# -- the rules -------------------------------------------------------------------

# Conservative deny-list: real pathogen, toxin and disease names more specific
# than a coarse family-like label. Matched case-insensitively and not as part of
# a longer word, so ordinary words that merely contain the letters do not match.
# Keep it short and unambiguous; it is a tripwire, not a classifier.
DENY_NAMES = (
    "anthracis", "anthrax", "botulinum", "brucella", "burkholderia", "chikungunya", "covid", "coxiella",
    "crimean congo", "dengue", "ebola", "guanarito", "hendra", "influenza", "junin", "lassa", "machupo",
    "marburg", "measles", "mers", "monkeypox", "mpox", "nipah", "pestis", "polio", "rabies", "ricin",
    "rift valley", "sars", "smallpox", "tularensis", "variola", "zika",
)
_DENY = re.compile(
    r"(?<![a-z])(?:" + "|".join(n.replace(" ", r"[\s_-]*") for n in DENY_NAMES) + r")(?![a-z])",
    re.IGNORECASE,
)
# Influenza-style subtype tokens (letter-digit-letter-digit), outside longer identifiers.
_SUBTYPE = re.compile(r"(?<![a-z0-9])h\d{1,2}n\d{1,2}(?![a-z0-9])", re.IGNORECASE)
# Sequence-like runs. A run must also use several distinct letters (see
# _MIN_DISTINCT), so placeholder digests such as 64 repeated "a" are not flagged.
_NUCLEOTIDE = re.compile(r"[acgtu]{24,}", re.IGNORECASE)
_PROTEIN = re.compile(r"[acdefghiklmnpqrstvwy]{30,}", re.IGNORECASE)
_MIN_DISTINCT = {"nucleotide_sequence": 3, "protein_sequence": 6}
# Common sequence-database accession formats: reference-sequence prefixes,
# shared-database isolate ids, and two-letter + six-digit records (optionally versioned).
_ACCESSION = re.compile(
    r"\b(?:(?:AC|AP|NC|NG|NM|NP|NR|NT|NW|NZ|WP|XM|XP|XR|YP)_\d{6,9}(?:\.\d+)?"
    r"|EPI_ISL_\d{3,}"
    r"|[A-Z]{1,2}\d{5,6}\.\d{1,2}"
    r"|[A-Z]{2}\d{6})\b"
)
# A family-like label ("<something>virus_like" / "... like") must be one of the closed set.
_FAMILY_LABEL = re.compile(r"\b([a-z]+(?:virus|viridae|virinae|virales))[_ ]like\b", re.IGNORECASE)

# -- what is scanned ------------------------------------------------------------------

SCAN_SUFFIXES = {".py", ".json", ".md", ".html", ".yml", ".yaml", ".txt", ".toml", ".cfg", ".ini"}
# Directories never scanned: tooling, caches and local output, not repository content.
# Every other directory is scanned, including tests, docs and .github.
SKIP_DIRS = {"__pycache__", "node_modules", "artifacts", "build", "dist", "venv", ".venv"}
# Explicit per-file exceptions, each with its reason. Keep this list short.
SCAN_SKIP = {
    "simulation/tests/test_scenario_content_policy.py": "holds the deny-list and builds negatives at runtime",
}

Hit = Tuple[str, str]  # (rule, short redacted excerpt)


def _redact(text: str) -> str:
    return f"{text[:4]}... ({len(text)} chars)" if len(text) > 8 else text


def scan_text(text: str) -> List[Tuple[int, str, str]]:
    """Return (line, rule, redacted excerpt) for every policy hit in ``text``."""
    hits = []

    def line_of(pos: int) -> int:
        return text.count("\n", 0, pos) + 1

    for rule, pattern in (("nucleotide_sequence", _NUCLEOTIDE), ("protein_sequence", _PROTEIN)):
        for m in pattern.finditer(text):
            if len(set(m.group().upper())) >= _MIN_DISTINCT[rule]:
                hits.append((line_of(m.start()), rule, _redact(m.group())))
    for m in _ACCESSION.finditer(text):
        hits.append((line_of(m.start()), "accession_number", m.group()))
    for m in _DENY.finditer(text):
        hits.append((line_of(m.start()), "named_real_pathogen", m.group()))
    for m in _SUBTYPE.finditer(text):
        hits.append((line_of(m.start()), "named_real_pathogen", m.group()))
    for m in _FAMILY_LABEL.finditer(text):
        if f"{m.group(1).lower()}_like" not in ARCHETYPES:
            hits.append((line_of(m.start()), "label_outside_closed_set", m.group()))
    return sorted(hits)


def _skip_dir(path: Path) -> bool:
    name = path.name
    return (name in SKIP_DIRS or name.endswith(".egg-info") or (name.startswith(".") and name != ".github")
            or (path / "pyvenv.cfg").exists())  # a local virtual environment under any name


def iter_scanned_files(root: Path) -> Iterator[Path]:
    found = []
    for dirpath, dirnames, filenames in os.walk(root):
        here = Path(dirpath)
        dirnames[:] = [d for d in dirnames if not _skip_dir(here / d)]
        for name in filenames:
            path = here / name
            if path.suffix in SCAN_SUFFIXES and path.relative_to(root).as_posix() not in SCAN_SKIP:
                found.append(path)
    yield from sorted(found)


def scan_tree(root: Path) -> List[str]:
    problems = []
    for path in iter_scanned_files(root):
        text = path.read_text(encoding="utf-8", errors="replace")
        for line, rule, excerpt in scan_text(text):
            problems.append(f"{path.relative_to(root).as_posix()}:{line}: {rule}: {excerpt}")
    return problems


def policy_message(problems: List[str]) -> str:
    return (
        f"Scenario content policy breach: see {POLICY}. Scenarios, fixtures, prompts, tests and docs may "
        "carry only coarse archetype labels and illustrative values; remove the content below or replace it "
        f"with a closed-set label ({', '.join(sorted(ARCHETYPES))}). Report content already published via "
        "SECURITY.md, not a public issue.\n  " + "\n  ".join(problems)
    )


# -- 1. schema ----------------------------------------------------------------------------


def _models(tp, seen):
    if isinstance(tp, type) and issubclass(tp, BaseModel):
        if tp not in seen:
            seen.add(tp)
            for field in tp.model_fields.values():
                _models(field.annotation, seen)
    for arg in typing.get_args(tp):
        if isinstance(arg, type) or typing.get_args(arg):
            _models(arg, seen)
    return seen


SCENARIO_MODELS = _models(OutbreakScenario, set()) | _models(ScenarioTruth, set()) | _models(ScenarioAxes, set())


def _carries_str(tp) -> bool:
    if tp is str:
        return True
    if typing.get_origin(tp) is typing.Literal:
        return False
    return any(_carries_str(a) for a in typing.get_args(tp))


# Every field on a scenario model that can hold an arbitrary string, and why it cannot carry pathogen detail.
FREE_TEXT_FIELDS = {
    "OutbreakScenario.scenario_id": "generated synthetic id",
    "OutbreakScenario.axes_sha256": "64-hex digest (pattern-constrained)",
    "OutbreakScenario.label": "generated from the archetype label, novelty and counts",
    "OutbreakScenario.data_maturity_overlay": "keys are synthetic node ids",
    "OfflineWindow.node": "synthetic node id",
    "NetworkState.degraded_connectivity": "synthetic node ids",
    "ScenarioTruth.scenario_id": "generated synthetic id",
    "ScenarioAxes.assumptions_note": "fixture note, covered by the repository scan",
    "ScenarioAxes.pathogen_archetypes": "keys validated against the closed archetype set",
    "ScenarioAxes.novelty": "keys validated against the closed novelty set",
    "PlatformAxis.fit_weights": "keys validated against the closed fit set",
    "DataMaturityAxis.weights": "keys validated against the closed data-maturity set",
    "SignalAxis.weights": "keys validated against the closed signal set",
}
_PATHOGENISH = re.compile(r"pathogen|archetype|organism|species|strain|variant|subtype|agent_name|sequence(?!_available_day)")


def test_pathogen_field_is_a_closed_set_of_coarse_archetype_labels():
    assert PathogenProfile.model_fields["archetype"].annotation is PathogenArchetype
    assert typing.get_origin(PathogenArchetype) is typing.Literal
    assert ARCHETYPES and all(re.fullmatch(r"[a-z]+virus_like|novel_no_family", a) for a in ARCHETYPES)
    assert set(PathogenProfile.model_fields) == {"archetype", "novelty", "sequence_available_day"}
    assert OutbreakScenario.model_fields["pathogen"].annotation is PathogenProfile


def test_scenario_models_have_no_free_text_pathogen_field():
    assert all(m.model_config.get("extra") == "forbid" for m in SCENARIO_MODELS), "scenario models must forbid extras"
    free_text = {f"{m.__name__}.{name}" for m in SCENARIO_MODELS for name, f in m.model_fields.items()
                 if _carries_str(f.annotation)}
    assert free_text == set(FREE_TEXT_FIELDS), (
        f"A scenario model gained or lost a free-text field: {sorted(free_text ^ set(FREE_TEXT_FIELDS))}. "
        f"Free text must not carry pathogen detail ({POLICY}); justify it in FREE_TEXT_FIELDS.")
    pathogenish = {f"{m.__name__}.{name}": f.annotation for m in SCENARIO_MODELS
                   for name, f in m.model_fields.items() if _PATHOGENISH.search(name)}
    assert pathogenish == {
        "OutbreakScenario.pathogen": PathogenProfile,
        "PathogenProfile.archetype": PathogenArchetype,
        "ScenarioAxes.pathogen_archetypes": typing.Dict[str, float],
    }


@pytest.mark.parametrize("label", ["unlisted_label_like", "examplevirus_like", "", "PARAMYXOVIRUS_LIKE"])
def test_unknown_archetype_labels_are_rejected(label):
    with pytest.raises(ValidationError):
        PathogenProfile(archetype=label, novelty="unknown", sequence_available_day=1)
    raw = json.loads(DEFAULT_AXES.read_text(encoding="utf-8"))
    raw["pathogen_archetypes"][label] = 1
    with pytest.raises(ValidationError):
        ScenarioAxes.model_validate(raw)
    with pytest.raises(ValueError):
        generate_scenario(load_axes(), 1, 0, synthetic_node_ids(3), force_archetype=label)


def test_extra_pathogen_detail_is_rejected():
    with pytest.raises(ValidationError):
        PathogenProfile(archetype="novel_no_family", novelty="unknown", sequence_available_day=1, name="x")


@pytest.mark.parametrize("archetype", sorted(ARCHETYPES))
def test_generated_scenarios_carry_only_the_coarse_label(archetype):
    scenario, _ = generate_scenario(load_axes(), 5, 0, synthetic_node_ids(4), force_archetype=archetype)
    assert scenario.pathogen.model_dump().keys() == {"archetype", "novelty", "sequence_available_day"}
    assert scenario.label.startswith(f"Synthetic {archetype.replace('_', ' ')}, novelty ")
    assert scan_text(scenario.model_dump_json()) == []


# -- 2. repository content scan ---------------------------------------------------------------


def test_repository_content_passes_the_policy_scan():
    assert (ROOT / POLICY).is_file()
    for rel in SCAN_SKIP:
        assert (ROOT / rel).is_file(), f"stale SCAN_SKIP entry: {rel}"
    scanned = list(iter_scanned_files(ROOT))
    assert any(p.parent.name == "contributed" for p in scanned), "contributed fixtures must be scanned"
    assert ROOT / "simulation/behaviour/llm_policy.py" in scanned and ROOT / "docs/architecture.md" in scanned
    problems = scan_tree(ROOT)
    assert problems == [], policy_message(problems)


SYNTHETIC_NEGATIVES = {
    "nucleotide_sequence": "ACGT" * 10,
    "protein_sequence": "ACDEFGHIKLMNPQRSTVWY" * 2,
    "accession_number": "NC_" + "0" * 6,
    "named_real_pathogen": DENY_NAMES[0],
    "label_outside_closed_set": "examplevirus_like",
}


@pytest.mark.parametrize("rule", sorted(SYNTHETIC_NEGATIVES))
def test_a_breaching_fixture_fails_with_the_policy_message(tmp_path, rule):
    fixture = tmp_path / "simulation/fixtures/contributed/breach.json"
    fixture.parent.mkdir(parents=True)
    fixture.write_text(json.dumps({"synthetic_only": True, "explanation": f"x {SYNTHETIC_NEGATIVES[rule]} y"}),
                       encoding="utf-8")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs/clean.md").write_text("A paramyxovirus_like scenario, novelty unknown.\n", encoding="utf-8")
    problems = scan_tree(tmp_path)
    assert len(problems) == 1 and problems[0].startswith("simulation/fixtures/contributed/breach.json:1: " + rule)
    with pytest.raises(AssertionError, match=re.escape(POLICY)):
        assert problems == [], policy_message(problems)


@pytest.mark.parametrize("text", [
    "a" * 64,                                  # placeholder digest: one distinct letter
    "0123456789abcdef" * 4,                    # hex digest
    "coronavirus_like and phenuivirus like",   # closed-set labels, either spelling
    "newcomers, reviewers, portfolio, pricing, constraints",  # words containing deny-list letters
    "INV-112527, VP-01, SCN-4cf6b214-7-0000",  # synthetic and grant-style ids
])
def test_ordinary_text_is_not_flagged(text):
    assert scan_text(text) == []


def test_ignored_and_local_directories_are_not_scanned(tmp_path):
    for rel in ("artifacts/x.md", ".venv/x.md", "myenv/lib/x.md", "pkg.egg-info/x.txt", ".claude/x.md"):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text("ACGT" * 10, encoding="utf-8")
    (tmp_path / "myenv/pyvenv.cfg").write_text("home = x\n", encoding="utf-8")
    (tmp_path / ".github").mkdir()
    (tmp_path / ".github/x.md").write_text("ACGT" * 10, encoding="utf-8")
    assert [p.relative_to(tmp_path).as_posix() for p in iter_scanned_files(tmp_path)] == [".github/x.md"]


# -- 3. persona prompts and agent-group outputs ------------------------------------------------


def test_persona_prompts_carry_no_pathogen_detail():
    library = load_archetypes()
    streams = RandomStreams(11, 0)
    nodes = compose_federation(FederationSpec(population={name: 1 for name in library}), library, streams)
    assert {n.archetype for n in nodes} == set(library)
    for node in nodes:
        draw = sample_parameters(node, streams)
        for request in typing.get_args(Ask.model_fields["request"].annotation):
            system, user = build_prompt(node, draw, 2, Ask(request=request, offers_return=True))
            assert scan_text(system + "\n" + user) == [], policy_message([node.id])
            persona = json.loads(user.split("Persona:\n", 1)[1].split("\n\nRequest from the host:\n", 1)[0])
            for key, value in persona.items():
                if _PATHOGENISH.search(key) and key != "archetype":
                    assert value in ARCHETYPES, f"persona field {key!r} must be a coarse archetype label ({POLICY})"
            # The persona's "archetype" is the partner's (a synthetic manufacturer type), never a pathogen.
            assert persona["archetype"] in library and persona["archetype"] not in ARCHETYPES


def _threat_framing_label(report: dict) -> str:
    (finding,) = [f for f in report["findings"] if f["code"] == "threat_framing"]
    return finding["summary"].split(",", 1)[0]


@pytest.fixture(scope="module")
def seed7_reports():
    reports, session = anyio.run(run_in_process, 7)
    return reports_json(reports), session


def test_agent_group_outputs_carry_only_the_coarse_label(seed7_reports):
    reports, session = seed7_reports
    (threat,) = [r for r in reports if r["group"] == "threat_intelligence"]
    assert _threat_framing_label(threat) == session.scenario.pathogen.archetype.replace("_", " ")
    assert scan_text(json.dumps(reports)) == []
    spaced = {a.replace("_", " ") for a in ARCHETYPES}
    expected = sorted(EXPECTED_DIR.glob("seed-*.json"))
    assert expected
    for path in expected:
        recorded = json.loads(path.read_text(encoding="utf-8"))["reports"]
        (threat,) = [r for r in recorded if r["group"] == "threat_intelligence"]
        assert _threat_framing_label(threat) in spaced, f"{path.name}: threat framing must use a coarse label"
