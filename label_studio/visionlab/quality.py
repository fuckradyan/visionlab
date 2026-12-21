"""Validation shared between import, the learner report and snapshot creation."""
import hashlib
import io
from collections import Counter
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps

from .jobs import choice, regions, split_rows

MAX_FILE = 8 * 1024**2
MAX_TOTAL = 64 * 1024**2
FORMATS = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG"}


def decode(raw, name=None, mime=None):
    if not raw or len(raw) > MAX_FILE:
        raise ValueError("Файл пуст или превышает 8 МБ.")
    try:
        formats = ["JPEG", "PNG"] if name is not None else ["JPEG", "PNG", "WEBP"]
        with Image.open(io.BytesIO(raw), formats=formats) as im:
            if name is not None and (FORMATS.get(Path(name).suffix.lower()) != im.format
                                      or mime != Image.MIME[im.format]):
                raise ValueError("Расширение, MIME-тип и содержимое должны соответствовать PNG или JPEG.")
            if im.width * im.height > 16_000_000:
                raise ValueError("Разрешение больше 16 Мп.")
            im.verify()
        with Image.open(io.BytesIO(raw), formats=formats) as im:
            return ImageOps.exif_transpose(im).convert("RGB")
    except (OSError, SyntaxError, Image.DecompressionBombError, EOFError, OverflowError) as exc:
        raise ValueError("Файл повреждён или формат не поддерживается.") from exc


def fingerprints(raw, image):
    pixels = hashlib.sha256(str(image.size).encode())
    pixels.update(image.tobytes())
    return hashlib.sha256(raw).hexdigest(), pixels.hexdigest()


def validate_targets(objects, kind, size):
    if kind == 1:
        centers = [(i + 0.5) / (size // 2) for i in range(size // 2)]
        for obj in objects:
            x, y, r, b = obj["box"]
            if not any(x < c < r for c in centers) or not any(y < c < b for c in centers):
                raise ValueError("Рамка слишком мала для выбранного разрешения.")
    else:
        mask = Image.new("I", (size, size))
        draw = ImageDraw.Draw(mask)
        for i, obj in enumerate(objects, 1):
            draw.polygon([(x*size, y*size) for x, y in obj["points"]], fill=i)
        visible = {value for _, value in mask.getcolors(size*size)}
        if not set(range(1, len(objects)+1)) <= visible:
            raise ValueError("Маска пуста или полностью перекрыта другой областью.")


class Check:
    def __init__(self, kind, size, labels, small_sample, imbalance):
        self.kind, self.size = kind, size
        self.labels = labels
        self.small_sample, self.imbalance = small_sample, imbalance
        self.errors, self.rows, self.seen = [], [], {}
        self.counts = Counter(dict.fromkeys(labels, 0))

    def add(self, raw, task_id, index, results, original=""):
        image = decode(raw)
        digest = hashlib.sha256(raw).hexdigest()
        if original and original != digest:
            raise ValueError("Содержимое файла изменилось после импорта.")
        sample = image.resize((self.size, self.size)) if self.kind else ImageOps.pad(image, (32, 32), color="white")
        key = hashlib.sha256(sample.tobytes()).hexdigest()
        if key in self.seen:
            raise ValueError(f"После подготовки совпадает с изображением № {self.seen[key]}.")
        self.seen[key] = index + 1
        if not results:
            raise ValueError("Нет разметки.")
        row = dict(index=index, task=task_id, original_sha256=digest)
        if self.kind:
            objects = regions(results, self.kind)
            validate_targets(objects, self.kind, self.size)
            row["objects"] = objects
            names = {obj["label"] for obj in objects}
        else:
            row["label"] = choice(results)
            names = {row["label"]}
        if self.labels and not names.issubset(self.labels):
            raise ValueError("В разметке есть неизвестный класс.")
        self.counts.update(names)
        self.rows.append(row)

    def report(self, total):
        errors, warnings, sizes = list(self.errors), [], {}
        if not total:
            errors.append("В наборе нет изображений.")
        for label, count in self.counts.items():
            if count < 5:
                errors.append(f"«{label}» — {count} из 5 необходимых изображений.")
        if total < self.small_sample:
            warnings.append(f"В наборе меньше {self.small_sample} изображений. Метрики могут быть нестабильными.")
        if self.counts and max(self.counts.values()) > self.imbalance * min(self.counts.values()):
            warnings.append(f"Дисбаланс классов превышает {self.imbalance} к 1. Добавьте редкие классы.")
        if not errors:
            try:
                sizes = {k: len(v) for k, v in split_rows(self.rows, self.kind).items()}
            except ValueError as exc:
                errors.append(str(exc))
        return dict(total=total, valid=len(self.rows), errors=errors, warnings=warnings,
                    counts=dict(self.counts), sizes=sizes)
