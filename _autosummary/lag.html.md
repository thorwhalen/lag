# lag

Performance gauging tools.

Light-weight, pure-python timing utilities with no dependencies beyond the
standard library.

The building block is [`TimedContext`](#lag.TimedContext), a context manager that records how
long its block took. The other tools extend it:

- [`CumulativeTimings`](#lag.CumulativeTimings) – a list that accumulates the timing of every
  block it is used for, optionally alongside a matching data store.
- [`TimerAndFeedback`](#lag.TimerAndFeedback) – prints (or logs) a message when the block ends.
- [`TimerAndCallback`](#lag.TimerAndCallback) – calls an arbitrary callback with the elapsed time.
- [`time_multiple_calls()`](#lag.time_multiple_calls) / [`time_arg_combinations()`](#lag.time_arg_combinations) – time a function
  over several argument tuples, or over the combinatorial mesh of them.

Measuring a system over time (the probe runner, standard library only):

- [`lag.probe`](lag.probe.html.md#module-lag.probe) – run a spec of probes (commands or `module:function`
  calls) with repeats, warm-up, a timeout and a per-process memory limit, append
  one measurement line per observation, and report a run against the one before.
- [`lag.record`](lag.record.html.md#module-lag.record) – the measurement line and its append-only JSONL log.
- [`lag.compare`](lag.compare.html.md#module-lag.compare) – summaries, bootstrap intervals, Mann-Whitney, SLO checks.
- `python -m lag run SPEC` / `python -m lag report LOG` from the shell.

Note on the doctests below: they measure wall-clock time, which always overshoots
the requested duration by some scheduler-dependent amount. They therefore round
timings to one decimal (a 50ms tolerance) rather than asserting exact values.

### Functions

| [`time_arg_combinations`](#lag.time_arg_combinations)(func, args_base[, ...])   | Feed combinations of arguments to a function, measure how much time it takes to run, and output the timings (and possible function inputs and outputs.   |
|--------------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`time_multiple_calls`](#lag.time_multiple_calls)(func, arguments[, ...])     | Feed collections of arguments to a function, measure how much time it takes to run, and output the timings (and possible function inputs and outputs).   |

### Classes

| [`CumulativeTimings`](#lag.CumulativeTimings)([datas])                  | Context manager that is meant to be used in a loop to time and accumulate both timings and relevant data.   |
|----------------------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------|
| [`TimedContext`](#lag.TimedContext)()                              | Base for timer context.                                                                                     |
| [`TimerAndCallback`](#lag.TimerAndCallback)([callback])                | Context manager that will serve as a timer, with a custom callback called on exit                           |
| [`TimerAndFeedback`](#lag.TimerAndFeedback)([start_msg, end_msg, ...]) | Context manager that will serve as a timer, with custom feedback prints (or logging, or any callback)       |

### *class* lag.CumulativeTimings(datas=None)

Bases: [`list`](https://docs.python.org/3/builtins/stdtypes.html#list), [`TimedContext`](#lag.TimedContext)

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

Bases: [`TimedContext`](#lag.TimedContext)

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

Bases: [`TimedContext`](#lag.TimedContext)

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

| [`compare`](lag.compare.html.md#module-lag.compare)   | Summaries, before/after comparisons and SLO checks over measurement values.   |
|-------------------------------------------------------------------------------|-------------------------------------------------------------------------------|
| [`probe`](lag.probe.html.md#module-lag.probe)       | Run measurement probes from a spec, and report on what they measured.         |
| [`record`](lag.record.html.md#module-lag.record)     | Measurement lines: one JSON object per observation, appended to a log.        |
