"""Cgroup v2 samples and bounded, container-local HTTP telemetry."""
import math
import shutil
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from uuid import uuid4

if __package__:
    from .jobs import event, read, write
else:
    from jobs import event, read, write

CGROUP = Path("/sys/fs/cgroup")
DB = Path("/tmp/visionlab-http.sqlite3")
WINDOW = 300
CAP = 10000


def counter():
    try:
        stats = dict(line.split() for line in (CGROUP / "cpu.stat").read_text().splitlines())
        return int(stats["usage_usec"])
    except (OSError, KeyError, ValueError):
        return None


def number(name):
    try:
        return int((CGROUP / name).read_text())
    except (OSError, ValueError):
        return None


def resources(now, usage, previous):
    cores = limit = None
    if previous and usage is not None:
        then, before = previous
        if before is not None and usage >= before and now > then:
            cores = round((usage - before) / ((now - then) * 1_000_000), 3)
    try:
        quota, period = (CGROUP / "cpu.max").read_text().split()
        limit = round(int(quota) / int(period), 3)
    except (OSError, ValueError, ZeroDivisionError):
        pass
    return dict(timestamp=int(now), cpu=cores, cpuLimit=limit, memory=number("memory.current"),
                memoryLimit=number("memory.max"))


def publish(root, previous, log=False):
    now, usage = time.time(), counter()
    sample = resources(now, usage, previous)
    try:
        write(root / "resources.json", sample)
    except OSError as exc:
        if log:
            event("trainer", "resource_write_failed", uuid4().hex, "WARNING", error_type=type(exc).__name__)
    if log:
        event("trainer", "resources", uuid4().hex, cpu=sample["cpu"], memory=sample["memory"],
              memory_limit=sample["memoryLimit"])
    return now, usage


def trainer_sample(root):
    try:
        sample = read(root / "resources.json")
        keys = ("timestamp", "cpu", "cpuLimit", "memory", "memoryLimit")
        if not isinstance(sample, dict) or not all(
                sample.get(k) is None or (type(sample[k]) in (int, float) and math.isfinite(sample[k])
                                          and sample[k] >= 0) for k in keys):
            return None
        if -2 <= time.time() - sample["timestamp"] < 30:
            return {k: sample.get(k) for k in keys}
    except (OSError, ValueError, KeyError, TypeError, OverflowError):
        pass
    return None


def connect():
    db = sqlite3.connect(DB, timeout=0.025)
    db.execute("PRAGMA synchronous=OFF")
    db.execute("""CREATE TABLE IF NOT EXISTS http(
        id INTEGER PRIMARY KEY, ts REAL, cpu INTEGER, org INTEGER, code INTEGER,
        ms REAL, route TEXT, request_id TEXT)""")
    return db


def record(org, code, ms, route, request_id):
    # Shared by API processes. No request bodies, raw URLs, query strings or user identifiers.
    try:
        with closing(connect()) as db, db:
            now = time.time()
            row = db.execute("INSERT INTO http(ts,cpu,org,code,ms,route,request_id) VALUES(?,?,?,?,?,?,?)",
                             (now, counter(), org, code, ms, route, request_id))
            db.execute("DELETE FROM http WHERE id<=?", (row.lastrowid - CAP,))
            if row.lastrowid % 100 == 0:
                db.execute("DELETE FROM http WHERE ts<?", (now - WINDOW,))
    except sqlite3.Error as exc:
        event("api", "telemetry_write_failed", request_id, "WARNING", error_type=type(exc).__name__)


def overview(root, org):
    now = time.time()
    result = dict(trainer=trainer_sample(root), api=resources(now, counter(), None), disk=None, http=None)
    try:
        disk = shutil.disk_usage(root)
        result["disk"] = dict(free=disk.free, total=disk.total)
    except OSError:
        pass
    try:
        with closing(connect()) as db:
            start = now - WINDOW
            prev = db.execute("SELECT ts,cpu FROM http WHERE ts BETWEEN ? AND ? ORDER BY id DESC LIMIT 1",
                              (start, now - 1)).fetchone()
            result["api"] = resources(now, counter(), prev)
            rows = db.execute("SELECT code,ms FROM http WHERE ts BETWEEN ? AND ? ORDER BY ms", (start, now)).fetchall()
            errors = db.execute("""SELECT ts,code,route,request_id FROM http WHERE ts BETWEEN ? AND ?
                                   AND org=? AND code>=400 ORDER BY id DESC LIMIT 10""", (start, now, org))
            count = len(rows)
            failed = sum(code >= 500 for code, _ in rows)
            result["http"] = dict(count=count, capped=count == CAP, failed=failed,
                                  rejected=sum(400 <= code < 500 for code, _ in rows),
                                  errorRate=round(100 * failed / count, 2) if count else None,
                                  p95=rows[math.ceil(0.95 * count) - 1][1] if count else None,
                                  errors=[dict(timestamp=int(ts), code=code, route=route, requestId=rid)
                                          for ts, code, route, rid in errors])
    except sqlite3.Error:
        event("api", "telemetry_read_failed", uuid4().hex, "WARNING")
    return result
