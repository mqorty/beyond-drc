"""v0.27.0 natural-language main-function parsing: user's words -> corrections JSON."""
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

from bdrc.describe import (  # noqa: E402
    apply_answers,
    apply_corrections,
    answers_template,
    describe_facts,
)
from bdrc.nl_correct import (  # noqa: E402
    build_main_function_correction_doc,
    parse_main_function_text,
)
from test_v015_describe import all_yes as _all_yes, comp, synthetic_facts  # noqa: E402
from test_v021_review import FIXTURE  # noqa: E402

CLI = ROOT / "scripts" / "beyond_drc.py"
KNOWN = ["U1", "U2", "U4", "U5", "U7", "U8", "U9", "C1", "C2"]


def _analog_frontend_facts():
    components = [
        comp("U8", [("VIN", "VCC"), ("VOUT", "3V3"), ("EN", "EN8"),
                    ("GND", "GND"), ("BP", "BP1")], mpn="RT9013-33GB"),
        comp("U5", [("-IN", "A1"), ("+IN", "A2"), ("OUT", "A3"), ("V+", "3V3"),
                    ("V-", "GND"), ("-IN2", "A4"), ("+IN2", "A5"), ("OUT2", "A6")],
             mpn="OPA192IDR"),
        comp("U7", [("-IN", "B1"), ("+IN", "B2"), ("OUT", "B3"), ("V+", "3V3"),
                    ("V-", "GND"), ("-IN2", "B4"), ("+IN2", "B5"), ("OUT2", "B6")],
             mpn="OPA192IDR"),
        comp("U9", [("-IN", "C1"), ("+IN", "C2"), ("OUT", "C3"), ("V+", "3V3"),
                    ("V-", "GND"), ("-IN2", "C4"), ("+IN2", "C5"), ("OUT2", "C6")],
             mpn="OPA192IDR"),
        comp("U4", [("IN", "VREF"), ("OUT", "VREFN"), ("GND", "GND")], mpn="REF3033AIDBZT"),
        comp("C1", [("1", "3V3"), ("2", "GND")], value="1uF"),
        comp("C2", [("1", "VCC"), ("2", "GND")], value="1uF"),
    ]
    return synthetic_facts(components)


def _run(*args):
    return subprocess.run(
        [sys.executable, str(CLI), *args],
        capture_output=True, text=True, encoding="utf-8",
    )


def _last_json(proc):
    return json.loads(proc.stdout.strip().splitlines()[-1])


class ParseMainFunctionTextTests(unittest.TestCase):
    def test_basic_label_and_power_only_exclusion(self):
        text = "这是一块模拟信号调理板，U8 仅负责供电"
        parsed = parse_main_function_text(text, KNOWN)
        self.assertTrue(parsed["ok"], parsed["errors"])
        self.assertEqual(parsed["text"], text)
        self.assertEqual(parsed["main_function"], "模拟信号调理板")
        self.assertEqual(parsed["devices"], [])
        self.assertEqual(parsed["excluded_devices"], ["U8"])
        self.assertEqual(parsed["note"], "U8 仅负责供电")
        self.assertEqual(parsed["unparsed_clauses"], [])
        self.assertEqual([c["role"] for c in parsed["clauses"]],
                         ["main_function", "exclude_devices"])
        self.assertEqual(parsed["clauses"][0]["label"], "模拟信号调理板")
        self.assertTrue(any("未指明主功能器件" in w for w in parsed["warnings"]))

    def test_explicit_devices_and_exclusions(self):
        text = "这块板其实是模拟信号调理板，U5、U7、U9 负责主功能，U8 只负责供电，不代表整板主功能"
        parsed = parse_main_function_text(text, KNOWN)
        self.assertTrue(parsed["ok"], parsed["errors"])
        self.assertEqual(parsed["main_function"], "模拟信号调理板")
        self.assertEqual(parsed["devices"], ["U5", "U7", "U9"])
        self.assertEqual(parsed["excluded_devices"], ["U8"])
        self.assertEqual(parsed["note"], "U8 只负责供电；不代表整板主功能")
        self.assertEqual(parsed["warnings"], [])

    def test_identity_purpose_and_english_variants(self):
        cases = {
            "主功能是数据采集板": "数据采集板",
            "整板用于传感器信号采集": "传感器信号采集",
            "这块板主要用来放大传感器信号": "放大传感器信号",
            "这是一块用于信号调理的板子": "信号调理",
            "该板主要用于模拟信号调理": "模拟信号调理",
            "这是一块电源管理芯片": "电源管理芯片",
            "This is a sensor analog front-end board; U8 is power only": (
                "sensor analog front-end board"
            ),
        }
        for text, expected in cases.items():
            parsed = parse_main_function_text(text, KNOWN)
            self.assertTrue(parsed["ok"], f"{text}: {parsed['errors']}")
            self.assertEqual(parsed["main_function"], expected, text)
        english = parse_main_function_text(
            "This is a sensor analog front-end board; U8 is power only", KNOWN
        )
        self.assertEqual(english["excluded_devices"], ["U8"])
        self.assertEqual(english["note"], "U8 is power only")

    def test_contrast_and_negation_clauses_become_note_not_label(self):
        parsed = parse_main_function_text(
            "这块板不是通用核心板，而是模拟信号调理板", KNOWN
        )
        self.assertTrue(parsed["ok"], parsed["errors"])
        self.assertEqual(parsed["main_function"], "模拟信号调理板")
        self.assertEqual(parsed["note"], "这块板不是通用核心板")

        parsed = parse_main_function_text(
            "这是一块模拟信号调理板而不是通用核心板", KNOWN
        )
        self.assertTrue(parsed["ok"], parsed["errors"])
        self.assertEqual(parsed["main_function"], "模拟信号调理板")
        self.assertEqual(parsed["note"], "而不是通用核心板")

        parsed = parse_main_function_text(
            "这不是核心板，是模拟信号调理板", KNOWN
        )
        self.assertTrue(parsed["ok"], parsed["errors"])
        self.assertEqual(parsed["main_function"], "模拟信号调理板")
        self.assertEqual(parsed["note"], "这不是核心板")

    def test_power_management_chip_sentence_is_not_eaten_by_exclusion_cue(self):
        parsed = parse_main_function_text("这是一块电源管理芯片", KNOWN)
        self.assertTrue(parsed["ok"], parsed["errors"])
        self.assertEqual(parsed["main_function"], "电源管理芯片")
        self.assertIsNone(parsed["note"])
        self.assertEqual(parsed["excluded_devices"], [])

    def test_purpose_clause_does_not_conflict_with_identity(self):
        parsed = parse_main_function_text(
            "这是一块模拟信号调理板，主要用于信号调理", KNOWN
        )
        self.assertTrue(parsed["ok"], parsed["errors"])
        self.assertEqual(parsed["main_function"], "模拟信号调理板")
        self.assertEqual(parsed["errors"], [])

    def test_missing_main_function_is_reported_not_guessed(self):
        parsed = parse_main_function_text("U8 仅负责供电", KNOWN)
        self.assertFalse(parsed["ok"])
        self.assertIsNone(parsed["main_function"])
        self.assertEqual(parsed["excluded_devices"], ["U8"])
        self.assertEqual(parsed["note"], "U8 仅负责供电")
        joined = "；".join(parsed["errors"])
        self.assertIn("未能从原话解析出整板主功能", joined)
        self.assertIn("不猜测", joined)
        self.assertIn("未生成更正 JSON", joined)

        only_devices = parse_main_function_text("主功能器件是 U5、U7", KNOWN)
        self.assertFalse(only_devices["ok"])
        self.assertIsNone(only_devices["main_function"])
        self.assertEqual(only_devices["devices"], ["U5", "U7"])
        self.assertIn("未能从原话解析出整板主功能", "；".join(only_devices["errors"]))

    def test_unknown_designator_rejected(self):
        parsed = parse_main_function_text(
            "这是一块模拟信号调理板，U99 仅负责供电", KNOWN
        )
        self.assertFalse(parsed["ok"])
        self.assertEqual(parsed["excluded_devices"], [])
        message = "；".join(parsed["errors"])
        self.assertIn("U99", message)
        self.assertIn("不在功能假设器件清单中", message)

    def test_conflicting_device_roles_rejected(self):
        parsed = parse_main_function_text(
            "这是一块模拟信号调理板，主功能器件是 U5、U7，U7 不负责主功能", KNOWN
        )
        self.assertFalse(parsed["ok"])
        message = "；".join(parsed["errors"])
        self.assertIn("U7", message)
        self.assertIn("同时被说成主功能器件", message)

    def test_same_clause_with_mixed_device_roles_is_rejected(self):
        parsed = parse_main_function_text(
            "这是一块模拟信号调理板，U5 负责主功能而 U8 仅负责供电", KNOWN
        )
        self.assertFalse(parsed["ok"])
        self.assertIn("分句同时包含主功能器件与排除表述", "；".join(parsed["errors"]))

    def test_ambiguous_main_function_labels_rejected(self):
        parsed = parse_main_function_text("主功能是A，其实是B", KNOWN)
        self.assertFalse(parsed["ok"])
        self.assertIsNone(parsed["main_function"])
        message = "；".join(parsed["errors"])
        self.assertIn("多个不同的主功能表述", message)
        self.assertIn("A / B", message)

    def test_unparsed_clause_is_reported_not_silently_included(self):
        parsed = parse_main_function_text(
            "这块板是模拟信号调理板，U5 是运放", KNOWN
        )
        self.assertTrue(parsed["ok"], parsed["errors"])
        self.assertEqual(parsed["main_function"], "模拟信号调理板")
        self.assertEqual(parsed["unparsed_clauses"], ["U5 是运放"])
        self.assertEqual(parsed["devices"], [])
        self.assertTrue(any("未解析" in w for w in parsed["warnings"]))

    def test_device_number_inside_label_is_not_treated_as_designator(self):
        parsed = parse_main_function_text("这是一块 OPA192 模拟信号调理板", KNOWN)
        self.assertTrue(parsed["ok"], parsed["errors"])
        self.assertEqual(parsed["main_function"], "OPA192 模拟信号调理板")
        self.assertEqual(parsed["devices"], [])

    def test_duplicate_devices_are_deduplicated(self):
        parsed = parse_main_function_text(
            "这是一块模拟信号调理板，U5、U7 负责主功能，U5 负责主功能", KNOWN
        )
        self.assertTrue(parsed["ok"], parsed["errors"])
        self.assertEqual(parsed["devices"], ["U5", "U7"])

    def test_empty_and_non_string_text(self):
        parsed = parse_main_function_text("   ", KNOWN)
        self.assertFalse(parsed["ok"])
        self.assertIn("不能为空", "；".join(parsed["errors"]))
        with self.assertRaises(ValueError):
            parse_main_function_text(123, KNOWN)


class BuildCorrectionJsonTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.facts = _analog_frontend_facts()
        cls.bf = describe_facts(cls.facts)
        cls.top_q = next(q for q in cls.bf["questions"] if q["block"] == "B-01")

    def _revised(self, text="这是一块模拟信号调理板，U5、U7、U9 负责主功能，U8 仅负责供电"):
        answers = _all_yes(self.bf)
        answers["answers"][self.top_q["id"]] = {"answer": "corrected", "correction": text}
        return apply_answers(self.bf, answers)

    def test_builds_bound_corrections_json_and_applies(self):
        text = "这是一块模拟信号调理板，U5、U7、U9 负责主功能，U8 仅负责供电"
        revised = self._revised(text)
        result = build_main_function_correction_doc(revised, "  " + text + "  ")
        doc = result["corrections_doc"]
        self.assertEqual(doc["schema_version"], "1.0")
        self.assertEqual(doc["project"]["digest"], revised["project"]["digest"])
        self.assertEqual(
            doc["board_function"]["confirmation_digest"],
            revised["confirmation"]["digest"],
        )
        entry = doc["corrections"][0]
        self.assertEqual(entry["question"], self.top_q["id"])
        self.assertEqual(entry["block"], "B-01")
        self.assertEqual(entry["kind"], "board_main_function")
        self.assertEqual(entry["target"], {"field": "main_function"})
        self.assertEqual(
            entry["value"],
            {
                "main_function": "模拟信号调理板",
                "devices": ["U5", "U7", "U9"],
                "note": "U8 仅负责供电",
            },
        )
        self.assertEqual(entry["quote"], text)
        self.assertEqual(entry["source"], "user")
        parsed = result["parsed"]
        self.assertEqual(parsed["excluded_devices"], ["U8"])
        self.assertEqual(parsed["note"], "U8 仅负责供电")
        # The generated JSON is directly usable by apply_corrections.
        corrected = apply_corrections(revised, copy.deepcopy(doc), self.facts)["board_function"]
        self.assertTrue(corrected["summary"]["headline"].startswith(
            "模拟信号调理板（用户更正 K-01；关联器件 U5、U7、U9）："
        ))
        self.assertEqual(corrected["main_function"]["label"], "模拟信号调理板")
        self.assertEqual(corrected["main_function"]["devices"], ["U5", "U7", "U9"])
        self.assertEqual(corrected["main_function"]["note"], "U8 仅负责供电")
        self.assertEqual(corrected["main_function"]["quote"], text)
        self.assertEqual(corrected["affected_questions"], [self.top_q["id"]])
        self.assertNotIn(
            self.top_q["id"],
            [c["question"] for c in corrected.get("carried_over_answers") or []],
        )

    def test_unmentioned_devices_stay_empty_and_are_not_inferred(self):
        revised = self._revised("这是一块模拟信号调理板，U8 仅负责供电")
        doc = build_main_function_correction_doc(
            revised, "这是一块模拟信号调理板，U8 仅负责供电"
        )["corrections_doc"]
        value = doc["corrections"][0]["value"]
        self.assertEqual(value["main_function"], "模拟信号调理板")
        self.assertEqual(value["devices"], [])
        self.assertEqual(value["note"], "U8 仅负责供电")
        corrected = apply_corrections(revised, doc, self.facts)["board_function"]
        self.assertEqual(corrected["main_function"]["devices"], [])
        self.assertTrue(corrected["summary"]["headline"].startswith(
            "模拟信号调理板（用户更正 K-01）："
        ))
        self.assertNotIn("关联器件", corrected["summary"]["headline"])

    def test_requires_revised_confirmation(self):
        text = "这是一块模拟信号调理板"
        with self.assertRaises(ValueError) as ctx:
            build_main_function_correction_doc(self.bf, text)
        self.assertIn("status=revised", str(ctx.exception))
        confirmed = apply_answers(self.bf, _all_yes(self.bf))
        with self.assertRaises(ValueError) as ctx:
            build_main_function_correction_doc(confirmed, text)
        self.assertIn("status=revised", str(ctx.exception))
        self.assertIn("未生成 JSON", str(ctx.exception))

    def test_revised_without_top_block_mismatch_is_rejected(self):
        other = next(q for q in self.bf["questions"] if q["block"] != "B-01")
        answers = _all_yes(self.bf)
        answers["answers"][other["id"]] = {
            "answer": "corrected", "correction": "这一条也不是这样"
        }
        revised = apply_answers(self.bf, answers)
        self.assertEqual(revised["confirmation"]["status"], "revised")
        with self.assertRaises(ValueError) as ctx:
            build_main_function_correction_doc(revised, "这是一块模拟信号调理板")
        message = str(ctx.exception)
        self.assertIn("没有整板功能块", message)
        self.assertIn("未生成 JSON", message)

    def test_build_rejects_unparseable_text_without_writing(self):
        revised = self._revised()
        with self.assertRaises(ValueError) as ctx:
            build_main_function_correction_doc(revised, "U8 仅负责供电")
        self.assertIn("未能从原话解析出整板主功能", str(ctx.exception))
        with self.assertRaises(ValueError) as ctx:
            build_main_function_correction_doc(
                revised, "这是一块模拟信号调理板，U99 仅负责供电"
            )
        self.assertIn("U99", str(ctx.exception))
        with self.assertRaises(ValueError) as ctx:
            build_main_function_correction_doc(revised, "   ")
        self.assertIn("不能为空", str(ctx.exception))

    def test_quote_preserves_internal_whitespace_and_original_wording(self):
        text = "  这是一块模拟信号调理板， U8 仅负责供电  "
        revised = self._revised(text)
        doc = build_main_function_correction_doc(revised, text)["corrections_doc"]
        self.assertEqual(doc["corrections"][0]["quote"], "这是一块模拟信号调理板， U8 仅负责供电")
        self.assertEqual(doc["corrections"][0]["value"]["main_function"], "模拟信号调理板")
        self.assertEqual(doc["corrections"][0]["value"]["note"], "U8 仅负责供电")


class CliNaturalLanguageCorrectionTests(unittest.TestCase):
    @staticmethod
    def _fixture_revised(tp: Path, text: str):
        out = tp / "desc"
        proc = _run("describe", str(FIXTURE), "--out", str(out))
        assert proc.returncode == 0, proc.stdout + proc.stderr
        bf = json.loads((out / "board_function.json").read_text(encoding="utf-8"))
        top = next(q for q in bf["questions"] if q["block"] == "B-01")
        tpl = json.loads((out / "answers.template.json").read_text(encoding="utf-8"))
        answers = {
            "schema_version": "1.0",
            "project": tpl["project"],
            "hypothesis_revision": tpl["hypothesis_revision"],
            "answers": {qid: {"answer": "yes"} for qid in tpl["answers"]},
        }
        answers["answers"][top["id"]] = {"answer": "corrected", "correction": text}
        ans_path = tp / "ans.json"
        ans_path.write_text(json.dumps(answers, ensure_ascii=False), encoding="utf-8")
        proc = _run("confirm", str(out / "board_function.json"),
                    "--answers", str(ans_path), "--out", str(out))
        assert proc.returncode == 0, proc.stdout + proc.stderr
        revised_path = out / "board_function.confirmed.json"
        revised = json.loads(revised_path.read_text(encoding="utf-8"))
        assert revised["confirmation"]["status"] == "revised"
        return revised_path, revised, top

    def test_parse_correction_cli_emits_and_writes_valid_json(self):
        text = "这是一块模拟信号调理前端板，U1 仅负责供电"
        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp)
            revised_path, revised, top = self._fixture_revised(tp, text)
            corr_path = tp / "corr.json"
            proc = _run("parse-correction", str(revised_path), "--text", text,
                        "--out", str(corr_path))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            payload = _last_json(proc)
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["status"], "correction_json_ready")
            self.assertEqual(payload["main_function"], "模拟信号调理前端板")
            self.assertEqual(payload["devices"], [])
            self.assertEqual(payload["excluded_devices"], ["U1"])
            self.assertEqual(payload["note"], "U1 仅负责供电")
            self.assertTrue(corr_path.is_file())
            written = json.loads(corr_path.read_text(encoding="utf-8"))
            self.assertEqual(written, payload["corrections_doc"])
            entry = written["corrections"][0]
            self.assertEqual(entry["question"], top["id"])
            self.assertEqual(entry["kind"], "board_main_function")
            self.assertEqual(entry["value"],
                             {"main_function": "模拟信号调理前端板", "devices": [],
                              "note": "U1 仅负责供电"})
            self.assertEqual(entry["quote"], text)
            self.assertEqual(written["project"]["digest"], revised["project"]["digest"])
            # The written JSON works with the existing correct --corrections path.
            corr_out = tp / "corrected_from_json"
            proc = _run("correct", str(revised_path), "--corrections", str(corr_path),
                        "--out", str(corr_out))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            cpayload = _last_json(proc)
            self.assertEqual(cpayload["main_function"], "模拟信号调理前端板")
            self.assertEqual(cpayload["corrections_source"], "file")

    def test_parse_correction_cli_rejects_bad_text_without_file(self):
        text = "这是一块模拟信号调理前端板，U1 仅负责供电"
        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp)
            revised_path, _, _ = self._fixture_revised(tp, text)
            bf_before = revised_path.read_bytes()
            bad_path = tp / "bad.json"
            proc = _run("parse-correction", str(revised_path),
                        "--text", "U1 仅负责供电", "--out", str(bad_path))
            self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
            payload = _last_json(proc)
            self.assertFalse(payload["ok"])
            self.assertIn("未能从原话解析出整板主功能", payload["error"])
            self.assertIn("不猜测", payload["error"])
            self.assertFalse(bad_path.exists())
            self.assertEqual(revised_path.read_bytes(), bf_before)

    def test_parse_correction_cli_rejects_non_revised_confirmation(self):
        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp)
            out = tp / "desc"
            proc = _run("describe", str(FIXTURE), "--out", str(out))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            bf = json.loads((out / "board_function.json").read_text(encoding="utf-8"))
            tpl = json.loads((out / "answers.template.json").read_text(encoding="utf-8"))
            answers = {
                "schema_version": "1.0",
                "project": tpl["project"],
                "hypothesis_revision": tpl["hypothesis_revision"],
                "answers": {qid: {"answer": "yes"} for qid in tpl["answers"]},
            }
            ans_path = tp / "ans.json"
            ans_path.write_text(json.dumps(answers, ensure_ascii=False), encoding="utf-8")
            proc = _run("confirm", str(out / "board_function.json"),
                        "--answers", str(ans_path), "--out", str(out))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            confirmed_path = out / "board_function.confirmed.json"
            proc = _run("parse-correction", str(confirmed_path),
                        "--text", "这是一块模拟信号调理前端板")
            self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
            payload = _last_json(proc)
            self.assertFalse(payload["ok"])
            self.assertIn("status=revised", payload["error"])
            self.assertIn("未生成 JSON", payload["error"])

    def test_correct_text_cli_writes_json_applies_and_continues_to_review(self):
        text = "这是一块模拟信号调理前端板，U1 仅负责供电"
        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp)
            revised_path, revised, top = self._fixture_revised(tp, text)
            corr_out = tp / "corrected"
            proc = _run("correct", str(revised_path), "--text", text,
                        "--out", str(corr_out))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            payload = _last_json(proc)
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["corrections_source"], "natural_language")
            self.assertEqual(payload["main_function"], "模拟信号调理前端板")
            self.assertEqual(payload["main_function_source"], "user_correction")
            self.assertIn("corrections.nl.json", payload["files"])
            generated = corr_out / "corrections.nl.json"
            self.assertTrue(generated.is_file())
            self.assertEqual(Path(payload["corrections_json"]), generated.resolve())
            doc = json.loads(generated.read_text(encoding="utf-8"))
            entry = doc["corrections"][0]
            self.assertEqual(entry["question"], top["id"])
            self.assertEqual(entry["value"],
                             {"main_function": "模拟信号调理前端板", "devices": [],
                              "note": "U1 仅负责供电"})
            self.assertEqual(entry["quote"], text)
            self.assertEqual(payload["affected_questions"], [top["id"]])
            self.assertNotIn(top["id"], payload["carried_over_questions"])
            self.assertEqual(payload["nl_parsed"]["excluded_devices"], ["U1"])
            self.assertEqual(payload["nl_parsed"]["note"], "U1 仅负责供电")
            self.assertEqual(payload["nl_parsed"]["warnings"],
                             ["原话未指明主功能器件；value.devices 为空数组"])

            corrected_path = corr_out / "board_function.corrected.json"
            corrected = json.loads(corrected_path.read_text(encoding="utf-8"))
            self.assertFalse(corrected["confirmed"])
            self.assertTrue(corrected["summary"]["headline"].startswith(
                "模拟信号调理前端板（用户更正 K-01）："
            ))
            self.assertEqual(corrected["main_function"]["devices"], [])
            self.assertEqual(corrected["main_function"]["note"], "U1 仅负责供电")
            self.assertEqual(len(corrected["corrections_applied"]), 1)
            self.assertEqual(corrected["corrections_applied"][0]["quote"], text)

            # Re-confirm only the affected question, then review keeps the label.
            tpl2 = json.loads(
                (corr_out / "answers.corrected.template.json").read_text(encoding="utf-8")
            )
            self.assertEqual(list(tpl2["answers"]), [top["id"]])
            ans2 = {
                "schema_version": "1.0",
                "project": tpl2["project"],
                "hypothesis_revision": tpl2["hypothesis_revision"],
                "answers": {top["id"]: {"answer": "yes"}},
            }
            ans2_path = tp / "ans2.json"
            ans2_path.write_text(json.dumps(ans2, ensure_ascii=False), encoding="utf-8")
            re_out = tp / "reconfirmed"
            proc = _run("confirm", str(corrected_path), "--answers", str(ans2_path),
                        "--out", str(re_out))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            confirmed2 = re_out / "board_function.confirmed.json"
            review_dir = tp / "review"
            proc = _run("review", str(FIXTURE), "--board-function", str(confirmed2),
                        "--out", str(review_dir))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            report = json.loads((review_dir / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(report["board_function"]["main_function"]["label"],
                             "模拟信号调理前端板")
            self.assertEqual(report["board_function"]["main_function"]["note"],
                             "U1 仅负责供电")
            md = (review_dir / "report.md").read_text(encoding="utf-8")
            self.assertIn("整板主功能（用户更正 K-01）：模拟信号调理前端板", md)

    def test_correct_text_cli_failure_leaves_no_outputs(self):
        text = "这是一块模拟信号调理前端板，U1 仅负责供电"
        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp)
            revised_path, _, _ = self._fixture_revised(tp, text)
            corr_out = tp / "bad_corrected"
            for bad_text in ("U1 仅负责供电", "这是一块模拟信号调理前端板，U99 仅负责供电"):
                proc = _run("correct", str(revised_path), "--text", bad_text,
                            "--out", str(corr_out))
                self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
                payload = _last_json(proc)
                self.assertFalse(payload["ok"])
                self.assertTrue(payload["error"])
                self.assertFalse((corr_out / "board_function.corrected.json").exists())
                self.assertFalse((corr_out / "corrections.nl.json").exists())

    def test_correct_requires_either_corrections_or_text(self):
        text = "这是一块模拟信号调理前端板，U1 仅负责供电"
        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp)
            revised_path, _, _ = self._fixture_revised(tp, text)
            proc = _run("correct", str(revised_path), "--out", str(tp / "x"))
            self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
            proc = _run("correct", str(revised_path), "--text", text,
                        "--corrections", str(tp / "c.json"), "--out", str(tp / "y"))
            self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)


if __name__ == "__main__":
    unittest.main()
