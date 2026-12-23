"""Tests for v0.20.0 corner/bend and meander-amplitude geometric quality (R-025)."""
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


def facts_with(tracks, complete=True):
    names = {item["net"] for item in tracks}
    return {
        "project": {
            "name": "CORNER_TEST",
            "files": {"CORNER_TEST.eprj3": "0" * 64},
            "pcb_files": ["pcb/PCB1.epcb2"],
            "stats": {"components": 0, "nets": len(names)},
        },
        "components": [],
        "nets": {name: [] for name in sorted(names)},
        "geometry": {
            "units": "mm", "pads": {}, "tracks": list(tracks), "vias": [], "pours": [],
            "layers_seen": [1, 2], "duplicate_pads": [], "incomplete_pads": [],
            "unparsed_primitives": [], "geometry_complete": bool(complete), "errors": 0,
        },
    }


def params(hs=None, pairs=None):
    routing = {}
    if hs is not None:
        routing["high_speed"] = {"nets": hs}
    if pairs is not None:
        routing["diff_pairs"] = pairs
    return {"routing": routing}


def run(facts, params_obj, rule="R-025"):
    runs, hits, loose = run_rules(facts, params_obj)
    status = next(r["status"] for r in runs if r["rule"] == rule)
    return [h for h in hits if h["rule"] == rule], status, loose


def hairpin(net, gap_y=0.4, length=10.0, width=0.2, y0=0.0):
    return [
        track(net, 0, y0, length, y0, width),
        track(net, length, y0, length, y0 + gap_y, width),
        track(net, length, y0 + gap_y, 0, y0 + gap_y, width),
    ]


def accordion(net):
    """Three stacked legs: adjacent hairpin amplitudes 0.4, 0.5, 0.6."""
    return [
        track(net, 0, 0, 10, 0),
        track(net, 10, 0, 10, 0.4),
        track(net, 10, 0.4, 0, 0.4),
        track(net, 0, 0.4, 0, 0.9),
        track(net, 0, 0.9, 10, 0.9),
        track(net, 10, 0.9, 10, 1.5),
        track(net, 10, 1.5, 0, 1.5),
    ]


class CornerAmplitudeSchemaTests(unittest.TestCase):
    def test_valid_and_invalid(self):
        validate_params(params(hs={"CLK": {"corner": {"max_turn_deg": 45}, "amplitude": {"min_mm": 0.4, "max_mm": 0.8, "max_delta_mm": 0.1}}}))
        validate_params(params(hs={"CLK": {"amplitude": {"max_mm": 1.0}}}))
        validate_params(params(pairs=[{"p": "A", "n": "B", "corner": {"max_turn_deg": 90}, "amplitude": {"max_delta_mm": 0.2}}]))
        bad = [
            params(hs={"CLK": {"corner": {}}}),
            params(hs={"CLK": {"corner": {"max_turn_deg": 0}}}),
            params(hs={"CLK": {"corner": {"max_turn_deg": 180}}}),
            params(hs={"CLK": {"corner": {"max_turn_deg": 45, "bogus": 1}}}),
            params(hs={"CLK": {"amplitude": {}}}),
            params(hs={"CLK": {"amplitude": {"min_mm": 0.8, "max_mm": 0.4}}}),
            params(hs={"CLK": {"amplitude": {"min_mm": 0}}}),
            params(hs={"CLK": {"amplitude": {"max_delta_mm": 0}}}),
            params(hs={"CLK": {"amplitude": {"min_mm": 0.2, "bogus": 1}}}),
            params(pairs=[{"p": "A", "n": "B", "corner": "45"}]),
        ]
        for item in bad:
            with self.assertRaises(ValueError, msg=str(item)):
                validate_params(item)

    def test_not_configured_without_corner_or_amplitude(self):
        facts = facts_with([track("CLK", 0, 0, 10, 0)])
        runs, hits, _ = run_rules(facts, params(hs={"CLK": {"max_length_mm": 20}}))
        self.assertEqual(next(r["status"] for r in runs if r["rule"] == "R-025"), "not_configured")


class CornerRuleTests(unittest.TestCase):
    def test_right_angle_violates_45_limit(self):
        facts = facts_with([track("CLK", 0, 0, 10, 0), track("CLK", 10, 0, 10, 5)])
        hits, status, _ = run(facts, params(hs={"CLK": {"corner": {"max_turn_deg": 45}}}))
        self.assertEqual(len(hits), 1)
        hit = hits[0]
        self.assertEqual(hit["severity"], "P1")
        self.assertEqual(hit["channel"], "deterministic")
        self.assertIn("90.0°", hit["claim"])
        self.assertIn("max_turn_deg=45°", hit["claim"])
        self.assertIn("共 1 处", hit["claim"])
        self.assertIn("2 段交汇", hit["claim"])
        self.assertEqual(status, "evaluated_with_unknowns")

    def test_miter_45_passes_45_limit(self):
        facts = facts_with([track("CLK", 0, 0, 10, 0), track("CLK", 10, 0, 12, 2)])
        hits, _, _ = run(facts, params(hs={"CLK": {"corner": {"max_turn_deg": 45}}}))
        self.assertEqual(hits, [])

    def test_right_angle_allowed_by_90_limit(self):
        facts = facts_with([track("CLK", 0, 0, 10, 0), track("CLK", 10, 0, 10, 5)])
        hits, _, _ = run(facts, params(hs={"CLK": {"corner": {"max_turn_deg": 90}}}))
        self.assertEqual(hits, [])

    def test_reentrant_turn_135_violates_90_limit(self):
        facts = facts_with([track("CLK", 0, 0, 10, 0), track("CLK", 10, 0, 9, 1)])
        hits, _, _ = run(facts, params(hs={"CLK": {"corner": {"max_turn_deg": 90}}}))
        self.assertEqual(len(hits), 1)
        self.assertIn("135.0°", hits[0]["claim"])
        self.assertIn("max_turn_deg=90°", hits[0]["claim"])

    def test_collinear_split_is_not_a_corner(self):
        facts = facts_with([track("CLK", 0, 0, 5, 0), track("CLK", 5, 0, 10, 0)])
        hits, _, _ = run(facts, params(hs={"CLK": {"corner": {"max_turn_deg": 1}}}))
        self.assertEqual(hits, [])

    def test_tee_junction_is_reported_with_incident_count(self):
        facts = facts_with([
            track("CLK", 0, 0, 10, 0),
            track("CLK", 5, 0, 5, 5),
        ])
        hits, _, _ = run(facts, params(hs={"CLK": {"corner": {"max_turn_deg": 45}}}))
        self.assertEqual(len(hits), 1)
        self.assertIn("90.0°", hits[0]["claim"])
        self.assertIn("3 段交汇", hits[0]["claim"])

    def test_multiple_violations_count_and_worst(self):
        facts = facts_with([
            track("CLK", 0, 0, 10, 0),
            track("CLK", 10, 0, 10, 5),      # 90 deg at (10,0)
            track("CLK", 10, 5, 9, 4),       # 135 deg at (10,5)
        ])
        hits, _, _ = run(facts, params(hs={"CLK": {"corner": {"max_turn_deg": 45}}}))
        self.assertEqual(len(hits), 1)
        self.assertIn("135.0°", hits[0]["claim"])
        self.assertIn("共 2 处", hits[0]["claim"])

    def test_arc_like_polyline_passes(self):
        facts = facts_with([
            track("CLK", 0, 0, 2, 0),
            track("CLK", 2, 0, 3.732, 1),
            track("CLK", 3.732, 1, 4.732, 2.732),
            track("CLK", 4.732, 2.732, 4.732, 4.732),
        ])
        hits, _, _ = run(facts, params(hs={"CLK": {"corner": {"max_turn_deg": 35}}}))
        self.assertEqual(hits, [])

    def test_incomplete_geometry_downgrades(self):
        facts = facts_with([track("CLK", 0, 0, 10, 0), track("CLK", 10, 0, 10, 5)], complete=False)
        hits, _, _ = run(facts, params(hs={"CLK": {"corner": {"max_turn_deg": 45}}}))
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["channel"], "inferred")
        self.assertTrue(hits[0]["claim"].startswith("待验证（几何不完备"))

    def test_missing_tracks_is_unknown(self):
        facts = facts_with([track("OTHER", 0, 0, 10, 0)])
        hits, status, loose = run(facts, params(hs={"CLK": {"corner": {"max_turn_deg": 45}}}))
        self.assertEqual(hits, [])
        self.assertEqual(status, "abstained")
        self.assertTrue(any("CLK" in u["missing"] and "没有走线" in u["missing"] for u in loose if u.get("about") == "R-025"))

    def test_diff_pair_member_corner(self):
        facts = facts_with([
            track("DP", 0, 0, 10, 0), track("DP", 10, 0, 10, 5),
            track("DM", 0, 2, 10, 2),
        ])
        hits, _, _ = run(facts, params(pairs=[{"name": "USB", "p": "DP", "n": "DM", "corner": {"max_turn_deg": 45}}]))
        self.assertEqual(len(hits), 1)
        self.assertIn("差分对 USB 的 P 网 DP", hits[0]["claim"])
        self.assertNotIn("DM", hits[0]["claim"])


class AmplitudeRuleTests(unittest.TestCase):
    def test_amplitude_too_small(self):
        facts = facts_with(hairpin("CLK", gap_y=0.4))
        hits, status, _ = run(facts, params(hs={"CLK": {"amplitude": {"min_mm": 0.6}}}))
        self.assertEqual(len(hits), 1)
        hit = hits[0]
        self.assertEqual(hit["severity"], "P1")
        self.assertEqual(hit["channel"], "deterministic")
        self.assertIn("绕线幅度过小", hit["claim"])
        self.assertIn("0.400mm", hit["claim"])
        self.assertIn("amplitude.min_mm=0.6", hit["claim"])

    def test_amplitude_too_large(self):
        facts = facts_with(hairpin("CLK", gap_y=0.4))
        hits, _, _ = run(facts, params(hs={"CLK": {"amplitude": {"max_mm": 0.3}}}))
        self.assertEqual(len(hits), 1)
        self.assertIn("绕线幅度过大", hits[0]["claim"])
        self.assertIn("0.400mm", hits[0]["claim"])
        self.assertIn("amplitude.max_mm=0.3", hits[0]["claim"])

    def test_amplitude_within_range_passes(self):
        facts = facts_with(hairpin("CLK", gap_y=0.4))
        hits, _, _ = run(facts, params(hs={"CLK": {"amplitude": {"min_mm": 0.3, "max_mm": 0.5}}}))
        self.assertEqual(hits, [])

    def test_amplitude_uses_centreline_distance(self):
        # legs width 0.2, centre distance 0.4 -> amplitude 0.4 (edge gap 0.2)
        facts = facts_with(hairpin("CLK", gap_y=0.4))
        hits, _, _ = run(facts, params(hs={"CLK": {"amplitude": {"min_mm": 0.45}}}))
        self.assertEqual(len(hits), 1)
        self.assertIn("0.400mm", hits[0]["claim"])

    def test_amplitude_uniformity_delta(self):
        facts = facts_with(accordion("CLK"))
        hits, _, _ = run(facts, params(hs={"CLK": {"amplitude": {"max_delta_mm": 0.1}}}))
        self.assertEqual(len(hits), 1)
        hit = hits[0]
        self.assertEqual(hit["channel"], "deterministic")
        self.assertIn("绕线幅度不一致", hit["claim"])
        self.assertIn("0.200mm", hit["claim"])
        self.assertIn("0.400–0.600mm", hit["claim"])
        self.assertIn("max_delta_mm=0.1", hit["claim"])
        self.assertIn("3 对支腿", hit["claim"])

    def test_amplitude_uniformity_within_limit_passes(self):
        facts = facts_with(accordion("CLK"))
        hits, _, _ = run(facts, params(hs={"CLK": {"amplitude": {"max_delta_mm": 0.25}}}))
        self.assertEqual(hits, [])

    def test_separate_components_do_not_create_bogus_hairpin_pairs(self):
        facts = facts_with(
            hairpin("CLK", gap_y=0.4, length=10.0, y0=0.0)
            + hairpin("CLK", gap_y=1.0, length=10.0, y0=5.0)
        )
        # only two genuine hairpin pairs: amplitudes 0.4 and 1.0 -> delta 0.6
        hits, _, _ = run(facts, params(hs={"CLK": {"amplitude": {"max_mm": 2.0, "max_delta_mm": 0.3}}}))
        self.assertEqual(len(hits), 1)
        self.assertIn("0.600mm", hits[0]["claim"])
        self.assertIn("0.400–1.000mm", hits[0]["claim"])

    def test_no_hairpin_pairs_passes_silently(self):
        facts = facts_with([track("CLK", 0, 0, 10, 0)])
        hits, _, _ = run(facts, params(hs={"CLK": {"amplitude": {"min_mm": 0.5, "max_mm": 1.0}}}))
        self.assertEqual(hits, [])

    def test_incomplete_geometry_downgrades_amplitude(self):
        facts = facts_with(hairpin("CLK", gap_y=0.4), complete=False)
        hits, _, _ = run(facts, params(hs={"CLK": {"amplitude": {"min_mm": 0.6}}}))
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["channel"], "inferred")
        self.assertTrue(hits[0]["claim"].startswith("待验证（几何不完备"))


class CornerAmplitudeCliTests(unittest.TestCase):
    def test_fixture_routing_example_flags_xtalo_corner(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = subprocess.run(
                [sys.executable, str(CLI), "review", str(FIXTURE),
                 "--params", str(ROOT / "examples" / "routing.example.json"), "--out", tmp],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            report = json.loads((Path(tmp) / "report.json").read_text(encoding="utf-8"))
            runs = {r["rule"]: r for r in report["rule_runs"]}
            self.assertEqual(report["summary"]["coverage"]["rules_total"], 25)
            self.assertEqual(runs["R-025"]["status"], "evaluated_with_unknowns")
            self.assertEqual(runs["R-025"]["findings"], 1)
            r025 = [f for f in report["findings"] if f["rule"] == "R-025"]
            # XTALO has one 90-degree corner (limit 45); SCLK's 45-degree corners and its
            # amplitude declaration (no hairpin legs) pass
            claim = r025[0]["claim"]
            self.assertIn("高速网 XTALO", claim)
            self.assertIn("90.0°", claim)
            self.assertIn("max_turn_deg=45°", claim)
            self.assertIn("共 1 处", claim)
            self.assertFalse(any("SCLK" in f["claim"] for f in r025))
            self.assertEqual(r025[0]["channel"], "deterministic")
            self.assertEqual(r025[0]["severity"], "P1")

    def test_cli_review_reports_r025_and_action(self):
        params_obj = {"routing": {"high_speed": {"nets": {"SCLK": {"amplitude": {"min_mm": 0.5}}}}}}
        # SCLK has no hairpin pairs, so amplitude passes; add XTALO corner to get a finding
        params_obj["routing"]["high_speed"]["nets"]["XTALO"] = {"corner": {"max_turn_deg": 45}}
        with tempfile.TemporaryDirectory() as tmp:
            params_path = Path(tmp) / "params.json"
            params_path.write_text(json.dumps(params_obj), encoding="utf-8")
            out = Path(tmp) / "out"
            proc = subprocess.run(
                [sys.executable, str(CLI), "review", str(FIXTURE),
                 "--params", str(params_path), "--out", str(out)],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            report = json.loads((out / "report.json").read_text(encoding="utf-8"))
            r025 = [f for f in report["findings"] if f["rule"] == "R-025"]
            self.assertEqual(len(r025), 1)
            self.assertEqual(r025[0]["suggestion"]["action"], "fix_corner_or_amplitude")
            self.assertTrue(any("拐角按相邻走线段方向夹角计算" in u["missing"] for u in report["unknowns"]))
            md = (out / "report.md").read_text(encoding="utf-8")
            self.assertIn("XTALO", md)

    def test_invalid_corner_params_rejected_by_cli(self):
        params_obj = {"routing": {"high_speed": {"nets": {"SCLK": {"corner": {"max_turn_deg": 180}}}}}}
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
            self.assertIn("max_turn_deg", payload["error"])


if __name__ == "__main__":
    unittest.main()
