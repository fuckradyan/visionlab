"""One Linux volume shared by Django and local trainer replicas."""
import fcntl
import json
import os
import time
from contextlib import contextmanager

if __package__:
    from .jobs import event, read, transition, write
else:
    from jobs import event, read, transition, write

ACTIVE = ("queued", "running")


def limits():
    result = {}
    for key, default in (("global", 1), ("project", 1), ("user", 1), ("attempts", 2)):
        name = "VISIONLAB_" + key.upper() + "_LIMIT"
        value = int(os.environ.get(name, default))
        if not 1 <= value <= 32:
            raise ValueError(f"{name} must be between 1 and 32")
        result[key] = value
    return result


@contextmanager
def mutex(root):
    # Training holds a separate fd outside this short scheduling section.
    with (root / ".dispatch.lock").open("a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        yield


def try_lock(folder):
    stream = (folder / ".training.lock").open("a")
    try:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        stream.close()
        return None
    return stream


def read_status(path):
    try:
        status = read(path)
    except FileNotFoundError:
        return None
    except ValueError:
        return {"state": "invalid"}
    if (not isinstance(status, dict)
            or status.get("state") not in (*ACTIVE, "done", "cancelled", "failed")
            or type(status.get("attempt", 0)) is not int
            or type(status.get("started", 0)) is not int
            or not isinstance(status.get("events", []), list)):
        return {"state": "invalid"}
    return status


def entries(root, projects=None):
    for path in root.glob("*/*/*/status.json"):
        folder = path.parent
        owner, project = folder.parent.parent.name, folder.parent.name
        if not owner.isdecimal() or not project.isdecimal() or (projects is not None and project not in projects):
            continue
        status = read_status(path)
        if status is not None:
            yield folder, status


def age(root):
    try:
        elapsed = time.time() - float(read(root / "heartbeat"))
        return max(0, int(elapsed)) if elapsed >= -2 else None
    except (OSError, ValueError, TypeError, OverflowError):
        return None


def online(root):
    seconds = age(root)
    return seconds is not None and seconds < 30


def stats(root, projects):
    counts = dict(queued=0, running=0, failed=0, invalid=0, retries=0)
    oldest = 0
    for folder, status in entries(root, projects):
        state = status["state"]
        if state in counts:
            counts[state] += 1
        counts["retries"] += max(0, status.get("attempt", 1) - 1)
        if state == "queued":
            oldest = max(oldest, int(time.time()) - status.get("started", int(time.time())))
    return dict(counts, oldest=oldest, heartbeat=age(root), limits=limits())


def finish(folder, status, state):
    transition(status, state)
    status["finished"] = int(time.time())
    write(folder / "status.json", status)


def cancel(root, folder):
    with mutex(root):
        status = read(folder / "status.json")
        if status["state"] not in ACTIVE:
            return False
        (folder / "cancel").touch()
        lease = try_lock(folder)
        if lease:
            with lease:
                finish(folder, status, "cancelled")
        return True


def claim(root):
    cap = limits()
    with mutex(root):
        busy = []
        waiting = []
        for folder, status in entries(root):
            if status["state"] not in ACTIVE:
                continue
            if status["state"] == "running":
                lease = try_lock(folder)
                if lease is None:
                    busy.append(folder)
                    continue
                lease.close()
                # No live owner. The kernel released the lock on process exit.
                status.setdefault("attempt", 1)
                transition(status, "interrupted")
                if (folder / "cancel").exists():
                    finish(folder, status, "cancelled")
                    continue
                if status["attempt"] >= cap["attempts"]:
                    status["error"] = "Исчерпан лимит попыток после прерывания обучения."
                    finish(folder, status, "failed")
                    continue
                transition(status, "queued")
                write(folder / "status.json", status)
            if status.get("attempt", 0) >= cap["attempts"]:
                status["error"] = "Исчерпан лимит попыток после прерывания обучения."
                finish(folder, status, "failed")
                continue
            waiting.append((folder, status))
        if len(busy) >= cap["global"]:
            return None
        for folder, status in sorted(waiting, key=lambda pair: pair[0].name):
            if sum(p.parent.name == folder.parent.name for p in busy) >= cap["project"]:
                continue
            if sum(p.parent.parent == folder.parent.parent for p in busy) >= cap["user"]:
                continue
            lease = try_lock(folder)
            if lease is None:
                continue
            try:
                if (folder / "cancel").exists():
                    finish(folder, status, "cancelled")
                    lease.close()
                    continue
                status.update(attempt=status.get("attempt", 0) + 1, maxAttempts=cap["attempts"],
                              metrics=[], claimed=int(time.time()))
                status.pop("best", None)
                transition(status, "running")
                write(folder / "status.json", status)
                return folder, status, lease
            except BaseException:
                lease.close()
                raise
    return None


def run_next(root, train):
    job = claim(root)
    if not job:
        return False
    folder, status, lease = job
    with lease:
        context = dict(request_id=status.get("requestId", folder.name), job_id=folder.name,
                       experiment_id=folder.name, attempt=status["attempt"])
        event("trainer", "started", **context)
        try:
            train(folder, status)
            if status["state"] not in ("done", "cancelled"):
                raise RuntimeError("Trainer returned without a terminal state")
            json.dumps(status, allow_nan=False)
        except Exception as exc:
            event("trainer", "training_error", level="ERROR", error_type=type(exc).__name__, **context)
            status = read(folder / "status.json")
            status.update(state="failed", error=str(exc) if isinstance(exc, ValueError)
                          else "Проверьте изображения и журнал сервиса trainer.")
        with mutex(root):
            state = "cancelled" if (folder / "cancel").exists() else status["state"]
            finish(folder, status, state)
            event("trainer", state, level="ERROR" if state == "failed" else "INFO", **context)
    return True
