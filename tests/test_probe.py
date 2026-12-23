"""Tests of the probe runner, the measurement log and the comparisons."""

import json
import os
import sys

import pytest

from lag.compare import compare, check_slo, mann_whitney
from lag.probe import render_markdown, report, run_spec, subprocess_runner
from lag.record import JsonlLog, measurement_line


def _spec(tmp_path, probes, **extra):
    return {"system": "t", "defaults": {"repeats": 3, "warmup": 1}, "probes": probes, **extra}


def test_run_appends_lines_and_marks_warmup(tmp_path):
    log = JsonlLog(tmp_path / "m.jsonl")
    spec = _spec(tmp_path, [{"id": "noop", "cmd": [sys.executable, "-c", "pass"]}])
    lines = run_spec(spec, log=log)
    walls = [l for l in lines if l["metric"] == "wall_s"]
    assert [l["warm"] for l in walls] == [False, True, True, True]
    assert len(list(log)) == len(lines)
    assert len({l["run"] for l in lines}) == 1


def test_reported_metrics_with_denominator(tmp_path):
    code = 'import json; print("noise"); print(json.dumps({"hit_rate": {"value": 0.8, "n": 50}, "ok": True}))'
    lines = run_spec(_spec(tmp_path, [{"id": "p", "cmd": [sys.executable, "-c", code]}]), log=[])
    rates = [l for l in lines if l["metric"] == "hit_rate"]
    assert rates and all(l["value"] == 0.8 and l["n"] == 50 for l in rates)
    assert not [l for l in lines if l["metric"] == "ok"]  # booleans are not metrics


def test_timeout_stops_the_probe(tmp_path):
    spec = _spec(tmp_path, [{"id": "slow", "cmd": [sys.executable, "-c", "import time; time.sleep(5)"],
                             "timeout_s": 0.3, "warmup": 0}])
    lines = run_spec(spec, log=[])
    walls = [l for l in lines if l["metric"] == "wall_s"]
    assert len(walls) == 1 and walls[0]["status"] == "timeout"
    assert walls[0]["value"] < 2


@pytest.mark.skipif(not hasattr(os, "wait4"), reason="memory is sampled on POSIX only")
def test_memory_limit_kills_first():
    code = "import time; x = bytearray(300 * 1024 * 1024); time.sleep(3)"
    result = subprocess_runner([sys.executable, "-c", code], mem_limit_mb=100, timeout_s=10)
    assert result["status"] == "killed-memory"
    assert result["wall_s"] < 3


@pytest.mark.skipif(not hasattr(os, "wait4"), reason="memory is sampled on POSIX only")
def test_memory_limit_counts_the_children_of_a_launcher():
    # as with `uv run` or a shell: the first process stays small, its children hold the memory
    hold = "import time; x = bytearray(120 * 1024 * 1024); time.sleep(15)"
    launch = (
        "import subprocess, sys; "
        f"ps = [subprocess.Popen([sys.executable, '-c', {hold!r}]) for _ in range(2)]; "
        "[p.wait() for p in ps]"
    )
    result = subprocess_runner(
        [sys.executable, "-c", launch], mem_limit_mb=200, timeout_s=20
    )
    assert result["status"] == "killed-memory"
    assert result["peak_group_rss_mb"] > 200 > result["peak_rss_mb"]  # no process passes it alone
    assert result["wall_s"] < 10


@pytest.mark.skipif(not hasattr(os, "wait4"), reason="memory is sampled on POSIX only")
def test_a_limit_does_not_change_what_peak_rss_means(tmp_path):
    hold = "import time; x = bytearray(60 * 1024 * 1024); time.sleep(1.5)"
    launch = (
        "import subprocess, sys; "
        f"ps = [subprocess.Popen([sys.executable, '-c', {hold!r}]) for _ in range(2)]; "
        "[p.wait() for p in ps]"
    )
    probe = {"cmd": [sys.executable, "-c", launch], "warmup": 0, "repeats": 1}
    spec = _spec(tmp_path, [{"id": "free", **probe}, {"id": "limited", "mem_limit_mb": 4000, **probe}])
    got = {(l["probe"], l["metric"]): l["value"] for l in run_spec(spec, log=[])}
    assert got["limited", "peak_rss_mb"] == pytest.approx(got["free", "peak_rss_mb"], rel=0.2)
    assert got["limited", "peak_group_rss_mb"] > 120
    assert ("free", "peak_group_rss_mb") not in got


def test_a_failed_repeat_fails_the_slo():
    log = [{"run": "r", "system": "s", "probe": "p", "metric": "wall_s", "value": 0.1, "status": "ok"}
           for _ in range(4)]
    log.append({"run": "r", "system": "s", "probe": "p", "metric": "wall_s", "value": 9.0, "status": "timeout"})
    check = report(log, slos=[{"probe": "p", "stat": "p95", "max": 1.0}])["slos"][0]
    assert check["met"] is False and check["failed"] == 1


def test_reserved_and_nonfinite_reported_metrics(tmp_path):
    code = 'import json; print(json.dumps({"wall_s": 1, "x": float("nan"), "y": 2}))'
    lines = run_spec(_spec(tmp_path, [{"id": "p", "cmd": [sys.executable, "-c", code],
                                        "warmup": 0, "repeats": 1}]), log=[])
    metrics = {l["metric"] for l in lines}
    assert "reported_wall_s" in metrics and "y" in metrics and "x" not in metrics


def test_error_status(tmp_path):
    lines = run_spec(_spec(tmp_path, [{"id": "bad", "cmd": [sys.executable, "-c", "raise SystemExit(3)"],
                                       "warmup": 0, "repeats": 1}]), log=[])
    assert lines[0]["status"] == "error" and lines[0]["context"]["exit"] == 3


def test_call_probe(tmp_path):
    (tmp_path / "benchmod.py").write_text("def f(k=1):\n    return {'items': k * 2}\n")
    spec = _spec(tmp_path, [{"id": "c", "call": "benchmod:f", "kwargs": {"k": 4}, "repeats": 2}],
                 env={"PYTHONPATH": os.pathsep.join([str(tmp_path), *sys.path])})
    lines = run_spec(spec, log=[])
    assert {l["metric"] for l in lines} >= {"call_s", "items", "wall_s"}
    assert all(l["value"] == 8 for l in lines if l["metric"] == "items")


def test_report_compares_with_previous_run_and_checks_slo(tmp_path):
    log = []
    for run, base in (("r1", 1.0), ("r2", 0.5)):
        for i in range(6):
            log.append({"run": run, "system": "s", "probe": "p", "metric": "wall_s", "unit": "s",
                        "value": base + i * 0.01, "status": "ok", "warm": True})
    rep = report(log, slos=[{"probe": "p", "metric": "wall_s", "stat": "p95", "max": 0.6}])
    assert rep["run"] == "r2" and rep["baseline"] == "r1"
    assert rep["rows"][0]["vs_baseline"]["verdict"] == "lower"
    assert rep["slos"][0]["met"] is True
    text = render_markdown(rep)
    assert "| p | wall_s s | 6 |" in text and "lower" in text


def test_compare_no_change_and_insufficient():
    same = [1.0, 1.1, 0.9, 1.05, 0.95, 1.0]
    assert compare(same, list(reversed(same)))["verdict"] == "no detectable change"
    short = compare([1.0, 1.0, 1.0], same)
    assert short["verdict"] == "insufficient data" and short["need_n"] == 5


def test_mann_whitney_symmetric():
    a, b = [1, 2, 3, 4, 5, 6], [4, 5, 6, 7, 8, 9]
    assert abs(mann_whitney(a, b)["p"] - mann_whitney(b, a)["p"]) < 1e-12


def test_slo_unknown_without_values():
    assert check_slo([], {"max": 1})["met"] is None


def test_cli_run_and_report(tmp_path, capsys):
    from lag.__main__ import main

    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps(_spec(tmp_path, [{"id": "noop", "cmd": [sys.executable, "-c", "pass"]}],
                                     log=str(tmp_path / "m.jsonl"))))
    assert main(["run", str(spec)]) == 0
    assert main(["report", str(tmp_path / "m.jsonl"), "--json"]) == 0
    out = capsys.readouterr().out
    assert '"system": "t"' in out


def test_report_shows_the_metrics_own_denominator():
    log = [
        {"run": "r1", "system": "s", "probe": "p", "metric": "mean_score", "value": 0.0,
         "n": 2, "status": "ok", "warm": True},
        {"run": "r1", "system": "s", "probe": "p", "metric": "wall_s", "value": 1.0,
         "status": "ok", "warm": True},
    ]
    rep = report(log)
    by_metric = {r["metric"]: r for r in rep["rows"]}
    assert by_metric["mean_score"]["n"] == 1 and by_metric["mean_score"]["denominator"] == 2
    assert "denominator" not in by_metric["wall_s"]
    text = render_markdown(rep)
    assert "| n | denominator |" in text and "| p | mean_score | 1 | 2 |" in text
    assert "denominator" not in render_markdown(report(log[1:]))  # no column when none reports one


def _line(run, n, value=0.5):
    return {"run": run, "system": "s", "probe": "p", "metric": "rate", "value": value,
            "n": n, "status": "ok", "warm": True}


def test_denominator_shows_disagreement_and_baseline_change():
    rep = report([_line("r1", 99), _line("r2", 40), _line("r2", 50)])
    row = rep["rows"][0]
    assert row["denominator"] == "40-50" and row["vs_baseline"]["denominator_before"] == 99
    assert "baseline denominator 99" in render_markdown(rep)
    same = report([_line("r1", 50), _line("r2", 50)])["rows"][0]
    assert same["denominator"] == 50 and "denominator_before" not in same["vs_baseline"]


def test_reported_denominator_must_be_a_whole_number():
    from lag.probe import _reported_metrics

    out = _reported_metrics(json.dumps({"a": {"value": 1.0, "n": "x|y"}, "b": {"value": 1.0, "n": True},
                                        "c": {"value": 1.0, "n": 0}, "d": {"value": 1.0, "n": -1}}))
    assert "n" not in out["a"] and "n" not in out["b"] and "n" not in out["d"] and out["c"]["n"] == 0


def _one(code, **probe):
    return {
        "system": "demo",
        "defaults": {"repeats": 2, "warmup": 0},
        "probes": [{"id": "p", "cmd": [sys.executable, "-c", code], **probe}],
    }


def test_ok_exit_makes_an_exit_code_a_result():
    code = 'import sys, json; print(json.dumps({"rows": 1})); sys.exit(3)'
    lines = run_spec(_one(code, ok_exit=[0, 3]), log=[])
    assert {l["status"] for l in lines} == {"ok"}
    assert [l["value"] for l in lines if l["metric"] == "exit"] == [3, 3]
    assert "rows" in {l["metric"] for l in lines}
    other = run_spec(_one(code, ok_exit=0), log=[])
    assert {l["status"] for l in other} == {"error"}
    plain = run_spec(_one(code), log=[])
    assert {l["status"] for l in plain} == {"error"}
    assert "exit" not in {l["metric"] for l in plain}


@pytest.mark.parametrize("bad", ["3", [], [True], [1.5]])
def test_a_bad_ok_exit_is_refused_before_anything_runs(bad):
    with pytest.raises(ValueError, match="ok_exit"):
        run_spec(_one("pass", ok_exit=bad), log=[])


def _metric(run, value, group=None, probe="p"):
    context = {"group": group} if group else None
    return measurement_line(
        "d", probe, "score", value, run=run, context=context
    )


def test_grouped_metrics_get_a_row_each_and_slos_cover_every_group(tmp_path):
    code = (
        'import json; print(json.dumps({"score": ['
        '{"value": 0.9, "group": {"tool": "a"}}, {"value": 0.2, "group": {"tool": "b|c"}},'
        '{"value": 1, "group": "bad"}]}))'
    )
    lines = run_spec(_one(code), log=[])
    slo = {"probe": "p", "metric": "score", "stat": "min", "min": 0.5}
    rep = report(lines, slos=[slo, {**slo, "group": {"tool": "a"}}])
    rows = [r for r in rep["rows"] if r["metric"] == "score"]
    assert [(r["group"], r["median"]) for r in rows] == [
        ({"tool": "a"}, 0.9),
        ({"tool": "b|c"}, 0.2),
    ]
    assert [c["met"] for c in rep["slos"]] == [True, False, True]
    md = render_markdown(rep)
    assert "score [tool=b\\|c]" in md and "score [tool=a]" in md


def test_groups_are_compared_with_their_own_baseline():
    lines = [_metric("r1", v, {"t": "a"}) for v in [1.0] * 5]
    lines += [_metric("r1", v, {"t": "b"}) for v in [9.0] * 5]
    lines += [_metric("r2", v, {"t": "a"}) for v in [1.0] * 5]
    lines += [_metric("r2", v, {"t": "b"}) for v in [3.0] * 5]
    verdicts = [r["vs_baseline"]["verdict"] for r in report(lines)["rows"]]
    assert verdicts == ["no detectable change", "lower"]


def test_a_change_smaller_than_min_effect_is_not_meaningful():
    lines = [_metric("r1", 569 + i / 100) for i in range(5)]
    lines += [_metric("r2", 568 + i / 100) for i in range(5)]
    assert report(lines)["rows"][0]["vs_baseline"]["verdict"] == "lower"
    for effect, verdict in [("1%", "no meaningful change"), (0.5, "lower"), (2, "no meaningful change")]:
        rep = report(lines, min_effects=[{"metric": "score", "min_effect": effect}])
        assert rep["rows"][0]["vs_baseline"]["verdict"] == verdict, effect
    assert "no meaningful change (lower" in render_markdown(rep)
    # an entry naming the probe wins over the general one, in either order
    entries = [{"metric": "score", "min_effect": 2}, {"metric": "score", "probe": "p", "min_effect": 0}]
    for order in (entries, entries[::-1]):
        assert report(lines, min_effects=order)["rows"][0]["vs_baseline"]["verdict"] == "lower"


@pytest.mark.parametrize("bad", ["5", -1, True, "x%", float("nan")])
def test_a_bad_min_effect_is_refused(bad):
    with pytest.raises(ValueError, match="min_effect"):
        compare([1] * 5, [2] * 5, min_effect=bad)


def test_a_list_needs_groups_and_one_entry_per_group():
    from lag.probe import _reported_metrics

    g = {"tool": "a"}
    out = _reported_metrics(
        json.dumps(
            {
                "ids": [101, 102],
                "s": [{"value": 1, "group": g}, {"value": 2, "group": g}, {"value": 3}],
            }
        )
    )
    assert out == {"s": [{"value": 1, "group": g}]}


def _timed(run, status, repeat):
    return measurement_line(
        "d", "p", "wall_s", 0.1, run=run, repeat=repeat, status=status
    )


def test_failed_repeats_and_vanished_groups_do_not_pass_an_slo():
    lines = [_metric("r1", 1, {"t": "a"}), _metric("r1", 1, {"t": "b"})]
    lines += [_timed("r2", "ok", 0), _timed("r2", "error", 1), _metric("r2", 1, {"t": "a"})]
    rep = report(lines, slos=[{"probe": "p", "metric": "score", "stat": "max", "max": 5}])
    assert [(c["group"]["t"], c["met"]) for c in rep["slos"]] == [("a", False), ("b", False)]
    gone = {r["group"]["t"]: r for r in rep["rows"] if r["metric"] == "score"}["b"]
    assert gone["n"] == 0 and gone["failed"] == 1
    fine = report(
        [l for l in lines if l["status"] == "ok"],
        slos=[{"probe": "p", "metric": "score", "stat": "max", "max": 5}],
    )
    assert [c["met"] for c in fine["slos"]] == [True, None]


@pytest.mark.parametrize(
    "entry",
    [{"metric": "m", "min_effect": "5"}, {"metric": "m", "min_effect": 1, "group": {}}],
)
def test_a_bad_min_effects_entry_is_refused_before_anything_runs(entry):
    spec = {**_one("raise SystemExit('ran')"), "min_effects": [entry]}
    log = []
    with pytest.raises(ValueError, match="min_effect"):
        run_spec(spec, log=log)
    assert log == []
    with pytest.raises(ValueError, match="min_effect"):
        report([_metric("r1", 1)], min_effects=[entry])


def test_a_group_that_is_not_a_mapping_does_not_break_the_report():
    line = measurement_line("d", "p", "score", 1, run="r", context={"group": "x"})
    assert report([line])["rows"][0]["n"] == 1


def test_a_row_keeps_its_own_unit_and_a_failed_warmup_is_not_a_failure():
    old = measurement_line("d", "p", "t", 900, run="r1", unit="ms")
    new = measurement_line("d", "p", "t", 1.2, run="r2", unit="s")
    warmup = measurement_line(
        "d", "p", "wall_s", 1, run="r2", status="error", context={}, warm=False
    )
    rep = report([old, warmup, new], slos=[{"probe": "p", "metric": "t", "stat": "max", "max": 5}])
    assert [r["unit"] for r in rep["rows"] if r["metric"] == "t"] == ["s"]
    assert rep["slos"][0]["met"] is True


@pytest.mark.parametrize(
    "extra", [{"slos": [{"probe": "p", "group": "a"}]}, {"min_effects": ["m"]}]
)
def test_a_malformed_spec_entry_is_refused_before_anything_runs(extra):
    log = []
    with pytest.raises(ValueError):
        run_spec({**_one("pass"), **extra}, log=log)
    assert log == []


def test_an_integer_too_large_for_a_float_is_dropped():
    from lag.probe import _reported_metrics

    assert _reported_metrics(json.dumps({"big": 10**400, "ok": 1})) == {
        "ok": {"value": 1}
    }


def test_a_probe_that_never_gets_past_warmup_has_failed():
    hung = measurement_line(
        "d", "p", "wall_s", 9, run="r", status="timeout", context={}, warm=False
    )
    rep = report([hung], slos=[{"probe": "p", "max": 100}])
    assert rep["rows"][0]["failed"] == 1 and rep["slos"][0]["met"] is False
