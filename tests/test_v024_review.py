"""v0.24 fixes for the deep review of v0.23.0."""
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
    answers_template,
    build_intent,
    build_intent_draft,
    build_intent_plan,
    normalize_requirements,
    render_intent_draft_markdown,
)
from bdrc.origins import normalize_declared_origins, section_hash  # noqa: E402
from bdrc.report import build_report, render_markdown  # noqa: E402
from bdrc.rules import run_rules, validate_params  # noqa: E402
from beyond_drc import apply_netlist_gate  # noqa: E402
from test_v021_review import FIXTURE, _all_yes, _comp, _synth_facts  # noqa: E402
from test_v023_requirements import REQ_DOC, _skip_answers, _variant  # noqa: E402

CLI = ROOT / "scripts" / "beyond_drc.py"


def _run_flow(rval, requirements=None, raw_params=None):
    facts = _variant(rval)
    if raw_params is not None:
        params = raw_params
    else:
        bf = describe_facts(facts)
        confirmed = apply_answers(bf, _all_yes(bf))
        plan = build_intent_plan(facts, confirmed, requirements=requirements)
        params = build_intent(facts, confirmed, _skip_answers(plan), plan=plan)["params"]
        validate_params(params)
    runs, hits, loose = run_rules(facts, params)
    return facts, params, runs, hits, loose


def _report(facts, runs, hits, loose, drc=None):
    if drc is not None:
        apply_netlist_gate(hits, loose, drc)
    return build_report(facts, runs, hits, loose, "in", "cmd", drc=drc)


def _req_item(report):
    return report["summary"]["requirements"]["sections"]["pullups"]["items"][0]


class SpecBindingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.facts = build_facts(FIXTURE)
        cls.bf = describe_facts(cls.facts, "tests/fixtures/AD5941-EIS")
        cls.confirmed = apply_answers(cls.bf, _all_yes(cls.bf))

    def _plan(self, req=None):
        return build_intent_plan(self.facts, self.confirmed, requirements=req)

    def _answers(self, plan):
        return {
            "schema_version": "1.0",
            "project": {"digest": plan["project_digest"]},
            "board_function": {"confirmation_digest": plan["bf_confirmation_digest"]},
            "requirements_digest": plan["requirements_digest"],
            "requirements_snapshot": plan["requirements_snapshot"],
            "answers": {q["id"]: {"skip": True} for q in plan["questions"]},
        }

    def test_draft_and_template_bind_requirement_digest_and_snapshot(self):
        plan = self._plan(REQ_DOC)
        draft = build_intent_draft(plan)
        self.assertEqual(draft["_generated"]["requirements_digest"], plan["requirements_digest"])
        self.assertEqual(draft["_generated"]["requirements_snapshot"], plan["requirements_snapshot"])
        template = answers_template(plan)
        self.assertEqual(template["requirements_digest"], plan["requirements_digest"])
        self.assertEqual(template["requirements_snapshot"], plan["requirements_snapshot"])
        self.assertIn("REQ:PULLUP:NRST->+3.3V", json.dumps(template, ensure_ascii=False))
        md = render_intent_draft_markdown(plan)
        self.assertIn("--requirements", md)
        self.assertIn(plan["requirements_digest"], md)
        self.assertIn("REQ:PULLUP:NRST->+3.3V", md)

    def test_answers_omitting_spec_are_rejected_not_silent(self):
        plan_req = self._plan(REQ_DOC)
        answers = self._answers(plan_req)
        plan_empty = self._plan(None)
        with self.assertRaises(ValueError) as ctx:
            build_intent(self.facts, self.confirmed, answers, plan=plan_empty)
        message = str(ctx.exception)
        self.assertIn("移除", message)
        self.assertIn("REQ:PULLUP:NRST->+3.3V", message)
        # with the same spec it succeeds and preserves the requirement
        result = build_intent(self.facts, self.confirmed, answers, plan=plan_req)
        required = [p for p in result["params"]["pullups"] if p.get("origin") == "required"]
        self.assertEqual(len(required), 1)
        self.assertEqual(result["generated"]["requirements_digest"], plan_req["requirements_digest"])

    def test_changed_range_or_rail_shows_diff_and_requires_reanswer(self):
        plan_old = self._plan(REQ_DOC)
        answers = self._answers(plan_old)
        changed = copy.deepcopy(REQ_DOC)
        changed["pullups"][0]["max_ohm"] = 20000
        plan_new = self._plan(changed)
        with self.assertRaises(ValueError) as ctx:
            build_intent(self.facts, self.confirmed, answers, plan=plan_new)
        self.assertIn("修改", str(ctx.exception))
        self.assertIn("REQ:PULLUP:NRST->+3.3V", str(ctx.exception))
        rail_changed = copy.deepcopy(REQ_DOC)
        rail_changed["pullups"][0]["rail"] = "VCC"
        plan_rail = self._plan(rail_changed)
        with self.assertRaises(ValueError) as ctx2:
            build_intent(self.facts, self.confirmed, answers, plan=plan_rail)
        self.assertIn("移除", str(ctx2.exception))
        self.assertIn("新增", str(ctx2.exception))

    def test_additive_requirements_from_no_spec_draft_are_recorded(self):
        plan_empty = self._plan(None)
        answers = self._answers(plan_empty)
        plan_req = self._plan(REQ_DOC)
        result = build_intent(self.facts, self.confirmed, answers, plan=plan_req)
        change = result["generated"]["requirements_change"]
        self.assertEqual(change["kind"], "added")
        self.assertEqual(change["added"], ["REQ:PULLUP:NRST->+3.3V"])
        self.assertIn("补充", change["note"])
        self.assertEqual(len([p for p in result["params"]["pullups"] if p.get("origin") == "required"]), 1)

    def test_null_or_wrong_requirements_object_rejected(self):
        for bad in ([], "x", 3):
            with self.assertRaises(ValueError):
                normalize_requirements(bad)
        with self.assertRaises(ValueError):
            normalize_requirements({"pullups": [{"net": "N", "rail": "R", "quote": "q", "id": "  "}]})


class SpecBindingCliTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.tp = Path(cls.temp.name)
        cls.facts = build_facts(FIXTURE)
        cls.bf = describe_facts(cls.facts, "tests/fixtures/AD5941-EIS")
        cls.confirmed = apply_answers(cls.bf, _all_yes(cls.bf))
        cls.plan = build_intent_plan(cls.facts, cls.confirmed)
        cls.bf_path = cls.tp / "confirmed.json"
        cls.bf_path.write_text(json.dumps(cls.confirmed, ensure_ascii=False), encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def _run(self, *args):
        return subprocess.run(
            [sys.executable, str(CLI), *args],
            capture_output=True, text=True, encoding="utf-8",
        )

    def test_cli_draft_command_and_missing_spec_rejected(self):
        tp = self.tp / "spec_flow"
        tp.mkdir(exist_ok=True)
        req = {
            "schema_version": "1.0",
            "pullups": [{
                "net": "MISO", "rail": "IOVDD", "min_ohm": 1000, "max_ohm": 10000,
                "quote": "演示要求：MISO 需 1–10 kΩ 上拉到 IOVDD", "source": "spec",
            }],
        }
        req_path = tp / "requirements.json"
        req_path.write_text(json.dumps(req, ensure_ascii=False), encoding="utf-8")
        draft_dir = tp / "draft"
        proc = self._run(
            "intent", str(FIXTURE), "--board-function", str(self.bf_path),
            "--requirements", str(req_path), "--out", str(draft_dir),
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        payload = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertEqual(payload["required_pullups"], 1)
        self.assertEqual(payload["observed_pullups"], 3)
        self.assertIn("requirements_digest", payload)
        template = json.loads((draft_dir / "intent.answers.template.json").read_text(encoding="utf-8"))
        self.assertEqual(template["requirements_digest"], payload["requirements_digest"])
        self.assertEqual(len(template["requirements_snapshot"]), 1)
        self.assertIn("--requirements", template["_note"])
        self.assertIn(str(req_path).replace("\\", "\\\\") if False else "requirements.json", template["_note"])
        draft_md = (draft_dir / "intent.md").read_text(encoding="utf-8")
        self.assertIn("--requirements", draft_md)
        self.assertIn("REQ:PULLUP:MISO->IOVDD", draft_md)

        answers = {
            "schema_version": "1.0",
            "project": {"digest": template["project"]["digest"]},
            "board_function": template["board_function"],
            "requirements_digest": template["requirements_digest"],
            "requirements_snapshot": template["requirements_snapshot"],
            "answers": {qid: {"skip": True} for qid in template["answers"]},
        }
        ans_path = tp / "answers.json"
        ans_path.write_text(json.dumps(answers, ensure_ascii=False), encoding="utf-8")
        # omitting --requirements must be rejected with a diff, not drop the spec
        proc = self._run(
            "intent", str(FIXTURE), "--board-function", str(self.bf_path),
            "--answers", str(ans_path), "--out", str(tp / "merged_missing"),
        )
        self.assertEqual(proc.returncode, 2, proc.stdout)
        err = json.loads(proc.stdout.strip().splitlines()[-1])["error"]
        self.assertIn("移除", err)
        self.assertIn("REQ:PULLUP:MISO->IOVDD", err)
        # same spec works
        out = tp / "merged_ok"
        proc = self._run(
            "intent", str(FIXTURE), "--board-function", str(self.bf_path),
            "--requirements", str(req_path), "--answers", str(ans_path),
            "--out", str(out),
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        intent = json.loads((out / "intent.json").read_text(encoding="utf-8"))
        self.assertEqual(intent["_generated"]["requirements_digest"], payload["requirements_digest"])
        self.assertEqual(len([p for p in intent["pullups"] if p.get("origin") == "required"]), 1)

    def test_cli_explicit_null_requirements_is_error(self):
        req_path = self.tp / "null.json"
        req_path.write_text("null", encoding="utf-8")
        proc = self._run(
            "intent", str(FIXTURE), "--board-function", str(self.bf_path),
            "--requirements", str(req_path), "--out", str(self.tp / "null_out"),
        )
        self.assertEqual(proc.returncode, 2, proc.stdout)
        err = json.loads(proc.stdout.strip().splitlines()[-1])["error"]
        self.assertIn("JSON 对象", err)
        self.assertIn("null", err)
        self.assertFalse((self.tp / "null_out" / "intent.draft.json").exists())


class LegacyOriginTests(unittest.TestCase):
    def _old_v022_generated(self):
        fixture = build_facts(FIXTURE)
        bf = describe_facts(fixture, "tests/fixtures/AD5941-EIS")
        raw_pullups = [
            {"net": item["net"], "rail": item["rail"],
             "_from": f"{item.get('designator')} {item.get('value') or ''}".strip()}
            for item in bf["passives"]["pullups"]
        ]
        params = {
            "schema_version": 2,
            "pullups": raw_pullups,
            "_generated": {
                "by": "beyond-drc intent",
                "skill_version": "0.22.0",
                "project_digest": bf["project"]["digest"],
                "board_function_confirmation_digest": bf["confirmation"]["digest"] if bf.get("confirmation") else None,
                "section_sources": {"pullups": "工程观察（已确认功能假设派生）"},
                "section_hashes": {"pullups": section_hash(raw_pullups)},
                "generated_params_sha256": "sha256:" + "0" * 64,
            },
        }
        return fixture, params

    def test_v022_generated_observations_migrate_to_observed_not_required(self):
        fixture, params = self._old_v022_generated()
        validate_params(params)
        runs, hits, loose = run_rules(fixture, params)
        report = build_report(fixture, runs, hits, loose, "in", "cmd")
        req = report["summary"]["requirements"]
        self.assertEqual(req["required_declared"], 0)
        self.assertEqual(req["required_assessed"], 0)
        self.assertEqual(req["observed_declarations"], 3)
        self.assertEqual(req["origin_notes"]["migrated_observed"], 3)
        self.assertEqual(req["origin_notes"]["legacy_handwritten_required"], 0)
        self.assertFalse(any(f["rule"] == "R-004" for f in report["findings"]))
        md = render_markdown(report, fixture)
        self.assertIn("旧版自动派生迁移为 observed 3 条", md)
        self.assertIn("未声明独立要求", md)

    def test_modified_old_generated_file_is_rejected_with_migration_hint(self):
        fixture, params = self._old_v022_generated()
        params["pullups"].append({"net": "MISO", "rail": "IOVDD", "min_ohm": 1000,
                                  "max_ohm": 10000, "quote": "手加"})
        with self.assertRaises(ValueError) as ctx:
            run_rules(fixture, params)
        message = str(ctx.exception)
        self.assertIn("重新运行 intent", message)
        self.assertIn("旧版", message)

    def test_handwritten_legacy_params_default_required_with_basis(self):
        facts = _variant("100kΩ")
        params = {"schema_version": 2, "pullups": [
            {"net": "NRST", "rail": "+3.3V", "min_ohm": 1000, "max_ohm": 10000}
        ]}
        runs, hits, loose = run_rules(facts, params)
        report = build_report(facts, runs, hits, loose, "in", "cmd")
        item = _req_item(report)
        self.assertEqual(item["origin"], "required")
        self.assertEqual(item["origin_basis"], "legacy_handwritten_default_required")
        self.assertEqual(item["status"], "violated")
        self.assertEqual(report["summary"]["requirements"]["origin_notes"]["legacy_handwritten_required"], 1)


class CrossProjectAndObservedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.facts = build_facts(FIXTURE)
        cls.bf = describe_facts(cls.facts, "tests/fixtures/AD5941-EIS")
        cls.confirmed = apply_answers(cls.bf, _all_yes(cls.bf))
        cls.plan = build_intent_plan(cls.facts, cls.confirmed)

    def test_observed_missing_is_drift_not_spec_conflict(self):
        facts_old = _variant("10kΩ")
        bf_old = describe_facts(facts_old)
        conf_old = apply_answers(bf_old, _all_yes(bf_old))
        plan_old = build_intent_plan(facts_old, conf_old)
        params_old = build_intent(
            facts_old, conf_old, _skip_answers(plan_old), plan=plan_old
        )["params"]
        self.assertEqual(params_old["pullups"][0]["origin"], "observed")
        facts_new = _variant(None)
        runs, hits, loose = run_rules(facts_new, params_old)
        report = build_report(facts_new, runs, hits, loose, "in", "cmd")
        req = report["summary"]["requirements"]
        self.assertEqual(req["required_declared"], 0)
        self.assertEqual(req["observed_declarations"], 1)
        self.assertEqual(req["observed_drift_count"], 1)
        self.assertEqual(req["sections"]["pullups"]["observed_items"][0]["status"], "drift")
        self.assertFalse(any(f["rule"] == "R-004" for f in report["findings"]))
        md = render_markdown(report, facts_new)
        self.assertIn("工程观察漂移 · 上次看见本次未见", md)
        self.assertIn("不推导必须补件", md)

    def test_observed_and_required_same_target_only_required_conflicts(self):
        facts = _variant(None)
        params = {"schema_version": 2, "pullups": [
            {"net": "NRST", "rail": "+3.3V", "origin": "observed", "_from": "R2 10kΩ"},
            {"net": "NRST", "rail": "+3.3V", "origin": "required", "min_ohm": 1000,
             "max_ohm": 10000, "quote": "必须上拉"},
        ]}
        runs, hits, loose = run_rules(facts, params)
        self.assertEqual(len([h for h in hits if h["rule"] == "R-004"]), 1)
        report = build_report(facts, runs, hits, loose, "in", "cmd")
        req = report["summary"]["requirements"]
        self.assertEqual(req["required_violated"], 1)
        self.assertEqual(req["observed_drift_count"], 1)
        self.assertEqual(len([f for f in report["findings"] if f["rule"] == "R-004"]), 1)
        self.assertEqual(_req_item(report)["status"], "violated")

    def test_cli_rejects_cross_project_required_params_without_board_function(self):
        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp)
            bf_path = tp / "confirmed.json"
            bf_path.write_text(json.dumps(self.confirmed, ensure_ascii=False), encoding="utf-8")
            plan = build_intent_plan(self.facts, self.confirmed, requirements=REQ_DOC)
            params = build_intent(
                self.facts, self.confirmed, _skip_answers(plan), plan=plan
            )["params"]
            params["_generated"]["project_digest"] = "sha256:" + "0" * 64
            pp = tp / "cross.json"
            pp.write_text(json.dumps(params, ensure_ascii=False), encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, str(CLI), "review", str(FIXTURE), "--params", str(pp),
                 "--out", str(tp / "r")],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 2, proc.stdout)
            err = json.loads(proc.stdout.strip().splitlines()[-1])["error"]
            self.assertIn("另一个工程版本", err)
            self.assertIn("--compare-observed", err)
            self.assertFalse((tp / "r" / "report.json").exists())
            # --compare-observed must not accept a params set with required entries
            proc = subprocess.run(
                [sys.executable, str(CLI), "review", str(FIXTURE), "--params", str(pp),
                 "--compare-observed", "--out", str(tp / "r2")],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 2, proc.stdout)
            self.assertIn("仅适用于纯工程观察", json.loads(proc.stdout.strip().splitlines()[-1])["error"])

            # pure observed old params can be compared in drift mode, never produce conflicts
            obs_plan = build_intent_plan(self.facts, self.confirmed)
            obs = build_intent(
                self.facts, self.confirmed, _skip_answers(obs_plan), plan=obs_plan
            )["params"]
            obs["_generated"]["project_digest"] = "sha256:" + "0" * 64
            op = tp / "observed_cross.json"
            op.write_text(json.dumps(obs, ensure_ascii=False), encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, str(CLI), "review", str(FIXTURE), "--params", str(op),
                 "--compare-observed", "--out", str(tp / "r3")],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            report = json.loads((tp / "r3" / "report.json").read_text(encoding="utf-8"))
            req = report["summary"]["requirements"]
            self.assertEqual(req["required_declared"], 0)
            self.assertEqual(req["observed_declarations"], 3)
            self.assertIn("current_project_digest", req["comparison"])
            self.assertIn("previous_project_digest", req["comparison"])
            self.assertIn("比较模式", (tp / "r3" / "report.md").read_text(encoding="utf-8"))


class GateAndStateTests(unittest.TestCase):
    def test_netlist_gate_turns_requirements_unverified_and_links(self):
        facts, params, _, _, _ = _run_flow("1kΩ", requirements=REQ_DOC)
        for mismatch in (True,):
            runs, hits, loose = run_rules(facts, params)
            drc = {"summary": {"netlist_errors": 1}}
            apply_netlist_gate(hits, loose, drc)
            report = build_report(facts, runs, hits, loose, "in", "cmd", drc=drc)
            req = report["summary"]["requirements"]
            item = _req_item(report)
            self.assertEqual(req["required_declared"], 1)
            self.assertEqual(req["required_assessed"], 0)
            self.assertEqual(req["required_satisfied"], 0)
            self.assertEqual(req["required_violated"], 0)
            self.assertEqual(req["required_unverified"], 1)
            self.assertEqual(item["status"], "unverified")
            self.assertEqual(item["reason"], "netlist_error_gate")
            self.assertFalse(item["evidence_valid"])
            self.assertEqual(item["raw_calculation"]["status"], "satisfied")
            self.assertIn("Netlist Error", item["detail"])
            self.assertTrue(item["evidence_ids"])
            self.assertEqual(
                req["required_satisfied"] + req["required_violated"] + req["required_unverified"],
                req["required_declared"],
            )
        # out-of-range under gate: same unverified final state, raw calculation kept
        facts3, params3, _, _, _ = _run_flow("100kΩ", requirements=REQ_DOC)
        runs3, hits3, loose3 = run_rules(facts3, params3)
        drc3 = {"summary": {"netlist_errors": 1}}
        apply_netlist_gate(hits3, loose3, drc3)
        report3 = build_report(facts3, runs3, hits3, loose3, "in", "cmd", drc=drc3)
        req3 = report3["summary"]["requirements"]
        self.assertEqual((req3["required_assessed"], req3["required_violated"],
                          req3["required_unverified"]), (0, 0, 1))
        self.assertEqual(_req_item(report3)["raw_calculation"]["status"], "violated")
        self.assertEqual(_req_item(report3)["reason"], "netlist_error_gate")
        # R-009 (declared timing only) is netlist-independent and stays deterministic
        r009 = {"rule": "R-009", "channel": "deterministic", "severity": "P1",
                "claim": "时序间隔不足", "evidence": [], "unknowns": []}
        apply_netlist_gate([r009], [], {"summary": {"netlist_errors": 1}})
        self.assertEqual((r009["channel"], r009["severity"]), ("deterministic", "P1"))

        # missing branch under gate: degraded finding remains a risk, requirement unverified
        facts2, params2, _, _, _ = _run_flow(None, requirements=REQ_DOC)
        runs, hits, loose = run_rules(facts2, params2)
        drc = {"summary": {"netlist_errors": 1}}
        apply_netlist_gate(hits, loose, drc)
        report = build_report(facts2, runs, hits, loose, "in", "cmd", drc=drc)
        r004 = [f for f in report["findings"] if f["rule"] == "R-004"]
        self.assertEqual(len(r004), 1)
        self.assertEqual((r004[0]["severity"], r004[0]["assessment"]["consequence"]),
                         ("P2", "risk_to_verify"))
        req = report["summary"]["requirements"]
        self.assertEqual((req["required_assessed"], req["required_violated"],
                          req["required_unverified"]), (0, 0, 1))
        item = _req_item(report)
        self.assertEqual(item["status"], "unverified")
        self.assertEqual(item["raw_calculation"]["status"], "violated")
        self.assertEqual(item["finding_ids"], [r004[0]["id"]])
        self.assertIn(r004[0]["id"], item["finding_ids"])

    def test_second_run_without_params_clears_previous_outcomes(self):
        facts, params, _, _, _ = _run_flow("1kΩ", requirements=REQ_DOC)
        runs1, hits1, loose1 = run_rules(facts, params)
        rep1 = build_report(facts, runs1, hits1, loose1, "in", "cmd")
        self.assertEqual(rep1["summary"]["requirements"]["required_satisfied"], 1)
        runs2, hits2, loose2 = run_rules(facts, {"schema_version": 2})
        r004 = next(r for r in runs2 if r["rule"] == "R-004")
        self.assertEqual(r004["status"], "not_configured")
        rep2 = build_report(facts, runs2, hits2, loose2, "in", "cmd")
        req2 = rep2["summary"]["requirements"]
        self.assertEqual(req2["required_declared"], 0)
        self.assertEqual(req2["required_assessed"], 0)
        self.assertEqual(req2["observed_declarations"], 0)
        self.assertEqual(req2["sections"]["pullups"]["items"], [])

    def test_good_requirement_links_evidence_and_ids(self):
        facts, params, _, _, _ = _run_flow("1kΩ", requirements=REQ_DOC)
        runs, hits, loose = run_rules(facts, params)
        report = build_report(facts, runs, hits, loose, "in", "cmd")
        item = _req_item(report)
        self.assertEqual(item["requirement_id"], "REQ:PULLUP:NRST->+3.3V")
        self.assertEqual(item["status"], "satisfied")
        self.assertTrue(item["finding_ids"] == [])
        self.assertTrue(item["evidence_ids"])
        evidence_ids = {e["id"] for e in report["evidence"]}
        self.assertTrue(set(item["evidence_ids"]) <= evidence_ids)
        md = render_markdown(report, facts)
        self.assertIn("ID REQ:PULLUP:NRST->+3.3V", md)
        self.assertIn("证据 E-", md)


class BranchAndBoundaryTests(unittest.TestCase):
    def test_exact_boundary_equality_and_single_branch_no_reciprocal_error(self):
        cases = [
            ("6.8k", 1000, 6800, "satisfied"),
            ("6799", 1000, 6800, "satisfied"),
            ("6801", 1000, 6800, "violated"),
        ]
        for value, lo, hi, expected in cases:
            facts = _variant(value)
            params = {"schema_version": 2, "pullups": [
                {"net": "NRST", "rail": "+3.3V", "min_ohm": lo, "max_ohm": hi,
                 "quote": "边界测试", "source": "test"}
            ]}
            runs, hits, loose = run_rules(facts, params)
            report = build_report(facts, runs, hits, loose, "in", "cmd")
            self.assertEqual(_req_item(report)["status"], expected, value)
        for value, lo, hi in (("56k", 56000, 100000), ("100k", 100000, 200000)):
            facts = _variant(value)
            params = {"schema_version": 2, "pullups": [
                {"net": "NRST", "rail": "+3.3V", "min_ohm": lo, "max_ohm": hi,
                 "quote": "边界测试"}
            ]}
            runs, hits, loose = run_rules(facts, params)
            report = build_report(facts, runs, hits, loose, "in", "cmd")
            self.assertEqual(_req_item(report)["status"], "satisfied", value)
            self.assertEqual(_req_item(report)["equivalent_ohm"], float(lo))

    def test_private_series_chain_is_equivalent_path(self):
        base = _variant("1kΩ")["components"]
        # remove the direct R2 so only the series path exists
        base = [c for c in base if c["designator"] != "R2"]
        comps = base + [
            _comp("R2", [("1", "1", "NRST"), ("2", "2", "MID")], value="2kΩ"),
            _comp("R3", [("1", "1", "MID"), ("2", "2", "+3.3V")], value="3kΩ"),
        ]
        facts = _synth_facts(comps)
        params = {"schema_version": 2, "pullups": [
            {"net": "NRST", "rail": "+3.3V", "min_ohm": 1000, "max_ohm": 10000,
             "quote": "串联等效"}
        ]}
        runs, hits, loose = run_rules(facts, params)
        report = build_report(facts, runs, hits, loose, "in", "cmd")
        item = _req_item(report)
        self.assertEqual(item["status"], "satisfied")
        self.assertEqual(item["equivalent_ohm"], 5000.0)
        self.assertIn("R2+R3", " ".join(item["paths"]))

    def test_branched_midpoint_and_multi_terminal_are_unverified_not_hits(self):
        base = [c for c in _variant("1kΩ")["components"] if c["designator"] != "R2"]
        branched = _synth_facts(base + [
            _comp("R2", [("1", "1", "NRST"), ("2", "2", "MID")], value="2kΩ"),
            _comp("R3", [("1", "1", "MID"), ("2", "2", "+3.3V")], value="3kΩ"),
            _comp("R4", [("1", "1", "MID"), ("2", "2", "OTHER")], value="1kΩ"),
        ])
        multi = _synth_facts(base + [
            _comp("R2", [("1", "1", "NRST"), ("2", "2", "A"),
                         ("3", "3", "B"), ("4", "4", "+3.3V")], value="5k"),
        ])
        params = {"schema_version": 2, "pullups": [
            {"net": "NRST", "rail": "+3.3V", "min_ohm": 1000, "max_ohm": 10000,
             "quote": "拓扑不确定"}
        ]}
        for facts, needle in ((branched, "分支"), (multi, "多端器件")):
            runs, hits, loose = run_rules(facts, params)
            self.assertEqual([h for h in hits if h["rule"] == "R-004"], [])
            report = build_report(facts, runs, hits, loose, "in", "cmd")
            self.assertEqual(report["summary"]["requirements"]["required_unverified"], 1)
            self.assertEqual(_req_item(report)["status"], "unverified")
            self.assertIn(needle, _req_item(report)["detail"])

    def test_dnp_zero_tbd_have_distinct_unverified_reasons(self):
        messages = {}
        params = {"schema_version": 2, "pullups": [
            {"net": "NRST", "rail": "+3.3V", "min_ohm": 1000, "max_ohm": 10000,
             "quote": "装配状态"}
        ]}
        for value in ("DNP", "0Ω", "TBD"):
            facts = _variant(value)
            runs, hits, loose = run_rules(facts, params)
            self.assertEqual([h for h in hits if h["rule"] == "R-004"], [])
            report = build_report(facts, runs, hits, loose, "in", "cmd")
            item = _req_item(report)
            self.assertEqual(item["status"], "unverified")
            messages[value] = item["detail"]
        self.assertIn("DNP", messages["DNP"])
        self.assertIn("0Ω", messages["0Ω"])
        self.assertIn("TBD", messages["TBD"])
        self.assertEqual(len(set(messages.values())), 3)

    def test_parallel_observed_from_lists_all_resistors_and_equivalent(self):
        base = [c for c in _variant("1kΩ")["components"] if c["designator"] != "R2"]
        comps = base + [
            _comp("R2", [("1", "1", "NRST"), ("2", "2", "+3.3V")], value="10kΩ"),
            _comp("R3", [("1", "1", "NRST"), ("2", "2", "+3.3V")], value="10kΩ"),
        ]
        facts = _synth_facts(comps)
        bf = describe_facts(facts)
        confirmed = apply_answers(bf, _all_yes(bf))
        plan = build_intent_plan(facts, confirmed)
        self.assertEqual(plan["derived_pullups"][0]["_from"], "R2 10kΩ、R3 10kΩ")
        params = build_intent(facts, confirmed, _skip_answers(plan), plan=plan)["params"]
        self.assertEqual(params["pullups"][0]["origin"], "observed")
        runs, hits, loose = run_rules(facts, params)
        report = build_report(facts, runs, hits, loose, "in", "cmd")
        obs_item = report["summary"]["requirements"]["sections"]["pullups"]["observed_items"][0]
        self.assertEqual(obs_item["status"], "satisfied")
        self.assertEqual(obs_item["_from"], "R2 10kΩ、R3 10kΩ")
        self.assertEqual(obs_item["equivalent_ohm"], 5000.0)
        self.assertIn("R2=10kΩ", " ".join(obs_item["paths"]))

    def test_duplicate_and_conflicting_requirement_ids(self):
        facts = _variant("1kΩ")
        same = {"net": "NRST", "rail": "+3.3V", "origin": "required",
                "min_ohm": 1000, "max_ohm": 10000, "quote": "q", "id": "REQ-RESET"}
        params_dup = {"schema_version": 2, "pullups": [dict(same), dict(same)]}
        runs, hits, loose = run_rules(facts, params_dup)
        report = build_report(facts, runs, hits, loose, "in", "cmd")
        req = report["summary"]["requirements"]
        self.assertEqual(req["required_declared"], 1)
        self.assertEqual(req["required_satisfied"], 1)
        self.assertEqual(req["origin_notes"]["deduplicated"], 1)
        self.assertEqual(_req_item(report)["requirement_id"], "REQ-RESET")
        conflict = dict(same, max_ohm=20000, quote="另一版本")
        params_conf = {"schema_version": 2, "pullups": [dict(same), conflict]}
        runs, hits, loose = run_rules(facts, params_conf)
        report = build_report(facts, runs, hits, loose, "in", "cmd")
        req = report["summary"]["requirements"]
        self.assertEqual(req["required_declared"], 1)
        self.assertEqual(req["required_assessed"], 0)
        self.assertEqual(req["required_unverified"], 1)
        item = _req_item(report)
        self.assertEqual(item["status"], "unverified")
        self.assertEqual(item["reason"], "conflict")
        self.assertEqual(len(item["versions"]), 2)
        self.assertFalse(any(f["rule"] == "R-004" for f in report["findings"]))
        self.assertTrue(item["unknown_ids"])

    def test_requirement_ids_stable_across_board_variants_and_scope_markdown(self):
        ids = []
        for value in ("100kΩ", None, "1kΩ"):
            facts, params, _, _, _ = _run_flow(value, requirements=REQ_DOC)
            runs, hits, loose = run_rules(facts, params)
            report = build_report(facts, runs, hits, loose, "in", "cmd")
            ids.append(_req_item(report)["requirement_id"])
            self.assertEqual(report["summary"]["requirements"]["scope"]["rules"], ["R-004"])
            self.assertIn("仅统计已声明的上拉独立要求", report["summary"]["requirements"]["note"])
        self.assertEqual(ids, ["REQ:PULLUP:NRST->+3.3V"] * 3)

    def test_report_markdown_single_bound_uses_inequality_not_none(self):
        facts = _variant("1kΩ")
        for spec, text in (
            ({"max_ohm": 10000}, "≤ 10000 Ω"),
            ({"min_ohm": 1000}, "≥ 1000 Ω"),
            ({"min_ohm": 1000, "max_ohm": 10000}, "（1000–10000 Ω）"),
        ):
            params = {"schema_version": 2, "pullups": [
                {"net": "NRST", "rail": "+3.3V", "quote": "边界显示", **spec}
            ]}
            runs, hits, loose = run_rules(facts, params)
            report = build_report(facts, runs, hits, loose, "in", "cmd")
            md = render_markdown(report, facts)
            self.assertIn(text, md)
            self.assertNotIn("None–", md)


if __name__ == "__main__":
    unittest.main()
