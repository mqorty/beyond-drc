"""Run lceda-pro headless PCB/SCH DRC on a temporary copy of the project.

This is an optional evidence source for the review report. It never touches
the original project directory: the project is copied to a temp folder, opened
in a headless editor session, checked, and the session is destroyed.

Evidence completeness: every expected PCB document and every schematic page
must be opened and return a well-formed DRC/ERC result. An incomplete run is
never reported as all_green; the missing pieces are listed in
``summary.issues`` and surfaced as an unknown item in the report.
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
const includeAllViolations = __INCLUDE_ALL__;
const out = { version: null, pcb: [], sch: [], expected: { pcb: __EXPECTED_PCB__, sch_pages: __EXPECTED_SCH_PAGES__ } };
try { out.version = eda.sys_Environment.getEditorCurrentVersion(); } catch (e) { out.versionError = String(e); }

let ready = false;
for (let i = 0; i < 80; i++) {
  ready = await eda.dmt_Project.waitForReady().catch(() => false);
  if (ready) break;
  await sleep(250);
}
if (!ready) throw new Error("project not ready in headless editor");

const pcbList = (await eda.dmt_Pcb.getAllPcbsInfo()) || [];
for (const p of pcbList) {
  const item = { name: p.name, uuid: p.uuid, passed: null, result: null, error: null };
  try {
    const tab = await eda.dmt_EditorControl.openDocument(p.uuid);
    const ok = tab ? await eda.dmt_EditorControl.waitForDocumentReady(tab) : false;
    if (!ok) { item.error = "document not ready"; out.pcb.push(item); continue; }
    await sleep(600);
    const passed = await eda.pcb_Drc.check(true, false, false);
    item.passed = passed === true ? true : passed === false ? false : null;
    const r = await eda.pcb_Drc.getDrcResult();
    if (!r || typeof r !== "object" || typeof r.totalCount !== "number") {
      item.error = "unexpected DRC result";
    } else {
      const allViolations = r.violations || [];
      let netlistErrors = 0;
      for (const v of allViolations) {
        if (String(v && v.errorType || "").toLowerCase().includes("netlist")) netlistErrors++;
      }
      item.result = {
        state: r.state,
        totalCount: r.totalCount,
        failedItems: r.failedItems,
        netlistErrors: netlistErrors,
        allViolations: includeAllViolations,
        violationsComplete: includeAllViolations ? allViolations.length === r.totalCount : true,
        violations: includeAllViolations ? allViolations : allViolations.slice(0, 20)
      };
    }
  } catch (e) { item.error = String(e); }
  out.pcb.push(item);
}

const schs = (await eda.dmt_Schematic.getAllSchematicsInfo()) || [];
for (const s of schs) {
  const pages = Array.isArray(s.page) ? s.page : [];
  for (const page of pages) {
    const item = { schematic: s.name, page: page.name, counts: null, entries: [], error: null };
    try {
      const tab = await eda.dmt_EditorControl.openDocument(page.uuid);
      const ok = tab ? await eda.dmt_EditorControl.waitForDocumentReady(tab) : false;
      if (!ok) { item.error = "document not ready"; out.sch.push(item); continue; }
      await sleep(400);
      const raw = await eda.sch_Drc.check(true, false, true);
      if (!Array.isArray(raw)) {
        item.error = "unexpected ERC result";
        out.sch.push(item);
        continue;
      }
      const counts = { fatalError: 0, error: 0, warn: 0, other: 0 };
      for (const it of raw) {
        const t = (it && it.type) || "other";
        if (t in counts) counts[t]++; else counts.other++;
      }
      item.counts = counts;
      item.entries = raw.slice(0, 20).map((it) => ({
        type: it.type,
        rule: it.rule,
        primitives: ((it.primitives) || []).slice(0, 6).map((pr) => pr.name || pr.primitiveId)
      }));
    } catch (e) { item.error = String(e); }
    out.sch.push(item);
  }
}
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


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def summarize_drc(value) -> dict:
    """Derive the authoritative DRC summary from raw per-document results.

    Missing documents, failed document opens, or malformed results make the
    run incomplete. ``all_green`` is true only when the run is complete,
    every PCB passed with zero violations, and every schematic page returned
    zero errors/fatal errors. Warnings are counted separately.
    """
    if not isinstance(value, dict):
        return {
            "all_green": False,
            "complete": False,
            "pcb_passed": False,
            "pcb_violations": None,
            "sch_errors": None,
            "sch_warnings": None,
            "issues": ["DRC 结果不是对象"],
        }
    issues = []
    if not value.get("version"):
        issues.append("未取得 lceda-pro 版本号")

    expected = value.get("expected") if isinstance(value.get("expected"), dict) else {}
    pcb = value.get("pcb")
    if not isinstance(pcb, list):
        issues.append("PCB DRC 结果缺失")
        pcb = []
    elif not pcb:
        issues.append("未返回任何 PCB DRC 结果")
    exp_pcb = expected.get("pcb")
    if _is_int(exp_pcb) and exp_pcb != len(pcb):
        issues.append(f"PCB 文档数不一致：期望 {exp_pcb}，实际 {len(pcb)}")

    pcb_violations = 0
    pcb_results_valid = True
    netlist_errors = 0
    for item in pcb:
        if not isinstance(item, dict):
            issues.append("PCB DRC 条目格式无效")
            pcb_results_valid = False
            continue
        name = item.get("name") or "(未命名)"
        if item.get("error"):
            issues.append(f"PCB {name}: {item['error']}")
        passed = item.get("passed")
        if passed is not True and passed is not False:
            issues.append(f"PCB {name}: DRC 未返回 passed=true/false 有效结果")
        res = item.get("result")
        if not isinstance(res, dict) or not _is_int(res.get("totalCount")):
            issues.append(f"PCB {name}: 缺少有效的 DRC 违规计数")
            pcb_results_valid = False
        else:
            pcb_violations += res["totalCount"]
            if _is_int(res.get("netlistErrors")):
                netlist_errors += res["netlistErrors"]
            else:
                netlist_errors += sum(
                    1 for v in (res.get("violations") or [])
                    if isinstance(v, dict) and "netlist" in str(v.get("errorType") or "").lower()
                )
            if res.get("allViolations") and res.get("violationsComplete") is False:
                issues.append(
                    f"PCB {name}: 完整违规列表长度与 totalCount={res['totalCount']} 不一致"
                )
                pcb_results_valid = False
            if res.get("state") != "passed" and passed is True:
                issues.append(f"PCB {name}: state={res.get('state')} 与 passed=true 不一致")
            if res.get("state") == "passed" and res["totalCount"] > 0 and passed is not False:
                issues.append(f"PCB {name}: state=passed 但违规计数为 {res['totalCount']}")

    sch = value.get("sch")
    if not isinstance(sch, list):
        issues.append("原理图 ERC 结果缺失")
        sch = []
    elif not sch:
        issues.append("未返回任何原理图 ERC 结果")
    exp_sch = expected.get("sch_pages")
    if _is_int(exp_sch) and exp_sch != len(sch):
        issues.append(f"原理图页数不一致：期望 {exp_sch}，实际 {len(sch)}")

    sch_errors = 0
    sch_warnings = 0
    sch_results_valid = True
    for item in sch:
        if not isinstance(item, dict):
            issues.append("原理图 ERC 条目格式无效")
            sch_results_valid = False
            continue
        label = f"{item.get('schematic') or '?'}/{item.get('page') or '?'}"
        if item.get("error"):
            issues.append(f"原理图 {label}: {item['error']}")
        counts = item.get("counts")
        if not isinstance(counts, dict) or any(
            not _is_int(counts.get(k)) for k in ("fatalError", "error", "warn")
        ):
            issues.append(f"原理图 {label}: 缺少有效的 ERC 计数")
            sch_results_valid = False
            continue
        sch_errors += counts["error"] + counts["fatalError"]
        sch_warnings += counts["warn"]

    complete = not issues
    pcb_passed = bool(pcb and pcb_results_valid and all(item.get("passed") is True for item in pcb))
    all_green = bool(complete and pcb_passed and pcb_violations == 0 and sch_errors == 0)
    return {
        "all_green": all_green,
        "complete": complete,
        "pcb_passed": pcb_passed,
        "pcb_violations": pcb_violations if pcb_results_valid else None,
        "sch_errors": sch_errors if sch_results_valid else None,
        "sch_warnings": sch_warnings if sch_results_valid else None,
        "netlist_errors": netlist_errors,
        "issues": issues,
    }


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


def run_drc(project_path, timeout: int = 300, all_violations: bool = False) -> dict:
    """Return lceda-pro DRC/ERC result for a temp copy of the project.

    By default each PCB keeps the first 20 violations to bound report size;
    ``all_violations=True`` exports the complete violation list (used for
    calibration/diff workflows).
    """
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

        expected_pcb = sum(1 for entry in project.pcbs if (project.root / entry["path"]).is_file())
        expected_sch = sum(1 for entry in project.sheets if (project.root / entry["path"]).is_file())
        js_text = (
            _JS.replace("__INCLUDE_ALL__", "true" if all_violations else "false")
            .replace("__EXPECTED_PCB__", str(expected_pcb))
            .replace("__EXPECTED_SCH_PAGES__", str(expected_sch))
        )
        js_path = Path(tmp) / "drc.js"
        js_path.write_text(js_text, encoding="utf-8")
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
    value = payload.get("value")
    if not isinstance(value, dict):
        raise ProjectError("lceda-pro DRC invoke returned no result object")
    value["summary"] = summarize_drc(value)
    return value
