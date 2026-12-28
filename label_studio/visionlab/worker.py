import base64
import io
import hashlib
import dispatch
import monitor
import logging
import os
import sys
import spatial
import random
import time
import math
from pathlib import Path
from threading import Thread

import numpy as np
import PIL
import torch
from PIL import Image, ImageDraw, ImageOps
from torch import nn

from jobs import event, artifact_info, open_model, split_rows, ROOT, SEED, check_counts, dataset_report, read, validate, write

torch.set_num_threads(2)


def generate(folder):
    rng = random.Random(SEED)
    rows = []
    for i in range(120):
        image = Image.new("RGB", (64, 64), "#f2f5fb")
        draw = ImageDraw.Draw(image)
        size = rng.randint(26, 44)
        x, y = (rng.randint(2, 61 - size) for _ in range(2))
        color = tuple(rng.randint(10, 160) for _ in range(3))
        shape = draw.ellipse if i % 2 else draw.rectangle
        shape((x, y, x + size, y + size), fill=color)
        image.save(folder / f"{i}.img", format="PNG")
        rows.append({"label": "Круг" if i % 2 else "Квадрат", "index": i})
    return rows


def dataset(folder, rows, progress=None):
    images, targets, seen = [], [], set()
    check_counts(rows)
    names = sorted({row["label"] for row in rows})
    for row in rows:
        path = folder / f"{row['index']}.img"
        with Image.open(path, formats=["PNG", "JPEG", "WEBP"]) as im:
            if im.width * im.height > 16000000:
                raise ValueError("Разрешение изображения превышает 16 Мп.")
            image = ImageOps.pad(ImageOps.exif_transpose(im).convert("RGB"), (32, 32), color="white")
        digest = hashlib.sha256(image.tobytes()).hexdigest()
        if digest in seen:
            raise ValueError("После уменьшения найдены одинаковые изображения. Удалите дубликаты.")
        seen.add(digest)
        row["sha256"] = digest
        images.append(np.array(image))
        targets.append(names.index(row["label"]))
        if progress:
            progress.touch()
    splits = split_rows(rows, 0)
    x = torch.from_numpy(np.stack(images)).permute(0, 3, 1, 2).float() / 127.5 - 1
    return x, torch.tensor(targets), names, splits


def network(config, classes, legacy=False):
    if config["task"]:
        return spatial.network(config, classes, legacy)
    layers = []
    channels = 3
    for width in config["widths"]:
        layers.extend([nn.Conv2d(channels, width, 3, padding=1), nn.BatchNorm2d(width),
                       getattr(nn, config["activation"])(), nn.MaxPool2d(2)])
        channels = width
    return nn.Sequential(*layers, nn.AdaptiveAvgPool2d(1), nn.Flatten(), nn.Linear(channels, classes))


def check_dimensions(model, x, y, config, classes):
    task = config["task"]
    size = config.get("size", spatial.SIZE) if task else 32
    grid = size // 2
    target = [(), (5, grid, grid), (size, size)][task]
    output = [(classes,), (classes + 5, grid, grid), (classes + 1, size, size)][task]
    if tuple(x.shape) != (len(y), 3, size, size) or tuple(y.shape[1:]) != target:
        raise ValueError("Размеры входных данных и разметки не совпадают с конфигурацией.")
    with torch.no_grad():
        model.eval()
        if tuple(model(x[:1]).shape) != (1, *output):
            raise ValueError("Размер выхода модели не соответствует типу задачи и числу классов.")
    return {"input": list(x.shape[1:]), "output": list(output)}


def save_snapshot(folder, status, rows, splits):
    path = folder / "snapshot.json"
    snapshot = dict(images=rows, split=splits, seed=SEED, user=folder.parent.parent.name,
                    project=folder.parent.name, experiment=folder.name,
                    **{k: status[k] for k in ("config", "classes", "dataset", "training", "metricVersion",
                                              "dimensions", "trainerSha256", "torchVersion", "environment")})
    for key in ("appRevision", "parallelLimit", "createdAt"):
        if key in status:
            snapshot[key] = status[key]
    if path.exists():
        previous = read(path)
        # Older snapshots only recorded images, split and seed. Never overwrite the original.
        if set(previous) == {"images", "split", "seed"}:
            snapshot = {k: snapshot[k] for k in previous}
        if previous != snapshot:
            raise ValueError("Снимок эксперимента изменился. Создайте новый запуск.")
    else:
        write(path, snapshot)


def train(folder, status, progress=None):
    config = status["config"] = validate(status["config"])
    torch.use_deterministic_algorithms(True)
    torch.manual_seed(SEED)
    task = config["task"]
    generator = spatial.generate_scene if task else generate
    rows = generator(folder) if config["source"] == "demo" else read(folder / "rows.json")
    for row in rows:
        if "original_sha256" in row:
            path = folder / f"{row['index']}.img"
            if hashlib.sha256(path.read_bytes()).hexdigest() != row["original_sha256"]:
                raise ValueError("Файл снимка изменился после проверки данных.")
    if task:
        x, y, labels, splits = spatial.dataset(folder, rows, task, config.get("size", spatial.SIZE), progress)
    else:
        x, y, labels, splits = dataset(folder, rows, progress)
    status.update(classes=labels, sizes={k: len(v) for k, v in splits.items()})
    status["metricVersion"] = ["accuracy-v1", "ap50-101-v1", "miou-dice-v1"][task]
    status["torchVersion"] = str(torch.__version__)
    status["dataset"] = dataset_report(rows, splits, task)
    if (folder / "cancel").exists():
        return
    model = network(config, len(labels))
    status["dimensions"] = check_dimensions(model, x, y, config, len(labels))
    status["environment"] = {"python": sys.version.split()[0], "numpy": np.__version__, "pillow": PIL.__version__,
                             "device": "cpu", "threads": torch.get_num_threads()}
    optimizer = torch.optim.Adam(model.parameters(), lr=0.003)
    status["training"] = {"optimizer": "Adam", "lr": optimizer.defaults["lr"], "batchSize": 16, "seed": SEED}
    status["trainerSha256"] = hashlib.sha256(b"".join(
        Path(__file__).with_name(name).read_bytes() for name in ("worker.py", "jobs.py", "spatial.py", "dispatch.py")
    )).hexdigest()
    save_snapshot(folder, status, rows, splits)
    loss_fn = (lambda pred, truth: spatial.loss(pred, truth, task)) if task else nn.CrossEntropyLoss()
    best = (-1, float("-inf"))
    shuffle = torch.Generator().manual_seed(SEED)
    train_ids = torch.tensor(splits["train"])

    @torch.no_grad()
    def evaluate(indices, examples=False):
        model.eval()
        logits = torch.cat([model(x[batch]) for batch in torch.tensor(indices).split(32)])
        if examples:
            save_examples(folder, indices, rows, task, labels, logits, y)
            status["examples"] = True
        if task:
            score = spatial.score(logits, y[indices], task, [rows[i] for i in indices], labels)
            return loss_fn(logits, y[indices]).item(), *score
        return loss_fn(logits, y[indices]).item(), (logits.argmax(1) == y[indices]).float().mean().item(), None

    if not dispatch.publish_progress(folder, status, start=True):
        return
    for epoch in range(1, config["epochs"] + 1):
        model.train()
        total_loss = 0.0
        for ids in train_ids[torch.randperm(len(train_ids), generator=shuffle)].split(status["training"]["batchSize"]):
            if (folder / "cancel").exists():
                return
            optimizer.zero_grad()
            loss = loss_fn(model(x[ids]), y[ids])
            batch_loss = loss.detach().item()
            if not math.isfinite(batch_loss):
                raise ValueError("Ошибка обучения не является конечным числом.")
            total_loss += batch_loss * len(ids)
            loss.backward()
            optimizer.step()
            if progress:
                progress.touch()
        loss, accuracy, secondary = evaluate(splits["validation"])
        if not math.isfinite(loss):
            raise ValueError("Ошибка валидации не является конечным числом.")
        status["metrics"].append({"epoch": epoch, "loss": loss, "trainLoss": total_loss / len(train_ids),
                                  "accuracy": accuracy, "secondary": secondary})
        if (accuracy, -loss) > best:
            best = (accuracy, -loss)
            status["best"] = epoch
            torch.save({"weights": model.state_dict(), "classes": labels, "config": config,
                        "epoch": epoch, "seed": SEED, "architecture": 2,
                        "datasetVersion": status["dataset"]["version"], "metricVersion": status["metricVersion"],
                        "dimensions": status["dimensions"], "training": status["training"]}, folder / "model.pt.tmp")
            (folder / "model.pt.tmp").replace(folder / "model.pt")
        if progress:
            progress.touch()
        if not dispatch.publish_progress(folder, status):
            return
    if "best" not in status:
        raise ValueError("Не удалось выбрать лучшую эпоху.")
    with (folder / "model.pt").open("rb") as stream:
        status["artifact"] = artifact_info(stream)
        model.load_state_dict(torch.load(stream, weights_only=True)["weights"])
    status["testLoss"], status["testAccuracy"], status["secondary"] = evaluate(splits["test"], examples=True)
    return "done"


def png(image):
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def mask_png(ids, colors):
    palette = np.array([[0, 0, 0, 0], *[list(bytes.fromhex(c[1:])) + [255] for c in colors]], dtype=np.uint8)
    return png(Image.fromarray(palette[ids.numpy()]))


def save_examples(folder, indices, rows, task, labels, logits, truth):
    from PIL import ImageColor
    colors = ["#%02x%02x%02x" % ImageColor.getrgb("hsl(%d, 85%%, 54%%)" % ((i*137+86) % 360))
              for i in range(1, len(labels)+1)]
    samples = []
    for pos, index in enumerate(indices[:3]):
        row, output = rows[index], logits[pos]
        image = spatial.image_rgb(folder / f"{row['index']}.img")
        image.thumbnail((480, 360))
        item = {"image": png(image), "number": index + 1}
        if task == 0:
            confidence, k = output.softmax(0).max(0)
            item.update(expected=row["label"], predicted=labels[int(k)], confidence=float(confidence))
        elif task == 1:
            item.update(targets=row["objects"], boxes=spatial.boxes(output, labels))
        else:
            item.update(targetMask=mask_png(truth[index], colors), mask=mask_png(output.argmax(0), colors))
        samples.append(item)
    write(folder / "examples.json", {"samples": samples, "colors": colors, "labels": labels})


@torch.inference_mode()
def predict(folder, path):
    status = read(folder / "status.json") if (folder / "status.json").exists() else {}
    with open_model(folder, status) as stream:
        state = torch.load(stream, map_location="cpu", weights_only=True)
    config, labels = state["config"], state["classes"]
    validate(config)
    if state.get("architecture", 2) != 2:
        raise ValueError("Неподдерживаемая версия архитектуры.")
    model = network(config, len(labels), legacy="architecture" not in state)
    model.load_state_dict(state["weights"])
    model.eval()
    image = spatial.image_rgb(path)
    task = config["task"]
    size = config.get("size", spatial.SIZE)
    sample = image.resize((size, size)) if task else ImageOps.pad(image, (32, 32), color="white")
    x = torch.from_numpy(np.array(sample)).permute(2, 0, 1).float()/127.5 - 1
    output = model(x.unsqueeze(0))[0]
    image.thumbnail((720, 540))
    result = {"preview": png(image), "items": []}
    if task == 0:
        probs = output.softmax(0)
        result["items"] = [{"label": labels[i], "score": float(probs[i])} for i in probs.argsort(descending=True)]
    elif task == 1:
        result["items"] = spatial.boxes(output, labels)
    else:
        probs, ids = output.softmax(0).max(0)
        mask = Image.new("RGBA", (size, size))
        for i, label in enumerate(labels, 1):
            selected = ids == i
            if selected.any():
                color = "hsl(%d, 85%%, 54%%)" % ((i*137+86) % 360)
                mask.paste(color, (0, 0, *mask.size), Image.fromarray(selected.numpy()))
                result["items"].append({"label": label, "score": float(probs[selected].mean()),
                                        "color": color, "area": float(selected.float().mean())})
        result["mask"] = png(mask)
    return result


def predictions():
    while True:
        for path in ROOT.glob("*/*/*/query-*/input.img"):
            answer = path.parent / "output.json"
            if answer.exists():
                continue
            try:
                lease = dispatch.try_lock(path.parent)
                if lease is None:
                    continue
                with lease:
                    if answer.exists():
                        continue
                    try:
                        result = predict(path.parent.parent, path)
                    except Exception as exc:
                        run_id = path.parent.parent.name
                        event("trainer", "prediction_error", path.parent.name, "ERROR",
                              error_type=type(exc).__name__, job_id=run_id, experiment_id=run_id)
                        result = {"error": "Проверьте формат изображения и целостность весов модели."}
                    write(answer, result)
            except FileNotFoundError:
                pass  # The HTTP request timed out and removed its temporary directory.
        time.sleep(0.2)


def heartbeat():
    previous = None
    next_log = time.monotonic() + 2
    while True:
        write(ROOT / "heartbeat", time.time())
        write(Path("/tmp/heartbeat"), time.time())
        log = time.monotonic() >= next_log
        previous = monitor.publish(ROOT, previous, log)
        if log:
            next_log = time.monotonic() + 60
        time.sleep(2)


def main():
    logging.basicConfig(level=logging.INFO)
    dispatch.limits()
    timeout = dispatch.stall_seconds()
    command = [sys.executable, "-u", __file__, "--attempt"]
    Thread(target=predictions, daemon=True).start()
    Thread(target=heartbeat, daemon=True).start()
    while True:
        if not dispatch.supervise(ROOT, command, timeout):
            time.sleep(1)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--attempt"]:
        folder = Path(sys.argv[2])
        lease = os.fdopen(int(sys.argv[3]), "a")
        progress = Path(sys.argv[4])
        progress.touch()
        status = read(folder / "status.json")
        if status["state"] == "preparing" and not (folder / "cancel").exists():
            dispatch.execute(folder.parents[2], lambda path, data: train(path, data, progress), folder, status, lease)
        else:
            lease.close()
    else:
        main()
