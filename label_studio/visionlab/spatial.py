"""Dense box detection and semantic segmentation with encoder-to-decoder skips."""
import hashlib
import random

import numpy as np
import torch
from PIL import Image, ImageDraw, ImageOps
from torch import nn
from torch.nn import functional as F

from jobs import split_rows, SEED, spatial_counts, write

SIZE = 48


def image_rgb(path):
    with Image.open(path, formats=["PNG", "JPEG", "WEBP"]) as im:
        if im.width * im.height > 16000000:
            raise ValueError("Разрешение изображения превышает 16 Мп.")
        return ImageOps.exif_transpose(im).convert("RGB")


def generate_scene(folder):
    rng = random.Random(SEED)
    rows = []
    for i in range(120):
        im = Image.new("RGB", (96, 96), "#f2f5fb")
        draw = ImageDraw.Draw(im)
        objects = []
        for j in range(2):
            size = rng.randint(22, 40)
            x, y = 48*j + rng.randint(2, 46-size), rng.randint(2, 94-size)
            if i % 2:
                x, y = y, x
            circle = (j + i//2) % 2
            color = tuple(rng.randint(10, 160) for _ in range(3))
            (draw.ellipse if circle else draw.rectangle)((x, y, x+size-1, y+size-1), fill=color)
            objects.append({"label": "Круг" if circle else "Квадрат",
                            "box": [x/96, y/96, (x+size)/96, (y+size)/96], "circle": bool(circle)})
        im.save(folder / f"{i}.img", format="PNG")
        rows.append({"index": i, "objects": objects})
    return rows


def targets(row, labels, task, size=SIZE):
    grid_size = size // 2
    mask = Image.new("L", (size, size))
    draw = ImageDraw.Draw(mask)
    grid = torch.zeros(5, grid_size, grid_size)
    yy, xx = torch.meshgrid(*[(torch.arange(grid_size)+0.5)/grid_size]*2, indexing="ij")
    for obj in row["objects"]:
        k = labels.index(obj["label"]) + 1
        if task == 2:
            if "points" in obj:
                draw.polygon([(x*size, y*size) for x, y in obj["points"]], fill=k)
            else:
                x, y, r, b = [round(n*size) for n in obj["box"]]
                (draw.ellipse if obj["circle"] else draw.rectangle)((x, y, r-1, b-1), fill=k)
        else:
            x, y, r, b = obj["box"]
            offsets = torch.stack([xx-x, yy-y, r-xx, b-yy])
            inside = (offsets > 0).all(0)
            center = inside & ((xx-(x+r)/2).abs() <= (r-x)*0.28) & ((yy-(y+b)/2).abs() <= (b-y)*0.28)
            if not inside.any():
                raise ValueError(f"Слишком маленькая рамка для сетки {grid_size} × {grid_size}.")
            cells = center if center.any() else inside
            grid[0, cells] = k
            grid[1:, cells] = offsets[:, cells]
    return grid if task == 1 else torch.tensor(np.array(mask), dtype=torch.long)


def dataset(folder, rows, task, size=SIZE, progress=None):
    names = spatial_counts(rows)
    images, outputs, seen = [], [], set()
    for row in rows:
        im = image_rgb(folder / f"{row['index']}.img").resize((size, size))
        digest = hashlib.sha256(im.tobytes()).hexdigest()
        if digest in seen:
            raise ValueError("Найдены одинаковые изображения.")
        seen.add(digest)
        row["sha256"] = digest
        images.append(np.array(im))
        outputs.append(targets(row, names, task, size))
        if progress:
            progress.touch()
    split = split_rows(rows, task)
    write(folder / "snapshot.json", {"images": rows, "split": split, "seed": SEED})
    x = torch.from_numpy(np.stack(images)).permute(0, 3, 1, 2).float()/127.5 - 1
    return x, torch.stack(outputs), names, split


class Segmenter(nn.Module):
    """Spatial detail from each encoder level is reused at the matching decoder level."""
    def __init__(self, config, classes):
        super().__init__()
        widths = config["widths"]
        activation = getattr(nn, config["activation"])

        def block(cin, cout):
            return nn.Sequential(nn.Conv2d(cin, cout, 3, padding=1, bias=False),
                                 nn.BatchNorm2d(cout), activation(),
                                 nn.Conv2d(cout, cout, 3, padding=1, bias=False),
                                 nn.BatchNorm2d(cout), activation())

        self.encoder = nn.ModuleList(block(a, b) for a, b in zip([3] + widths, widths))
        self.decoder = nn.ModuleList(block(widths[i+1] + widths[i], widths[i])
                                     for i in reversed(range(len(widths)-1)))
        self.head = nn.Conv2d(widths[0], classes + 1, 1)

    def forward(self, x):
        skips = []
        for i, stage in enumerate(self.encoder):
            if i:
                skips.append(x)
                x = F.max_pool2d(x, 2)
            x = stage(x)
        for stage, skip in zip(self.decoder, reversed(skips)):
            x = F.interpolate(x, size=skip.shape[-2:], mode="bilinear", align_corners=False)
            x = stage(torch.cat((x, skip), dim=1))
        return self.head(x)


def network(config, classes, legacy=False):
    if config["task"] == 2 and not legacy:
        return Segmenter(config, classes)
    layers, channels = [], 3
    for i, width in enumerate(config["widths"]):
        for dilation in (1, min(2**i, 4)):
            layers.extend([nn.Conv2d(channels, width, 3, dilation=dilation, padding=dilation, bias=False),
                           nn.BatchNorm2d(width), getattr(nn, config["activation"])()])
            channels = width
        if not i:
            layers.append(nn.MaxPool2d(2))
    layers.append(nn.Conv2d(channels, classes + (5 if config["task"] == 1 else 1), 1))
    if config["task"] == 2:
        layers.append(nn.Upsample(size=(SIZE, SIZE), mode="bilinear", align_corners=False))
    return nn.Sequential(*layers)


def loss(logits, truth, task):
    if task == 2:
        return F.cross_entropy(logits, truth, weight=logits.new_tensor([0.3]+[1.]*(logits.size(1)-1)))
    classes, distances = logits[:, :-4], logits[:, -4:].sigmoid()
    ids = truth[:, 0].long()
    cls = F.cross_entropy(classes, ids, weight=logits.new_tensor([0.09]+[1.]*(classes.size(1)-1)))
    fg = (ids > 0).unsqueeze(1).expand_as(distances)
    reg = F.smooth_l1_loss(distances[fg], truth[:, 1:][fg], beta=0.05)
    return cls + 6*reg


def iou(a, b):
    area = lambda z: (z[2]-z[0])*(z[3]-z[1])
    inter = max(0, min(a[2], b[2])-max(a[0], b[0])) * max(0, min(a[3], b[3])-max(a[1], b[1]))
    return inter / max(1e-9, area(a)+area(b)-inter)


def boxes(output, labels, threshold=0.4):
    grid_size = output.size(-1)
    scores, ids = output[:-4].softmax(0).max(0)
    distances = output[-4:].sigmoid()
    found = []
    for index in scores.flatten().argsort(descending=True).tolist():
        y, x = divmod(index, grid_size)
        k = int(ids[y, x])
        if not k or scores[y, x] < threshold:
            continue
        l, t, r, b = distances[:, y, x].tolist()
        u, v = (x+0.5)/grid_size, (y+0.5)/grid_size
        box = [max(0, u-l), max(0, v-t), min(1, u+r), min(1, v+b)]
        if all(prev["label"] != labels[k-1] or iou(box, prev["box"]) < 0.35 for prev in found):
            found.append({"box": box, "label": labels[k-1], "score": float(scores[y, x])})
        if len(found) == 100:
            break
    return found


def detection_metrics(predictions, rows, labels):
    # AP50 with 101 interpolated recall points. Recall is micro-averaged at score >= 0.4.
    aps, hits, total = [], 0, 0
    for name in labels:
        targets = [[o["box"] for o in row["objects"] if o["label"] == name] for row in rows]
        count = sum(map(len, targets))
        if not count:
            continue
        total += count
        ranked = [(obj, i) for i, items in enumerate(predictions) for obj in items if obj["label"] == name]
        ranked.sort(key=lambda pair: pair[0]["score"], reverse=True)
        tp = 0
        precision = [0.] * 101
        for rank, (obj, i) in enumerate(ranked, 1):
            overlap, j = max(((iou(obj["box"], box), j) for j, box in enumerate(targets[i])), default=(0, 0))
            if overlap >= 0.5:
                targets[i].pop(j)
                tp += 1
                hits += int(obj["score"] >= 0.4)
                point = 100 * tp // count
                precision[point] = max(precision[point], tp / rank)
        for j in range(99, -1, -1):
            precision[j] = max(precision[j], precision[j+1])
        aps.append(sum(precision) / 101)
    return sum(aps) / max(1, len(aps)), hits / max(1, total)


def score(logits, truth, task, rows, labels):
    if task == 1:
        return detection_metrics([boxes(output, labels, threshold=0) for output in logits], rows, labels)
    pred = logits.argmax(1)
    values = []
    for k in range(1, len(labels)+1):
        a, b = pred == k, truth == k
        union = int((a | b).sum())
        if union:
            intersection = int((a & b).sum())
            values.append((intersection / union, 2 * intersection / (union + intersection)))
    return tuple(sum(v[i] for v in values) / max(1, len(values)) for i in (0, 1))
