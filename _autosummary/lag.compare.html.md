# lag.compare

Summaries, before/after comparisons and SLO checks over measurement values.

Pure standard library. Small samples are the normal case here (a probe run five
times, a client tool used by a handful of people), so every result carries its
`n`, intervals come from a bootstrap rather than a normal assumption, and
“insufficient data” is a verdict like any other.

```pycon
>>> s = summarize([1.0, 2.0, 3.0, 4.0, 100.0])
>>> s['n'], s['median'], s['max']
(5, 3.0, 100.0)
```

```pycon
>>> before = [1.00, 1.02, 0.98, 1.01, 0.99, 1.03, 0.97, 1.00]
>>> after = [0.50, 0.52, 0.49, 0.51, 0.50, 0.48, 0.53, 0.50]
>>> c = compare(before, after)
>>> c['verdict'], round(c['ratio'], 2)
('lower', 0.5)
```

```pycon
>>> compare([1.0, 1.1], [0.5])['verdict']
'insufficient data'
```

```pycon
>>> check_slo([0.4, 0.5, 0.6, 0.7, 2.0], {'stat': 'median', 'max': 1.0})['met']
True
```

### Module Attributes

| [`DFLT_MIN_N`](#lag.compare.DFLT_MIN_N)   | Fewer values than this on either side and a comparison says so instead of guessing.   |
|---------------------------------------------------------------|---------------------------------------------------------------------------------------|

### Functions

| [`bootstrap_ci`](#lag.compare.bootstrap_ci)(values[, stat, n_boot, alpha, seed])   | Percentile bootstrap confidence interval of `stat` over `values`.        |
|------------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------|
| [`check_slo`](#lag.compare.check_slo)(values, slo)                              | Is a service-level objective met by these values?                        |
| [`compare`](#lag.compare.compare)(before, after, \*[, stat, min_n, ...])      | Compare two samples of one metric: did it move, which way, by how much?  |
| [`mann_whitney`](#lag.compare.mann_whitney)(a, b)                                  | Two-sided Mann-Whitney U test, normal approximation with tie correction. |
| [`p95`](#lag.compare.p95)(values)                                         | The 95th percentile.                                                     |
| [`summarize`](#lag.compare.summarize)(values)                                   | n, median, mean, p95, IQR, min and max of a set of values.               |

### lag.compare.DFLT_MIN_N *= 5*

Fewer values than this on either side and a comparison says so instead of guessing.

### lag.compare.bootstrap_ci(values, stat=<function median>, \*, n_boot=2000, alpha=0.05, seed=0)

Percentile bootstrap confidence interval of `stat` over `values`.

```pycon
>>> lo, hi = bootstrap_ci([1, 2, 3, 4, 5, 6, 7, 8, 9])
>>> lo <= 5 <= hi
True
```

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`float`](https://docs.python.org/3/builtins/functions.html#float), [`float`](https://docs.python.org/3/builtins/functions.html#float)]

### lag.compare.check_slo(values, slo)

Is a service-level objective met by these values?

`slo` names a `stat` (default `p95`) and a bound, `max` or `min`.
With no values the answer is `met: None`: not known is not met.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### lag.compare.compare(before, after, `*`, stat='median', min_n=5, alpha=0.05, n_boot=2000, seed=0, min_effect=None)

Compare two samples of one metric: did it move, which way, by how much?

The verdict is `lower` or `higher` only when the bootstrap interval of the
difference excludes zero *and* the Mann-Whitney test agrees (p below `alpha`);
otherwise `no detectable change`. Below `min_n` values a side it is
`insufficient data`, with `need_n` saying how many to collect. Whether lower is
better depends on the metric, so the verdict names the direction, not a
judgement.

`min_effect` says how large a change has to be to matter: a number is absolute
(in the metric’s unit), a string `"5%"` is relative to the value before. A
detectable change smaller than that gets the verdict `no meaningful change`, and
`detectable` keeps the direction seen. A relative bound cannot be applied to a
`before` of zero, so such a change stands.

```pycon
>>> c = compare([100, 100.1, 99.9, 100, 100], [99, 99.1, 98.9, 99, 99], min_effect='5%')
>>> c['verdict'], c['detectable']
('no meaningful change', 'lower')
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### lag.compare.mann_whitney(a, b)

Two-sided Mann-Whitney U test, normal approximation with tie correction.

Returns `U` (for `a`) and `p`. With fewer than about eight values a side
the approximation is rough; [`compare()`](#lag.compare.compare) reports the bootstrap interval
alongside, and that interval is what its verdict rests on.

```pycon
>>> round(mann_whitney([1, 2, 3, 4, 5], [6, 7, 8, 9, 10])['p'], 3)
0.012
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`float`](https://docs.python.org/3/builtins/functions.html#float)]

### lag.compare.p95(values)

The 95th percentile.

* **Return type:**
  [`float`](https://docs.python.org/3/builtins/functions.html#float)

### lag.compare.summarize(values)

n, median, mean, p95, IQR, min and max of a set of values.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]
