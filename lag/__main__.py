"""Command line: run a probe spec, report on a measurement log, or time one call.

    python -m lag run SPEC [--probe ID ...] [--log PATH] [--workers N]
    python -m lag report LOG [--run ID] [--baseline ID] [--spec SPEC] [--json]
    python -m lag call module:function ['{"kwarg": 1}']

``run`` appends measurement lines to the spec's log (``log:`` in the spec, else
``~/.local/share/lag/measurements/<system>.jsonl``) and prints the report of the
run it just made. ``call`` is what a spec's ``call:`` probes run in a fresh
interpreter: it imports the function, times the call alone, and prints one JSON
line with ``call_s`` and whatever numeric mapping the function returned.
"""

from __future__ import annotations

import argparse
import importlib
import json
import sys
import time

from lag.probe import load_spec, render_markdown, report, run_spec
from lag.record import JsonlLog, default_log


def _call(target: str, payload: str | None) -> int:
    module_name, _, func_name = target.partition(":")
    if not func_name:
        raise SystemExit(f"call target must be 'module:function', not {target!r}")
    func = getattr(importlib.import_module(module_name), func_name)
    kwargs = json.loads(payload) if payload else {}
    start = time.perf_counter()
    result = func(**kwargs)
    elapsed = time.perf_counter() - start
    out = {"call_s": elapsed}
    if isinstance(result, dict):
        out.update(result)
    print("\n" + json.dumps(out, default=str))  # its own line, whatever came before
    return 0


def _log_for(spec, explicit):
    if explicit:
        return JsonlLog(explicit)
    if spec.get("log"):
        return JsonlLog(spec["log"])
    return default_log(spec.get("system", "unnamed"))


def main(argv: list[str] | None = None) -> int:
    """Entry point of ``python -m lag``."""
    parser = argparse.ArgumentParser(
        prog="python -m lag", description=__doc__.split("\n")[0]
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_run = sub.add_parser(
        "run", help="run a spec's probes and append measurement lines"
    )
    p_run.add_argument("spec")
    p_run.add_argument("--probe", action="append", help="only this probe (repeatable)")
    p_run.add_argument("--log", help="the measurement log (JSONL) to append to")
    p_run.add_argument("--workers", type=int, default=1, help="probes at once (max 2)")
    p_run.add_argument("--json", action="store_true", help="print the report as JSON")

    p_rep = sub.add_parser(
        "report", help="summarise a run and compare it with a baseline"
    )
    p_rep.add_argument("log")
    p_rep.add_argument("--run")
    p_rep.add_argument("--baseline")
    p_rep.add_argument("--spec", help="a spec whose slos and min_effects to apply")
    p_rep.add_argument("--json", action="store_true")

    p_call = sub.add_parser("call", help="time one function call (used by call probes)")
    p_call.add_argument("target")
    p_call.add_argument("kwargs", nargs="?")

    args = parser.parse_args(argv)
    if args.command == "call":
        return _call(args.target, args.kwargs)
    if args.command == "run":
        spec = load_spec(args.spec)
        log = _log_for(spec, args.log)
        lines = run_spec(spec, log=log, probes=args.probe, workers=args.workers)
        if not lines:
            raise SystemExit("no probe ran: check the spec's probes and --probe")
        rep = report(
            list(log),
            run=lines[0]["run"] if lines else None,
            slos=spec.get("slos", ()),
            min_effects=spec.get("min_effects", ()),
        )
        print(f"{len(lines)} lines appended to {log}", file=sys.stderr)
    else:
        spec = load_spec(args.spec) if args.spec else {}
        rep = report(
            list(JsonlLog(args.log)),
            run=args.run,
            baseline=args.baseline,
            slos=spec.get("slos", ()),
            min_effects=spec.get("min_effects", ()),
        )
    print(json.dumps(rep, indent=2, default=str) if args.json else render_markdown(rep))
    return 0


if __name__ == "__main__":
    sys.exit(main())
