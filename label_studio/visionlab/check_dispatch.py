"""Linux process tests, no Django, torch or real experiment volumes required."""
import json
import multiprocessing as mp
import os
import signal
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import dispatch
from jobs import read, write


def pause_training(folder, status):
    (folder / "entered").touch()
    signal.pause()


def complete(folder, status):
    status["state"] = "done"


def contend(root, gate):
    def record(folder, status):
        with (folder / "executions").open("a") as out:
            print(os.getpid(), file=out)
        time.sleep(.1)
        complete(folder, status)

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
        self.assertEqual([e["state"] for e in status["events"]],
                         ["running", "interrupted", "queued", "running", "done"])
        self.assertTrue(dispatch.run_next(self.root, complete))
        self.assertFalse(dispatch.run_next(self.root, complete))

    def test_exhaustion_does_not_block_next(self):
        first = self.put("100")
        second = self.put("200", "2")
        for _ in range(2):
            self.stop_worker(self.start_worker(first))
        self.assertTrue(dispatch.run_next(self.root, complete))
        self.assertEqual(read(first / "status.json")["state"], "failed")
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
            complete(folder, status)

        dispatch.run_next(self.root, cancel_then_finish)
        self.assertEqual(read(second / "status.json")["state"], "cancelled")

    def test_corrupt_status_isolated_and_scoped(self):
        (self.put("100") / "status.json").write_text("{")
        self.put("200", "2", "2")
        self.assertTrue(dispatch.run_next(self.root, complete))
        self.assertEqual(dispatch.stats(self.root, {"1"})["invalid"], 1)
        self.assertEqual(dispatch.stats(self.root, {"2"})["invalid"], 0)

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

    def test_invalid_quota(self):
        os.environ["VISIONLAB_PROJECT_LIMIT"] = "0"
        with self.assertRaises(ValueError):
            dispatch.limits()


if __name__ == "__main__":
    unittest.main()
