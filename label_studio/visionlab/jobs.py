import hashlib
import json
import os
import random
import time
from collections import Counter
from pathlib import Path
from uuid import uuid4

ROOT = Path(os.environ.get("VISIONLAB_ROOT", "/vision-jobs"))
SEED = 254311
SCHEMA_VERSION = 1


def dataset_report(rows, splits, task):
    """Fingerprint model inputs, targets and split, independently of model parameters."""
    indices = [i for part in splits.values() for i in part]
    if (set(splits) != {"train", "validation", "test"} or not all(splits.values())
            or sorted(indices) != list(range(len(rows)))):
        raise ValueError("Разбиение должно покрывать весь набор без пересечений.")
    for key in ("task", "sha256", "original_sha256"):
        values = [row[key] for row in rows if key in row]
        if len(set(values)) != len(values):
            raise ValueError("В выборках обнаружены повторяющиеся изображения.")
    names = [{r["label"]} if not task else {o["label"] for o in r["objects"]} for r in rows]
    counts = {name: {part: sum(name in names[i] for i in ids) for part, ids in splits.items()}
              for name in sorted(set().union(*names))}
    inputs = [{k: row[k] for k in ("sha256", "objects" if task else "label")} for row in rows]
    payload = json.dumps([task, SEED, inputs, splits], sort_keys=True, separators=(",", ":"))
    return {"version": hashlib.sha256(payload.encode()).hexdigest(), "seed": SEED, "counts": counts}


def event(component, name, request_id, level="INFO", **fields):
    """Emit only operational fields. Never include request data or exception messages."""
    print(json.dumps(dict(timestamp=time.time(), level=level, component=component,
                          event=name, request_id=request_id, **fields), allow_nan=False), flush=True)


# Interrupted is recorded in history and resolved before releasing the queue lock.
TRANSITIONS = {
    None: ("queued",),
    "queued": ("preparing", "cancelled", "failed"),
    "preparing": ("running", "stopping", "interrupted", "failed"),
    "running": ("done", "stopping", "interrupted", "failed"),
    "interrupted": ("queued", "cancelled", "failed"),
    "stopping": ("cancelled",),
    "done": (),
    "failed": (),
    "cancelled": (),
}


DEFAULT_REASONS = {
    "queued": "submitted", "preparing": "claimed", "running": "prepared",
    "stopping": "cancel_requested", "cancelled": "cancelled", "done": "completed",
    "failed": "training_error", "interrupted": "worker_lost",
}


def transition(status, state, *, reason=None, actor="trainer", user_id=None):
    previous = status.get("state")
    if state not in TRANSITIONS.get(previous, ()):
        raise ValueError(f"Недопустимый переход состояния: {previous} → {state}")
    status["state"] = state
    now = time.time()
    entry = {"state": state, "at": int(now), "attempt": status.get("attempt", 0),
             "actor": actor, "reason": reason or DEFAULT_REASONS[state]}
    if user_id is not None:
        entry["actorId"] = user_id
    if previous is None:
        status["createdAt"] = status.get("started", int(now))
    if state == "running":
        status.setdefault("trainingStartedAt", int(now))
        status["attemptStartedAt"] = now
    if state in ("done", "cancelled", "failed", "interrupted"):
        start = status.pop("attemptStartedAt", None)
        if start is not None:
            elapsed = max(0, now - start)
            entry["durationSeconds"] = round(elapsed, 3)
            status["durationSeconds"] = round(status.get("durationSeconds", 0) + elapsed, 3)
        if state != "interrupted":
            status["finished"] = int(now)
    status.setdefault("events", []).append(entry)


def write(path, value):
    tmp = path.with_name(uuid4().hex + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False), encoding="utf8")
    tmp.replace(path)


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def artifact_info(stream):
    stream.seek(0)
    digest = hashlib.sha256()
    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
        digest.update(chunk)
    size = stream.tell()
    stream.seek(0)
    return {"size": size, "sha256": digest.hexdigest()}


def open_model(folder, status):
    stream = (folder / "model.pt").open("rb")
    try:
        # Legacy runs predate artifact metadata.
        if "artifact" in status and artifact_info(stream) != status["artifact"]:
            raise ValueError("Файл весов повреждён. Повторите обучение.")
        return stream
    except Exception:
        stream.close()
        raise


def validate(data):
    if not isinstance(data, dict) or set(data) - {"size", "schema_version"} != {"task", "widths", "epochs", "activation", "source"}:
        raise ValueError("Неверный формат параметров.")
    version = data.get("schema_version", SCHEMA_VERSION)
    if type(version) is not int or version != SCHEMA_VERSION:
        raise ValueError("Неподдерживаемая версия конфигурации модели.")
    widths = data["widths"]
    task = data["task"]
    if type(task) is not int or task not in (0, 1, 2):
        raise ValueError("Выберите тип задачи.")
    if "size" in data and (not task or type(data["size"]) is not int or data["size"] not in (48, 64, 96)):
        raise ValueError("Для детекции и сегментации выберите размер 48, 64 или 96.")
    if data["source"] not in ("demo", "project") or data["activation"] not in ("ReLU", "Tanh", "Sigmoid"):
        raise ValueError("Проверьте источник данных и функцию активации.")
    if not isinstance(widths, list) or not (2 if task == 2 else 1) <= len(widths) <= (5 if not task else 4) or any(
        type(n) is not int or n not in (16, 32, 64, 128) or (task == 2 and n == 128) for n in widths
    ):
        raise ValueError("Проверьте число слоёв и каналов.")
    if type(data["epochs"]) is not int or not 1 <= data["epochs"] <= 50:
        raise ValueError("Укажите от 1 до 50 эпох.")
    # Unversioned configurations from earlier releases use the same schema.
    return {**data, "schema_version": version}


def choice(results):
    labels = set()
    for result in results:
        for item in result or []:
            if isinstance(item, dict) and item.get("type") == "choices":
                options = (item.get("value") or {}).get("choices")
                if not isinstance(options, list) or len(options) != 1 or not isinstance(options[0], str):
                    raise ValueError("Выберите один класс для каждого изображения.")
                labels.add(options[0].strip())
    if len(labels) != 1 or not 1 <= len(next(iter(labels))) <= 120:
        raise ValueError("У каждого готового задания должна быть одна однозначная метка Choices.")
    return labels.pop()


def check_counts(rows):
    counts = Counter(row["label"] for row in rows)
    if not 2 <= len(counts) <= 20 or min(counts.values()) < 5:
        raise ValueError("Нужно от 2 до 20 классов и минимум 5 разных изображений каждого класса. Можно выбрать демонабор.")


def regions(results, task):
    kind = "rectanglelabels" if task == 1 else "polygonlabels"
    if len(results) != 1:
        raise ValueError("Для детекции и сегментации нужна одна аннотация на задание.")
    objects = []

    def coord(n):
        if type(n) not in (int, float) or not 0 <= n <= 100:
            raise ValueError("Координата вне изображения.")
        return n / 100

    for item in results[0] or []:
        if item.get("type") != kind:
            continue
        v = item.get("value") or {}
        labels = v.get(kind)
        if not isinstance(labels, list) or len(labels) != 1 or not isinstance(labels[0], str) or not 1 <= len(labels[0].strip()) <= 120:
            raise ValueError("Каждой области нужен один класс.")
        if item.get("image_rotation") or v.get("rotation"):
            raise ValueError("Поворот разметки пока не поддерживается.")
        obj = {"label": labels[0].strip()}
        if task == 1:
            x, y, w, h = [coord(v.get(k)) for k in ("x", "y", "width", "height")]
            if min(w, h) <= 0 or max(x+w, y+h) > 1.00001:
                raise ValueError("Проверьте границы рамки.")
            obj["box"] = [x, y, min(1, x+w), min(1, y+h)]
        else:
            points = v.get("points")
            if not isinstance(points, list) or not 3 <= len(points) <= 4096 or any(
                not isinstance(p, list) or len(p) != 2 for p in points
            ):
                raise ValueError("Проверьте точки полигона.")
            obj["points"] = [[coord(x), coord(y)] for x, y in points]
            poly = obj["points"]
            if abs(sum(x*b - y*a for (x, y), (a, b) in zip(poly, poly[1:] + poly[:1]))) < 1e-10:
                raise ValueError("У полигона нет площади. Проверьте вершины.")
        objects.append(obj)
    if not 1 <= len(objects) <= 100:
        raise ValueError(f"В каждом задании нужно от 1 до 100 областей {kind}.")
    return objects


def spatial_counts(rows):
    counts = Counter(name for row in rows for name in {o["label"] for o in row["objects"]})
    if not 1 <= len(counts) <= 20 or min(counts.values()) < 5:
        raise ValueError("Нужно от 1 до 20 классов и минимум 5 изображений с каждым классом.")
    return sorted(counts)


def split_rows(rows, task):
    """Use exactly the same deterministic split in the preflight and the trainer."""
    if task:
        names = spatial_counts(rows)
        indices = list(range(len(rows)))
        rng = random.Random(SEED)
        n = max(1, len(indices)//5)
        for _ in range(200):
            rng.shuffle(indices)
            split = {"train": indices[2*n:], "validation": indices[:n], "test": indices[n:2*n]}
            if all(len({o["label"] for i in ids for o in rows[i]["objects"]}) == len(names) for ids in split.values()):
                break
        else:
            raise ValueError("Не удалось представить все классы в трёх выборках. Добавьте примеры.")
        return split
    check_counts(rows)
    groups = {}
    for i, row in enumerate(rows):
        groups.setdefault(row["label"], []).append(i)
    rng = random.Random(SEED)
    splits = {"train": [], "validation": [], "test": []}
    for indices in groups.values():
        rng.shuffle(indices)
        n = max(1, len(indices) // 5)
        splits["validation"].extend(indices[:n])
        splits["test"].extend(indices[n:2*n])
        splits["train"].extend(indices[2*n:])
    return splits
