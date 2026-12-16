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

FIXTURE = ROOT / "fixtures" / "AD5941-EIS"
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
            self.assertEqual(payload["findings"], 8)
            self.assertEqual(payload["unknowns"], 4)

            report = json.loads((Path(tmp) / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(report["summary"]["counts"]["P2"], 8)
            self.assertEqual(report["summary"]["counts"]["findings"], 8)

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
            [sys.executable, str(CLI), "review", str(ROOT / "fixtures" / "missing")],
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
            self.facts, self.runs, self.hits, self.loose, "fixtures/AD5941-EIS",
            "python scripts/beyond_drc.py review fixtures/AD5941-EIS", generated_at=stamp,
        )

    def test_report_is_deterministic(self):
        first = self._report("2026-12-16T00:00:00+08:00")
        second = self._report("2026-12-16T00:00:00+08:00")
        self.assertEqual(first, second)

    def test_rule_runs_match_findings(self):
        report = self._report("2026-12-16T00:00:00+08:00")
        counts = {r["rule"]: r["findings"] for r in report["rule_runs"]}
        self.assertEqual(counts, {"R-001": 0, "R-002": 1, "R-003": 7})
        self.assertEqual(report["summary"]["coverage"]["rules_total"], 3)
        self.assertEqual(report["summary"]["coverage"]["rules_evaluated"], 3)
        self.assertEqual(report["summary"]["coverage"]["rules_with_findings"], 2)

    def test_meta_records_hashes_and_command(self):
        report = self._report("2026-12-16T00:00:00+08:00")
        self.assertEqual(report["meta"]["skill"], "beyond-drc")
        self.assertIn("pcb/PCB1.epcb2", report["meta"]["input"]["hashes"])
        self.assertEqual(len(report["meta"]["input"]["hashes"]["pcb/PCB1.epcb2"]), 64)
        self.assertIn("review", report["meta"]["command"])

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
