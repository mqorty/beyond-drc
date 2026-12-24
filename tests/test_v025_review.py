"""v0.25.0 fixes for the deep review of v0.24.0.

Covers: exact resistance/boundary parsing, complete path enumeration and
explicit budget exhaustion, compare-mode input projection, answers/formal-intent
requirement binding, origin-scoped evidence links, local conflict attribution
and per-run evaluation state.
"""
import copy
import itertools
import json
import random
import subprocess
import sys
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

from bdrc import rules as rules_module  # noqa: E402
from bdrc.describe import apply_answers, describe_facts  # noqa: E402
from bdrc.eprj3 import build_facts  # noqa: E402
from bdrc.intent import build_intent, build_intent_plan, normalize_requirements  # noqa: E402
from bdrc.origins import (  # noqa: E402
    compare_observed_projection,
    requirement_signature,
    requirement_spec_digest,
    requirements_snapshot,
    verify_generated_requirements,
)
from bdrc.report import build_report, render_markdown  # noqa: E402
from bdrc.rules import (  # noqa: E402
    parse_resistance,
    parse_resistance_exact,
    rule_pullup_network,
    run_rules,
    validate_params,
)
from test_v021_review import FIXTURE, _all_yes, _answer_plan  # noqa: E402
from test_v023_requirements import REQ_DOC, _comp, _skip_answers, _synth_facts, _variant  # noqa: E402

CLI = ROOT / "scripts" / "beyond_drc.py"
N, V = "NRST", "+3.3V"


def _res(index, a, b, value):
    return _comp(f"R{index}", [("1", "1", a), ("2", "2", b)], value=value)


def _req_params(*, lo=1000, hi=10000, quote="fixture"):
    return {
        "schema_version": 2,
        "pullups": [{
            "net": N, "rail": V, "origin": "required",
            "min_ohm": lo, "max_ohm": hi, "quote": quote, "source": "test",
        }],
    }


def _run_pullup(additions, params, *, conflict=None, mutate=None):
    comps = [c for c in _variant(None)["components"] if c["designator"] != "R2"]
    facts = _synth_facts(comps + additions)
    if conflict:
        facts["project"]["value_conflicts"] = [{"field": "value", "designator": conflict}]
    if mutate:
        mutate(facts)
    runs, hits, loose = run_rules(facts, params)
    report = build_report(facts, runs, hits, loose, "in", "cmd")
    item = report["summary"]["requirements"]["sections"]["pullups"]["items"][0]
    r004 = [h for h in report["findings"] if h["rule"] == "R-004"]
    return facts, report, item, r004


def _chain(build_res, n, *, net=N, rail=V, value="1k"):
    nodes = [net] + [f"M{i}" for i in range(1, n)] + [rail]
    return [build_res(i + 1, a, b, value) for i, (a, b) in enumerate(zip(nodes, nodes[1:]))]


def _parallel_branches(build_res, n, *, value="16k"):
    branches = []
    for j in range(n):
        mid = f"X{j}"
        branches += [
            build_res(2 * j + 1, N, mid, value),
            build_res(2 * j + 2, mid, V, value),
        ]
    return branches


class ExactResistanceTests(unittest.TestCase):
    def test_decimal_and_rkm_parse_to_exact_integers(self):
        self.assertEqual(parse_resistance_exact("4020"), Fraction(4020))
        self.assertEqual(parse_resistance_exact("4020Ω"), Fraction(4020))
        self.assertEqual(parse_resistance_exact("4.02k"), Fraction(4020))
        self.assertEqual(parse_resistance_exact("4k02"), Fraction(4020))
        self.assertEqual(parse_resistance_exact("4.7k"), Fraction(4700))
        self.assertEqual(parse_resistance_exact("4k7"), Fraction(4700))
        self.assertEqual(parse_resistance_exact("1M"), Fraction(1000000))
        self.assertEqual(parse_resistance_exact("100R"), Fraction(100))
        self.assertEqual(parse_resistance_exact("0Ω"), Fraction(0))
        self.assertIsNone(parse_resistance_exact("10nF"))
        self.assertEqual(parse_resistance("4.02k"), 4020.0)
        self.assertEqual(parse_resistance("4k02"), 4020.0)

    def test_boundary_4020_formats_and_neighbors(self):
        for value in ("4020", "4.02k", "4k02"):
            _, _, item, hits = _run_pullup(
                [_res(1, N, V, value)], _req_params(lo=4020, hi=10000)
            )
            self.assertEqual(item["status"], "satisfied", value)
            self.assertEqual(item["equivalent_ohm"], 4020.0)
            self.assertEqual(hits, [], value)
        # just below lower bound -> definite violation
        _, _, item, hits = _run_pullup(
            [_res(1, N, V, "4.019k")], _req_params(lo=4020, hi=10000)
        )
        self.assertEqual((item["status"], hits[0]["severity"]), ("violated", "P2"))
        # just above upper bound -> definite violation even when the JSON bound
        # is written as float 4020.0
        _, _, item, hits = _run_pullup(
            [_res(1, N, V, "4021")], _req_params(lo=1000, hi=4020.0)
        )
        self.assertEqual((item["status"], hits[0]["severity"]), ("violated", "P2"))
        # JSON bound 4020.0 equals decimal value 4.02k exactly
        _, _, item, hits = _run_pullup(
            [_res(1, N, V, "4.02k")], _req_params(lo=4020.0, hi=4020.0)
        )
        self.assertEqual((item["status"], hits), ("satisfied", []))

    def test_901_synthetic_grid_has_no_false_boundary_conflicts(self):
        facts = _variant(None)
        facts["components"].append(_res(1, N, V, "1k"))
        comp = next(c for c in facts["components"] if c["designator"] == "R1")
        for cents in range(100, 1001):
            ohms = cents * 10  # 1.00 kΩ .. 10.00 kΩ in 10 Ω steps (901 inputs)
            text = f"{cents // 100}.{cents % 100:02d}k"
            comp["value"] = text
            params = _req_params(lo=ohms, hi=ohms)
            hits, unknowns = rule_pullup_network(facts, params)
            outcome = facts["_evaluations"]["pullups"][0]
            self.assertEqual(hits, [], text)
            self.assertEqual(outcome["status"], "satisfied", text)

    def test_parallel_4020_from_two_branches_matches_single_value(self):
        additions = [
            _res(1, N, V, "8.04k"),
            _res(2, N, V, "8.04k"),
        ]
        _, _, item, hits = _run_pullup(additions, _req_params(lo=4020, hi=10000))
        self.assertEqual((item["status"], item["equivalent_ohm"], hits), ("satisfied", 4020.0, []))


class SearchCompletenessTests(unittest.TestCase):
    def test_eight_nine_and_mixed_long_chain(self):
        _, _, item8, hits8 = _run_pullup(_chain(_res, 8), _req_params())
        self.assertEqual((item8["status"], item8["equivalent_ohm"], hits8), ("satisfied", 8000.0, []))
        _, _, item9, hits9 = _run_pullup(_chain(_res, 9), _req_params())
        self.assertEqual((item9["status"], item9["equivalent_ohm"], hits9), ("satisfied", 9000.0, []))
        mixed = _chain(_res, 9) + [_res(20, N, V, "1k")]
        _, _, item, hits = _run_pullup(mixed, _req_params())
        self.assertEqual(item["status"], "violated")
        self.assertEqual(item["equivalent_ohm"], 900.0)
        self.assertEqual(len(item["paths"]), 2)
        self.assertEqual(len(hits), 1)
        self.assertIn("900Ω", hits[0]["claim"])

    def test_parallel_32_and_33_branches(self):
        _, _, item32, hits32 = _run_pullup(_parallel_branches(_res, 32), _req_params())
        self.assertEqual((item32["status"], item32["equivalent_ohm"], len(item32["paths"])),
                         ("satisfied", 1000.0, 32))
        self.assertEqual(hits32, [])
        _, _, item33, hits33 = _run_pullup(_parallel_branches(_res, 33), _req_params())
        self.assertEqual(item33["status"], "violated")
        self.assertEqual(len(item33["paths"]), 33)
        self.assertAlmostEqual(item33["equivalent_ohm"], 32000.0 / 33, places=6)
        self.assertLess(item33["equivalent_ohm"], 1000.0)
        self.assertEqual(len(hits33), 1)

    def test_record_order_invariance(self):
        branches = _parallel_branches(_res, 33)
        rng = random.Random(20261224)
        shuffled = list(branches)
        rng.shuffle(shuffled)
        for additions in (branches, list(reversed(branches)), shuffled):
            _, _, item, hits = _run_pullup(additions, _req_params())
            self.assertEqual(item["status"], "violated")
            self.assertAlmostEqual(item["equivalent_ohm"], 32000.0 / 33, places=6)
            self.assertEqual(len(item["paths"]), 33)
            self.assertEqual(len(hits), 1)
        # mixed long chain + direct branch in reversed record order
        mixed = _chain(_res, 9) + [_res(20, N, V, "1k")]
        for additions in (mixed, list(reversed(mixed))):
            _, _, item, _ = _run_pullup(additions, _req_params())
            self.assertEqual((item["status"], item["equivalent_ohm"]), ("violated", 900.0))

    def test_search_budget_exhaustion_is_unverified_and_keeps_paths(self):
        facts = _synth_facts(
            [c for c in _variant(None)["components"] if c["designator"] != "R2"]
            + _parallel_branches(_res, 3)
        )
        params = _req_params()
        with mock.patch.object(rules_module, "PULLUP_MAX_PATHS", 2):
            runs, hits, loose = run_rules(facts, params)
        report = build_report(facts, runs, hits, loose, "in", "cmd")
        item = report["summary"]["requirements"]["sections"]["pullups"]["items"][0]
        self.assertEqual(item["status"], "unverified")
        self.assertEqual(item["reason"], "evidence_gap")
        self.assertIn("支路搜索未完成", item["detail"])
        self.assertIn("路径数超过上限", item["detail"])
        self.assertIn("不能证明支路缺失", item["detail"])
        self.assertEqual(len(item["paths"]), 2)
        self.assertFalse(any(f["rule"] == "R-004" for f in report["findings"]))
        # edge budget: a chain longer than the budget cannot become a missing
        # branch P1 conclusion either
        facts2 = _synth_facts(
            [c for c in _variant(None)["components"] if c["designator"] != "R2"]
            + _chain(_res, 4)
        )
        with mock.patch.object(rules_module, "PULLUP_MAX_EDGES", 2):
            runs2, hits2, loose2 = run_rules(facts2, params)
        report2 = build_report(facts2, runs2, hits2, loose2, "in", "cmd")
        item2 = report2["summary"]["requirements"]["sections"]["pullups"]["items"][0]
        self.assertEqual(item2["status"], "unverified")
        self.assertIn("路径长度超过上限", item2["detail"])
        self.assertFalse(any(f["rule"] == "R-004" for f in report2["findings"]))


class CompareModeProjectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.facts = build_facts(FIXTURE)
        cls.bf = describe_facts(cls.facts, "tests/fixtures/AD5941-EIS")
        cls.confirmed = apply_answers(cls.bf, _all_yes(cls.bf))
        cls.plan = build_intent_plan(cls.facts, cls.confirmed)
        cls.old_board = _variant("10kΩ")
        cls.old_bf = describe_facts(cls.old_board)
        cls.old_conf = apply_answers(cls.old_bf, _all_yes(cls.old_bf))
        cls.old_plan = build_intent_plan(cls.old_board, cls.old_conf)
        cls.observed_params = build_intent(
            cls.old_board, cls.old_conf, _skip_answers(cls.old_plan), plan=cls.old_plan
        )["params"]

    def test_projection_keeps_only_observed_pullups_and_lists_ignored_sections(self):
        params = copy.deepcopy(self.observed_params)
        params["timing"] = {"A": [0, 1], "B": [1, 2]}
        params["sequence_requirements"] = [{"first": "A", "second": "B", "min_delay_ms": 10}]
        params["rc_models"] = [{"name": "RC", "target": "NRST"}]
        projected, info = compare_observed_projection(params)
        self.assertEqual(set(projected), {"schema_version", "pullups"})
        self.assertTrue(all(p["origin"] == "observed" for p in projected["pullups"]))
        ignored = info["projection"]["ignored_sections"]
        for section in ("timing", "sequence_requirements", "rc_models"):
            self.assertIn(section, ignored)
        self.assertIn("timing", info["note"])
        # the pushed-back params still fail schema? projection output itself is valid
        validate_params(projected)

    def test_projection_rejects_required_mixed_and_empty(self):
        required = _req_params()
        with self.assertRaises(ValueError) as ctx:
            compare_observed_projection(required)
        self.assertIn("仅适用于纯工程观察", str(ctx.exception))
        self.assertIn("REQ:PULLUP:NRST->+3.3V", str(ctx.exception))
        mixed = {
            "schema_version": 2,
            "pullups": [
                {"net": N, "rail": V, "origin": "observed", "_from": "R2 10kΩ"},
                {"net": N, "rail": V, "origin": "required", "min_ohm": 1000,
                 "max_ohm": 10000, "quote": "q"},
            ],
        }
        with self.assertRaises(ValueError):
            compare_observed_projection(mixed)
        with self.assertRaises(ValueError):
            compare_observed_projection({"schema_version": 2, "timing": {"A": 1}})

    def test_observed_value_and_path_drift_are_classified(self):
        # value change: R2 10kΩ -> 100kΩ is a difference, not a spec conflict
        facts_same = _variant("10kΩ")
        runs, hits, loose = run_rules(facts_same, self.observed_params)
        report = build_report(facts_same, runs, hits, loose, "in", "cmd")
        req = report["summary"]["requirements"]
        self.assertEqual(req["observed_drift_count"], 0)
        self.assertEqual(req["sections"]["pullups"]["observed_items"][0]["status"], "satisfied")
        self.assertEqual(report["findings"], [])

        facts_changed = _variant("100kΩ")
        runs, hits, loose = run_rules(facts_changed, self.observed_params)
        report = build_report(facts_changed, runs, hits, loose, "in", "cmd")
        req = report["summary"]["requirements"]
        item = req["sections"]["pullups"]["observed_items"][0]
        self.assertEqual((item["status"], item["drift_kind"]), ("drift", "value_changed"))
        self.assertIn("R2 记录 10kΩ，当前 100kΩ", item["detail"])
        self.assertEqual(req["required_declared"], 0)
        self.assertEqual(req["observed_drift_count"], 1)
        self.assertEqual(req["sections"]["pullups"]["observed_drift_kinds"]["value_changed"], 1)
        self.assertEqual(req["observed_drift"][0]["drift_kind"], "value_changed")
        self.assertEqual(report["findings"], [])
        md = render_markdown(report, facts_changed)
        self.assertIn("工程观察差异 · 阻值变化 · 不计入分母", md)
        self.assertIn("仅现状差异，不推导必须改回", md)

        # path change: branch R2 replaced by R3 of same value
        base = [c for c in _variant("10kΩ")["components"] if c["designator"] != "R2"]
        facts_path = _synth_facts(base + [_res(3, N, V, "10kΩ")])
        runs, hits, loose = run_rules(facts_path, self.observed_params)
        report = build_report(facts_path, runs, hits, loose, "in", "cmd")
        item = report["summary"]["requirements"]["sections"]["pullups"]["observed_items"][0]
        self.assertEqual((item["status"], item["drift_kind"]), ("drift", "path_changed"))
        self.assertIn("路径变化", item["detail"])
        self.assertIn("工程观察差异 · 路径变化 · 不计入分母", render_markdown(report, facts_path))

    def _run(self, *args):
        return subprocess.run(
            [sys.executable, str(CLI), *args],
            capture_output=True, text=True, encoding="utf-8",
        )

    def test_cli_compare_projection_ignores_rc_and_timing_and_blocks_bad_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp)
            bf_path = tp / "confirmed.json"
            bf_path.write_text(json.dumps(self.confirmed, ensure_ascii=False), encoding="utf-8")
            # normal intent with rc_models/signals/rails/roles answered
            plan_rc = build_intent_plan(self.facts, self.confirmed)
            rc_params = build_intent(
                self.facts, self.confirmed, _answer_plan(plan_rc), plan=plan_rc
            )["params"]
            self.assertIn("rc_models", rc_params)
            self.assertTrue(all(p["origin"] == "observed" for p in rc_params["pullups"]))
            rc_path = tp / "rc_intent.json"
            rc_path.write_text(json.dumps(rc_params, ensure_ascii=False), encoding="utf-8")
            out = tp / "rc_compare"
            proc = self._run(
                "review", str(FIXTURE), "--params", str(rc_path),
                "--compare-observed", "--out", str(out),
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            report = json.loads((out / "report.json").read_text(encoding="utf-8"))
            req = report["summary"]["requirements"]
            comp = req["comparison"]
            self.assertEqual(comp["mode"], "observed_branch_drift")
            ignored = comp["projection"]["ignored_sections"]
            self.assertIn("rc_models", ignored)
            self.assertEqual(req["required_declared"], 0)
            runs = {r["rule"]: r for r in report["rule_runs"]}
            self.assertEqual(runs["R-011"]["status"], "not_configured")
            self.assertFalse(any(f["rule"] == "R-011" for f in report["findings"]))
            md = (out / "report.md").read_text(encoding="utf-8")
            self.assertIn("比较模式", md)
            self.assertIn("rc_models", md)
            self.assertIn("被忽略、不参与规则执行", md)

            # manually appended timing would fire R-009 deterministically on any
            # board; compare mode must ignore it and never produce that finding
            timed = copy.deepcopy(rc_params)
            timed["timing"] = {"A": [0, 1], "B": [1, 2]}
            timed["sequence_requirements"] = [{"first": "A", "second": "B", "min_delay_ms": 10}]
            timed_path = tp / "timed.json"
            timed_path.write_text(json.dumps(timed, ensure_ascii=False), encoding="utf-8")
            normal = tp / "timed_normal"
            proc = self._run("review", str(FIXTURE), "--params", str(timed_path), "--out", str(normal))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            normal_report = json.loads((normal / "report.json").read_text(encoding="utf-8"))
            self.assertTrue(any(f["rule"] == "R-009" for f in normal_report["findings"]))
            compared = tp / "timed_compare"
            proc = self._run(
                "review", str(FIXTURE), "--params", str(timed_path),
                "--compare-observed", "--out", str(compared),
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            compared_report = json.loads((compared / "report.json").read_text(encoding="utf-8"))
            self.assertFalse(any(f["rule"] == "R-009" for f in compared_report["findings"]))
            c_runs = {r["rule"]: r for r in compared_report["rule_runs"]}
            self.assertEqual(c_runs["R-009"]["status"], "not_configured")
            ignored = compared_report["summary"]["requirements"]["comparison"]["projection"]["ignored_sections"]
            self.assertIn("timing", ignored)
            self.assertIn("sequence_requirements", ignored)
            # provenance still reports the manual section addition honestly
            prov = compared_report["meta"]["input"]["params"]["provenance"]
            self.assertIn("timing", prov["added_sections"] + prov["modified_sections"])

            # same-board required intent with the compare flag is rejected
            plan_req = build_intent_plan(self.facts, self.confirmed, requirements=REQ_DOC)
            req_params = build_intent(
                self.facts, self.confirmed, _skip_answers(plan_req), plan=plan_req
            )["params"]
            req_path = tp / "req.json"
            req_path.write_text(json.dumps(req_params, ensure_ascii=False), encoding="utf-8")
            proc = self._run(
                "review", str(FIXTURE), "--params", str(req_path),
                "--compare-observed", "--out", str(tp / "req_compare"),
            )
            self.assertEqual(proc.returncode, 2, proc.stdout)
            err = json.loads(proc.stdout.strip().splitlines()[-1])["error"]
            self.assertIn("仅适用于纯工程观察", err)
            self.assertIn("required", err)
            self.assertFalse((tp / "req_compare" / "report.json").exists())

            # compare flag without any params is rejected
            proc = self._run(
                "review", str(FIXTURE), "--compare-observed", "--out", str(tp / "no_params"),
            )
            self.assertEqual(proc.returncode, 2, proc.stdout)
            err = json.loads(proc.stdout.strip().splitlines()[-1])["error"]
            self.assertIn("需要同时提供 --params", err)
            self.assertFalse((tp / "no_params" / "report.json").exists())


class SpecBindingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.facts = build_facts(FIXTURE)
        cls.bf = describe_facts(cls.facts, "tests/fixtures/AD5941-EIS")
        cls.confirmed = apply_answers(cls.bf, _all_yes(cls.bf))
        cls.plan_req = build_intent_plan(cls.facts, cls.confirmed, requirements=REQ_DOC)
        cls.plan_empty = build_intent_plan(cls.facts, cls.confirmed)

    def _complete_answers(self, plan):
        return {
            "schema_version": "1.0",
            "project": {"digest": plan["project_digest"]},
            "board_function": {"confirmation_digest": plan["bf_confirmation_digest"]},
            "requirements_digest": plan["requirements_digest"],
            "requirements_snapshot": copy.deepcopy(plan["requirements_snapshot"]),
            "answers": {q["id"]: {"skip": True} for q in plan["questions"]},
        }

    def test_answers_missing_digest_keeps_snapshot_is_rejected(self):
        # created on a draft WITH requirements, then digest removed; merging
        # against a no-requirements draft must not silently drop the spec
        answers = self._complete_answers(self.plan_req)
        del answers["requirements_digest"]
        with self.assertRaises(ValueError) as ctx:
            build_intent(self.facts, self.confirmed, answers, plan=self.plan_empty)
        message = str(ctx.exception)
        self.assertIn("成对提供", message)
        self.assertIn("requirements_digest", message)
        self.assertIn("裁剪答卷", message)
        # same cropped answers against the original plan are rejected too
        with self.assertRaises(ValueError) as ctx2:
            build_intent(self.facts, self.confirmed, answers, plan=self.plan_req)
        self.assertIn("成对提供", str(ctx2.exception))

    def test_answers_missing_snapshot_or_conflicting_snapshot_rejected(self):
        answers = self._complete_answers(self.plan_req)
        del answers["requirements_snapshot"]
        with self.assertRaises(ValueError) as ctx:
            build_intent(self.facts, self.confirmed, answers, plan=self.plan_req)
        self.assertIn("缺少 requirements_snapshot", str(ctx.exception))
        answers2 = self._complete_answers(self.plan_req)
        answers2["requirements_snapshot"][0]["max_ohm"] = 20000
        with self.assertRaises(ValueError) as ctx2:
            build_intent(self.facts, self.confirmed, answers2, plan=self.plan_req)
        self.assertIn("requirements_snapshot 与 requirements_digest 不一致", str(ctx2.exception))
        # complete paired answers still work
        result = build_intent(
            self.facts, self.confirmed, self._complete_answers(self.plan_req),
            plan=self.plan_req,
        )
        self.assertEqual(len([p for p in result["params"]["pullups"] if p["origin"] == "required"]), 1)

    def test_legacy_unbound_answers_allowed_only_without_any_requirement(self):
        legacy = {
            "schema_version": "1.0",
            "project": {"digest": self.plan_empty["project_digest"]},
            "board_function": {"confirmation_digest": self.plan_empty["bf_confirmation_digest"]},
            "answers": {q["id"]: {"skip": True} for q in self.plan_empty["questions"]},
        }
        result = build_intent(self.facts, self.confirmed, legacy, plan=self.plan_empty)
        self.assertEqual(result["generated"]["requirements_digest"], requirement_spec_digest([]))
        with self.assertRaises(ValueError):
            build_intent(self.facts, self.confirmed, legacy, plan=self.plan_req)

    def _cli_review_intent(self, tmp_path, params):
        tmp_path.mkdir(parents=True, exist_ok=True)
        path = tmp_path / "intent.json"
        path.write_text(json.dumps(params, ensure_ascii=False), encoding="utf-8")
        out = tmp_path / "review"
        proc = subprocess.run(
            [sys.executable, str(CLI), "review", str(FIXTURE), "--params", str(path),
             "--out", str(out)],
            capture_output=True, text=True, encoding="utf-8",
        )
        return path, out, proc

    def test_formal_intent_removal_and_modification_rejected_addition_recorded(self):
        params = build_intent(
            self.facts, self.confirmed, _skip_answers(self.plan_req), plan=self.plan_req
        )["params"]
        binding = verify_generated_requirements(params)
        self.assertTrue(binding["bound"] and binding["verified"])
        self.assertEqual(binding["snapshot_ids"], ["REQ:PULLUP:NRST->+3.3V"])
        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp)
            removed = copy.deepcopy(params)
            removed["pullups"] = [p for p in removed["pullups"] if p.get("origin") != "required"]
            _, out_r, proc = self._cli_review_intent(tp / "removed", removed)
            self.assertEqual(proc.returncode, 2, proc.stdout)
            err = json.loads(proc.stdout.strip().splitlines()[-1])["error"]
            self.assertIn("已绑定的独立要求被删改", err)
            self.assertIn("移除 REQ:PULLUP:NRST->+3.3V", err)
            self.assertFalse((out_r / "report.json").exists())

            changed = copy.deepcopy(params)
            for entry in changed["pullups"]:
                if entry.get("origin") == "required":
                    entry["max_ohm"] = 20000
            _, out_c, proc = self._cli_review_intent(tp / "changed", changed)
            self.assertEqual(proc.returncode, 2, proc.stdout)
            err = json.loads(proc.stdout.strip().splitlines()[-1])["error"]
            self.assertIn("已绑定的独立要求被删改", err)
            self.assertIn("修改 REQ:PULLUP:NRST->+3.3V", err)
            self.assertFalse((out_c / "report.json").exists())

            # explicit addition is allowed; binding and provenance are recorded
            # separately (content verification vs section source)
            added = copy.deepcopy(params)
            added["pullups"].append({
                "net": "DVDD", "rail": "AVDD", "origin": "required",
                "min_ohm": 1000, "max_ohm": 10000, "quote": "手写补充要求",
            })
            _, out_a, proc = self._cli_review_intent(tp / "added", added)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            report = json.loads((out_a / "report.json").read_text(encoding="utf-8"))
            meta = report["meta"]["input"]["params"]
            self.assertTrue(meta["requirements_binding"]["verified"])
            self.assertEqual(meta["requirements_binding"]["removed"], [])
            self.assertEqual(meta["requirements_binding"]["changed"], [])
            self.assertEqual(
                meta["requirements_binding"]["added"], ["REQ:PULLUP:DVDD->AVDD"]
            )
            self.assertIn("显式补充 1 条", meta["requirements_binding"]["summary"])
            # section source verification independently notices pullups changed
            self.assertIn("pullups", meta["provenance"]["modified_sections"])
            self.assertIn(
                "原绑定独立要求 1 条完整保留", report["summary"]["requirements"]["binding"]["summary"]
            )
            md = (out_a / "report.md").read_text(encoding="utf-8")
            self.assertIn("规格绑定校验：原绑定独立要求 1 条完整保留", md)

    def test_numeric_equivalent_requirement_versions_are_not_a_conflict(self):
        snap_a = requirements_snapshot([{
            "id": "REQ-X", "net": N, "rail": V,
            "min_ohm": 1000, "max_ohm": 10000, "quote": "q", "source": "s",
        }])
        snap_b = requirements_snapshot([{
            "id": "REQ-X", "net": N, "rail": V,
            "min_ohm": 1000.0, "max_ohm": 10000.0, "quote": "q", "source": "s",
        }])
        self.assertEqual(requirement_spec_digest(snap_a), requirement_spec_digest(snap_b))
        self.assertEqual(
            requirement_signature({"min_ohm": 1000, "max_ohm": 10000}),
            requirement_signature({"min_ohm": 1000.0, "max_ohm": 10000.0}),
        )
        facts = _variant("1kΩ")
        params = {
            "schema_version": 2,
            "pullups": [
                {"net": N, "rail": V, "origin": "required", "min_ohm": 1000,
                 "max_ohm": 10000, "quote": "q1", "id": "REQ-X"},
                {"net": N, "rail": V, "origin": "required", "min_ohm": 1000.0,
                 "max_ohm": 10000.0, "quote": "q1", "id": "REQ-X"},
            ],
        }
        validate_params(params)
        runs, hits, loose = run_rules(facts, params)
        report = build_report(facts, runs, hits, loose, "in", "cmd")
        req = report["summary"]["requirements"]
        self.assertEqual(req["required_declared"], 1)
        self.assertEqual(req["required_satisfied"], 1)
        self.assertEqual(req["required_unverified"], 0)
        self.assertEqual(req["origin_notes"]["conflicts"], [])
        self.assertEqual(req["origin_notes"]["deduplicated"], 1)
        self.assertFalse(any(f["rule"] == "R-004" for f in report["findings"]))
        # a real numeric change with the same ID still conflicts
        params_conflict = copy.deepcopy(params)
        params_conflict["pullups"][1]["max_ohm"] = 12000.0
        runs, hits, loose = run_rules(facts, params_conflict)
        report = build_report(facts, runs, hits, loose, "in", "cmd")
        self.assertEqual(report["summary"]["requirements"]["required_unverified"], 1)
        self.assertIn("REQ-X", report["summary"]["requirements"]["origin_notes"]["conflicts"])


class EvidenceAttributionTests(unittest.TestCase):
    def test_unrelated_value_conflict_does_not_lower_this_requirement(self):
        additions = [_res(1, N, V, "100k"), _res(99, "A", "B", "2k")]
        facts, report, item, hits = _run_pullup(
            additions, _req_params(), conflict="R99"
        )
        self.assertEqual(item["status"], "violated")
        self.assertEqual(item["equivalent_ohm"], 100000.0)
        self.assertEqual(len(hits), 1)
        self.assertEqual((hits[0]["severity"], hits[0]["channel"]), ("P2", "deterministic"))
        # global project-level conflict note is preserved separately
        self.assertTrue(any(
            u["about"] == "project" and "属性冲突" in u["missing"]
            for u in report["unknowns"]
        ))
        # the same conflict on the actual branch does lower trust to unverified
        facts_r, report_r, item_r, hits_r = _run_pullup(
            additions, _req_params(), conflict="R1"
        )
        self.assertEqual(item_r["status"], "unverified")
        self.assertEqual(hits_r, [])
        self.assertIn("阻值/属性冲突", item_r["detail"])

    def test_cross_category_id_collision_does_not_leak_findings_or_evidence(self):
        facts = _variant("10kΩ")
        params = {
            "schema_version": 2,
            "pullups": [
                {
                    "net": N, "rail": V, "origin": "required",
                    "id": "OBS:PULLUP:NRST->+3.3V",
                    "min_ohm": 1000, "max_ohm": 5000,
                    "quote": "显式 ID 与自动观察同名", "source": "test",
                },
                {
                    "net": N, "rail": V, "origin": "observed",
                    "_from": "R2 10kΩ",
                },
            ],
        }
        validate_params(params)
        runs, hits, loose = run_rules(facts, params)
        report = build_report(facts, runs, hits, loose, "in", "cmd")
        pull = report["summary"]["requirements"]["sections"]["pullups"]
        required_item = pull["items"][0]
        observed_item = pull["observed_items"][0]
        self.assertEqual(required_item["requirement_id"], "OBS:PULLUP:NRST->+3.3V")
        self.assertEqual(observed_item["observation_id"], "OBS:PULLUP:NRST->+3.3V")
        self.assertEqual(required_item["status"], "violated")
        self.assertEqual(observed_item["status"], "satisfied")
        self.assertEqual(len(required_item["finding_ids"]), 1)
        f_id = required_item["finding_ids"][0]
        self.assertIn(f_id, {f["id"] for f in report["findings"]})
        # observation must not inherit the requirement's finding / unknown / evidence
        self.assertEqual(observed_item["finding_ids"], [])
        self.assertEqual(observed_item["unknown_ids"], [])
        self.assertNotIn(f_id, json.dumps(observed_item, ensure_ascii=False))
        self.assertTrue(observed_item["evidence_ids"])

    def test_delayed_reverse_order_render_uses_own_run_state(self):
        facts = _variant("1kΩ")
        params = _req_params()
        runs1, hits1, loose1 = run_rules(facts, params)
        runs2, hits2, loose2 = run_rules(facts, {"schema_version": 2})
        # render round 2 first (facts state now has no evaluations), then round 1
        rep2 = build_report(facts, runs2, hits2, loose2, "in", "cmd")
        rep1 = build_report(facts, runs1, hits1, loose1, "in", "cmd")
        self.assertEqual(rep2["summary"]["requirements"]["required_declared"], 0)
        self.assertEqual(rep2["summary"]["requirements"]["required_assessed"], 0)
        req1 = rep1["summary"]["requirements"]
        self.assertEqual(req1["required_declared"], 1)
        self.assertEqual(req1["required_satisfied"], 1)
        self.assertEqual(req1["required_assessed"], 1)
        self.assertEqual(req1["sections"]["pullups"]["items"][0]["status"], "satisfied")
        # facts' current state is still the later round; rendering round 1 again
        # remains stable and does not pick up the later round's empty state
        rep1_again = build_report(facts, runs1, hits1, loose1, "in", "cmd")
        self.assertEqual(
            rep1_again["summary"]["requirements"]["required_satisfied"], 1
        )


if __name__ == "__main__":
    unittest.main()
