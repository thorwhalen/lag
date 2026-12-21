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
[`JsonlLog`](#lag.record.JsonlLog) over a file (the default for the CLI). That is the store seam: a
dol-backed or remote log only has to offer the same two operations.

```pycon
>>> log = []
>>> log.extend([line])
>>> [l['value'] for l in log]
[0.51]
```

### Module Attributes

| [`STATUSES`](#lag.record.STATUSES)       | The statuses a measurement can carry.   |
|-----------------------------------------------------------------|-----------------------------------------|
| [`DFLT_DATA_ROOT`](#lag.record.DFLT_DATA_ROOT) | data, never inside a code repository.   |

### Functions

| [`default_log`](#lag.record.default_log)(system)                                | The log a system's lines go to when no path is given.                                                           |
|-----------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------|
| [`measurement_line`](#lag.record.measurement_line)(system, probe, metric, value, \*) | Make one measurement line, refusing a status outside [`STATUSES`](#lag.record.STATUSES). |
| [`now_iso`](#lag.record.now_iso)()                                          | The current UTC time, to the second, as ISO 8601.                                                               |
| [`runs`](#lag.record.runs)(lines)                                        | The run ids in a log, oldest first (by first appearance).                                                       |

### Classes

| [`JsonlLog`](#lag.record.JsonlLog)(path)   | An append-only JSON-lines file of measurement lines.   |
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
  [`JsonlLog`](#lag.record.JsonlLog)

### lag.record.measurement_line(system, probe, metric, value, `*`, unit='', run='', repeat=None, warm=None, version=None, status='ok', n=None, when=None, context=None)

Make one measurement line, refusing a status outside [`STATUSES`](#lag.record.STATUSES).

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
