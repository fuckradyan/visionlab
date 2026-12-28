"""Linux process tests, no Django, torch or real experiment volumes required."""
import json
import multiprocessing as mp
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import dispatch
import monitor
from jobs import read, transition, write


class MonitoringTests(unittest.TestCase):
    def test_container_samples(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(monitor, "CGROUP", Path(tmp)):
            root = Path(tmp)
            self.assertIsNone(monitor.counter())
            self.assertIsNone(monitor.resources(3, None, None)["memory"])
            (root / "cpu.max").write_text("150000 100000")
            (root / "memory.max").write_text("max")
            (root / "memory.current").write_text("1024")
            (root / "cpu.stat").write_text("usage_usec 2500000")
            sample = monitor.resources(3, monitor.counter(), (1, 1000000))
            self.assertEqual(sample, dict(timestamp=3, cpu=0.75, cpuLimit=1.5, memory=1024, memoryLimit=None))
            monitor.publish(root, None)
            self.assertEqual(monitor.trainer_sample(root)["memory"], 1024)
            for bad in (sample, {"timestamp": "bad"}, {"timestamp": time.time(), "cpu": -1}):
                write(root / "resources.json", bad)
                self.assertIsNone(monitor.trainer_sample(root))

    def test_failure_scope(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for i in range(13):
                folder = root / "1" / ("2" if i == 12 else "1") / str(i)
                folder.mkdir(parents=True)
                write(folder / "status.json", {"state": "failed", "finished": i,
                                              "requestId": "id-" + str(i), "error": "private"})
            failures = dispatch.stats(root, {"1"})["failures"]
            self.assertEqual(len(failures), 10)
            self.assertEqual(failures[0]["requestId"], "id-11")
            self.assertNotIn("private", str(failures))

    def test_http_metrics(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(monitor, "DB", Path(tmp) / "http.db"):
            root = Path(tmp)
            with patch.object(monitor.time, "time", return_value=time.time() - 301):
                monitor.record(1, 503, 500, "school", "expired")
            for i in range(1, 21):
                monitor.record(1, 500 if i == 20 else 403 if i == 19 else 200, i, "school", str(i))
            http = monitor.overview(root, 1)["http"]
            self.assertEqual([http[k] for k in ("count", "failed", "rejected", "p95", "errorRate")],
                             [20, 1, 1, 19, 5])
            self.assertEqual([e["requestId"] for e in http["errors"]], ["20", "19"])
            with patch.object(monitor, "CAP", 2):
                monitor.record(1, 200, 1, "school", "last")
                self.assertTrue(monitor.overview(root, 1)["http"]["capped"])


def pause_training(folder, status):
    if not dispatch.publish_progress(folder, status, start=True):
        return
    (folder / "entered").touch()
    signal.pause()


def complete(folder, status):
    if not dispatch.publish_progress(folder, status, start=True):
        return
    return "done"


def contend(root, gate):
    def record(folder, status):
        with (folder / "executions").open("a") as out:
            print(os.getpid(), file=out)
        time.sleep(.1)
        return complete(folder, status)

    gate.wait(timeout=10)
    dispatch.run_next(root, record)


class DispatchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        env = patch.dict(os.environ, VISIONLAB_GLOBAL_LIMIT="1", VISIONLAB_PROJECT_LIMIT="1",
                         VISIONLAB_USER_LIMIT="1", VISIONLAB_ATTEMPTS_LIMIT="2")
        env.start()
        self.addCleanup(env.stop)

    def put(self, name, user="1", project="1"):
        folder = self.root / user / project / name
        folder.mkdir(parents=True)
        write(folder / "status.json", {"id": name, "state": "queued", "started": int(time.time())})
        return folder

    def test_time_excludes_queue_and_retry_wait(self):
        status = {}
        with patch("jobs.time.time", side_effect=[1, 2, 5, 6.5, 7, 9, 10, 14]):
            transition(status, "queued", actor="user", user_id=42)
            for state in ("preparing", "running", "interrupted", "queued", "preparing", "running", "done"):
                transition(status, state)
        self.assertEqual(status["events"][0]["actorId"], 42)
        self.assertEqual(status["createdAt"], 1)
        self.assertEqual(status["trainingStartedAt"], 5)
        self.assertEqual(status["finished"], 14)
        self.assertEqual(status["durationSeconds"], 5.5)
        self.assertEqual(status["events"][-1]["durationSeconds"], 4)

    def test_cancel_before_start_has_no_fake_training_time(self):
        folder = self.put("100")
        self.assertTrue(dispatch.cancel(self.root, folder, user_id=1))
        status = read(folder / "status.json")
        self.assertNotIn("trainingStartedAt", status)
        self.assertNotIn("durationSeconds", status)
        self.assertEqual(status["events"][-1]["actorId"], 1)

    def test_project_limit_and_server_ceiling(self):
        os.environ.update(VISIONLAB_GLOBAL_LIMIT="4", VISIONLAB_PROJECT_LIMIT="2")
        for i in range(5):
            folder = self.put(str(i), user=str(i+1), project="1" if i < 2 else "2")
            path = folder / "status.json"
            write(path, {**read(path), "parallelLimit": 1 if i < 2 else 3})
        for name in ("0", "2", "3"):
            folder, _, lease = dispatch.claim(self.root)
            self.addCleanup(lease.close)
            self.assertEqual(folder.name, name)
        self.assertIsNone(dispatch.claim(self.root))

    def start_worker(self, folder):
        (folder / "entered").unlink(missing_ok=True)
        proc = mp.get_context("spawn").Process(target=dispatch.run_next, args=(self.root, pause_training))
        proc.start()
        self.addCleanup(self.stop_worker, proc)
        deadline = time.monotonic() + 8
        while not (folder / "entered").exists():
            self.assertTrue(proc.is_alive() and time.monotonic() < deadline)
            time.sleep(.02)
        return proc

    def stop_worker(self, proc):
        if proc.is_alive():
            proc.kill()
        proc.join(5)
        self.assertEqual(proc.exitcode, -signal.SIGKILL)

    def test_simultaneous_workers(self):
        folder = self.put("100")
        ctx = mp.get_context("spawn")
        gate = ctx.Barrier(3)
        workers = [ctx.Process(target=contend, args=(self.root, gate)) for _ in range(3)]
        for proc in workers:
            proc.start()
        for proc in workers:
            proc.join(15)
            if proc.is_alive():
                proc.kill()
                proc.join()
            self.assertEqual(proc.exitcode, 0)
        self.assertEqual(len((folder / "executions").read_text().splitlines()), 1)
        self.assertEqual(read(folder / "status.json")["attempt"], 1)

    def test_owner_death(self):
        first = self.put("100")
        self.put("200", "2", "2")
        worker = self.start_worker(first)
        self.assertFalse(dispatch.run_next(self.root, complete))
        self.stop_worker(worker)
        self.assertTrue(dispatch.run_next(self.root, complete))
        status = read(first / "status.json")
        self.assertEqual(status["attempt"], 2)
        self.assertEqual([e["attempt"] for e in status["events"]], [1, 1, 1, 1, 2, 2, 2])
        self.assertEqual([e.get("reason") for e in status["events"]],
                         ["claimed", "prepared", "worker_lost", "retry", "claimed", "prepared", "completed"])
        self.assertEqual([e["state"] for e in status["events"]],
                         ["preparing", "running", "interrupted", "queued", "preparing", "running", "done"])
        self.assertTrue(dispatch.run_next(self.root, complete))
        self.assertFalse(dispatch.run_next(self.root, complete))

    def test_exhaustion_does_not_block_next(self):
        first = self.put("100")
        second = self.put("200", "2")
        for _ in range(2):
            self.stop_worker(self.start_worker(first))
        self.assertTrue(dispatch.run_next(self.root, complete))
        self.assertEqual(read(first / "status.json")["state"], "failed")
        last = read(first / "status.json")["events"][-1]
        self.assertEqual((last["attempt"], last["reason"]), (2, "attempts_exhausted"))
        self.assertEqual(read(second / "status.json")["state"], "done")
        self.assertEqual(dispatch.stats(self.root, {"1"})["retries"], 1)

    def test_parallelism_and_fifo(self):
        os.environ["VISIONLAB_GLOBAL_LIMIT"] = "2"
        first = self.put("100")
        same_user = self.put("200", "1", "2")
        same_project = self.put("300", "2", "1")
        other = self.put("400", "2", "2")
        self.start_worker(first)
        self.assertTrue(dispatch.run_next(self.root, complete))
        self.assertEqual(read(other / "status.json")["state"], "done")
        for folder in (same_user, same_project):
            self.assertEqual(read(folder / "status.json")["state"], "queued")
        self.assertFalse(dispatch.run_next(self.root, complete))

    def test_cancel_before_start_and_during_finish(self):
        first = self.put("100")
        self.assertTrue(dispatch.cancel(self.root, first))
        self.assertFalse(dispatch.cancel(self.root, first))
        self.assertFalse(dispatch.run_next(self.root, complete))
        second = self.put("200")

        def cancel_then_finish(folder, status):
            self.assertTrue(dispatch.cancel(self.root, folder))
            return complete(folder, status)

        dispatch.run_next(self.root, cancel_then_finish)
        self.assertEqual(read(second / "status.json")["state"], "cancelled")

    def test_corrupt_status_isolated_and_scoped(self):
        (self.put("100") / "status.json").write_text("{")
        self.put("200", "2", "2")
        self.assertTrue(dispatch.run_next(self.root, complete))
        self.assertEqual(dispatch.stats(self.root, {"1"})["invalid"], 1)
        self.assertEqual(dispatch.stats(self.root, {"2"})["invalid"], 0)

    def test_cancel_during_preparation(self):
        target = self.put("100")

        def prepare(folder, status):
            self.assertEqual(dispatch.stats(self.root, {"1"})["preparing"], 1)
            self.assertTrue(dispatch.cancel(self.root, folder))
            self.assertTrue(dispatch.cancel(self.root, folder))
            self.assertEqual(dispatch.stats(self.root, {"1"})["stopping"], 1)
            self.assertFalse(dispatch.publish_progress(folder, status, start=True))
            self.assertEqual(read(folder / "status.json")["state"], "stopping")

        dispatch.run_next(self.root, prepare)
        events = read(target / "status.json")["events"]
        self.assertEqual([e["state"] for e in events], ["preparing", "stopping", "cancelled"])
        self.assertEqual(events[1]["reason"], "cancel_requested")

    def test_stop_survives_worker_loss(self):
        target = self.put("100")
        proc = self.start_worker(target)
        self.assertTrue(dispatch.cancel(self.root, target))
        self.assertFalse(dispatch.run_next(self.root, complete))
        self.stop_worker(proc)
        self.assertFalse(dispatch.run_next(self.root, complete))
        status = read(target / "status.json")
        self.assertEqual(status["attempt"], 1)
        self.assertEqual([e["state"] for e in status["events"]],
                         ["preparing", "running", "stopping", "cancelled"])

    def test_preparation_interrupted(self):
        target = self.put("100")
        _, _, lease = dispatch.claim(self.root)
        lease.close()
        self.assertTrue(dispatch.run_next(self.root, complete))
        events = read(target / "status.json")["events"]
        self.assertEqual([e["state"] for e in events],
                         ["preparing", "interrupted", "queued", "preparing", "running", "done"])

    def test_invalid_transitions_leave_history_intact(self):
        for source, target in [(None, "running"), ("queued", "done"), ("queued", "queued"),
                               ("preparing", "done"), ("running", "queued"), ("running", "cancelled"),
                               ("stopping", "done"), ("interrupted", "running"), ("unknown", "queued"),
                               ("running", "unknown")]:
            with self.subTest(source=source, target=target):
                status = {"state": source, "events": [{"state": source}]}
                before = json.dumps(status)
                with self.assertRaises(ValueError):
                    transition(status, target)
                self.assertEqual(json.dumps(status), before)

    def test_terminal_states_are_final(self):
        for source in ("done", "cancelled", "failed"):
            for target in ("queued", "preparing", "running", "interrupted", "stopping", "done", "failed", "cancelled"):
                with self.subTest(source=source, target=target):
                    status = {"state": source}
                    with self.assertRaises(ValueError):
                        transition(status, target)
                    self.assertEqual(status, {"state": source})

    def test_early_success_fails_without_blocking_queue(self):
        first = self.put("100")
        second = self.put("200")
        self.assertTrue(dispatch.run_next(self.root, lambda folder, status: "done"))
        events = read(first / "status.json")["events"]
        self.assertEqual([e["state"] for e in events], ["preparing", "failed"])
        self.assertTrue(dispatch.run_next(self.root, complete))
        self.assertEqual(read(second / "status.json")["state"], "done")

    def test_stale_progress_cannot_reopen_job(self):
        folder = self.put("100")
        self.assertTrue(dispatch.run_next(self.root, complete))
        path = folder / "status.json"
        before = path.read_bytes()
        with self.assertRaises(RuntimeError):
            dispatch.publish_progress(folder, {"state": "running", "attempt": 1})
        self.assertEqual(path.read_bytes(), before)

    def test_previous_attempt_cannot_finish_new_attempt(self):
        target = self.put("100")
        path = target / "status.json"

        def late_result(folder, status):
            dispatch.publish_progress(folder, status, start=True)
            write(path, {"state": "running", "attempt": 2})
            return "done"

        with patch("builtins.print") as out:
            dispatch.run_next(self.root, late_result)
        self.assertEqual(read(path), {"state": "running", "attempt": 2})
        self.assertEqual(json.loads(out.call_args.args[0])["event"], "stale_result")

    def test_cancel_after_worker_exit(self):
        target = self.put("100")
        _, _, lease = dispatch.claim(self.root)
        lease.close()
        self.assertTrue(dispatch.cancel(self.root, target))
        events = read(target / "status.json")["events"]
        self.assertEqual([e["state"] for e in events], ["preparing", "stopping", "cancelled"])

    def test_watchdog_retry_and_exhaustion(self):
        target = self.put("100")
        second = self.put("200", "2")
        command = [sys.executable, "-c", """
import os, sys, time
from pathlib import Path
import dispatch
from jobs import read, write
folder = Path(sys.argv[1])
assert dispatch.try_lock(folder) is None
dispatch.publish_progress(folder, read(folder / 'status.json'), start=True)
(folder / 'pid').write_text(str(os.getpid()))
while True:
    # Match the worker's atomic publication even when the watchdog kills this process.
    write(folder.parents[2] / 'heartbeat', time.time())
    time.sleep(.02)
"""]
        for attempt in (1, 2):
            self.assertTrue(dispatch.supervise(self.root, command, .6))
            self.assertTrue(dispatch.online(self.root))
            with self.assertRaises(ProcessLookupError):
                os.kill(int((target / "pid").read_text()), 0)
            status = read(target / "status.json")
            self.assertEqual(status["attempt"], attempt)
            self.assertEqual(status["events"][-2]["reason"], "progress_timeout")
            self.assertEqual(status["state"], "queued" if attempt == 1 else "failed")
        self.assertEqual(status["events"][-1]["reason"], "attempts_exhausted")
        self.assertTrue(dispatch.run_next(self.root, complete))
        self.assertEqual(read(second / "status.json")["state"], "done")

    def test_cancel_stalled_attempt(self):
        target = self.put("100")
        command = [sys.executable, "-c", """
from pathlib import Path
import dispatch, sys, time
folder = Path(sys.argv[1])
assert dispatch.cancel(folder.parents[2], folder)
time.sleep(30)
"""]
        dispatch.supervise(self.root, command, .6)
        status = read(target / "status.json")
        self.assertEqual([e["state"] for e in status["events"]], ["preparing", "stopping", "cancelled"])
        self.assertFalse(dispatch.run_next(self.root, complete))

    def test_progress_extends_deadline(self):
        path = self.root / "progress"
        path.touch()
        code = "import sys,time,pathlib; p=pathlib.Path(sys.argv[1]); [(p.touch(),time.sleep(.1)) for _ in range(14)]"
        with subprocess.Popen([sys.executable, "-c", code, str(path)]) as process:
            dispatch.watch(process, path, .6)
            self.assertEqual(process.returncode, 0)

    def test_invalid_stall_timeout(self):
        for value in ("0", "-1", "86401", "abc"):
            with patch.dict(os.environ, VISIONLAB_STALL_SECONDS=value), self.assertRaises(ValueError):
                dispatch.stall_seconds()

    def test_health(self):
        for value in (None, time.time() - 31, time.time() + 100, "bad"):
            write(self.root / "heartbeat", value)
            self.assertFalse(dispatch.online(self.root))
        write(self.root / "heartbeat", time.time())
        self.assertTrue(dispatch.online(self.root))

    def test_error_log(self):
        folder = self.put("100")
        def fail(folder, status):
            raise RuntimeError("private-test-marker")
        with patch("builtins.print") as out:
            dispatch.run_next(self.root, fail)
        events = [json.loads(c.args[0]) for c in out.call_args_list]
        self.assertEqual([e["event"] for e in events], ["started", "training_error", "failed"])
        self.assertEqual(events[1]["job_id"], folder.name)
        self.assertEqual(events[1]["error_type"], "RuntimeError")
        self.assertNotIn("private-test-marker", str(events))
        self.assertEqual(read(folder / "status.json")["events"][-1]["reason"], "training_error")

    def test_cancel_history_before_first_attempt(self):
        folder = self.put("100")
        self.assertTrue(dispatch.cancel(self.root, folder))
        last = read(folder / "status.json")["events"][-1]
        self.assertEqual((last["attempt"], last["reason"]), (0, "cancel_requested"))

    def test_invalid_quota(self):
        os.environ["VISIONLAB_PROJECT_LIMIT"] = "0"
        with self.assertRaises(ValueError):
            dispatch.limits()


if __name__ == "__main__":
    unittest.main()
