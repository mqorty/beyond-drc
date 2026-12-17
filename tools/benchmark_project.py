#!/usr/bin/env python3
"""Run the project-level (CLI end-to-end) benchmark manifest.

Usage:
    python tools/benchmark_project.py [--manifest benchmark/project_manifest_v1.json] [--out out/benchmark_project]

Each case invokes the real CLI on the project with its own ``--params`` file,
reads report.json, and checks the pre-registered expectation for the target
rule (finding severity/channel, counterexample evaluated, or unknown text).
Before/after SHA256 of every project file must match (read-only guarantee).
The manifest is hashed and recorded with the result summary.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts" / "beyond_drc.py"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _project_hashes(project: Path) -> dict:
    root = project.parent if project.suffix == ".eprj3" else project
    return {
        p.relative_to(root).as_posix(): _sha(p)
        for p in sorted(root.rglob("*")) if p.is_file()
    }


def run_case(case: dict, project: Path, out_root: Path) -> dict:
    work = out_root / case["id"]
    work.mkdir(parents=True, exist_ok=True)
    params_display = None
    if case.get("params") is not None:
        params_path = work / "params.json"
        params_path.write_text(json.dumps(case["params"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
        params_display = params_path.as_posix()
    cmd = [sys.executable, str(CLI), "review", project.as_posix()]
    if params_display:
        cmd += ["--params", params_display]
    cmd += ["--out", (work / "review").as_posix()]
    proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8")
    if proc.returncode != 0:
        return {"id": case["id"], "pass": False, "error": proc.stdout.strip() or proc.stderr.strip()}
    report = json.loads((work / "review" / "report.json").read_text(encoding="utf-8"))
    exp = case["expected"]
    rule = exp["rule"]
    findings = [f for f in report["findings"] if f["rule"] == rule]
    unknown_about = [u for u in report["unknowns"] if u["about"] == rule]
    run = next(r for r in report["rule_runs"] if r["rule"] == rule)
    ok = True
    reasons = []
    if exp.get("finding"):
        match = [
            f for f in findings
            if f["severity"] == exp.get("severity") and f["channel"] == exp.get("channel")
            and (not exp.get("claim_contains") or exp["claim_contains"] in f["claim"])
        ]
        if not match:
            ok = False
            reasons.append(f"expected finding {exp} not matched: {[(f['severity'], f['channel'], f['claim'][:60]) for f in findings]}")
    else:
        if findings:
            ok = False
            reasons.append(f"unexpected findings: {[f['claim'][:80] for f in findings]}")
        if exp.get("unknown_contains"):
            if not any(exp["unknown_contains"] in u["missing"] for u in unknown_about):
                ok = False
                reasons.append(f"unknown containing {exp['unknown_contains']!r} not found: {[u['missing'][:80] for u in unknown_about]}")
        elif run["status"] not in ("evaluated", "evaluated_with_unknowns"):
            ok = False
            reasons.append(f"counterexample target rule was not evaluated (status={run['status']})")
    return {
        "id": case["id"], "capability": case["capability"], "kind": case["kind"], "pass": ok,
        "reasons": reasons, "target_rule": rule, "rule_status": run["status"],
        "verdict": report["summary"]["verdict"],
        "counts": report["summary"]["counts"],
        "target_findings": [(f["severity"], f["channel"], f["claim"]) for f in findings],
        "target_unknowns": [u["missing"] for u in unknown_about],
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", default="benchmark/project_manifest_v1.json")
    parser.add_argument("--out", default="out/benchmark_project")
    args = parser.parse_args(argv)
    manifest_path = Path(args.manifest)
    if not manifest_path.is_absolute():
        manifest_path = ROOT / manifest_path
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    project = Path(manifest["project"])
    if not project.is_absolute():
        project = ROOT / project
    out_root = Path(args.out)
    if not out_root.is_absolute():
        out_root = ROOT / out_root
    out_root.mkdir(parents=True, exist_ok=True)
    before = _project_hashes(project)
    results = [run_case(case, project, out_root) for case in manifest["cases"]]
    after = _project_hashes(project)
    passed = sum(1 for r in results if r["pass"])
    by_kind = {}
    for kind in ("violation", "counterexample", "unknown"):
        subset = [r for r in results if r["kind"] == kind]
        by_kind[kind] = {"total": len(subset), "passed": sum(1 for r in subset if r["pass"])}
    summary = {
        "suite": manifest.get("name"),
        "cases": len(results),
        "passed": passed,
        "failed": len(results) - passed,
        "by_kind": by_kind,
        "manifest_sha256": _sha(manifest_path),
        "project_hashes_unchanged": before == after,
        "project_sha256": hashlib.sha256(json.dumps(before, sort_keys=True).encode("utf-8")).hexdigest(),
        "scope_note": manifest.get("scope_note"),
    }
    payload = {"summary": summary, "results": results}
    (out_root / "results.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    for r in results:
        if not r["pass"]:
            print("FAILED:", json.dumps(r, ensure_ascii=False), file=sys.stderr)
    return 0 if passed == len(results) and before == after else 1


if __name__ == "__main__":
    raise SystemExit(main())
