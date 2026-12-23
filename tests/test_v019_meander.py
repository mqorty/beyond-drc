"""Tests for v0.19.0 meander quality rule R-024 (self-coupling gap/length and other-net spacing)."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from bdrc.eprj3 import build_facts  # noqa: E402
from bdrc.rules import run_rules, validate_params  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "AD5941-EIS"
CLI = ROOT / "scripts" / "beyond_drc.py"


def track(net, x1, y1, x2, y2, width=0.2, layer=1):
    return {
        "net": net, "layer": layer,
        "x1_mm": float(x1), "y1_mm": float(y1), "x2_mm": float(x2), "y2_mm": float(y2),
        "width_mm": float(width),
    }


def facts_with(tracks, complete=True, unparsed=()):
    names = {item["net"] for item in tracks}
    return {
        "project": {
            "name": "MEANDER_TEST",
            "files": {"MEANDER_TEST.eprj3": "0" * 64},
            "pcb_files": ["pcb/PCB1.epcb2"],
            "stats": {"components": 0, "nets": len(names)},
        },
        "components": [],
        "nets": {name: [] for name in sorted(names)},
        "geometry": {
            "units": "mm", "pads": {}, "tracks": list(tracks), "vias": [], "pours": [],
            "layers_seen": [1, 2], "duplicate_pads": [], "incomplete_pads": [],
            "unparsed_primitives": list(unparsed), "geometry_complete": bool(complete), "errors": 0,
        },
    }


def params(hs=None, pairs=None):
    routing = {}
    if hs is not None:
        routing["high_speed"] = {"nets": hs}
    if pairs is not None:
        routing["diff_pairs"] = pairs
    return {"routing": routing}


def run(facts, params_obj, rule="R-024"):
    runs, hits, loose = run_rules(facts, params_obj)
    status = next(r["status"] for r in runs if r["rule"] == rule)
    return [h for h in hits if h["rule"] == rule], status, loose


def hairpin(net, gap_y=0.4, length=10.0, width=0.2, layer=1):
    """U-shaped parallel pair: two anti-parallel legs separated by gap_y centreline."""
    return [
        track(net, 0, 0, length, 0, width, layer),
        track(net, length, 0, length, gap_y, width, layer),
        track(net, length, gap_y, 0, gap_y, width, layer),
    ]


class MeanderSchemaTests(unittest.TestCase):
    def test_valid_and_invalid(self):
        validate_params(params(hs={"CLK": {"meander": {
            "min_self_gap_mm": 0.6, "coupling_range_mm": 1.0,
            "max_coupled_length_mm": 3.0, "min_other_gap_mm": 0.3,
        }}}))
        validate_params(params(hs={"CLK": {"meander": {"min_self_gap_mm": 0.6}}}))
        validate_params(params(pairs=[{"p": "A", "n": "B", "meander": {"min_self_gap_mm": 0.5}}]))
        bad = [
            params(hs={"CLK": {"meander": {}}}),
            params(hs={"CLK": {"meander": {"min_self_gap_mm": 0}}}),
            params(hs={"CLK": {"meander": {"min_self_gap_mm": -1}}}),
            params(hs={"CLK": {"meander": {"coupling_range_mm": 1.0}}}),
            params(hs={"CLK": {"meander": {"min_self_gap_mm": 0.5, "max_coupled_length_mm": 3}}}),
            params(hs={"CLK": {"meander": {"min_self_gap_mm": 0.5, "coupling_range_mm": 0, "max_coupled_length_mm": 3}}}),
            params(hs={"CLK": {"meander": {"min_self_gap_mm": 0.5, "min_other_gap_mm": 0}}}),
            params(hs={"CLK": {"meander": {"min_self_gap_mm": 0.5, "bogus": 1}}}),
            params(pairs=[{"p": "A", "n": "B", "meander": {"min_self_gap_mm": 0.5, "coupled": {}}}]),
        ]
        for item in bad:
            with self.assertRaises(ValueError, msg=str(item)):
                validate_params(item)

    def test_not_configured_without_meander(self):
        facts = facts_with([track("CLK", 0, 0, 10, 0)])
        runs, hits, _ = run_rules(facts, params(hs={"CLK": {"max_length_mm": 20}}))
        self.assertEqual(next(r["status"] for r in runs if r["rule"] == "R-024"), "not_configured")


class MeanderRuleTests(unittest.TestCase):
    def test_self_gap_violation_deterministic(self):
        facts = facts_with(hairpin("CLK", gap_y=0.4))
        hits, status, _ = run(
            facts, params(hs={"CLK": {"meander": {"min_self_gap_mm": 0.6}}}), "R-024"
        )
        self.assertEqual(len(hits), 1)
        hit = hits[0]
        self.assertEqual(hit["severity"], "P1")
        self.assertEqual(hit["channel"], "deterministic")
        self.assertIn("自耦合间距不足", hit["claim"])
        self.assertIn("0.200mm", hit["claim"])
        self.assertIn("min_self_gap_mm=0.6", hit["claim"])
        self.assertIn("共 1 对平行段", hit["claim"])
        self.assertEqual(status, "evaluated_with_unknowns")

    def test_self_gap_within_limit_passes(self):
        facts = facts_with(hairpin("CLK", gap_y=1.0))
        hits, _, _ = run(facts, params(hs={"CLK": {"meander": {"min_self_gap_mm": 0.6}}}), "R-024")
        self.assertEqual(hits, [])

    def test_coupled_length_violation(self):
        facts = facts_with(hairpin("CLK", gap_y=1.0, length=10.0))
        hits, _, _ = run(
            facts,
            params(hs={"CLK": {"meander": {
                "min_self_gap_mm": 0.6, "coupling_range_mm": 1.0, "max_coupled_length_mm": 3.0,
            }}}),
            "R-024",
        )
        self.assertEqual(len(hits), 1)
        hit = hits[0]
        self.assertEqual(hit["channel"], "deterministic")
        self.assertIn("同网自耦合累计长度 10.000mm", hit["claim"])
        self.assertIn("max_coupled_length_mm=3", hit["claim"])
        self.assertIn("coupling_range_mm=1", hit["claim"])

    def test_coupled_length_within_limit_passes(self):
        facts = facts_with(hairpin("CLK", gap_y=1.0, length=2.0))
        hits, _, _ = run(
            facts,
            params(hs={"CLK": {"meander": {
                "min_self_gap_mm": 0.6, "coupling_range_mm": 1.0, "max_coupled_length_mm": 3.0,
            }}}),
            "R-024",
        )
        self.assertEqual(hits, [])

    def test_coupling_range_excludes_far_legs(self):
        facts = facts_with(hairpin("CLK", gap_y=1.0, length=10.0))
        hits, _, _ = run(
            facts,
            params(hs={"CLK": {"meander": {
                "min_self_gap_mm": 0.6, "coupling_range_mm": 0.5, "max_coupled_length_mm": 3.0,
            }}}),
            "R-024",
        )
        self.assertEqual(hits, [])

    def test_closely_spaced_legs_also_count_as_coupled(self):
        facts = facts_with(hairpin("CLK", gap_y=0.4, length=4.0))  # edge gap 0.2
        hits, _, _ = run(
            facts,
            params(hs={"CLK": {"meander": {
                "min_self_gap_mm": 0.1, "coupling_range_mm": 0.5, "max_coupled_length_mm": 2.0,
            }}}),
            "R-024",
        )
        self.assertEqual(len(hits), 1)
        self.assertIn("4.000mm", hits[0]["claim"])

    def test_other_net_spacing_violation(self):
        facts = facts_with([
            track("CLK", 0, 0, 10, 0),
            track("DATA2", 0, 0.4, 10, 0.4),
        ])
        hits, _, _ = run(
            facts, params(hs={"CLK": {"meander": {"min_self_gap_mm": 0.3, "min_other_gap_mm": 0.5}}}), "R-024"
        )
        self.assertEqual(len(hits), 1)
        hit = hits[0]
        self.assertEqual(hit["channel"], "deterministic")
        self.assertIn("DATA2", hit["claim"])
        self.assertIn("0.200mm", hit["claim"])
        self.assertIn("min_other_gap_mm=0.5", hit["claim"])
        self.assertNotIn("自耦合间距不足", hit["claim"])

    def test_other_net_spacing_pass(self):
        facts = facts_with([
            track("CLK", 0, 0, 10, 0),
            track("DATA2", 0, 0.4, 10, 0.4),
        ])
        hits, _, _ = run(
            facts, params(hs={"CLK": {"meander": {"min_self_gap_mm": 0.3, "min_other_gap_mm": 0.15}}}), "R-024"
        )
        self.assertEqual(hits, [])

    def test_diff_pair_partner_excluded_from_other_net_spacing(self):
        facts = facts_with([
            track("DP", 0, 0, 10, 0),
            track("DM", 0, 0.4, 10, 0.4),
            track("XT", 0, -0.4, 10, -0.4),
        ])
        hits, _, _ = run(
            facts,
            params(pairs=[{"name": "USB", "p": "DP", "n": "DM",
                           "meander": {"min_self_gap_mm": 0.5, "min_other_gap_mm": 0.4}}]),
            "R-024",
        )
        # DP: partner DM is excluded, nearest other is XT (edge gap 0.2 < 0.4)
        # DM: partner DP excluded, nearest other is XT (centre 0.8 - 0.2 = 0.6 >= 0.4)
        self.assertEqual(len(hits), 1)
        self.assertIn("差分对 USB 的 P 网 DP", hits[0]["claim"])
        self.assertIn("XT", hits[0]["claim"])
        self.assertNotIn("DM", hits[0]["claim"])

    def test_incomplete_geometry_downgrades(self):
        facts = facts_with(hairpin("CLK", gap_y=0.4), complete=False)
        hits, _, _ = run(
            facts, params(hs={"CLK": {"meander": {"min_self_gap_mm": 0.6}}}), "R-024"
        )
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["channel"], "inferred")
        self.assertTrue(hits[0]["claim"].startswith("待验证（几何不完备"))

    def test_unparsed_primitive_downgrades_spacing_check(self):
        facts = facts_with(
            [track("CLK", 0, 0, 10, 0), track("DATA2", 0, 0.4, 10, 0.4)],
            unparsed=[{"type": "LINE", "reason": "缺少坐标", "net": "OTHER"}],
        )
        hits, _, _ = run(
            facts, params(hs={"CLK": {"meander": {"min_self_gap_mm": 0.3, "min_other_gap_mm": 0.5}}}), "R-024"
        )
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["channel"], "inferred")
        self.assertTrue(hits[0]["claim"].startswith("待验证（几何不完备"))
        self.assertIn("未解析图元", hits[0]["claim"])

    def test_missing_tracks_is_unknown(self):
        facts = facts_with([track("OTHER", 0, 0, 10, 0)])
        hits, status, loose = run(
            facts, params(hs={"CLK": {"meander": {"min_self_gap_mm": 0.5}}}), "R-024"
        )
        self.assertEqual(hits, [])
        self.assertEqual(status, "abstained")
        self.assertTrue(any("CLK" in u["missing"] and "没有走线" in u["missing"] for u in loose if u.get("about") == "R-024"))

    def test_non_parallel_segments_are_not_coupled(self):
        # two same-net segments forming an L (perpendicular) must not count as parallel pair
        facts = facts_with([
            track("CLK", 0, 0, 10, 0),
            track("CLK", 0, 0, 0, 0.4),
        ])
        hits, _, _ = run(
            facts, params(hs={"CLK": {"meander": {"min_self_gap_mm": 5.0}}}), "R-024"
        )
        self.assertEqual(hits, [])

    def test_two_layers_do_not_couple(self):
        facts = facts_with([
            track("CLK", 0, 0, 10, 0, layer=1),
            track("CLK", 0, 0.4, 10, 0.4, layer=2),
        ])
        hits, _, _ = run(
            facts, params(hs={"CLK": {"meander": {"min_self_gap_mm": 0.5}}}), "R-024"
        )
        self.assertEqual(hits, [])


class MeanderCliTests(unittest.TestCase):
    def test_fixture_with_meander_params(self):
        facts = build_facts(FIXTURE)
        params_obj = {
            "routing": {
                "high_speed": {"nets": {"SCLK": {"meander": {
                    "min_self_gap_mm": 0.3, "min_other_gap_mm": 0.25,
                }}}}
            }
        }
        hits, _, _ = run(facts, params_obj)
        self.assertEqual(len(hits), 1)
        claim = hits[0]["claim"]
        self.assertIn("高速网 SCLK", claim)
        self.assertIn("CS#", claim)
        self.assertIn("0.220mm", claim)
        self.assertIn("min_other_gap_mm=0.25", claim)
        self.assertEqual(hits[0]["channel"], "deterministic")
        self.assertNotIn("自耦合间距不足", claim)

    def test_cli_review_reports_r024(self):
        params_obj = {
            "routing": {
                "high_speed": {"nets": {"SCLK": {"meander": {
                    "min_self_gap_mm": 0.3, "min_other_gap_mm": 0.25,
                }}}}
            }
        }
        with tempfile.TemporaryDirectory() as tmp:
            params_path = Path(tmp) / "params.json"
            params_path.write_text(json.dumps(params_obj, ensure_ascii=False), encoding="utf-8")
            out = Path(tmp) / "out"
            proc = subprocess.run(
                [sys.executable, str(CLI), "review", str(FIXTURE),
                 "--params", str(params_path), "--out", str(out)],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            report = json.loads((out / "report.json").read_text(encoding="utf-8"))
            runs = {r["rule"]: r for r in report["rule_runs"]}
            self.assertEqual(report["summary"]["coverage"]["rules_total"], 24)
            self.assertEqual(runs["R-024"]["findings"], 1)
            self.assertEqual(runs["R-024"]["status"], "evaluated_with_unknowns")
            f = [x for x in report["findings"] if x["rule"] == "R-024"][0]
            self.assertEqual(f["severity"], "P1")
            self.assertEqual(f["channel"], "deterministic")
            self.assertEqual(f["suggestion"]["action"], "review_meander_spacing")
            md = (out / "report.md").read_text(encoding="utf-8")
            self.assertIn("等长绕线自耦合间距", md)
            # the rule's residual scope note is present
            self.assertTrue(any("绕线质量仅按走线中心线" in u["missing"] for u in report["unknowns"]))

    def test_invalid_meander_params_rejected_by_cli(self):
        params_obj = {"routing": {"high_speed": {"nets": {"SCLK": {"meander": {"coupling_range_mm": 1.0}}}}}}
        with tempfile.TemporaryDirectory() as tmp:
            params_path = Path(tmp) / "params.json"
            params_path.write_text(json.dumps(params_obj), encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, str(CLI), "review", str(FIXTURE),
                 "--params", str(params_path), "--out", str(Path(tmp) / "out")],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 2)
            payload = json.loads(proc.stdout.strip().splitlines()[-1])
            self.assertFalse(payload["ok"])
            self.assertIn("meander", payload["error"])


if __name__ == "__main__":
    unittest.main()
