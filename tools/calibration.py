#!/usr/bin/env python3
"""CAL-A / CAL-B independent geometry & copper connectivity calibration.

Usage:
    python tools/calibration.py [--out out/calibration]

Runs on fresh copies of the public fixture only (never the original):
- CAL-A: read editor line/via coordinates as independent truth, compare with
  offline geometry, hand-computed decap distance, and keepout corner near-miss
  (where square expansion would false-positive but true rounded distance does not).
- CAL-B: delete the long HOST_MISO line in a headless editor, save, read back,
  verify R-018 flags the open net and DRC violation count increases; then restore
  the line, read back, verify R-018 clears and DRC returns to baseline.

Requires local lceda-pro 4.1.128 (headless). Writes truth.csv and results.json.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from bdrc.cli_drc import _parse_json_output, find_cli, run_drc  # noqa: E402
from bdrc.eprj3 import build_facts  # noqa: E402
from bdrc.io_guard import ensure_output_safe  # noqa: E402
from bdrc.rules import rule_copper_open, rule_keepout_clearance  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "AD5941-EIS"
MIL_TO_MM = 0.0254
TARGET_NET = "HOST_MISO"
TARGET_LAYER = 1
HAND_DECAP_MM = 1.651
EXPECTED_GND_PADS = 33
EXPECTED_GND_GROUPS = 1
EXPECTED_GND_UNKNOWN = 0
EXPECTED_PARSED_FILLS = 54


def _violation_signatures(drc):
    """Full DRC violation multiset (not just total count) for diffing."""
    sigs = []
    for item in drc.get("pcb") or []:
        res = item.get("result") or {}
        for v in res.get("violations") or []:
            sigs.append((
                str(v.get("errorType") or ""),
                str(v.get("ruleName") or ""),
                str(v.get("obj1Type") or ""),
                str(v.get("obj1") or ""),
                str(v.get("obj2Type") or ""),
                str(v.get("obj2") or ""),
            ))
    return sorted(sigs)

_READ_JS = r"""
const sleep=(ms)=>new Promise(r=>setTimeout(r,ms));
const out={lines:[],vias:[]};
for(let i=0;i<80;i++){ if(await eda.dmt_Project.waitForReady().catch(()=>false)) break; await sleep(250);}
const pcbs=await eda.dmt_Pcb.getAllPcbsInfo();
if(!pcbs.length) throw new Error("no PCB");
const tab=await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
if(!tab || !(await eda.dmt_EditorControl.waitForDocumentReady(tab))) throw new Error("PCB not ready");
await sleep(600);
const lines=await eda.pcb_PrimitiveLine.getAll();
out.lines=lines.map(l=>({id:l.primitiveId,net:l.net,layer:l.layer,width:l.lineWidth,
  x1:l.startX,y1:l.startY,x2:l.endX,y2:l.endY}));
const vias=await eda.pcb_PrimitiveVia.getAll();
out.vias=vias.map(v=>({id:v.primitiveId,net:v.net,x:v.x,y:v.y,hole:v.holeDiameter,diameter:v.diameter,viaType:v.viaType}));
return out;
"""

_DELETE_JS = r"""
const sleep=(ms)=>new Promise(r=>setTimeout(r,ms));
const ops=__OPS__;
const out={deleted:false,remainingBefore:0,remainingAfter:0};
for(let i=0;i<80;i++){ if(await eda.dmt_Project.waitForReady().catch(()=>false)) break; await sleep(250);}
const pcbs=await eda.dmt_Pcb.getAllPcbsInfo();
const tab=await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tab);
await sleep(600);
const before=(await eda.pcb_PrimitiveLine.getAll()).filter(l=>l.net===ops.net && l.layer===ops.layer);
out.remainingBefore=before.length;
out.deleted=await eda.pcb_PrimitiveLine.delete(ops.ids);
await sleep(500);
out.remainingAfter=(await eda.pcb_PrimitiveLine.getAll()).filter(l=>l.net===ops.net && l.layer===ops.layer).length;
out.saved=await eda.pcb_Document.save();
await sleep(800);
return out;
"""

_RESTORE_JS = r"""
const sleep=(ms)=>new Promise(r=>setTimeout(r,ms));
const ops=__OPS__;
const out={created:null,remainingAfter:0};
for(let i=0;i<80;i++){ if(await eda.dmt_Project.waitForReady().catch(()=>false)) break; await sleep(250);}
const pcbs=await eda.dmt_Pcb.getAllPcbsInfo();
const tab=await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tab);
await sleep(600);
out.created=await eda.pcb_PrimitiveLine.create(ops.net,ops.layer,ops.x1,ops.y1,ops.x2,ops.y2,ops.width,false);
await sleep(600);
out.remainingAfter=(await eda.pcb_PrimitiveLine.getAll()).filter(l=>l.net===ops.net && l.layer===ops.layer).length;
out.saved=await eda.pcb_Document.save();
await sleep(800);
return out;
"""


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def project_hashes(project: Path) -> dict:
    return {
        p.relative_to(project).as_posix(): sha(p)
        for p in sorted(project.rglob("*")) if p.is_file()
    }


def invoke(project: Path, js_text: str) -> dict:
    exe = find_cli()
    if not exe:
        raise RuntimeError("lceda-pro not found")
    index = next(project.glob("*.eprj3"))
    js_path = Path(tempfile.mkdtemp(prefix="bdrc_cal_js_")) / "cal.js"
    js_path.write_text(js_text, encoding="utf-8")
    opened = subprocess.run(
        [exe, "open", "--path", str(index.resolve()), "--headless", "true"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
    )
    payload = _parse_json_output(opened.stdout)
    sid = (payload.get("value") or {}).get("sessionId")
    if not sid:
        raise RuntimeError(f"lceda-pro open failed: {payload.get('error') or opened.stderr[:200]}")
    try:
        res = subprocess.run(
            [exe, "invoke", "--session", sid, "--code-file", str(js_path), "--timeout", "120000"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
        )
    finally:
        subprocess.run([exe, "session", "close", "--session", sid, "--destroy"], capture_output=True, timeout=30)
    result = _parse_json_output(res.stdout)
    if not result.get("ok"):
        raise RuntimeError(f"lceda-pro invoke failed: {result.get('error') or res.stderr[:200]}")
    return result.get("value") or {}


def copy_fixture(dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    fixture_files = {
        p.relative_to(FIXTURE).as_posix() for p in FIXTURE.rglob("*") if p.is_file()
    }
    if dest.exists():
        # remove stale files from earlier calibration runs (only inside out/calibration)
        for path in sorted(dest.rglob("*")):
            if path.is_file() and path.relative_to(dest).as_posix() not in fixture_files:
                path.unlink()
    # copy over without deleting the directory (filesystem-safe in sandboxes)
    shutil.copytree(FIXTURE, dest, dirs_exist_ok=True)
    return dest


def run_cal_a(out_dir: Path) -> dict:
    project = copy_fixture(out_dir / "CAL-A")
    before = project_hashes(project)
    editor = invoke(project, _READ_JS)
    lines = editor.get("lines") or []
    vias = editor.get("vias") or []
    facts = build_facts(project)
    geo = facts["geometry"]
    target_lines = [
        l for l in lines
        if l.get("net") == TARGET_NET and l.get("layer") == TARGET_LAYER
        and math.hypot(l["x2"] - l["x1"], l["y2"] - l["y1"]) > 100
    ]
    truth_rows = []
    for line in lines:
        truth_rows.append({
            "kind": "line", "id": line["id"], "net": line["net"], "layer": line["layer"],
            "x1_mm": round(line["x1"] * MIL_TO_MM, 4), "y1_mm": round(line["y1"] * MIL_TO_MM, 4),
            "x2_mm": round(line["x2"] * MIL_TO_MM, 4), "y2_mm": round(line["y2"] * MIL_TO_MM, 4),
            "width_mm": round(line["width"] * MIL_TO_MM, 4),
        })
    for via in vias:
        truth_rows.append({
            "kind": "via", "id": via["id"], "net": via["net"], "layer": "",
            "x1_mm": round(via["x"] * MIL_TO_MM, 4), "y1_mm": round(via["y"] * MIL_TO_MM, 4),
            "x2_mm": "", "y2_mm": "", "width_mm": round(via["diameter"] * MIL_TO_MM, 4),
        })
    truth_path_a = out_dir / "CAL-A_truth.csv"
    with truth_path_a.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=["kind", "id", "net", "layer", "x1_mm", "y1_mm", "x2_mm", "y2_mm", "width_mm"])
        writer.writeheader()
        writer.writerows(truth_rows)

    checks = []
    if not target_lines:
        return {"ok": False, "error": "target line not found in editor"}
    tline = target_lines[0]
    tx1, ty1 = tline["x1"] * MIL_TO_MM, tline["y1"] * MIL_TO_MM
    tx2, ty2 = tline["x2"] * MIL_TO_MM, tline["y2"] * MIL_TO_MM
    tw = tline["width"] * MIL_TO_MM
    match = None
    for track in geo["tracks"]:
        if track.get("net") != TARGET_NET or track.get("layer") != TARGET_LAYER:
            continue
        if all(abs(track[k] - v) <= 0.003 for k, v in (("x1_mm", tx1), ("y1_mm", ty1), ("x2_mm", tx2), ("y2_mm", ty2))):
            match = track
            break
    checks.append({
        "id": "CAL-A-01", "check": "editor_line_coords_match_offline_geometry",
        "pass": match is not None, "editor_mm": [round(tx1, 4), round(ty1, 4), round(tx2, 4), round(ty2, 4)],
        "offline": match,
    })
    checks.append({
        "id": "CAL-A-02", "check": "via_count_editor_equals_offline",
        "pass": len(vias) == len(geo["vias"]), "editor_vias": len(vias), "offline_vias": len(geo["vias"]),
    })
    p1, p2 = geo["pads"]["C1"]["2"], geo["pads"]["U2"]["6"]
    dist = math.hypot(p1["x_mm"] - p2["x_mm"], p1["y_mm"] - p2["y_mm"])
    checks.append({
        "id": "CAL-A-03", "check": "decap_hand_distance", "pass": abs(dist - HAND_DECAP_MM) <= 0.003,
        "hand_mm": HAND_DECAP_MM, "offline_mm": round(dist, 4),
    })
    # conflict case: line passes through keepout [7,-11.6,8,-11.0]
    conflict_bbox = [7.0, -11.6, 8.0, -11.0]
    other_nets = sorted({t.get("net") for t in geo["tracks"] if t.get("net") and t.get("net") != TARGET_NET})
    hits_conflict, _ = rule_keepout_clearance(facts, {"geometry": {"keepouts": [
        {"name": "cal-conflict", "bbox_mm": conflict_bbox, "forbid": ["tracks"], "layers": [1],
         "exempt_nets": other_nets}
    ]}})
    conflict_hits = [h for h in hits_conflict if f"{tx1}"[:4] in h["claim"] or "走线" in h["claim"]]
    checks.append({
        "id": "CAL-A-04", "check": "keepout_overlapping_track_conflicts", "pass": len(conflict_hits) >= 1,
        "bbox_mm": conflict_bbox, "hits": len(conflict_hits),
    })
    # rounded-corner near miss: endpoint is 0.1mm right and 0.1mm above the keepout corner (corner at (tx2+0.1, ty2+0.1))
    # true distance = sqrt(0.1^2+0.1^2)=0.1414mm > half width 0.127mm -> no conflict;
    # an axis-aligned square expansion by half width WOULD include the endpoint (false positive).
    corner_bbox = [tx2 + 0.1, ty2 + 0.1, tx2 + 1.0, ty2 + 1.0]
    hits_near, unk_near = rule_keepout_clearance(facts, {"geometry": {"keepouts": [
        {"name": "cal-near-miss", "bbox_mm": corner_bbox, "forbid": ["tracks"], "layers": [1],
         "exempt_nets": other_nets}
    ]}})
    true_dist = math.hypot(0.1, 0.1)
    checks.append({
        "id": "CAL-A-05", "check": "rounded_corner_near_miss_no_false_positive",
        "pass": len(hits_near) == 0 and not unk_near,
        "hand_distance_mm": round(true_dist, 4), "half_width_mm": round(tw / 2.0, 4),
        "bbox_mm": [round(v, 4) for v in corner_bbox], "hits": len(hits_near), "unknowns": len(unk_near),
    })
    after = project_hashes(project)
    checks.append({"id": "CAL-A-06", "check": "project_unchanged_by_cal_a", "pass": before == after})

    with truth_path_a.open("a", encoding="utf-8", newline="") as fh:
        csv.writer(fh).writerow(["check", "value", "note"])
        csv.writer(fh).writerow(["hand_decap_mm", HAND_DECAP_MM, "C1.2 -> U2.6 center distance"])
        csv.writer(fh).writerow(["near_miss_distance_mm", round(true_dist, 4), "corner to line endpoint; half width 0.127mm"])
    return {"ok": all(c["pass"] for c in checks), "checks": checks, "truth_csv": str(truth_path_a.as_posix())}


def run_cal_b(out_dir: Path) -> dict:
    project = copy_fixture(out_dir / "CAL-B")
    original_before = project_hashes(project)
    editor = invoke(project, _READ_JS)
    target = [
        l for l in editor.get("lines") or []
        if l.get("net") == TARGET_NET and l.get("layer") == TARGET_LAYER
        and math.hypot(l["x2"] - l["x1"], l["y2"] - l["y1"]) > 100
    ]
    if not target:
        return {"ok": False, "error": "target line not found"}
    line = target[0]
    baseline = run_drc(project, all_violations=True)
    baseline_total = baseline["summary"]["pcb_violations"]
    baseline_complete = baseline["summary"]["complete"]
    baseline_sigs = _violation_signatures(baseline)
    ops = {"net": TARGET_NET, "layer": TARGET_LAYER, "ids": [line["id"]]}
    deleted = invoke(project, _DELETE_JS.replace("__OPS__", json.dumps(ops)))
    readback = invoke(project, _READ_JS)
    remaining_ids = [
        l["id"] for l in readback.get("lines") or []
        if l.get("net") == TARGET_NET and l.get("layer") == TARGET_LAYER
    ]
    facts_open = build_facts(project)
    hits_open, _ = rule_copper_open(facts_open)
    target_claim = next((h["claim"] for h in hits_open if TARGET_NET in h["claim"]), None)
    drc_open = run_drc(project, all_violations=True)
    open_total = drc_open["summary"]["pcb_violations"]
    open_sigs = _violation_signatures(drc_open)
    new_signatures = [sig for sig in open_sigs if sig not in baseline_sigs]
    checks = [
        {"id": "CAL-B-01", "check": "editor_deleted_line_saved", "pass": deleted.get("deleted") is True and deleted.get("saved") is True,
         "remaining_after": deleted.get("remainingAfter")},
        {"id": "CAL-B-02", "check": "readback_confirms_line_absent", "pass": line["id"] not in remaining_ids,
         "remaining_ids": remaining_ids},
        {"id": "CAL-B-03", "check": "rule_r018_flags_open_net", "pass": target_claim is not None and "2 个连通组" in (target_claim or ""),
         "claim": target_claim},
        {"id": "CAL-B-04", "check": "drc_violations_increase_after_delete", "pass": open_total > baseline_total,
         "baseline_total": baseline_total, "open_total": open_total, "delta": open_total - baseline_total},
        {"id": "CAL-B-04b", "check": "drc_new_violation_signatures_after_delete",
         "pass": len(new_signatures) > 0, "new_signature_count": len(new_signatures)},
    ]
    restore_ops = {
        "net": TARGET_NET, "layer": TARGET_LAYER,
        "x1": line["x1"], "y1": line["y1"], "x2": line["x2"], "y2": line["y2"], "width": line["width"],
    }
    restored = invoke(project, _RESTORE_JS.replace("__OPS__", json.dumps(restore_ops)))
    readback2 = invoke(project, _READ_JS)
    remaining_ids2 = [
        l["id"] for l in readback2.get("lines") or []
        if l.get("net") == TARGET_NET and l.get("layer") == TARGET_LAYER
    ]
    facts_restored = build_facts(project)
    hits_restored, unknowns_restored = rule_copper_open(facts_restored)
    still_open = any(TARGET_NET in h["claim"] for h in hits_restored)
    still_unknown = any(TARGET_NET in str(u.get("missing", "")) for u in unknowns_restored)
    drc_restored = run_drc(project, all_violations=True)
    restored_total = drc_restored["summary"]["pcb_violations"]
    restored_sigs = _violation_signatures(drc_restored)
    checks += [
        {"id": "CAL-B-05", "check": "editor_restored_line_saved", "pass": restored.get("saved") is True and restored.get("remainingAfter") == 2,
         "remaining_after": restored.get("remainingAfter"), "created": restored.get("created")},
        {"id": "CAL-B-06", "check": "readback_confirms_two_lines", "pass": len(remaining_ids2) == 2,
         "remaining_ids": remaining_ids2},
        {"id": "CAL-B-07", "check": "rule_r018_clears_after_restore", "pass": not still_open and not still_unknown},
        {"id": "CAL-B-08", "check": "drc_violation_signatures_return_to_baseline",
         "pass": restored_total == baseline_total and restored_sigs == baseline_sigs,
         "restored_total": restored_total, "baseline_total": baseline_total,
         "signatures_match": restored_sigs == baseline_sigs},
        {"id": "CAL-B-09", "check": "drc_complete_even_when_violations_exist", "pass": baseline_complete is True and open_total is not None},
    ]
    truth_path_b = out_dir / "CAL-B_truth.csv"
    with truth_path_b.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["item", "value"])
        writer.writerow(["target_net", TARGET_NET])
        writer.writerow(["target_line_id", line["id"]])
        writer.writerow(["editor_line_mil", json.dumps([line["x1"], line["y1"], line["x2"], line["y2"], line["width"]])])
        writer.writerow(["editor_line_mm", json.dumps([round(line["x1"] * MIL_TO_MM, 4), round(line["y1"] * MIL_TO_MM, 4),
                                                       round(line["x2"] * MIL_TO_MM, 4), round(line["y2"] * MIL_TO_MM, 4),
                                                       round(line["width"] * MIL_TO_MM, 4)])])
        writer.writerow(["drc_baseline_total", baseline_total])
        writer.writerow(["drc_open_total", open_total])
        writer.writerow(["drc_restored_total", restored_total])
        writer.writerow(["r018_open_claim", target_claim or ""])
        writer.writerow(["restored_line_id", (restored.get("created") or {}).get("primitiveId", "")])
    return {
        "ok": all(c["pass"] for c in checks) and original_before == project_hashes(FIXTURE),
        "checks": checks,
        "truth_csv": str(truth_path_b.as_posix()),
        "project_original_unchanged": original_before == project_hashes(FIXTURE),
    }


_DELETE_VIA_JS = r"""
const sleep=(ms)=>new Promise(r=>setTimeout(r,ms));
const ops=__OPS__;
const out={deleted:false,remainingBefore:0,remainingAfter:0};
for(let i=0;i<80;i++){ if(await eda.dmt_Project.waitForReady().catch(()=>false)) break; await sleep(250);}
const pcbs=await eda.dmt_Pcb.getAllPcbsInfo();
const tab=await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tab);
await sleep(600);
const before=(await eda.pcb_PrimitiveVia.getAll()).filter(v=>v.net===ops.net);
out.remainingBefore=before.length;
out.deleted=await eda.pcb_PrimitiveVia.delete(ops.ids);
await sleep(500);
out.remainingAfter=(await eda.pcb_PrimitiveVia.getAll()).filter(v=>v.net===ops.net).length;
out.saved=await eda.pcb_Document.save();
await sleep(800);
return out;
"""


def run_cal_c(out_dir: Path) -> dict:
    """Delete the bridge via on RESET# and compare R-018 plus DRC delta."""
    project = copy_fixture(out_dir / "CAL-C")
    editor = invoke(project, _READ_JS)
    vias = [
        v for v in editor.get("vias") or []
        if v.get("net") == "RESET#" and abs(v["x"] * MIL_TO_MM - 17.145) <= 0.1 and abs(v["y"] * MIL_TO_MM + 12.8579) <= 0.1
    ]
    if not vias:
        return {"ok": False, "error": "RESET# bridge via not found in editor"}
    via = vias[0]
    baseline = run_drc(project, all_violations=True)
    baseline_total = baseline["summary"]["pcb_violations"]
    baseline_sigs = _violation_signatures(baseline)
    ops = {"net": "RESET#", "ids": [via["id"]]}
    deleted = invoke(project, _DELETE_VIA_JS.replace("__OPS__", json.dumps(ops)))
    readback = invoke(project, _READ_JS)
    remaining_ids = [v["id"] for v in readback.get("vias") or [] if v.get("net") == "RESET#"]
    facts_open = build_facts(project)
    hits_open, _ = rule_copper_open(facts_open)
    target_claim = next((h["claim"] for h in hits_open if "RESET#" in h["claim"]), None)
    drc_open = run_drc(project, all_violations=True)
    open_total = drc_open["summary"]["pcb_violations"]
    new_signatures = [sig for sig in _violation_signatures(drc_open) if sig not in baseline_sigs]
    checks = [
        {"id": "CAL-C-01", "check": "editor_deleted_via_saved", "pass": deleted.get("deleted") is True and deleted.get("saved") is True,
         "remaining_after": deleted.get("remainingAfter")},
        {"id": "CAL-C-02", "check": "readback_confirms_via_absent", "pass": via["id"] not in remaining_ids,
         "via_id": via["id"], "remaining_ids": remaining_ids},
        {"id": "CAL-C-03", "check": "rule_r018_flags_open_after_via_delete",
         "pass": target_claim is not None and "2 个连通组" in (target_claim or ""), "claim": target_claim},
        {"id": "CAL-C-04", "check": "drc_violations_increase_after_via_delete", "pass": open_total > baseline_total,
         "baseline_total": baseline_total, "open_total": open_total, "delta": open_total - baseline_total},
        {"id": "CAL-C-04b", "check": "drc_new_violation_signatures_after_via_delete",
         "pass": len(new_signatures) > 0, "new_signature_count": len(new_signatures)},
        {"id": "CAL-C-05", "check": "r018_remains_inferred_with_via_present",
         "pass": target_claim is not None and "待验证" in (target_claim or "")},
    ]
    truth_path = out_dir / "CAL-C_truth.csv"
    with truth_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["item", "value"])
        writer.writerow(["target_net", "RESET#"])
        writer.writerow(["deleted_via_id", via["id"]])
        writer.writerow(["via_coords_mm", f"{via['x'] * MIL_TO_MM:.4f},{via['y'] * MIL_TO_MM:.4f}"])
        writer.writerow(["drc_baseline_total", baseline_total])
        writer.writerow(["drc_open_total", open_total])
        writer.writerow(["r018_claim", target_claim or ""])
    return {"ok": all(c["pass"] for c in checks), "checks": checks, "truth_csv": truth_path.as_posix()}


_REBUILD_POUR_JS = r"""
const sleep=(ms)=>new Promise(r=>setTimeout(r,ms));
const out={rebuilt:false,saved:false};
for(let i=0;i<80;i++){ if(await eda.dmt_Project.waitForReady().catch(()=>false)) break; await sleep(250);}
const pcbs=await eda.dmt_Pcb.getAllPcbsInfo();
const tab=await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tab);
await sleep(600);
await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
await sleep(2500);
out.rebuilt=true;
out.saved=await eda.pcb_Document.save();
await sleep(800);
return out;
"""


def run_cal_d(out_dir: Path) -> dict:
    """Rebuild copper pours in editor and verify exact expected GND/layout facts."""
    from bdrc.copper import get_copper_graph
    fixture_before = project_hashes(FIXTURE)
    project = copy_fixture(out_dir / "CAL-D")
    before_facts = build_facts(project)
    before_summary = get_copper_graph(before_facts).net_summary("GND")
    before_pours = before_facts.get("geometry", {}).get("pours") or []
    before_fills = sum(len(p.get("fills") or []) for p in before_pours if p.get("fills"))
    result = invoke(project, _REBUILD_POUR_JS)
    after_facts = build_facts(project)
    after_summary = get_copper_graph(after_facts).net_summary("GND")
    pours = after_facts.get("geometry", {}).get("pours") or []
    parsed_fills = sum(len(p.get("fills") or []) for p in pours if p.get("fills"))
    checks = [
        {"id": "CAL-D-01", "check": "editor_rebuilt_pours_and_saved",
         "pass": result.get("rebuilt") is True and result.get("saved") is True},
        {"id": "CAL-D-02", "check": "gnd_exact_pad_count_preserved",
         "pass": before_summary["pad_count"] == EXPECTED_GND_PADS == after_summary["pad_count"],
         "expected": EXPECTED_GND_PADS, "before": before_summary["pad_count"], "after": after_summary["pad_count"]},
        {"id": "CAL-D-03", "check": "gnd_exact_connected_groups_preserved",
         "pass": before_summary["connected_groups"] == EXPECTED_GND_GROUPS == after_summary["connected_groups"],
         "expected": EXPECTED_GND_GROUPS, "before": before_summary["connected_groups"],
         "after": after_summary["connected_groups"]},
        {"id": "CAL-D-03b", "check": "gnd_related_unknowns_zero",
         "pass": len(before_summary["unknown"]) == EXPECTED_GND_UNKNOWN == len(after_summary["unknown"]),
         "expected": EXPECTED_GND_UNKNOWN, "before": before_summary["unknown"], "after": after_summary["unknown"]},
        {"id": "CAL-D-04", "check": "poured_fills_exact_after_rebuild",
         "pass": before_fills == EXPECTED_PARSED_FILLS == parsed_fills,
         "expected": EXPECTED_PARSED_FILLS, "before": before_fills, "after": parsed_fills,
         "pour_records": len(pours)},
    ]
    after_original = project_hashes(FIXTURE)
    checks.append({
        "id": "CAL-D-05", "check": "original_fixture_unchanged",
        "pass": fixture_before == after_original,
    })
    truth_path = out_dir / "CAL-D_truth.csv"
    with truth_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["item", "expected", "before", "after"])
        writer.writerow(["gnd_pad_count", EXPECTED_GND_PADS, before_summary["pad_count"], after_summary["pad_count"]])
        writer.writerow(["gnd_connected_groups", EXPECTED_GND_GROUPS, before_summary["connected_groups"], after_summary["connected_groups"]])
        writer.writerow(["gnd_unknown", EXPECTED_GND_UNKNOWN, len(before_summary["unknown"]), len(after_summary["unknown"])])
        writer.writerow(["poured_fills_parsed", EXPECTED_PARSED_FILLS, before_fills, parsed_fills])
    return {
        "ok": all(c["pass"] for c in checks), "checks": checks,
        "truth_csv": truth_path.as_posix(),
        "project_original_unchanged": fixture_before == after_original,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="out/calibration")
    args = parser.parse_args(argv)
    out_dir = Path(args.out)
    if not out_dir.is_absolute():
        out_dir = ROOT / out_dir
    try:
        ensure_output_safe(FIXTURE, out_dir, ("results.json", "CAL-A_truth.csv", "CAL-B_truth.csv",
                                              "CAL-C_truth.csv", "CAL-D_truth.csv"))
    except ValueError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 2
    fixture_before = project_hashes(FIXTURE)
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        cal_a = run_cal_a(out_dir)
        cal_b = run_cal_b(out_dir)
        cal_c = run_cal_c(out_dir)
        cal_d = run_cal_d(out_dir)
    except Exception as exc:  # noqa: BLE001 - report calibration failure as JSON
        payload = {"ok": False, "error": str(exc)}
        (out_dir / "results.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(payload, ensure_ascii=False))
        return 2
    fixture_after = project_hashes(FIXTURE)
    payload = {
        "ok": bool(
            cal_a.get("ok") and cal_b.get("ok") and cal_c.get("ok") and cal_d.get("ok")
            and fixture_before == fixture_after
        ),
        "fixture_unchanged": fixture_before == fixture_after,
        "fixture_sha256": hashlib.sha256(json.dumps(fixture_before, sort_keys=True).encode("utf-8")).hexdigest(),
        "CAL-A": cal_a, "CAL-B": cal_b, "CAL-C": cal_c, "CAL-D": cal_d,
    }
    (out_dir / "results.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({
        "ok": payload["ok"],
        "CAL-A": {"ok": cal_a.get("ok"), "checks": len(cal_a.get("checks", []))},
        "CAL-B": {"ok": cal_b.get("ok"), "checks": len(cal_b.get("checks", []))},
        "CAL-C": {"ok": cal_c.get("ok"), "checks": len(cal_c.get("checks", []))},
        "CAL-D": {"ok": cal_d.get("ok"), "checks": len(cal_d.get("checks", []))},
        "out": out_dir.as_posix(),
    }, ensure_ascii=False))
    if not payload["ok"]:
        print(json.dumps(payload, ensure_ascii=False, indent=2), file=sys.stderr)
    return 0 if payload["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
