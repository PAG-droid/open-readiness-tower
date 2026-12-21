"""Simulation primitives: parameter distributions, provenance, and seeded streams.

These types support the synthetic simulation track (virtual partners, outbreak
scenarios, Monte-Carlo replicates). They contain no partner data and no
operational logic. Every sampled value is a modelling assumption, not evidence.

Distributions use the field names of the design specification, for example
``{"dist": "triangular", "low": 3, "mode": 7, "high": 14}`` or
``{"dist": "poisson", "lambda": 2.0}``, so specification fixtures validate as-is.
Sampling uses only the standard library and an explicit ``random.Random``.
"""

from __future__ import annotations

from hashlib import sha256
import math
from random import Random
from typing import Annotated, Dict, Literal, Union

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator


Provenance = Literal["synthetic", "simulated"]
"""Origin of a non-operational record.

``synthetic``: hand-authored fixture data. ``simulated``: produced by a simulator
run. Neither is operational evidence; neither may move a live readiness metric.
"""


_FINITE = {"allow_inf_nan": False}


class _DistBase(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)


class Triangular(_DistBase):
    dist: Literal["triangular"] = "triangular"
    low: float = Field(**_FINITE)
    mode: float = Field(**_FINITE)
    high: float = Field(**_FINITE)

    @model_validator(mode="after")
    def _ordered(self) -> "Triangular":
        if not self.low <= self.mode <= self.high:
            raise ValueError("triangular requires low <= mode <= high")
        if self.low == self.high:
            raise ValueError("triangular requires low < high")
        return self

    def sample(self, rng: Random) -> float:
        return rng.triangular(self.low, self.high, self.mode)


class Uniform(_DistBase):
    dist: Literal["uniform"] = "uniform"
    low: float = Field(**_FINITE)
    high: float = Field(**_FINITE)

    @model_validator(mode="after")
    def _ordered(self) -> "Uniform":
        if not self.low < self.high:
            raise ValueError("uniform requires low < high")
        return self

    def sample(self, rng: Random) -> float:
        return rng.uniform(self.low, self.high)


class Beta(_DistBase):
    """Beta(a, b) on [0, 1], e.g. a competence or completeness fraction."""

    dist: Literal["beta"] = "beta"
    a: float = Field(gt=0, **_FINITE)
    b: float = Field(gt=0, **_FINITE)

    def sample(self, rng: Random) -> float:
        return rng.betavariate(self.a, self.b)


class Poisson(_DistBase):
    """Poisson count with mean ``lambda`` (field name ``lam`` in Python)."""

    dist: Literal["poisson"] = "poisson"
    lam: float = Field(alias="lambda", gt=0, le=1e7, **_FINITE)

    def sample(self, rng: Random) -> int:
        if self.lam < 10:
            return _poisson_knuth(self.lam, rng)
        return _poisson_ptrs(self.lam, rng)


class LogNormal(_DistBase):
    """exp(N(mu, sigma)); median exp(mu)."""

    dist: Literal["lognormal"] = "lognormal"
    mu: float = Field(**_FINITE)
    sigma: float = Field(gt=0, **_FINITE)

    def sample(self, rng: Random) -> float:
        return rng.lognormvariate(self.mu, self.sigma)


class Geometric(_DistBase):
    """Failures before the first success: support 0, 1, 2, ...; mean (1 - p) / p."""

    dist: Literal["geometric"] = "geometric"
    p: float = Field(gt=0, le=1, **_FINITE)

    def sample(self, rng: Random) -> int:
        if self.p == 1:
            return 0
        # 1 - random() lies in (0, 1], so the logarithm is defined.
        return math.floor(math.log(1.0 - rng.random()) / math.log1p(-self.p))


BaseDist = Annotated[
    Union[Triangular, Uniform, Beta, Poisson, LogNormal, Geometric],
    Field(discriminator="dist"),
]


class Pinned(_DistBase):
    """A distribution held at one value, for one-at-a-time sensitivity runs only.

    ``sample`` draws from the original distribution and discards the result, so
    the stream advances exactly as it would have and every other draw keeps its
    common random number. The simulation register rejects pinned values in the
    inputs of a registered run.
    """

    dist: Literal["pinned"] = "pinned"
    value: float = Field(**_FINITE)
    of: BaseDist

    def sample(self, rng: Random) -> float:
        self.of.sample(rng)
        return self.value


Dist = Annotated[
    Union[Triangular, Uniform, Beta, Poisson, LogNormal, Geometric, Pinned],
    Field(discriminator="dist"),
]
"""A parameter distribution. A bare number is rejected where a ``Dist`` is required."""


def _fraction_pin(dist):
    if isinstance(dist, Pinned) and (not isinstance(dist.of, Beta) or not 0 <= dist.value <= 1):
        raise ValueError("a pinned fraction must pin a beta distribution at a value in [0, 1]")
    return dist


FractionDist = Annotated[
    Union[Beta, Pinned],
    Field(discriminator="dist"),
    AfterValidator(_fraction_pin),
]
"""A distribution on [0, 1]: a ``Beta``, or a ``Beta`` pinned at a value in [0, 1] for sensitivity."""


def _poisson_knuth(lam: float, rng: Random) -> int:
    limit = math.exp(-lam)
    k, product = 0, rng.random()
    while product > limit:
        k += 1
        product *= rng.random()
    return k


def _poisson_ptrs(lam: float, rng: Random) -> int:
    """Hörmann (1993) transformed rejection with squeeze, for lam >= 10."""
    slam = math.sqrt(lam)
    loglam = math.log(lam)
    b = 0.931 + 2.53 * slam
    a = -0.059 + 0.02483 * b
    invalpha = 1.1239 + 1.1328 / (b - 3.4)
    vr = 0.9277 - 3.6224 / (b - 2)
    while True:
        u = rng.random() - 0.5
        v = rng.random()
        us = 0.5 - abs(u)
        k = math.floor((2 * a / us + b) * u + lam + 0.43)
        if us >= 0.07 and v <= vr:
            return k
        if k < 0 or (us < 0.013 and v > us):
            continue
        if (math.log(v) + math.log(invalpha) - math.log(a / (us * us) + b)) <= (
            -lam + k * loglam - math.lgamma(k + 1)
        ):
            return k


def derive_seed(base_seed: int, replicate: int, stream: str) -> int:
    """Derive an independent 64-bit seed for one named stream of one replicate."""
    if base_seed < 0 or replicate < 0:
        raise ValueError("base_seed and replicate must be non-negative")
    if not stream:
        raise ValueError("stream name must be nonempty")
    digest = sha256(f"{base_seed}:{replicate}:{stream}".encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big")


class RandomStreams:
    """Named, independent random streams for one simulation replicate.

    Each stream is seeded from ``(base_seed, replicate, name)`` only, so drawing
    more values from one stream never shifts another. Two experiment arms that use
    the same seed and stream names therefore share common random numbers.
    """

    def __init__(self, base_seed: int, replicate: int = 0) -> None:
        derive_seed(base_seed, replicate, "_validate")
        self.base_seed = base_seed
        self.replicate = replicate
        self._streams: Dict[str, Random] = {}

    def stream(self, name: str) -> Random:
        if name not in self._streams:
            self._streams[name] = Random(derive_seed(self.base_seed, self.replicate, name))
        return self._streams[name]

    def sample(self, dist: "Dist", stream: str) -> float | int:
        return dist.sample(self.stream(stream))


__all__ = [
    "BaseDist",
    "Beta",
    "Dist",
    "FractionDist",
    "Pinned",
    "Geometric",
    "LogNormal",
    "Poisson",
    "Provenance",
    "RandomStreams",
    "Triangular",
    "Uniform",
    "derive_seed",
]
