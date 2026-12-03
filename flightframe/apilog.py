"""Every outbound API call, on the record.

Two files under data/api/:

    calls.jsonl   one line per call: when, which service and operation, the
                  HTTP status, how long it took, what it cost, which flight
                  it was for, and the error if there was one. Rotates once.
    usage.json    running totals per month, service and operation, so "what
                  has this cost me" and "is anything failing" are one read.

The tracker used to spend money and swallow errors without a trace; when a
trip went wrong there was nothing to look at afterwards. Nothing here is
allowed to raise: a failed log write must never cost a poll.
"""
from __future__ import annotations

import fcntl
import json
import os
import time
from pathlib import Path
from typing import Any

MAX_LOG_BYTES = 2 * 1024 * 1024


def _dir(data_dir: Path) -> Path:
    d = Path(data_dir) / "api"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _month(now: float) -> str:
    return time.strftime("%Y-%m", time.gmtime(now))


def record(data_dir: Path, service: str, op: str, *, status: int | str,
           ms: float = 0.0, cost: float = 0.0, flight: str | None = None,
           error: str | None = None, now: float | None = None) -> None:
    """Log one call and add it to the month's totals.

    `status` is the HTTP status, or a word when no request was made
    ("budget" when the monthly cap refused it, "error" for a network
    failure). A call counts as failed unless the status is 2xx.
    """
    now = now or time.time()
    ok = isinstance(status, int) and 200 <= status < 300
    line = {"ts": round(now, 1),
            "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)),
            "service": service, "op": op, "status": status,
            "ms": round(ms), "cost": cost}
    if flight:
        line["flight"] = flight
    if error:
        line["error"] = error[:300]
    try:
        d = _dir(data_dir)
        log = d / "calls.jsonl"
        if log.exists() and log.stat().st_size > MAX_LOG_BYTES:
            log.replace(d / "calls.jsonl.1")
        with log.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(line) + "\n")
        # The renderer and the web process both make calls; the lock keeps
        # one from overwriting the other's count.
        with (d / "usage.lock").open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            usage = _read_usage(d)
            month = usage.setdefault(_month(now), {})
            row = month.setdefault(f"{service}:{op}", {
                "calls": 0, "failed": 0, "cost": 0.0, "last_error": None})
            row["calls"] += 1
            row["cost"] = round(row["cost"] + cost, 4)
            if not ok:
                row["failed"] += 1
                row["last_error"] = f"{line['at']} {status} {error or ''}".strip()
            # two months are plenty: this one and the one just billed
            for old in sorted(usage)[:-2]:
                del usage[old]
            tmp = d / "usage.tmp"
            tmp.write_text(json.dumps(usage, indent=1), encoding="utf-8")
            os.replace(tmp, d / "usage.json")
    except OSError:
        pass


def _read_usage(d: Path) -> dict[str, Any]:
    try:
        return json.loads((d / "usage.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def usage(data_dir: Path) -> dict[str, Any]:
    """{month: {"service:op": {calls, failed, cost, last_error}}}"""
    return _read_usage(_dir(data_dir))


def month_cost(data_dir: Path, service: str,
               now: float | None = None) -> float:
    """What `service` has cost so far this calendar month (UTC)."""
    month = usage(data_dir).get(_month(now or time.time()), {})
    return round(sum(row["cost"] for key, row in month.items()
                     if key.startswith(service + ":")), 4)


def recent(data_dir: Path, limit: int = 40,
           errors_only: bool = False) -> list[dict]:
    """The newest calls, oldest first."""
    d = _dir(data_dir)
    lines: list[str] = []
    for name in ("calls.jsonl.1", "calls.jsonl"):
        try:
            lines += (d / name).read_text(encoding="utf-8").splitlines()
        except OSError:
            pass
    out = []
    for raw in lines:
        try:
            row = json.loads(raw)
        except json.JSONDecodeError:
            continue
        ok = isinstance(row.get("status"), int) and 200 <= row["status"] < 300
        if errors_only and ok:
            continue
        out.append(row)
    return out[-limit:]
