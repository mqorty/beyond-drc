"""Create a mutated copy of an .eprj3 project through the lceda-pro source API.

Usage:
    python tools/mutate_project.py <spec.json>

Spec:
{
  "source": "C:/path/to/project",
  "dest": "out/mutations/D-xxx",
  "ops": [
    {"op": "set_value", "designator": "R2", "value": "100k"},
    {"op": "delete_component", "designator": "C8"},
    {"op": "disconnect_pin", "designator": "U1", "pin": "BOOT0"},
    {"op": "short_and_delete", "designator": "R4"}
  ],
  "sync": true
}

The source folder is only read. Every edit is done in a headless lceda-pro
session on the copied folder, then (with "sync": true) schematic changes are
pushed to the PCB via importChanges and saved. A mutation.json log is written
into the destination folder.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from bdrc.cli_drc import find_cli, _parse_json_output  # noqa: E402
from bdrc.eprj3 import load_project  # noqa: E402

_JS = r"""
const spec = __SPEC__;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const out = { results: [] };
for (let i = 0; i < 80; i++) {
  if (await eda.dmt_Project.waitForReady().catch(() => false)) break;
  await sleep(250);
}
const cur = await eda.dmt_Project.getCurrentProjectInfo();
const projectId = cur.uuid;
out.projectId = projectId;

async function locate(sheets, designator) {
  for (const s of sheets) {
    const ctx = { projectId, schematicName: s.schematic, pageName: s.page };
    const g = await eda.sch_SourcePrimitiveComponent.get({ ...ctx, designator });
    if (g && g.ok && g.value) return { ctx, comp: g.value };
  }
  return null;
}

for (const op of spec.ops) {
  const item = { op: op.op, designator: op.designator, ok: false };
  try {
    const loc = await locate(spec.sheets, op.designator);
    if (!loc) { item.error = "designator not found"; out.results.push(item); continue; }
    const { ctx, comp } = loc;
    item.primitiveId = comp.primitiveId;
    if (op.op === "delete_component") {
      item.result = await eda.sch_SourcePrimitiveComponent.remove({
        ...ctx, primitiveId: comp.primitiveId, withWires: false,
      });
    } else if (op.op === "disconnect_pin") {
      const pin = (comp.pins || []).find(
        (p) => p.pinName === op.pin || p.pinNumber === String(op.pin)
      );
      if (!pin) { item.error = "pin not found: " + op.pin; out.results.push(item); continue; }
      item.pin = pin;
      item.result = await eda.sch_SourcePrimitiveWire.removePinWires({
        ...ctx, primitiveId: comp.primitiveId, pinId: pin.pinId,
      });
    } else if (op.op === "set_value") {
      const props = Object.assign({}, comp.properties);
      for (const k of ["Symbol", "SymbolName", "Device", "DeviceName", "Devices",
        "Footprint", "FootprintName", "Footprints", "Unique ID"]) delete props[k];
      item.old = props.Value;
      props.Value = op.value;
      item.result = await eda.sch_SourcePrimitiveComponent.update({
        ...ctx, primitiveId: comp.primitiveId, properties: props,
      });
    } else if (op.op === "short_and_delete") {
      const pins = comp.pins || [];
      if (pins.length !== 2) { item.error = "expected 2 pins, got " + pins.length; out.results.push(item); continue; }
      item.pins = pins.map((p) => ({ pinId: p.pinId, x: p.x, y: p.y }));
      const sheet = spec.sheets.find((s) => s.schematic === ctx.schematicName && s.page === ctx.pageName);
      const tab = await eda.dmt_EditorControl.openDocument(sheet.uuid);
      item.tabReady = tab ? await eda.dmt_EditorControl.waitForDocumentReady(tab) : false;
      await sleep(500);
      // Editor-level wire creation merges the wire group into the existing nets.
      item.wire = await eda.sch_PrimitiveWire.create([[pins[0].x, pins[0].y, pins[1].x, pins[1].y]]);
      await sleep(800);
      item.result = await eda.sch_SourcePrimitiveComponent.remove({
        ...ctx, primitiveId: comp.primitiveId, withWires: false,
      });
      await sleep(800);
      try { item.save = await eda.sch_Document.save(); } catch (e) { item.saveError = String(e); }
    } else {
      item.error = "unknown op";
    }
    item.ok = !!(item.result && item.result.ok);
  } catch (e) {
    item.error = String(e);
  }
  out.results.push(item);
  await sleep(600);
}
await sleep(1500);
return out;
"""


_PCB_JS = r"""
const ops = __PCB_OPS__;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const out = { deleted_lines: [], deleted_vias: [], renamed_lines: 0, renamed_vias: 0, added: [], rebuild: false };
for (let i = 0; i < 80; i++) {
  if (await eda.dmt_Project.waitForReady().catch(() => false)) break;
  await sleep(250);
}
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
const tab = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
if (!tab || !(await eda.dmt_EditorControl.waitForDocumentReady(tab))) throw new Error("PCB document not ready");
await sleep(600);
if ((ops.delete_lines || []).length) {
  out.deleted_lines = await eda.pcb_PrimitiveLine.delete(ops.delete_lines);
  await sleep(400);
}
if ((ops.delete_vias || []).length) {
  out.deleted_vias = await eda.pcb_PrimitiveVia.delete(ops.delete_vias);
  await sleep(400);
}
for (const rn of (ops.rename_net || [])) {
  for (const l of (await eda.pcb_PrimitiveLine.getAll())) {
    const net = l.netName || l.net;
    if (net === rn.from) {
      const id = l.primitiveId || (l.getState_PrimitiveId && l.getState_PrimitiveId());
      await eda.pcb_PrimitiveLine.modify(id, { net: rn.to });
      out.renamed_lines++;
    }
  }
  for (const v of (await eda.pcb_PrimitiveVia.getAll())) {
    const net = v.netName || v.net;
    if (net === rn.from) {
      const id = v.primitiveId || (v.getState_PrimitiveId && v.getState_PrimitiveId());
      await eda.pcb_PrimitiveVia.modify(id, { net: rn.to });
      out.renamed_vias++;
    }
  }
  await sleep(500);
}
for (const al of (ops.add_lines || [])) {
  const created = await eda.pcb_PrimitiveLine.create(
    al.net, al.layer, al.x1, al.y1, al.x2, al.y2, al.width || 10, false
  );
  out.added.push(created && created.primitiveId);
}
await sleep(600);
if (ops.rebuild_pours) {
  await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
  await sleep(2500);
  out.rebuild = true;
}
out.saved = await eda.pcb_Document.save();
await sleep(800);
return out;
"""


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _run_tool(script: str, arg: str, timeout: int = 240):
    return subprocess.run(
        [sys.executable, str(ROOT / "tools" / script), arg],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
    )



def _run_pcb_ops(exe: str, index: Path, ops: dict):
    js = _PCB_JS.replace("__PCB_OPS__", json.dumps(ops, ensure_ascii=False))
    js_path = Path(tempfile.gettempdir()) / f"bdrc_pcbops_{index.stem}.js"
    js_path.write_text(js, encoding="utf-8")
    opened = subprocess.run(
        [exe, "open", "--path", str(index.resolve()), "--headless", "true"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
    )
    payload = _parse_json_output(opened.stdout)
    sid = (payload.get("value") or {}).get("sessionId")
    if not sid:
        js_path.unlink(missing_ok=True)
        return {"ok": False, "error": payload.get("error") or "open failed"}
    try:
        res = subprocess.run(
            [exe, "invoke", "--session", sid, "--code-file", str(js_path), "--timeout", "120000"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
        )
    finally:
        js_path.unlink(missing_ok=True)
        subprocess.run([exe, "session", "close", "--session", sid, "--destroy"],
                       capture_output=True, timeout=30)
    return _parse_json_output(res.stdout)

def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) != 1:
        print(json.dumps({"ok": False, "error": "usage: mutate_project.py <spec.json>"}))
        return 2
    spec = json.loads(Path(argv[0]).read_text(encoding="utf-8"))
    src = Path(spec["source"])
    dst = Path(spec["dest"])
    if dst.exists():
        print(json.dumps({"ok": False, "error": f"destination already exists: {dst}"}))
        return 2
    project = load_project(src)
    exe = find_cli()
    if not exe:
        print(json.dumps({"ok": False, "error": "lceda-pro not found"}))
        return 2

    before = {}
    def _snapshot(root: Path):
        files = {}
        for p in sorted(root.rglob("*")):
            if p.is_file() and p.suffix in (".eprj3", ".esch2", ".epcb2", ".ecfg"):
                files[p.relative_to(root).as_posix()] = _sha(p)
        return files

    before = _snapshot(project.root)
    shutil.copytree(project.root, dst, ignore=shutil.ignore_patterns(".git", "__pycache__"))
    idx = dst / project.index.name

    js_payload = {
        "sheets": [
            {"uuid": s["uuid"], "schematic": s["schematic"], "page": s["title"]}
            for s in project.sheets
        ],
        "ops": spec["ops"],
    }
    js = _JS.replace("__SPEC__", json.dumps(js_payload, ensure_ascii=False))
    js_path = Path(tempfile.gettempdir()) / f"bdrc_mutate_{dst.name}.js"
    js_path.write_text(js, encoding="utf-8")

    opened = subprocess.run(
        [exe, "open", "--path", str(idx.resolve()), "--headless", "true"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
    )
    payload = _parse_json_output(opened.stdout)
    sid = (payload.get("value") or {}).get("sessionId")
    if not sid:
        print(json.dumps({"ok": False, "error": payload.get("error") or "open failed"}))
        return 2
    try:
        res = subprocess.run(
            [exe, "invoke", "--session", sid, "--code-file", str(js_path), "--timeout", "120000"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
        )
    finally:
        js_path.unlink(missing_ok=True)
        subprocess.run([exe, "session", "close", "--session", sid, "--destroy"],
                       capture_output=True, timeout=30)

    data = _parse_json_output(res.stdout)
    if not data.get("ok"):
        print(json.dumps({"ok": False, "error": data.get("error") or "invoke failed"}, ensure_ascii=False))
        return 2
    results = data["value"]["results"]
    if not all(r.get("ok") for r in results):
        print(json.dumps({"ok": False, "results": results}, ensure_ascii=False))
        return 2

    sync = None
    if spec.get("sync", True):
        sync_proc = _run_tool("apply_import_changes.py", str(dst))
        sync = _parse_json_output(sync_proc.stdout)
        if not sync.get("ok"):
            print(json.dumps({"ok": False, "error": "importChanges failed", "sync": sync}, ensure_ascii=False))
            return 2

    pcb_ops = None
    if spec.get("pcb_ops"):
        pcb_result = _run_pcb_ops(exe, idx, spec["pcb_ops"])
        if not pcb_result.get("ok"):
            print(json.dumps({"ok": False, "error": "pcb_ops failed", "pcb_ops": pcb_result}, ensure_ascii=False))
            return 2
        pcb_ops = pcb_result.get("value")

    after = _snapshot(dst)
    changed = sorted(k for k in after if before.get(k) != after.get(k))
    log = {
        "source": str(project.root),
        "dest": str(dst),
        "ops": spec["ops"],
        "results": results,
        "sync": sync,
        "pcb_ops": pcb_ops,
        "changed_files": [{"path": k, "before": before.get(k), "after": after.get(k)} for k in changed],
    }
    (dst / "mutation.json").write_text(json.dumps(log, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"ok": True, "dest": str(dst), "ops": len(results),
                      "changed": [c["path"] for c in log["changed_files"]]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
