"""v0.23: separate observed declarations from independent required specs."""
import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

from bdrc.describe import apply_answers, describe_facts, hypothesis_revision  # noqa: E402
from bdrc.eprj3 import build_facts  # noqa: E402
from bdrc.intent import (  # noqa: E402
    analyze_params_provenance,
    build_intent,
    build_intent_draft,
    build_intent_plan,
    normalize_requirements,
    render_intent_draft_markdown,
    render_intent_markdown,
)
from bdrc.report import build_report, render_markdown  # noqa: E402
from bdrc.rules import run_rules, validate_params  # noqa: E402
from test_v021_review import FIXTURE, _all_yes, _comp, _synth_facts  # noqa: E402

CLI = ROOT / "scripts" / "beyond_drc.py"

REQ_DOC = {
    "schema_version": "1.0",
    "pullups": [
        {
            "net": "NRST",
            "rail": "+3.3V",
            "min_ohm": 1000,
            "max_ohm": 10000,
            "quote": "复位网 NRST 需 1–10 kΩ 上拉到 +3.3V",
            "source": "spec",
        }
    ],
}


def _variant(rval):
    comps = [
        _comp("U1", [("1", "NRST", "NRST"), ("2", "VDD", "+3.3V"), ("3", "GND", "GND")],
              mpn="MCU1"),
        _comp("C1", [("1", "1", "+3.3V"), ("2", "2", "GND")], value="100nF"),
    ]
    if rval:
        comps.append(_comp("R2", [("1", "1", "NRST"), ("2", "2", "+3.3V")], value=rval))
    return _synth_facts(comps)


def _skip_answers(plan):
    return {
        "schema_version": "1.0",
        "project": {"digest": plan["project_digest"]},
        "board_function": {"confirmation_digest": plan["bf_confirmation_digest"]},
        "requirements_digest": plan["requirements_digest"],
        "requirements_snapshot": plan["requirements_snapshot"],
        "answers": {q["id"]: {"skip": True} for q in plan["questions"]},
    }


def _run_variant(rval, requirements=None):
    facts = _variant(rval)
    bf = describe_facts(facts)
    confirmed = apply_answers(bf, _all_yes(bf))
    plan = build_intent_plan(facts, confirmed, requirements=requirements)
    result = build_intent(facts, confirmed, _skip_answers(plan), plan=plan)
    validate_params(result["params"])
    runs, hits, loose = run_rules(facts, result["params"])
    report = build_report(facts, runs, hits, list(loose), "in", "cmd")
    return facts, plan, result, report


class RequirementSchemaTests(unittest.TestCase):
    def test_observed_cannot_declare_bounds_and_origins_are_validated(self):
        good = {"schema_version": 2, "pullups": [
            {"net": "N", "rail": "+3.3V", "origin": "observed"},
            {"net": "N", "rail": "+3.3V", "origin": "required", "min_ohm": 1000,
             "max_ohm": 10000, "quote": "spec quote", "source": "spec"},
            {"net": "N", "rail": "+3.3V", "min_ohm": 4700},
        ]}
        validate_params(good)
        bad_docs = [
            {"schema_version": 2, "pullups": [
                {"net": "N", "rail": "+3.3V", "origin": "observed", "min_ohm": 1000}
            ]},
            {"schema_version": 2, "pullups": [
                {"net": "N", "rail": "+3.3V", "origin": "guess"}
            ]},
            {"schema_version": 2, "pullups": [
                {"net": "N", "rail": "+3.3V", "quote": "   "}
            ]},
        ]
        for doc in bad_docs:
            with self.assertRaises(ValueError, msg=str(doc)):
                validate_params(doc)

    def test_requirements_doc_requires_quote_and_bounds(self):
        parsed = normalize_requirements(REQ_DOC)
        self.assertEqual(parsed[0]["origin"], "required")
        self.assertEqual(parsed[0]["quote"], REQ_DOC["pullups"][0]["quote"])
        self.assertEqual(parsed[0]["min_ohm"], 1000)
        self.assertEqual(normalize_requirements({"pullups": []}), [])
        bad_docs = [
            {"pullups": [{"net": "N", "rail": "+3.3V"}]},  # missing quote
            {"pullups": [{"net": "N", "rail": "+3.3V", "quote": "  "}]},
            {"pullups": [{"net": "N", "rail": "+3.3V", "quote": "q", "extra": 1}]},
            {"pullups": [{"net": "N", "rail": "+3.3V", "quote": "q", "min_ohm": 10, "max_ohm": 1}]},
            {"pullups": [{"net": "N", "rail": "+3.3V", "quote": "q", "min_ohm": 0}]},
            {"pullups": [{"net": "N", "rail": "+3.3V", "quote": "q", "origin": "observed"}]},
            {"pullups": "bad"},
            {"schema_version": "2.0", "pullups": []},
            {"pullups": [], "extra": 1},
            [],
        ]
        for doc in bad_docs:
            with self.assertRaises(ValueError, msg=str(doc)):
                normalize_requirements(doc)


class ObservedVersusRequiredTests(unittest.TestCase):
    def test_auto_intent_only_marks_observed_and_cannot_claim_requirements(self):
        for rval, observed in (("100kΩ", 1), (None, 0), ("1kΩ", 1)):
            facts, plan, result, report = _run_variant(rval)
            pullups = result["params"].get("pullups") or []
            self.assertEqual(len(plan["required_pullups"]), 0)
            self.assertEqual(len(plan["observed_pullups"]), observed)
            self.assertTrue(all(p["origin"] == "observed" for p in pullups))
            self.assertTrue(all("min_ohm" not in p and "max_ohm" not in p for p in pullups))
            req = report["summary"]["requirements"]
            self.assertEqual(req["required_declared"], 0)
            self.assertEqual(req["required_assessed"], 0)
            self.assertEqual(req["observed_declarations"], observed)
            self.assertIn("不能据此回答", req["note"])
            md = render_markdown(report, facts)
            self.assertIn("## 设计要求核对（observed / required）", md)
            self.assertIn("不计入分母", md)
            self.assertIn("不能据此回答", md)
            if rval is None:
                self.assertIn("R-004 未配置", req["note"])
                self.assertNotIn("pullups", result["params"])

    def test_same_independent_requirement_survives_deletion_and_classifies_three_variants(self):
        expected = {
            "100kΩ": ("P2", "violated"),
            None: ("P1", "violated"),
            "1kΩ": (None, "satisfied"),
        }
        for rval, (severity, status) in expected.items():
            facts, plan, result, report = _run_variant(rval, requirements=REQ_DOC)
            params = result["params"]
            self.assertEqual(len(plan["required_pullups"]), 1)
            origins = [p["origin"] for p in params["pullups"]]
            self.assertEqual(origins.count("required"), 1)
            self.assertEqual(origins.count("observed"), 0 if rval is None else 1)
            required_entry = next(p for p in params["pullups"] if p["origin"] == "required")
            self.assertEqual(required_entry["quote"], REQ_DOC["pullups"][0]["quote"])
            self.assertEqual(required_entry["source"], "spec")
            findings = [f for f in report["findings"] if f["rule"] == "R-004"]
            if severity is None:
                self.assertEqual(findings, [])
            else:
                self.assertEqual(len(findings), 1)
                self.assertEqual(findings[0]["severity"], severity)
                self.assertEqual(findings[0]["assessment"]["consequence"], "spec_conflict")
            req = report["summary"]["requirements"]
            self.assertEqual(req["required_declared"], 1)
            self.assertEqual(req["required_assessed"], 1)
            self.assertEqual(req["required_violated"], 1 if status == "violated" else 0)
            self.assertEqual(req["required_satisfied"], 1 if status == "satisfied" else 0)
            self.assertEqual(req["required_unverified"], 0)
            self.assertEqual(req["observed_declarations"], 0 if rval is None else 1)
            self.assertEqual(req["coverage"]["assessed"], 1)
            self.assertEqual(req["coverage"]["declared"], 1)
            item = req["sections"]["pullups"]["items"][0]
            self.assertEqual(item["status"], status)
            self.assertEqual(item["origin"], "required")
            self.assertEqual(item["quote"], REQ_DOC["pullups"][0]["quote"])
            self.assertEqual(item["scope"], "branch_and_range")
            md = render_markdown(report, facts)
            label = "已核对·违规" if status == "violated" else "已核对·满足"
            self.assertIn(f"[{label} · 支路+阻值] NRST → +3.3V", md)
            self.assertIn("原句「复位网 NRST 需 1–10 kΩ 上拉到 +3.3V」", md)
            if rval:
                self.assertIn("[工程观察 · 不计入分母] NRST → +3.3V", md)
                self.assertIn(f"R2 {rval}", md)

    def test_provenance_and_intent_markdown_distinguish_origins(self):
        facts, plan, result, report = _run_variant("100kΩ", requirements=REQ_DOC)
        params = result["params"]
        prov = analyze_params_provenance(params)
        self.assertTrue(prov["verified"], prov)
        self.assertEqual(prov["modified_sections"], [])
        label = next(s["source"] for s in prov["sections"] if s["section"] == "pullups")
        self.assertIn("独立要求", label)
        self.assertIn("工程观察", label)
        generated = params["_generated"]
        self.assertEqual(generated["requirement_origins"]["pullups"],
                         {"required": 1, "observed": 1})
        self.assertEqual(generated["derived"]["required_pullups"], 1)
        md = render_intent_markdown(result)
        self.assertIn("独立要求 pullups（required，计入分母）：NRST→+3.3V[1000–10000Ω]", md)
        self.assertIn("原句", md)
        self.assertIn("工程观察 pullups（observed，不计入分母）：NRST→+3.3V[OBS:PULLUP:NRST->+3.3V]（R2 100kΩ）", md)
        draft = build_intent_draft(plan)
        self.assertEqual([p["origin"] for p in draft["pullups"]], ["required", "observed"])
        draft_md = render_intent_draft_markdown(plan)
        self.assertIn("独立要求（required，来自 --requirements；计入已核对分母）：pullups 1 条", draft_md)
        self.assertIn("工程观察（observed，仅记录现状，不计入分母）：pullups 1 条", draft_md)

    def test_no_requirements_draft_warns_cannot_claim_completeness(self):
        facts, plan, *_ = _run_variant("100kΩ")
        draft_md = render_intent_draft_markdown(plan)
        self.assertIn("独立要求（required，来自 --requirements；计入已核对分母）：pullups 0 条", draft_md)
        self.assertIn("未提供独立规格", draft_md)


class RequirementCliTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.facts = build_facts(FIXTURE)
        cls.bf = describe_facts(cls.facts, "tests/fixtures/AD5941-EIS")
        cls.confirmed = apply_answers(cls.bf, _all_yes(cls.bf))
        cls.plan = build_intent_plan(cls.facts, cls.confirmed)

    def _run(self, *args):
        return subprocess.run(
            [sys.executable, str(CLI), *args],
            capture_output=True, text=True, encoding="utf-8",
        )

    def test_cli_requirements_merge_and_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp)
            bf_path = tp / "confirmed.json"
            bf_path.write_text(json.dumps(self.confirmed, ensure_ascii=False), encoding="utf-8")
            ans = {
                "schema_version": "1.0",
                "project": {"digest": self.plan["project_digest"]},
                "board_function": {"confirmation_digest": self.plan["bf_confirmation_digest"]},
                "requirements_digest": self.plan["requirements_digest"],
                "requirements_snapshot": self.plan["requirements_snapshot"],
                "answers": {q["id"]: {"skip": True} for q in self.plan["questions"]},
            }
            ans_path = tp / "answers.json"
            ans_path.write_text(json.dumps(ans, ensure_ascii=False), encoding="utf-8")
            req = {
                "schema_version": "1.0",
                "pullups": [{
                    "net": "MISO", "rail": "IOVDD", "min_ohm": 1000, "max_ohm": 10000,
                    "quote": "MISO 需要 1–10 kΩ 上拉到 IOVDD", "source": "用户",
                }],
            }
            req_path = tp / "requirements.json"
            req_path.write_text(json.dumps(req, ensure_ascii=False), encoding="utf-8")
            out = tp / "intent"
            proc = self._run(
                "intent", str(FIXTURE), "--board-function", str(bf_path),
                "--requirements", str(req_path), "--answers", str(ans_path),
                "--out", str(out),
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            payload = json.loads(proc.stdout.strip().splitlines()[-1])
            self.assertEqual(payload["required_pullups"], 1)
            self.assertEqual(payload["observed_pullups"], 3)
            self.assertEqual(payload["requirement_origins"]["pullups"],
                             {"required": 1, "observed": 3})
            intent = json.loads((out / "intent.json").read_text(encoding="utf-8"))
            validate_params(intent)
            req_entries = [p for p in intent["pullups"] if p["origin"] == "required"]
            obs_entries = [p for p in intent["pullups"] if p["origin"] == "observed"]
            self.assertEqual(len(req_entries), 1)
            self.assertEqual(len(obs_entries), 3)
            self.assertEqual(req_entries[0]["net"], "MISO")
            self.assertTrue(analyze_params_provenance(intent)["verified"])

            rev = tp / "review"
            proc = self._run(
                "review", str(FIXTURE), "--board-function", str(bf_path),
                "--params", str(out / "intent.json"), "--out", str(rev),
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            report = json.loads((rev / "report.json").read_text(encoding="utf-8"))
            r004 = next(f for f in report["findings"] if f["rule"] == "R-004")
            self.assertIn("MISO", r004["claim"])
            self.assertEqual(r004["severity"], "P1")
            req_summary = report["summary"]["requirements"]
            self.assertEqual(req_summary["required_declared"], 1)
            self.assertEqual(req_summary["required_assessed"], 1)
            self.assertEqual(req_summary["required_violated"], 1)
            self.assertEqual(req_summary["observed_declarations"], 3)
            md = (rev / "report.md").read_text(encoding="utf-8")
            self.assertIn("## 设计要求核对（observed / required）", md)
            self.assertIn("[已核对·违规 · 支路+阻值] MISO → IOVDD", md)
            self.assertIn("MISO 需要 1–10 kΩ 上拉到 IOVDD", md)
            self.assertEqual(md.count("[工程观察 · 不计入分母]"), 3)

    def test_cli_invalid_requirements_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp)
            bf_path = tp / "confirmed.json"
            bf_path.write_text(json.dumps(self.confirmed, ensure_ascii=False), encoding="utf-8")
            bad_path = tp / "bad.json"
            bad_path.write_text(json.dumps({"pullups": [{"net": "MISO", "rail": "IOVDD"}]}),
                                encoding="utf-8")
            out = tp / "out"
            proc = self._run(
                "intent", str(FIXTURE), "--board-function", str(bf_path),
                "--requirements", str(bad_path), "--out", str(out),
            )
            self.assertEqual(proc.returncode, 2, proc.stdout)
            err = json.loads(proc.stdout.strip().splitlines()[-1])["error"]
            self.assertIn("quote", err)
            self.assertFalse((out / "intent.draft.json").exists())

    def test_observed_only_cli_report_notes_missing_spec(self):
        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp)
            bf_path = tp / "confirmed.json"
            bf_path.write_text(json.dumps(self.confirmed, ensure_ascii=False), encoding="utf-8")
            ans = {
                "schema_version": "1.0",
                "project": {"digest": self.plan["project_digest"]},
                "board_function": {"confirmation_digest": self.plan["bf_confirmation_digest"]},
                "requirements_digest": self.plan["requirements_digest"],
                "requirements_snapshot": self.plan["requirements_snapshot"],
                "answers": {q["id"]: {"skip": True} for q in self.plan["questions"]},
            }
            ans_path = tp / "answers.json"
            ans_path.write_text(json.dumps(ans, ensure_ascii=False), encoding="utf-8")
            out = tp / "intent"
            proc = self._run(
                "intent", str(FIXTURE), "--board-function", str(bf_path),
                "--answers", str(ans_path), "--out", str(out),
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            payload = json.loads(proc.stdout.strip().splitlines()[-1])
            self.assertEqual(payload["required_pullups"], 0)
            self.assertEqual(payload["observed_pullups"], 3)
            rev = tp / "review"
            proc = self._run(
                "review", str(FIXTURE), "--board-function", str(bf_path),
                "--params", str(out / "intent.json"), "--out", str(rev),
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            report = json.loads((rev / "report.json").read_text(encoding="utf-8"))
            req_summary = report["summary"]["requirements"]
            self.assertEqual(req_summary["required_declared"], 0)
            self.assertEqual(req_summary["required_assessed"], 0)
            self.assertEqual(req_summary["observed_declarations"], 3)
            md = (rev / "report.md").read_text(encoding="utf-8")
            self.assertIn("不能据此回答「本来应该有的上拉是否齐全」", md)
            self.assertEqual(md.count("[工程观察 · 不计入分母]"), 3)


if __name__ == "__main__":
    unittest.main()
