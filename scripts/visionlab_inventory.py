"""Print a deterministic inventory of installed Python packages without importing them."""
from importlib.metadata import distributions
import json
import re

try:
    from packaging.requirements import Requirement
    from packaging.utils import canonicalize_name
except ImportError:  # Minimal trainer image ships packaging through pip.
    from pip._vendor.packaging.requirements import Requirement
    from pip._vendor.packaging.utils import canonicalize_name


def inventory():
    packages = list(distributions())
    installed = {canonicalize_name(p.name): p.version for p in packages}
    rows = []
    for package in packages:
        meta = package.metadata
        license_id = meta.get("License-Expression") or meta.get("License")
        if not license_id or len(license_id) > 160 or license_id.strip().lower() == "unknown":
            license_id = " OR ".join(c.split(" :: ")[-1] for c in meta.get_all("Classifier", [])
                                    if c.startswith("License :: ") and c.count(" :: ") > 1)
        if not license_id:
            for file in package.files or []:
                if str(file).endswith(".dist-info/licenses/LICENSE"):
                    text = " ".join(file.locate().read_text(encoding="utf8", errors="replace").split())
                    if text.startswith("Apache License Version 2.0, January 2004"):
                        license_id = "Apache-2.0"
        issues = []
        for spec in package.requires or []:
            req = Requirement(spec)
            if req.marker and not req.marker.evaluate({"extra": ""}):
                continue
            version = installed.get(canonicalize_name(req.name))
            if version is None or not req.specifier.contains(version, prereleases=True):
                issues.append(f"{req.name}{req.specifier} (installed: {version})")
        rows.append(dict(name=package.name, version=package.version,
                         license=re.sub(r"\s+", " ", license_id or "UNKNOWN"), conflicts=issues))
    return sorted(rows, key=lambda row: row["name"].lower())


if __name__ == "__main__":
    print(json.dumps(inventory(), indent=2))

