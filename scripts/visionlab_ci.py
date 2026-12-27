"""Exercise the release images in a unique, temporary Compose project."""
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time
from urllib.request import ProxyHandler, build_opener

ROOT = Path(__file__).resolve().parents[1]
PYTHON = "/label-studio/.venv/bin/python"
MANAGE = "/label-studio/label_studio/manage.py"


def run(*args, capture=False, source=None):
    result = subprocess.run(args, cwd=ROOT, check=True, input=source, stdout=subprocess.PIPE if capture else None)
    if capture:
        return result.stdout.decode("utf8").strip()


def ready(url):
    client = build_opener(ProxyHandler({}))
    for _ in range(90):
        try:
            with client.open(url + "visionlab/ready/?trainer=1", timeout=4) as response:
                data = json.load(response)
                if data.get("trainer") and data.get("ready"):
                    return
        except (OSError, ValueError):
            pass
        time.sleep(2)
    raise RuntimeError("API and trainer did not become ready")


def main():
    stack = "visionlab-ci-" + secrets.token_hex(8)
    app = os.environ["CI_APP_IMAGE"]
    trainer = os.environ["CI_TRAINER_IMAGE"]
    compose = ("docker", "compose", "-p", stack, "-f", "compose.visionlab.ci.yml")
    run(*compose, "config", "--quiet")
    run(sys.executable, "scripts/test_visionlab_audit.py")
    run(sys.executable, "scripts/visionlab_openapi.py")
    run("node", "--check", "scripts/visionlab_ui.cjs")
    offline = ("docker", "run", "--rm", "--pull", "never", "--network", "none")
    for suite in ("check_dispatch.py", "check_training.py"):
        run(*offline, trainer, "python", suite, "-v")
    run(*offline, "-i", "--entrypoint", PYTHON, app, "-",
        source=(ROOT / "scripts/visionlab_bundle.py").read_bytes())
    common = ("-e", "LATEST_VERSION_CHECK=false", "-e", "COLLECT_ANALYTICS=false", "-e", "SENTRY_RATE=0",
              "-e", "LABEL_STUDIO_BASE_DATA_DIR=/tmp/visionlab-test", "-e", "LOG_DIR=/tmp/visionlab-logs",
              "-e", "PYTHONPATH=/label-studio/label_studio", "--entrypoint", PYTHON, app, MANAGE,
              "test", "visionlab.tests", "visionlab.test_quality", "--noinput", "-v", "1")
    run(*offline, "-e", "DJANGO_DB=sqlite", *common)
    try:
        run(*compose, "up", "-d", "--no-build", "--pull", "missing")
        address = run(*compose, "port", "nginx", "8085", capture=True)
        host, port = address.rsplit(":", 1)
        if host != "127.0.0.1" or not port.isdecimal():
            raise ValueError(address)
        url = f"http://127.0.0.1:{port}/"
        print("Temporary deployment", stack, url, flush=True)
        ready(url)
        run("docker", "run", "--rm", "--network", stack + "_default", "-e", "DJANGO_DB=postgresql",
            "-e", "POSTGRE_HOST=db", "-e", "POSTGRE_NAME=postgres", "-e", "POSTGRE_USER=postgres",
            "-e", "POSTGRE_PORT=5432", *common)
        shell = (*compose, "exec", "-T", "app", PYTHON, MANAGE)
        run(*shell, "migrate", "--check")
        os.environ.update(VISIONLAB_QA_PASSWORD=secrets.token_urlsafe(24), VISIONLAB_TEST_PROJECT=stack,
                          VISIONLAB_CI_PORT=port)
        run(*compose, "exec", "-T", "-e", "VISIONLAB_QA_PASSWORD", "-e", "VISIONLAB_TEST_PROJECT",
            "app", PYTHON, MANAGE, "shell", "-c", "exec(__import__('sys').stdin.read())",
            source=(ROOT / "scripts/visionlab_ci_seed.py").read_bytes())
        run(*compose, "restart", "app")
        ready(url)
        contract = (ROOT / "docs/visionlab/openapi.json").read_text(encoding="utf8")
        checker = (ROOT / "scripts/visionlab_openapi.py").read_text(encoding="utf8")
        run(*compose, "exec", "-T", "-e", "VISIONLAB_QA_PASSWORD", "app", PYTHON, MANAGE,
            "shell", "-c", "exec(__import__('sys').stdin.read())",
            source=('__name__ = "contract"\n' + checker + "\ncheck_live(json.loads(" + repr(contract) + "))").encode("utf8"))
        run("node", "scripts/visionlab_ui.cjs")
        ready(url)
    finally:
        run(*compose, "down", "--volumes", "--timeout", "10")
    print("VisionLab regression passed", flush=True)


if __name__ == "__main__":
    main()
