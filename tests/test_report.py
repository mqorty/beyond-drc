import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from bdrc.eprj3 import build_facts
from bdrc.report import build_report, render_markdown
from bdrc.rules import run_rules

FIXTURE = ROOT / "tests" / "fixtures" / "AD5941-EIS"
CLI = ROOT / "scripts" / "beyond_drc.py"


class CliTests(unittest.TestCase):
    def test_facts_command_writes_three_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = subprocess.run(
                [sys.executable, str(CLI), "facts", str(FIXTURE), "--out", tmp],
                capture_output=True,
                text=True,
                encoding="utf-8",
                cwd=str(ROOT),
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(proc.stdout.strip().splitlines()[-1])
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["components"], 42)
            self.assertEqual(payload["nets"], 36)
            for name in ("project.json", "components.json", "nets.json"):
                self.assertTrue((Path(tmp) / name).is_file(), name)

    def test_review_command_writes_report_and_markdown(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = subprocess.run(
                [sys.executable, str(CLI), "review", str(FIXTURE), "--out", tmp],
                capture_output=True,
                text=True,
                encoding="utf-8",
                cwd=str(ROOT),
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(proc.stdout.strip().splitlines()[-1])
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["verdict"], "review_required")
            self.assertEqual(payload["findings"], 3)
            self.assertEqual(payload["unknowns"], 5)

            report = json.loads((Path(tmp) / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(report["summary"]["counts"]["P2"], 1)
            self.assertEqual(report["summary"]["counts"]["INFO"], 2)
            self.assertEqual(report["summary"]["counts"]["findings"], 3)

            evidence_ids = {e["id"] for e in report["evidence"]}
            finding_ids = {f["id"] for f in report["findings"]}
            unknown_ids = {u["id"] for u in report["unknowns"]}
            for finding in report["findings"]:
                self.assertTrue(finding["evidence"], finding["id"])
                self.assertTrue(set(finding["evidence"]) <= evidence_ids)
                self.assertTrue(set(finding["unknowns"]) <= unknown_ids)
                self.assertIn(finding["severity"], ("P0", "P1", "P2", "INFO"))
                self.assertIn(finding["channel"], ("deterministic", "inferred"))
                self.assertTrue(finding["id"].startswith("F-"))
            self.assertEqual(len(finding_ids), len(report["findings"]))
            self.assertEqual(len(evidence_ids), len(report["evidence"]))
            self.assertEqual(len(unknown_ids), len(report["unknowns"]))

            markdown = (Path(tmp) / "report.md").read_text(encoding="utf-8")
            for heading in ("## 覆盖与未知项", "## 发现", "## 未知项", "## 验证清单", "## 证据索引"):
                self.assertIn(heading, markdown)
            self.assertIn("F-001", markdown)
            self.assertIn("R-002", markdown)
            self.assertIn("review_required", markdown)
            self.assertNotIn("保证安全", markdown)

    def test_bad_input_returns_error_json(self):
        proc = subprocess.run(
            [sys.executable, str(CLI), "review", str(ROOT / "tests" / "fixtures" / "missing")],
            capture_output=True,
            text=True,
            encoding="utf-8",
            cwd=str(ROOT),
        )
        self.assertEqual(proc.returncode, 2)
        payload = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertFalse(payload["ok"])
        self.assertIn("error", payload)


class ReportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.facts = build_facts(FIXTURE)
        cls.runs, cls.hits, cls.loose = run_rules(cls.facts)

    def _report(self, stamp):
        return build_report(
            self.facts, self.runs, self.hits, self.loose, "tests/fixtures/AD5941-EIS",
            "python scripts/beyond_drc.py review tests/fixtures/AD5941-EIS", generated_at=stamp,
        )

    def test_report_is_deterministic(self):
        first = self._report("2026-12-16T00:00:00+08:00")
        second = self._report("2026-12-16T00:00:00+08:00")
        self.assertEqual(first, second)

    def test_rule_runs_match_findings(self):
        report = self._report("2026-12-16T00:00:00+08:00")
        counts = {r["rule"]: r["findings"] for r in report["rule_runs"]}
        self.assertEqual(counts, {"R-001": 0, "R-002": 1, "R-003": 2, "R-004": 0})
        self.assertEqual(report["summary"]["coverage"]["rules_total"], 4)
        self.assertEqual(report["summary"]["coverage"]["rules_evaluated"], 4)
        self.assertEqual(report["summary"]["coverage"]["rules_with_findings"], 2)

    def test_review_with_params_reports_missing_pullup(self):
        with tempfile.TemporaryDirectory() as tmp:
            params = Path(tmp) / "intent.json"
            params.write_text(
                json.dumps(
                    {
                        "pullups": [
                            {"net": "CS#", "rail": "IOVDD", "min_ohm": 1000, "max_ohm": 10000},
                            {"net": "MISO", "rail": "IOVDD"},
                        ]
                    }
                ),
                encoding="utf-8",
            )
            out = Path(tmp) / "out"
            proc = subprocess.run(
                [sys.executable, str(CLI), "review", str(FIXTURE), "--params", str(params), "--out", str(out)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                cwd=str(ROOT),
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(proc.stdout.strip().splitlines()[-1])
            self.assertEqual(payload["findings"], 4)
            self.assertEqual(payload["unknowns"], 4)
            report = json.loads((out / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(report["summary"]["counts"]["P1"], 1)
            r004 = [f for f in report["findings"] if f["rule"] == "R-004"]
            self.assertEqual(len(r004), 1)
            self.assertIn("MISO", r004[0]["claim"])
            self.assertIn("--params", report["meta"]["command"])

    def test_review_with_bad_params_returns_error_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            params = Path(tmp) / "bad.json"
            params.write_text("[1, 2]", encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, str(CLI), "review", str(FIXTURE), "--params", str(params)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                cwd=str(ROOT),
            )
            self.assertEqual(proc.returncode, 2)
            payload = json.loads(proc.stdout.strip().splitlines()[-1])
            self.assertFalse(payload["ok"])

    def test_info_only_gives_no_finding_verdict(self):
        hits = [
            {
                "rule": "R-003",
                "cls": "FC-I07",
                "severity": "INFO",
                "channel": "deterministic",
                "claim": "observation",
                "impact": "impact",
                "verify": "verify",
                "evidence": [{"source": "pcb/PCB1.epcb2", "locator": "loc", "excerpt": "exc"}],
                "unknowns": [],
            }
        ]
        runs = [{"rule": "R-003", "class": "FC-I07", "title": "t", "findings": 1}]
        report = build_report(
            self.facts, runs, hits, [], "input", "command", generated_at="2026-12-16T00:00:00+08:00"
        )
        self.assertEqual(report["summary"]["verdict"], "no_finding_within_scope")
        self.assertEqual(report["summary"]["counts"]["INFO"], 1)
        self.assertEqual(report["summary"]["counts"]["findings"], 1)

    def test_meta_records_hashes_and_command(self):
        report = self._report("2026-12-16T00:00:00+08:00")
        self.assertEqual(report["meta"]["skill"], "beyond-drc")
        self.assertIn("pcb/PCB1.epcb2", report["meta"]["input"]["hashes"])
        self.assertEqual(len(report["meta"]["input"]["hashes"]["pcb/PCB1.epcb2"]), 64)
        self.assertIn("review", report["meta"]["command"])

    def _drc(self, all_green=True, pcb_violations=0):
        return {
            "version": "4.1.128",
            "pcb": [
                {
                    "name": "PCB1",
                    "passed": all_green,
                    "result": {"state": "passed" if all_green else "failed", "totalCount": pcb_violations},
                    "error": None,
                }
            ],
            "sch": [
                {
                    "schematic": "Schematic1",
                    "page": "P1",
                    "counts": {"fatalError": 0, "error": 0, "warn": 1, "other": 0},
                    "entries": [{"type": "warn", "rule": "ATTRMATCHCODE", "primitives": []}],
                    "error": None,
                }
            ],
            "summary": {
                "pcb_passed": all_green,
                "pcb_violations": pcb_violations,
                "sch_errors": 0,
                "sch_warnings": 1,
                "all_green": all_green,
            },
        }

    def test_drc_result_replaces_drc_unknown_and_renders_section(self):
        report = build_report(
            self.facts, self.runs, self.hits, self.loose, "input", "cmd --drc",
            generated_at="2026-12-16T00:00:00+08:00", drc=self._drc(True, 0),
        )
        self.assertTrue(report["summary"]["drc"]["all_green"])
        self.assertEqual(report["meta"]["external"]["lceda_pro"], "4.1.128")
        missing = [u["missing"] for u in report["unknowns"]]
        self.assertFalse(any("未提供，本报告不复核 DRC 状态" in m for m in missing))
        markdown = render_markdown(report, self.facts)
        self.assertIn("## DRC 状态", markdown)
        self.assertIn("all_green=true", markdown)
        self.assertIn("PCB PCB1：state=passed，违规 0", markdown)

    def test_drc_failure_makes_verdict_review_required(self):
        empty_facts = {
            "project": {"name": "empty", "files": {}, "stats": {"components": 0, "nets": 0}, "pcb_files": []},
            "components": [],
            "nets": {},
        }
        runs, hits, loose = run_rules(empty_facts)
        report = build_report(
            empty_facts, runs, hits, loose, "empty", "review --drc",
            generated_at="2026-12-16T00:00:00+08:00", drc=self._drc(False, 2),
        )
        self.assertEqual(report["summary"]["counts"]["findings"], 0)
        self.assertFalse(report["summary"]["drc"]["all_green"])
        self.assertEqual(report["summary"]["verdict"], "review_required")
        markdown = render_markdown(report, empty_facts)
        self.assertIn("all_green=false", markdown)
        self.assertIn("违规 2", markdown)

    def test_empty_hits_gives_no_finding_verdict(self):
        empty_facts = {
            "project": {"files": {}, "stats": {"components": 0, "nets": 0}, "pcb_files": []},
            "components": [],
            "nets": {},
        }
        runs, hits, loose = run_rules(empty_facts)
        self.assertEqual(hits, [])
        report = build_report(
            empty_facts, runs, hits, loose, "empty", "review", generated_at="2026-12-16T00:00:00+08:00"
        )
        self.assertEqual(report["summary"]["verdict"], "no_finding_within_scope")
        markdown = render_markdown(report, empty_facts)
        self.assertIn("no_finding_within_scope", markdown)
        self.assertIn("未发现需要报告的事项", markdown)


if __name__ == "__main__":
    unittest.main()
