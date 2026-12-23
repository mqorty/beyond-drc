"""Tests for v0.16.0 intent generation (confirmed board function -> --params intent)."""
import copy
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from bdrc.describe import apply_answers, describe_facts  # noqa: E402
from bdrc.eprj3 import build_facts  # noqa: E402
from bdrc.intent import (  # noqa: E402
    answers_template,
    build_intent,
    build_intent_draft,
    build_intent_plan,
    validate_intent_answers,
)
from bdrc.rules import validate_params  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "AD5941-EIS"
CLI = ROOT / "scripts" / "beyond_drc.py"


def all_yes(bf):
    return {
        "schema_version": "1.0",
        "project": {"digest": bf["project"]["digest"]},
        "answers": {q["id"]: {"answer": "yes"} for q in bf["questions"]},
    }


GOOD_ANSWERS = {
    "I-01": {"value": [3.13, 3.47]},
    "I-02": {"value": [3.13, 3.47]},
    "I-03": {"value": [1.71, 1.89]},
    "I-04": {"value": [1.71, 1.89]},
    "I-05": {"value": [1.71, 1.89]},
    "I-06": {"value": [1.71, 1.89]},
    "I-07": {
        "value": {
            "vstep_v": [1.71, 1.89],
            "vth_v": [0.6, 0.9],
            "min_release_ms": 1,
            "max_release_ms": 20,
        }
    },
    "I-08": {"value": "IOVDD"},
    "I-09": {"value": "IOVDD"},
}


class IntentBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.facts = build_facts(FIXTURE)
        cls.bf = describe_facts(cls.facts, "tests/fixtures/AD5941-EIS")
        cls.confirmed = apply_answers(cls.bf, all_yes(cls.bf))
        cls.plan = build_intent_plan(cls.facts, cls.confirmed)

    def answers(self, overrides=None):
        base = json.loads(json.dumps(answers_template(self.plan)))
        for qid, value in (overrides if overrides is not None else GOOD_ANSWERS).items():
            base["answers"][qid] = value
        return base


class IntentPlanTests(IntentBase):
    def test_questions_and_ids(self):
        questions = self.plan["questions"]
        ids = [q["id"] for q in questions]
        self.assertEqual(ids, [f"I-{i:02d}" for i in range(1, len(questions) + 1)])
        kinds = [q["kind"] for q in questions]
        rail_qs = [q for q in questions if q["kind"] == "rail_voltage"]
        self.assertEqual([q["target"] for q in rail_qs], ["AVDD", "DVDD", "IOVDD"])
        self.assertEqual(kinds.count("signal_high_v"), 3)
        self.assertEqual(
            [q["target"] for q in questions if q["kind"] == "signal_high_v"],
            ["connector_side", "device_side_after_series", "onboard_control_clock"],
        )
        rc_qs = [q for q in questions if q["kind"] == "rc_reset"]
        self.assertEqual([q["target"] for q in rc_qs], ["RESET#"])
        domain_qs = [q for q in questions if q["kind"] == "role_supply_domain"]
        self.assertEqual([q["target"] for q in domain_qs], ["U1", "U3"])
        self.assertEqual(domain_qs[0]["options"], ["AVDD", "DVDD", "IOVDD"])
        self.assertEqual(domain_qs[1]["options"], ["DVDD", "IOVDD"])
        for question in questions:
            self.assertTrue(question["question"])
            self.assertTrue(question["effect"])

    def test_derived_pullups(self):
        pullups = self.plan["derived_pullups"]
        self.assertEqual(
            [(p["net"], p["rail"]) for p in pullups],
            [("IOVDD_EN", "DVDD"), ("CS#", "IOVDD"), ("RESET#", "IOVDD")],
        )
        self.assertIn("R3", pullups[0]["_from"])

    def test_signal_nets_include_series_side(self):
        nets = self.plan["signal_nets"]
        for net in ("HOST_CS#", "CS#", "HOST_MISO", "MISO", "RESET#", "IOVDD_EN", "GPIO0_INT0"):
            self.assertIn(net, nets)
        self.assertNotIn("DVDD", nets)
        self.assertNotIn("GND", nets)
        self.assertNotIn("RCAL0", nets)
        self.assertEqual(len(nets), 13)

    def test_rc_candidate_from_project(self):
        rc = self.plan["rc_by_net"]["RESET#"]
        self.assertEqual(rc["resistor"], "R13")
        self.assertEqual(rc["capacitor"], "C19")
        self.assertEqual(rc["target_label"], "U1.RESET#")
        self.assertEqual(rc["rail"], "IOVDD")

    def test_candidates_are_not_auto_declared(self):
        candidates = self.plan["candidates"]
        self.assertEqual(len(candidates["protection"]), 0)
        self.assertEqual(len(candidates["decoupling_targets"]), 8)
        self.assertEqual(candidates["thermal_pad"][0]["designator"], "U1")
        self.assertEqual(candidates["interlocks"][0]["pg_candidates"], ["U2.1"])
        self.assertEqual(candidates["interlocks"][0]["en_candidates"], ["U3.3"])
        self.assertEqual(len(candidates["power_budget"]), 3)

    def test_plan_requires_confirmed_hypothesis(self):
        with self.assertRaises(ValueError) as ctx:
            build_intent_plan(self.facts, self.bf)
        self.assertIn("尚未经用户确认", str(ctx.exception))

    def test_plan_is_deterministic(self):
        again = build_intent_plan(self.facts, self.confirmed)
        self.assertEqual(
            json.dumps(again, ensure_ascii=False, sort_keys=True),
            json.dumps(self.plan, ensure_ascii=False, sort_keys=True),
        )


class IntentDraftAndValidationTests(IntentBase):
    def test_draft_is_unconfirmed_template(self):
        draft = build_intent_draft(self.plan)
        self.assertEqual(draft["_status"], "unconfirmed_template")
        self.assertEqual(draft["pullups"], self.plan["derived_pullups"])
        self.assertEqual(len(draft["_questions"]), len(self.plan["questions"]))
        self.assertIn("_candidates", draft)
        with self.assertRaises(ValueError) as ctx:
            validate_params(draft)
        self.assertIn("unconfirmed_template", str(ctx.exception))

    def test_template_has_blank_values_and_digests(self):
        template = answers_template(self.plan)
        self.assertTrue(all(v == {"value": None} for v in template["answers"].values()))
        self.assertEqual(template["project"]["digest"], self.plan["project_digest"])
        self.assertEqual(
            template["board_function"]["confirmation_digest"], self.plan["bf_confirmation_digest"]
        )

    def test_blank_and_malformed_answers_rejected(self):
        template = answers_template(self.plan)
        with self.assertRaises(ValueError) as ctx:
            validate_intent_answers(self.plan, template)
        self.assertIn("未回答", str(ctx.exception))
        bad = self.answers()
        bad["_status"] = "unconfirmed_template"
        with self.assertRaises(ValueError):
            validate_intent_answers(self.plan, bad)
        bad = self.answers()
        bad["answers"]["I-99"] = {"value": [1, 2]}
        with self.assertRaises(ValueError):
            validate_intent_answers(self.plan, bad)
        bad = self.answers()
        bad["answers"].pop("I-07")
        with self.assertRaises(ValueError) as ctx:
            validate_intent_answers(self.plan, bad)
        self.assertIn("I-07", str(ctx.exception))
        bad = self.answers()
        bad["answers"]["I-01"] = {"value": [3.13, 3.47], "skip": True}
        with self.assertRaises(ValueError):
            validate_intent_answers(self.plan, bad)
        bad = self.answers()
        bad["project"]["digest"] = "sha256:" + "0" * 64
        with self.assertRaises(ValueError):
            validate_intent_answers(self.plan, bad)
        bad = self.answers()
        bad["board_function"]["confirmation_digest"] = "sha256:" + "1" * 64
        with self.assertRaises(ValueError):
            validate_intent_answers(self.plan, bad)


class IntentBuildTests(IntentBase):
    def test_full_answers_build_valid_intent(self):
        result = build_intent(self.facts, self.confirmed, self.answers())
        params = result["params"]
        self.assertNotIn("_status", params)
        self.assertNotIn("_questions", params)
        self.assertEqual(list(params)[:2], ["schema_version", "_generated"])
        validate_params(params)
        self.assertEqual(params["rails"]["DVDD"]["voltage_v"], [3.13, 3.47])
        self.assertEqual(params["rails"]["IOVDD"]["voltage_v"], [1.71, 1.89])
        self.assertEqual(len(params["signals"]), 13)
        for spec in params["signals"].values():
            self.assertEqual(spec["high_v"], [1.71, 1.89])
        self.assertEqual(len(params["rc_models"]), 1)
        rc = params["rc_models"][0]
        self.assertEqual(rc["resistor"], "R13")
        self.assertEqual(rc["capacitor"], "C19")
        self.assertEqual(rc["target"], "U1.22")
        self.assertEqual(rc["vth_v"], [0.6, 0.9])
        self.assertEqual(rc["max_release_ms"], 20)
        self.assertEqual(params["roles"]["U1"]["supply_by_pad"]["15"], "IOVDD")
        self.assertEqual(len(params["roles"]["U1"]["supply_by_pad"]), 8)
        self.assertEqual(params["roles"]["U3"]["supply_by_pad"], {"3": "IOVDD"})
        self.assertEqual(
            params["pullups"],
            self.plan["derived_pullups"],
        )
        generated = params["_generated"]
        self.assertEqual(generated["board_function_confirmation_digest"], self.plan["bf_confirmation_digest"])
        self.assertEqual(generated["project_digest"], self.plan["project_digest"])
        self.assertEqual(generated["skipped"], [])
        self.assertEqual(
            generated["sections"], ["pullups", "rails", "signals", "roles", "rc_models"]
        )
        self.assertEqual(result["skipped"], [])
        self.assertEqual(len(result["answered"]), len(self.plan["questions"]))

    def test_all_skipped_leaves_only_derived_pullups(self):
        overrides = {q["id"]: {"skip": True} for q in self.plan["questions"]}
        answers = self.answers(overrides)
        result = build_intent(self.facts, self.confirmed, answers)
        params = result["params"]
        validate_params(params)
        self.assertEqual(sorted(k for k in params if not k.startswith("_")), ["pullups", "schema_version"])
        self.assertEqual(params["_generated"]["sections"], ["pullups"])
        self.assertEqual(len(result["skipped"]), len(self.plan["questions"]))

    def test_partial_skip_does_not_declare_section(self):
        overrides = json.loads(json.dumps(GOOD_ANSWERS))
        for qid in ("I-04", "I-05", "I-06"):
            overrides[qid] = {"skip": True}
        result = build_intent(self.facts, self.confirmed, self.answers(overrides))
        self.assertNotIn("signals", result["params"])
        self.assertIn("rails", result["params"])
        validate_params(result["params"])

    def test_invalid_values_rejected_by_schema(self):
        overrides = json.loads(json.dumps(GOOD_ANSWERS))
        overrides["I-01"] = {"value": [3.6, 3.0]}
        with self.assertRaises(ValueError) as ctx:
            build_intent(self.facts, self.confirmed, self.answers(overrides))
        self.assertIn("voltage_v", str(ctx.exception))
        overrides = json.loads(json.dumps(GOOD_ANSWERS))
        overrides["I-07"] = {"value": {"vstep_v": [1.7, 1.9]}}
        with self.assertRaises(ValueError):
            build_intent(self.facts, self.confirmed, self.answers(overrides))
        overrides = json.loads(json.dumps(GOOD_ANSWERS))
        overrides["I-07"] = {"value": {"vstep_v": [1.7, 1.9], "vth_v": [0.6, 0.9], "bogus": 1}}
        with self.assertRaises(ValueError) as ctx:
            build_intent(self.facts, self.confirmed, self.answers(overrides))
        self.assertIn("未知字段", str(ctx.exception))
        overrides = json.loads(json.dumps(GOOD_ANSWERS))
        overrides["I-07"] = {"value": "not-an-object"}
        with self.assertRaises(ValueError):
            build_intent(self.facts, self.confirmed, self.answers(overrides))

    def test_domain_answer_needs_declared_rail(self):
        overrides = json.loads(json.dumps(GOOD_ANSWERS))
        overrides["I-03"] = {"skip": True}
        overrides["I-08"] = {"value": "IOVDD"}
        overrides["I-09"] = {"skip": True}
        with self.assertRaises(ValueError) as ctx:
            build_intent(self.facts, self.confirmed, self.answers(overrides))
        self.assertIn("参考轨", str(ctx.exception))
        overrides = json.loads(json.dumps(GOOD_ANSWERS))
        overrides["I-08"] = {"value": "DVDD"}
        params = build_intent(self.facts, self.confirmed, self.answers(overrides))["params"]
        self.assertEqual(params["roles"]["U1"]["supply_by_pad"]["15"], "DVDD")

    def test_answers_digest_changes_with_answers(self):
        first = build_intent(self.facts, self.confirmed, self.answers())["generated"]["answers_digest"]
        overrides = json.loads(json.dumps(GOOD_ANSWERS))
        overrides["I-08"] = {"value": "DVDD"}
        second = build_intent(self.facts, self.confirmed, self.answers(overrides))["generated"]["answers_digest"]
        self.assertNotEqual(first, second)
        self.assertTrue(first.startswith("sha256:"))

    def test_tampered_answers_digest_recomputed_not_trusted(self):
        # answers_digest is always recomputed by the tool; a forged value in the
        # answers file is ignored (unknown top-level fields are rejected instead)
        answers = self.answers()
        answers["answers_digest"] = "sha256:" + "0" * 64
        with self.assertRaises(ValueError) as ctx:
            validate_intent_answers(self.plan, answers)
        self.assertIn("未知字段", str(ctx.exception))


class IntentCliTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.facts = build_facts(FIXTURE)
        cls.bf = describe_facts(cls.facts, "tests/fixtures/AD5941-EIS")
        cls.confirmed = apply_answers(cls.bf, all_yes(cls.bf))
        cls.plan = build_intent_plan(cls.facts, cls.confirmed)

    def _run(self, *args):
        return subprocess.run(
            [sys.executable, str(CLI), *args],
            capture_output=True, text=True, encoding="utf-8",
        )

    def _write_confirmed(self, tmp: Path) -> Path:
        confirmed = tmp / "board_function.confirmed.json"
        confirmed.write_text(json.dumps(self.confirmed, ensure_ascii=False), encoding="utf-8")
        return confirmed

    def _write_answers(self, tmp: Path, name="answers.json") -> Path:
        data = {
            "schema_version": "1.0",
            "project": {"digest": self.plan["project_digest"]},
            "board_function": {"confirmation_digest": self.plan["bf_confirmation_digest"]},
            "answers": GOOD_ANSWERS,
        }
        path = tmp / name
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return path

    def test_full_chain_describe_confirm_intent_review(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            out = tmp_path / "describe"
            self.assertEqual(self._run("describe", str(FIXTURE), "--out", str(out)).returncode, 0)
            hyp_answers = tmp_path / "hyp.json"
            hyp_answers.write_text(
                json.dumps(all_yes(self.bf), ensure_ascii=False), encoding="utf-8"
            )
            proc = self._run(
                "confirm", str(out / "board_function.json"), "--answers", str(hyp_answers)
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            confirmed_path = out / "board_function.confirmed.json"

            intent_dir = tmp_path / "intent"
            proc = self._run(
                "intent", str(FIXTURE), "--board-function", str(confirmed_path),
                "--out", str(intent_dir),
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            draft_payload = json.loads(proc.stdout.strip().splitlines()[-1])
            self.assertTrue(draft_payload["ok"])
            self.assertEqual(draft_payload["derived_pullups"], 3)
            self.assertEqual(draft_payload["questions"], len(self.plan["questions"]))
            for name in ("intent.draft.json", "intent.answers.template.json", "intent.md"):
                self.assertTrue((intent_dir / name).is_file(), name)

            # the draft is rejected as --params
            proc = self._run(
                "review", str(FIXTURE), "--params", str(intent_dir / "intent.draft.json"),
                "--out", str(tmp_path / "r_draft"),
            )
            self.assertEqual(proc.returncode, 2)

            # unchanged template answers are rejected
            proc = self._run(
                "intent", str(FIXTURE), "--board-function", str(confirmed_path),
                "--answers", str(intent_dir / "intent.answers.template.json"),
                "--out", str(intent_dir),
            )
            self.assertEqual(proc.returncode, 2)

            answers_path = self._write_answers(tmp_path)
            proc = self._run(
                "intent", str(FIXTURE), "--board-function", str(confirmed_path),
                "--answers", str(answers_path), "--out", str(intent_dir),
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            intent_payload = json.loads(proc.stdout.strip().splitlines()[-1])
            self.assertTrue(intent_payload["ok"])
            self.assertEqual(
                intent_payload["sections"], ["pullups", "rails", "signals", "roles", "rc_models"]
            )
            intent_path = intent_dir / "intent.json"
            self.assertTrue(intent_path.is_file())

            proc = self._run(
                "review", str(FIXTURE), "--board-function", str(confirmed_path),
                "--params", str(intent_path), "--out", str(tmp_path / "r_intent"),
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            report = json.loads((tmp_path / "r_intent" / "report.json").read_text(encoding="utf-8"))
            runs = {r["rule"]: r for r in report["rule_runs"]}
            for rule in ("R-004", "R-005", "R-006", "R-011"):
                self.assertNotEqual(runs[rule]["status"], "not_configured", rule)
            self.assertEqual(runs["R-004"]["findings"], 0)
            self.assertEqual(runs["R-004"]["status"], "evaluated")
            self.assertGreaterEqual(report["summary"]["coverage"]["rules_configured"], 8)
            self.assertEqual(report["board_function"]["status"], "confirmed")
            params_meta = report["meta"]["input"]["params"]
            self.assertEqual(params_meta["path"].split("/")[-1], "intent.json")

    def test_review_rejects_intent_from_other_hypothesis(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            confirmed_path = self._write_confirmed(tmp_path)
            answers_path = self._write_answers(tmp_path)
            proc = self._run(
                "intent", str(FIXTURE), "--board-function", str(confirmed_path),
                "--answers", str(answers_path), "--out", str(tmp_path / "i"),
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            intent = json.loads((tmp_path / "i" / "intent.json").read_text(encoding="utf-8"))
            bad = copy.deepcopy(intent)
            bad["_generated"]["board_function_confirmation_digest"] = "sha256:" + "0" * 64
            bad_path = tmp_path / "bad_intent.json"
            bad_path.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
            proc = self._run(
                "review", str(FIXTURE), "--board-function", str(confirmed_path),
                "--params", str(bad_path), "--out", str(tmp_path / "r"),
            )
            self.assertEqual(proc.returncode, 2)
            error = json.loads(proc.stdout.strip().splitlines()[-1])["error"]
            self.assertIn("intent", error)
            bad = copy.deepcopy(intent)
            bad["_generated"]["project_digest"] = "sha256:" + "0" * 64
            bad_path.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
            proc = self._run(
                "review", str(FIXTURE), "--board-function", str(confirmed_path),
                "--params", str(bad_path), "--out", str(tmp_path / "r2"),
            )
            self.assertEqual(proc.returncode, 2)
            self.assertIn("project digest", json.loads(proc.stdout.strip().splitlines()[-1])["error"])

    def test_intent_requires_confirmed_hypothesis(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            unconfirmed = tmp_path / "board_function.json"
            unconfirmed.write_text(json.dumps(self.bf, ensure_ascii=False), encoding="utf-8")
            proc = self._run(
                "intent", str(FIXTURE), "--board-function", str(unconfirmed),
                "--out", str(tmp_path / "i"),
            )
            self.assertEqual(proc.returncode, 2)
            self.assertIn("尚未经用户确认", json.loads(proc.stdout.strip().splitlines()[-1])["error"])

    def test_intent_rejects_out_inside_project(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            project = tmp_path / "proj"
            shutil.copytree(FIXTURE, project)
            confirmed_path = self._write_confirmed(tmp_path)
            proc = self._run(
                "intent", str(project), "--board-function", str(confirmed_path),
                "--out", str(project / "out"),
            )
            self.assertEqual(proc.returncode, 2)
            self.assertFalse((project / "out" / "intent.draft.json").exists())


if __name__ == "__main__":
    unittest.main()
