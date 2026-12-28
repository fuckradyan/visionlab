"""Read the packaged inventory and Vite maps inside the application container."""
import json
from pathlib import Path

ROOT = Path("/label-studio")


def read(name):
    return json.loads((ROOT / "licenses" / name).read_text(encoding="utf8"))


def check():
    inventory = read("visionlab-components.json")
    if inventory["frontend"] != read("frontend.json"):
        raise ValueError("The installed frontend differs from the audited inventory")
    notices = read("frontend-notices.json")
    covered = {(row["name"], row["version"]) for row in notices if row["text"].strip()}
    if not any(name == "@humansignal/audio-file-decoder" for name, _ in covered):
        raise ValueError("Missing audio-file-decoder license")
    print("Notice files:", len(notices), "packages with text:", len(covered))
    maps = list((ROOT / "web/dist").rglob("*.js.map"))
    sources = set()
    for path in maps:
        sources.update(json.loads(path.read_text(encoding="utf8")).get("sources", []))
    if not any("/node_modules/" in source for source in sources):
        raise ValueError("No package paths in Vite source maps")
    print("Maps:", len(maps), "source paths:", len(sources))
    report = read("visionlab-osv.json")
    if report["unknown_licenses"] or any(v in {"HIGH", "CRITICAL"} for v in report["advisories"].values()):
        raise ValueError("Review high severity advisories or missing licenses before deployment")
    if ("react-konva-utils", "1.1.3") not in covered:
        raise ValueError("Portal license missing")
    if any(p["name"] == "get-document" for p in inventory["frontend"]):
        raise ValueError("Unlicensed upstream package installed")
    names = {r["name"] for r in report["matches"] if r["environment"] == "frontend"}
    names.update(n for env, n, _ in report["unknown_licenses"] if env == "frontend")
    for name in sorted(names):
        prefix = f"/node_modules/{name}/"
        paths = {source.split(prefix)[0] + prefix for source in sources if prefix in source}
        for path in sorted(paths):
            print(name, path)


if __name__ == "__main__":
    check()
