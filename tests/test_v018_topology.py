"""Tests for v0.18.0 routing topology (R-022 stubs/branches) and matched-length groups (R-023)."""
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
from bdrc.rules import rule_length_group, rule_routing_topology  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "AD5941-EIS"
CLI = ROOT / "scripts" / "beyond_drc.py"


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


def pad(designator, pad_num, net, x, y, layers=(1,), pin=None, size=1.0):
    return (
        designator, str(pad_num),
        {
            "x_mm": float(x), "y_mm": float(y), "width_mm": size, "height_mm": size,
            "net": net, "layers": list(layers), "pin": pin,
            "through": bool(set(layers) >= {1, 2}),
        },
    )


def facts_with(tracks=(), vias=(), pads=(), complete=True, unparsed=()):
    pad_map = {}
    names = set()
    for designator, pad_num, data in pads:
        pad_map.setdefault(designator, {})[pad_num] = data
        if data.get("net"):
            names.add(data["net"])
    for item in list(tracks) + list(vias):
        names.add(item["net"])
    return {
        "project": {
            "name": "TOPO_TEST",
            "files": {"TOPO_TEST.eprj3": "0" * 64},
            "pcb_files": ["pcb/PCB1.epcb2"],
            "stats": {"components": 0, "nets": len(names)},
        },
        "components": [],
        "nets": {name: [] for name in sorted(names)},
        "geometry": {
            "units": "mm",
            "pads": pad_map,
            "tracks": list(tracks),
            "vias": list(vias),
            "pours": [],
            "layers_seen": [1, 2],
            "duplicate_pads": [],
            "incomplete_pads": [],
            "unparsed_primitives": list(unparsed),
            "geometry_complete": bool(complete),
            "errors": 0,
        },
    }


def params(**routing):
    return {"routing": routing}


def run(facts, params_obj, rule):
    runs, hits, loose = run_rules(facts, params_obj)
    status = next(r["status"] for r in runs if r["rule"] == rule)
    return [h for h in hits if h["rule"] == rule], status, loose


class TopologySchemaTests(unittest.TestCase):
    def test_valid_and_invalid(self):
        validate_params(params(
            high_speed={"nets": {"CLK": {"max_stub_mm": 0.5, "topology": "point_to_point"}}},
            diff_pairs=[{"p": "A", "n": "B", "max_stub_mm": 1.0, "topology": "point_to_point"}],
            length_groups=[{"name": "BUS", "nets": ["A", "B", "C"], "max_delta_mm": 0.2}],
        ))
        bad = [
            params(high_speed={"nets": {"CLK": {"max_stub_mm": -0.1}}}),
            params(high_speed={"nets": {"CLK": {"topology": "star"}}}),
            params(diff_pairs=[{"p": "A", "n": "B", "topology": "tree"}]),
            params(length_groups=[{"nets": ["A"], "max_delta_mm": 1}]),
            params(length_groups=[{"nets": ["A", "A"], "max_delta_mm": 1}]),
            params(length_groups=[{"nets": ["A", "B"]}]),
            params(length_groups=[{"nets": ["A", "B"], "max_delta_mm": 0}]),
            params(length_groups=[{"nets": ["A", "B"], "max_delta_mm": 1, "bogus": 1}]),
            params(length_groups=[{"nets": ["A", ""], "max_delta_mm": 1}]),
        ]
        for item in bad:
            with self.assertRaises(ValueError, msg=str(item)):
                validate_params(item)

    def test_not_configured_without_stub_or_groups(self):
        facts = facts_with(
            [track("CLK", 1, 0, 0, 10, 0)],
            pads=[pad("P1", "1", "CLK", 0, 0), pad("P2", "1", "CLK", 10, 0)],
        )
        runs, hits, _ = run_rules(facts, params(high_speed={"nets": {"CLK": {"max_length_mm": 20}}}))
        statuses = {r["rule"]: r["status"] for r in runs}
        self.assertEqual(statuses["R-022"], "not_configured")
        self.assertEqual(statuses["R-023"], "not_configured")


class TopologyRuleTests(unittest.TestCase):
    def _line(self, net="CLK"):
        return facts_with(
            [track(net, 1, 0, 0, 10, 0)],
            pads=[pad("P1", "1", net, 0, 0), pad("P2", "1", net, 10, 0)],
        )

    def test_point_to_point_passes(self):
        hits, status, _ = run(
            self._line(),
            params(high_speed={"nets": {"CLK": {"topology": "point_to_point", "max_stub_mm": 0.5}}}),
            "R-022",
        )
        self.assertEqual(hits, [])
        self.assertEqual(status, "evaluated_with_unknowns")

    def test_dangling_stub_reported(self):
        facts = facts_with(
            [track("CLK", 1, 0, 0, 10, 0), track("CLK", 1, 5, 0, 5, 3)],
            pads=[pad("P1", "1", "CLK", 0, 0), pad("P2", "1", "CLK", 10, 0)],
        )
        hits, status, _ = run(
            facts, params(high_speed={"nets": {"CLK": {"max_stub_mm": 1.0}}}), "R-022"
        )
        self.assertEqual(len(hits), 1)
        hit = hits[0]
        self.assertEqual(hit["severity"], "P1")
        self.assertEqual(hit["channel"], "deterministic")
        self.assertIn("3.000mm", hit["claim"])
        self.assertIn("max_stub_mm=1mm", hit["claim"])
        self.assertIn("悬空走线端", hit["claim"])
        self.assertIn("(5.00,0.00)", hit["claim"])

    def test_stub_within_limit_passes(self):
        facts = facts_with(
            [track("CLK", 1, 0, 0, 10, 0), track("CLK", 1, 5, 0, 5, 0.5)],
            pads=[pad("P1", "1", "CLK", 0, 0), pad("P2", "1", "CLK", 10, 0)],
        )
        hits, _, _ = run(facts, params(high_speed={"nets": {"CLK": {"max_stub_mm": 1.0}}}), "R-022")
        self.assertEqual(hits, [])

    def test_tee_branch_to_third_pad_violates_point_to_point(self):
        facts = facts_with(
            [track("CLK", 1, 0, 0, 10, 0), track("CLK", 1, 5, 0, 5, 4)],
            pads=[
                pad("P1", "1", "CLK", 0, 0),
                pad("P2", "1", "CLK", 10, 0),
                pad("P3", "1", "CLK", 5, 4),
            ],
        )
        hits, _, _ = run(
            facts,
            params(high_speed={"nets": {"CLK": {"topology": "point_to_point", "max_stub_mm": 1.0}}}),
            "R-022",
        )
        claims = [h["claim"] for h in hits]
        self.assertEqual(len(hits), 2)
        self.assertTrue(any("3 个焊盘终端" in c and "1 个分支" in c for c in claims))
        self.assertTrue(any("焊盘 P3.1" in c and "4.000mm" in c for c in claims))
        self.assertTrue(all(h["channel"] == "deterministic" for h in hits))

    def test_pad_in_middle_of_path_is_terminal_not_branch(self):
        facts = facts_with(
            [track("CLK", 1, 0, 0, 10, 0)],
            pads=[
                pad("P1", "1", "CLK", 0, 0),
                pad("P2", "1", "CLK", 10, 0),
                pad("TP1", "1", "CLK", 5, 0),
            ],
        )
        hits, _, _ = run(
            facts, params(high_speed={"nets": {"CLK": {"topology": "point_to_point"}}}), "R-022"
        )
        self.assertEqual(len(hits), 1)
        self.assertIn("3 个焊盘终端", hits[0]["claim"])
        self.assertIn("TP1.1", hits[0]["claim"])
        self.assertNotIn("分支", hits[0]["claim"])

    def test_layer_transition_via_path(self):
        facts = facts_with(
            [
                track("CLK", 1, 0, 0, 5, 0),
                track("CLK", 2, 5, 0, 10, 0),
            ],
            vias=[via("CLK", 5, 0)],
            pads=[
                pad("P1", "1", "CLK", 0, 0, layers=(1,)),
                pad("P2", "1", "CLK", 10, 0, layers=(1, 2)),
            ],
        )
        hits, _, _ = run(
            facts,
            params(high_speed={"nets": {"CLK": {"topology": "point_to_point", "max_stub_mm": 0.1}}}),
            "R-022",
        )
        self.assertEqual(hits, [])

    def test_cycle_is_unknown(self):
        facts = facts_with(
            [
                track("CLK", 1, 0, 0, 5, 0),
                track("CLK", 1, 5, 0, 5, 5),
                track("CLK", 1, 5, 5, 0, 5),
                track("CLK", 1, 0, 5, 0, 0),
            ],
            pads=[
                pad("P1", "1", "CLK", 0, 0),
                pad("P2", "1", "CLK", 5, 5),
            ],
        )
        hits, status, loose = run(
            facts, params(high_speed={"nets": {"CLK": {"max_stub_mm": 0.5}}}), "R-022"
        )
        self.assertEqual(hits, [])
        self.assertEqual(status, "abstained")
        self.assertTrue(any("环路" in u["missing"] for u in loose if u.get("about") == "R-022"))

    def test_disconnected_net_is_unknown(self):
        facts = facts_with(
            [track("CLK", 1, 0, 0, 4, 0), track("CLK", 1, 6, 0, 10, 0)],
            pads=[pad("P1", "1", "CLK", 0, 0), pad("P2", "1", "CLK", 10, 0)],
        )
        hits, status, loose = run(
            facts, params(high_speed={"nets": {"CLK": {"max_stub_mm": 0.5}}}), "R-022"
        )
        self.assertEqual(hits, [])
        self.assertEqual(status, "abstained")
        self.assertTrue(any("2 个连通部分" in u["missing"] for u in loose if u.get("about") == "R-022"))

    def test_single_terminal_and_missing_tracks_are_unknown(self):
        facts = facts_with([track("CLK", 1, 0, 0, 5, 0)], pads=[pad("P1", "1", "CLK", 0, 0)])
        hits, status, loose = run(
            facts, params(high_speed={"nets": {"CLK": {"max_stub_mm": 0.5}}}), "R-022"
        )
        self.assertEqual(hits, [])
        self.assertEqual(status, "abstained")
        self.assertTrue(any("焊盘终端少于 2" in u["missing"] for u in loose if u.get("about") == "R-022"))

        empty = facts_with([track("OTHER", 1, 0, 0, 5, 0)], pads=[pad("P1", "1", "OTHER", 0, 0)])
        hits, status, loose = run(
            empty, params(high_speed={"nets": {"CLK": {"max_stub_mm": 0.5}}}), "R-022"
        )
        self.assertEqual(hits, [])
        self.assertEqual(status, "abstained")
        self.assertTrue(any("没有走线" in u["missing"] for u in loose if u.get("about") == "R-022"))

    def test_incomplete_geometry_downgrades(self):
        facts = facts_with(
            [track("CLK", 1, 0, 0, 10, 0), track("CLK", 1, 5, 0, 5, 3)],
            pads=[pad("P1", "1", "CLK", 0, 0), pad("P2", "1", "CLK", 10, 0)],
            complete=False,
        )
        hits, _, _ = run(facts, params(high_speed={"nets": {"CLK": {"max_stub_mm": 1.0}}}), "R-022")
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["channel"], "inferred")
        self.assertTrue(hits[0]["claim"].startswith("待验证（几何不完备"))

    def test_diff_pair_member_stub(self):
        facts = facts_with(
            [
                track("DP", 1, 0, 0, 10, 0),
                track("DP", 1, 5, 0, 5, 2),
                track("DM", 1, 0, 1, 10, 1),
            ],
            pads=[
                pad("P1", "1", "DP", 0, 0),
                pad("P2", "1", "DP", 10, 0),
                pad("N1", "1", "DM", 0, 1),
                pad("N2", "1", "DM", 10, 1),
            ],
        )
        hits, _, _ = run(
            facts,
            params(diff_pairs=[{"name": "USB", "p": "DP", "n": "DM", "max_stub_mm": 0.5}]),
            "R-022",
        )
        self.assertEqual(len(hits), 1)
        self.assertIn("差分对 USB 的 P 网 DP", hits[0]["claim"])
        self.assertIn("2.000mm", hits[0]["claim"])


class LengthGroupTests(unittest.TestCase):
    def _facts(self, a=10.0, b=8.0, c=9.0, complete=True, unparsed=()):
        tracks = [
            track("A", 1, 0, 0, a, 0),
            track("B", 1, 0, 5, b, 5),
            track("C", 1, 0, 10, c, 10),
        ]
        pads = [
            pad("PA1", "1", "A", 0, 0), pad("PA2", "1", "A", a, 0),
            pad("PB1", "1", "B", 0, 5), pad("PB2", "1", "B", b, 5),
            pad("PC1", "1", "C", 0, 10), pad("PC2", "1", "C", c, 10),
        ]
        return facts_with(tracks, pads=pads, complete=complete, unparsed=unparsed)

    def test_group_violation_deterministic(self):
        hits, status, _ = run(
            self._facts(),
            params(length_groups=[{"name": "BUS", "nets": ["A", "B", "C"], "max_delta_mm": 1.0}]),
            "R-023",
        )
        self.assertEqual(len(hits), 1)
        hit = hits[0]
        self.assertEqual(hit["severity"], "P1")
        self.assertEqual(hit["channel"], "deterministic")
        self.assertIn("2.000mm", hit["claim"])
        self.assertIn("max_delta_mm=1mm", hit["claim"])
        self.assertIn("最长 A 10.000mm", hit["claim"])
        self.assertIn("最短 B 8.000mm", hit["claim"])
        self.assertIn("共 3 个网络", hit["claim"])
        self.assertEqual(status, "evaluated_with_unknowns")

    def test_group_within_limit_passes(self):
        hits, _, _ = run(
            self._facts(),
            params(length_groups=[{"name": "BUS", "nets": ["A", "B", "C"], "max_delta_mm": 2.0}]),
            "R-023",
        )
        self.assertEqual(hits, [])

    def test_missing_net_is_unknown(self):
        hits, status, loose = run(
            self._facts(),
            params(length_groups=[{"name": "BUS", "nets": ["A", "GHOST"], "max_delta_mm": 0.5}]),
            "R-023",
        )
        self.assertEqual(hits, [])
        self.assertEqual(status, "abstained")
        self.assertTrue(any("GHOST" in u["missing"] and "等长组 BUS" in u["missing"] for u in loose))

    def test_incomplete_geometry_downgrades(self):
        hits, _, _ = run(
            self._facts(complete=False),
            params(length_groups=[{"name": "BUS", "nets": ["A", "B"], "max_delta_mm": 1.0}]),
            "R-023",
        )
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["channel"], "inferred")
        self.assertTrue(hits[0]["claim"].startswith("待验证（几何不完备"))

    def test_multiple_groups_mixed_outcome(self):
        hits, _, loose = run(
            self._facts(),
            params(length_groups=[
                {"name": "G1", "nets": ["A", "B"], "max_delta_mm": 1.0},
                {"name": "G2", "nets": ["A", "C"], "max_delta_mm": 5.0},
                {"name": "G3", "nets": ["NOPE1", "NOPE2"], "max_delta_mm": 1.0},
            ]),
            "R-023",
        )
        self.assertEqual(len(hits), 1)
        self.assertIn("G1", hits[0]["claim"])
        self.assertTrue(any("G3" in u["missing"] for u in loose))

    def test_length_equality_boundary(self):
        facts = facts_with(
            [track("A", 1, 0, 0, 10, 0), track("B", 1, 0, 2, 9, 2)],
            pads=[pad("PA1", "1", "A", 0, 0), pad("PA2", "1", "A", 10, 0),
                  pad("PB1", "1", "B", 0, 2), pad("PB2", "1", "B", 9, 2)],
        )
        hits, _, _ = run(
            facts, params(length_groups=[{"name": "EQ", "nets": ["A", "B"], "max_delta_mm": 1.0}]), "R-023"
        )
        self.assertEqual(hits, [])


class TopologyCliTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.facts = build_facts(FIXTURE)

    def test_fixture_routing_example(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = subprocess.run(
                [sys.executable, str(CLI), "review", str(FIXTURE),
                 "--params", str(ROOT / "examples" / "routing.example.json"), "--out", tmp],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            report = json.loads((Path(tmp) / "report.json").read_text(encoding="utf-8"))
            runs = {r["rule"]: r for r in report["rule_runs"]}
            self.assertEqual(report["summary"]["coverage"]["rules_total"], 24)
            self.assertEqual(runs["R-019"]["status"], "not_configured")
            self.assertEqual(runs["R-022"]["status"], "evaluated_with_unknowns")
            self.assertEqual(runs["R-022"]["findings"], 0)
            self.assertEqual(runs["R-023"]["status"], "evaluated_with_unknowns")
            self.assertEqual(runs["R-023"]["findings"], 1)
            r023 = [f for f in report["findings"] if f["rule"] == "R-023"][0]
            self.assertEqual(r023["channel"], "deterministic")
            self.assertIn("等长组 SPI", r023["claim"])
            self.assertIn("0.852mm", r023["claim"])
            self.assertIn("max_delta_mm=0.2", r023["claim"])
            self.assertIn("CS#", r023["claim"])
            self.assertIn("MISO", r023["claim"])
            self.assertFalse(any(f["rule"] == "R-022" for f in report["findings"]))

    def test_point_to_point_on_xtal_net_flags_three_pads(self):
        params_obj = {
            "routing": {
                "high_speed": {"nets": {"XTALI": {"topology": "point_to_point", "max_stub_mm": 0.5}}}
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
            r022 = [f for f in report["findings"] if f["rule"] == "R-022"]
            self.assertEqual(len(r022), 1)
            self.assertEqual(r022[0]["channel"], "deterministic")
            self.assertIn("3 个焊盘终端", r022[0]["claim"])
            self.assertIn("C20.1", r022[0]["claim"])
            self.assertIn("Y1.OSC1", r022[0]["claim"])

    def test_invalid_topology_params_rejected_by_cli(self):
        params_obj = {"routing": {"length_groups": [{"nets": ["SCLK", "MOSI"], "max_delta_mm": 0}]}}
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
            self.assertIn("length_groups", payload["error"])

    def test_intent_candidates_include_length_groups(self):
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
        routing = build_intent_plan(self.facts, confirmed)["candidates"]["routing"]
        groups = routing["length_group_candidates"]
        flat = [frozenset(group["nets"]) for group in groups]
        self.assertIn(frozenset({"SCLK", "CS#", "MOSI", "MISO"}), flat)
        self.assertIn(frozenset({"HOST_SCLK", "HOST_CS#", "HOST_MOSI", "HOST_MISO"}), flat)
        for group in groups:
            self.assertTrue(group["why"])


if __name__ == "__main__":
    unittest.main()
