import base64
import io
import hashlib
import spatial
import random
import time
import traceback
from threading import Thread

import numpy as np
import torch
from PIL import Image, ImageDraw, ImageOps
from torch import nn

from jobs import split_rows, ROOT, SEED, check_counts, dataset_report, read, transition, validate, write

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


def dataset(folder, rows):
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
    splits = split_rows(rows, 0)
    write(folder / "snapshot.json", {"images": rows, "split": splits, "seed": SEED})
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


def train(folder, status):
    config = status["config"]
    validate(config)
    torch.manual_seed(SEED)
    task = config["task"]
    generator = spatial.generate_scene if task else generate
    rows = generator(folder) if config["source"] == "demo" else read(folder / "rows.json")
    x, y, labels, splits = spatial.dataset(folder, rows, task, config.get("size", spatial.SIZE)) if task else dataset(folder, rows)
    status.update(classes=labels, sizes={k: len(v) for k, v in splits.items()})
    status["metricVersion"] = ["accuracy-v1", "ap50-101-v1", "miou-dice-v1"][task]
    status["torchVersion"] = str(torch.__version__)
    status["dataset"] = dataset_report(rows, splits, task)
    write(folder / "status.json", status)
    model = network(config, len(labels))
    optimizer = torch.optim.Adam(model.parameters(), lr=0.003)
    loss_fn = (lambda pred, truth: spatial.loss(pred, truth, task)) if task else nn.CrossEntropyLoss()
    best = (-1, float("-inf"))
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

    for epoch in range(1, config["epochs"] + 1):
        model.train()
        for ids in train_ids[torch.randperm(len(train_ids))].split(16):
            if (folder / "cancel").exists():
                status["state"] = "cancelled"
                return
            optimizer.zero_grad()
            loss = loss_fn(model(x[ids]), y[ids])
            loss.backward()
            optimizer.step()
        loss, accuracy, secondary = evaluate(splits["validation"])
        status["metrics"].append({"epoch": epoch, "loss": loss, "accuracy": accuracy, "secondary": secondary})
        if (accuracy, -loss) > best:
            best = (accuracy, -loss)
            status["best"] = epoch
            torch.save({"weights": model.state_dict(), "classes": labels, "config": config,
                        "epoch": epoch, "seed": SEED, "architecture": 2}, folder / "model.pt")
        write(folder / "status.json", status)
    model.load_state_dict(torch.load(folder / "model.pt", weights_only=True)["weights"])
    status["testLoss"], status["testAccuracy"], status["secondary"] = evaluate(splits["test"], examples=True)
    status["state"] = "done"


def process(folder):
    path = folder / "status.json"
    status = read(path)
    restarting = status["state"] == "running"
    if restarting:
        transition(status, "interrupted")
    status["metrics"] = []
    status.pop("best", None)
    transition(status, "running")
    write(path, status)
    try:
        train(folder, status)
    except Exception as exc:
        traceback.print_exc()
        status.update(state="failed", error=str(exc) if isinstance(exc, ValueError)
                      else "Проверьте изображения и журнал сервиса trainer.")
    transition(status, status["state"])
    write(path, status)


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
    state = torch.load(folder / "model.pt", map_location="cpu", weights_only=True)
    config, labels = state["config"], state["classes"]
    validate(config)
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
                result = predict(path.parent.parent, path)
            except Exception:
                traceback.print_exc()
                result = {"error": "Проверьте формат изображения и доступность весов модели."}
            try:
                write(answer, result)
            except FileNotFoundError:
                pass  # The HTTP request timed out and removed its temporary directory.
        time.sleep(0.2)


def heartbeat():
    while True:
        write(ROOT / "heartbeat", time.time())
        time.sleep(2)


def main():
    # One consumer per volume. An interrupted training loop restarts from its fixed seed.
    Thread(target=predictions, daemon=True).start()
    Thread(target=heartbeat, daemon=True).start()
    while True:
        for path in sorted(ROOT.glob("*/*/*/status.json"), key=lambda p: p.parent.name):
            try:
                status = read(path)
            except FileNotFoundError:
                continue  # A teacher archived a completed run during the scan.
            if status["state"] in ("queued", "running"):
                process(path.parent)
                break
        else:
            time.sleep(1)


if __name__ == "__main__":
    main()
