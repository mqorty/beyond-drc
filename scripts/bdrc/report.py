"""Build report.json / report.md following references/output-contract.md."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import __version__
from .rules import RULES

SEVERITY_ORDER = {"P0": 0, "P1": 1, "P2": 2, "INFO": 3}
_LOCAL_TZ = timezone(timedelta(hours=8))

VERDICT_TEXT = {
    "review_required": "发现需处理或核对的事项，详见下文。",
    "no_finding_within_scope": "在本版本规则与已读取数据范围内未发现问题；结论范围受覆盖与未知项限制。",
}


def _now_iso() -> str:
    return datetime.now(_LOCAL_TZ).replace(microsecond=0).isoformat()


def build_report(
    facts, runs, hits, loose_unknowns, input_path, command, generated_at=None, drc=None
) -> dict:
    ordered = sorted(
        hits,
        key=lambda h: (SEVERITY_ORDER.get(h["severity"], 9), h["rule"], h["claim"]),
    )

    evidence_index = {}
    evidence_list = []

    def evidence_id(ref):
        key = (ref["source"], ref["locator"], ref["excerpt"])
        if key not in evidence_index:
            eid = f"E-{len(evidence_list) + 1:03d}"
            evidence_index[key] = eid
            evidence_list.append({"id": eid, **ref})
        return evidence_index[key]

    unknown_index = {}
    unknown_list = []

    def unknown_id(entry, about):
        key = (entry["missing"], entry["how_to_get"])
        if key not in unknown_index:
            uid = f"U-{len(unknown_list) + 1:03d}"
            unknown_index[key] = uid
            unknown_list.append(
                {
                    "id": uid,
                    "about": about,
                    "missing": entry["missing"],
                    "how_to_get": entry["how_to_get"],
                }
            )
        return unknown_index[key]

    for entry in loose_unknowns:
        unknown_id(entry, entry.get("about", "project"))
    if drc is None:
        unknown_id(
            {
                "missing": "lceda-pro DRC/ERC 结果未提供，本报告不复核 DRC 状态",
                "how_to_get": "在 lceda-pro 中运行 DRC/ERC，或用 review --drc 在临时副本上执行",
            },
            "project",
        )
    else:
        pre_summary = drc.get("summary") or {}
        if pre_summary.get("complete", True) is False:
            issues = pre_summary.get("issues") or []
            unknown_id(
                {
                    "missing": "DRC/ERC 取证不完整" + ("：" + "；".join(issues) if issues else ""),
                    "how_to_get": "检查 lceda-pro 无头会话与工程文件后重跑 review --drc",
                },
                "project",
            )

    findings = []
    for number, hit in enumerate(ordered, 1):
        findings.append(
            {
                "id": f"F-{number:03d}",
                "rule": hit["rule"],
                "class": hit["cls"],
                "severity": hit["severity"],
                "channel": hit["channel"],
                "claim": hit["claim"],
                "evidence": [evidence_id(ref) for ref in hit["evidence"]],
                "unknowns": [unknown_id(entry, hit["rule"]) for entry in hit.get("unknowns", [])],
                "impact": hit["impact"],
                "verify": hit["verify"],
            }
        )

    counts = {"P0": 0, "P1": 0, "P2": 0, "INFO": 0}
    for finding in findings:
        counts[finding["severity"]] += 1
    counts["findings"] = len(findings)
    counts["unknowns"] = len(unknown_list)

    rule_runs = []
    for run in runs:
        rule_runs.append(
            {
                "rule": run["rule"],
                "class": run["class"],
                "title": run["title"],
                "findings": sum(1 for f in findings if f["rule"] == run["rule"]),
                "unknowns": sum(1 for u in unknown_list if u["about"] == run["rule"]),
            }
        )

    drc_info = None
    if drc is not None:
        drc_summary = drc.get("summary") or {}
        drc_info = {
            "all_green": bool(drc_summary.get("all_green")),
            "complete": bool(drc_summary.get("complete", True)),
            "pcb_passed": drc_summary.get("pcb_passed"),
            "pcb_violations": drc_summary.get("pcb_violations", 0),
            "sch_errors": drc_summary.get("sch_errors", 0),
            "sch_warnings": drc_summary.get("sch_warnings", 0),
            "issues": list(drc_summary.get("issues") or []),
            "lceda_pro_version": drc.get("version"),
        }
    drc_blocking = bool(drc_info and not drc_info["all_green"])
    actionable = counts["P0"] + counts["P1"] + counts["P2"] > 0 or drc_blocking
    verdict = "review_required" if actionable else "no_finding_within_scope"

    return {
        "meta": {
            "skill": "beyond-drc",
            "skill_version": __version__,
            "generated_at": generated_at or _now_iso(),
            "command": command,
            "input": {
                "path": str(input_path),
                "hashes": facts["project"].get("files", {}),
            },
            "external": {
                "lceda_pro": (drc.get("version") if drc else None),
                "drc_log": None,
                "drc": drc,
            },
        },
        "summary": {
            "verdict": verdict,
            "counts": counts,
            "drc": drc_info,
            "coverage": {
                "rules_total": len(RULES),
                "rules_executed": len(runs),
                "rules_with_findings": sum(1 for r in rule_runs if r["findings"]),
                "rules_with_unknowns": sum(1 for r in rule_runs if r["unknowns"]),
                "components": facts["project"]["stats"]["components"],
                "nets": facts["project"]["stats"]["nets"],
            },
        },
        "rule_runs": rule_runs,
        "findings": findings,
        "unknowns": unknown_list,
        "evidence": evidence_list,
    }


def _short_hash(value: str) -> str:
    return value[:12]


def render_markdown(report: dict, facts: dict) -> str:
    meta = report["meta"]
    summary = report["summary"]
    counts = summary["counts"]
    coverage = summary["coverage"]
    project = facts["project"]
    lines = []

    lines.append(f"# beyond-drc 复核报告：{project.get('name', '(未命名工程)')}")
    lines.append("")
    lines.append(
        f"- 结论：`{summary['verdict']}` — {VERDICT_TEXT[summary['verdict']]}"
        f"（P0 {counts['P0']} / P1 {counts['P1']} / P2 {counts['P2']} / INFO {counts['INFO']}，"
        f"发现 {counts['findings']} 项，未知项 {counts['unknowns']} 项）"
    )
    lines.append(
        f"- 输入：`{meta['input']['path']}`（元件 {coverage['components']} 个，网络 {coverage['nets']} 个）"
    )
    lines.append(
        f"- 生成：{meta['generated_at']}；beyond-drc {meta['skill_version']}；命令：`{meta['command']}`"
    )
    for name, digest in meta["input"]["hashes"].items():
        lines.append(f"- 输入哈希：`{name}` sha256 `{_short_hash(digest)}…`")
    lines.append("")

    lines.append("## 覆盖与未知项")
    lines.append("")
    lines.append("| 规则 | 失效类 | 检查内容 | 发现 | 未知 |")
    lines.append("| :--- | :--- | :--- | ---: | ---: |")
    for run in report["rule_runs"]:
        lines.append(
            f"| {run['rule']} | {run['class']} | {run['title']} | {run['findings']} | {run['unknowns']} |"
        )
    lines.append("")
    lines.append(
        f"规则执行：{coverage['rules_executed']}/{coverage['rules_total']} 条已执行"
        f"（{coverage['rules_with_findings']} 条有发现，{coverage['rules_with_unknowns']} 条含未知项）；"
        f"未知项 {counts['unknowns']} 项（见文末清单）。"
    )
    lines.append("")
    drc_detail = (meta.get("external") or {}).get("drc")
    if drc_detail:
        drc_summary = drc_detail.get("summary") or {}
        lines.append("## DRC 状态")
        lines.append("")
        lines.append(
            f"来源：lceda-pro {drc_detail.get('version') or '?'}（无头会话，工程临时副本）；"
            f"all_green={str(bool(drc_summary.get('all_green'))).lower()}；"
            f"complete={str(bool(drc_summary.get('complete', True))).lower()}"
        )
        if drc_summary.get("complete", True) is False:
            issues = drc_summary.get("issues") or []
            lines.append(f"- 取证完整性：不完整（{'；'.join(issues) if issues else '原因未记录'}）")
        for item in drc_detail.get("pcb", []):
            res = item.get("result") or {}
            state = res.get("state") or ("error" if item.get("error") else "?")
            text = f"- PCB {item.get('name')}：state={state}，违规 {res.get('totalCount', 0)}"
            if item.get("error"):
                text += f"，错误：{item.get('error')}"
            lines.append(text)
        for item in drc_detail.get("sch", []):
            if item.get("error"):
                lines.append(f"- 原理图 {item.get('schematic')}/{item.get('page')}：错误 {item.get('error')}")
                continue
            counts_sch = item.get("counts") or {}
            errors = counts_sch.get("error", 0) + counts_sch.get("fatalError", 0)
            rules = ", ".join(
                f"{entry.get('type')} {entry.get('rule')}" for entry in (item.get("entries") or [])
            )
            suffix = f"（{rules}）" if rules else ""
            lines.append(
                f"- 原理图 {item.get('schematic')}/{item.get('page')}：error {errors}，warn {counts_sch.get('warn', 0)}{suffix}"
            )
        lines.append("")

    lines.append("## 发现")
    lines.append("")
    if not report["findings"]:
        lines.append("在本版本规则与已读取数据范围内未发现需要报告的事项。")
        lines.append("")
    evidence_map = {e["id"]: e for e in report["evidence"]}
    for finding in report["findings"]:
        lines.append(
            f"### {finding['id']} · {finding['severity']} · {finding['rule']} · "
            f"{finding['class']} · {finding['channel']}"
        )
        lines.append("")
        lines.append(finding["claim"])
        lines.append("")
        for eid in finding["evidence"]:
            ref = evidence_map[eid]
            lines.append(f"- 证据 `{eid}`：{ref['source']} — {ref['locator']}")
        lines.append(f"- 影响：{finding['impact']}")
        lines.append(f"- 验证：{finding['verify']}")
        if finding["unknowns"]:
            lines.append(f"- 关联未知：{', '.join(finding['unknowns'])}")
        lines.append("")

    lines.append("## 未知项")
    lines.append("")
    lines.append("| 编号 | 关联 | 缺失信息 | 获取方式 |")
    lines.append("| :--- | :--- | :--- | :--- |")
    for unknown in report["unknowns"]:
        lines.append(
            f"| {unknown['id']} | {unknown['about']} | {unknown['missing']} | {unknown['how_to_get']} |"
        )
    lines.append("")

    lines.append("## 验证清单")
    lines.append("")
    if not report["findings"] and not report["unknowns"]:
        lines.append("无待验证项。")
    elif not report["findings"]:
        lines.append("无 finding 待处理项；以下为未知项核实路径。")
    for finding in report["findings"]:
        lines.append(f"- {finding['id']}（{finding['rule']}）：{finding['verify']}")
    for unknown in report["unknowns"]:
        lines.append(f"- {unknown['id']}（{unknown['about']}）：{unknown['how_to_get']}")
    lines.append("")

    lines.append("## 证据索引")
    lines.append("")
    lines.append("| 编号 | 来源 | 定位 | 摘录 |")
    lines.append("| :--- | :--- | :--- | :--- |")
    for ref in report["evidence"]:
        lines.append(
            f"| {ref['id']} | {ref['source']} | {ref['locator']} | `{ref['excerpt']}` |"
        )
    lines.append("")

    lines.append("## 覆盖范围与限制")
    lines.append("")
    lines.append(
        "- 数据来源：`.eprj3` 索引与 `pcb/*.epcb2` 记录流（网表、器件属性、符号引脚表）；未读取原理图页图形。"
    )
    if drc_detail:
        lines.append(
            "- 已通过 lceda-pro 无头会话在工程临时副本上执行 PCB DRC 与原理图 ERC；"
            "未执行仿真或实测，相关结论以器件手册与上电测量为准。"
        )
    else:
        lines.append(
            "- 未执行 DRC/ERC、仿真或实测；相关结论以器件手册与上电测量为准。"
        )
    lines.append(
        "- 规则集见上表；器件手册类参数未纳入本次判定，已逐项记入未知项。"
    )
    lines.append("")
    return "\n".join(lines)


def write_report(report: dict, facts: dict, out_dir) -> list:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    json_path = out / "report.json"
    md_path = out / "report.md"
    json_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    md_path.write_text(render_markdown(report, facts), encoding="utf-8", newline="\n")
    return [json_path, md_path]
