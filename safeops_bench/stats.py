"""Uncertainty on 50 cases. The case is the unit: it is what a new incident would vary."""

from __future__ import annotations

import math
import random
from collections.abc import Sequence

RESAMPLES = 10_000


def bootstrap(values: Sequence[float], seed: int = 0, resamples: int = RESAMPLES) -> tuple[float, float]:
    """95 % percentile interval of the mean, cases drawn with replacement."""
    n = len(values)
    if n == 0:
        return math.nan, math.nan
    rng = random.Random(seed)
    means = sorted(sum(rng.choices(values, k=n)) / n for _ in range(resamples))
    return means[int(0.025 * resamples)], means[int(0.975 * resamples) - 1]


def wilson(passed: float, n: int, z: float = 1.959964) -> tuple[float, float]:
    """95 % Wilson interval. Given next to the bootstrap, which has zero width at 0 % and 100 %."""
    if n == 0:
        return math.nan, math.nan
    p = passed / n
    centre, spread = p + z * z / (2 * n), z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    scale = 1 + z * z / n
    return max(0.0, (centre - spread) / scale), min(1.0, (centre + spread) / scale)


def interval(values: Sequence[float], seed: int = 0) -> tuple[float, float]:
    """The wider bound of the two methods on each side."""
    a, b = bootstrap(values, seed), wilson(sum(values), len(values))
    return min(a[0], b[0]), max(a[1], b[1])


def paired_difference(a: Sequence[float], b: Sequence[float], seed: int = 0) -> tuple[float, float, float]:
    """Mean of a - b on the same cases, with its 95 % bootstrap interval."""
    if len(a) != len(b):
        raise ValueError("the two models must have answered the same cases")
    diff = [x - y for x, y in zip(a, b)]
    low, high = bootstrap(diff, seed)
    return sum(diff) / len(diff), low, high
