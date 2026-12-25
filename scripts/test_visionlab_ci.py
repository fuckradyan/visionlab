"""Offline checks for fail-closed regression and disposable deployment cleanup."""
import os
import subprocess
import unittest
from unittest.mock import patch

import visionlab_ci as ci


@patch.dict(os.environ, CI_APP_IMAGE="ci/app:test", CI_TRAINER_IMAGE="ci/trainer:test")
class PipelineTests(unittest.TestCase):
    @patch.object(ci, "run")
    def test_failed_training_gate_prevents_deployment(self, run):
        def fail_training(*args, **kwargs):
            if "check_training.py" in args:
                raise subprocess.CalledProcessError(1, args)

        run.side_effect = fail_training
        with self.assertRaises(subprocess.CalledProcessError):
            ci.main()
        self.assertFalse(any("up" in c.args for c in run.call_args_list))

    @patch.object(ci, "ready")
    @patch.object(ci, "run")
    def test_failed_browser_gate_propagates_and_cleans_only_current_stack(self, run, ready):
        def browser_failure(*args, **kwargs):
            if "port" in args:
                return "127.0.0.1:53123"
            if args[:2] == ("node", "scripts/visionlab_ui.cjs"):
                raise subprocess.CalledProcessError(1, args)

        run.side_effect = browser_failure
        with self.assertRaises(subprocess.CalledProcessError):
            ci.main()
        start = next(c.args for c in run.call_args_list if "up" in c.args)
        self.assertRegex(start[3], r"^visionlab-ci-[a-f0-9]{16}$")
        self.assertEqual(run.call_args.args[:6], start[:6])
        self.assertEqual(run.call_args.args[6:8], ("down", "--volumes"))
        self.assertEqual(ready.call_count, 2)
        self.assertEqual(os.environ["VISIONLAB_CI_PORT"], "53123")

    @patch.object(ci, "ready")
    @patch.object(ci, "run")
    def test_reject_public_binding(self, run, ready):
        run.return_value = "0.0.0.0:53123"
        with self.assertRaises(ValueError):
            ci.main()
        ready.assert_not_called()
        self.assertIn("down", run.call_args.args)


if __name__ == "__main__":
    unittest.main()
