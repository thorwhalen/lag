"""Summaries, before/after comparisons and SLO checks over measurement values.

Pure standard library. Small samples are the normal case here (a probe run five
times, a client tool used by a handful of people), so every result carries its
``n``, intervals come from a bootstrap rather than a normal assumption, and
"insufficient data" is a verdict like any other.

>>> s = summarize([1.0, 2.0, 3.0, 4.0, 100.0])
>>> s['n'], s['median'], s['max']
(5, 3.0, 100.0)

>>> before = [1.00, 1.02, 0.98, 1.01, 0.99, 1.03, 0.97, 1.00]
>>> after = [0.50, 0.52, 0.49, 0.51, 0.50, 0.48, 0.53, 0.50]
>>> c = compare(before, after)
>>> c['verdict'], round(c['ratio'], 2)
('lower', 0.5)

>>> compare([1.0, 1.1], [0.5])['verdict']
'insufficient data'

>>> check_slo([0.4, 0.5, 0.6, 0.7, 2.0], {'stat': 'median', 'max': 1.0})['met']
True
"""

from __future__ import annotations

import math
import random
import statistics
from typing import Any, Callable, Iterable, Mapping, Sequence

#: Fewer values than this on either side and a comparison says so instead of guessing.
DFLT_MIN_N = 5


def _quantile(values: Sequence[float], q: float) -> float:
    """Linear-interpolated quantile (the 'inclusive' method), q in [0, 1]."""
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    position = q * (len(ordered) - 1)
    low = math.floor(position)
    high = math.ceil(position)
    fraction = position - low
    return float(ordered[low] + (ordered[high] - ordered[low]) * fraction)


def p95(values: Sequence[float]) -> float:
    """The 95th percentile."""
    return _quantile(values, 0.95)


STATS: dict[str, Callable[[Sequence[float]], float]] = {
    "median": lambda v: float(statistics.median(v)),
    "mean": lambda v: float(statistics.fmean(v)),
    "p95": p95,
    "p90": lambda v: _quantile(v, 0.90),
    "p99": lambda v: _quantile(v, 0.99),
    "min": lambda v: float(min(v)),
    "max": lambda v: float(max(v)),
}


def summarize(values: Iterable[float]) -> dict[str, Any]:
    """n, median, mean, p95, IQR, min and max of a set of values."""
    values = [float(v) for v in values if v is not None]
    if not values:
        return {"n": 0}
    return {
        "n": len(values),
        "median": STATS["median"](values),
        "mean": STATS["mean"](values),
        "p95": p95(values),
        "iqr": _quantile(values, 0.75) - _quantile(values, 0.25),
        "min": min(values),
        "max": max(values),
    }


def bootstrap_ci(
    values: Sequence[float],
    stat: Callable[[Sequence[float]], float] = statistics.median,
    *,
    n_boot: int = 2000,
    alpha: float = 0.05,
    seed: int = 0,
) -> tuple[float, float]:
    """Percentile bootstrap confidence interval of ``stat`` over ``values``.

    >>> lo, hi = bootstrap_ci([1, 2, 3, 4, 5, 6, 7, 8, 9])
    >>> lo <= 5 <= hi
    True
    """
    rng = random.Random(seed)
    values = list(values)
    estimates = sorted(
        stat([rng.choice(values) for _ in values]) for _ in range(n_boot)
    )
    return (
        _quantile(estimates, alpha / 2),
        _quantile(estimates, 1 - alpha / 2),
    )


def _bootstrap_diff_ci(a, b, *, stat, n_boot, alpha, seed):
    """Bootstrap interval of stat(b) - stat(a), resampling each side."""
    rng = random.Random(seed)
    diffs = sorted(
        stat([rng.choice(b) for _ in b]) - stat([rng.choice(a) for _ in a])
        for _ in range(n_boot)
    )
    return _quantile(diffs, alpha / 2), _quantile(diffs, 1 - alpha / 2)


def mann_whitney(a: Sequence[float], b: Sequence[float]) -> dict[str, float]:
    """Two-sided Mann-Whitney U test, normal approximation with tie correction.

    Returns ``U`` (for ``a``) and ``p``. With fewer than about eight values a side
    the approximation is rough; :func:`compare` reports the bootstrap interval
    alongside, and that interval is what its verdict rests on.

    >>> round(mann_whitney([1, 2, 3, 4, 5], [6, 7, 8, 9, 10])['p'], 3)
    0.012
    """
    n1, n2 = len(a), len(b)
    if n1 < 1 or n2 < 1 or n1 + n2 < 3:
        return {"U": float("nan"), "p": 1.0}
    pooled = sorted([(v, 0) for v in a] + [(v, 1) for v in b])
    ranks = [0.0] * len(pooled)
    tie_term = 0.0
    i = 0
    while i < len(pooled):
        j = i
        while j + 1 < len(pooled) and pooled[j + 1][0] == pooled[i][0]:
            j += 1
        rank = (i + j) / 2 + 1
        for k in range(i, j + 1):
            ranks[k] = rank
        t = j - i + 1
        tie_term += t**3 - t
        i = j + 1
    rank_sum_a = sum(r for r, (_, side) in zip(ranks, pooled) if side == 0)
    u = rank_sum_a - n1 * (n1 + 1) / 2
    mean_u = n1 * n2 / 2
    n = n1 + n2
    var_u = n1 * n2 / 12 * ((n + 1) - tie_term / (n * (n - 1)))
    if var_u <= 0:
        return {"U": u, "p": 1.0}
    z = (abs(u - mean_u) - 0.5) / math.sqrt(var_u)
    p = math.erfc(max(z, 0.0) / math.sqrt(2))
    return {"U": u, "p": min(1.0, p)}


def compare(
    before: Sequence[float],
    after: Sequence[float],
    *,
    stat: str = "median",
    min_n: int = DFLT_MIN_N,
    alpha: float = 0.05,
    n_boot: int = 2000,
    seed: int = 0,
    min_effect: float | str | None = None,
) -> dict[str, Any]:
    """Compare two samples of one metric: did it move, which way, by how much?

    The verdict is ``lower`` or ``higher`` only when the bootstrap interval of the
    difference excludes zero *and* the Mann-Whitney test agrees (p below ``alpha``);
    otherwise ``no detectable change``. Below ``min_n`` values a side it is
    ``insufficient data``, with ``need_n`` saying how many to collect. Whether lower is
    better depends on the metric, so the verdict names the direction, not a
    judgement.

    ``min_effect`` says how large a change has to be to matter: a number is absolute
    (in the metric's unit), a string ``"5%"`` is relative to the value before. A
    detectable change smaller than that gets the verdict ``no meaningful change``, and
    ``detectable`` keeps the direction seen. A relative bound cannot be applied to a
    ``before`` of zero, so such a change stands.

    >>> c = compare([100, 100.1, 99.9, 100, 100], [99, 99.1, 98.9, 99, 99], min_effect='5%')
    >>> c['verdict'], c['detectable']
    ('no meaningful change', 'lower')
    """
    threshold = None if min_effect is None else _effect_threshold(min_effect)
    before = [float(v) for v in before if v is not None]
    after = [float(v) for v in after if v is not None]
    result: dict[str, Any] = {"n_before": len(before), "n_after": len(after)}
    if len(before) < min_n or len(after) < min_n:
        result.update(verdict="insufficient data", need_n=min_n)
        return result
    f = STATS[stat]
    b_stat, a_stat = f(before), f(after)
    lo, hi = _bootstrap_diff_ci(
        before, after, stat=f, n_boot=n_boot, alpha=alpha, seed=seed
    )
    p = mann_whitney(before, after)["p"]
    if lo > 0 and p < alpha:
        verdict = "higher"
    elif hi < 0 and p < alpha:
        verdict = "lower"
    else:
        verdict = "no detectable change"
    if threshold is not None and verdict != "no detectable change":
        size, relative = threshold
        scale = abs(b_stat) if relative else 1.0
        if scale and abs(a_stat - b_stat) < size * scale:
            result["detectable"] = verdict
            verdict = "no meaningful change"
    result.update(
        {
            "stat": stat,
            "before": b_stat,
            "after": a_stat,
            "diff": a_stat - b_stat,
            "diff_ci": (lo, hi),
            "ratio": (a_stat / b_stat) if b_stat else None,
            "mann_whitney_p": p,
            "verdict": verdict,
        }
    )
    return result


def _effect_threshold(min_effect: float | str) -> tuple[float, bool]:
    """``(size, is_relative)`` of a ``min_effect``: ``2.0`` is absolute, ``"5%"`` relative.

    >>> _effect_threshold("5%"), _effect_threshold(2)
    ((0.05, True), (2.0, False))
    """
    relative = isinstance(min_effect, str) and min_effect.strip().endswith("%")
    try:
        if isinstance(min_effect, bool) or (
            isinstance(min_effect, str) and not relative
        ):
            raise ValueError
        size = float(min_effect.strip()[:-1]) / 100 if relative else float(min_effect)
    except (TypeError, ValueError):
        size = math.nan
    if not (math.isfinite(size) and size >= 0):
        raise ValueError(
            f"min_effect is a number >= 0 (absolute) or a percentage like '5%'; got {min_effect!r}"
        )
    return size, relative


def check_slo(values: Sequence[float], slo: Mapping[str, Any]) -> dict[str, Any]:
    """Is a service-level objective met by these values?

    ``slo`` names a ``stat`` (default ``p95``) and a bound, ``max`` or ``min``.
    With no values the answer is ``met: None``: not known is not met.
    """
    if "max" not in slo and "min" not in slo:
        raise ValueError(f"an SLO needs a 'max' or a 'min' bound: {dict(slo)}")
    stat = slo.get("stat", "p95")
    values = [float(v) for v in values if v is not None]
    out: dict[str, Any] = {"stat": stat, "n": len(values)}
    if not values:
        out["met"] = None
        return out
    observed = STATS[stat](values)
    out["observed"] = observed
    met = True
    if "max" in slo:
        met = met and observed <= float(slo["max"])
        out["max"] = slo["max"]
    if "min" in slo:
        met = met and observed >= float(slo["min"])
        out["min"] = slo["min"]
    out["met"] = met
    return out
