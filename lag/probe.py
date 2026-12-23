"""Run measurement probes from a spec, and report on what they measured.

A **spec** describes one system's probes. It is a mapping (or a JSON or YAML file):

.. code-block:: yaml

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

Each repeat of each probe is a subprocess, timed from outside (``wall_s``) and
watched for memory: when it and the processes it starts together pass ``mem_limit_mb``
they are killed and the line says ``killed-memory``, so a heavy probe is the first
thing to die, never the machine. ``peak_rss_mb`` is the peak of the largest single
process, among the command and the children it waited for; with a limit,
``peak_group_rss_mb`` is the largest sum that was sampled.
If the probe prints a JSON object as its last line of output, its numeric entries become
metrics too (``{"hits": 40, "lookups": 50}``, or ``{"hit_rate": {"value": 0.8, "n":
50}}``), which is how a probe reports what only it can see: cache hits, matches found,
rows read. A metric split by group (per tool, per version) is a list of entries,
``{"score": [{"value": 0.9, "group": {"tool": "a"}}, {"value": 0.7, "group": {"tool":
"b"}}]}``; keep the number of groups small.

A non-zero exit is a failure unless the probe says otherwise: with ``ok_exit: [0, 3]``
those codes are results, and the code is reported as the metric ``exit``.

A ``call`` probe runs ``module:function`` through ``python -m lag call`` in a fresh
interpreter; the function's own duration is reported as ``call_s`` (without the
import), and a mapping it returns is reported like printed JSON.

>>> import sys
>>> spec = {'system': 'demo', 'defaults': {'repeats': 3, 'warmup': 0},
...         'probes': [{'id': 'hello', 'cmd': [sys.executable, '-c',
...                     'import json; print(json.dumps({"rows": 7}))']}]}
>>> lines = run_spec(spec, log=[])
>>> sorted({l['metric'] for l in lines})
['peak_rss_mb', 'rows', 'wall_s']
>>> [l['value'] for l in lines if l['metric'] == 'rows']
[7, 7, 7]

The runner is one keyword argument (``runner=``): the default is
:func:`subprocess_runner`; another one (hyperfine, pyperf, a remote host) only has
to take a command and the limits and return the same small result mapping.
"""

from __future__ import annotations

import json
import os
import platform
import math
import shlex
import signal
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

from lag.compare import STATS, _effect_threshold, check_slo, compare, summarize
from lag.record import JsonlLog, default_log, measurement_line, now_iso, runs

DFLT_PROBE = {
    "repeats": 5,
    "warmup": 1,
    "timeout_s": 600.0,
    "mem_limit_mb": None,
    "ok_exit": None,
}
#: The most probes run at once. Heavy measurement must not starve the machine.
MAX_WORKERS = 2
_WATCH_S = 0.1
#: Process groups, wait4 and ps: macOS and Linux. Elsewhere only the timeout is enforced.
_POSIX = hasattr(os, "wait4") and hasattr(os, "killpg")

Runner = Callable[..., Mapping[str, Any]]


# --------------------------------------------------------------------------- spec


def load_spec(spec: str | Path | Mapping[str, Any]) -> dict[str, Any]:
    """A spec as a dict, from a mapping, a ``.json`` file or a ``.yaml`` file."""
    if isinstance(spec, Mapping):
        return dict(spec)
    path = Path(spec).expanduser()
    text = path.read_text(encoding="utf-8")
    if path.suffix in {".yaml", ".yml"}:
        try:
            import yaml
        except ImportError as error:  # pragma: no cover - depends on the env
            raise ImportError(
                "A YAML spec needs PyYAML: pip install 'lag[spec]', "
                "or write the spec as JSON."
            ) from error
        loaded = yaml.safe_load(text)
    else:
        loaded = json.loads(text)
    loaded = dict(loaded or {})
    loaded.setdefault("_dir", str(path.parent))
    return loaded


def _probe_settings(probe: Mapping[str, Any], spec: Mapping[str, Any]) -> dict:
    settings = {**DFLT_PROBE, **spec.get("defaults", {}), **probe}
    if "id" not in settings:
        raise ValueError(f"every probe needs an 'id': {dict(probe)}")
    if ("cmd" in settings) == ("call" in settings):
        raise ValueError(
            f"probe {settings['id']!r} needs exactly one of 'cmd' or 'call'"
        )
    _ok_exits(settings)
    return settings


def _ok_exits(settings: Mapping[str, Any]) -> frozenset[int] | None:
    """The exit codes that are results, not failures; None when the probe names none."""
    codes = settings.get("ok_exit")
    if codes is None:
        return None
    codes = codes if isinstance(codes, (list, tuple)) else [codes]
    if not codes or any(isinstance(c, bool) or not isinstance(c, int) for c in codes):
        raise ValueError(
            f"probe {settings['id']!r}: ok_exit is an exit code or a list of them; got {settings['ok_exit']!r}"
        )
    return frozenset(codes)


def _command(settings: Mapping[str, Any]) -> list[str]:
    if "cmd" in settings:
        cmd = settings["cmd"]
        return shlex.split(cmd) if isinstance(cmd, str) else [str(c) for c in cmd]
    payload = json.dumps(settings.get("kwargs") or {})
    return [sys.executable, "-m", "lag", "call", settings["call"], payload]


# ------------------------------------------------------------------------- runner


def _group_rss_mb(pgid: int) -> float | None:
    """Resident memory of a live process group in MB, from ``ps`` (macOS and Linux).

    The sum over its processes, so memory they share is counted once for each.
    """
    try:
        out = subprocess.run(
            ["ps", "-A", "-o", "pgid=,rss="],
            capture_output=True,
            text=True,
            timeout=2,
        ).stdout
        rows = (line.split() for line in out.splitlines() if line.strip())
        sizes = [int(rss) for group, rss in rows if int(group) == pgid]
        return sum(sizes) / 1024 if sizes else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def _maxrss_mb(rusage) -> float:
    # ru_maxrss is bytes on macOS, kilobytes on Linux.
    scale = 1024 * 1024 if sys.platform == "darwin" else 1024
    return rusage.ru_maxrss / scale


def subprocess_runner(
    cmd: list[str],
    *,
    timeout_s: float | None = None,
    mem_limit_mb: float | None = None,
    cwd: str | None = None,
    env: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Run one command, timed from outside, killed past its time or memory limit.

    The wall time is stamped the moment the process is reaped (a blocking wait), so
    it carries no polling delay. A watchdog thread enforces the limits: it kills the
    whole process group past ``timeout_s``, or when the resident memory of that group
    (the command and the processes it starts, summed, sampled with ``ps``) passes
    ``mem_limit_mb``; a process that exits on its own with a peak above the limit is
    also marked ``killed-memory``. A child that leaves the group (it calls ``setsid``
    or ``setpgid``, as a daemon or an interactive shell's job does) is out of reach:
    it is not in the sampled sum and not killed (if the command waits for it, its peak
    still counts when the command exits). Nor is anything watched after the
    command itself exits. The limit is on resident memory, on every platform. Memory
    that processes share is counted once for each, so give a probe whose forked
    workers share a large block a limit that allows for it.

    ``peak_rss_mb`` is the peak of the largest single process, among the command and the
    children it waited for, limit or not, so runs compare. ``peak_group_rss_mb`` is the
    largest sum seen by the watchdog. It is there only with a limit, and only when the
    command outlives the first sample (about 0.1 s); a shorter peak escapes it. On Linux
    ``peak_rss_mb`` is an upper bound (it may include the launcher's own resident size),
    so it can be above the group's figure. On Windows only the timeout is enforced and no memory figure is taken.
    """
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        start = time.perf_counter()
        proc = subprocess.Popen(
            cmd,
            stdout=out,
            stderr=err,
            cwd=cwd,
            env={**os.environ, **(env or {})},
            start_new_session=_POSIX,
        )
        done = threading.Event()
        reason: dict[str, Any] = {"status": "ok", "peak": 0.0}

        def _kill(status):
            reason["status"] = status
            try:
                if _POSIX:
                    os.killpg(proc.pid, signal.SIGKILL)
                else:  # pragma: no cover - Windows
                    proc.kill()
            except (ProcessLookupError, PermissionError, OSError):
                pass

        def _watch():
            while not done.wait(_WATCH_S):
                elapsed = time.perf_counter() - start
                if timeout_s and elapsed > timeout_s:
                    return _kill("timeout")
                if mem_limit_mb:
                    rss = _group_rss_mb(proc.pid)
                    if rss:
                        reason["peak"] = max(reason["peak"], rss)
                        if rss > mem_limit_mb:
                            return _kill("killed-memory")

        watcher = threading.Thread(target=_watch, daemon=True)
        watcher.start()
        rusage = None
        try:
            if _POSIX:
                _, wait_status, rusage = os.wait4(proc.pid, 0)
                wall = time.perf_counter() - start
                proc.returncode = os.waitstatus_to_exitcode(wait_status)
            else:  # pragma: no cover - Windows: no rusage, memory not sampled
                proc.wait()
                wall = time.perf_counter() - start
        except BaseException:
            _kill("error")
            raise
        finally:
            done.set()
            watcher.join()
        out.seek(0)
        err.seek(0)
        stdout = out.read().decode("utf-8", "replace")
        stderr = err.read().decode("utf-8", "replace")
    status = reason["status"]
    peak = _maxrss_mb(rusage) if rusage else 0.0
    if status == "ok" and mem_limit_mb and max(peak, reason["peak"]) > mem_limit_mb:
        status = "killed-memory"
    elif status == "ok" and proc.returncode != 0:
        status = "error"
    return {
        "status": status,
        "exit": proc.returncode,
        "wall_s": wall,
        "peak_rss_mb": peak,
        "peak_group_rss_mb": reason["peak"] or None,
        "stdout": stdout,
        "stderr": stderr,
    }


#: Metric names the runner writes itself; a probe reporting one of these gets a prefix.
RESERVED = frozenset({"wall_s", "peak_rss_mb", "peak_group_rss_mb"})


def _reported_metrics(
    stdout: str, *, reserved: frozenset[str] = RESERVED
) -> dict[str, Any]:
    """The numeric entries of the last JSON object printed: ``{metric: {value, n?, unit?, group?}}``.

    A metric split by group is reported as a list of such entries, each with its own
    ``group`` (a flat mapping of names to strings or numbers), and comes back as a list.

    >>> out = _reported_metrics('{"s": [{"value": 1, "group": {"tool": "a"}}, {"value": 2}]}')
    >>> out['s']
    [{'value': 1, 'group': {'tool': 'a'}}]
    """
    for text in reversed(stdout.strip().splitlines()):
        text = text.strip()
        if not (text.startswith("{") and text.endswith("}")):
            continue
        try:
            payload = json.loads(text)
        except ValueError:  # bad JSON, or a number past the digit limit
            return {}
        metrics = {}
        for key, value in payload.items():
            name = f"reported_{key}" if key in reserved else key
            if isinstance(value, list):
                entries = _grouped_entries(value)
            else:
                entries = _metric_fields(value)
            if entries:
                metrics[name] = entries
        return metrics
    return {}


def _grouped_entries(value: list) -> list[dict[str, Any]]:
    """The entries of a list-valued metric that name a group, the first of each group only.

    A bare list of numbers is not a metric split by group: taking it would turn one
    repeat into many samples.
    """
    out: dict[tuple, dict[str, Any]] = {}
    for entry in value:
        fields = _metric_fields(entry)
        if fields is None:  # a group reported without a usable number must not vanish
            fields = (
                _metric_fields({**entry, "value": 0})
                if isinstance(entry, Mapping)
                else None
            )
            if fields is not None:
                fields["value"] = None
        if fields is None or "group" not in fields:
            continue
        key = _group_key({"context": fields})
        if key not in out or out[key]["value"] is None:
            out[key] = fields
    return list(out.values())


def _is_finite(number) -> bool:
    try:
        return math.isfinite(number)
    except OverflowError:  # an integer too large for a float
        return False


def _metric_fields(entry: Any) -> dict[str, Any] | None:
    """One reported entry as ``{value, n?, unit?, group?}``; None if it has no finite number."""
    fields = entry if isinstance(entry, Mapping) else {"value": entry}
    number = fields.get("value")
    if isinstance(number, bool) or not isinstance(number, (int, float)):
        return None
    if not _is_finite(number):
        return None
    out = {k: fields[k] for k in ("value", "n", "unit") if k in fields}
    count = out.get("n")
    if "n" in out and (
        isinstance(count, bool) or not isinstance(count, int) or count < 0
    ):
        del out["n"]  # a denominator is a whole number, 0 or more
    group = fields.get("group")
    if group is not None:
        if not isinstance(group, Mapping) or not all(
            v is None
            or isinstance(v, str)
            or (isinstance(v, (int, float)) and _is_finite(v))
            for v in group.values()
        ):
            return None  # a number that cannot be attributed to its group is not kept
        if group:
            out["group"] = dict(group)
    return out


# --------------------------------------------------------------------------- run


def new_run_id() -> str:
    """A run id that sorts by time: ``20261214T101500Z-1a2b3c``."""
    stamp = now_iso().replace("-", "").replace(":", "").replace("+0000", "Z")
    return f"{stamp.split('+')[0]}-{uuid.uuid4().hex[:6]}"


def _version(spec: Mapping[str, Any]) -> str | None:
    if spec.get("version"):
        return str(spec["version"])
    cmd = spec.get("version_cmd")
    if not cmd:
        return None
    cmd = shlex.split(cmd) if isinstance(cmd, str) else list(cmd)
    try:
        return (
            subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=30,
                cwd=spec.get("cwd") or spec.get("_dir"),
            ).stdout.strip()
            or None
        )
    except (OSError, subprocess.SubprocessError):
        return None


def run_probe(
    probe: Mapping[str, Any],
    spec: Mapping[str, Any],
    *,
    run: str,
    version: str | None = None,
    runner: Runner = subprocess_runner,
) -> list[dict[str, Any]]:
    """All repeats of one probe, as measurement lines (warm-up repeats included, marked)."""
    settings = _probe_settings(probe, spec)
    cmd = _command(settings)
    system = spec.get("system", "unnamed")
    cwd = settings.get("cwd") or spec.get("cwd") or spec.get("_dir")
    env = {**spec.get("env", {}), **settings.get("env", {})}
    warmup, repeats = int(settings["warmup"]), int(settings["repeats"])
    ok_exits = _ok_exits(settings)
    lines: list[dict[str, Any]] = []
    for index in range(warmup + repeats):
        result = runner(
            cmd,
            timeout_s=settings["timeout_s"],
            mem_limit_mb=settings["mem_limit_mb"],
            cwd=cwd,
            env=env,
        )
        common = dict(
            run=run,
            repeat=index - warmup,
            warm=index >= warmup if warmup else None,
            version=version,
        )
        status = result["status"]
        if ok_exits is not None and status in {"ok", "error"}:
            status = "ok" if result["exit"] in ok_exits else "error"
        ok = status == "ok"
        context = {"exit": result["exit"]}
        if not ok:
            context["stderr_tail"] = result.get("stderr", "")[-400:]
        lines.append(
            measurement_line(
                system,
                settings["id"],
                "wall_s",
                result["wall_s"],
                unit="s",
                status=status,
                context=context,
                **common,
            )
        )
        memory = {"peak_rss_mb": result.get("peak_rss_mb")}
        if result.get("peak_group_rss_mb") is not None:
            memory["peak_group_rss_mb"] = result["peak_group_rss_mb"]
        lines += [
            measurement_line(
                system,
                settings["id"],
                metric,
                value,
                unit="MB",
                status=status,
                **common,
            )
            for metric, value in memory.items()
        ]
        if ok:
            reserved = RESERVED if ok_exits is None else RESERVED | {"exit"}
            if ok_exits is not None:
                lines.append(
                    measurement_line(
                        system, settings["id"], "exit", result["exit"], **common
                    )
                )
            reported = _reported_metrics(result.get("stdout", ""), reserved=reserved)
            for metric, fields in (
                (name, fields)
                for name, entry in reported.items()
                for fields in (entry if isinstance(entry, list) else [entry])
            ):
                extra = (
                    {"context": {"group": fields["group"]}} if "group" in fields else {}
                )
                lines.append(
                    measurement_line(
                        system,
                        settings["id"],
                        metric,
                        fields["value"],
                        unit=fields.get("unit", ""),
                        n=fields.get("n"),
                        **common,
                        **extra,
                    )
                )
        if result["status"] in {"timeout", "killed-memory"}:
            break  # a probe that blew a limit once will do it again: stop spending
    return lines


def run_spec(
    spec: str | Path | Mapping[str, Any],
    *,
    log: Any = None,
    probes: Iterable[str] | None = None,
    workers: int = 1,
    runner: Runner = subprocess_runner,
) -> list[dict[str, Any]]:
    """Run a spec's probes, append their lines to ``log``, and return them.

    ``log`` is anything with ``extend`` (a list, a :class:`~lag.record.JsonlLog`);
    by default the system's log under the data root. ``workers`` runs that many
    probes at once, at most :data:`MAX_WORKERS`.
    """
    spec = load_spec(spec)
    if log is None:
        log = (
            JsonlLog(spec["log"])
            if spec.get("log")
            else default_log(spec.get("system", "unnamed"))
        )
    wanted = set(probes) if probes else None
    selected = [
        p for p in spec.get("probes", []) if wanted is None or p.get("id") in wanted
    ]
    if wanted and len(selected) != len(wanted):
        known = [p.get("id") for p in spec.get("probes", [])]
        raise KeyError(
            f"unknown probe(s) {sorted(wanted - set(known))}; known: {known}"
        )
    for probe in selected:
        _probe_settings(probe, spec)  # refuse a bad probe before anything runs
    _check_min_effects(spec.get("min_effects"))
    _check_slos(spec.get("slos"))
    run, version = new_run_id(), _version(spec)
    workers = max(1, min(int(workers), MAX_WORKERS))
    lines: list[dict[str, Any]] = []

    def one(probe):
        batch = run_probe(probe, spec, run=run, version=version, runner=runner)
        for line in batch:
            line.setdefault("context", {}).update(
                host_os=platform.system(), workers=workers
            )
        return batch

    def keep(batch):
        log.extend(batch)  # each probe's lines are kept as soon as it ends
        lines.extend(batch)

    if workers == 1:
        for probe in selected:
            keep(one(probe))
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for future in as_completed([pool.submit(one, p) for p in selected]):
                keep(future.result())
    return lines


# ------------------------------------------------------------------------ report


def _group_key(line) -> tuple:
    """A line's group as a sortable key; ``()`` for an ungrouped line."""
    group = (line.get("context") or {}).get("group")
    if not isinstance(group, Mapping):
        return ()
    return tuple(sorted((str(k), _group_value(v)) for k, v in group.items()))


def _group_value(value) -> str:
    """A group label as text; ``5``, ``5.0`` and ``"5"`` name the same group, as do
    ``None`` and ``"None"``."""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value)


def _usable(lines, run, probe, metric, group=None):
    """The measurement lines a figure is made from: ok, not warm-up, with a value.

    ``group``: a group key to keep only its lines; None keeps every group.
    """
    return [
        l
        for l in lines
        if l.get("run") == run
        and l.get("probe") == probe
        and l.get("metric") == metric
        and l.get("status") == "ok"
        and l.get("warm") is not False
        and l.get("value") is not None
        and (group is None or _group_key(l) == group)
    ]


def _values(lines, run, probe, metric, group=None):
    return [l["value"] for l in _usable(lines, run, probe, metric, group)]


def _check_slos(slos) -> list:
    """``slos`` as a list, each entry checked now: a bad one must not fail after the probes ran.

    A ``group`` must be a mapping, or it would check the wrong lines.
    """
    entries = list(slos or ())
    for slo in entries:
        if not isinstance(slo, Mapping) or "probe" not in slo:
            raise ValueError(f"an SLO is a mapping that names its probe: {slo!r}")
        bounds = [slo[k] for k in ("max", "min") if k in slo]
        if not bounds:
            raise ValueError(f"an SLO needs a 'max' or a 'min' bound: {dict(slo)}")
        for bound in bounds:
            try:
                float(bound)  # YAML reads 1e3 as text, so numeric text is a bound too
            except (TypeError, ValueError, OverflowError):
                raise ValueError(f"an SLO's bound is a number: {dict(slo)}") from None
        if slo.get("stat", "p95") not in list(STATS):  # a list: unhashable is no
            raise ValueError(f"an SLO's stat is one of {sorted(STATS)}: {dict(slo)}")
        group = slo.get("group")
        if group is not None and not isinstance(group, Mapping):
            raise ValueError(
                f"an SLO's group is a mapping such as {{tool: a}}: {group!r}"
            )
    return entries


def _check_min_effects(min_effects) -> list:
    """``min_effects`` as a list, each entry checked now rather than at the first comparison."""
    entries = list(min_effects or ())
    for entry in entries:
        if not isinstance(entry, Mapping):
            raise ValueError(
                f"min_effects is a list of min_effect entries, not {entry!r}"
            )
        keys = set(entry)
        if not {"metric", "min_effect"} <= keys <= {"metric", "probe", "min_effect"}:
            raise ValueError(
                f"a min_effect entry takes metric, min_effect and optionally probe: {dict(entry)}"
            )
        _effect_threshold(entry["min_effect"])
    return entries


def _min_effect(min_effects, probe, metric):
    """The ``min_effect`` for one probe and metric: an entry naming the probe wins over one that does not."""
    found = None
    for entry in min_effects:
        if entry.get("metric") == metric and entry.get("probe") in (None, probe):
            if found is None or entry.get("probe") == probe:
                found = entry
    return None if found is None else found["min_effect"]


def _denominator(lines, run, probe, metric, group=None):
    """What the metric's usable lines report their value is over: ``50``, or ``"40-50"`` when
    the repeats disagree (so a changed denominator is never hidden); None when none gives one."""
    ns = [
        l["n"]
        for l in _usable(lines, run, probe, metric, group)
        if l.get("n") is not None
    ]
    if not ns:
        return None
    low, high = min(ns), max(ns)
    return low if low == high else f"{low}-{high}"


def report(
    lines: Iterable[Mapping[str, Any]],
    *,
    run: str | None = None,
    baseline: str | None = None,
    slos: Iterable[Mapping[str, Any]] = (),
    min_effects: Iterable[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """Summarise one run (the latest by default) and compare it with a baseline run.

    The baseline defaults to the run before. Warm-up repeats and failed
    measurements are left out of every figure; failures are counted under ``failed`` (a
    failed warm-up only when the probe never got past it).
    A metric whose lines carry ``n`` (the denominator of a rate or a mean) shows the
    denominator as ``denominator`` (``"40-50"`` when repeats disagree; the baseline's is
    in ``vs_baseline`` when it differs), apart from ``n``, the number of measurement lines.
    ``compare`` still weighs every line equally: it does not use the denominator.

    A grouped metric has one row per group (``row["group"]``), including a group the
    baseline had and this run lacks. An SLO with a ``group`` checks exactly that group;
    one without checks every group and is met only if each is. A failed repeat counts
    against every metric of its probe.
    ``min_effects`` (``{metric, probe?, min_effect}`` entries) set how large a change
    must be to count; see :func:`~lag.compare.compare`.
    """
    lines = list(lines)
    order = runs(lines)
    if not order:
        return {"runs": 0}
    run = run or order[-1]
    if baseline is None and run in order and order.index(run) > 0:
        baseline = order[order.index(run) - 1]
    current = [l for l in lines if l.get("run") == run]
    min_effects = _check_min_effects(min_effects)
    slos = _check_slos(slos)
    before_lines = [
        l
        for l in lines
        if baseline
        and l.get("run") == baseline
        and l.get("warm") is not False
        and l.get("status") == "ok"
    ]
    ran = {l["probe"] for l in current}
    succeeded = {
        l["probe"]
        for l in current
        if l.get("warm") is not False and l.get("status") == "ok"
    }
    # a group seen only while warming up is no group of a probe that went on to work;
    # if it never did, the warm-up's groups are all there is to show as failed
    row_lines = [
        l
        for l in current
        if not (l.get("warm") is False and _group_key(l) and l["probe"] in succeeded)
    ]

    def groups_of(probe, metric):
        """The groups this metric has now or had in the baseline, so none vanishes unseen."""
        return sorted(
            {
                _group_key(l)
                for l in row_lines + before_lines
                if l["probe"] == probe and l["metric"] == metric and _group_key(l)
            }
        )

    #: probes with at least one measured (not warm-up) repeat in this run
    measured = {l["probe"] for l in current if l.get("warm") is not False}

    def failures(probe, mine):
        """Failed repeats: a failed one writes no reported metric, so ask its ``wall_s`` too.

        A failed warm-up is not a sample, unless the probe never got past it.
        """

        def failed(line):
            if probe in measured and line.get("warm") is False:
                return False
            return line.get("status") != "ok"

        own = sum(1 for l in mine if failed(l))
        timed = sum(
            1
            for l in current
            if l["probe"] == probe and l["metric"] == "wall_s" and failed(l)
        )
        return max(own, timed)

    keys = {(l["probe"], l["metric"], _group_key(l)) for l in row_lines}
    keys |= {
        (l["probe"], l["metric"], _group_key(l))
        for l in before_lines
        if l["probe"] in ran and _group_key(l)
    }
    rows = []
    for probe, metric, group in sorted(keys):
        mine = [
            l
            for l in current
            if l["probe"] == probe and l["metric"] == metric and _group_key(l) == group
        ]
        values = _values(lines, run, probe, metric, group)
        # this run's own unit; the baseline's only for a group this run lacks
        unit_lines = mine or [
            l
            for l in before_lines
            if l["probe"] == probe and l["metric"] == metric and _group_key(l) == group
        ]
        row = {
            "probe": probe,
            "metric": metric,
            "unit": unit_lines[0].get("unit", "") if unit_lines else "",
            **summarize(values),
            "failed": failures(probe, mine),
        }
        if group:
            row["group"] = dict(group)
        denominator = _denominator(lines, run, probe, metric, group)
        if denominator is not None:
            row["denominator"] = denominator
        if baseline:
            row["vs_baseline"] = compare(
                _values(lines, baseline, probe, metric, group),
                values,
                min_effect=_min_effect(min_effects, probe, metric),
            )
            before = _denominator(lines, baseline, probe, metric, group)
            if before is not None and before != denominator:
                row["vs_baseline"]["denominator_before"] = before  # not like for like
        rows.append(row)
    checks = []
    for slo in slos:
        metric = slo.get("metric", "wall_s")
        mine = [
            l for l in current if l["probe"] == slo["probe"] and l["metric"] == metric
        ]
        if slo.get("group"):
            wanted = [_group_key({"context": {"group": slo["group"]}})]
        else:
            wanted = groups_of(slo["probe"], metric)
            if not wanted or any(not _group_key(l) for l in mine):
                wanted = [()] + wanted
        for group in wanted:
            values = _values(lines, run, slo["probe"], metric, group)
            check = {**dict(slo), **check_slo(values, slo)}
            if group:
                check["group"] = dict(group)
            failed = failures(slo["probe"], [l for l in mine if _group_key(l) == group])
            if failed:
                check.update(
                    failed=failed, met=False
                )  # a failed repeat is a missed objective
            checks.append(check)
    system = current[0].get("system") if current else None
    version = next((l.get("version") for l in current if l.get("version")), None)
    return {
        "system": system,
        "run": run,
        "version": version,
        "baseline": baseline,
        "rows": rows,
        "slos": checks,
    }


def _fmt(value, digits=3):
    if value is None:
        return "-"
    if isinstance(value, float):
        return f"{value:.{digits}g}"
    return str(value)


def _label(metric: str, group: Mapping | None) -> str:
    """``metric [k=v, ...]``, safe inside one table cell."""
    if not group:
        return metric
    inside = ", ".join(f"{k}={v}" for k, v in sorted(group.items()))
    return f"{metric} [{' '.join(inside.split())}]".replace("|", "\\|")


def render_markdown(rep: Mapping[str, Any]) -> str:
    """A report as a Markdown table (one row per probe and metric), then the SLOs."""
    if not rep.get("rows"):
        return "No measurements."
    head = f"Run `{rep['run']}` of `{rep['system']}`"
    if rep.get("version"):
        head += f" at `{rep['version']}`"
    if rep.get("baseline"):
        head += f", compared with `{rep['baseline']}`"
    has_denominator = any("denominator" in row for row in rep["rows"])
    out = [
        head + ".",
        "",
        "| probe | metric | n |"
        + (" denominator |" if has_denominator else "")
        + " median | p95 | IQR | failed | vs baseline |",
        "|---|---|---|" + ("---|" if has_denominator else "") + "---|---|---|---|---|",
    ]
    for row in rep["rows"]:
        vs = row.get("vs_baseline") or {}
        if vs.get("verdict") in {"lower", "higher"}:
            vs_text = f"{vs['verdict']} ({_fmt(vs['before'])} → {_fmt(vs['after'])})"
        elif vs.get("verdict") == "no meaningful change":
            vs_text = f"{vs['verdict']} ({vs['detectable']}: {_fmt(vs['before'])} → {_fmt(vs['after'])})"
        else:
            vs_text = vs.get("verdict", "-")
        if "denominator_before" in vs:
            vs_text += f" (baseline denominator {vs['denominator_before']})"
        unit = f" {row['unit']}" if row.get("unit") else ""
        out.append(
            f"| {row['probe']} | {_label(row['metric'], row.get('group'))}{unit} | {row.get('n', 0)} | "
            + (f"{_fmt(row.get('denominator'))} | " if has_denominator else "")
            + f"{_fmt(row.get('median'))} | {_fmt(row.get('p95'))} | {_fmt(row.get('iqr'))} | "
            f"{row['failed']} | {vs_text} |"
        )
    if rep.get("slos"):
        out += [
            "",
            "| SLO | stat | bound | observed | n | met |",
            "|---|---|---|---|---|---|",
        ]
        for s in rep["slos"]:
            bound = f"≤ {s['max']}" if "max" in s else f"≥ {s.get('min')}"
            met = {True: "yes", False: "NO", None: "unknown"}[s["met"]]
            out.append(
                f"| {s['probe']} {_label(s.get('metric', 'wall_s'), s.get('group'))} | {s['stat']} | {bound} | "
                f"{_fmt(s.get('observed'))} | {s['n']} | {met} |"
            )
    return "\n".join(out)
