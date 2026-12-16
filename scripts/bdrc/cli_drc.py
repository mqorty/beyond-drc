"""Run lceda-pro headless PCB/SCH DRC on a temporary copy of the project.

This is an optional evidence source for the review report. It never touches
the original project directory: the project is copied to a temp folder, opened
in a headless editor session, checked, and the session is destroyed.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from .eprj3 import ProjectError, load_project

_JS = r"""
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const out = { version: null, pcb: [], sch: [] };
try { out.version = eda.sys_Environment.getEditorCurrentVersion(); } catch (e) { out.versionError = String(e); }

let ready = false;
for (let i = 0; i < 80; i++) {
  ready = await eda.dmt_Project.waitForReady().catch(() => false);
  if (ready) break;
  await sleep(250);
}
if (!ready) throw new Error("project not ready in headless editor");

const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
for (const p of (pcbs || [])) {
  const item = { name: p.name, uuid: p.uuid, passed: null, result: null, error: null };
  try {
    const tab = await eda.dmt_EditorControl.openDocument(p.uuid);
    const ok = tab ? await eda.dmt_EditorControl.waitForDocumentReady(tab) : false;
    if (!ok) { item.error = "document not ready"; out.pcb.push(item); continue; }
    await sleep(600);
    item.passed = await eda.pcb_Drc.check(true, false, false);
    const r = await eda.pcb_Drc.getDrcResult();
    item.result = {
      state: r && r.state,
      totalCount: r && r.totalCount,
      failedItems: r && r.failedItems,
      violations: ((r && r.violations) || []).slice(0, 20)
    };
  } catch (e) { item.error = String(e); }
  out.pcb.push(item);
}

const schs = await eda.dmt_Schematic.getAllSchematicsInfo();
for (const s of (schs || [])) {
  for (const page of (s.page || [])) {
    const item = { schematic: s.name, page: page.name, counts: null, entries: [], error: null };
    try {
      const tab = await eda.dmt_EditorControl.openDocument(page.uuid);
      const ok = tab ? await eda.dmt_EditorControl.waitForDocumentReady(tab) : false;
      if (!ok) { item.error = "document not ready"; out.sch.push(item); continue; }
      await sleep(400);
      const raw = await eda.sch_Drc.check(true, false, true);
      const list = Array.isArray(raw) ? raw : [];
      const counts = { fatalError: 0, error: 0, warn: 0, other: 0 };
      for (const it of list) {
        const t = (it && it.type) || "other";
        if (t in counts) counts[t]++; else counts.other++;
      }
      item.counts = counts;
      item.entries = list.slice(0, 20).map((it) => ({
        type: it.type,
        rule: it.rule,
        primitives: ((it.primitives) || []).slice(0, 6).map((pr) => pr.name || pr.primitiveId)
      }));
    } catch (e) { item.error = String(e); }
    out.sch.push(item);
  }
}

out.summary = {
  pcb_passed: out.pcb.length === 0 ? null : out.pcb.every((x) => x.passed === true),
  pcb_violations: out.pcb.reduce((n, x) => n + ((x.result && x.result.totalCount) || 0), 0),
  sch_errors: out.sch.reduce((n, x) => n + ((x.counts && (x.counts.error + x.counts.fatalError)) || 0), 0),
  sch_warnings: out.sch.reduce((n, x) => n + ((x.counts && x.counts.warn) || 0), 0)
};
return out;
"""


def find_cli():
    exe = shutil.which("lceda-pro")
    if exe:
        return exe
    for candidate in (
        Path(r"C:\Program Files\lceda-pro\lceda-pro.exe"),
        Path(r"C:\Program Files (x86)\lceda-pro\lceda-pro.exe"),
    ):
        if candidate.is_file():
            return str(candidate)
    return None


def _parse_json_output(stdout: str) -> dict:
    for line in reversed((stdout or "").splitlines()):
        text = line.strip()
        if not text.startswith("{"):
            continue
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict) and "ok" in data:
            return data
    return {}


def _run(cmd, timeout):
    try:
        return subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except FileNotFoundError as exc:
        raise ProjectError("lceda-pro executable not found") from exc
    except subprocess.TimeoutExpired as exc:
        raise ProjectError(f"lceda-pro timed out after {timeout}s: {' '.join(cmd[:2])}") from exc


def run_drc(project_path, timeout: int = 300) -> dict:
    """Return lceda-pro DRC/ERC result for a temp copy of the project."""
    exe = find_cli()
    if not exe:
        raise ProjectError("lceda-pro not found on PATH; cannot run --drc")
    project = load_project(project_path)

    with tempfile.TemporaryDirectory(prefix="bdrc_drc_") as tmp:
        copy_root = Path(tmp) / project.root.name
        shutil.copytree(
            project.root, copy_root, ignore=shutil.ignore_patterns(".git", "__pycache__")
        )
        index = copy_root / project.index.name
        opened = _run([exe, "open", "--path", str(index), "--headless", "true"], timeout=120)
        open_payload = _parse_json_output(opened.stdout)
        if not open_payload.get("ok"):
            detail = open_payload.get("error") or opened.stderr.strip()[:300]
            raise ProjectError(f"lceda-pro open failed: {detail}")
        session_id = (open_payload.get("value") or {}).get("sessionId")
        if not session_id:
            raise ProjectError("lceda-pro open returned no sessionId")

        js_path = Path(tmp) / "drc.js"
        js_path.write_text(_JS, encoding="utf-8")
        try:
            res = _run(
                [
                    exe,
                    "invoke",
                    "--session",
                    session_id,
                    "--code-file",
                    str(js_path),
                    "--timeout",
                    str(int((timeout - 30) * 1000)),
                ],
                timeout=timeout,
            )
        finally:
            try:
                _run([exe, "session", "close", "--session", session_id, "--destroy"], timeout=30)
            except ProjectError:
                pass

    payload = _parse_json_output(res.stdout)
    if not payload.get("ok"):
        detail = payload.get("error") or res.stderr.strip()[:300]
        raise ProjectError(f"lceda-pro DRC invoke failed: {detail}")
    value = payload.get("value") or {}
    summary = value.get("summary") or {}
    summary["all_green"] = bool(
        summary.get("pcb_violations", 1) == 0
        and summary.get("pcb_passed") is not False
        and summary.get("sch_errors", 1) == 0
    )
    value["summary"] = summary
    return value
