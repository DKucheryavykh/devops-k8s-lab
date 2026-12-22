"""Fail closed on missing results; retain all findings in the original JSON."""

import json
import sys
from collections import Counter
from pathlib import Path


def evaluate(path):
    doc = json.loads(path.read_text())
    if not doc.get("Results"):
        raise SystemExit(f"No scan results in {path}")
    required = {
        "fs.json": {"app/requirements.txt"},
        "image.json": {"Python"},
        "config.json": {
            "Dockerfile",
            "chart.yaml",
            "kubernetes/rbac.yaml",
            "kubernetes/edge.yaml",
            "monitoring/edge.yaml",
        },
    }
    if not required.get(path.name, set()) <= {r["Target"] for r in doc["Results"]}:
        raise SystemExit(f"Incomplete results in {path}")
    if path.name == "image.json" and not any(r.get("Class") == "os-pkgs" for r in doc["Results"]):
        raise SystemExit("Missing OS scan")
    counts = Counter()
    blocked = 0
    for result in doc["Results"]:
        for v in result.get("Vulnerabilities", []):
            severity = v["Severity"]
            fixed = bool(v.get("FixedVersion"))
            counts[severity, "fix" if fixed else "no-fix"] += 1
            if severity == "CRITICAL" or (severity == "HIGH" and fixed):
                blocked += 1
                print("BLOCK", v["VulnerabilityID"], v["PkgName"], v.get("FixedVersion"))
        for m in result.get("Misconfigurations", []):
            counts[m["Severity"], "config"] += 1
            if m["Severity"] in {"HIGH", "CRITICAL"}:
                blocked += 1
                print("BLOCK", m["ID"], result["Target"])
    print(path.name, dict(counts), "blocked", blocked)
    return blocked


if __name__ == "__main__":
    if len(sys.argv) < 2 or sum(evaluate(Path(f)) for f in sys.argv[1:]):
        sys.exit(1)
