#!/usr/bin/env python3
"""Reproduce the public case and compare the stable parts with expected.json.

Run from the repository root:
    python examples/public-case/reproduce.py
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CLI = ROOT / "scripts" / "beyond_drc.py"


def main() -> int:
    expected = json.loads((HERE / "expected.json").read_text(encoding="utf-8"))
    out_dir = ROOT / "out" / "public-case-reproduce"
    bundled = HERE / "AD5941-EIS"
    project = "examples/public-case/AD5941-EIS" if bundled.is_dir() else "tests/fixtures/AD5941-EIS"
    cmd = [
        sys.executable, str(CLI), "review", project,
        "--params", "examples/public-case/intent.json", "--out", str(out_dir),
    ]
    proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8")
    if proc.returncode != 0:
        print(proc.stdout)
        print(proc.stderr, file=sys.stderr)
        return proc.returncode
    report = json.loads((out_dir / "report.json").read_text(encoding="utf-8"))
    actual = {
        "verdict": report["summary"]["verdict"],
        "counts": report["summary"]["counts"],
        "coverage": {k: report["summary"]["coverage"][k] for k in expected["coverage"]},
        "rule_runs": [
            {"rule": x["rule"], "findings": x["findings"], "unknowns": x["unknowns"], "status": x["status"]}
            for x in report["rule_runs"]
        ],
        "findings": [
            {"rule": f["rule"], "severity": f["severity"], "channel": f["channel"], "claim": f["claim"]}
            for f in report["findings"]
        ],
        "unknown_about": [u["about"] for u in report["unknowns"]],
    }
    mismatches = [k for k in actual if actual[k] != expected[k]]
    if mismatches:
        print("MISMATCH:", ", ".join(mismatches))
        for key in mismatches:
            print(f"--- {key}\nexpected: {json.dumps(expected[key], ensure_ascii=False)}")
            print(f"actual:   {json.dumps(actual[key], ensure_ascii=False)}")
        return 1
    print(
        f"OK: verdict={actual['verdict']} findings={actual['counts']['findings']} "
        f"unknowns={actual['counts']['unknowns']} -> {out_dir}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
