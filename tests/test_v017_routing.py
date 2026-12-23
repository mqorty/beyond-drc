"""Tests for v0.17.0 routing rules R-019 ~ R-021 (high-speed & differential routing)."""
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from bdrc.eprj3 import build_facts  # noqa: E402
from bdrc.rules import RULES, run_rules, validate_params  # noqa: E402
from bdrc.rules import rule_diff_pair_routing, rule_high_speed_routing, rule_reference_plane  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "AD5941-EIS"
CLI = ROOT / "scripts" / "beyond_drc.py"


# --------------------------------------------------------------------------- #
# synthetic geometry helpers


def track(net, layer, x1, y1, x2, y2, width=0.2):
    return {
        "net": net, "layer": layer,
        "x1_mm": float(x1), "y1_mm": float(y1), "x2_mm": float(x2), "y2_mm": float(y2),
        "width_mm": float(width),
    }


def via(net, x, y, hole=0.3, diameter=0.6, via_type="NORMAL"):
    return {
        "net": net, "x_mm": float(x), "y_mm": float(y),
        "diameter_mm": diameter, "hole_mm": hole, "via_type": via_type,
    }


def pour_rect(net, layer, x0, y0, x1, y1):
    ring = [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]
    return {
        "net": net, "layer": layer, "name": "POUR_TEST",
        "polygons": [ring],
        "fills": [{"fill": True, "polygons": [ring], "strokes": [], "width_mm": 0.0}],
    }


def facts_with(tracks=(), vias=(), pours=(), pads=None, nets=None, complete=True, layers_seen=(1, 2), unparsed=()):
    names = set(nets or {})
    for item in tracks:
        names.add(item["net"])
    for item in vias:
        names.add(item["net"])
    return {
        "project": {
            "name": "ROUTING_TEST",
            "files": {"ROUTING_TEST.eprj3": "0" * 64},
            "pcb_files": ["pcb/PCB1.epcb2"],
            "stats": {"components": 0, "nets": len(names)},
        },
        "components": [],
        "nets": {name: [] for name in sorted(names)},
        "geometry": {
            "units": "mm",
            "pads": pads or {},
            "tracks": list(tracks),
            "vias": list(vias),
            "pours": list(pours),
            "layers_seen": list(layers_seen),
            "duplicate_pads": [],
            "incomplete_pads": [],
            "unparsed_primitives": list(unparsed),
            "geometry_complete": bool(complete),
            "errors": 0,
        },
    }


def params_routing(**routing):
    return {"routing": routing}


def findings_for(facts, params, rule):
    runs, hits, _ = run_rules(facts, params)
    status = next(r["status"] for r in runs if r["rule"] == rule)
    return [h for h in hits if h["rule"] == rule], status


# --------------------------------------------------------------------------- #
# schema


class RoutingSchemaTests(unittest.TestCase):
    def test_valid_routing_passes(self):
        validate_params(
            params_routing(
                reference_nets=["GND"],
                max_plane_gap_mm=0.5,
                high_speed={
                    "nets": {
                        "SCLK": {"max_length_mm": 20, "max_vias": 1, "layers": [1], "min_width_mm": 0.15, "max_width_mm": 0.3}
                    }
                },
                diff_pairs=[
                    {
                        "name": "USB", "p": "DP", "n": "DM", "max_skew_mm": 0.5, "max_vias": 2,
                        "layers": [1], "min_width_mm": 0.1, "max_width_mm": 0.3,
                        "coupled": {"max_gap_mm": 0.2, "min_ratio": 0.8},
                        "reference_nets": ["GND"], "max_plane_gap_mm": 1.0,
                    }
                ],
            )
        )

    def test_invalid_routing_rejected(self):
        cases = [
            {"routing": {"unknown": 1}},
            {"routing": {"high_speed": {"nets": {"X": {"max_length_mm": -1}}}}},
            {"routing": {"high_speed": {"nets": {"X": {"max_vias": 1.5}}}}},
            {"routing": {"high_speed": {"nets": {"X": {"layers": []}}}}},
            {"routing": {"high_speed": {"nets": {"X": {"layers": [3]}}}}},
            {"routing": {"high_speed": {"nets": {"X": {"layers": [1, 1]}}}}},
            {"routing": {"high_speed": {"nets": {"X": {"min_width_mm": 0.3, "max_width_mm": 0.2}}}}},
            {"routing": {"high_speed": {"nets": {"X": {"reference_nets": []}}}}},
            {"routing": {"diff_pairs": [{"p": "A", "n": "A"}]}},
            {"routing": {"diff_pairs": [{"p": "A"}]}},
            {"routing": {"diff_pairs": [{"p": "A", "n": "B", "max_skew_mm": 0}]}},
            {"routing": {"diff_pairs": [{"p": "A", "n": "B", "coupled": {"max_gap_mm": 0.2}}]}},
            {"routing": {"diff_pairs": [{"p": "A", "n": "B", "coupled": {"max_gap_mm": 0.2, "min_ratio": 1.2}}]}},
            {"routing": {"diff_pairs": [{"p": "A", "n": "B", "coupled": {"max_gap_mm": -0.1, "min_ratio": 0.5}}]}},
            {"routing": {"max_plane_gap_mm": -0.5}},
            {"routing": {"diff_pairs": [{"p": "A", "n": "B", "bogus": 1}]}},
        ]
        for bad in cases:
            with self.assertRaises(ValueError, msg=str(bad)):
                validate_params(bad)

    def test_rule_registry_has_routing_rules(self):
        ids = [spec.id for spec in RULES]
        self.assertEqual(len(ids), 25)
        self.assertEqual(ids[-7:], ["R-019", "R-020", "R-021", "R-022", "R-023", "R-024", "R-025"])


# --------------------------------------------------------------------------- #
# R-020 high-speed nets


class HighSpeedRoutingTests(unittest.TestCase):
    def test_length_violation_deterministic(self):
        facts = facts_with([track("CLK", 1, 0, 0, 10, 0)])
        hits, status = findings_for(facts, params_routing(high_speed={"nets": {"CLK": {"max_length_mm": 5}}}), "R-020")
        self.assertEqual(len(hits), 1)
        hit = hits[0]
        self.assertEqual(hit["severity"], "P1")
        self.assertEqual(hit["channel"], "deterministic")
        self.assertIn("10.000mm", hit["claim"])
        self.assertIn("max_length_mm=5mm", hit["claim"])
        self.assertEqual(status, "evaluated_with_unknowns")

    def test_length_within_limit_passes(self):
        facts = facts_with([track("CLK", 1, 0, 0, 10, 0)])
        hits, status = findings_for(facts, params_routing(high_speed={"nets": {"CLK": {"max_length_mm": 10}}}), "R-020")
        self.assertEqual(hits, [])
        self.assertEqual(status, "evaluated_with_unknowns")

    def test_via_count_violation(self):
        facts = facts_with(
            [track("CLK", 1, 0, 0, 4, 0), track("CLK", 2, 4, 0, 8, 0)],
            [via("CLK", 4, 0), via("CLK", 2, 0)],
        )
        hits, _ = findings_for(facts, params_routing(high_speed={"nets": {"CLK": {"max_vias": 1}}}), "R-020")
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["channel"], "deterministic")
        self.assertIn("过孔数 2", hits[0]["claim"])
        self.assertIn("max_vias=1", hits[0]["claim"])

    def test_layer_not_allowed(self):
        facts = facts_with([track("CLK", 1, 0, 0, 4, 0), track("CLK", 2, 4, 0, 8, 0)], [via("CLK", 4, 0)])
        hits, _ = findings_for(facts, params_routing(high_speed={"nets": {"CLK": {"layers": [1]}}}), "R-020")
        self.assertEqual(len(hits), 1)
        self.assertIn("[2]", hits[0]["claim"])
        self.assertIn("layers", hits[0]["claim"])

    def test_width_bounds(self):
        facts = facts_with([track("CLK", 1, 0, 0, 4, 0, 0.1), track("CLK", 1, 4, 0, 8, 0, 0.5)])
        hits, _ = findings_for(
            facts, params_routing(high_speed={"nets": {"CLK": {"min_width_mm": 0.2, "max_width_mm": 0.3}}}), "R-020"
        )
        claims = [h["claim"] for h in hits]
        self.assertEqual(len(claims), 2)
        self.assertTrue(any("小于声明 min_width_mm=0.2" in c and "0.1" in c for c in claims))
        self.assertTrue(any("大于声明 max_width_mm=0.3" in c and "0.5" in c for c in claims))

    def test_missing_net_is_unknown(self):
        facts = facts_with([track("CLK", 1, 0, 0, 4, 0)])
        hits, status = findings_for(facts, params_routing(high_speed={"nets": {"NOPE": {"max_length_mm": 5}}}), "R-020")
        self.assertEqual(hits, [])
        self.assertEqual(status, "abstained")
        runs, _, loose = run_rules(facts, params_routing(high_speed={"nets": {"NOPE": {"max_length_mm": 5}}}))
        self.assertTrue(any("没有走线" in u["missing"] and u["about"] == "R-020" for u in loose))

    def test_no_geometry_is_unknown(self):
        facts = facts_with([])
        runs, hits, loose = run_rules(facts, params_routing(high_speed={"nets": {"CLK": {"max_length_mm": 5}}}))
        self.assertEqual(hits, [])
        run = next(r for r in runs if r["rule"] == "R-020")
        self.assertEqual(run["status"], "abstained")
        self.assertTrue(any("缺少可解析的走线几何" in u["missing"] for u in loose))

    def test_incomplete_geometry_downgrades_to_inferred(self):
        facts = facts_with([track("CLK", 1, 0, 0, 10, 0)], complete=False)
        hits, _ = findings_for(facts, params_routing(high_speed={"nets": {"CLK": {"max_length_mm": 5}}}), "R-020")
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["channel"], "inferred")
        self.assertTrue(hits[0]["claim"].startswith("待验证（几何不完备"))

    def test_unparsed_primitive_for_net_downgrades(self):
        facts = facts_with(
            [track("CLK", 1, 0, 0, 10, 0)],
            unparsed=[{"type": "LINE", "net": "CLK", "reason": "缺少坐标"}],
        )
        hits, _ = findings_for(facts, params_routing(high_speed={"nets": {"CLK": {"max_length_mm": 5}}}), "R-020")
        self.assertEqual(hits[0]["channel"], "inferred")
        self.assertIn("缺少坐标", hits[0]["claim"])

    def test_not_configured_without_routing(self):
        facts = facts_with([track("CLK", 1, 0, 0, 10, 0)])
        runs, _, _ = run_rules(facts, None)
        for rule in ("R-019", "R-020", "R-021"):
            run = next(r for r in runs if r["rule"] == rule)
            self.assertEqual(run["status"], "not_configured", rule)


# --------------------------------------------------------------------------- #
# R-019 differential pairs


class DiffPairRoutingTests(unittest.TestCase):
    def _pair(self, **extra):
        spec = {"name": "PAIR", "p": "DP", "n": "DM"}
        spec.update(extra)
        return spec

    def test_skew_violation_deterministic(self):
        facts = facts_with(
            [track("DP", 1, 0, 0, 10, 0), track("DM", 1, 0, 1, 10.5, 1)]
        )
        hits, status = findings_for(facts, params_routing(diff_pairs=[self._pair(max_skew_mm=0.2)]), "R-019")
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["channel"], "deterministic")
        self.assertIn("0.500mm", hits[0]["claim"])
        self.assertIn("max_skew_mm=0.2", hits[0]["claim"])
        self.assertEqual(status, "evaluated_with_unknowns")

    def test_skew_within_limit_passes(self):
        facts = facts_with([track("DP", 1, 0, 0, 10, 0), track("DM", 1, 0, 1, 10.1, 1)])
        hits, _ = findings_for(facts, params_routing(diff_pairs=[self._pair(max_skew_mm=0.2)]), "R-019")
        self.assertEqual(hits, [])

    def test_layer_mismatch(self):
        facts = facts_with(
            [track("DP", 1, 0, 0, 10, 0), track("DM", 2, 0, 1, 10, 1)],
            [via("DM", 0, 1)],
        )
        hits, _ = findings_for(facts, params_routing(diff_pairs=[self._pair()]), "R-019")
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["channel"], "deterministic")
        self.assertIn("所在铜层不一致", hits[0]["claim"])

    def test_cross_layer_pair(self):
        facts = facts_with(
            [track("DP", 1, 0, 0, 4, 0), track("DP", 2, 4, 0, 8, 0),
             track("DM", 1, 0, 1, 4, 1), track("DM", 2, 4, 1, 8, 1)],
            [via("DP", 4, 0), via("DM", 4, 1)],
        )
        hits, _ = findings_for(facts, params_routing(diff_pairs=[self._pair()]), "R-019")
        self.assertEqual(len(hits), 1)
        self.assertIn("跨层走线", hits[0]["claim"])

    def test_via_count_per_net(self):
        facts = facts_with(
            [track("DP", 1, 0, 0, 10, 0), track("DM", 1, 0, 1, 10, 1)],
            [via("DP", 3, 0), via("DP", 6, 0), via("DM", 3, 1)],
        )
        hits, _ = findings_for(facts, params_routing(diff_pairs=[self._pair(max_vias=1)]), "R-019")
        self.assertEqual(len(hits), 1)
        self.assertIn("DP", hits[0]["claim"])
        self.assertIn("过孔数 2 超过声明 max_vias=1", hits[0]["claim"])

    def test_width_out_of_range(self):
        facts = facts_with(
            [track("DP", 1, 0, 0, 10, 0, 0.15), track("DM", 1, 0, 1, 10, 1, 0.25)]
        )
        hits, _ = findings_for(
            facts, params_routing(diff_pairs=[self._pair(min_width_mm=0.2, max_width_mm=0.3)]), "R-019"
        )
        self.assertEqual(len(hits), 1)
        self.assertIn("DP", hits[0]["claim"])
        self.assertIn("0.15", hits[0]["claim"])
        self.assertIn("min_width_mm", hits[0]["claim"])

    def test_coupling_poor_ratio_inferred(self):
        facts = facts_with(
            [track("DP", 1, 0, 0, 10, 0), track("DM", 1, 0, 5.0, 10, 5.0)]
        )
        hits, _ = findings_for(
            facts,
            params_routing(diff_pairs=[self._pair(coupled={"max_gap_mm": 0.3, "min_ratio": 0.8})]),
            "R-019",
        )
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["channel"], "inferred")
        self.assertTrue(hits[0]["claim"].startswith("待验证"))
        self.assertIn("耦合比例不足", hits[0]["claim"])
        self.assertIn("min_ratio=80%", hits[0]["claim"])

    def test_coupling_tight_pair_passes(self):
        facts = facts_with(
            [track("DP", 1, 0, 0, 10, 0, 0.2), track("DM", 1, 0, 0.3, 10, 0.3, 0.2)]
        )
        hits, _ = findings_for(
            facts,
            params_routing(diff_pairs=[self._pair(coupled={"max_gap_mm": 0.15, "min_ratio": 0.9})]),
            "R-019",
        )
        self.assertEqual(hits, [])

    def test_missing_pair_member_is_unknown(self):
        facts = facts_with([track("DP", 1, 0, 0, 10, 0)])
        params = params_routing(diff_pairs=[self._pair(max_skew_mm=0.2)])
        hits, status = findings_for(facts, params, "R-019")
        self.assertEqual(hits, [])
        self.assertEqual(status, "abstained")
        _, _, loose = run_rules(facts, params)
        self.assertTrue(any("DM" in u["missing"] and "没有走线" in u["missing"] for u in loose))

    def test_incomplete_geometry_skew_is_inferred(self):
        facts = facts_with(
            [track("DP", 1, 0, 0, 10, 0), track("DM", 1, 0, 1, 10.5, 1)],
            complete=False,
        )
        hits, _ = findings_for(facts, params_routing(diff_pairs=[self._pair(max_skew_mm=0.2)]), "R-019")
        self.assertEqual(hits[0]["channel"], "inferred")
        self.assertTrue(hits[0]["claim"].startswith("待验证（几何不完备"))

    def test_no_geometry_is_unknown(self):
        facts = facts_with([])
        hits, status = findings_for(facts, params_routing(diff_pairs=[self._pair(max_skew_mm=0.2)]), "R-019")
        self.assertEqual(hits, [])
        self.assertEqual(status, "abstained")


# --------------------------------------------------------------------------- #
# R-021 reference plane


class ReferencePlaneTests(unittest.TestCase):
    def _facts(self, tracks, pours, pads=None, ref="GND"):
        return facts_with(tracks, pours=pours, pads=pads, nets=[ref])

    def test_full_plane_passes(self):
        facts = self._facts(
            [track("CLK", 1, 0, 0, 10, 0)],
            [pour_rect("GND", 2, -2, -2, 15, 2)],
        )
        hits, status = findings_for(
            facts, params_routing(reference_nets=["GND"], max_plane_gap_mm=0.3,
                                  high_speed={"nets": {"CLK": {"max_length_mm": 50}}}), "R-021"
        )
        self.assertEqual(hits, [])
        self.assertEqual(status, "evaluated_with_unknowns")

    def test_slot_in_plane_reported(self):
        facts = self._facts(
            [track("CLK", 1, 0, 0, 10, 0)],
            [pour_rect("GND", 2, -2, -2, 4.5, 2), pour_rect("GND", 2, 5.5, -2, 15, 2)],
        )
        hits, _ = findings_for(
            facts, params_routing(reference_nets=["GND"], max_plane_gap_mm=0.3,
                                  high_speed={"nets": {"CLK": {"max_length_mm": 50}}}), "R-021"
        )
        self.assertEqual(len(hits), 1)
        hit = hits[0]
        self.assertEqual(hit["severity"], "P1")
        self.assertEqual(hit["channel"], "inferred")
        self.assertTrue(hit["claim"].startswith("待验证"))
        self.assertIn("参考网络 GND 铜存在", hit["claim"])
        self.assertIn("max_plane_gap_mm=0.3", hit["claim"])
        evidence_text = json.dumps(hit["evidence"], ensure_ascii=False)
        self.assertIn("PLANE net=CLK", evidence_text)

    def test_gap_within_declared_tolerance_passes(self):
        facts = self._facts(
            [track("CLK", 1, 0, 0, 10, 0)],
            [pour_rect("GND", 2, -2, -2, 4.5, 2), pour_rect("GND", 2, 5.5, -2, 15, 2)],
        )
        hits, _ = findings_for(
            facts, params_routing(reference_nets=["GND"], max_plane_gap_mm=1.5,
                                  high_speed={"nets": {"CLK": {"max_length_mm": 50}}}), "R-021"
        )
        self.assertEqual(hits, [])

    def test_missing_reference_copper_everywhere(self):
        facts = self._facts([track("CLK", 1, 0, 0, 10, 0)], [])
        hits, _ = findings_for(
            facts, params_routing(reference_nets=["GND"], max_plane_gap_mm=0.3,
                                  high_speed={"nets": {"CLK": {"max_length_mm": 50}}}), "R-021"
        )
        self.assertEqual(len(hits), 1)
        self.assertIn("10.0", hits[0]["claim"])

    def test_reference_track_and_pad_cover(self):
        # a GND track along the same layer as the high-speed trace plus a pad
        facts = facts_with(
            [track("CLK", 2, 0, 0, 10, 0), track("GND", 1, -2, 0, 12, 0, 1.0)],
            pours=[],
            pads={"C1": {"1": {"x_mm": 11.0, "y_mm": 0.0, "width_mm": 4.0, "height_mm": 4.0,
                               "net": "GND", "layers": [1], "through": False}}},
            nets=["GND"],
        )
        hits, _ = findings_for(
            facts, params_routing(reference_nets=["GND"], max_plane_gap_mm=0.1,
                                  high_speed={"nets": {"CLK": {"max_length_mm": 50}}}), "R-021"
        )
        self.assertEqual(hits, [])

    def test_per_net_plane_override(self):
        facts = self._facts(
            [track("CLK", 1, 0, 0, 10, 0)],
            [pour_rect("GND", 2, -2, -2, 4.5, 2), pour_rect("GND", 2, 5.5, -2, 15, 2)],
        )
        params = params_routing(
            reference_nets=["GND"], max_plane_gap_mm=0.3,
            high_speed={"nets": {"CLK": {"max_plane_gap_mm": 2.0, "max_length_mm": 50}}},
        )
        hits, _ = findings_for(facts, params, "R-021")
        self.assertEqual(hits, [])

    def test_diff_pair_members_are_checked(self):
        facts = self._facts(
            [track("DP", 1, 0, 0, 10, 0), track("DM", 1, 0, 0.3, 10, 0.3)],
            [pour_rect("GND", 2, -2, -2, 4.5, 2), pour_rect("GND", 2, 5.5, -2, 15, 2)],
        )
        hits, _ = findings_for(
            facts,
            params_routing(
                reference_nets=["GND"], max_plane_gap_mm=0.3,
                diff_pairs=[{"p": "DP", "n": "DM", "max_skew_mm": 1.0}],
            ),
            "R-021",
        )
        self.assertEqual(len(hits), 2)
        self.assertTrue(all("差分对 DP/DM" in h["claim"] for h in hits))

    def test_target_without_reference_declaration_is_unknown(self):
        facts = facts_with(
            [track("CLK", 1, 0, 0, 10, 0), track("DATA", 1, 0, 5, 10, 5)],
            pours=[pour_rect("GND", 2, -2, -5, 15, 8)],
            nets=["GND"],
        )
        # rule configured through CLK (has per-net reference), DATA has nothing declared
        params = params_routing(
            high_speed={
                "nets": {
                    "CLK": {"max_length_mm": 50, "reference_nets": ["GND"], "max_plane_gap_mm": 0.3},
                    "DATA": {"max_length_mm": 50},
                }
            }
        )
        hits, status = findings_for(facts, params, "R-021")
        self.assertEqual(hits, [])
        self.assertEqual(status, "abstained")
        _, _, loose = run_rules(facts, params)
        self.assertTrue(any("DATA" in u["missing"] and "未声明参考网络" in u["missing"] for u in loose))

    def test_missing_track_for_target_is_unknown(self):
        facts = self._facts([track("OTHER", 1, 0, 0, 10, 0)], [pour_rect("GND", 2, -2, -2, 15, 2)])
        params = params_routing(
            reference_nets=["GND"], max_plane_gap_mm=0.3,
            high_speed={"nets": {"GHOST": {"max_length_mm": 50}}},
        )
        hits, status = findings_for(facts, params, "R-021")
        self.assertEqual(hits, [])
        self.assertEqual(status, "abstained")


# --------------------------------------------------------------------------- #
# CLI / public fixture


class RoutingCliTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.facts = build_facts(FIXTURE)

    def test_fixture_routing_example_review(self):
        with tempfile_dir() as tmp:
            proc = subprocess.run(
                [sys.executable, str(CLI), "review", str(FIXTURE),
                 "--params", str(ROOT / "examples" / "routing.example.json"), "--out", tmp],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            report = json.loads((Path(tmp) / "report.json").read_text(encoding="utf-8"))
            runs = {r["rule"]: r for r in report["rule_runs"]}
            self.assertEqual(report["summary"]["coverage"]["rules_total"], 25)
            self.assertEqual(runs["R-019"]["status"], "not_configured")
            self.assertEqual(runs["R-020"]["status"], "evaluated_with_unknowns")
            self.assertEqual(runs["R-021"]["status"], "evaluated_with_unknowns")
            r020 = [f for f in report["findings"] if f["rule"] == "R-020"]
            self.assertEqual(len(r020), 1)
            self.assertEqual(r020[0]["channel"], "deterministic")
            self.assertEqual(r020[0]["severity"], "P1")
            self.assertIn("SCLK", r020[0]["claim"])
            self.assertIn("13.684mm", r020[0]["claim"])
            r021 = [f for f in report["findings"] if f["rule"] == "R-021"]
            self.assertGreaterEqual(len(r021), 1)
            self.assertTrue(all(f["channel"] == "inferred" and f["severity"] == "P1" for f in r021))
            self.assertTrue(any("SCLK" in f["claim"] for f in r021))
            # XTAL nets must not be flagged by the length/plane rules (declared limits satisfied);
            # R-025 deliberately flags XTALO's 90-degree corner in this example
            self.assertFalse(any(
                ("XTALI" in f["claim"] or "XTALO" in f["claim"])
                for f in report["findings"] if f["rule"] in ("R-020", "R-021")
            ))
            evidence_ids = {e["id"] for e in report["evidence"]}
            for finding in report["findings"]:
                self.assertTrue(set(finding["evidence"]) <= evidence_ids)
            md = (Path(tmp) / "report.md").read_text(encoding="utf-8")
            self.assertIn("高速网 SCLK 走线总长", md)

    def test_diff_pair_declaration_on_fixture(self):
        params = {
            "routing": {
                "diff_pairs": [{
                    "name": "SPI_CLK_DATA", "p": "SCLK", "n": "MOSI",
                    "max_skew_mm": 0.1, "coupled": {"max_gap_mm": 0.3, "min_ratio": 0.8},
                }]
            }
        }
        with tempfile_dir() as tmp:
            params_path = Path(tmp) / "params.json"
            params_path.write_text(json.dumps(params, ensure_ascii=False), encoding="utf-8")
            out = Path(tmp) / "out"
            proc = subprocess.run(
                [sys.executable, str(CLI), "review", str(FIXTURE),
                 "--params", str(params_path), "--out", str(out)],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            report = json.loads((out / "report.json").read_text(encoding="utf-8"))
            r019 = [f for f in report["findings"] if f["rule"] == "R-019"]
            self.assertEqual(len(r019), 2)
            channels = {f["channel"] for f in r019}
            self.assertEqual(channels, {"deterministic", "inferred"})
            self.assertTrue(any("长度不相等" in f["claim"] for f in r019))
            self.assertTrue(any("耦合比例不足" in f["claim"] for f in r019))

    def test_intent_candidates_include_routing(self):
        from bdrc.describe import apply_answers, describe_facts
        from bdrc.intent import build_intent_plan

        bf = describe_facts(self.facts, "tests/fixtures/AD5941-EIS")
        confirmed = apply_answers(
            bf,
            {
                "schema_version": "1.0",
                "project": {"digest": bf["project"]["digest"]},
                "answers": {q["id"]: {"answer": "yes"} for q in bf["questions"]},
            },
        )
        plan = build_intent_plan(self.facts, confirmed)
        routing = plan["candidates"]["routing"]
        nets = {item["net"] for item in routing["high_speed_candidates"]}
        self.assertTrue({"SCLK", "MOSI", "MISO", "CS#", "XTALI", "XTALO"} <= nets)
        self.assertEqual(routing["differential_pairs"], [])
        self.assertIn("routing.example.json", routing["note"])

    def test_invalid_routing_params_rejected_by_cli(self):
        params = {"routing": {"high_speed": {"nets": {"SCLK": {"layers": [9]}}}}}
        with tempfile_dir() as tmp:
            params_path = Path(tmp) / "params.json"
            params_path.write_text(json.dumps(params), encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, str(CLI), "review", str(FIXTURE),
                 "--params", str(params_path), "--out", str(Path(tmp) / "out")],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 2)
            payload = json.loads(proc.stdout.strip().splitlines()[-1])
            self.assertFalse(payload["ok"])
            self.assertIn("routing.high_speed.nets[SCLK].layers", payload["error"])


class tempfile_dir:
    """Tiny wrapper so tests do not leak directories."""

    def __enter__(self):
        import tempfile

        self._ctx = tempfile.TemporaryDirectory()
        return self._ctx.__enter__()

    def __exit__(self, *exc):
        return self._ctx.__exit__(*exc)


if __name__ == "__main__":
    unittest.main()
