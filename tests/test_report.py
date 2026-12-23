import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from bdrc.cli_drc import summarize_drc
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
            self.assertEqual(payload["findings"], 4)
            self.assertEqual(payload["unknowns"], 4)

            report = json.loads((Path(tmp) / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(report["summary"]["counts"]["P1"], 1)
            self.assertEqual(report["summary"]["counts"]["P2"], 1)
            self.assertEqual(report["summary"]["counts"]["INFO"], 2)
            self.assertEqual(report["summary"]["counts"]["findings"], 4)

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
        self.assertEqual(counts, {
            "R-001": 0, "R-002": 1, "R-003": 2, "R-004": 0, "R-005": 0, "R-006": 0,
            "R-007": 0, "R-008": 0, "R-009": 0, "R-010": 0, "R-011": 0, "R-012": 0,
            "R-013": 0, "R-014": 0, "R-015": 0, "R-016": 0, "R-017": 0, "R-018": 1,
            "R-019": 0, "R-020": 0, "R-021": 0, "R-022": 0, "R-023": 0, "R-024": 0, "R-025": 0,
        })
        self.assertEqual(report["summary"]["coverage"]["rules_total"], 25)
        self.assertEqual(report["summary"]["coverage"]["rules_configured"], 4)
        self.assertEqual(report["summary"]["coverage"]["rules_executed"], 4)
        self.assertEqual(report["summary"]["coverage"]["rules_not_configured"], 21)
        self.assertIn("rules_with_unknowns", report["summary"]["coverage"])
        self.assertEqual(report["summary"]["coverage"]["rules_with_findings"], 3)
        self.assertTrue(report["missing_inputs"])
        self.assertTrue(any(item["rule"] == "R-004" for item in report["missing_inputs"]))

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
            self.assertEqual(payload["findings"], 5)
            self.assertEqual(payload["unknowns"], 4)
            report = json.loads((out / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(report["summary"]["counts"]["P1"], 2)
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

    def test_invalid_pullup_params_schema_is_rejected(self):
        bad_specs = [
            {"pullups": "not-a-list"},
            {"pullups": ["not-an-object"]},
            {"pullups": [{"net": "CS#", "rail": "IOVDD", "min_ohm": "1k"}]},
            {"pullups": [{"net": "CS#", "rail": "IOVDD", "min_ohm": 10000, "max_ohm": 1000}]},
            {"pullups": [{"net": "CS#", "rail": "IOVDD", "max_ohm": 0}]},
            {"pullups": [{"net": "CS#"}]},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            for index, payload in enumerate(bad_specs):
                params = Path(tmp) / f"bad-{index}.json"
                params.write_text(json.dumps(payload), encoding="utf-8")
                proc = subprocess.run(
                    [sys.executable, str(CLI), "review", str(FIXTURE), "--params", str(params), "--out", tmp],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    cwd=str(ROOT),
                )
                self.assertEqual(proc.returncode, 2, payload)
                out = json.loads(proc.stdout.strip().splitlines()[-1])
                self.assertFalse(out["ok"], payload)
                self.assertIn("error", out)

    def test_out_inside_project_is_rejected(self):
        out_dir = FIXTURE / "out_bad"
        proc = subprocess.run(
            [sys.executable, str(CLI), "review", str(FIXTURE), "--out", str(out_dir)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            cwd=str(ROOT),
        )
        self.assertEqual(proc.returncode, 2)
        payload = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertFalse(payload["ok"])
        self.assertIn("工程目录内", payload["error"])
        self.assertFalse(out_dir.exists())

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
                "complete": True,
                "pcb_passed": all_green,
                "pcb_violations": pcb_violations,
                "sch_errors": 0,
                "sch_warnings": 1,
                "issues": [],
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



class DrcIntegrityTests(unittest.TestCase):
    @staticmethod
    def _value(**overrides):
        value = {
            "version": "4.1.128",
            "expected": {"pcb": 1, "sch_pages": 1},
            "pcb": [
                {
                    "name": "PCB1",
                    "uuid": "p",
                    "passed": True,
                    "result": {"state": "passed", "totalCount": 0, "failedItems": 0, "violations": []},
                    "error": None,
                }
            ],
            "sch": [
                {
                    "schematic": "S1",
                    "page": "P1",
                    "counts": {"fatalError": 0, "error": 0, "warn": 2, "other": 0},
                    "entries": [],
                    "error": None,
                }
            ],
        }
        value.update(overrides)
        return value

    def test_complete_result_can_be_green(self):
        summary = summarize_drc(self._value())
        self.assertTrue(summary["all_green"])
        self.assertTrue(summary["complete"])
        self.assertEqual(summary["issues"], [])

    def test_valid_failed_pcb_is_complete_but_not_green(self):
        value = self._value()
        value["pcb"][0]["passed"] = False
        value["pcb"][0]["result"] = {
            "state": "failed", "totalCount": 2, "failedItems": 2,
            "violations": [{"errorType": "Netlist Error"}, {"errorType": "Safe Spacing"}],
        }
        summary = summarize_drc(value)
        self.assertTrue(summary["complete"])
        self.assertFalse(summary["all_green"])
        self.assertFalse(summary["pcb_passed"])
        self.assertEqual(summary["pcb_violations"], 2)
        self.assertEqual(summary["issues"], [])

    def test_missing_sch_result_is_not_green(self):
        value = self._value(sch=[])
        summary = summarize_drc(value)
        self.assertFalse(summary["complete"])
        self.assertFalse(summary["all_green"])
        self.assertTrue(summary["issues"])

    def test_pcb_not_ready_or_missing_count_is_not_green(self):
        value = self._value()
        value["pcb"][0]["passed"] = None
        value["pcb"][0]["error"] = "document not ready"
        value["pcb"][0]["result"] = None
        summary = summarize_drc(value)
        self.assertFalse(summary["all_green"])
        self.assertFalse(summary["complete"])
        self.assertFalse(summary["pcb_passed"])
        joined = " ".join(summary["issues"])
        self.assertIn("document not ready", joined)
        self.assertIn("passed=true", joined)
        self.assertIn("违规计数", joined)

    def test_sch_page_error_counts_null_is_not_green(self):
        value = self._value()
        value["sch"][0]["error"] = "document not ready"
        value["sch"][0]["counts"] = None
        summary = summarize_drc(value)
        self.assertFalse(summary["all_green"])
        self.assertFalse(summary["complete"])

    def test_expected_page_count_mismatch_is_not_green(self):
        value = self._value()
        value["expected"]["sch_pages"] = 2
        summary = summarize_drc(value)
        self.assertFalse(summary["complete"])
        self.assertFalse(summary["all_green"])
        self.assertTrue(any("页数不一致" in issue for issue in summary["issues"]))

    def test_non_object_value_is_not_green(self):
        summary = summarize_drc(None)
        self.assertFalse(summary["all_green"])
        self.assertFalse(summary["complete"])


class ReportConsistencyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.facts = build_facts(FIXTURE)
        cls.runs, cls.hits, cls.loose = run_rules(cls.facts)

    def _drc(self, complete=True, issues=None):
        return {
            "version": "4.1.128",
            "expected": {"pcb": 1, "sch_pages": 1},
            "pcb": [
                {
                    "name": "PCB1",
                    "uuid": "p",
                    "passed": True,
                    "result": {"state": "passed", "totalCount": 0, "failedItems": 0, "violations": []},
                    "error": None,
                }
            ],
            "sch": [
                {
                    "schematic": "S1",
                    "page": "P1",
                    "counts": {"fatalError": 0, "error": 0, "warn": 0, "other": 0},
                    "entries": [],
                    "error": None,
                }
            ],
            "summary": {
                "all_green": complete,
                "complete": complete,
                "pcb_passed": True,
                "pcb_violations": 0,
                "sch_errors": 0,
                "sch_warnings": 0,
                "issues": issues or [],
            },
        }

    def test_markdown_does_not_claim_drc_missing_when_drc_present(self):
        report = build_report(
            self.facts, self.runs, self.hits, self.loose, "input", "cmd --drc",
            generated_at="2026-12-16T00:00:00+08:00", drc=self._drc(),
        )
        markdown = render_markdown(report, self.facts)
        self.assertNotIn("未执行 DRC/ERC", markdown)
        self.assertIn("已通过 lceda-pro", markdown)

    def test_markdown_without_drc_still_states_not_run(self):
        report = build_report(
            self.facts, self.runs, self.hits, self.loose, "input", "cmd",
            generated_at="2026-12-16T00:00:00+08:00",
        )
        markdown = render_markdown(report, self.facts)
        self.assertIn("未执行 DRC/ERC", markdown)

    def test_no_findings_with_unknowns_does_not_say_no_pending_verification(self):
        empty_facts = {
            "project": {"name": "empty", "files": {}, "stats": {"components": 1, "nets": 1}, "pcb_files": []},
            "components": [],
            "nets": {},
        }
        runs, hits, _ = run_rules(empty_facts)
        report = build_report(
            empty_facts, runs, hits,
            [{"about": "R-001", "missing": "缺少手册参数", "how_to_get": "查手册"}],
            "empty", "review", generated_at="2026-12-16T00:00:00+08:00",
        )
        markdown = render_markdown(report, empty_facts)
        self.assertNotIn("无待验证项", markdown)
        self.assertIn("无 finding 待处理项", markdown)
        self.assertIn("缺少手册参数", markdown)

    def test_incomplete_drc_adds_unknown_and_not_green(self):
        drc = self._drc(complete=False, issues=["原理图 S1/P1: document not ready"])
        report = build_report(
            self.facts, self.runs, self.hits, self.loose, "input", "cmd --drc",
            generated_at="2026-12-16T00:00:00+08:00", drc=drc,
        )
        self.assertFalse(report["summary"]["drc"]["complete"])
        self.assertFalse(report["summary"]["drc"]["all_green"])
        self.assertEqual(report["summary"]["verdict"], "review_required")
        self.assertTrue(any("取证不完整" in u["missing"] for u in report["unknowns"]))
        markdown = render_markdown(report, self.facts)
        self.assertIn("取证完整性：不完整", markdown)
        self.assertIn("complete=false", markdown)

    def test_rule_unknowns_carry_rule_about(self):
        report = build_report(
            self.facts, self.runs, self.hits, self.loose, "input", "cmd",
            generated_at="2026-12-16T00:00:00+08:00",
        )
        by_rule = {r["rule"]: r for r in report["rule_runs"]}
        self.assertGreaterEqual(by_rule["R-001"]["unknowns"], 1)
        self.assertTrue(all(u["about"] for u in report["unknowns"]))
        project_unknowns = [u for u in report["unknowns"] if u["about"] == "project"]
        self.assertEqual(len(project_unknowns), 1)
        self.assertIn("DRC", project_unknowns[0]["missing"])


if __name__ == "__main__":
    unittest.main()
