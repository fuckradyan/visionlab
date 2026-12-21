import hashlib
import json
import tempfile
import time
from pathlib import Path
from uuid import uuid4

from core.middleware import enforce_csrf_checks
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import FileResponse, JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods
from projects.models import Project
from tasks.models import Task

from .jobs import ROOT, read, transition, validate, write
from .quality import Check, MAX_FILE, MAX_TOTAL
from .models import Answer, Course
from .policy import courses, limits, role


def snapshot(project, folder, kind, learner=None, size=48):
    """A missing folder requests a read-only preflight. Training checks the actual copied bytes again."""
    query = Task.objects.filter(project=project)
    course = project.classroom if learner is not None else None
    if course:
        query = query.exclude(vision_image__excluded=True)
        answers = dict(Answer.objects.filter(task__project=project, student=learner).values_list("task_id", "result"))
    else:
        query = query.filter(is_labeled=True).prefetch_related("annotations")
    tasks = list(query.select_related("file_upload", "vision_image").order_by("id")[:501])
    check = Check(kind, size, course.labels if course else [], course.small_sample if course else 30,
                  course.imbalance if course else 3)
    remaining = MAX_TOTAL
    for i, task in enumerate(tasks):
        if i >= 500:
            check.errors.append("Допускается до 500 изображений.")
            break
        upload = task.file_upload
        meta = getattr(task, "vision_image", None)
        name = meta.name if meta else f"задание {task.pk}"
        try:
            if not upload or upload.project_id != project.pk or not upload.file:
                raise ValueError("Исходный файл недоступен.")
            with upload.file.open("rb") as source:
                raw = source.read(MAX_FILE + 1)
            remaining -= len(raw)
            if remaining < 0:
                check.errors.append("Общий размер набора превышает 64 МБ.")
                break
            if course:
                results = [answers[task.pk]] if task.pk in answers else []
            else:
                results = [a.result for a in task.annotations.all() if not a.was_cancelled]
            check.add(raw, task.pk, i, results, meta.digest if meta else "")
            if folder is not None:
                (folder / f"{i}.img").write_bytes(raw)
        except (ValueError, OSError, TypeError, AttributeError, KeyError) as exc:
            reason = str(exc) if isinstance(exc, ValueError) else "Проверьте файл и формат разметки."
            check.errors.append(f"№ {i+1} · {name} — {reason}")
    report = check.report(len(tasks))
    if folder is not None:
        if report["errors"]:
            raise ValueError(report["errors"][0])
        write(folder / "rows.json", check.rows)
        write(folder / "quality.json", report)
    return report


def history(base):
    return [read(path) for path in sorted(base.glob("*/status.json"), reverse=True)]


def error(message, code=400):
    return JsonResponse({"error": message}, status=code)


@enforce_csrf_checks
@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def experiments(request, project_id):
    projects = Project.objects.for_user(request.user)
    project = get_object_or_404(projects, pk=project_id)
    if not project.has_permission(request.user):
        raise PermissionDenied
    level = role(request.user)
    course = Course.objects.filter(project=project).first()
    owner = request.user
    if course:
        course = get_object_or_404(courses(request.user, level), project=project)
    elif level != "admin":
        raise PermissionDenied
    if "learner" in request.GET:
        if not course or level == "student" or request.method != "GET":
            raise PermissionDenied
        from .school import assigned
        owner = get_object_or_404(assigned(course), pk=request.GET["learner"])
    base = ROOT / str(owner.pk) / str(project.pk)
    if request.method == "GET":
        runs = history(base)
        if "examples" in request.GET:
            run = next((r for r in runs if r["id"] == request.GET["examples"]
                        and r["state"] == "done" and r.get("examples")), None)
            if not run:
                return error("Примеры недоступны.", 404)
            return FileResponse((base / run["id"] / "examples.json").open("rb"), content_type="application/json")
        download = request.GET.get("download")
        if download:
            run = next((r for r in runs if r["id"] == download and r["state"] == "done"), None)
            if not run:
                return error("Модель недоступна.", 404)
            return FileResponse((base / run["id"] / "model.pt").open("rb"), as_attachment=True,
                                filename=f"visionlab-{download}.pt")
        if any(run["state"] in ("queued", "running") for run in runs):
            try:
                online = time.time() - read(ROOT / "heartbeat") <= 30
            except (OSError, ValueError, TypeError):
                online = False
            for run in runs:
                if run["state"] in ("queued", "running"):
                    run["offline"] = not online
        return JsonResponse({"runs": runs})

    if "predict" in request.GET:
        run_id = request.GET["predict"]
        if not any(r["id"] == run_id and r["state"] == "done" for r in history(base)):
            return error("Модель недоступна.", 404)
        image = request.FILES.get("image")
        if not image or not 0 < image.size <= 8 * 1024 * 1024:
            return error("Выберите изображение объёмом до 8 МБ.")
        with tempfile.TemporaryDirectory(dir=base / run_id, prefix="query-") as directory:
            folder = Path(directory)
            with (folder / "partial").open("wb") as stream:
                for chunk in image.chunks():
                    stream.write(chunk)
            (folder / "partial").rename(folder / "input.img")
            output = folder / "output.json"
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                if output.exists():
                    result = read(output)
                    return JsonResponse(result, status=400 if "error" in result else 200)
                time.sleep(0.1)
            return error("Не получен ответ от сервиса обучения. Повторите проверку.", 503)

    if len(request.body) > 4096:
        return error("Слишком большой запрос.")
    try:
        data = json.loads(request.body)
        with transaction.atomic():
            projects.select_for_update().get(pk=project.pk)
            runs = history(base)
            active = next((r for r in runs if r["state"] in ("queued", "running")), None)
            if isinstance(data, dict) and "cancel" in data:
                if not active or data["cancel"] != active["id"]:
                    return error("Эксперимент уже завершён.", 409)
                (base / active["id"] / "cancel").touch()
                return JsonResponse({"runs": history(base)})
            validate(data)
            key = request.headers.get("Idempotency-Key", "")
            if len(key) > 128:
                return error("Слишком длинный ключ запуска.")
            digest = hashlib.sha256(key.encode()).hexdigest() if key else None
            if digest:
                previous = next((r for r in runs if r.get("requestHash") == digest), None)
                if previous:
                    if previous["config"] != data:
                        return error("Ключ запуска уже использован для другой конфигурации.", 409)
                    return JsonResponse({"runs": runs})
                archived = ROOT / "archive" / str(owner.pk) / str(project.pk)
                if any(r.get("requestHash") == digest for r in history(archived)):
                    return error("Этот запуск уже перенесён в архив.", 409)
            if course:
                course = get_object_or_404(courses(request.user, role(request.user)), project=project)
                if course.archived:
                    return error("Проект в архиве.", 409)
                limits(course, data)
            if active:
                return error("Дождитесь завершения текущего эксперимента.", 409)
            if len(runs) >= 30:
                return error("Достигнут лимит в 30 экспериментов на проект.", 409)
            if not (ROOT / "heartbeat").exists() or time.time() - read(ROOT / "heartbeat") > 30:
                return error("Сервис обучения занят или ещё запускается. Попробуйте позже.", 503)
            base.mkdir(parents=True, exist_ok=True)
            run_id = f"{time.time_ns()}-{uuid4().hex[:8]}"
            status = {"id": run_id, "started": int(time.time()), "config": data, "state": "queued", "metrics": []}
            if digest:
                status["requestHash"] = digest
            transition(status, "queued")
            with tempfile.TemporaryDirectory(dir=ROOT) as temp:
                folder = Path(temp)
                if data["source"] == "project":
                    snapshot(project, folder, data["task"], request.user if course else None, data.get("size", 48))
                    if (folder / "quality.json").exists():
                        status["warnings"] = read(folder / "quality.json")["warnings"]
                write(folder / "status.json", status)
                folder.rename(base / run_id)
            return JsonResponse({"runs": [status, *runs]}, status=202)
    except ValueError as exc:
        return error(str(exc))
    except OSError:
        return error("Не удалось прочитать изображения или сохранить данные эксперимента.", 503)
