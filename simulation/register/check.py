"""Simulation register: every assumption a run uses, with its source and calibration status.

    python simulation/register/check.py              # check the default fixtures
    python simulation/register/check.py --write      # add new entries, refresh changed ones

Each modelling input is split into parameters with stable ids:

- ``axes.<path>``: scenario-axis leaves (a distribution, a weight table, a scalar);
- ``archetype.<name>.<path>``: partner-archetype fields;
- ``graph.<graph_id>.<activity>.duration`` and ``.dependencies``, and
  ``graph.<graph_id>.milestones``;
- ``twin.<field>`` and ``attestation.<field>``: network-model and adapter settings;
- ``behaviour.<path>``: sharing-ladder policy thresholds, negotiation envelope and agreement window.
- ``operating_policy.<field>``: the illustrative operating-state policy.
- ``allocation.<field>``: inputs of the site-allocation policies between programmes (mission weights).
- ``decision_load.<field>``: the mock Day-0 decision-load envelope and triage-policy settings, and
  ``decision_load.decision_delay``: the assumption that costs a deferred decision in simulated days, and
  ``decision_load.escalation_wait.*``: its opt-in sampled prior and the escalation-sweep settings.
- ``authorisation.<field>``: inputs of the opt-in authorisation step (reference review, reliance
  archetypes, reporting window); used only by runs that switch the step on.
- ``fill_finish_reservation.<field>``: the opt-in fill-finish acquisition lead-time prior, read only
  when a run sets a reserved share of fill-finish capacity.
- ``site_licensure.<field>``: inputs of the opt-in site-licensure step (start activity, approval-time
  priors, reliance archetypes); used only by runs that switch the step on.
- ``assumption_set.<set>.<id>``: an opt-in alternative value for parameter ``<id>`` from a named
  assumption set (``simulation/assumption_sets/overlay.py``), registered under its own id so the
  default entry and its value hash stay unchanged.

A register entry stores the SHA-256 of the parameter's canonical JSON value, so
editing a value makes it unregistered until the register is updated on purpose.
``--write`` adds missing entries as ``uncalibrated`` and resets any changed
entry to ``uncalibrated``: a calibration never survives a change of value.

A run is refused when a parameter it uses is missing, stale, or pinned (pinned
values exist only inside sensitivity runs). Every entry today is
``uncalibrated``: the values are illustrative planning assumptions, not
measurements.

Calibration workflow (``docs/calibration-contract.md``): an entry may say
``calibrated_against_pilot`` only with a valid ``calibration_record``
(``simulation/calibration/contract.py``) whose ``value_after`` is the entry's
current value and whose held-out backtest passed. ``--calibrate RECORD.json``
applies one record to the current fixtures. A changed value, or a record
removed or invalidated by hand, reverts the entry to ``uncalibrated`` on the
next ``--write``; a plain check refuses to load such a register.
"""

from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
from typing import Dict, Iterable, Iterator, List, Literal, Mapping, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas")]

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_serializer, model_validator  # noqa: E402

from open_readiness_schemas.outbreak import ScenarioAxes  # noqa: E402
from open_readiness_schemas.partners import PartnerArchetype  # noqa: E402
from services.constraint_solver.critical_path import ActivityGraph  # noqa: E402
from simulation.calibration.contract import CalibrationRecord  # noqa: E402

DEFAULT_REGISTER = ROOT / "simulation/register/register.json"
META_KEYS = {"schema_version", "synthetic_only", "assumptions_note", "note", "archetype", "calibration"}

Kind = Literal["scenario_axis", "partner_archetype", "activity_graph", "twin_config", "attestation_config",
               "behaviour_policy", "operating_policy", "allocation_policy", "decision_load_policy",
               "decision_delay_assumption", "escalation_wait_option", "assumption_set", "authorisation_step",
               "fill_finish_reservation", "site_licensure_step"]
Calibration = Literal["uncalibrated", "expert_reviewed", "calibrated_against_pilot"]

DEFAULT_SOURCE = {
    "scenario_axis": "Illustrative scenario-axis assumption (design Part VI section 2; Appendix H.4). Not measured.",
    "partner_archetype": "Illustrative virtual-partner archetype parameter (design Part VI section 3; Appendix H.3). Not measured from any real partner.",
    "activity_graph": "Illustrative 100-day reference activity graph (design worked example). Planning assumption, not a programme estimate.",
    "twin_config": "Network-model modelling choice (cadence, horizon, resource binding). Not a property of a real network.",
    "attestation_config": "Attested-status adapter modelling choice. Not a real process parameter.",
    "behaviour_policy": "Illustrative sharing-ladder policy threshold or negotiation-envelope setting (design Part VI section 5). Not measured from any real partner or negotiation.",
    "operating_policy": "Illustrative operating-state policy (design Part II.5; Part VI sections 1.4, 6.5). Not a real escalation procedure.",
    "allocation_policy": "Illustrative input of a site-allocation policy between competing programmes (a governance choice; docs/allocation-policies.md). Not a recommendation or a property of any real programme.",
    "decision_load_policy": "Illustrative human decision-load envelope or triage-policy setting for the mock Day-0 exercise (a governance choice; docs/decision-load.md). Not a measured human limit.",
    "decision_delay_assumption": "Illustrative assumption for costing late or deferred decisions in the mock Day-0 exercise (docs/decision-load.md). Not a measured escalation time or a property of any real response.",
    "escalation_wait_option": "Opt-in escalation-wait prior or sweep setting for the mock Day-0 exercise, used only when a run passes --escalation-wait sampled or --escalation-sweep (docs/decision-load.md). Prior informed by published analogues: docs/literature-priors.md section 2. Uncalibrated, calibrates nothing; not a measured escalation time or a property of any real response.",
    "authorisation_step": "Illustrative input of the opt-in authorisation step (simulation/twin/authorisation.py), used only when a run passes --authorisation-step. Review-time prior informed by docs/literature-priors.md section 5. Uncalibrated; not a property of any real regulator or programme.",
    "fill_finish_reservation": "Opt-in prior of the fill-finish acquisition lead time for capacity not reserved in advance (simulation/fixtures/fill_finish_reservation.json), used only when a run sets a reserved share of fill-finish capacity. Rationale and published grey-literature sources: docs/literature-priors.md section 4. Informs a prior only; uncalibrated, and not measured from any real manufacturer or programme.",
    "site_licensure_step": "Illustrative input of the opt-in site-licensure step (simulation/twin/site_licensure.py; simulation/fixtures/site_licensure_step.json), used only when a run passes --site-licensure-step. Approval-time priors and their weak published evidence: docs/literature-priors.md section 'The site-licensure step'. Uncalibrated; not a property of any real regulator, site or programme.",
    "assumption_set": "Opt-in alternative value from a named assumption set (simulation/fixtures/assumption_sets/), used only when a run passes --assumption-set. Rationale and published sources: docs/literature-priors.md. Informs a prior only; uncalibrated, calibrates nothing, and not measured from any real partner, regulator or programme.",
}


class RegisterEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(pattern=r"^[A-Za-z0-9_.+-]+$")
    kind: Kind
    source: str = Field(min_length=1)
    calibration: Calibration = "uncalibrated"
    calibration_reference: Optional[str] = None
    value_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    calibration_record: Optional[CalibrationRecord] = None

    @model_validator(mode="after")
    def _reference(self) -> "RegisterEntry":
        record = self.calibration_record
        if self.calibration == "calibrated_against_pilot":
            if record is None:
                raise ValueError(f"{self.id}: calibrated_against_pilot needs a calibration_record")
            if record.parameter_id != self.id:
                raise ValueError(f"{self.id}: calibration_record is for {record.parameter_id}")
            if value_digest(record.value_after) != self.value_sha256:
                raise ValueError(f"{self.id}: calibration_record.value_after is not the registered value")
        elif record is not None:
            raise ValueError(f"{self.id}: a calibration_record belongs only to a calibrated_against_pilot entry")
        if self.calibration == "expert_reviewed" and not (self.calibration_reference or "").strip():
            raise ValueError(f"{self.id}: a calibrated entry needs a calibration_reference")
        return self

    @model_serializer(mode="wrap")
    def _omit_empty_record(self, handler):
        # Uncalibrated entries serialise exactly as before the field existed, so the register's bytes
        # (and its digest in run reports) do not change until something is actually calibrated.
        data = handler(self)
        if data.get("calibration_record") is None:
            data.pop("calibration_record", None)
        return data


class Register(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal[1] = 1
    synthetic_only: Literal[True] = True
    note: str = Field(min_length=1)
    entries: List[RegisterEntry]

    @model_validator(mode="after")
    def _unique(self) -> "Register":
        ids = [e.id for e in self.entries]
        if len(ids) != len(set(ids)):
            raise ValueError("register ids must be unique")
        return self

    def by_id(self) -> Dict[str, RegisterEntry]:
        return {e.id: e for e in self.entries}

    def sha256(self) -> str:
        return sha256(self.model_dump_json().encode("utf-8")).hexdigest()


class Parameter(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    kind: Kind
    value: object

    @property
    def value_sha256(self) -> str:
        return value_digest(self.value)

    @property
    def distribution(self) -> Optional[dict]:
        """The parameter's distribution, if it has one."""
        v = self.value
        if isinstance(v, dict) and "dist" in v:
            return v
        if isinstance(v, dict) and isinstance(v.get("duration"), dict):
            return v["duration"]
        return None


class RegisterError(ValueError):
    """A run would use parameters the register does not cover."""


def value_digest(value: object) -> str:
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def load_register(path: Path = DEFAULT_REGISTER) -> Register:
    return Register.model_validate_json(Path(path).read_text(encoding="utf-8"))


def load_register_reverting(path: Path = DEFAULT_REGISTER) -> Tuple[Register, List[str]]:
    """Load a register, reverting to ``uncalibrated`` any entry whose calibration no longer validates
    (record removed, edited, or not matching the registered value). Returns the register and those ids."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    reverted = []
    for raw in data.get("entries", []):
        if raw.get("calibration") == "calibrated_against_pilot" or raw.get("calibration_record") is not None:
            try:
                RegisterEntry.model_validate(raw)
            except ValidationError:
                raw.update({"calibration": "uncalibrated", "calibration_reference": None})
                raw.pop("calibration_record", None)
                reverted.append(str(raw.get("id")))
    return Register.model_validate(data), sorted(reverted)


# -- parameter collection ------------------------------------------------------------
def _leaves(obj: object, prefix: Tuple[str, ...]) -> Iterator[Tuple[Tuple[str, ...], object]]:
    """Distributions, flat tables, lists and scalars are leaves; other mappings recurse."""
    if isinstance(obj, dict):
        flat = all(not isinstance(v, (dict, list)) for v in obj.values())
        if prefix and ("dist" in obj or flat):
            yield prefix, obj
            return
        for key in sorted(obj):
            if not prefix and key in META_KEYS:
                continue
            yield from _leaves(obj[key], prefix + (str(key),))
    else:
        yield prefix, obj


def _dump(model: BaseModel) -> dict:
    return model.model_dump(mode="json", by_alias=True)


def collect_parameters(
    axes: ScenarioAxes,
    archetypes: Mapping[str, PartnerArchetype],
    graph: ActivityGraph,
    twin: BaseModel,
    att: BaseModel,
    behaviour: Optional[BaseModel] = None,
    operating_policy: Optional[BaseModel] = None,
    allocation: Optional[BaseModel] = None,
    decision_load: Optional[BaseModel] = None,
    authorisation: Optional[BaseModel] = None,
    fill_finish_reservation: Optional[BaseModel] = None,
    site_licensure: Optional[BaseModel] = None,
) -> Dict[str, Parameter]:
    params: Dict[str, Parameter] = {}

    def add(pid: str, kind: Kind, value: object) -> None:
        params[pid] = Parameter(id=pid, kind=kind, value=value)

    for path, value in _leaves(_dump(axes), ()):
        add("axes." + ".".join(path), "scenario_axis", value)
    for name in sorted(archetypes):
        for path, value in _leaves(_dump(archetypes[name]), ()):
            add(f"archetype.{name}." + ".".join(path), "partner_archetype", value)
    for activity in graph.activities:
        a = _dump(activity)
        base = f"graph.{graph.graph_id}.{activity.activity_id}"
        add(base + ".duration", "activity_graph", {"duration_days": a["duration_days"], "duration": a.get("duration")})
        add(base + ".dependencies", "activity_graph", {"depends_on": a["depends_on"], "requires": a["requires"]})
    add(f"graph.{graph.graph_id}.milestones", "activity_graph", dict(sorted(graph.milestones.items())))
    for prefix, kind, model in (("twin", "twin_config", twin), ("attestation", "attestation_config", att)):
        for path, value in _leaves(_dump(model), ()):
            add(f"{prefix}." + ".".join(path), kind, value)
    if behaviour is not None:
        for path, value in _leaves(_dump(behaviour), ()):
            add("behaviour." + ".".join(path), "behaviour_policy", value)
    if operating_policy is not None:
        for path, value in _leaves(_dump(operating_policy), ()):
            add("operating_policy." + ".".join(path), "operating_policy", value)
    if allocation is not None:
        for path, value in _leaves(_dump(allocation), ()):
            add("allocation." + ".".join(path), "allocation_policy", value)
    if decision_load is not None:
        for path, value in _leaves(_dump(decision_load), ()):
            kind: Kind = {"decision_delay": "decision_delay_assumption",
                          "escalation_wait": "escalation_wait_option"}.get(path[0], "decision_load_policy")
            add("decision_load." + ".".join(path), kind, value)
    if authorisation is not None:
        for path, value in _leaves(_dump(authorisation), ()):
            add("authorisation." + ".".join(path), "authorisation_step", value)
    if fill_finish_reservation is not None:
        for path, value in _leaves(_dump(fill_finish_reservation), ()):
            add("fill_finish_reservation." + ".".join(path), "fill_finish_reservation", value)
    if site_licensure is not None:
        for path, value in _leaves(_dump(site_licensure), ()):
            add("site_licensure." + ".".join(path), "site_licensure_step", value)
    return dict(sorted(params.items()))


def _pinned(value: object) -> bool:
    if isinstance(value, dict):
        return value.get("dist") == "pinned" or any(_pinned(v) for v in value.values())
    if isinstance(value, list):
        return any(_pinned(v) for v in value)
    return False


class CheckResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    missing: List[str]
    stale: List[str]
    pinned: List[str]
    unused: List[str]

    @property
    def ok(self) -> bool:
        return not (self.missing or self.stale or self.pinned)

    def message(self) -> str:
        parts = []
        if self.missing:
            parts.append("unregistered parameter(s): " + ", ".join(self.missing))
        if self.stale:
            parts.append("changed since registered: " + ", ".join(self.stale))
        if self.pinned:
            parts.append("pinned value(s) outside a sensitivity run: " + ", ".join(self.pinned))
        return "; ".join(parts) or "register covers every parameter"


def check(register: Register, params: Mapping[str, Parameter]) -> CheckResult:
    entries = register.by_id()
    return CheckResult(
        missing=sorted(p for p in params if p not in entries),
        stale=sorted(p for p, v in params.items() if p in entries and entries[p].value_sha256 != v.value_sha256),
        pinned=sorted(p for p, v in params.items() if _pinned(v.value)),
        unused=sorted(e for e in entries if e not in params),
    )


def require_registered(register: Register, params: Mapping[str, Parameter]) -> CheckResult:
    result = check(register, params)
    if not result.ok:
        raise RegisterError(result.message())
    return result


def calibration_counts(register: Register, params: Iterable[str]) -> Dict[str, int]:
    entries = register.by_id()
    counts: Dict[str, int] = {}
    for pid in params:
        status = entries[pid].calibration
        counts[status] = counts.get(status, 0) + 1
    return dict(sorted(counts.items()))


def updated_register(register: Optional[Register], params: Mapping[str, Parameter], note: str) -> Register:
    """Add missing entries and refresh changed ones (resetting their calibration). Unused entries stay."""
    old = register.by_id() if register else {}
    entries = dict(old)
    for pid, param in params.items():
        if _pinned(param.value):
            raise RegisterError(f"refusing to register a pinned value: {pid}")
        prior = old.get(pid)
        if prior is None:
            entries[pid] = RegisterEntry(id=pid, kind=param.kind, source=DEFAULT_SOURCE[param.kind],
                                         value_sha256=param.value_sha256)
        elif prior.value_sha256 != param.value_sha256:
            entries[pid] = RegisterEntry(id=pid, kind=prior.kind, source=prior.source,
                                         value_sha256=param.value_sha256)
    return Register(note=register.note if register else note, entries=[entries[k] for k in sorted(entries)])


def calibrate(register: Register, params: Mapping[str, Parameter], record: CalibrationRecord) -> Register:
    """Mark one entry ``calibrated_against_pilot`` under ``record``.

    Refused unless the parameter is in use and registered, the register is current for it, and the
    record's ``value_after`` is the value the fixtures now hold (change the fixture to the fitted value,
    ``--write``, then calibrate). The record's own validators require a passing held-out backtest.
    """
    pid = record.parameter_id
    entries = register.by_id()
    if pid not in params:
        raise RegisterError(f"{pid} is not a parameter of these fixtures")
    if pid not in entries:
        raise RegisterError(f"{pid} is not registered; run --write first")
    current = params[pid]
    if entries[pid].value_sha256 != current.value_sha256:
        raise RegisterError(f"{pid} changed since registered; run --write first")
    if value_digest(record.value_after) != current.value_sha256:
        raise RegisterError(f"{pid}: the record's value_after is not the fixture's current value")
    entries[pid] = entries[pid].model_copy(update={"calibration": "calibrated_against_pilot",
                                                   "calibration_record": record})
    entries[pid] = RegisterEntry.model_validate(entries[pid].model_dump())
    return Register(note=register.note, entries=[entries[k] for k in sorted(entries)])


def write_register(register: Register, path: Path) -> None:
    Path(path).write_bytes((json.dumps(json.loads(register.model_dump_json()), indent=2) + "\n").encode("utf-8"))


def default_parameters() -> Dict[str, Parameter]:
    """Parameters of the default fixtures: axes, all archetypes, the twin's graph, twin, adapter, behaviour,
    operating-policy, allocation-policy, Day-0 decision-load, authorisation-step, fill-finish reservation and
    site-licensure configs, plus every opt-in assumption set's patched parameters under their own ids."""
    from simulation.behaviour.negotiation import load_behaviour_config
    from simulation.day0.decision_load import load_decision_load_config
    from simulation.scenarios.generator import load_axes
    from simulation.twin.attestation import load_config
    from simulation.twin.authorisation import load_authorisation_config
    from simulation.twin.des import (load_allocation_config, load_fill_finish_reservation_config, load_graph,
                                     load_twin_config)
    from simulation.twin.federation import load_archetypes
    from simulation.twin.operating_states import load_policy
    from simulation.twin.site_licensure import load_site_licensure_config

    from simulation.assumption_sets.overlay import assumption_set_parameters, available, load_assumption_set

    twin = load_twin_config()
    params = collect_parameters(load_axes(), load_archetypes(), load_graph(twin.graph), twin, load_config(),
                                load_behaviour_config(), operating_policy=load_policy(),
                                allocation=load_allocation_config(), decision_load=load_decision_load_config(),
                                authorisation=load_authorisation_config(),
                                fill_finish_reservation=load_fill_finish_reservation_config(),
                                site_licensure=load_site_licensure_config())
    for name in available():  # opt-in alternative values, each under its own assumption_set.<name>.* id
        params.update(assumption_set_parameters(load_assumption_set(name)))
    return dict(sorted(params.items()))


NOTE = ("Simulation register (design Part VI section 7.4). One entry per modelling assumption, with its source, "
        "calibration status and the SHA-256 of its value. Every value is an illustrative, uncalibrated planning "
        "assumption over synthetic data; none is a measurement.")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check or update the simulation register")
    parser.add_argument("--register", type=Path, default=DEFAULT_REGISTER)
    parser.add_argument("--write", action="store_true", help="add missing entries and refresh changed ones")
    parser.add_argument("--calibrate", type=Path, metavar="RECORD_JSON",
                        help="mark one entry calibrated_against_pilot under a calibration record")
    args = parser.parse_args(argv)
    params = default_parameters()
    if args.write:
        existing, reverted = load_register_reverting(args.register) if args.register.exists() else (None, [])
        register = updated_register(existing, params, NOTE)
        write_register(register, args.register)
        if reverted:
            print("calibration reverted to uncalibrated (record missing or invalid): " + ", ".join(reverted))
        print(f"wrote {len(register.entries)} entries to {args.register}")
        return 0
    existing = load_register(args.register) if args.register.exists() else None
    if args.calibrate:
        if existing is None:
            parser.error(f"no register at {args.register}; run with --write")
        try:
            record = CalibrationRecord.model_validate_json(args.calibrate.read_text(encoding="utf-8"))
            register = calibrate(existing, params, record)
        except (ValueError, RegisterError) as exc:
            print(f"calibration refused: {exc}", file=sys.stderr)
            return 1
        write_register(register, args.register)
        print(f"{record.parameter_id}: calibrated_against_pilot ({record.method}, {record.calibrated_on})")
        return 0
    if existing is None:
        parser.error(f"no register at {args.register}; run with --write")
    result = check(existing, params)
    print(result.message())
    if result.unused:
        print("registered but unused by the default fixtures: " + ", ".join(result.unused))
    return 0 if result.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
