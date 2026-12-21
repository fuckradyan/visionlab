"""Integration checks with a temporary database and private experiment storage."""
import io
import secrets
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from organizations.models import Organization
from PIL import Image
from users.models import User

from .jobs import write
from .test_quality import picture
from .models import Answer, Cohort, Course
from .views import snapshot


class SchoolTest(TestCase):
    url = "/visionlab/school/"

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for ctx in (override_settings(MEDIA_ROOT=temp.name), patch("visionlab.school.ROOT", self.root),
                    patch("visionlab.views.ROOT", self.root), patch.dict("os.environ", VISIONLAB_CLASSROOM="1")):
            ctx.__enter__()
            self.addCleanup(ctx.__exit__, None, None, None)
        self.password = secrets.token_urlsafe(24)
        self.owner = User.objects.create_user(email="owner@example.test", password=self.password)
        self.org = Organization.create_organization(created_by=self.owner)
        self.owner.active_organization = self.org
        self.owner.save(update_fields=["active_organization"])
        self.teacher, self.a, self.b = [
            User.objects.create_user(email=name + "@example.test", password=self.password, active_organization=self.org)
            for name in ("teacher", "first", "second")
        ]
        for user in (self.teacher, self.a, self.b):
            self.org.add_user(user)
        self.login(self.owner)
        self.assertEqual(self.dashboard()["role"], "admin")
        self.send(action="role", user=self.teacher.pk, role="teacher")
        self.login(self.teacher)
        self.assertEqual(self.dashboard()["role"], "teacher")
        self.send(action="group", title="Test group", students=[self.a.pk])
        self.group = Cohort.objects.get()
        self.send(action="create", title="Shapes", kind=0, labels=["Circle", "Square"],
                  epochs=5, blocks=2, channels=32, template={"epochs": 3, "widths": [16], "activation": "ReLU"},
                  groups=[self.group.pk])
        self.project = Course.objects.get().project
        self.runs = f"/visionlab/projects/{self.project.pk}/experiments/"

    def login(self, user):
        # Only the application's login view stamps last_login in the signed session.
        # A fresh client prevents an existing account from being reused on redirect.
        self.client = Client(enforce_csrf_checks=True)
        url = reverse("user-login")
        self.assertEqual(self.client.get(url).status_code, 200)
        response = self.client.post(url, {
            "email": user.email, "password": self.password, "persist_session": True,
            "csrfmiddlewaretoken": self.client.cookies[settings.CSRF_COOKIE_NAME].value,
        })
        self.assertEqual(response.status_code, 302, f"Login failed for {user.email}")
        # Django rotates the CSRF token at login.
        self.client.defaults[settings.CSRF_HEADER_NAME] = self.client.cookies[settings.CSRF_COOKIE_NAME].value
        self.assertEqual(self.client.session.get("_auth_user_id"), str(user.pk))
        self.assertIn("last_login", self.client.session)

    def dashboard(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200, response.content[:200])
        return response.json()

    def send(self, code=200, **body):
        response = self.client.post(self.url, body, content_type="application/json")
        self.assertEqual(response.status_code, code, response.content[:200])

    @override_settings(DISABLE_SIGNUP_WITHOUT_LINK=False)
    def test_signup_assignment_and_role_changes(self):
        self.client = Client(enforce_csrf_checks=True)
        url = reverse("user-signup")
        self.assertContains(self.client.get(url), 'id="signup-form"')
        email = "newlearner@example.test"
        response = self.client.post(url, {
            "email": email, "password": self.password,
            "csrfmiddlewaretoken": self.client.cookies[settings.CSRF_COOKIE_NAME].value,
        })
        self.assertEqual(response.status_code, 302)
        learner = User.objects.get(email=email)
        self.assertEqual(learner.active_organization_id, self.org.pk)
        self.assertEqual(self.dashboard()["role"], "student")
        self.assertEqual(self.dashboard()["projects"], [])
        self.login(self.teacher)
        self.send(action="group", group=self.group.pk, title="Test group", students=[self.a.pk, learner.pk])
        self.login(learner)
        self.assertEqual([p["id"] for p in self.dashboard()["projects"]], [self.project.pk])
        self.login(self.owner)
        self.send(action="role", user=learner.pk, role="teacher")
        self.login(learner)
        self.assertEqual(self.dashboard()["role"], "teacher")
        self.assertEqual(self.dashboard()["projects"], [])
        self.login(self.owner)
        self.send(action="role", user=learner.pk, role="student")
        self.login(learner)
        self.assertEqual(self.dashboard()["role"], "student")
        self.send(403, action="group", title="Other")

    def test_retry_and_lost_trainer(self):
        self.login(self.a)
        config = dict(task=0, epochs=3, widths=[16], activation="ReLU", source="project")
        write(self.root / "heartbeat", time.time())

        def start(**changes):
            return self.client.post(self.runs, {**config, **changes}, content_type="application/json",
                                    HTTP_IDEMPOTENCY_KEY="test-retry")

        with patch("visionlab.views.snapshot") as snapshot_mock:
            first = start()
            self.assertEqual(first.status_code, 202, first.content[:200])
            self.assertEqual(start().json()["runs"], first.json()["runs"])
            self.assertEqual(start(epochs=4).status_code, 409)
            snapshot_mock.assert_called_once()
        write(self.root / "heartbeat", time.time() - 60)
        run = self.client.get(self.runs).json()["runs"][0]
        self.assertTrue(run["offline"])
        self.assertEqual(run["events"][0]["state"], "queued")
        write(self.root / "heartbeat", time.time())
        self.assertFalse(self.client.get(self.runs).json()["runs"][0]["offline"])

    def test_size_cap_and_examples(self):
        self.login(self.teacher)
        self.send(action="create", title="Masks", kind=2, labels=["Circle", "Square"],
                  epochs=5, blocks=2, channels=32, template={"epochs": 3, "widths": [16, 32],
                  "activation": "ReLU", "size": 64}, groups=[self.group.pk])
        project = Course.objects.get(kind=2).project
        url = f"/visionlab/projects/{project.pk}/experiments/"
        self.login(self.a)
        config = dict(task=2, epochs=3, widths=[16, 32], activation="ReLU", source="project", size=96)
        response = self.client.post(url, config, content_type="application/json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("размер", response.json()["error"].lower())
        folder = self.root / str(self.a.pk) / str(project.pk) / "example"
        folder.mkdir(parents=True)
        write(folder / "status.json", {"state": "done", "id": "example", "examples": True})
        write(folder / "examples.json", {"samples": []})
        endpoint = url + "?examples=example"
        self.assertEqual(self.client.get(endpoint).status_code, 200)
        self.login(self.b)
        self.assertEqual(self.client.get(endpoint).status_code, 404)
        self.login(self.teacher)
        self.assertEqual(self.client.get(endpoint + "&learner=" + str(self.a.pk)).status_code, 200)

    def test_permissions(self):
        self.login(self.b)
        self.assertEqual(self.dashboard()["projects"], [])
        self.assertEqual(self.client.get(self.runs).status_code, 404)
        self.send(403, action="role", role="teacher", user=self.b.pk)
        self.send(403, action="group", title="Other")
        self.login(self.a)
        dashboard = self.dashboard()
        self.assertEqual(dashboard["role"], "student")
        self.assertEqual(dashboard["projects"][0]["id"], self.project.pk)
        self.assertEqual(self.client.get("/api/projects/").status_code, 403)
        self.assertEqual(self.client.get(self.runs + "?learner=" + str(self.b.pk)).status_code, 403)
        result = self.client.post(self.runs, {"task": 0, "epochs": 6, "widths": [16], "activation": "ReLU",
                                             "source": "project"}, content_type="application/json")
        self.assertEqual(result.status_code, 400)
        self.login(self.teacher)
        self.send(403, action="role", role="teacher", user=self.b.pk)
        self.send(action="archive", project=self.project.pk, archived=True)
        self.login(self.a)
        self.assertEqual(self.client.get(self.runs).status_code, 404)

    def test_partial_import_exclusion_and_preflight(self):
        def png(name):
            return SimpleUploadedFile(name, picture(10), content_type="image/png")

        def upload_batch(files):
            return self.client.post(self.url, {"project": self.project.pk, "images": files}).json()["files"]

        report = upload_batch([png("a.png"), SimpleUploadedFile("bad.png", b"bad", content_type="image/png"),
                               png("renamed.png"), SimpleUploadedFile("b.png", picture(80), content_type="image/png")])
        self.assertEqual([r["status"] for r in report], ["added", "error", "duplicate", "added"])
        self.assertEqual(upload_batch([png("retry.png")])[0]["status"], "duplicate")
        task = report[0]["id"]
        project = self.project.pk
        files = f"{self.url}?project={project}&files=1"
        quality = f"{self.url}?project={project}&quality=1"
        self.assertEqual(len(self.client.get(files).json()["files"]), 2)
        self.login(self.a)
        self.assertEqual(self.client.get(files).status_code, 403)
        self.send(403, action="exclude", project=project, task=task, excluded=True)
        self.send(action="answer", project=project, task=task,
                  result=[{"type": "choices", "value": {"choices": ["Circle"]}}])
        data = self.client.get(quality).json()
        self.assertEqual(data["valid"], 1)
        self.assertIn("b.png", data["errors"][0])
        write(self.root / "heartbeat", time.time())
        result = self.client.post(self.runs, dict(task=0, epochs=3, widths=[16], activation="ReLU",
                                                  source="project"), content_type="application/json")
        self.assertEqual(result.status_code, 400)
        self.assertFalse(list(self.root.glob("*/*/*/status.json")))
        self.login(self.teacher)
        self.send(action="exclude", project=project, task=task, excluded=True)
        self.assertTrue(self.client.get(files).json()["files"][0]["excluded"])
        self.assertEqual(upload_batch([png("again.png")])[0]["status"], "duplicate")
        self.login(self.a)
        self.assertEqual(self.dashboard()["projects"][0]["done"], 0)
        self.assertEqual(self.client.get(f"{self.url}{project}/images/{task}/").status_code, 403)
        self.login(self.teacher)
        self.send(action="exclude", project=project, task=task, excluded=False)
        self.login(self.a)
        self.assertEqual(self.dashboard()["projects"][0]["done"], 1)
        self.assertEqual(self.client.get(quality).json()["valid"], 1)

    def test_separate_answers_and_reset(self):
        files = []
        for i in range(10):
            buf = io.BytesIO()
            Image.new("RGB", (20, 20), (i*20, 40, 100)).save(buf, "PNG")
            files.append(SimpleUploadedFile(f"{i}.png", buf.getvalue(), content_type="image/png"))
        response = self.client.post(self.url, {"project": self.project.pk, "images": files})
        self.assertEqual(response.status_code, 200, response.content[:200])
        tasks = self.dashboard()["projects"][0]["tasks"]
        self.assertEqual(len(tasks), 10)
        image = f"{self.url}{self.project.pk}/images/{tasks[0]}/"
        self.login(self.b)
        self.assertEqual(self.client.get(image).status_code, 404)
        self.login(self.teacher)
        self.send(action="group", group=self.group.pk, title="Test group", students=[self.a.pk, self.b.pk])
        for learner, labels in [(self.a, ["Circle", "Square"]), (self.b, ["Square", "Circle"])]:
            self.login(learner)
            self.assertEqual(self.client.get(image).status_code, 200)
            for i, task in enumerate(tasks):
                self.send(action="answer", project=self.project.pk, task=task,
                          result=[{"type": "choices", "value": {"choices": [labels[i%2]]}}])
            folder = self.root / str(learner.pk) / str(self.project.pk) / "demo"
            folder.mkdir(parents=True)
            snapshot(self.project, folder, 0, learner)
            from .jobs import read
            self.assertEqual(read(folder / "rows.json")[0]["label"], labels[0])
            write(folder / "status.json", {"id": "demo", "state": "done"})
        self.login(self.teacher)
        self.assertEqual(len(self.dashboard()["projects"][0]["progress"]), 2)
        self.send(action="reset", project=self.project.pk, user=self.a.pk, run="demo")
        self.assertEqual(Answer.objects.count(), 20)
        self.assertEqual(self.client.get(self.runs + "?learner=" + str(self.a.pk)).json()["runs"], [])
        self.assertEqual(len(self.client.get(self.runs + "?learner=" + str(self.b.pk)).json()["runs"]), 1)
