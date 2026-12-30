"""Exercise first launch in a fresh stack; never send credentials to CI logs."""
import json
import re
import secrets
import subprocess

from visionlab_ci import MANAGE, PYTHON, ROOT, ready, run


def main():
    stack = "visionlab-ci-" + secrets.token_hex(8)
    compose = ("docker", "compose", "-p", stack, "-f", "compose.visionlab.ci.yml")
    setup = (*compose, "exec", "-T", "-e", "LATEST_VERSION_CHECK=false", "-e", "COLLECT_ANALYTICS=false",
             "-e", "SENTRY_RATE=0", "app", PYTHON, MANAGE, "visionlab_demo")
    try:
        run(*compose, "up", "-d", "--no-build", "--pull", "never")
        host, port = run(*compose, "port", "nginx", "8085", capture=True).rsplit(":", 1)
        if host != "127.0.0.1" or not port.isdecimal() or int(port) <= 1024 or port in {"8080", "18080"}:
            raise RuntimeError("Not a disposable port")
        url = f"http://{host}:{port}/"
        ready(url)
        result = run(*setup, capture=True)
        accounts = dict(re.findall(r"^animals-(\w+)@example\.test  ([\w-]{24})\s*$", result, re.M))
        if set(accounts) != {"admin", "teacher", "student", "guest"} or len(set(accounts.values())) != 4:
            raise RuntimeError("Missing or repeated credentials")
        checks = ["node", "scripts/visionlab_demo_check.cjs", url]
        for mode in ("first", "restart"):
            if mode == "restart":
                run(*compose, "restart", "app")
                ready(url)
                second = run(*setup, capture=True)
                if "demo skipped" not in second or "@example.test" in second:
                    raise RuntimeError("Repeat setup must not create or expose accounts")
            subprocess.run([*checks, mode], input=json.dumps(accounts).encode(), cwd=ROOT, check=True)
    finally:
        run(*compose, "down", "--volumes", "--timeout", "10")


if __name__ == "__main__":
    main()
