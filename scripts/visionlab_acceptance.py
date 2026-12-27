"""Run AT-01..20 against disposable local images. No access to existing projects."""
import os
import secrets
import subprocess

from visionlab_ci import MANAGE, PYTHON, ROOT, ready, run


def migration(compose, app):
    db = run(*compose, "ps", "-q", "db", capture=True)
    api = run(*compose, "ps", "-q", "app", capture=True)
    run(*compose, "exec", "-T", "db", "createdb", "-U", "postgres", "vl_migration_test")
    dump = subprocess.check_output([*compose, "exec", "-T", "db", "pg_dump", "-U", "postgres", "-Fc", "postgres"],
                                   cwd=ROOT)
    run(*compose, "exec", "-T", "db", "pg_restore", "-U", "postgres", "--exit-on-error",
        "-d", "vl_migration_test", source=dump)
    run("docker", "run", "--rm", "-i", "--network", "container:" + db, "--volumes-from", api + ":ro",
        "-e", "DJANGO_DB=postgresql", "-e", "POSTGRE_HOST=127.0.0.1", "-e", "POSTGRE_PORT=5432",
        "-e", "POSTGRE_USER=postgres", "-e", "POSTGRE_NAME=vl_migration_test", "-e", "VISIONLAB_CLASSROOM=1",
        "-e", "LATEST_VERSION_CHECK=false", "-e", "COLLECT_ANALYTICS=false", "-e", "SENTRY_RATE=0",
        "-e", "LOG_DIR=/tmp/log",
        "--entrypoint", PYTHON, app, MANAGE, "shell", "-c", "exec(__import__('sys').stdin.read())",
        source=(ROOT / "scripts/visionlab_migration_check.py").read_bytes())
    print("AT-19 PASS", flush=True)


def main():
    stack = "visionlab-ci-" + secrets.token_hex(8)
    compose = ("docker", "compose", "-p", stack, "-f", "compose.visionlab.ci.yml")
    app = os.environ["CI_APP_IMAGE"]
    for image in (app, os.environ["CI_TRAINER_IMAGE"]):
        print(image, run("docker", "image", "inspect", "--format", "{{.Id}}", image, capture=True), flush=True)
    try:
        run(*compose, "up", "-d", "--no-build", "--pull", "missing")
        address = run(*compose, "port", "nginx", "8085", capture=True)
        host, port = address.rsplit(":", 1)
        if host != "127.0.0.1" or not port.isdecimal() or port in ("8080", "18080"):
            raise ValueError(address)
        url = f"http://127.0.0.1:{port}/"
        ready(url)
        os.environ.update(VISIONLAB_QA_PASSWORD=secrets.token_urlsafe(24), VISIONLAB_TEST_PROJECT=stack,
                          VISIONLAB_CI_PORT=port)
        seed = (ROOT / "scripts/visionlab_ci_seed.py").read_text(encoding="utf8")
        seed += """
org = Organization.objects.get(created_by__email='adminqa@example.test')
other = User.objects.create_user(email='second@example.test', password=os.environ['VISIONLAB_QA_PASSWORD'],
                                 active_organization=org)
org.add_user(other)
"""
        run(*compose, "exec", "-T", "-e", "VISIONLAB_QA_PASSWORD", "-e", "VISIONLAB_TEST_PROJECT",
            "app", PYTHON, MANAGE, "shell", "-c", "exec(__import__('sys').stdin.read())",
            source=seed.encode("utf8"))
        try:
            run("node", "scripts/visionlab_acceptance.cjs")
        finally:
            migration(compose, app)
        ready(url)
        # A local project alone cannot attest to a clean host.
        hosted = os.getenv("GITHUB_ACTIONS") == "true" and os.getenv("RUNNER_ENVIRONMENT") == "github-hosted"
        print("AT-20", "PASS github-hosted" if hosted else "PARTIAL fresh-compose",
              stack, os.getenv("GITHUB_SHA", "local"), flush=True)
    finally:
        run(*compose, "down", "--volumes", "--timeout", "10")


if __name__ == "__main__":
    main()
