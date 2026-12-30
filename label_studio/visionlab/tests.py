"""Integration checks with a temporary database and private experiment storage."""
import io
import json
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
from tasks.models import Task
from users.models import User

from .jobs import artifact_info, write
from .test_quality import picture
from .models import Answer, Cohort, Course, DatasetImage, SchoolEvent
from .views import snapshot


class SchoolTest(TestCase):
    url = "/visionlab/school/"

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for ctx in (override_settings(MEDIA_ROOT=temp.name), patch("visionlab.school.ROOT", self.root),
                    patch("visionlab.monitor.DB", self.root / "http.sqlite3"),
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

    def test_classroom_service_worker_scripts(self):
        for user in (self.teacher, self.a):
            self.login(user)
            for path in ("/sw.js", "/sw-fallback.js"):
                with self.subTest(user=user.pk, path=path):
                    response = self.client.get(path)
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response["Content-Type"].split(";")[0], "text/javascript")
                    self.assertTrue(response.content.strip())

    def test_readiness(self):
        from django.db import OperationalError
        client = Client()
        url = "/visionlab/ready/"
        self.assertEqual(client.get(url).json(), {"ready": True, "trainer": False})
        self.assertEqual(client.get(url + "?trainer=1").status_code, 503)
        write(self.root / "heartbeat", time.time())
        self.assertEqual(client.get(url + "?trainer=1").status_code, 200)
        for target, exc in (("visionlab.views.connection.cursor", OperationalError("private")),
                            ("visionlab.views.tempfile.TemporaryFile", OSError("private"))):
            with patch(target, side_effect=exc):
                response = client.get(url)
                self.assertEqual(response.status_code, 503)
                self.assertFalse(response.json()["ready"])
                self.assertEqual(response.json()["code"], "unavailable")

    def test_monitor_roles_and_privacy(self):
        from . import monitor
        self.assertNotIn("monitor", self.dashboard())
        self.login(self.a)
        self.assertNotIn("monitor", self.dashboard())
        response = self.client.get(self.runs + "?learner=123&token=private-test-marker")
        monitor.record(self.org.pk + 1, 503, 70, "school", "another-organization")
        self.login(self.owner)
        stats = self.dashboard()["monitor"]
        self.assertGreater(stats["disk"]["total"], 0)
        self.assertIsNone(stats["trainer"])
        self.assertEqual(stats["http"]["errors"][0]["requestId"], response["X-Request-ID"])
        self.assertNotIn("private-test-marker", str(stats))
        self.assertNotIn("another-organization", str(stats))
        with patch("visionlab.monitor.DB", self.root / "missing" / "test.sqlite3"):
            self.assertIsNone(self.dashboard()["monitor"]["http"])

    def test_paged_dashboard(self):
        full = self.dashboard()
        self.assertNotIn("pagination", full)
        for page in (1, 2):
            data = self.client.get(self.url, {"collection": "people", "page": page, "pageSize": 1}).json()
            self.assertEqual(data["people"], full["people"][page-1:page])
            self.assertEqual(data["pagination"]["total"], len(full["people"]))
        self.login(self.b)
        data = self.client.get(self.url, {"page": 1}).json()
        self.assertEqual(data["pagination"]["total"], 0)
        self.assertEqual(data["projects"], [])

    def test_paged_runs_and_answers(self):
        self.login(self.a)
        for i in range(3):
            folder = self.root / str(self.a.pk) / str(self.project.pk) / str(i)
            folder.mkdir(parents=True)
            write(folder / "status.json", {"state": "done", "id": str(i)})
        page = self.client.get(self.runs, {"page": 2, "pageSize": 2}).json()
        self.assertEqual([r["id"] for r in page["runs"]], ["0"])
        self.assertFalse(page["pagination"]["hasNext"])
        data = self.client.get(self.url, {"project": self.project.pk, "page": 1}).json()
        self.assertEqual(data["answers"], {})
        self.assertEqual(data["pagination"]["collection"], "answers")

    def test_api_error_contract(self):
        for params in ({"page": 0}, {"pageSize": 101}, {"collection": "role"}, {"page": "9"*5000}):
            response = self.client.get(self.url, params)
            self.assertEqual(response.status_code, 400)
            self.assertEqual(response.json()["code"], "invalid_request")
            self.assertEqual(response.json()["error"], response.json()["message"])
        self.assertEqual(Client().get(self.url).json()["code"], "authentication_required")
        self.login(self.b)
        denied = self.client.get(self.runs)
        self.assertEqual(denied.json()["code"], "not_found")
        self.assertIn("X-Request-ID", denied)

    def test_classroom_response_protection(self):
        login = self.client.get(reverse("user-login"))
        self.assertEqual(login["X-Frame-Options"], "DENY")
        response = self.client.get(self.url, HTTP_ORIGIN="https://unrelated.example.test")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("Access-Control-Allow-Origin", response)
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(response["X-Frame-Options"], "DENY")
        self.client.defaults.pop(settings.CSRF_HEADER_NAME)
        denied = self.client.post(self.url, {"action": "group", "title": "No token", "students": []},
                                  content_type="application/json")
        self.assertEqual(denied.status_code, 403)
        self.assertFalse(Cohort.objects.filter(title="No token").exists())

    def test_request_log(self):
        self.login(self.a)
        with patch("builtins.print") as out:
            response = self.client.get(self.runs + "?learner=123&token=private-test-marker")
        self.assertEqual(response.status_code, 403)
        self.assertRegex(response["X-Request-ID"], r"^[0-9a-f]{32}$")
        entries = [c.args[0] for c in out.call_args_list if c.args and '"component": "api"' in str(c.args[0])]
        self.assertEqual(len(entries), 1)
        self.assertNotIn("private-test-marker", entries[0])
        entry = json.loads(entries[0])
        self.assertEqual(entry["request_id"], response["X-Request-ID"])
        self.assertEqual(entry["status"], 403)
        self.assertEqual(entry["level"], "WARNING")
        self.assertGreaterEqual(entry["duration_ms"], 0)

    def test_parallel_limit(self):
        body = dict(action="configure", project=self.project.pk, epochs=5, blocks=2, channels=32,
                    template={"epochs": 3, "widths": [16], "activation": "ReLU"}, groups=[self.group.pk])
        for bad in (0, 33, True, 2.5, "1"):
            self.send(400, **body, parallelLimit=bad)
        self.send(**body, parallelLimit=2)
        self.send(**body)
        self.assertEqual(self.dashboard()["projects"][0]["parallelLimit"], 2)
        self.login(self.a)
        self.send(403, **body, parallelLimit=1)
        write(self.root / "heartbeat", time.time())
        with patch("visionlab.views.snapshot"):
            res = self.client.post(self.runs, dict(task=0, source="project", **body["template"]),
                                   content_type="application/json")
        self.assertEqual(res.status_code, 202)
        self.assertEqual(res.json()["runs"][0]["parallelLimit"], 2)
        self.login(self.teacher)
        self.send(400, **body, parallelLimit=None)
        self.assertEqual(Course.objects.get().parallel_limit, 2)

    def test_retry_and_lost_trainer(self):
        self.login(self.a)
        config = dict(task=0, epochs=3, widths=[16], activation="ReLU", source="project")
        write(self.root / "heartbeat", time.time())

        def start(**changes):
            return self.client.post(self.runs, {**config, **changes}, content_type="application/json",
                                    HTTP_IDEMPOTENCY_KEY="test-retry")

        with patch("visionlab.views.snapshot") as snapshot_mock:
            self.assertEqual(start(schema_version=9).status_code, 400)
            first = start()
            self.assertEqual(first.json()["runs"][0]["config"]["schema_version"], 1)
            self.assertEqual(start(schema_version=1).status_code, 200)
            self.assertEqual(first.status_code, 202, first.content[:200])
            self.assertEqual(first["X-Request-ID"], first.json()["runs"][0]["requestId"])
            self.assertEqual(first["X-VisionLab-Run"], first.json()["runs"][0]["id"])
            self.assertEqual(start().json()["runs"], first.json()["runs"])
            self.assertEqual(start(epochs=4).status_code, 409)
            snapshot_mock.assert_called_once()
        write(self.root / "heartbeat", time.time() - 60)
        run = self.client.get(self.runs).json()["runs"][0]
        self.assertTrue(run["offline"])
        self.assertEqual(run["events"][0]["state"], "queued")
        self.assertEqual(run["events"][0]["actorId"], self.a.pk)
        self.assertEqual(run["createdAt"], run["started"])
        write(self.root / "heartbeat", time.time())
        self.assertFalse(self.client.get(self.runs).json()["runs"][0]["offline"])

    def edit_data(self):
        return dict(action="edit_project", project=self.project.pk, title="  Новые фигуры  ",
                    description="Круги\nи квадраты", updatedAt=self.dashboard()["projects"][0]["updatedAt"])

    def test_edit_project_owner_and_admin(self):
        before = self.dashboard()["projects"][0]
        body = self.edit_data()
        self.send(**body)
        self.send(400, **dict(body, title="Устаревшая форма"))
        after = self.dashboard()["projects"][0]
        self.assertEqual(after["title"], "Новые фигуры")
        self.assertEqual(after["description"], body["description"])
        for key in before.keys() - {"title", "description", "updatedAt", "metadata"}:
            self.assertEqual(after[key], before[key])
        self.login(self.owner)
        self.assertEqual(self.dashboard()["events"][0]["action"], "edit_project")
        self.send(**dict(self.edit_data(), title="ABC", description=""))
        self.login(self.a)
        item = self.dashboard()["projects"][0]
        self.assertEqual((item["title"], item["description"]), ("ABC", ""))
        self.assertNotIn("updatedAt", item)

    def test_project_metadata_creation_edit_and_permissions(self):
        initial = self.dashboard()["projects"][0]["metadata"]
        self.assertEqual(initial, dict(owner=self.teacher.email, createdAt=self.project.created_at.isoformat(),
                                       editedAt=None, editedBy=None))
        self.send(**self.edit_data())
        self.login(self.owner)
        self.assertEqual(self.dashboard()["projects"][0]["metadata"]["editedBy"], self.teacher.email)
        self.send(**dict(self.edit_data(), title="Admin edit"))
        edit = SchoolEvent.objects.filter(action="edit_project").latest("pk")
        self.assertEqual(self.dashboard()["projects"][0]["metadata"],
                         dict(initial, editedBy=self.owner.email, editedAt=edit.created.isoformat()))
        self.login(self.a)
        self.send(403, action="edit_project", project=self.project.pk)
        meta = self.dashboard()["projects"][0]["metadata"]
        self.assertEqual(meta["editedAt"], edit.created.isoformat())
        self.assertNotIn("@", json.dumps(meta))
        self.assertNotEqual(meta["owner"], meta["editedBy"])
        self.login(self.b)
        self.assertEqual(self.dashboard()["projects"], [])

    def test_project_metadata_scope_and_history(self):
        self.send(**self.edit_data())
        edit = SchoolEvent.objects.latest("pk")
        SchoolEvent.objects.bulk_create([
            SchoolEvent(organization=self.org, actor=self.owner, action="reset", details={"project": self.project.pk})
            for _ in range(22)])
        SchoolEvent.objects.create(organization=self.org, actor=self.owner, action="edit_project",
                                   details={"project": self.project.pk + 100})
        self.login(self.owner)
        meta = self.dashboard()["projects"][0]["metadata"]
        self.assertEqual(meta["editedAt"], edit.created.isoformat())
        self.assertEqual(meta["editedBy"], self.teacher.email)
        self.send(action="configure", project=self.project.pk, epochs=4, blocks=2, channels=32,
                  template={"epochs": 3, "widths": [16], "activation": "ReLU"})
        self.assertEqual(self.dashboard()["projects"][0]["metadata"]["editedBy"], self.owner.email)
        self.login(self.teacher)
        self.send(action="archive", project=self.project.pk, archived=True)
        self.assertEqual(self.dashboard()["projects"][0]["metadata"]["editedBy"], self.teacher.email)

    def test_project_metadata_student_name_and_missing_owner(self):
        self.teacher.first_name = "Мария"
        self.teacher.save(update_fields=["first_name"])
        self.login(self.a)
        self.assertEqual(self.dashboard()["projects"][0]["metadata"]["owner"], "Мария")
        self.project.created_by = None
        self.project.save(update_fields=["created_by"])
        self.assertIsNone(self.dashboard()["projects"][0]["metadata"]["owner"])

    def test_archive_roundtrip(self):
        pk = self.project.pk
        task = Task.objects.create(project=self.project, data={"image": "example.png"})
        answer = Answer.objects.create(task=task, student=self.a, result=[{"type": "choices"}])
        folder = self.root / str(self.a.pk) / str(pk) / "job"
        folder.mkdir(parents=True)
        status = folder / "status.json"
        write(status, {"id": "job", "state": "running"})
        self.send(400, action="archive", project=pk, archived=True)
        write(status, {"id": "job", "state": "done"})
        self.send(action="archive", project=pk, archived=True)
        self.send(400, action="reset", project=pk, user=self.a.pk, run="job")
        self.send(400, action="configure", project=pk, epochs=5, blocks=2, channels=32,
                  template={"epochs": 3, "widths": [16], "activation": "ReLU"})
        self.login(self.a)
        self.assertEqual(self.dashboard()["projects"], [])
        self.send(404, action="answer", project=pk, task=task.pk, result=[])
        self.assertEqual(self.client.get(self.runs).status_code, 404)
        self.login(self.owner)
        self.send(action="archive", project=pk, archived=False)
        self.login(self.a)
        self.assertEqual(self.dashboard()["projects"][0]["done"], 1)
        self.assertEqual(Answer.objects.get(pk=answer.pk).result, answer.result)
        self.assertEqual(self.client.get(self.runs).json()["runs"][0]["state"], "done")

    def test_delete_project_guards(self):
        pk = self.project.pk
        body = dict(action="delete_project", project=pk, confirmation=self.project.title)
        self.send(403, **body)
        self.login(self.a)
        self.send(403, **body)
        self.login(self.owner)
        self.send(400, **body)
        self.send(action="archive", project=pk, archived=True)
        body["updatedAt"] = self.dashboard()["projects"][0]["updatedAt"]
        self.send(400, **body)
        Course.objects.get().groups.clear()
        self.send(400, **dict(body, confirmation="Wrong"))
        self.send(400, **dict(body, updatedAt="old"))
        task = Task.objects.create(project=self.project, data={"image": "example.png"})
        DatasetImage.objects.create(task=task, excluded=True)
        self.send(400, **body)
        task.delete()
        folder = self.root / "archive" / str(self.b.pk) / str(pk) / "job"
        folder.mkdir(parents=True)
        self.send(400, **body)
        folder.rmdir()
        self.send(**body)
        self.assertFalse(Course.objects.exists())
        self.assertFalse(type(self.project).objects.filter(pk=pk).exists())
        self.assertEqual(SchoolEvent.objects.get(action="delete_project").details["project"], pk)

    def test_schema_guard(self):
        pk = self.project.pk
        body = dict(action="configure", project=pk, kind=1, labels=["Vehicle"],
                    epochs=5, blocks=2, channels=32, template={"epochs": 3, "widths": [16], "activation": "ReLU"},
                    updatedAt=self.dashboard()["projects"][0]["updatedAt"])
        self.send(400, **dict(body, labels=["Car", "Car"]))
        self.send(**body)
        self.project.refresh_from_db()
        self.assertIn("RectangleLabels", self.project.label_config)
        self.assertEqual(Course.objects.get().template["task"], 1)
        self.send(400, **dict(body, labels=["Car"]))
        body["updatedAt"] = self.dashboard()["projects"][0]["updatedAt"]
        task = Task.objects.create(project=self.project, data={"image": "example.png"})
        DatasetImage.objects.create(task=task, excluded=True)
        Answer.objects.create(task=task, student=self.a, result=[{"type": "rectanglelabels"}])
        self.assertTrue(self.dashboard()["projects"][0]["schemaLocked"])
        self.send(400, **dict(body, labels=["Car"]))
        self.send(400, **dict(body, kind=0, labels=["Car", "Bus"]))
        self.send(**dict(body, epochs=6))
        self.assertEqual(Course.objects.get().labels, ["Vehicle"])

    def test_project_template_creates_independent_assignment(self):
        Task.objects.create(project=self.project, data={"image": "example.png"})
        source = self.dashboard()["projects"][0]
        fields = ("description", "kind", "labels", "epochs", "channels", "blocks", "smallSample", "imbalance")
        body = {key: source[key] for key in fields}
        body.update(action="create", title="Independent", students=[], groups=[],
                    template={k: v for k, v in source["template"].items() if k != "task"})
        self.send(**body)
        copy = next(p for p in self.dashboard()["projects"] if p["id"] != source["id"])
        for key in (*fields, "template"):
            self.assertEqual(copy[key], source[key])
        for key in ("tasks", "groups", "students", "progress"):
            self.assertEqual(copy[key], [])
        self.login(self.a)
        self.assertEqual([p["id"] for p in self.dashboard()["projects"]], [source["id"]])
        self.send(403, **body)

    def test_project_statistics_assignments(self):
        course = Course.objects.get(project=self.project)
        course.students.add(self.a, self.b)
        tasks = [Task.objects.create(project=self.project, data={"image": str(i)}) for i in range(3)]
        DatasetImage.objects.create(task=tasks[2], name="excluded", digest="a", size=1, excluded=True)
        for task in tasks:
            Answer.objects.create(task=task, student=self.a, result=[{"type": "choices"}])
        Answer.objects.create(task=tasks[0], student=self.teacher, result=[{"type": "choices"}])
        stats = self.dashboard()["projects"][0]["statistics"]
        self.assertEqual(stats, dict(images=2, students=2, classes=2, completed=2, total=4, active=0))
        self.login(self.owner)
        self.assertEqual(self.dashboard()["projects"][0]["statistics"], stats)
        self.login(self.a)
        self.assertNotIn("statistics", self.dashboard()["projects"][0])

    def test_project_statistics_active_and_empty(self):
        self.group.students.clear()
        for i, state in enumerate(("queued", "preparing", "running", "stopping", "done", "cancelled", "failed")):
            folder = self.root / str(i + 1) / str(self.project.pk) / "job"
            folder.mkdir(parents=True)
            write(folder / "status.json", {"id": "job", "state": state})
        other = self.root / "1" / str(self.project.pk + 1) / "job"
        other.mkdir(parents=True)
        write(other / "status.json", {"id": "job", "state": "running"})
        self.assertEqual(self.dashboard()["projects"][0]["statistics"],
                         dict(images=0, students=0, classes=2, completed=0, total=0, active=4))

    def test_edit_project_permissions(self):
        body = self.edit_data()
        self.login(self.a)
        self.send(403, **body)
        self.login(self.owner)
        self.send(action="role", user=self.b.pk, role="teacher")
        self.login(self.b)
        self.send(404, **body)
        self.login(self.teacher)
        self.send(action="archive", project=self.project.pk, archived=True)
        self.send(400, **body)
        self.project.refresh_from_db()
        self.assertEqual(self.project.title, "Shapes")

    def test_edit_project_validation(self):
        body = self.edit_data()
        for change in ({"title": "   "}, {"title": " ab "}, {"title": "X"*101}, {"title": "A\nBC"},
                       {"description": "d"*1501}, {"description": None}, {"description": "x\x00"},
                       {"title": 42}, {"kind": 2}, {"students": []}, {"updatedAt": None}):
            self.send(400, **dict(body, **change))
        self.send(**dict(body, title="X"*100, description="d"*1500))
        self.project.refresh_from_db()
        self.assertEqual(self.project.description, "d"*1500)

    def test_terminal_cancel_conflict(self):
        self.login(self.a)
        folder = self.root / str(self.a.pk) / str(self.project.pk) / "job"
        folder.mkdir(parents=True)
        path = folder / "status.json"
        for state in ("done", "cancelled", "failed"):
            with self.subTest(state=state):
                write(path, {"state": state, "id": "job", "events": [{"state": state, "at": 1}]})
                before = path.read_bytes()
                response = self.client.post(self.runs, {"cancel": "job"}, content_type="application/json")
                self.assertEqual(response.status_code, 409)
                self.assertEqual(path.read_bytes(), before)
                self.assertFalse((folder / "cancel").exists())

    def test_queue_scope_and_cancel(self):
        self.login(self.a)
        self.assertNotIn("queue", self.dashboard())
        folder = self.root / str(self.a.pk) / str(self.project.pk) / "job"
        folder.mkdir(parents=True)
        write(folder / "status.json", {"state": "queued", "id": "job"})
        response = self.client.post(self.runs, {"cancel": "job"}, content_type="application/json")
        self.assertEqual(response.json()["runs"][0]["state"], "cancelled")
        self.login(self.teacher)
        self.assertNotIn("queue", self.dashboard())
        self.login(self.owner)
        self.assertEqual(self.dashboard()["queue"]["queued"], 0)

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

    def test_shared_project_artifacts(self):
        self.send(action="group", group=self.group.pk, title="Test group", students=[self.a.pk, self.b.pk])
        self.login(self.a)
        folder = self.root / str(self.a.pk) / str(self.project.pk) / "sample"
        folder.mkdir(parents=True)
        write(folder / "status.json", {"state": "done", "id": "sample", "examples": True})
        write(folder / "examples.json", {"samples": []})
        (folder / "model.pt").write_bytes(b"test weights")
        download = self.runs + "?download=sample"
        examples = self.runs + "?examples=sample"
        learner = "&learner=" + str(self.a.pk)
        self.client.logout()
        self.login(self.a)
        first = self.client
        self.login(self.b)
        self.assertEqual(self.client.get(self.runs).json()["runs"], [])
        for url in (download, examples):
            self.assertEqual(self.client.get(url).status_code, 404)
            self.assertEqual(self.client.get(url + learner).status_code, 403)
        predict = self.runs + "?predict=sample"
        self.assertEqual(self.client.post(predict).status_code, 404)
        self.assertEqual(self.client.post(predict + learner).status_code, 403)
        self.assertFalse(list(folder.glob("query-*")))
        self.assertEqual(b"".join(first.get(download).streaming_content), b"test weights")
        self.assertEqual(first.get(examples).status_code, 200)
        self.login(self.teacher)
        self.assertEqual(b"".join(self.client.get(download + learner).streaming_content), b"test weights")

    def test_artifact_integrity(self):
        self.login(self.a)
        folder = self.root / str(self.a.pk) / str(self.project.pk) / "checked"
        folder.mkdir(parents=True)
        weights = folder / "model.pt"
        weights.write_bytes(b"weights")
        with weights.open("rb") as stream:
            info = artifact_info(stream)
        write(folder / "status.json", {"state": "done", "id": "checked", "examples": True, "artifact": info})
        url = self.runs + "?download=checked"
        self.assertEqual(b"".join(self.client.get(url).streaming_content), b"weights")
        weights.write_bytes(b"Weights")
        self.assertEqual(self.client.get(url).status_code, 409)
        weights.unlink()
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.get(self.runs + "?examples=checked").status_code, 404)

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


class DemoImportTest(TestCase):
    def test_existing_user_skips_demo_and_keeps_password(self):
        from visionlab.management.commands.visionlab_demo import initialize

        user = User.objects.create_user(email="existing@example.test", password=secrets.token_urlsafe(24))
        original = user.password
        with patch("visionlab.management.commands.visionlab_demo.read_dataset") as dataset:
            self.assertEqual(initialize(), {})
            dataset.assert_not_called()
        user.refresh_from_db()
        self.assertEqual(user.password, original)
        self.assertEqual(User.objects.count(), 1)
        self.assertFalse(Course.objects.exists())

    def test_bad_manifest_cannot_create_accounts(self):
        from django.core.management.base import CommandError
        from visionlab.management.commands.visionlab_demo import initialize

        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            (root / "annotations.json").write_text("[]", encoding="utf-8")
            with patch("visionlab.management.commands.visionlab_demo.ROOT", root):
                with self.assertRaises(CommandError):
                    initialize()
        self.assertFalse(User.objects.exists())
        self.assertFalse(Organization.objects.exists())
