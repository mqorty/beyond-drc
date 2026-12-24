#!/usr/bin/env python3
"""Reproduce the public case and compare the stable parts with expected.json.

Run from the repository root:
    python examples/public-case/reproduce.py

Stage 1 keeps the handwritten --params compatibility check.  Stage 2 runs the
end-to-end intent --requirements flow with a demo MISO pull-up requirement
(not a real datasheet/designer requirement); the automated yes/skip answers are
test controls for reproducibility, not a claim that a designer confirmed this
board.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CLI = ROOT / "scripts" / "beyond_drc.py"


def _run(*args):
    return subprocess.run(
        [sys.executable, str(CLI), *args],
        cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8",
    )


def _requirements_flow(project: str, out_dir: Path) -> int:
    """End-to-end intent --requirements demonstration (demo requirement only)."""
    req_file = "examples/public-case/requirements.json"
    flow = out_dir / "requirements-flow"
    desc = flow / "describe"
    proc = _run("describe", project, "--out", str(desc))
    if proc.returncode != 0:
        print(proc.stdout)
        print(proc.stderr, file=sys.stderr)
        return proc.returncode
    bf = json.loads((desc / "board_function.json").read_text(encoding="utf-8"))
    # test control answer set (all yes) only to reach a confirmed hypothesis
    confirm_answers = {
        "schema_version": "1.0",
        "project": {"digest": bf["project"]["digest"]},
        "hypothesis_revision": bf["hypothesis_revision"],
        "answers": {q["id"]: {"answer": "yes"} for q in bf["questions"]},
    }
    ans_path = flow / "confirm_answers.json"
    ans_path.write_text(json.dumps(confirm_answers, ensure_ascii=False), encoding="utf-8")
    proc = _run("confirm", str(desc / "board_function.json"),
                "--answers", str(ans_path), "--out", str(desc))
    if proc.returncode != 0:
        print(proc.stdout)
        print(proc.stderr, file=sys.stderr)
        return proc.returncode
    confirmed = desc / "board_function.confirmed.json"

    draft_dir = flow / "intent-draft"
    proc = _run("intent", project, "--board-function", str(confirmed),
                "--requirements", req_file, "--out", str(draft_dir))
    if proc.returncode != 0:
        print(proc.stdout)
        print(proc.stderr, file=sys.stderr)
        return proc.returncode
    template = json.loads(
        (draft_dir / "intent.answers.template.json").read_text(encoding="utf-8")
    )
    skip_answers = {
        "schema_version": "1.0",
        "project": template["project"],
        "board_function": template["board_function"],
        "requirements_digest": template["requirements_digest"],
        "requirements_snapshot": template["requirements_snapshot"],
        "answers": {qid: {"skip": True} for qid in template["answers"]},
    }
    skip_path = flow / "intent_answers.json"
    skip_path.write_text(json.dumps(skip_answers, ensure_ascii=False), encoding="utf-8")
    intent_dir = flow / "intent"
    proc = _run("intent", project, "--board-function", str(confirmed),
                "--requirements", req_file, "--answers", str(skip_path),
                "--out", str(intent_dir))
    if proc.returncode != 0:
        print(proc.stdout)
        print(proc.stderr, file=sys.stderr)
        return proc.returncode
    review_dir = flow / "review"
    proc = _run("review", project, "--board-function", str(confirmed),
                "--params", str(intent_dir / "intent.json"), "--out", str(review_dir))
    if proc.returncode != 0:
        print(proc.stdout)
        print(proc.stderr, file=sys.stderr)
        return proc.returncode
    report = json.loads((review_dir / "report.json").read_text(encoding="utf-8"))
    req = report["summary"]["requirements"]
    item = req["sections"]["pullups"]["items"][0]
    intent = json.loads((intent_dir / "intent.json").read_text(encoding="utf-8"))
    problems = []
    if (req["required_declared"], req["required_assessed"], req["required_violated"]) != (1, 1, 1):
        problems.append("requirement counts")
    if req["observed_declarations"] != 3:
        problems.append("observed count")
    if item.get("net") != "MISO" or item.get("requirement_id") != "REQ:PULLUP:MISO->IOVDD":
        problems.append("requirement identity")
    if not item.get("finding_ids") or not item.get("evidence_ids"):
        problems.append("item links")
    if "demo_spec" != item.get("source") or "演示要求" not in (item.get("quote") or ""):
        problems.append("quote/source")
    if intent.get("_generated", {}).get("requirements_digest") != template.get("requirements_digest"):
        problems.append("requirement digest binding")
    if report["meta"]["input"]["params"]["provenance"]["verified"] is not True:
        problems.append("provenance")
    if problems:
        print("REQUIREMENTS FLOW MISMATCH: " + ", ".join(problems))
        print(json.dumps({"requirements": req, "item": item}, ensure_ascii=False, indent=2))
        return 1
    print(
        "OK: intent --requirements demo -> required 1/1 violated, observed 3 "
        f"(demo MISO requirement only) -> {flow}"
    )
    return 0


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
    return _requirements_flow(project, out_dir)


if __name__ == "__main__":
    raise SystemExit(main())
