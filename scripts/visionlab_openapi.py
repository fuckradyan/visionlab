"""Validate the VisionLab OpenAPI contract against source routes and live CI responses."""
import ast
import json
import re
from pathlib import Path


def check_sources(schema):
    routes = {}
    root = Path(__file__).resolve().parents[1] / "label_studio"
    for call in ast.walk(ast.parse((root / "core/urls.py").read_text(encoding="utf8"))):
        if not isinstance(call, ast.Call) or getattr(call.func, "id", None) != "path":
            continue
        name = getattr(call.args[0], "value", "")
        if isinstance(name, str) and name.startswith("visionlab/"):
            path = "/" + re.sub(r"<int:(\w+)>", r"{\1}", name)
            function = ast.unparse(call.args[1]).split(".")[-1]
            module = "school" if function in ("school", "image") else "views"
            tree = ast.parse((root / f"visionlab/{module}.py").read_text(encoding="utf8"))
            view = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == function)
            methods = next(d for d in view.decorator_list if isinstance(d, ast.Call)
                           and getattr(d.func, "id", None) == "require_http_methods")
            routes[path] = sorted(m.lower() for m in ast.literal_eval(methods.args[0]))
    expected = {p: sorted(ops) for p, ops in schema["paths"].items()}
    if not routes or routes != expected:
        raise ValueError((routes, expected))
    print("OpenAPI routes OK", routes)


def check_live(schema):
    import os
    from django.conf import settings
    from django.test import Client
    from django.urls import reverse
    from jsonschema import Draft4Validator

    schemas = schema["components"]["schemas"]
    def validate(name, payload):
        Draft4Validator({"components": schema["components"], "$ref": "#/components/schemas/" + name}).validate(payload)

    def verify(response, model, code=200):
        if response.status_code != code:
            raise ValueError((response.status_code, model))
        body = response.json()
        validate(model, body)
        return body

    client = Client(enforce_csrf_checks=True, HTTP_HOST="localhost")
    verify(client.get("/visionlab/ready/?trainer=1"), "Ready")
    school = "/visionlab/school/"
    for account, role in (("adminqa", "admin"), ("tutor", "teacher"), ("anna", "student")):
        client = Client(enforce_csrf_checks=True, HTTP_HOST="localhost")
        login = reverse("user-login")
        client.get(login)
        client.post(login, {"email": account + "@example.test", "password": os.environ["VISIONLAB_QA_PASSWORD"],
                            "csrfmiddlewaretoken": client.cookies[settings.CSRF_COOKIE_NAME].value})
        client.defaults[settings.CSRF_HEADER_NAME] = client.cookies[settings.CSRF_COOKIE_NAME].value
        data = verify(client.get(school), "Dashboard")
        if data["role"] != role or len(data["projects"]) != 3:
            raise ValueError("Unexpected CI fixtures")
        page = verify(client.get(school, {"page": 1, "pageSize": 1}), "Dashboard")
        validate("Pagination", page["pagination"])
        if page["pagination"]["total"] != len(data["projects"]) or len(page["projects"]) != 1:
            raise ValueError("Invalid page")
        verify(client.get(school, {"pageSize": 101}), "Error", 400)
        for project in data["projects"]:
            pk = project["id"]
            task = project["tasks"][0]
            if role != "student":
                verify(client.get(school, {"project": pk, "files": 1}), "Files")
                continue
            answers = verify(client.get(school, {"project": pk}), "Answers")
            verify(client.get(school, {"project": pk, "quality": 1}), "Quality")
            image = client.get(f"{school}{pk}/images/{task}/")
            if image.status_code != 200 or not image["Content-Type"].startswith("image/"):
                raise ValueError("Image contract mismatch")
            image.close()
            body = {"action": "answer", "project": pk, "task": task, "result": answers["answers"][str(task)]}
            validate("Command", body)
            verify(client.post(school, body, content_type="application/json"), "Result")
            runs = f"/visionlab/projects/{pk}/experiments/"
            verify(client.get(runs), "Runs")
            verify(client.post(runs, {"cancel": "missing"}, content_type="application/json"), "Error", 409)
    print("OpenAPI live responses OK")


if __name__ == "__main__":
    check_sources(json.loads((Path(__file__).resolve().parents[1] / "docs/visionlab/openapi.json").read_text("utf8")))
