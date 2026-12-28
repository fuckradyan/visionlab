import json
from collections import Counter
from pathlib import Path
from xml.sax.saxutils import quoteattr

from core.middleware import enforce_csrf_checks
from data_import.models import FileUpload
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Count, F, Window
from django.db.models.functions import RowNumber
from django.http import FileResponse, JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods
from projects.models import Project
from tasks.models import Task
from users.models import User

from . import dispatch, monitor
from .api import collection_response
from .jobs import ROOT, choice, regions, validate
from .models import DatasetImage, Answer, Cohort, Course, SchoolEvent, Teacher
from .policy import courses, limits, role
from .views import error, history, snapshot
from .quality import decode, fingerprints, MAX_FILE, MAX_TOTAL


def people(org):
    return User.objects.filter(om_through__organization=org, om_through__deleted_at=None, is_active=True).distinct()


def assigned(course):
    ids = set(course.students.values_list("pk", flat=True))
    ids.update(course.groups.values_list("students__pk", flat=True))
    return people(course.project.organization).filter(pk__in=ids)


def scoped_groups(user, level):
    groups = Cohort.objects.filter(organization=user.active_organization)
    return groups if level == "admin" else groups.filter(owner=user)


def project_edits(org, project_ids):
    # Keep timestamp and actor together, independent of the admin feed's 20-row limit.
    events = SchoolEvent.objects.filter(
        organization=org, action__in=("edit_project", "configure", "archive"),
        details__project__in=project_ids,
    ).annotate(position=Window(RowNumber(), partition_by=[F("details__project")],
                               order_by=[F("created").desc(), F("pk").desc()])).filter(position=1)
    events = events.select_related("actor").only(
        "details", "created", "actor__email", "actor__first_name", "actor__last_name")
    return {entry.details["project"]: entry for entry in events}


def project_person(person, staff):
    if person is None:
        return None
    if staff:
        return person.email
    return person.get_full_name() or f"Пользователь №{person.pk}"


def dashboard(user, level, query=None):
    org = user.active_organization
    data = {"role": level, "email": user.email, "projects": [], "people": [], "groups": []}
    staff = level != "student"
    if staff:
        teachers = set(Teacher.objects.filter(organization=org).values_list("user_id", flat=True))
        for person in people(org).order_by("email"):
            kind = "admin" if person.pk == org.created_by_id else "teacher" if person.pk in teachers else "student"
            if kind == "student" or level == "admin":
                data["people"].append({"id": person.pk, "email": person.email, "role": kind})
        for group in scoped_groups(user, level).order_by("title"):
            data["groups"].append({"id": group.pk, "title": group.title,
                                   "students": list(group.students.values_list("pk", flat=True))})
    if level == "admin":
        data["online"] = dispatch.online(ROOT)
        data["monitor"] = monitor.overview(ROOT, org.pk)
        data["events"] = list(SchoolEvent.objects.filter(organization=org).order_by("-pk").values(
            "action", "actor__email", "details", "created")[:20])
    caps = dispatch.limits()
    data["parallelCeiling"] = min(caps["project"], caps["global"])
    visible = list(courses(user, level).select_related("project__created_by").order_by("archived", "-pk"))
    edits = project_edits(org, [course.project_id for course in visible])
    if staff:
        active = Counter(int(folder.parent.name) for folder, run in dispatch.entries(
            ROOT, {str(c.project_id) for c in visible})
            if run["state"] in dispatch.ACTIVE and run.get("id") == folder.name)
    for course in visible:
        project = course.project
        tasks = list(Task.objects.filter(project=project).exclude(vision_image__excluded=True).order_by("pk").values_list("pk", flat=True))
        counts = dict(Answer.objects.filter(task_id__in=tasks).values("student_id").annotate(
            n=Count("pk")).values_list("student_id", "n"))
        item = {"id": project.pk, "title": project.title, "description": project.description,
                "kind": course.kind, "labels": course.labels, "epochs": course.epochs,
                "blocks": course.blocks, "channels": course.channels, "template": course.template,
                "smallSample": course.small_sample, "imbalance": course.imbalance,
                "archived": course.archived, "tasks": tasks, "done": counts.get(user.pk, 0)}
        if course.parallel_limit is not None:
            item["parallelLimit"] = course.parallel_limit
        edit = edits.get(project.pk)
        item["metadata"] = {
            "owner": project_person(project.created_by, staff),
            "createdAt": project.created_at.isoformat(),
            "editedAt": edit.created.isoformat() if edit else None,
            "editedBy": project_person(edit.actor, staff) if edit else None,
        }
        if staff:
            item["updatedAt"] = project.updated_at.isoformat()
            if course.archived and level == "admin":
                item["deletionBlock"] = deletion_block(course)
            if not course.archived:
                item["schemaLocked"] = Answer.objects.filter(task__project=project).exists() or has_runs(project)
            item["groups"] = list(course.groups.values_list("pk", flat=True))
            item["students"] = list(course.students.values_list("pk", flat=True))
            item["progress"] = []
            for student in assigned(course):
                runs = history(ROOT / str(student.pk) / str(project.pk))
                item["progress"].append({"id": student.pk, "email": student.email,
                                         "done": counts.get(student.pk, 0), "runs": len(runs),
                                         "last": runs[0]["state"] if runs else None})
            learners = len(item["progress"])
            item["statistics"] = {
                "images": len(tasks), "students": learners, "classes": len(course.labels),
                "completed": sum(p["done"] for p in item["progress"]),
                "total": learners * len(tasks), "active": active[project.pk],
            }
        data["projects"].append(item)
    if level == "admin":
        data["queue"] = dispatch.stats(ROOT, {str(p["id"]) for p in data["projects"]})
    return collection_response(data, query, "projects", ("groups", "people", "events"))


def require(ok, message="Проверьте параметры запроса."):
    if not ok:
        raise ValueError(message)


def ids(data, key, qs):
    values = data.get(key, [])
    require(isinstance(values, list) and all(type(i) is int and i > 0 for i in values))
    require(qs.filter(pk__in=values).count() == len(set(values)), "Проверьте доступ к выбранным участникам и группам.")
    return values


def config(kind, labels):
    tag = ["Choices", "RectangleLabels", "PolygonLabels"][kind]
    child = "Choice" if not kind else "Label"
    options = "".join(f"<{child} value={quoteattr(name)}/>" for name in labels)
    return '<View><Image name="image" value="$image"/>' + f'<{tag} name="label" toName="image">{options}</{tag}></View>'


def check_schema(kind, labels):
    require(type(kind) is int and kind in (0, 1, 2))
    require(isinstance(labels, list) and (1 if kind else 2) <= len(labels) <= 20
            and all(isinstance(s, str) and 1 <= len(s) <= 60 and s == s.strip() and
                    s.isprintable() and not any(c in s for c in '<>$') for s in labels)
            and len(set(labels)) == len(labels), "Проверьте названия и число классов.")


def has_runs(project):
    # Include hidden results, former learners, and incomplete experiment directories.
    return any(folder.parent.name.isdecimal() and any(folder.iterdir())
               for root in (ROOT, ROOT / "archive") for folder in root.glob(f"*/{project.pk}") if folder.is_dir())


def deletion_block(course):
    project = course.project
    if course.groups.exists() or course.students.exists():
        return "Перед архивацией снимите назначения групп и учеников."
    if Task.objects.filter(project=project).exists() or FileUpload.objects.filter(project=project).exists():
        return "В проекте есть файлы или задания, включая исключённые. Оставьте его в архиве."
    if has_runs(project):
        return "В проекте есть эксперименты. Оставьте его в архиве."
    return ""


def locked_course(user, level, pk):
    # Serialize with training, then recheck access after waiting for the lock.
    allowed = courses(user, level)
    get_object_or_404(Project.objects.select_for_update(), pk=pk, pk__in=allowed.values("project_id"))
    return get_object_or_404(allowed, project_id=pk)


def configure(course, data, students, groups):
    for field in ("epochs", "channels", "blocks"):
        val = data.get(field)
        require(type(val) is int)
        setattr(course, field, val)
    require(1 <= course.epochs <= 50 and course.channels in (16, 32, 64, 128)
            and (course.kind != 2 or course.channels <= 64)
            and (2 if course.kind == 2 else 1) <= course.blocks <= (5 if not course.kind else 4))
    limit = data.get("parallelLimit", course.parallel_limit)
    require(limit is None or (type(limit) is int and 1 <= limit <= 32),
            "Лимит параллельных заданий должен быть целым числом от 1 до 32.")
    if limit != course.parallel_limit:
        require(not any(run["state"] in dispatch.ACTIVE for _, run in
                        dispatch.entries(ROOT, {str(course.project_id)})),
                "Перед изменением лимита дождитесь завершения заданий проекта.")
        course.parallel_limit = limit
    course.small_sample = data.get("smallSample", course.small_sample)
    course.imbalance = data.get("imbalance", course.imbalance)
    require(type(course.small_sample) is int and 5 <= course.small_sample <= 500
            and type(course.imbalance) is int and 2 <= course.imbalance <= 20, "Проверьте пороги предупреждений.")
    template = data.get("template")
    require(isinstance(template, dict))
    draft = {**template, "source": "project", "task": course.kind}
    draft = validate(draft)
    course.template = {k: v for k, v in draft.items() if k != "source"}
    limits(course, draft)
    course.save()
    course.students.set(ids(data, "students", students))
    course.groups.set(ids(data, "groups", groups))


def metadata(task):
    """Populate missing metadata lazily for projects created before migration 0002."""
    meta = getattr(task, "vision_image", None)
    if meta:
        return meta
    obj = task.file_upload
    meta = DatasetImage(task=task, name=f"Задание {task.pk}")
    if obj and obj.project_id == task.project_id and obj.file:
        meta.name = Path(obj.file.name).name[:255]
        try:
            with obj.file.open("rb") as source:
                raw = source.read(MAX_FILE+1)
            meta.size = len(raw)
            meta.digest, meta.pixels = fingerprints(raw, decode(raw))
        except (OSError, ValueError):
            pass  # Keep damaged legacy entries visible so the teacher can exclude them.
    meta.save()
    return meta


def upload(project, files):
    require(files, "Выберите хотя бы один файл.")
    existing = list(DatasetImage.objects.filter(task__project=project))
    missing = Task.objects.filter(project=project, vision_image__isnull=True).select_related("file_upload", "vision_image")
    existing.extend(metadata(task) for task in missing)
    seen = {m.pixels: m for m in existing if m.pixels}
    count = sum(not m.excluded for m in existing)
    total = sum(m.size for m in existing if not m.excluded)
    report = []
    for f in files:
        result = {"name": f.name}
        report.append(result)
        try:
            raw = f.read(MAX_FILE + 1)
            image = decode(raw, f.name, f.content_type)
            digest, pixels = fingerprints(raw, image)
            del image
            if pixels in seen:
                match = seen[pixels]
                message = f"Совпадает с № {match.task_id} · {match.name}."
                if match.excluded:
                    message += " Верните файл из исключённых."
                result.update(status="duplicate", message=message, id=match.task_id)
                continue
            require(count < 500, "В наборе уже 500 изображений.")
            require(total + len(raw) <= MAX_TOTAL, "Общий размер набора превысит 64 МБ.")
            f.seek(0)
            with transaction.atomic():
                obj = FileUpload.objects.create(user=project.created_by, project=project, file=f)
                task = Task.objects.create(project=project, file_upload=obj, data={"image": obj.url})
                meta = DatasetImage.objects.create(task=task, name=f.name, digest=digest, pixels=pixels, size=len(raw))
            seen[pixels] = meta
            total += len(raw)
            count += 1
            result.update(status="added", id=task.pk, message=f"Добавлено · № {task.pk}")
        except ValueError as exc:
            result.update(status="error", message=str(exc))
        except (OSError, IntegrityError):
            result.update(status="error", message="Ошибка чтения или записи файла.")
    return report


def inventory(course, query=None):
    tasks = Task.objects.filter(project=course.project).select_related("vision_image", "file_upload").order_by("pk")
    counts = dict(Answer.objects.filter(task__project=course.project).values("task_id").annotate(
        n=Count("pk")).values_list("task_id", "n"))
    files = []
    for task in tasks:
        meta = getattr(task, "vision_image", None)
        obj = task.file_upload
        name = Path(obj.file.name).name if obj and obj.file and obj.project_id == task.project_id else "Нет файла"
        files.append(dict(id=task.pk, name=meta.name if meta else name, excluded=bool(meta and meta.excluded),
                          size=meta.size if meta else None, answers=counts.get(task.pk, 0)))
    return collection_response({"files": files}, query, "files")


def save_answer(course, user, data):
    task = get_object_or_404(Task.objects.select_for_update(), project=course.project, pk=data["task"])
    require(not DatasetImage.objects.filter(task=task, excluded=True).exists(), "Изображение исключено из набора.")
    result = data["result"]
    require(isinstance(result, list) and len(result) <= 100)
    if result:
        tag = ("choices", "rectanglelabels", "polygonlabels")[course.kind]
        require(all(isinstance(i, dict) and i.get("type") == tag and isinstance(i.get("value"), dict) for i in result))
        if course.kind:
            labels = [r["label"] for r in regions([result], course.kind)]
        else:
            require(len(result) == 1)
            labels = [choice([result])]
        require(set(labels) <= set(course.labels), "Такого класса нет в задании.")
        Answer.objects.update_or_create(task=task, student=user, defaults={"result": result})
    else:
        Answer.objects.filter(task=task, student=user).delete()


def change(request, user, level, data):
    org = user.active_organization
    action = data["action"]
    if action == "answer":
        course = locked_course(user, level, data["project"])
        require(not course.archived, "Сначала восстановите проект из архива.")
        save_answer(course, user, data)
        return
    if level == "student":
        raise PermissionDenied
    members = people(org)
    students = members.exclude(pk=org.created_by_id).exclude(pk__in=Teacher.objects.filter(
        organization=org).values("user_id"))
    groups = scoped_groups(user, level)
    details = {}
    response = {}
    if action == "role":
        if level != "admin" or data["user"] == org.created_by_id:
            raise PermissionDenied
        person = get_object_or_404(members, pk=data["user"])
        require(data["role"] in ("student", "teacher"))
        if data["role"] == "teacher":
            Teacher.objects.get_or_create(user=person, organization=org)
        else:
            Teacher.objects.filter(user=person, organization=org).delete()
        details = {"user": person.pk, "role": data["role"]}
    elif action == "group":
        name = data["title"].strip()
        require(0 < len(name) <= 100)
        group = get_object_or_404(groups, pk=data["group"]) if data.get("group") else Cohort(owner=user, organization=org)
        group.title = name
        group.save()
        group.students.set(ids(data, "students", students))
        details = {"group": group.title}
    else:
        if action == "create":
            name = data["title"].strip()
            labels, kind = data["labels"], data["kind"]
            require(type(kind) is int and kind in (0, 1, 2) and 3 <= len(name) <= 100)
            check_schema(kind, labels)
            project = Project.objects.create(organization=org, created_by=user, title=name,
                description=data.get("description", "")[:1500], is_published=True, label_config=config(kind, labels))
            course = Course(project=project, kind=kind, labels=labels)
        else:
            course = locked_course(user, level, data["project"])
            require(not course.archived or action in ("archive", "delete_project"),
                    "Сначала восстановите проект из архива.")
            project = course.project
        details = {"project": project.pk}
        if action in ("create", "configure"):
            if action == "configure":
                if "updatedAt" in data:
                    require(data["updatedAt"] == project.updated_at.isoformat(), "Обновите настройки проекта.")
                kind, labels = data.get("kind", course.kind), data.get("labels", course.labels)
                check_schema(kind, labels)
                if (kind, labels) != (course.kind, course.labels):
                    require(data.get("updatedAt") == project.updated_at.isoformat(), "Обновите настройки проекта.")
                    require(not Answer.objects.filter(task__project=project).exists() and not has_runs(project),
                            "Есть разметка или эксперименты. Создайте новый проект из шаблона.")
                    course.kind, course.labels = kind, labels
                    project.label_config = config(kind, labels)
                    project.save(update_fields=["label_config", "updated_at"])
                    details["schema"] = "Изменены тип задачи или классы"
            previous_limit = course.parallel_limit
            configure(course, data, students, groups)
            if previous_limit != course.parallel_limit:
                details["parallelLimit"] = course.parallel_limit
                project.save(update_fields=["updated_at"], recalc=False)
        elif action == "edit_project":
            require(set(data) == {"action", "project", "title", "description", "updatedAt"})
            require(type(data["project"]) is int and isinstance(data["updatedAt"], str))
            title, description = data["title"], data["description"]
            require(isinstance(title, str) and 3 <= len(title.strip()) <= 100 and title.strip().isprintable(),
                    "Введите название от 3 до 100 символов в одну строку.")
            require(isinstance(description, str) and len(description) <= 1500
                    and all(c.isprintable() or c in "\r\n\t" for c in description),
                    "Проверьте описание. Допустимо до 1500 символов.")
            require(project.updated_at.isoformat() == data["updatedAt"],
                    "Проект уже изменён. Обновите страницу и проверьте данные перед сохранением.")
            project.title, project.description = title.strip(), description.strip()
            project.save(update_fields=["title", "description", "updated_at"], recalc=False)
        elif action == "archive":
            require(type(data["archived"]) is bool)
            require(course.archived != data["archived"], "Статус изменился. Обновите страницу.")
            if data["archived"]:
                require(not any(run["state"] in dispatch.ACTIVE for _, run in
                                dispatch.entries(ROOT, {str(project.pk)})), "Сначала завершите обучение.")
            course.archived = data["archived"]
            course.save(update_fields=["archived"])
            project.save(update_fields=["updated_at"], recalc=False)
            details["archived"] = course.archived
        elif action == "delete_project":
            if level != "admin":
                raise PermissionDenied
            require(course.archived, "Сначала отправьте проект в архив.")
            require(data.get("confirmation") == project.title and data.get("updatedAt") == project.updated_at.isoformat(),
                    "Проверьте название и обновите страницу.")
            reason = deletion_block(course)
            require(not reason, reason)
            details["title"] = project.title
            project.delete()
        elif action in ("upload", "exclude"):
            if action == "upload":
                report = upload(project, request.FILES.getlist("images"))
                response["files"] = report
                details.update(added=sum(r["status"] == "added" for r in report), total=len(report))
            else:
                require(type(data["excluded"]) is bool)
                task = get_object_or_404(Task.objects.select_for_update(), project=project, pk=data["task"])
                meta = metadata(task)
                if not data["excluded"] and meta.excluded:
                    others = [metadata(t) for t in Task.objects.filter(project=project).exclude(
                        vision_image__excluded=True).select_related("file_upload", "vision_image")]
                    require(len(others) < 500 and sum(m.size for m in others)+meta.size <= MAX_TOTAL,
                            "Лимит набора — 500 изображений и 64 МБ.")
                    require(not any(m.pixels == meta.pixels and m.pixels for m in others), "В наборе уже есть копия.")
                meta.excluded = data["excluded"]
                meta.save(update_fields=["excluded"])
                details.update(task=task.pk, excluded=meta.excluded)
        elif action == "reset":
            learner = get_object_or_404(assigned(course), pk=data["user"])
            base = ROOT / str(learner.pk) / str(project.pk)
            run = next((r for r in history(base) if r["id"] == data["run"]), None)
            require(run and run["state"] in ("done", "cancelled", "failed"), "Сначала завершите эксперимент.")
            destination = ROOT / "archive" / str(learner.pk) / str(project.pk)
            destination.mkdir(parents=True, exist_ok=True)
            (base / run["id"]).rename(destination / run["id"])
            details.update(user=learner.pk, run=run["id"])
        else:
            raise ValueError("Неизвестное действие.")
    SchoolEvent.objects.create(organization=org, actor=user, action=action, details=details)
    return response


@enforce_csrf_checks
@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def school(request):
    user = request.user
    level = role(user)
    if request.method == "GET":
        if "project" in request.GET:
            course = get_object_or_404(courses(user, level), project_id=request.GET["project"])
            if "files" in request.GET:
                if level == "student":
                    raise PermissionDenied
                return inventory(course, request.GET)
            if "quality" in request.GET:
                try:
                    size = int(request.GET.get("size", "48"))
                except ValueError:
                    return error("Некорректный размер.")
                if size not in (48, 64, 96) or size > course.template.get("size", 48):
                    return error("Проверьте разрешение в настройках модели.")
                return JsonResponse(snapshot(course.project, None, course.kind, user, size))
            student = user
            if "learner" in request.GET:
                if level == "student":
                    raise PermissionDenied
                student = get_object_or_404(assigned(course), pk=request.GET["learner"])
            rows = Answer.objects.filter(task__project=course.project, student=student).exclude(task__vision_image__excluded=True)
            return collection_response({"answers": {a.task_id: a.result for a in rows.order_by("task_id")}},
                                       request.GET, "answers")
        return dashboard(user, level, request.GET)
    try:
        if request.content_type == "multipart/form-data":
            data = {"action": "upload", "project": int(request.POST["project"])}
        else:
            require(len(request.body) < 1024 * 1024)
            data = json.loads(request.body)
        with transaction.atomic():
            response = change(request, user, level, data)
        return JsonResponse({"ok": True, **(response or {})})
    except IntegrityError:
        return error("Такое название уже занято.")
    except (KeyError, TypeError, AttributeError):
        return error("Проверьте поля формы.")
    except ValueError as exc:
        return error(str(exc))


@login_required
@never_cache
@require_http_methods(["GET"])
def image(request, project_id, task_id):
    level = role(request.user)
    course = get_object_or_404(courses(request.user, level), project_id=project_id)
    task = get_object_or_404(Task.objects.select_related("file_upload"), pk=task_id, project=course.project)
    if level == "student" and DatasetImage.objects.filter(task=task, excluded=True).exists():
        raise PermissionDenied
    if not task.file_upload or task.file_upload.project_id != project_id:
        raise PermissionDenied
    return FileResponse(task.file_upload.file.open("rb"))
