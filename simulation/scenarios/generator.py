"""Generate synthetic outbreak scenarios by sampling independent axes.

Each axis draws from its own named random stream, so changing one axis's
configuration never changes what another axis draws for the same seed and
replicate. The generator returns the public ``OutbreakScenario`` and the hidden
``ScenarioTruth`` as separate objects; only the scenario may be shown during a run.

    python simulation/scenarios/generator.py --seed 42 --replicates 3 --nodes 12

Output is synthetic and illustrative. It is not a forecast and authorizes nothing.
"""

from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
from random import Random
import sys
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas")]

from open_readiness_schemas.outbreak import (  # noqa: E402
    NOVEL_ARCHETYPE,
    MaterialShock,
    NetworkState,
    OfflineWindow,
    OutbreakScenario,
    PathogenProfile,
    PlatformDecision,
    ScenarioAxes,
    ScenarioTiming,
    ScenarioTruth,
)
from open_readiness_schemas.simulation import RandomStreams  # noqa: E402

DEFAULT_AXES = ROOT / "simulation/fixtures/scenario_axes.json"

STREAMS = ("pathogen", "platform", "network", "materials", "data_maturity", "signal")


def load_axes(path: Path = DEFAULT_AXES) -> ScenarioAxes:
    return ScenarioAxes.model_validate_json(Path(path).read_text(encoding="utf-8"))


def axes_digest(axes: ScenarioAxes) -> str:
    return sha256(axes.model_dump_json(by_alias=True).encode("utf-8")).hexdigest()


def synthetic_node_ids(count: int) -> List[str]:
    if count < 0:
        raise ValueError("node count must be non-negative")
    return [f"VP-{i:02d}" for i in range(1, count + 1)]


def _choose(rng: Random, weights: Dict[str, float]) -> str:
    keys = sorted(weights)  # file order must not change results
    return rng.choices(keys, weights=[weights[k] for k in keys], k=1)[0]


def _days(value: float) -> int:
    return max(0, int(round(value)))


def generate_scenario(
    axes: ScenarioAxes,
    seed: int,
    replicate: int = 0,
    node_ids: Sequence[str] = (),
    *,
    force_archetype: Optional[str] = None,
    force_offline_count: Optional[int] = None,
) -> Tuple[OutbreakScenario, ScenarioTruth]:
    """Sample one scenario. ``force_*`` pin a stratum for stratified Monte-Carlo.

    A forced axis still consumes its draws, so every other draw in that stream
    stays where it would have been. Forced scenarios carry a stratum suffix in
    their id, so they never share an id with an unforced scenario.
    """
    nodes = sorted(node_ids)
    if len(set(nodes)) != len(nodes) or any(not n for n in nodes):
        raise ValueError("node_ids must be unique and nonempty")
    if force_archetype is not None and force_archetype not in axes.pathogen_archetypes:
        raise ValueError(f"unknown pathogen archetype {force_archetype!r}")
    if force_offline_count is not None and force_offline_count < 0:
        raise ValueError("force_offline_count must be non-negative")
    streams = RandomStreams(seed, replicate)
    digest = axes_digest(axes)
    scenario_id = f"SCN-{digest[:8]}-{seed}-{replicate:04d}"
    if force_archetype is not None or force_offline_count is not None:
        parts = [force_archetype or "any", "any" if force_offline_count is None else f"off{force_offline_count}"]
        scenario_id += "-S-" + "-".join(parts)

    # Pathogen: coarse archetype label only.
    rng = streams.stream("pathogen")
    archetype = _choose(rng, axes.pathogen_archetypes)
    if force_archetype is not None:
        archetype = force_archetype
    novelty = _choose(rng, axes.novelty)
    if archetype == NOVEL_ARCHETYPE:
        novelty = "unknown"
    pathogen = PathogenProfile(
        archetype=archetype,
        novelty=novelty,
        sequence_available_day=_days(axes.sequence_available_day.sample(rng)),
    )

    # Platform decision (public) and fit (hidden truth).
    rng = streams.stream("platform")
    candidates = list(axes.platform.candidates)
    forced = rng.random() < axes.platform.forced_probability
    platform = PlatformDecision(
        selection_mode="forced" if forced else "agent_choice",
        candidate_platforms=candidates,
        forced_platform=rng.choice(candidates) if forced else None,
    )
    truth = ScenarioTruth(
        scenario_id=scenario_id,
        platform_fit={p: _choose(rng, axes.platform.fit_weights) for p in candidates},
    )

    # Network: which synthetic nodes are offline on Day 0, and whether they return.
    rng = streams.stream("network")
    drawn_count = int(axes.network.offline_count.sample(rng))
    if force_offline_count is not None:
        drawn_count = force_offline_count
    offline_count = min(len(nodes), drawn_count)
    offline = sorted(rng.sample(nodes, offline_count))
    schedule = []
    for node in offline:
        returns = rng.random() < axes.network.return_probability
        to_day = max(1, _days(axes.network.return_day.sample(rng))) if returns else None
        schedule.append(OfflineWindow(node=node, from_day=0, to_day=to_day))
    degraded = [n for n in nodes if n not in offline and rng.random() < axes.network.degraded_probability]
    network = NetworkState(offline_schedule=schedule, degraded_connectivity=degraded)

    # Material shocks: each category independently.
    rng = streams.stream("materials")
    shocks = []
    for material in sorted(set(axes.material_shocks.materials)):
        if rng.random() < axes.material_shocks.per_material_probability:
            multiplier = max(1.01, axes.material_shocks.lead_time_multiplier.sample(rng))
            shocks.append(MaterialShock(material=material, lead_time_multiplier=round(multiplier, 3)))

    # Data maturity overrides per node.
    rng = streams.stream("data_maturity")
    overlay = {
        n: _choose(rng, axes.data_maturity.weights)
        for n in nodes
        if rng.random() < axes.data_maturity.per_node_override_probability
    }

    # Warning before Day 0.
    rng = streams.stream("signal")
    signal = _choose(rng, axes.signal.weights)
    timing = ScenarioTiming(signal=signal, enhanced_assessment_trigger=axes.signal.lead_days.get(signal))

    label = (
        f"Synthetic {archetype.replace('_', ' ')}, novelty {novelty}, "
        f"{len(offline)} node(s) offline on Day 0, {len(shocks)} material shock(s)"
    )
    scenario = OutbreakScenario(
        scenario_id=scenario_id,
        seed=seed,
        replicate=replicate,
        axes_sha256=digest,
        label=label,
        pathogen=pathogen,
        platform=platform,
        network_state=network,
        material_shocks=shocks,
        data_maturity_overlay=overlay,
        timing=timing,
    )
    return scenario, truth


def generate_batch(
    axes: ScenarioAxes, seed: int, replicates: int, node_ids: Sequence[str]
) -> Iterable[Tuple[OutbreakScenario, ScenarioTruth]]:
    for replicate in range(replicates):
        yield generate_scenario(axes, seed, replicate, node_ids)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--axes", type=Path, default=DEFAULT_AXES)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--replicates", type=int, default=1)
    parser.add_argument("--nodes", type=int, default=12, help="number of synthetic node ids VP-01..VP-NN")
    parser.add_argument("--truth-out", type=Path, help="write hidden truth here instead of discarding it")
    args = parser.parse_args(argv)
    if args.replicates < 1 or args.seed < 0:
        parser.error("--replicates must be >= 1 and --seed >= 0")

    axes = load_axes(args.axes)
    scenarios, truths = [], []
    for scenario, truth in generate_batch(axes, args.seed, args.replicates, synthetic_node_ids(args.nodes)):
        scenarios.append(scenario.model_dump(mode="json"))
        truths.append(truth.model_dump(mode="json"))
    print(json.dumps(scenarios, indent=2))
    if args.truth_out:
        args.truth_out.write_text(json.dumps(truths, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
