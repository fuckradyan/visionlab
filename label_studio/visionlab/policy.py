import os
import time
from uuid import uuid4

from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.http import JsonResponse
from organizations.models import OrganizationMember

from . import monitor
from .api import normalize_error
from .jobs import event
from .models import Course, Teacher


def role(user):
    org = user.active_organization
    if not org or not user.is_active or not OrganizationMember.objects.filter(
        user=user, organization=org, deleted_at=None
    ).exists():
        raise PermissionDenied
    if org.created_by_id == user.pk:
        return "admin"
    return "teacher" if Teacher.objects.filter(organization=org, user=user).exists() else "student"


def courses(user, level):
    qs = Course.objects.filter(project__organization=user.active_organization).select_related("project")
    if level == "student":
        return qs.filter(Q(students=user) | Q(groups__students=user), archived=False).distinct()
    if level == "teacher":
        return qs.filter(project__created_by=user)
    if level == "admin":
        return qs
    raise PermissionDenied


def limits(course, data):
    if data["task"] != course.kind or data["source"] != "project":
        raise ValueError("Используйте тип задачи и данные учебного проекта.")
    if data.get("size", 48) > course.template.get("size", 48):
        raise ValueError("Размер изображения превышает лимит преподавателя.")
    if data["epochs"] > course.epochs or len(data["widths"]) > course.blocks or max(data["widths"]) > course.channels:
        raise ValueError("Настройки превышают ограничения преподавателя.")


class ClassroomMiddleware:
    """The classroom uses session authentication and its own views, never the upstream REST surface."""
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not request.path_info.startswith("/visionlab/"):
            return self.get_response(request)
        request.visionlab_id = uuid4().hex
        start = time.monotonic()
        # The downstream organization middleware reads PostgreSQL even for anonymous users.
        if request.path_info == "/visionlab/ready/":
            from .views import readiness
            response = readiness(request)
            route = "visionlab-ready"
        else:
            response = self.get_response(request)
            route = getattr(request.resolver_match, "url_name", None)
        normalize_error(response)
        response["Cache-Control"] = "private, no-store"
        response["X-Request-ID"] = request.visionlab_id
        code = response.status_code
        run = response.get("X-VisionLab-Run")
        duration = round((time.monotonic() - start) * 1000, 2)
        monitor.record(getattr(request, "visionlab_org", None), code, duration, route, request.visionlab_id)
        event("api", "http", request.visionlab_id,
              "ERROR" if code >= 500 else "WARNING" if code >= 400 else "INFO",
              route=route, method=request.method,
              status=code, duration_ms=duration,
              experiment_id=run, job_id=run)
        return response

    def process_view(self, request, view, args, kwargs):
        if os.getenv("VISIONLAB_CLASSROOM", "1") == "0":
            return None
        name = request.resolver_match.url_name
        if name in {"user-login", "user-signup", "logout", "health", "visionlab-ready", "static", "react-app",
                    "sw.js", "sw-fallback.js", "favicon"}:
            return None
        if request.headers.get("Authorization"):
            return JsonResponse({"error": "Для учебного стенда войдите через браузер."}, status=403)
        if not request.user.is_authenticated:
            if name == "main":
                return None
            return JsonResponse({"error": "Войдите в аккаунт."}, status=401)
        request.school_role = role(request.user)
        request.visionlab_org = request.user.active_organization.pk
        if name in {"main", "school", "school-image", "school-experiments"} or request.school_role == "admin":
            return None
        return JsonResponse({"error": "Доступно только через учебный кабинет."}, status=403)
