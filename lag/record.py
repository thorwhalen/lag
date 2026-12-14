"""Measurement lines: one JSON object per observation, appended to a log.

A *measurement line* is the unit every monitor writes and every optimiser reads. It
names what was measured (``system``, ``probe``, ``metric``), the number and its
``unit``, and enough context to compare it later: the ``run`` it belongs to, which
``repeat`` it was, whether that repeat was ``warm``, the ``version`` measured, and a
``status`` saying whether the measurement itself succeeded. A number that cannot say
what produced it is not kept.

>>> line = measurement_line('demo', 'sleep', 'wall_s', 0.51, unit='s', run='r1',
...                         when='2026-12-14T10:00:00+00:00')
>>> line['system'], line['metric'], line['value'], line['status']
('demo', 'wall_s', 0.51, 'ok')

The log is anything with ``extend`` and iteration: a plain ``list`` in memory, or a
:class:`JsonlLog` over a file (the default for the CLI). That is the store seam: a
dol-backed or remote log only has to offer the same two operations.

>>> log = []
>>> log.extend([line])
>>> [l['value'] for l in log]
[0.51]
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping

#: The statuses a measurement can carry. Anything but ``ok`` means the value is
#: absent or not to be trusted, and reports count it separately.
STATUSES = ("ok", "error", "timeout", "killed-memory")

#: Where logs go when the caller names none: data, never inside a code repository.
DFLT_DATA_ROOT = Path(
    os.environ.get("LAG_DATA_ROOT", Path.home() / ".local" / "share" / "lag")
)


def now_iso() -> str:
    """The current UTC time, to the second, as ISO 8601."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def measurement_line(
    system: str,
    probe: str,
    metric: str,
    value: float | int | None,
    *,
    unit: str = "",
    run: str = "",
    repeat: int | None = None,
    warm: bool | None = None,
    version: str | None = None,
    status: str = "ok",
    n: int | None = None,
    when: str | None = None,
    context: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Make one measurement line, refusing a status outside :data:`STATUSES`.

    ``n`` is the denominator when the value is a rate or a count over something
    (hits over lookups, matches over lines): a rate without its ``n`` cannot be
    weighed, so give it whenever the value is a proportion.
    """
    if status not in STATUSES:
        raise ValueError(f"status must be one of {STATUSES}, not {status!r}")
    line: dict[str, Any] = {
        "when": when or now_iso(),
        "system": system,
        "run": run,
        "probe": probe,
        "metric": metric,
        "value": value,
        "unit": unit,
        "status": status,
    }
    optional = {
        "repeat": repeat,
        "warm": warm,
        "version": version,
        "n": n,
        "context": dict(context) if context else None,
    }
    line.update({k: v for k, v in optional.items() if v is not None})
    return line


class JsonlLog:
    """An append-only JSON-lines file of measurement lines.

    >>> import tempfile
    >>> log = JsonlLog(Path(tempfile.mkdtemp()) / 'sub' / 'demo.jsonl')
    >>> log.extend([{'metric': 'wall_s', 'value': 1.0}, {'metric': 'wall_s', 'value': 2.0}])
    >>> [l['value'] for l in log]
    [1.0, 2.0]
    >>> len(log)
    2
    """

    def __init__(self, path: str | Path):
        self.path = Path(path).expanduser()

    def extend(self, lines: Iterable[Mapping[str, Any]]) -> None:
        """Append lines, creating the file and its folder on first use."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as f:
            for line in lines:
                f.write(json.dumps(line, ensure_ascii=False, sort_keys=True) + "\n")

    def append(self, line: Mapping[str, Any]) -> None:
        """Append one line."""
        self.extend([line])

    def __iter__(self) -> Iterator[dict[str, Any]]:
        if not self.path.exists():
            return
        with self.path.open(encoding="utf-8") as f:
            for number, text in enumerate(f, 1):
                text = text.strip()
                if not text:
                    continue
                try:
                    yield json.loads(text)
                except json.JSONDecodeError as error:
                    raise ValueError(
                        f"{self.path}:{number} is not a JSON line: {error}"
                    ) from error

    def __len__(self) -> int:
        return sum(1 for _ in self)

    def __repr__(self) -> str:
        return f"JsonlLog({str(self.path)!r})"


def default_log(system: str) -> JsonlLog:
    """The log a system's lines go to when no path is given."""
    return JsonlLog(DFLT_DATA_ROOT / "measurements" / f"{system}.jsonl")


def runs(lines: Iterable[Mapping[str, Any]]) -> list[str]:
    """The run ids in a log, oldest first (by first appearance).

    >>> runs([{'run': 'a'}, {'run': 'b'}, {'run': 'a'}])
    ['a', 'b']
    """
    seen: dict[str, None] = {}
    for line in lines:
        seen.setdefault(line.get("run", ""), None)
    return list(seen)
