import math
from random import Random
from statistics import fmean

import pytest
from pydantic import BaseModel, TypeAdapter, ValidationError

from open_readiness_schemas.simulation import (
    Beta,
    Dist,
    Geometric,
    LogNormal,
    Poisson,
    Provenance,
    RandomStreams,
    Triangular,
    Uniform,
    derive_seed,
)


DIST = TypeAdapter(Dist)

SPEC_EXAMPLES = [
    {"dist": "triangular", "low": 3, "mode": 7, "high": 14},
    {"dist": "uniform", "low": 1.0, "high": 1.8},
    {"dist": "beta", "a": 6, "b": 2},
    {"dist": "poisson", "lambda": 2.0},
    {"dist": "lognormal", "mu": 0.0, "sigma": 0.3},
    {"dist": "geometric", "p": 0.3},
]


class Parameterised(BaseModel):
    changeover_days: Dist
    provenance: Provenance


@pytest.mark.parametrize("raw", SPEC_EXAMPLES)
def test_specification_notation_validates_and_round_trips(raw):
    dist = DIST.validate_python(raw)
    assert dist.dist == raw["dist"]
    assert DIST.validate_python(DIST.dump_python(dist, by_alias=True)) == dist


def test_bare_number_is_rejected_where_a_distribution_is_required():
    with pytest.raises(ValidationError):
        Parameterised(changeover_days=7, provenance="synthetic")
    with pytest.raises(ValidationError):
        Parameterised(changeover_days={"dist": "normal", "mu": 0, "sigma": 1}, provenance="synthetic")


def test_provenance_accepts_only_non_operational_origins():
    model = Parameterised(changeover_days=SPEC_EXAMPLES[0], provenance="simulated")
    assert model.provenance == "simulated"
    with pytest.raises(ValidationError):
        Parameterised(changeover_days=SPEC_EXAMPLES[0], provenance="live")


@pytest.mark.parametrize("raw", [
    {"dist": "triangular", "low": 5, "mode": 3, "high": 9},
    {"dist": "triangular", "low": 4, "mode": 4, "high": 4},
    {"dist": "uniform", "low": 2, "high": 2},
    {"dist": "beta", "a": 0, "b": 1},
    {"dist": "poisson", "lambda": 0},
    {"dist": "lognormal", "mu": 0, "sigma": 0},
    {"dist": "geometric", "p": 0},
    {"dist": "geometric", "p": 1.5},
    {"dist": "uniform", "low": 0, "high": float("inf")},
    {"dist": "beta", "a": 2, "b": 2, "extra": 1},
])
def test_invalid_parameters_are_rejected(raw):
    with pytest.raises(ValidationError):
        DIST.validate_python(raw)


def test_same_seed_gives_identical_sequences():
    def draws(seed):
        streams = RandomStreams(seed, replicate=3)
        return [streams.sample(DIST.validate_python(raw), "durations") for raw in SPEC_EXAMPLES * 50]

    assert draws(42) == draws(42)
    assert draws(42) != draws(43)


def test_extra_draws_in_one_stream_do_not_shift_another():
    baseline = RandomStreams(7)
    expected = [baseline.stream("durations").random() for _ in range(20)]

    perturbed = RandomStreams(7)
    for _ in range(1000):
        perturbed.stream("federation").random()
    assert [perturbed.stream("durations").random() for _ in range(20)] == expected


def test_replicates_and_streams_are_distinct():
    seeds = {derive_seed(1, r, s) for r in range(5) for s in ("federation", "durations", "shocks")}
    assert len(seeds) == 15
    assert derive_seed(1, 0, "durations") == derive_seed(1, 0, "durations")


@pytest.mark.parametrize("args", [(-1, 0, "x"), (0, -1, "x"), (0, 0, "")])
def test_seed_inputs_are_validated(args):
    with pytest.raises(ValueError):
        derive_seed(*args)


@pytest.mark.parametrize("dist,mean,tolerance", [
    (Triangular(low=3, mode=7, high=14), 8.0, 0.1),
    (Uniform(low=1.0, high=1.8), 1.4, 0.01),
    (Beta(a=6, b=2), 0.75, 0.005),
    (Poisson(**{"lambda": 2.0}), 2.0, 0.03),
    (Poisson(**{"lambda": 250.0}), 250.0, 0.4),
    (LogNormal(mu=0.0, sigma=0.3), math.exp(0.045), 0.01),
    (Geometric(p=0.3), 0.7 / 0.3, 0.05),
])
def test_sample_means_match_the_distribution(dist, mean, tolerance):
    rng = Random(2026)
    assert abs(fmean(dist.sample(rng) for _ in range(40_000)) - mean) < tolerance


def test_count_distributions_return_non_negative_integers():
    rng = Random(5)
    for dist in (Poisson(**{"lambda": 0.5}), Poisson(**{"lambda": 40}), Geometric(p=0.9), Geometric(p=1)):
        values = [dist.sample(rng) for _ in range(2000)]
        assert all(isinstance(v, int) and v >= 0 for v in values)
    assert Geometric(p=1).sample(rng) == 0


def test_distributions_are_immutable():
    dist = Uniform(low=0, high=1)
    with pytest.raises(ValidationError):
        dist.high = 2
