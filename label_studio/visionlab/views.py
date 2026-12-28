import hashlib
import json
import tempfile
import time
from pathlib import Path
from uuid import uuid4

from core.middleware import enforce_csrf_checks

try:
    from core.version_ import info as build_info
except ImportError:
    build_info = {}
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import DatabaseError, connection, transaction
from django.http import FileResponse, JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods
from projects.models import Project
from tasks.models import Task

from . import dispatch
from .api import collection_response
from .jobs import ROOT, open_model, read, transition, validate, write
from .quality import Check, MAX_FILE, MAX_TOTAL
from .models import Answer, Course
from .policy import courses, limits, role


@never_cache
@require_http_methods(["GET"])
def readiness(request):
    """The classroom remains usable when only the optional trainer is down."""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
        with tempfile.TemporaryFile(dir=ROOT) as probe:
            probe.write(b"ok")
            probe.seek(0)
            if probe.read() != b"ok":
                raise OSError
    except (DatabaseError, OSError) as exc:
        from .jobs import event
        event("api", "readiness_failed", request.visionlab_id, "ERROR", error_type=type(exc).__name__)
        return JsonResponse({"ready": False}, status=503)
    trainer = dispatch.online(ROOT)
    return JsonResponse({"ready": True, "trainer": trainer},
                        status=503 if request.GET.get("trainer") == "1" and not trainer else 200)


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
    runs = []
    for path in sorted(base.glob("*/status.json"), reverse=True):
        status = dispatch.read_status(path)
        if status and status["state"] != "invalid" and status.get("id") == path.parent.name:
            runs.append(status)
    return runs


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
            try:
                stream = (base / run["id"] / "examples.json").open("rb")
            except FileNotFoundError:
                return error("Файл примеров отсутствует.", 404)
            return FileResponse(stream, content_type="application/json")
        download = request.GET.get("download")
        if download:
            run = next((r for r in runs if r["id"] == download and r["state"] == "done"), None)
            if not run:
                return error("Модель недоступна.", 404)
            try:
                stream = open_model(base / run["id"], run)
            except FileNotFoundError:
                return error("Файл весов отсутствует.", 404)
            except ValueError as exc:
                return error(str(exc), 409)
            return FileResponse(stream, as_attachment=True,
                                filename=f"visionlab-{download}.pt")
        if any(run["state"] in dispatch.ACTIVE for run in runs):
            online = dispatch.online(ROOT)
            for run in runs:
                if run["state"] in dispatch.ACTIVE:
                    run["offline"] = not online
        return collection_response({"runs": runs}, request.GET, "runs")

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
            project = get_object_or_404(projects.select_for_update(), pk=project.pk)
            if course:
                course = get_object_or_404(courses(request.user, role(request.user)), project=project)
                if course.archived:
                    return error("Проект в архиве.", 409)
            runs = history(base)
            active = next((r for r in runs if r["state"] in dispatch.ACTIVE), None)
            if isinstance(data, dict) and "cancel" in data:
                if not active or data["cancel"] != active["id"]:
                    return error("Эксперимент уже завершён.", 409)
                if not dispatch.cancel(ROOT, base / active["id"], user_id=request.user.pk):
                    return error("Эксперимент уже завершён.", 409)
                return JsonResponse({"runs": history(base)})
            data = validate(data)
            key = request.headers.get("Idempotency-Key", "")
            if len(key) > 128:
                return error("Слишком длинный ключ запуска.")
            digest = hashlib.sha256(key.encode()).hexdigest() if key else None
            if digest:
                previous = next((r for r in runs if r.get("requestHash") == digest), None)
                if previous:
                    if validate(previous["config"]) != data:
                        return error("Ключ запуска уже использован для другой конфигурации.", 409)
                    return JsonResponse({"runs": runs})
                archived = ROOT / "archive" / str(owner.pk) / str(project.pk)
                if any(r.get("requestHash") == digest for r in history(archived)):
                    return error("Этот запуск уже перенесён в архив.", 409)
            if course:
                limits(course, data)
            if active:
                return error("Дождитесь завершения текущего эксперимента.", 409)
            if len(runs) >= 30:
                return error("Достигнут лимит в 30 экспериментов на проект.", 409)
            if not dispatch.online(ROOT):
                return error("Сервис обучения занят или ещё запускается. Попробуйте позже.", 503)
            base.mkdir(parents=True, exist_ok=True)
            run_id = f"{time.time_ns()}-{uuid4().hex[:8]}"
            status = {"id": run_id, "started": int(time.time()), "config": data, "metrics": []}
            status["requestId"] = request.visionlab_id
            revision = build_info.get("commit")
            if revision and revision != "N/A":
                status["appRevision"] = revision
            if course and course.parallel_limit is not None:
                status["parallelLimit"] = course.parallel_limit
            status["maxAttempts"] = dispatch.limits()["attempts"]
            if digest:
                status["requestHash"] = digest
            transition(status, "queued", actor="user", user_id=request.user.pk)
            with tempfile.TemporaryDirectory(dir=ROOT) as temp:
                folder = Path(temp)
                if data["source"] == "project":
                    snapshot(project, folder, data["task"], request.user if course else None, data.get("size", 48))
                    if (folder / "quality.json").exists():
                        status["warnings"] = read(folder / "quality.json")["warnings"]
                write(folder / "status.json", status)
                folder.rename(base / run_id)
            response = JsonResponse({"runs": [status, *runs]}, status=202)
            response["X-VisionLab-Run"] = run_id
            return response
    except ValueError as exc:
        return error(str(exc))
    except OSError:
        return error("Не удалось прочитать изображения или сохранить данные эксперимента.", 503)
