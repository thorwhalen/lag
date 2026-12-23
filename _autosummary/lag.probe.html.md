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
[`subprocess_runner()`](#lag.probe.subprocess_runner); another one (hyperfine, pyperf, a remote host) only has
to take a command and the limits and return the same small result mapping.

### Module Attributes

| [`MAX_WORKERS`](#lag.probe.MAX_WORKERS)   | The most probes run at once.                                                         |
|----------------------------------------------------------------|--------------------------------------------------------------------------------------|
| [`RESERVED`](#lag.probe.RESERVED)      | Metric names the runner writes itself; a probe reporting one of these gets a prefix. |

### Functions

| [`load_spec`](#lag.probe.load_spec)(spec)                                    | A spec as a dict, from a mapping, a `.json` file or a `.yaml` file.                |
|-----------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------|
| [`new_run_id`](#lag.probe.new_run_id)()                                       | A run id that sorts by time: `20261214T101500Z-1a2b3c`.                            |
| [`render_markdown`](#lag.probe.render_markdown)(rep)                               | A report as a Markdown table (one row per probe and metric), then the SLOs.        |
| [`report`](#lag.probe.report)(lines, \*[, run, baseline, slos, ...])      | Summarise one run (the latest by default) and compare it with a baseline run.      |
| [`run_probe`](#lag.probe.run_probe)(probe, spec, \*, run[, version, runner]) | All repeats of one probe, as measurement lines (warm-up repeats included, marked). |
| [`run_spec`](#lag.probe.run_spec)(spec, \*[, log, probes, workers, runner]) | Run a spec's probes, append their lines to `log`, and return them.                 |
| [`subprocess_runner`](#lag.probe.subprocess_runner)(cmd, \*[, timeout_s, ...])       | Run one command, timed from outside, killed past its time or memory limit.         |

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
must be to count; see [`compare()`](lag.compare.html.md#lag.compare.compare).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### lag.probe.run_probe(probe, spec, \*, run, version=None, runner=<function subprocess_runner>)

All repeats of one probe, as measurement lines (warm-up repeats included, marked).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

### lag.probe.run_spec(spec, \*, log=None, probes=None, workers=1, runner=<function subprocess_runner>)

Run a spec’s probes, append their lines to `log`, and return them.

`log` is anything with `extend` (a list, a [`JsonlLog`](lag.record.html.md#lag.record.JsonlLog));
by default the system’s log under the data root. `workers` runs that many
probes at once, at most [`MAX_WORKERS`](#lag.probe.MAX_WORKERS).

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
