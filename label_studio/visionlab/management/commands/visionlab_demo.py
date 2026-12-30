"""One-time setup for an empty local VisionLab installation."""
import hashlib
import json
import re
import secrets
from collections import Counter
from pathlib import Path

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from organizations.models import Organization
from projects.models import Project
from users.models import User
from visionlab.models import Cohort, Course, Teacher
from visionlab.school import config, configure, save_answer, upload

ROOT = Path("/opt/visionlab-demo")
LABELS = ["Кошка", "Птица", "Собака"]
TITLES = ["Животные · Кто на фото?", "Животные · Найди объект"]


def read_dataset(root):
    rows = json.loads((root / "annotations.json").read_text(encoding="utf-8"))
    if (Counter(r["label"] for r in rows) != Counter({label: 30 for label in LABELS})
            or len({r["file"] for r in rows}) != 90):
        raise CommandError("Expected 90 distinct photos and 30 examples per class")
    batches = []
    for folder, digest in (("classification", "crop_sha256"), ("detection", "sha256")):
        files = []
        for row in rows:
            name = row["file"]
            if not re.fullmatch(r"[0-9]{12}\.jpg", name):
                raise CommandError("Invalid demo filename")
            raw = (root / folder / name).read_bytes()
            if hashlib.sha256(raw).hexdigest() != row[digest]:
                raise CommandError(f"Corrupt demo image: {folder}/{name}")
            files.append(SimpleUploadedFile(name, raw, content_type="image/jpeg"))
        batches.append(files)
    return rows, batches


@transaction.atomic
def initialize():
    if connection.vendor == "postgresql":
        # Serialize simultaneous first starts, then re-check the empty database.
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(254311, 100)")
    if User.objects.exists() or Organization.objects.exists() or Project.objects.exists():
        return {}
    rows, batches = read_dataset(ROOT)
    passwords = {f"animals-{role}@example.test": secrets.token_urlsafe(18)
                 for role in ("admin", "teacher", "student", "guest")}
    admin, teacher, student, guest = [
        User.objects.create_user(email=email, password=password) for email, password in passwords.items()
    ]
    org = Organization.create_organization(created_by=admin)
    for user in (admin, teacher, student, guest):
        if user != admin:
            org.add_user(user)
        user.active_organization = org
        user.save(update_fields=["active_organization"])
    Teacher.objects.create(organization=org, user=teacher)
    for kind, title in enumerate(TITLES):
        project = Project.objects.create(organization=org, created_by=teacher, title=title,
                                         is_published=True, label_config=config(kind, LABELS))
        course = Course(project=project, kind=kind, labels=LABELS)
        learners = [student.pk] if kind else [student.pk, guest.pk]
        template = {"widths": [16, 32, 64], "activation": "ReLU", "epochs": 3}
        if kind:
            template["size"] = 64
        configure(course, {"epochs": 50, "channels": 128, "blocks": 4, "students": learners,
                           "groups": [], "template": template},
                  User.objects.filter(pk__in=learners), Cohort.objects.none())
        imported = upload(project, batches[kind])
        for row, item in zip(rows, imported, strict=True):
            if item["status"] != "added":
                raise CommandError(f"Demo import failed: {item['name']} ({item['status']})")
            tag = "rectanglelabels" if kind else "choices"
            value = {tag: [row["label"]]}
            if kind:
                value.update(zip(("x", "y", "width", "height"), row["bbox_percent"], strict=True))
            save_answer(course, student, {"task": item["id"], "result": [{"type": tag, "value": value}]})
    return passwords


class Command(BaseCommand):
    help = "Create two animal projects only if the database is empty. Prints new passwords once."

    def handle(self, *args, **options):
        passwords = initialize()
        if not passwords:
            self.stdout.write("VisionLab demo skipped: existing installation.")
            return
        self.stdout.write("VisionLab demo ready. Save the private login details now. Shown only once.")
        for email, password in passwords.items():
            self.stdout.write(f"{email}  {password}")
