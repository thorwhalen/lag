> built 2026-12-23 11:13 UTC from 9dd50a4 (master) · lag 0.0.8. Details: build_info.json

# index.html.md

# lag

Performance gauging tools.

Light weight, pure-python and only builtins (no further dependencies than python itself).

To install:	`pip install lag`

# Examples

`TimedContext` is the base context manager of other context manager timers
that add some functionality to it: `CumulativeTimings, TimerAndFeedback, TimerAndCallback`.

## TimedContext

Starts a counter on enter and stores the elapsed time on exit.

```pydocstring
>>> from lag import TimedContext
>>> from time import sleep
>>> with TimedContext() as tc:
...     sleep(0.5)
>>> round(tc.elapsed, 1)
0.5
```

## CumulativeTimings

Context manager that is meant to be used in a loop to time and accumulate both timings and relevant data.

It’s a context manager,
but also a list (which will contain the an accumulation of the timings the instance encountered).

```pydocstring
>>> from lag import CumulativeTimings
>>> from time import sleep
>>>
>>> cumul_timing = CumulativeTimings()
>>>
>>> for i in range(4):
...     with cumul_timing:
...         sleep(i * 0.2)
>>>
>>>  # rounding is needed here because of the variability of the system clock timing
>>> round(cumul_timing.elapsed, 1) == 0.6
True
>>> [round(t, 1) for t in cumul_timing]
[0.0, 0.2, 0.4, 0.6]
```

You can also add some data to the accumulation by calling the instance of CumulativeTimings
Note: Calling cumul_timing to tell it to store some data for a loop step does have an overhead, so

```pydocstring
>>> from lag import CumulativeTimings
>>> from time import sleep
>>> cumul_timing = CumulativeTimings()
>>> for i in range(4):
...     with cumul_timing:
...         sleep(i * 0.2)
...     cumul_timing.append_data(f"index: {i}")
>>>
>>> list(zip((round(t, 1) for t in cumul_timing), cumul_timing.data_store))
[(0.0, 'index: 0'), (0.2, 'index: 1'), (0.4, 'index: 2'), (0.6, 'index: 3')]
```

## time_multiple_calls and time_arg_combinations

These functions use `CumulativeTimings` to time a function call repeatedly with different inputs.

`time_multiple_calls` feeds collections of arguments to a function,
measures how much time it takes to run, and output the timings (and possible function inputs and outputs).

```pydocstring
>>> from lag import time_multiple_calls
>>> from time import sleep
>>> def func(i, j):
...     t = i * j
...     sleep(t)
...     return t
>>> timings, args = time_multiple_calls(func, [(0.2, 0.5), (0.5, 0.8), (0.5, 2)])
>>>
>>> [round(t, 1) for t in timings]
[0.1, 0.4, 1.0]
>>> args
[(0.2, 0.5, 0.1), (0.5, 0.8, 0.4), (0.5, 2, 1.0)]
```

\`time_arg_combinations’ uses the above to feed combinations of arguments to a function.

```pydocstring
>>> from lag import time_arg_combinations
>>> from time import sleep
>>> def func(i, j):
...     t = i * j
...     sleep(t)
...     return t
>>> timings, args = time_arg_combinations(func, args_base=([0.1, 0.2], [2, 5]))
>>>
>>> [round(t, 1) for t in timings]
[0.2, 0.5, 0.4, 1.0]
>>> args
[(0.1, 2, 0.2), (0.1, 5, 0.5), (0.2, 2, 0.4), (0.2, 5, 1.0)]
```

## TimerAndFeedback

Context manager that will serve as a timer, with custom feedback prints (or logging, etc.)

```pydocstring
>>> from lag import TimerAndFeedback
>>> from time import sleep
>>> with TimerAndFeedback():
...     sleep(0.5)
Took 0.5 seconds
>>> with TimerAndFeedback("doing something...", "... finished doing that thing"):
...     sleep(0.5)
doing something...
... finished doing that thing
Took 0.5 seconds
>>> with TimerAndFeedback(verbose=False) as feedback:
...     sleep(1)
>>> # but you still have access to some stats through feedback object (like elapsed, started, etc.)
```

## TimerAndCallback

Context manager that will serve as a timer, with a custom callback called on exit

The callback is usually meant to have some side effect like logging or storing information.

```pydocstring
>>> # run some loop, accumulating timing
>>> from lag import TimerAndCallback
>>> from time import sleep
>>> cumul = list()
>>> for i in range(4):
...    with TimerAndCallback(cumul.append) as t:
...        sleep(i * 0.2)
>>> # since system timing is not precise, we'll need to round our numbers to assert them, so:
>>> # See that you can always see what the timing was in the elapsed attribute
>>> assert round(t.elapsed, 1) == 0.6
>>> # but the point of this demo is to show that cumul now holds all the timings
>>> assert [round(x, 1) for x in cumul] == [0.0, 0.2, 0.4, 0.6]
```

# Measuring a system over time: probes, measurement lines, reports

`lag` also runs **probes**: commands or `module:function` calls described in a spec, each repeated with a warm-up, a timeout and a memory limit over the command and the processes it starts, whose sampled sum is logged as `peak_group_rss_mb` (the probe is killed first, never the machine). Every observation becomes one **measurement line** in an append-only JSONL log, so later runs can be compared with earlier ones. Standard library only (a YAML spec needs `pip install lag[spec]`; JSON needs nothing).

```yaml
# demo.yaml
system: demo
version_cmd: [git, rev-parse, --short, HEAD]
defaults: {repeats: 5, warmup: 1, timeout_s: 600, mem_limit_mb: 2048}
probes:
  - id: startup
    cmd: [python, -c, "import json"]
  - id: lookup
    call: mypkg.bench:lookup_fifty        # timed alone, in a fresh interpreter
slos:
  - {probe: lookup, metric: call_s, stat: p95, max: 0.5}
```

```sh
python -m lag run demo.yaml          # appends to ~/.local/share/lag/measurements/demo.jsonl
python -m lag report ~/.local/share/lag/measurements/demo.jsonl
```

A probe that prints a JSON object as its last line reports its own metrics (`{"hits": 40, "lookups": 50}`, or `{"hit_rate": {"value": 0.8, "n": 50}}` with its denominator). The report gives, per probe and metric, n, median, p95 and IQR, and compares the run with the previous one: `lower` or `higher` only when a bootstrap interval of the difference excludes zero, `no detectable change` otherwise, and `insufficient data` below five values a side. Three additions for real probe sets:

- **Exit codes that are results.** A freshness check that exits 3 for “stale” is not broken: `ok_exit: [0, 3]` on the probe (or in `defaults`) keeps those runs and reports the code as the metric `exit`.
- **Changes too small to matter.** `min_effects: [{metric: peak_rss_mb, min_effect: "2%"}]` in the spec (a number is absolute, a `%` string relative; add `probe:` to limit it) turns a smaller detectable change into `no meaningful change`.
- **Grouped metrics.** Report a list, `{"score": [{"value": 0.9, "group": {"tool": "a"}}, ...]}`, and the report has one row per group. Every list entry needs a `group` (a bare list of numbers is ignored). An SLO takes a `group:` (matched exactly); without one it must hold for every group, and a group reported with no number in any repeat reads `unknown`.

From Python:

```python
from lag.probe import run_spec, report, render_markdown

lines = run_spec("demo.yaml", log=[])  # any object with .extend is a log
print(render_markdown(report(lines)))
```


# api.html.md

# API reference

| [`lag`](_autosummary/lag.html.md#module-lag)   | Performance gauging tools.   |
|-------------------------------------------------------------------|------------------------------|


# _autosummary/lag.html.md

# lag

Performance gauging tools.

Light-weight, pure-python timing utilities with no dependencies beyond the
standard library.

The building block is [`TimedContext`](_autosummary/lag.html.md#lag.TimedContext), a context manager that records how
long its block took. The other tools extend it:

- [`CumulativeTimings`](_autosummary/lag.html.md#lag.CumulativeTimings) – a list that accumulates the timing of every
  block it is used for, optionally alongside a matching data store.
- [`TimerAndFeedback`](_autosummary/lag.html.md#lag.TimerAndFeedback) – prints (or logs) a message when the block ends.
- [`TimerAndCallback`](_autosummary/lag.html.md#lag.TimerAndCallback) – calls an arbitrary callback with the elapsed time.
- [`time_multiple_calls()`](_autosummary/lag.html.md#lag.time_multiple_calls) / [`time_arg_combinations()`](_autosummary/lag.html.md#lag.time_arg_combinations) – time a function
  over several argument tuples, or over the combinatorial mesh of them.

Measuring a system over time (the probe runner, standard library only):

- [`lag.probe`](_autosummary/lag.probe.html.md#module-lag.probe) – run a spec of probes (commands or `module:function`
  calls) with repeats, warm-up, a timeout and a per-process memory limit, append
  one measurement line per observation, and report a run against the one before.
- [`lag.record`](_autosummary/lag.record.html.md#module-lag.record) – the measurement line and its append-only JSONL log.
- [`lag.compare`](_autosummary/lag.compare.html.md#module-lag.compare) – summaries, bootstrap intervals, Mann-Whitney, SLO checks.
- `python -m lag run SPEC` / `python -m lag report LOG` from the shell.

Note on the doctests below: they measure wall-clock time, which always overshoots
the requested duration by some scheduler-dependent amount. They therefore round
timings to one decimal (a 50ms tolerance) rather than asserting exact values.

### Functions

| [`time_arg_combinations`](_autosummary/lag.html.md#lag.time_arg_combinations)(func, args_base[, ...])   | Feed combinations of arguments to a function, measure how much time it takes to run, and output the timings (and possible function inputs and outputs.   |
|--------------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`time_multiple_calls`](_autosummary/lag.html.md#lag.time_multiple_calls)(func, arguments[, ...])     | Feed collections of arguments to a function, measure how much time it takes to run, and output the timings (and possible function inputs and outputs).   |

### Classes

| [`CumulativeTimings`](_autosummary/lag.html.md#lag.CumulativeTimings)([datas])                  | Context manager that is meant to be used in a loop to time and accumulate both timings and relevant data.   |
|----------------------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------|
| [`TimedContext`](_autosummary/lag.html.md#lag.TimedContext)()                              | Base for timer context.                                                                                     |
| [`TimerAndCallback`](_autosummary/lag.html.md#lag.TimerAndCallback)([callback])                | Context manager that will serve as a timer, with a custom callback called on exit                           |
| [`TimerAndFeedback`](_autosummary/lag.html.md#lag.TimerAndFeedback)([start_msg, end_msg, ...]) | Context manager that will serve as a timer, with custom feedback prints (or logging, or any callback)       |

### *class* lag.CumulativeTimings(datas=None)

Bases: [`list`](https://docs.python.org/3/builtins/stdtypes.html#list), [`TimedContext`](_autosummary/lag.html.md#lag.TimedContext)

Context manager that is meant to be used in a loop to time and accumulate both timings and relevant data.

```pycon
>>> from functools import partial
>>> from time import sleep
>>>
>>> cumul_timing = CumulativeTimings()
>>>
>>> for i in range(4):
...     with cumul_timing:
...         sleep(i * 0.2)
>>>
>>>  # rounding is needed here because of the variability of the system clock timing
>>> round(cumul_timing.elapsed, 1) == 0.6
True
>>> [round(t, 1) for t in cumul_timing]
[0.0, 0.2, 0.4, 0.6]
```

You can also add some data to the accumulation by calling the instance of CumulativeTimings

#### NOTE
Calling cumul_timing to tell it to store some data for a loop step does have an overhead, so

```pycon
>>> cumul_timing = CumulativeTimings()
>>> for i in range(4):
...     with cumul_timing:
...         sleep(i * 0.2)
...     cumul_timing.append_data(f"index: {i}")
>>>
>>> list(zip((round(t, 1) for t in cumul_timing), cumul_timing.data_store))
[(0.0, 'index: 0'), (0.2, 'index: 1'), (0.4, 'index: 2'), (0.6, 'index: 3')]
```

The data store can also be supplied explicitly – any object with `append`
and `__len__` will do:

```pycon
>>> cumul_timing = CumulativeTimings(datas=[])
>>> with cumul_timing:
...     sleep(0.1)
>>> cumul_timing.append_data('first')
>>> cumul_timing.data_store
['first']
```

#### append_data(data)

Append data to the data_store.

The purpose of this function is to be able to save the context (usually the inputs) the function call that is
being timed.

Will raise an assertion error if length of datas (+1) doesn’t equal the current length of the CumulativeTimings
list. This is so as to avoid misalignments between timing and data

#### *property* data_store

The store the timings’ accompanying data is accumulated in.

Canonical (and documented) name for the `datas` attribute, which is
kept as-is for backwards compatibility.

### *class* lag.TimedContext

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Base for timer context. Starts a counter on enter and stores the elapsed time on exit.

```pycon
>>> from time import sleep
>>> with TimedContext() as tc:
...     sleep(0.5)
>>> round(tc.elapsed, 1)
0.5
```

### *class* lag.TimerAndCallback(callback=<function TimerAndCallback.<lambda>>)

Bases: [`TimedContext`](_autosummary/lag.html.md#lag.TimedContext)

Context manager that will serve as a timer, with a custom callback called on exit

The callback is usually meant to have some side effect like logging or storing information.

```pycon
>>> # run some loop, accumulating timing
>>> from time import sleep
>>> cumul = list()
>>> for i in range(4):
...    with TimerAndCallback(cumul.append) as t:
...        sleep(i * 0.2)
>>> # since system timing is not precise, we'll need to round our numbers to assert them, so:
>>> # See that you can always see what the timing was in the elapsed attribute
>>> assert round(t.elapsed, 1) == 0.6
>>> # but the point of this demo is to show that cumul now holds all the timings
>>> assert [round(x, 1) for x in cumul] == [0.0, 0.2, 0.4, 0.6]
```

### *class* lag.TimerAndFeedback(start_msg='', end_msg='', verbose=True, print_func=<built-in function print>)

Bases: [`TimedContext`](_autosummary/lag.html.md#lag.TimedContext)

Context manager that will serve as a timer, with custom feedback prints (or logging, or any callback)

```pycon
>>> with TimerAndFeedback():
...     time.sleep(0.5)
Took 0.5 seconds
>>> with TimerAndFeedback("doing something...", "... finished doing that thing"):
...     time.sleep(0.5)
doing something...
... finished doing that thing
Took 0.5 seconds
>>> with TimerAndFeedback(verbose=False) as feedback:
...     time.sleep(1)
>>> # but you still have access to some stats through feedback object (like elapsed, started, etc.)
```

### lag.time_arg_combinations(func, args_base, return_func_args=True, include_func_output=True)

Feed combinations of arguments to a function, measure how much time it takes to run,
and output the timings (and possible function inputs and outputs.

* **Parameters:**
  * **func** – Function that will be called on all argument combinations
  * **args_base** – a collection of iterables of arguments from which to create the combinatorial mesh
  * **include_func_output** – Whether to include the output of the function in the
* **Returns:**

```pycon
>>> from time import sleep
>>> def func(i, j):
...     t = i * j
...     sleep(t)
...     return t
>>> timings, args = time_arg_combinations(func, args_base=([0.1, 0.2], [2, 5]))
>>>
>>> [round(t, 1) for t in timings]
[0.2, 0.5, 0.4, 1.0]
>>> args
[(0.1, 2, 0.2), (0.1, 5, 0.5), (0.2, 2, 0.4), (0.2, 5, 1.0)]
```

### lag.time_multiple_calls(func, arguments, return_func_args=True, include_func_output=True)

Feed collections of arguments to a function, measure how much time it takes to run,
and output the timings (and possible function inputs and outputs).

* **Parameters:**
  * **func** – Function that will be called on all argument combinations
  * **arguments** – an iterable of (position) arguments to feed to func
  * **return_func_args** – Whether to return the arguments
  * **include_func_output** – Whether to include the output of the function in the
* **Returns:**

```pycon
>>> from time import sleep
>>> def func(i, j):
...     t = i * j
...     sleep(t)
...     return t
>>> timings, args = time_multiple_calls(func, [(0.2, 0.5), (0.5, 0.8), (0.5, 2)])
>>>
>>> [round(t, 1) for t in timings]
[0.1, 0.4, 1.0]
>>> args
[(0.2, 0.5, 0.1), (0.5, 0.8, 0.4), (0.5, 2, 1.0)]
```

### Modules

| [`compare`](_autosummary/lag.compare.html.md#module-lag.compare)   | Summaries, before/after comparisons and SLO checks over measurement values.   |
|-------------------------------------------------------------------------------|-------------------------------------------------------------------------------|
| [`probe`](_autosummary/lag.probe.html.md#module-lag.probe)       | Run measurement probes from a spec, and report on what they measured.         |
| [`record`](_autosummary/lag.record.html.md#module-lag.record)     | Measurement lines: one JSON object per observation, appended to a log.        |


# _autosummary/lag.compare.html.md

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

| [`DFLT_MIN_N`](_autosummary/lag.compare.html.md#lag.compare.DFLT_MIN_N)   | Fewer values than this on either side and a comparison says so instead of guessing.   |
|---------------------------------------------------------------|---------------------------------------------------------------------------------------|

### Functions

| [`bootstrap_ci`](_autosummary/lag.compare.html.md#lag.compare.bootstrap_ci)(values[, stat, n_boot, alpha, seed])   | Percentile bootstrap confidence interval of `stat` over `values`.        |
|------------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------|
| [`check_slo`](_autosummary/lag.compare.html.md#lag.compare.check_slo)(values, slo)                              | Is a service-level objective met by these values?                        |
| [`compare`](_autosummary/lag.compare.html.md#lag.compare.compare)(before, after, \*[, stat, min_n, ...])      | Compare two samples of one metric: did it move, which way, by how much?  |
| [`mann_whitney`](_autosummary/lag.compare.html.md#lag.compare.mann_whitney)(a, b)                                  | Two-sided Mann-Whitney U test, normal approximation with tie correction. |
| [`p95`](_autosummary/lag.compare.html.md#lag.compare.p95)(values)                                         | The 95th percentile.                                                     |
| [`summarize`](_autosummary/lag.compare.html.md#lag.compare.summarize)(values)                                   | n, median, mean, p95, IQR, min and max of a set of values.               |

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
the approximation is rough; [`compare()`](_autosummary/lag.compare.html.md#lag.compare.compare) reports the bootstrap interval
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


# _autosummary/lag.probe.html.md

# lag.probe

Run measurement probes from a spec, and report on what they measured.

A **spec** describes one system’s probes. It is a mapping (or a JSON or YAML file):

```yaml
system: demo
version_cmd: [git, rev-parse, --short, HEAD]   # optional: what is being measured
defaults: {repeats: 5, warmup: 1, timeout_s: 600, mem_limit_mb: 2048}
probes:
  - id: startup
    cmd: [python, -c, "import json"]
  - id: match
    call: mypkg.bench:match_ten_lines          # run isolated in a subprocess
    kwargs: {k: 5}
slos:
  - {probe: match, metric: wall_s, stat: p95, max: 2.0}
min_effects:                                     # smaller changes are not news
  - {metric: peak_rss_mb, min_effect: "2%"}
```

Each repeat of each probe is a subprocess, timed from outside (`wall_s`) and
watched for memory: when it and the processes it starts together pass `mem_limit_mb`
they are killed and the line says `killed-memory`, so a heavy probe is the first
thing to die, never the machine. `peak_rss_mb` is the peak of the largest single
process, among the command and the children it waited for; with a limit,
`peak_group_rss_mb` is the largest sum that was sampled.
If the probe prints a JSON object as its last line of output, its numeric entries become
metrics too (`{"hits": 40, "lookups": 50}`, or `{"hit_rate": {"value": 0.8, "n":
50}}`), which is how a probe reports what only it can see: cache hits, matches found,
rows read. A metric split by group (per tool, per version) is a list of entries,
`{"score": [{"value": 0.9, "group": {"tool": "a"}}, {"value": 0.7, "group": {"tool":
"b"}}]}`; keep the number of groups small.

A non-zero exit is a failure unless the probe says otherwise: with `ok_exit: [0, 3]`
those codes are results, and the code is reported as the metric `exit`.

A `call` probe runs `module:function` through `python -m lag call` in a fresh
interpreter; the function’s own duration is reported as `call_s` (without the
import), and a mapping it returns is reported like printed JSON.

```pycon
>>> import sys
>>> spec = {'system': 'demo', 'defaults': {'repeats': 3, 'warmup': 0},
...         'probes': [{'id': 'hello', 'cmd': [sys.executable, '-c',
...                     'import json; print(json.dumps({"rows": 7}))']}]}
>>> lines = run_spec(spec, log=[])
>>> sorted({l['metric'] for l in lines})
['peak_rss_mb', 'rows', 'wall_s']
>>> [l['value'] for l in lines if l['metric'] == 'rows']
[7, 7, 7]
```

The runner is one keyword argument (`runner=`): the default is
[`subprocess_runner()`](_autosummary/lag.probe.html.md#lag.probe.subprocess_runner); another one (hyperfine, pyperf, a remote host) only has
to take a command and the limits and return the same small result mapping.

### Module Attributes

| [`MAX_WORKERS`](_autosummary/lag.probe.html.md#lag.probe.MAX_WORKERS)   | The most probes run at once.                                                         |
|----------------------------------------------------------------|--------------------------------------------------------------------------------------|
| [`RESERVED`](_autosummary/lag.probe.html.md#lag.probe.RESERVED)      | Metric names the runner writes itself; a probe reporting one of these gets a prefix. |

### Functions

| [`load_spec`](_autosummary/lag.probe.html.md#lag.probe.load_spec)(spec)                                    | A spec as a dict, from a mapping, a `.json` file or a `.yaml` file.                |
|-----------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------|
| [`new_run_id`](_autosummary/lag.probe.html.md#lag.probe.new_run_id)()                                       | A run id that sorts by time: `20261214T101500Z-1a2b3c`.                            |
| [`render_markdown`](_autosummary/lag.probe.html.md#lag.probe.render_markdown)(rep)                               | A report as a Markdown table (one row per probe and metric), then the SLOs.        |
| [`report`](_autosummary/lag.probe.html.md#lag.probe.report)(lines, \*[, run, baseline, slos, ...])      | Summarise one run (the latest by default) and compare it with a baseline run.      |
| [`run_probe`](_autosummary/lag.probe.html.md#lag.probe.run_probe)(probe, spec, \*, run[, version, runner]) | All repeats of one probe, as measurement lines (warm-up repeats included, marked). |
| [`run_spec`](_autosummary/lag.probe.html.md#lag.probe.run_spec)(spec, \*[, log, probes, workers, runner]) | Run a spec's probes, append their lines to `log`, and return them.                 |
| [`subprocess_runner`](_autosummary/lag.probe.html.md#lag.probe.subprocess_runner)(cmd, \*[, timeout_s, ...])       | Run one command, timed from outside, killed past its time or memory limit.         |

### lag.probe.MAX_WORKERS *= 2*

The most probes run at once. Heavy measurement must not starve the machine.

### lag.probe.RESERVED *= frozenset({'peak_group_rss_mb', 'peak_rss_mb', 'wall_s'})*

Metric names the runner writes itself; a probe reporting one of these gets a prefix.

### lag.probe.load_spec(spec)

A spec as a dict, from a mapping, a `.json` file or a `.yaml` file.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### lag.probe.new_run_id()

A run id that sorts by time: `20261214T101500Z-1a2b3c`.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### lag.probe.render_markdown(rep)

A report as a Markdown table (one row per probe and metric), then the SLOs.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### lag.probe.report(lines, `*`, run=None, baseline=None, slos=(), min_effects=())

Summarise one run (the latest by default) and compare it with a baseline run.

The baseline defaults to the run before. Warm-up repeats and failed
measurements are left out of every figure; failures are counted under `failed` (a
failed warm-up only when the probe never got past it).
A metric whose lines carry `n` (the denominator of a rate or a mean) shows the
denominator as `denominator` (`"40-50"` when repeats disagree; the baseline’s is
in `vs_baseline` when it differs), apart from `n`, the number of measurement lines.
`compare` still weighs every line equally: it does not use the denominator.

A grouped metric has one row per group (`row["group"]`), including a group the
baseline had and this run lacks. An SLO with a `group` checks exactly that group;
one without checks every group and is met only if each is. A failed repeat counts
against every metric of its probe.
`min_effects` (`{metric, probe?, min_effect}` entries) set how large a change
must be to count; see [`compare()`](_autosummary/lag.compare.html.md#lag.compare.compare).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### lag.probe.run_probe(probe, spec, \*, run, version=None, runner=<function subprocess_runner>)

All repeats of one probe, as measurement lines (warm-up repeats included, marked).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

### lag.probe.run_spec(spec, \*, log=None, probes=None, workers=1, runner=<function subprocess_runner>)

Run a spec’s probes, append their lines to `log`, and return them.

`log` is anything with `extend` (a list, a [`JsonlLog`](_autosummary/lag.record.html.md#lag.record.JsonlLog));
by default the system’s log under the data root. `workers` runs that many
probes at once, at most [`MAX_WORKERS`](_autosummary/lag.probe.html.md#lag.probe.MAX_WORKERS).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

### lag.probe.subprocess_runner(cmd, `*`, timeout_s=None, mem_limit_mb=None, cwd=None, env=None)

Run one command, timed from outside, killed past its time or memory limit.

The wall time is stamped the moment the process is reaped (a blocking wait), so
it carries no polling delay. A watchdog thread enforces the limits: it kills the
whole process group past `timeout_s`, or when the resident memory of that group
(the command and the processes it starts, summed, sampled with `ps`) passes
`mem_limit_mb`; a process that exits on its own with a peak above the limit is
also marked `killed-memory`. A child that leaves the group (it calls `setsid`
or `setpgid`, as a daemon or an interactive shell’s job does) is out of reach:
it is not in the sampled sum and not killed (if the command waits for it, its peak
still counts when the command exits). Nor is anything watched after the
command itself exits. The limit is on resident memory, on every platform. Memory
that processes share is counted once for each, so give a probe whose forked
workers share a large block a limit that allows for it.

`peak_rss_mb` is the peak of the largest single process, among the command and the
children it waited for, limit or not, so runs compare. `peak_group_rss_mb` is the
largest sum seen by the watchdog. It is there only with a limit, and only when the
command outlives the first sample (about 0.1 s); a shorter peak escapes it. On Linux
`peak_rss_mb` is an upper bound (it may include the launcher’s own resident size),
so it can be above the group’s figure. On Windows only the timeout is enforced and no memory figure is taken.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]


# _autosummary/lag.record.html.md

# lag.record

Measurement lines: one JSON object per observation, appended to a log.

A *measurement line* is the unit every monitor writes and every optimiser reads. It
names what was measured (`system`, `probe`, `metric`), the number and its
`unit`, and enough context to compare it later: the `run` it belongs to, which
`repeat` it was, whether that repeat was `warm`, the `version` measured, and a
`status` saying whether the measurement itself succeeded. A number that cannot say
what produced it is not kept.

```pycon
>>> line = measurement_line('demo', 'sleep', 'wall_s', 0.51, unit='s', run='r1',
...                         when='2026-12-14T10:00:00+00:00')
>>> line['system'], line['metric'], line['value'], line['status']
('demo', 'wall_s', 0.51, 'ok')
```

The log is anything with `extend` and iteration: a plain `list` in memory, or a
[`JsonlLog`](_autosummary/lag.record.html.md#lag.record.JsonlLog) over a file (the default for the CLI). That is the store seam: a
dol-backed or remote log only has to offer the same two operations.

```pycon
>>> log = []
>>> log.extend([line])
>>> [l['value'] for l in log]
[0.51]
```

### Module Attributes

| [`STATUSES`](_autosummary/lag.record.html.md#lag.record.STATUSES)       | The statuses a measurement can carry.   |
|-----------------------------------------------------------------|-----------------------------------------|
| [`DFLT_DATA_ROOT`](_autosummary/lag.record.html.md#lag.record.DFLT_DATA_ROOT) | data, never inside a code repository.   |

### Functions

| [`default_log`](_autosummary/lag.record.html.md#lag.record.default_log)(system)                                | The log a system's lines go to when no path is given.                                                           |
|-----------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------|
| [`measurement_line`](_autosummary/lag.record.html.md#lag.record.measurement_line)(system, probe, metric, value, \*) | Make one measurement line, refusing a status outside [`STATUSES`](_autosummary/lag.record.html.md#lag.record.STATUSES). |
| [`now_iso`](_autosummary/lag.record.html.md#lag.record.now_iso)()                                          | The current UTC time, to the second, as ISO 8601.                                                               |
| [`runs`](_autosummary/lag.record.html.md#lag.record.runs)(lines)                                        | The run ids in a log, oldest first (by first appearance).                                                       |

### Classes

| [`JsonlLog`](_autosummary/lag.record.html.md#lag.record.JsonlLog)(path)   | An append-only JSON-lines file of measurement lines.   |
|-------------------------------------------------------------------|--------------------------------------------------------|

### lag.record.DFLT_DATA_ROOT *= PosixPath('/home/runner/.local/share/lag')*

data, never inside a code repository.

* **Type:**
  Where logs go when the caller names none

### *class* lag.record.JsonlLog(path)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

An append-only JSON-lines file of measurement lines.

```pycon
>>> import tempfile
>>> log = JsonlLog(Path(tempfile.mkdtemp()) / 'sub' / 'demo.jsonl')
>>> log.extend([{'metric': 'wall_s', 'value': 1.0}, {'metric': 'wall_s', 'value': 2.0}])
>>> [l['value'] for l in log]
[1.0, 2.0]
>>> len(log)
2
```

#### append(line)

Append one line.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### extend(lines)

Append lines, creating the file and its folder on first use.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

### lag.record.STATUSES *= ('ok', 'error', 'timeout', 'killed-memory')*

The statuses a measurement can carry. Anything but `ok` means the value is
absent or not to be trusted, and reports count it separately.

### lag.record.default_log(system)

The log a system’s lines go to when no path is given.

* **Return type:**
  [`JsonlLog`](_autosummary/lag.record.html.md#lag.record.JsonlLog)

### lag.record.measurement_line(system, probe, metric, value, `*`, unit='', run='', repeat=None, warm=None, version=None, status='ok', n=None, when=None, context=None)

Make one measurement line, refusing a status outside [`STATUSES`](_autosummary/lag.record.html.md#lag.record.STATUSES).

`n` is the denominator when the value is a rate or a count over something
(hits over lookups, matches over lines): a rate without its `n` cannot be
weighed, so give it whenever the value is a proportion.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### lag.record.now_iso()

The current UTC time, to the second, as ISO 8601.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### lag.record.runs(lines)

The run ids in a log, oldest first (by first appearance).

```pycon
>>> runs([{'run': 'a'}, {'run': 'b'}, {'run': 'a'}])
['a', 'b']
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]


# about-this-build.html.md

# About this build

This documentation was built on **2026-12-23 11:13 UTC** from commit 9dd50a4 on branch master, for **lag 0.0.8** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.0.8) is behind the latest release on PyPI (0.0.9): `pip install lag` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 9dd50a4c2a73d2d791f917fdb3d6f00f48eaffbe |
| Branch              | master                                   |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/thorwhalen/lag        |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | thorwhalen/lag                                                                |
| Run          | 51317767961                                                                   |
| Ref          | refs/heads/master                                                             |
| Event commit | 9dd50a4c2a73d2d791f917fdb3d6f00f48eaffbe (in the history of the built commit) |

## Tools

|          |         |
|----------|---------|
| epythet  | 0.2.26  |
| Sphinx   | 9.1.1   |
| docutils | 0.22.4  |
| Python   | 3.12.16 |

## Configuration as resolved

|               |                                         |
|---------------|-----------------------------------------|
| theme         | auto (Sphinx theme pydata_sphinx_theme) |
| accent        | #90314e                                 |
| api_generator | autosummary                             |
| ignore        | tests/, scrap/, examples/               |
| agent_outputs | true                                    |
| aggregates    | md                                      |
| ai_artifacts  | true                                    |

## Package on PyPI

Latest release: 0.0.9, newer than the documented version (0.0.8).

## Reproduce

```bash
git clone https://github.com/thorwhalen/lag && cd lag
git checkout 9dd50a4c2a73d2d791f917fdb3d6f00f48eaffbe
pip install "epythet==0.2.26"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).


