# lag
Performance gauging tools.

Light weight, pure-python and only builtins (no further dependencies than python itself).


To install:	```pip install lag```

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

It's a context manager, 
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

`time_arg_combinations' uses the above to feed combinations of arguments to a function.
    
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

- **Exit codes that are results.** A freshness check that exits 3 for "stale" is not broken: `ok_exit: [0, 3]` on the probe (or in `defaults`) keeps those runs and reports the code as the metric `exit`.
- **Changes too small to matter.** `min_effects: [{metric: peak_rss_mb, min_effect: "2%"}]` in the spec (a number is absolute, a `%` string relative; add `probe:` to limit it) turns a smaller detectable change into `no meaningful change`.
- **Grouped metrics.** Report a list, `{"score": [{"value": 0.9, "group": {"tool": "a"}}, ...]}`, and the report has one row per group. Every list entry needs a `group` (a bare list of numbers is ignored). An SLO takes a `group:` (matched exactly); without one it must hold for every group, and a group reported with no number in any repeat reads `unknown`.

From Python:

```python
from lag.probe import run_spec, report, render_markdown

lines = run_spec("demo.yaml", log=[])  # any object with .extend is a log
print(render_markdown(report(lines)))
```
