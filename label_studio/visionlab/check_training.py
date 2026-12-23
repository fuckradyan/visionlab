"""Run with python check_training.py in the trainer environment. No project data needed."""
import hashlib
import math
import tempfile
import sys
import unittest
from pathlib import Path

import dispatch
import jobs
import worker
import spatial
import torch


def run_folder(tmp):
    folder = Path(tmp) / "1" / "1" / "1"
    folder.mkdir(parents=True)
    return folder


class TrainingTests(unittest.TestCase):
    def setUp(self):
        self.config = dict(task=0, source="demo", activation="ReLU", widths=[16, 32], epochs=2)

    def test_validation(self):
        jobs.validate(self.config)
        for key, value in (("task", 3), ("widths", []), ("widths", [16]*6), ("widths", [17]),
                           ("activation", "unknown"), ("epochs", True), ("epochs", 0), ("epochs", 51)):
            with self.assertRaises(ValueError):
                jobs.validate({**self.config, key: value})
        with self.assertRaises(ValueError):
            jobs.check_counts([{"label": "a"}, {"label": "b"}])

    def test_choices(self):
        label = {"type": "choices", "value": {"choices": ["circle"]}}
        self.assertEqual(jobs.choice([[label, {"type": "polygonlabels"}]]), "circle")
        with self.assertRaises(ValueError):
            jobs.choice([[label], [{"type": "choices", "value": {"choices": ["square"]}}]])

    def test_metrics(self):
        obj = {"box": [0, 0, 1, 1], "label": "a"}
        hit = dict(obj, score=0.8)
        miss = dict(obj, score=0.9, box=[0, 0, 0.1, 0.1])
        rows = [{"objects": [obj]}]
        self.assertEqual(spatial.detection_metrics([[hit]], rows, ["a"]), (1., 1.))
        self.assertEqual(spatial.detection_metrics([[]], rows, ["a"]), (0., 0.))
        self.assertEqual(spatial.detection_metrics([[hit, miss]], rows, ["a"]), (0.5, 1.))
        self.assertEqual(spatial.detection_metrics([[dict(hit, score=0.2)]], rows, ["a"]), (1., 0.))
        y = torch.tensor([[[1, 1], [0, 0]]])
        logits = torch.tensor([[[[0, 1], [1, 1]], [[1, 0], [0, 0]]]])
        iou, dice = spatial.score(logits, y, 2, [], ["a"])
        self.assertAlmostEqual(iou, 0.5)
        self.assertAlmostEqual(dice, 2/3)

    def test_sizes_and_legacy(self):
        for size in (48, 64, 96):
            for task in (1, 2):
                config = dict(self.config, task=task, size=size, widths=[16, 32, 16, 32])
                jobs.validate(config)
                model = worker.network(config, 2)
                with torch.no_grad():
                    output = model(torch.zeros(1, 3, size, size))
                expected = (1, 7, size//2, size//2) if task == 1 else (1, 3, size, size)
                self.assertEqual(tuple(output.shape), expected)
        for task, size in ((1, 32), (2, 128), (2, 48.0), (0, 48)):
            with self.assertRaises(ValueError):
                jobs.validate(dict(self.config, task=task, size=size))
        with tempfile.TemporaryDirectory() as tmp:
            folder = run_folder(tmp)
            config = dict(self.config, task=2)
            old = worker.network(config, 1, legacy=True)
            torch.save({"config": config, "classes": ["a"], "weights": old.state_dict()}, folder / "model.pt")
            worker.Image.new("RGB", (36, 24)).save(folder / "old.png")
            self.assertIn("mask", worker.predict(folder, folder / "old.png"))

    def test_project_regions(self):
        for kind in (1, 2):
            with tempfile.TemporaryDirectory() as tmp:
                folder = run_folder(tmp)
                rows = []
                for i in range(10):
                    left = 5 + i*4
                    items = [
                        {"type": "rectanglelabels", "value": {"rectanglelabels": ["square"],
                            "x": left, "y": 10, "width": 40, "height": 40}},
                        {"type": "polygonlabels", "value": {"polygonlabels": ["square"],
                            "points": [[left, 10], [left+40, 10], [left+40, 50], [left, 50]]}},
                    ]
                    if kind == 1:
                        items.append({"type": "rectanglelabels", "value": {"rectanglelabels": ["square"],
                                      "x": 70, "y": 65, "width": 20, "height": 20}})
                    rows.append({"index": i, "objects": jobs.regions([items], kind)})
                    image = worker.Image.new("RGB", (100, 100), "white")
                    worker.ImageDraw.Draw(image).rectangle((left, 10, left+40, 50), fill="red")
                    if kind == 1:
                        worker.ImageDraw.Draw(image).rectangle((70, 65, 90, 85), fill="red")
                    image.save(folder / f"{i}.img", format="PNG")
                jobs.write(folder / "rows.json", rows)
                config = dict(self.config, task=kind, source="project", epochs=1, size=64)
                status = {"config": config, "metrics": []}
                jobs.transition(status, "queued")
                jobs.write(folder / "status.json", status)
                dispatch.run_next(Path(tmp), worker.train)
                result = jobs.read(folder / "status.json")
                self.assertEqual(result["state"], "done")
                self.assertEqual([e["state"] for e in result["events"]], ["queued", "preparing", "running", "done"])
                self.assertEqual(result["sizes"], {"train": 6, "validation": 2, "test": 2})
                self.assertEqual(result["classes"], ["square"])
                self.assertTrue(math.isfinite(result["metrics"][0]["trainLoss"]))
                self.assertTrue(0 <= result["secondary"] <= 1)
                samples = jobs.read(folder / "examples.json")["samples"]
                self.assertEqual(len(samples), 2)
                if kind == 1:
                    self.assertEqual(len(samples[0]["targets"]), 2)
                self.assertIn("targetMask" if kind == 2 else "targets", samples[0])
                self.assertIn("mask" if kind == 2 else "boxes", samples[0])
                self.assertIn("items", worker.predict(folder, folder / "0.img"))

    def test_spatial(self):
        for kind in (1, 2):
            with tempfile.TemporaryDirectory() as tmp:
                folder = run_folder(tmp)
                path = folder / "status.json"
                jobs.write(path, {"config": dict(self.config, task=kind, epochs=1), "state": "queued"})
                dispatch.run_next(Path(tmp), worker.train)
                self.assertEqual(jobs.read(path)["state"], "done")
                result = worker.predict(folder, folder / "0.img")
                self.assertIn("items", result)
                self.assertEqual("mask" in result, kind == 2)

    def test_supervised_training(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = run_folder(tmp) / "status.json"
            jobs.write(path, {"config": self.config, "state": "queued"})
            command = [sys.executable, "-u", worker.__file__, "--attempt"]
            self.assertTrue(dispatch.supervise(Path(tmp), command, 60))
            result = jobs.read(path)
            self.assertEqual([e["state"] for e in result["events"]], ["preparing", "running", "done"])
            self.assertEqual(len(result["metrics"]), 2)

    def test_pipeline(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = run_folder(tmp)
            path = folder / "status.json"

            def run():
                jobs.write(path, {"config": self.config, "state": "queued"})
                dispatch.run_next(Path(tmp), worker.train)
                return jobs.read(path)

            result = run()
            self.assertEqual([event["state"] for event in result["events"]], ["preparing", "running", "done"])
            self.assertEqual(result["dataset"]["seed"], jobs.SEED)
            self.assertEqual(sum(c["test"] for c in result["dataset"]["counts"].values()), 24)
            self.assertEqual(result["state"], "done")
            self.assertEqual(len(result["metrics"]), 2)
            self.assertTrue(all(math.isfinite(m["trainLoss"]) and m["trainLoss"] > 0 for m in result["metrics"]))
            self.assertEqual(result["sizes"], dict(train=72, validation=24, test=24))
            self.assertTrue((folder / "model.pt").is_file())
            prediction = worker.predict(folder, folder / "0.img")
            self.assertAlmostEqual(sum(item["score"] for item in prediction["items"]), 1, places=5)
            weights = folder / "model.pt"
            raw = weights.read_bytes()
            self.assertEqual(result["artifact"], {"size": len(raw), "sha256": hashlib.sha256(raw).hexdigest()})
            self.assertEqual(result["training"]["seed"], jobs.SEED)
            self.assertEqual(len(result["trainerSha256"]), 64)
            weights.write_bytes(bytes([raw[0] ^ 1]) + raw[1:])
            with self.assertRaisesRegex(ValueError, "повреждён"):
                worker.predict(folder, folder / "0.img")
            self.assertFalse((folder / "model.pt.tmp").exists())
            snapshot = jobs.read(folder / "snapshot.json")
            samples = jobs.read(folder / "examples.json")["samples"]
            self.assertEqual([s["number"]-1 for s in samples], snapshot["split"]["test"][:3])
            self.assertEqual(samples[0]["expected"], snapshot["images"][samples[0]["number"]-1]["label"])
            indices = sum(snapshot["split"].values(), [])
            self.assertEqual(sorted(indices), list(range(120)))
            self.config.update(source="project", epochs=1, widths=[16]*5)
            jobs.write(folder / "rows.json", snapshot["images"])
            repeat = run()
            self.assertEqual(repeat["state"], "done")
            self.assertEqual(repeat["dataset"], result["dataset"])
            (folder / "cancel").touch()
            jobs.write(path, {"config": self.config, "state": "running", "metrics": [{"epoch": 1}], "best": 1})
            dispatch.run_next(Path(tmp), worker.train)
            stopped = jobs.read(path)
            self.assertEqual(stopped["state"], "cancelled")
            self.assertEqual(stopped["metrics"], [{"epoch": 1}])
            self.assertEqual([e["state"] for e in stopped["events"]], ["interrupted", "cancelled"])


if __name__ == "__main__":
    unittest.main()
