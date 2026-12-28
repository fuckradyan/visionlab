"""One Linux volume shared by Django and local trainer replicas."""
import fcntl
import json
import os
import subprocess
import tempfile
from pathlib import Path
import time
from contextlib import contextmanager

if __package__:
    from .jobs import event, read, transition, write
else:
    from jobs import event, read, transition, write

ACTIVE = ("queued", "preparing", "running", "stopping")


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
    counts = dict(queued=0, preparing=0, running=0, stopping=0, failed=0, invalid=0, retries=0)
    oldest = 0
    failures = []
    for folder, status in entries(root, projects):
        state = status["state"]
        if state in counts:
            counts[state] += 1
        counts["retries"] += max(0, status.get("attempt", 1) - 1)
        if state == "failed" and type(status.get("finished")) is int:
            failures.append(dict(timestamp=status["finished"], job=folder.name, project=folder.parent.name,
                                 requestId=status.get("requestId") or folder.name))
        if state == "queued":
            oldest = max(oldest, int(time.time()) - status.get("started", int(time.time())))
    failures.sort(key=lambda item: item["timestamp"], reverse=True)
    return dict(counts, oldest=oldest, heartbeat=age(root), limits=limits(), failures=failures[:10])


def finish(folder, status, state, *, reason=None, actor="trainer", user_id=None):
    if state == "cancelled" and status["state"] in ("preparing", "running"):
        # A worker may have exited before the cancellation request took the lock.
        transition(status, "stopping", actor="user", user_id=user_id)
    if state == "cancelled" and status["state"] != "stopping":
        reason = "cancel_requested"
    transition(status, state, reason=reason, actor=actor, user_id=user_id)
    write(folder / "status.json", status)


def cancel(root, folder, *, user_id=None):
    with mutex(root):
        status = read(folder / "status.json")
        if status["state"] not in ACTIVE:
            return False
        (folder / "cancel").touch()
        lease = try_lock(folder)
        if not lease and status["state"] != "stopping":
            transition(status, "stopping", actor="user", user_id=user_id)
            write(folder / "status.json", status)
        if lease:
            with lease:
                finish(folder, status, "cancelled", actor="user", user_id=user_id)
        return True


def publish_progress(folder, status, *, start=False):
    # Serialize progress with cancel() so stale worker data cannot overwrite stopping.
    with mutex(folder.parents[2]):
        if (folder / "cancel").exists():
            return False
        saved = read(folder / "status.json")
        expected = "preparing" if start else "running"
        if (saved["state"] != expected or status["state"] != expected
                or saved.get("attempt") != status.get("attempt")):
            raise RuntimeError("Устаревшее состояние попытки обучения.")
        if start:
            transition(status, "running")
        write(folder / "status.json", status)
        return True


def recover(folder, status, reason, attempts):
    """Called under the scheduler mutex only after the previous writer has exited."""
    if status["state"] == "stopping":
        finish(folder, status, "cancelled")
        return
    status.setdefault("attempt", 1)
    transition(status, "interrupted", reason=reason, actor="scheduler")
    if reason == "progress_timeout" and status.get("timeoutSeconds"):
        status["events"][-1]["timeoutSeconds"] = status["timeoutSeconds"]
    if (folder / "cancel").exists():
        finish(folder, status, "cancelled")
    elif status["attempt"] >= attempts:
        status["error"] = "Исчерпан лимит попыток после прерывания обучения."
        finish(folder, status, "failed", reason="attempts_exhausted", actor="scheduler")
    else:
        transition(status, "queued", reason="retry", actor="scheduler")
        write(folder / "status.json", status)


def claim(root):
    cap = limits()
    with mutex(root):
        busy = []
        waiting = []
        for folder, status in entries(root):
            if status["state"] not in ACTIVE:
                continue
            if status["state"] != "queued":
                lease = try_lock(folder)
                if lease is None:
                    busy.append(folder)
                    continue
                lease.close()
                recover(folder, status, "worker_lost", cap["attempts"])
                if status["state"] != "queued":
                    continue
            if status.get("attempt", 0) >= cap["attempts"]:
                status["error"] = "Исчерпан лимит попыток после прерывания обучения."
                finish(folder, status, "failed", reason="attempts_exhausted", actor="scheduler")
                continue
            waiting.append((folder, status))
        if len(busy) >= cap["global"]:
            return None
        for folder, status in sorted(waiting, key=lambda pair: pair[0].name):
            limit = status.get("parallelLimit")
            project_cap = min(cap["project"], limit) if type(limit) is int and limit > 0 else cap["project"]
            if sum(p.parent.name == folder.parent.name for p in busy) >= project_cap:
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
                transition(status, "preparing", actor="scheduler")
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
    return execute(root, train, *job)


def execute(root, train, folder, status, lease):
    with lease:
        context = dict(request_id=status.get("requestId", folder.name), job_id=folder.name,
                       experiment_id=folder.name, attempt=status["attempt"])
        event("trainer", "started", **context)
        error = "Обучение не было начато."
        try:
            result = train(folder, status)
            if not (folder / "cancel").exists() and (result != "done" or status["state"] != "running"):
                raise RuntimeError("Trainer returned without completing training")
            json.dumps(status, allow_nan=False)
        except Exception as exc:
            event("trainer", "training_error", level="ERROR", error_type=type(exc).__name__, **context)
            result = "failed"
            error = str(exc) if isinstance(exc, ValueError) else "Проверьте изображения и журнал сервиса trainer."
        with mutex(root):
            saved = read(folder / "status.json")
            if saved.get("attempt") != context["attempt"] or saved["state"] not in ("preparing", "running", "stopping"):
                event("trainer", "stale_result", level="WARNING", **context)
                return True
            if (folder / "cancel").exists() or saved["state"] == "stopping":
                status, state = saved, "cancelled"
            elif result == "done" and saved["state"] == "running":
                state = "done"
            else:
                status, state = saved, "failed"
                status["error"] = error
            finish(folder, status, state, reason="training_error" if state == "failed" else None)
            event("trainer", state, level="ERROR" if state == "failed" else "INFO", **context)
    return True


def stall_seconds():
    seconds = int(os.environ.get("VISIONLAB_STALL_SECONDS", "300"))
    if not 5 <= seconds <= 86400:
        raise ValueError("VISIONLAB_STALL_SECONDS must be between 5 and 86400")
    return seconds


def watch(process, progress, timeout):
    """The training thread touches a private file. Service heartbeat is unrelated."""
    stamp = progress.stat().st_mtime_ns
    deadline = time.monotonic() + timeout
    while True:
        try:
            process.wait(timeout=max(0, min(1, deadline - time.monotonic())))
            return None
        except subprocess.TimeoutExpired:
            current = progress.stat().st_mtime_ns
            if current != stamp:
                stamp = current
                deadline = time.monotonic() + timeout
            elif time.monotonic() >= deadline:
                process.kill()
                process.wait()
                return "progress_timeout"


def supervise(root, command, timeout):
    job = claim(root)
    if not job:
        return False
    folder, claimed, lease = job
    # Inherit the same flock. Neither a parent crash nor a timeout can start a second writer.
    with lease, tempfile.TemporaryDirectory() as tmp:
        progress = Path(tmp) / "progress"
        progress.touch()
        fd = lease.fileno()
        try:
            with subprocess.Popen([*command, str(folder), str(fd), str(progress)], pass_fds=(fd,)) as process:
                try:
                    reason = watch(process, progress, timeout) or "worker_lost"
                finally:
                    if process.poll() is None:
                        process.kill()
                        process.wait()
        except OSError:
            reason = "worker_lost"
        with mutex(root):
            saved = read_status(folder / "status.json")
            if (saved and saved["state"] in ("preparing", "running", "stopping")
                    and saved.get("attempt") == claimed["attempt"]):
                event("trainer", reason, claimed.get("requestId", folder.name), level="WARNING",
                      experiment_id=folder.name, job_id=folder.name, attempt=claimed["attempt"],
                      timeout_seconds=timeout)
                if reason == "progress_timeout":
                    saved["timeoutSeconds"] = timeout
                recover(folder, saved, reason, claimed["maxAttempts"])
    return True
