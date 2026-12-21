"""Tests of the probe runner, the measurement log and the comparisons."""

import json
import os
import sys

import pytest

from lag.compare import compare, check_slo, mann_whitney
from lag.probe import render_markdown, report, run_spec, subprocess_runner
from lag.record import JsonlLog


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
