"""Sync schematic changes into PCB using lceda-pro headless importChanges.

Usage:
    python tools/apply_import_changes.py <project_dir>

Opens the project folder copy in a headless lceda-pro session, calls
``pcb_Document.importChanges(undefined, true)`` for every PCB, saves the PCB
document, then destroys the session. The project files are written back in
place (two-way folder sync).
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from bdrc.cli_drc import find_cli, _parse_json_output  # noqa: E402
from bdrc.eprj3 import load_project  # noqa: E402

_JS = r"""
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
for (let i = 0; i < 80; i++) {
  if (await eda.dmt_Project.waitForReady().catch(() => false)) break;
  await sleep(250);
}
const out = { imported: [] };
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
for (const p of (pcbs || [])) {
  const item = { name: p.name, imported: null, saved: null, error: null };
  try {
    const tab = await eda.dmt_EditorControl.openDocument(p.uuid);
    if (!tab || !(await eda.dmt_EditorControl.waitForDocumentReady(tab))) {
      item.error = "document not ready";
    } else {
      await sleep(400);
      item.imported = await eda.pcb_Document.importChanges(undefined, true);
      await sleep(1200);
      item.saved = await eda.pcb_Document.save();
      await sleep(600);
    }
  } catch (e) { item.error = String(e); }
  out.imported.push(item);
}
return out;
"""


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        print(json.dumps({"ok": False, "error": "usage: apply_import_changes.py <project_dir>"}))
        return 2
    exe = find_cli()
    if not exe:
        print(json.dumps({"ok": False, "error": "lceda-pro not found"}))
        return 2
    project = load_project(Path(argv[0]))
    index = project.index.resolve()
    opened = subprocess.run(
        [exe, "open", "--path", str(index), "--headless", "true"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
    )
    payload = _parse_json_output(opened.stdout)
    session_id = (payload.get("value") or {}).get("sessionId")
    if not session_id:
        print(json.dumps({"ok": False, "error": payload.get("error") or "open failed"}))
        return 2
    js_path = project.root / "_apply_import.js"
    js_path.write_text(_JS, encoding="utf-8")
    try:
        result = subprocess.run(
            [exe, "invoke", "--session", session_id, "--code-file", str(js_path), "--timeout", "180000"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=240,
        )
    finally:
        js_path.unlink(missing_ok=True)
        subprocess.run(
            [exe, "session", "close", "--session", session_id, "--destroy"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
        )
    data = _parse_json_output(result.stdout)
    ok = bool(data.get("ok"))
    print(json.dumps({"ok": ok, "value": data.get("value"), "error": data.get("error")}, ensure_ascii=False))
    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
