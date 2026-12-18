#!/usr/bin/env python3
"""Run the public minimal-fact replay benchmark (no local projects needed).

Usage:
    python tools/benchmark_replay.py [--manifest benchmark/replay_manifest_v1.json] [--out out/benchmark_replay]

Every case is a small hand-written facts dictionary plus an official public
datasheet-facts JSON from benchmark/. The runner loads the datasheet through
the production loader and invokes the target rule function directly, checking
the pre-registered severity/channel/claim or unknown reason. It is a public
replay of rule semantics, not a board-level test or independent blind test.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from bdrc.datasheet import load_datasheet  # noqa: E402
from bdrc import rules as rules_mod  # noqa: E402


def build_facts(case: dict) -> dict:
    datasheet = load_datasheet(ROOT / case["datasheet"]) if case.get("datasheet") else None
    return {
        "project": {"pcb_files": ["pcb/PCB1.epcb2"], "stats": {
            "components": len(case.get("components") or []), "nets": len(case.get("nets") or {})}},
        "components": case.get("components") or [],
        "nets": case.get("nets") or {},
        "geometry": case.get("geometry") or {},
        "_datasheet": datasheet,
    }


def run_case(case: dict) -> dict:
    func = getattr(rules_mod, case["function"])
    hits, unknowns = func(build_facts(case), case.get("params") or {})
    exp = case["expected"]
    rule = exp["rule"]
    rule_hits = [h for h in hits if h["rule"] == rule]
    dynamic_unknowns = [u for u in unknowns if not (isinstance(u, dict) and u.get("residual"))]
    ok = True
    reasons = []
    if exp.get("finding"):
        matched = [
            h for h in rule_hits
            if h["severity"] == exp.get("severity") and h["channel"] == exp.get("channel")
            and (not exp.get("claim_contains") or exp["claim_contains"] in h["claim"])
        ]
        if not matched:
            ok = False
            reasons.append(
                f"expected {exp} not matched: "
                f"{[(h['severity'], h['channel'], h['claim'][:80]) for h in rule_hits]}"
            )
        elif len(matched) != len(rule_hits):
            ok = False
            reasons.append(f"extra findings for {rule}: {len(rule_hits) - len(matched)}")
    else:
        if rule_hits:
            ok = False
            reasons.append(f"unexpected findings: {[h['claim'][:80] for h in rule_hits]}")
        if case["kind"] == "unknown":
            if not any(exp.get("unknown_contains", "") in str(u.get("missing", "")) for u in dynamic_unknowns):
                ok = False
                reasons.append(
                    f"unknown containing {exp.get('unknown_contains')!r} not found: "
                    f"{[u.get('missing', '')[:80] for u in dynamic_unknowns]}"
                )
        elif dynamic_unknowns:
            ok = False
            reasons.append(f"counterexample produced dynamic unknowns: {[u.get('missing', '')[:80] for u in dynamic_unknowns]}")
    return {
        "id": case["id"], "capability": case["capability"], "kind": case["kind"],
        "target_rule": rule, "pass": ok, "reasons": reasons,
        "observed": {
            "hits": [(h["severity"], h["channel"], h["claim"][:120]) for h in rule_hits],
            "dynamic_unknowns": [u.get("missing", "")[:120] for u in dynamic_unknowns],
        },
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", default="benchmark/replay_manifest_v1.json")
    parser.add_argument("--out", default="out/benchmark_replay")
    args = parser.parse_args(argv)
    manifest_path = Path(args.manifest)
    if not manifest_path.is_absolute():
        manifest_path = ROOT / manifest_path
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    results = [run_case(case) for case in manifest["cases"]]
    passed = sum(1 for r in results if r["pass"])
    by_kind = {}
    for kind in ("violation", "counterexample", "unknown"):
        subset = [r for r in results if r["kind"] == kind]
        by_kind[kind] = {"total": len(subset), "passed": sum(1 for r in subset if r["pass"])}
    summary = {
        "suite": manifest.get("name"),
        "registered": len(results),
        "executed": len(results),
        "passed": passed,
        "failed": len(results) - passed,
        "by_kind": by_kind,
        "manifest_sha256": hashlib.sha256(manifest_path.read_bytes()).hexdigest(),
        "scope_note": manifest.get("scope_note"),
    }
    out = Path(args.out)
    if not out.is_absolute():
        out = ROOT / out
    out.mkdir(parents=True, exist_ok=True)
    (out / "results.json").write_text(
        json.dumps({"summary": summary, "results": results}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8", newline="\n",
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    for r in results:
        if not r["pass"]:
            print("FAILED:", json.dumps(r, ensure_ascii=False), file=sys.stderr)
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
