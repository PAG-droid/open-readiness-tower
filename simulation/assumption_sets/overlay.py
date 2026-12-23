"""Opt-in alternative assumption sets: named overlays on the default fixtures.

    python simulation/assumption_sets/overlay.py --list
    python simulation/assumption_sets/overlay.py --show pandemic_observed

An assumption set (``simulation/fixtures/assumption_sets/<name>.json``) replaces
chosen register parameters with alternative values. A patch's ``target`` is the
register id of the parameter it replaces, and its value has the same shape as
that parameter's registered value:

- ``archetype.<archetype>.<path>``: a partner-archetype field (for example
  ``capability.tech_transfer_speed``);
- ``graph.<graph_id>.<activity>.duration``: an activity's ``duration_days`` and
  ``duration`` distribution;
- ``authorisation.<field>``: an input of the opt-in authorisation step
  (``simulation/fixtures/authorisation_step.json``), applied by
  ``apply_authorisation`` and used only when a run also switches that step on;
- ``site_licensure.<field>``: an input of the opt-in site-licensure step
  (``simulation/fixtures/site_licensure_step.json``), applied by
  ``apply_site_licensure`` and used only when a run also switches that step on.

A patch gives its value inline (``value``) or names one of the set's
``definitions`` (``value_ref``), so a shared value (one review-time distribution
per regulatory pathway, say) is written once. ``group`` labels patches that
belong together, so a comparison can apply one group at a time.

Nothing changes unless a run opts in (``run_mc.py --assumption-set NAME``). A
patched parameter is registered under its own id,
``assumption_set.<name>.<target>``, so the default entries and their value
hashes stay exactly as they are. Every value is an illustrative, uncalibrated
prior: an assumption set informs priors and calibrates nothing.
"""

from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
from typing import Any, Dict, List, Literal, Mapping, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas")]

from pydantic import BaseModel, ConfigDict, Field, model_validator  # noqa: E402

from open_readiness_schemas.partners import PartnerArchetype  # noqa: E402
from services.constraint_solver.critical_path import ActivityGraph  # noqa: E402

SETS_DIR = ROOT / "simulation/fixtures/assumption_sets"
REGISTER_PREFIX = "assumption_set"
KIND = "assumption_set"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Patch(_Strict):
    target: str = Field(pattern=r"^(archetype\.[a-z_]+\.[A-Za-z0-9_.]+|graph\.[a-z0-9_]+\.[a-z0-9_]+\.duration"
                               r"|authorisation\.[a-z_]+|site_licensure\.[a-z_]+)$")
    group: str = Field(pattern=r"^[a-z0-9_]+$")
    value: Optional[Any] = None
    value_ref: Optional[str] = None
    note: str = Field(min_length=1)

    @model_validator(mode="after")
    def _one_value(self) -> "Patch":
        if (self.value is None) == (self.value_ref is None):
            raise ValueError(f"{self.target}: give exactly one of value and value_ref")
        return self


class AssumptionSet(_Strict):
    schema_version: Literal[1] = 1
    synthetic_only: Literal[True] = True
    name: str = Field(pattern=r"^[a-z0-9_]+$", max_length=60)
    note: str = Field(min_length=1)
    source: str = Field(min_length=1)
    definitions: Dict[str, Any] = Field(default_factory=dict)
    patches: List[Patch] = Field(min_length=1)

    @model_validator(mode="after")
    def _consistent(self) -> "AssumptionSet":
        targets = [p.target for p in self.patches]
        if len(set(targets)) != len(targets):
            raise ValueError("each target may be patched once")
        unknown = sorted({p.value_ref for p in self.patches if p.value_ref is not None} - set(self.definitions))
        if unknown:
            raise ValueError(f"value_ref names no definition: {unknown}")
        return self

    def values(self) -> Dict[str, Any]:
        """Target register id -> replacement value (definitions resolved)."""
        return {p.target: (self.definitions[p.value_ref] if p.value_ref is not None else p.value)
                for p in self.patches}

    def groups(self) -> List[str]:
        return sorted({p.group for p in self.patches})

    def subset(self, groups: Sequence[str]) -> "AssumptionSet":
        """The same set restricted to the patches of ``groups`` (for one-group-at-a-time attribution)."""
        unknown = sorted(set(groups) - set(self.groups()))
        if unknown:
            raise ValueError(f"unknown groups {unknown}; this set has {self.groups()}")
        patches = [p for p in self.patches if p.group in groups]
        refs = {p.value_ref for p in patches if p.value_ref is not None}
        return self.model_copy(update={"patches": patches,
                                       "definitions": {k: v for k, v in self.definitions.items() if k in refs}})

    def register_id(self, target: str) -> str:
        return f"{REGISTER_PREFIX}.{self.name}.{target}"

    def sha256(self) -> str:
        return sha256(self.model_dump_json().encode("utf-8")).hexdigest()

    def record(self, used: Sequence[str]) -> dict:
        """What a run report records about the set (only when a run opts in)."""
        return {"name": self.name, "sha256": self.sha256(), "source": self.source,
                "groups": self.groups(), "patched_parameters": sorted(used),
                "note": "Opt-in alternative assumptions; they inform priors and calibrate nothing."}


def available(directory: Path = SETS_DIR) -> List[str]:
    return sorted(p.stem for p in Path(directory).glob("*.json"))


def load_assumption_set(name_or_path: str | Path, directory: Path = SETS_DIR) -> AssumptionSet:
    """Load a set by name (a file in ``simulation/fixtures/assumption_sets/``) or by path."""
    path = Path(name_or_path)
    if not path.suffix:
        path = Path(directory) / f"{name_or_path}.json"
    if not path.exists():
        raise ValueError(f"no assumption set {name_or_path!r}; available: {available(directory)}")
    aset = AssumptionSet.model_validate_json(path.read_text(encoding="utf-8"))
    if aset.name != path.stem:
        raise ValueError(f"{path.name}: name must match the file name")
    return aset


def _set_path(data: dict, path: Sequence[str], value: Any, target: str) -> None:
    node = data
    for key in path[:-1]:
        if not isinstance(node, dict) or key not in node:
            raise ValueError(f"{target}: no such parameter")
        node = node[key]
    if not isinstance(node, dict) or path[-1] not in node:
        raise ValueError(f"{target}: no such parameter")
    node[path[-1]] = value


def apply(aset: AssumptionSet, archetypes: Mapping[str, PartnerArchetype],
          graph: ActivityGraph) -> Tuple[Dict[str, PartnerArchetype], ActivityGraph]:
    """Return copies of ``archetypes`` and ``graph`` with the set's patches applied.

    A patch on an archetype the library does not hold, or on another graph, is
    an error; so is a target that names no existing field. Inputs are not modified.
    ``authorisation.*`` and ``site_licensure.*`` patches are left to ``apply_authorisation`` and
    ``apply_site_licensure``.
    """
    library = dict(archetypes)
    dumps: Dict[str, dict] = {}
    graph_data: Optional[dict] = None
    for target, value in aset.values().items():
        kind, rest = target.split(".", 1)
        if kind == "archetype":
            name, _, path = rest.partition(".")
            if name not in library:
                raise ValueError(f"{target}: unknown archetype {name!r}")
            data = dumps.setdefault(name, library[name].model_dump(mode="json", by_alias=True))
            _set_path(data, path.split("."), json.loads(json.dumps(value)), target)
        elif kind == "graph":
            graph_id, activity_id, _ = rest.split(".")
            if graph_id != graph.graph_id:
                raise ValueError(f"{target}: the run uses graph {graph.graph_id!r}")
            if graph_data is None:
                graph_data = graph.model_dump(mode="json", by_alias=True)
            match = [a for a in graph_data["activities"] if a["activity_id"] == activity_id]
            if not match:
                raise ValueError(f"{target}: no activity {activity_id!r}")
            if not isinstance(value, dict) or set(value) != {"duration_days", "duration"}:
                raise ValueError(f"{target}: value needs exactly duration_days and duration")
            match[0].update(json.loads(json.dumps(value)))
    for name, data in dumps.items():
        library[name] = PartnerArchetype.model_validate(data)
    return library, (ActivityGraph.model_validate(graph_data) if graph_data is not None else graph)


def apply_authorisation(aset: AssumptionSet, config):
    """Return a copy of an ``AuthorisationConfig`` with the set's ``authorisation.*`` patches applied.

    A target naming no field of the config is an error. The input is not modified.
    """
    from simulation.twin.authorisation import AuthorisationConfig

    data = json.loads(config.model_dump_json())
    changed = False
    for target, value in aset.values().items():
        if target.startswith("authorisation."):
            _set_path(data, target.split(".")[1:], json.loads(json.dumps(value)), target)
            changed = True
    return AuthorisationConfig.model_validate(data) if changed else config


def apply_site_licensure(aset: AssumptionSet, config):
    """Return a copy of a ``SiteLicensureConfig`` with the set's ``site_licensure.*`` patches applied.

    A target naming no field of the config is an error. The input is not modified.
    """
    from simulation.twin.site_licensure import SiteLicensureConfig

    data = json.loads(config.model_dump_json())
    changed = False
    for target, value in aset.values().items():
        if target.startswith("site_licensure."):
            _set_path(data, target.split(".")[1:], json.loads(json.dumps(value)), target)
            changed = True
    return SiteLicensureConfig.model_validate(data) if changed else config


def registered_parameters(params: Mapping[str, Any], aset: AssumptionSet) -> Dict[str, Any]:
    """Rename the patched parameters of a run to their own register ids (``assumption_set.<name>.<target>``).

    ``params`` maps id -> ``simulation.register.check.Parameter`` for parameters
    collected from the patched fixtures. Targets the run does not use (an
    archetype outside its arms) are simply absent.
    """
    targets = set(aset.values())
    out = {}
    for pid, param in params.items():
        if pid in targets:
            new_id = aset.register_id(pid)
            out[new_id] = param.model_copy(update={"id": new_id, "kind": KIND})
        else:
            out[pid] = param
    return dict(sorted(out.items()))


def assumption_set_parameters(aset: AssumptionSet) -> Dict[str, Any]:
    """Every patched parameter of ``aset`` over the full default library, under its own register id."""
    from simulation.register.check import collect_parameters
    from simulation.scenarios.generator import load_axes
    from simulation.twin.attestation import load_config
    from simulation.twin.authorisation import load_authorisation_config
    from simulation.twin.des import load_graph, load_twin_config
    from simulation.twin.federation import load_archetypes
    from simulation.twin.site_licensure import load_site_licensure_config

    twin = load_twin_config()
    library, graph = apply(aset, load_archetypes(), load_graph(twin.graph))
    params = collect_parameters(load_axes(), library, graph, twin, load_config(),
                                authorisation=apply_authorisation(aset, load_authorisation_config()),
                                site_licensure=apply_site_licensure(aset, load_site_licensure_config()))
    missing = sorted(set(aset.values()) - set(params))
    if missing:
        raise ValueError(f"{aset.name}: targets that are not register parameters: {missing}")
    renamed = registered_parameters({k: params[k] for k in aset.values()}, aset)
    return renamed


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="List or show opt-in alternative assumption sets")
    parser.add_argument("--list", action="store_true", help="list the available sets")
    parser.add_argument("--show", metavar="NAME", help="print a set's patched parameters and values")
    args = parser.parse_args(argv)
    if args.show:
        aset = load_assumption_set(args.show)
        print(f"{aset.name} (opt-in; sources: {aset.source}). Informs priors; calibrates nothing.")
        for target, value in aset.values().items():
            print(f"  {target}: {json.dumps(value, sort_keys=True)}")
        return 0
    for name in available():
        print(name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
