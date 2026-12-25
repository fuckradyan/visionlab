"""Only fed to manage.py shell inside a new, empty CI stack."""
import io
import os

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection, transaction
from organizations.models import Organization
from PIL import Image, ImageDraw
from projects.models import Project
from users.models import User
from visionlab.models import Cohort, Course, Teacher
from visionlab.school import config, configure, save_answer, upload


@transaction.atomic
def seed():
    stack = os.environ.get("VISIONLAB_TEST_PROJECT", "")
    if not stack.startswith("visionlab-ci-") or stack != os.environ.get("VISIONLAB_CI_STACK"):
        raise RuntimeError("Not the disposable CI database")
    if connection.vendor != "postgresql" or User.objects.exists() or Project.objects.exists():
        raise RuntimeError("Expected a fresh PostgreSQL database")
    password = os.environ["VISIONLAB_QA_PASSWORD"]
    admin = User.objects.create_user(email="adminqa@example.test", password=password)
    org = Organization.create_organization(created_by=admin)
    admin.active_organization = org
    admin.save(update_fields=["active_organization"])
    teacher, student = [
        User.objects.create_user(email=f"{name}@example.test", password=password, active_organization=org)
        for name in ("tutor", "anna")
    ]
    for user in (teacher, student):
        org.add_user(user)
    Teacher.objects.create(organization=org, user=teacher)
    labels = ["Blue", "Red"]
    for kind, title in enumerate(("Shapes QA", "Focus Box", "Focus Polygon")):
        project = Project.objects.create(organization=org, created_by=teacher, title=title,
                                         is_published=True, label_config=config(kind, labels))
        course = Course(project=project, kind=kind, labels=labels)
        configure(course, {
            "epochs": 5, "channels": 32, "blocks": 2, "students": [student.pk], "groups": [],
            "template": {"widths": [16, 32], "activation": "ReLU", "epochs": 3},
        }, User.objects.filter(pk=student.pk), Cohort.objects.none())
        image = Image.new("RGB", (320, 240), "white")
        draw = ImageDraw.Draw(image)
        if kind == 2:
            draw.polygon([(64, 48), (256, 48), (160, 192)], fill="blue")
        else:
            draw.rectangle((64, 48, 256, 192), fill="blue")
        buf = io.BytesIO()
        image.save(buf, "PNG")
        result = upload(project, [SimpleUploadedFile("sample.png", buf.getvalue(), content_type="image/png")])[0]
        if result["status"] != "added":
            raise RuntimeError(result)
        tag = ("choices", "rectanglelabels", "polygonlabels")[kind]
        value = {tag: ["Blue"]}
        if kind == 1:
            value.update(x=20, y=20, width=60, height=60)
        elif kind == 2:
            value.update(points=[[20, 20], [80, 20], [50, 80]])
        save_answer(course, student, {"task": result["id"], "result": [{"type": tag, "value": value}]})


seed()
