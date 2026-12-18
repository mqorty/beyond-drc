#!/usr/bin/env python3
"""Prepare a local derived copy of the stm32f103rct6 board with copper tracks
linking the protection chain (D2/F1/SW4 on $1N5069 and F1/U8 on 5V), so the
real-datasheet TVS/fuse benchmark cases can exercise R-012/R-013 without false
copper-open noise from the un-routed source export.

Usage:
    python tools/prepare_bench_project.py [--source PATH] [--dest out/benchmark_projects/stm32_protection]
Requires local lceda-pro 4.1.128. The source project is only read.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from bdrc.cli_drc import _parse_json_output, find_cli  # noqa: E402
from bdrc.io_guard import ensure_output_safe  # noqa: E402

DEFAULT_SOURCE = Path.home() / "Documents" / "LCEDA-Pro" / "projects" / "stm32f103rct6电路板（附带stlink下载器）"

# mm coordinates from geometry facts (D2.2, F1.1, SW4.1, F1.2, U8.3) converted to mil
MM = 1 / 0.0254
TRACKS = [
    # entry SW4.1 -> TVS D2.2 -> fuse F1.1 (TVS is on the entry side)
    ("$1N5069", 1, 38.2529, -133.0117, 43.0294, -136.3406, 10),
    ("$1N5069", 1, 43.0294, -136.3406, 43.2989, -132.1431, 10),
    # fuse F1.2 -> regulator U8.3
    ("5V", 1, 47.0058, -132.1431, 50.4922, -133.3707, 10),
]

JS = r"""
const sleep=(ms)=>new Promise(r=>setTimeout(r,ms));
const tracks=__TRACKS__;
const out={added:[]};
for(let i=0;i<80;i++){ if(await eda.dmt_Project.waitForReady().catch(()=>false)) break; await sleep(250);}
const pcbs=await eda.dmt_Pcb.getAllPcbsInfo();
if(!pcbs.length) throw new Error("no PCB");
const tab=await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
if(!tab || !(await eda.dmt_EditorControl.waitForDocumentReady(tab))) throw new Error("PCB not ready");
await sleep(600);
for(const t of tracks){
  const c=await eda.pcb_PrimitiveLine.create(t.net,t.layer,t.x1,t.y1,t.x2,t.y2,t.width,false);
  out.added.push(c && c.primitiveId);
}
await sleep(500);
out.saved=await eda.pcb_Document.save();
await sleep(800);
return out;
"""


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", default=str(DEFAULT_SOURCE))
    parser.add_argument("--dest", default="out/benchmark_projects/stm32_protection")
    args = parser.parse_args(argv)
    source = Path(args.source)
    dest = Path(args.dest)
    if not dest.is_absolute():
        dest = ROOT / dest
    if not source.exists():
        print(json.dumps({"ok": False, "error": f"source not found: {source}"}, ensure_ascii=False))
        return 2
    try:
        ensure_output_safe(source, dest)
    except ValueError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 2
    shutil.copytree(source, dest, dirs_exist_ok=True)
    index = next(dest.glob("*.eprj3"))
    exe = find_cli()
    if not exe:
        print(json.dumps({"ok": False, "error": "lceda-pro not found"}, ensure_ascii=False))
        return 2
    tracks = [
        {"net": n, "layer": l, "x1": x1 * MM, "y1": y1 * MM, "x2": x2 * MM, "y2": y2 * MM, "width": w}
        for n, l, x1, y1, x2, y2, w in TRACKS
    ]
    js_path = Path(tempfile.mkdtemp(prefix="bdrc_prep_")) / "add.js"
    js_path.write_text(JS.replace("__TRACKS__", json.dumps(tracks, ensure_ascii=False)), encoding="utf-8")
    opened = subprocess.run([exe, "open", "--path", str(index.resolve()), "--headless", "true"],
                            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    payload = _parse_json_output(opened.stdout)
    sid = (payload.get("value") or {}).get("sessionId")
    if not sid:
        print(json.dumps({"ok": False, "error": payload.get("error") or "open failed"}, ensure_ascii=False))
        return 2
    try:
        res = subprocess.run([exe, "invoke", "--session", sid, "--code-file", str(js_path), "--timeout", "120000"],
                             capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
    finally:
        subprocess.run([exe, "session", "close", "--session", sid, "--destroy"], capture_output=True, timeout=30)
    result = _parse_json_output(res.stdout)
    print(json.dumps({"ok": bool(result.get("ok")), "dest": dest.as_posix(), "value": result.get("value")}, ensure_ascii=False))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
