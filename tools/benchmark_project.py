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
sys.path.insert(0, str(ROOT / "scripts"))
from bdrc.io_guard import ensure_output_safe  # noqa: E402


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _project_hashes(project: Path) -> dict:
    root = project.parent if project.suffix == ".eprj3" else project
    return {
        p.relative_to(root).as_posix(): _sha(p)
        for p in sorted(root.rglob("*")) if p.is_file()
    }


def resolve_project(value: str, local_projects_root: Path | None) -> Path | None:
    if value.startswith("local:"):
        if local_projects_root is None:
            return None
        return local_projects_root / value[len("local:"):]
    path = Path(value)
    return path if path.is_absolute() else ROOT / path


def run_case(case: dict, default_project: str, out_root: Path, local_projects_root: Path | None) -> dict:
    project_value = case.get("project") or default_project
    target_rule = case.get("expected", {}).get("rule", "")
    project = resolve_project(project_value, local_projects_root)
    if project is None or not project.exists():
        reason = (
            f"local project not available: {project_value}"
            if project_value.startswith("local:")
            else f"project not found: {project_value}"
        )
        return {
            "id": case["id"], "capability": case.get("capability"), "kind": case.get("kind"),
            "target_rule": target_rule, "skipped": True, "pass": True,
            "skip_reason": reason, "reasons": [reason],
        }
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
    if case.get("datasheet"):
        ds_path = Path(case["datasheet"])
        if not ds_path.is_absolute():
            ds_path = ROOT / ds_path
        cmd += ["--datasheet", ds_path.as_posix()]
    cmd += ["--out", (work / "review").as_posix()]
    proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8")
    if proc.returncode != 0:
        error = proc.stdout.strip() or proc.stderr.strip()
        return {
            "id": case["id"], "capability": case.get("capability"), "kind": case.get("kind"),
            "target_rule": target_rule, "pass": False, "reasons": [f"CLI failed: {error}"], "error": error,
        }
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
            reasons.append(
                f"expected finding {exp} not matched: "
                f"{[(f['severity'], f['channel'], f['claim'][:60]) for f in findings]}"
            )
        elif len(match) != len(findings):
            ok = False
            reasons.append(
                f"unexpected extra findings for target rule {rule}: "
                f"{[(f['severity'], f['channel'], f['claim'][:60]) for f in findings if f not in match]}"
            )
    else:
        if findings:
            ok = False
            reasons.append(f"unexpected findings: {[f['claim'][:80] for f in findings]}")
        if exp.get("unknown_contains"):
            if not any(exp["unknown_contains"] in u["missing"] for u in unknown_about):
                ok = False
                reasons.append(
                    f"unknown containing {exp['unknown_contains']!r} not found: "
                    f"{[u['missing'][:80] for u in unknown_about]}"
                )
        elif run["status"] not in ("evaluated", "evaluated_with_unknowns"):
            ok = False
            reasons.append(f"counterexample target rule was not evaluated (status={run['status']})")
    return {
        "id": case["id"], "capability": case.get("capability"), "kind": case.get("kind"), "pass": ok,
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
    parser.add_argument("--local-projects-root", default=None,
                        help="root folder for local: projects (default: env BDCR_LOCAL_PROJECTS or ~/Documents/LCEDA-Pro/projects)")
    args = parser.parse_args(argv)
    import os
    local_root = args.local_projects_root or os.environ.get("BDCR_LOCAL_PROJECTS") or (Path.home() / "Documents" / "LCEDA-Pro" / "projects")
    local_root = Path(local_root)
    if not local_root.exists():
        local_root = None
    manifest_path = Path(args.manifest)
    if not manifest_path.is_absolute():
        manifest_path = ROOT / manifest_path
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    default_project = manifest.get("project", "tests/fixtures/AD5941-EIS")
    out_root = Path(args.out)
    if not out_root.is_absolute():
        out_root = ROOT / out_root
    project_paths = {}
    for case in manifest["cases"]:
        value = case.get("project") or default_project
        path = resolve_project(value, local_root)
        if path is not None and path.exists():
            project_paths[str(path.resolve())] = path
    for path in project_paths.values():
        try:
            ensure_output_safe(path, out_root, ("results.json",))
        except ValueError as exc:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
            return 2
    out_root.mkdir(parents=True, exist_ok=True)
    before = {key: _project_hashes(path) for key, path in project_paths.items()}
    results = [run_case(case, default_project, out_root, local_root) for case in manifest["cases"]]
    after = {key: _project_hashes(path) for key, path in project_paths.items()}
    passed = sum(1 for r in results if r["pass"] and not r.get("skipped"))
    skipped = sum(1 for r in results if r.get("skipped"))
    by_kind = {}
    for kind in ("violation", "counterexample", "unknown"):
        subset = [r for r in results if r["kind"] == kind]
        by_kind[kind] = {
            "total": len(subset),
            "passed": sum(1 for r in subset if r["pass"] and not r.get("skipped")),
            "skipped": sum(1 for r in subset if r.get("skipped")),
        }
    summary = {
        "suite": manifest.get("name"),
        "registered": len(results),
        "executed": len(results) - skipped,
        "cases": len(results),
        "passed": passed,
        "failed": sum(1 for r in results if not r["pass"] and not r.get("skipped")),
        "skipped": skipped,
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
    return 0 if passed == len(results) - skipped and before == after else 1


if __name__ == "__main__":
    raise SystemExit(main())
