"""Audit public dependencies from a VisionLab snapshot. Write only complete OSV reports."""
import json
import re
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1] / "licenses"


def request(path, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    req = Request("https://api.osv.dev/v1/" + path, data, {"Content-Type": "application/json"})
    for delay in (1, 3, 0):
        try:
            with urlopen(req, timeout=45) as response:
                return json.load(response)
        except OSError:
            if not delay:
                raise
            time.sleep(delay)


def lookup(rows):
    queries = []
    for env, name, version in rows:
        ecosystem = "npm" if env == "frontend" else "PyPI"
        if ecosystem == "PyPI":
            version = version.split("+")[0]
        queries.append({"package": {"ecosystem": ecosystem, "name": name}, "version": version})
    while queries:
        results = request("querybatch", {"queries": queries})["results"]
        pending = []
        for row, query, result in zip(rows, queries, results, strict=True):
            for vuln in result.get("vulns", []):
                yield row, vuln["id"]
            if result.get("next_page_token"):
                pending.append((row, dict(query, page_token=result["next_page_token"])))
        rows = [item[0] for item in pending]
        queries = [item[1] for item in pending]


def severity(key):
    if not re.fullmatch(r"[a-zA-Z0-9._-]+", key):
        raise ValueError(key)
    detail = request("vulns/" + key)
    return key, detail.get("database_specific", {}).get("severity") or "UNKNOWN"


def audit(snapshot):
    rows, skipped, unknown = [], [], []
    for env in ("app", "trainer", "frontend"):
        if not snapshot[env]:
            raise ValueError(env)
        for package in snapshot[env]:
            name = package["name"]
            row = (env, name, package["version"])
            if package.get("conflicts"):
                raise ValueError((row, package["conflicts"]))
            if package.get("license") in (None, "", "UNKNOWN"):
                unknown.append(row)
            private = name in ("label-studio", "@visionlab/owner-document") or (
                name.startswith("@humansignal/") and name != "@humansignal/audio-file-decoder"
            )
            (skipped if private else rows).append(row)
    hits = {}
    for start in range(0, len(rows), 200):
        for row, key in lookup(rows[start:start + 200]):
            hits.setdefault(row, set()).add(key)
    with ThreadPoolExecutor(5) as pool:
        levels = dict(pool.map(severity, sorted(set().union(*hits.values()))))
    return {
        "checked": len(rows), "skipped": skipped, "unknown_licenses": unknown,
        "unique_severity": dict(Counter(levels.values())),
        "advisories": levels,
        "matches": [dict(environment=e, name=n, version=v, ids=sorted(ids))
                    for (e, n, v), ids in sorted(hits.items())],
    }


if __name__ == "__main__":
    report = audit(json.loads((ROOT / "visionlab-components.json").read_text(encoding="utf8")))
    (ROOT / "visionlab-osv.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf8", newline="\n")
    print(report["checked"], report["unique_severity"], report["unknown_licenses"])
