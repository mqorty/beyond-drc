#!/usr/bin/env python3
"""beyond-drc command line: read-only design review for EasyEDA Pro (.eprj3)."""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from bdrc import __version__
from bdrc.cli_drc import run_drc
from bdrc.datasheet import load_datasheet
from bdrc.eprj3 import ProjectError, build_facts, write_facts
from bdrc.io_guard import ensure_output_safe
from bdrc.records import RecordError
from bdrc.report import build_report, write_report
from bdrc.rules import run_rules, validate_params


def _emit(payload: dict) -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass
    print(json.dumps(payload, ensure_ascii=False))


def _display_path(path: Path) -> str:
    try:
        return path.resolve().relative_to(Path.cwd().resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def _quote(part: str) -> str:
    return f'"{part}"' if any(ch.isspace() for ch in part) else part


def _ensure_out_outside_project(out: Path, project_path, filenames=()) -> None:
    try:
        ensure_output_safe(project_path, out, filenames)
    except ValueError as exc:
        raise ProjectError(f"--out ({out})：{exc}") from exc


NETLIST_INDEPENDENT_RULES = frozenset({"R-009"})


def apply_netlist_gate(hits, loose_unknowns, drc) -> int:
    """Downgrade netlist-dependent deterministic findings on a netlist mismatch.

    R-009 depends only on declared timing parameters, so it is not downgraded.
    INFO findings (for example R-003 topology observation) keep INFO severity
    but are marked inferred. Projection-style P0/P1/P2 findings become P2
    inferred until schematic and PCB netlists are re-synchronised.
    """
    count = int(((drc or {}).get("summary") or {}).get("netlist_errors") or 0)
    if drc is None or count <= 0:
        return 0
    affected = 0
    for hit in hits:
        if hit.get("rule") in NETLIST_INDEPENDENT_RULES:
            continue
        if hit.get("channel") != "deterministic":
            continue
        hit["channel"] = "inferred"
        if hit.get("severity") in ("P0", "P1", "P2"):
            hit["severity"] = "P2"
        if not hit["claim"].startswith("待验证"):
            hit["claim"] = (
                "待验证（DRC 报 Netlist Error：原理图与 PCB 网表可能未同步，原确定性判定已降级）："
                + hit["claim"]
            )
        affected += 1
    loose_unknowns.append({
        "about": "project",
        "missing": (
            f"DRC 报 {count} 条 Netlist Error（原理图与 PCB 网表不一致）："
            "基于当前网表/元件属性的判定已统一降级为待验证"
            + (f"（受影响 finding {affected} 条）" if affected else "")
        ),
        "how_to_get": "在 lceda-pro 中执行 importChanges/重新同步原理图与 PCB 网表并另存，再重跑 review --drc",
    })
    return affected


def cmd_facts(args) -> int:
    out = Path(args.out) if args.out else Path("out") / "facts"
    _ensure_out_outside_project(out, args.project, ("project.json", "components.json", "nets.json", "geometry.json"))
    facts = build_facts(args.project)
    written = write_facts(facts, out)
    stats = facts["project"]["stats"]
    _emit(
        {
            "ok": True,
            "out": _display_path(out),
            "files": [p.name for p in written],
            "components": stats["components"],
            "nets": stats["nets"],
            "connected_pads": stats["connected_pads"],
            "unconnected_pads": stats["unconnected_pads"],
        }
    )
    return 0


def cmd_review(args) -> int:
    if getattr(args, "drc_all_violations", False) and not getattr(args, "drc", False):
        raise ProjectError("--drc-all-violations 必须与 --drc 同时使用")
    out = Path(args.out) if args.out else Path("out") / "review"
    _ensure_out_outside_project(out, args.project, ("report.json", "report.md"))
    facts = build_facts(args.project)
    params = None
    params_display = ""
    if args.params:
        params_path = Path(args.params)
        try:
            params = json.loads(params_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ProjectError(f"{params_path}: params 文件无法读取或不是合法 JSON ({exc})")
        if not isinstance(params, dict):
            raise ProjectError(f"{params_path}: params 顶层必须是 JSON 对象")
        try:
            validate_params(params)
        except ValueError as exc:
            raise ProjectError(f"{params_path}: {exc}")
        try:
            digest = hashlib.sha256(params_path.read_bytes()).hexdigest()
        except OSError as exc:
            raise ProjectError(f"{params_path}: 无法读取参数文件 ({exc})")
        params_display = f" --params {_quote(_display_path(params_path))}"
        params["_meta"] = {"path": _display_path(params_path), "sha256": digest}
        facts["_params_meta"] = {"path": _display_path(params_path), "sha256": digest}
    datasheet = None
    datasheet_display = ""
    if getattr(args, "datasheet", None):
        ds_path = Path(args.datasheet)
        try:
            datasheet = load_datasheet(ds_path)
        except ValueError as exc:
            raise ProjectError(str(exc))
        datasheet_display = f" --datasheet {_quote(_display_path(ds_path))}"
        facts["_datasheet"] = datasheet
    all_violations = bool(getattr(args, "drc_all_violations", False))
    drc = run_drc(args.project, all_violations=all_violations) if getattr(args, "drc", False) else None
    runs, hits, loose_unknowns = run_rules(facts, params)
    apply_netlist_gate(hits, loose_unknowns, drc)
    input_display = _display_path(Path(args.project))
    out_display = _display_path(out)
    command = (
        f"python scripts/beyond_drc.py review {_quote(input_display)}"
        f"{params_display}{datasheet_display} --out {_quote(out_display)}"
    )
    if drc is not None:
        command += " --drc"
        if all_violations:
            command += " --drc-all-violations"
    report = build_report(
        facts, runs, hits, loose_unknowns, input_display, command, drc=drc
    )
    written = write_report(report, facts, out)
    payload = {
        "ok": True,
        "out": _display_path(out),
        "files": [p.name for p in written],
        "verdict": report["summary"]["verdict"],
        "findings": report["summary"]["counts"]["findings"],
        "unknowns": report["summary"]["counts"]["unknowns"],
    }
    if drc is not None:
        payload["drc_all_green"] = report["summary"]["drc"]["all_green"]
    _emit(payload)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="beyond_drc.py",
        description="beyond-drc: read-only design review for EasyEDA Pro (.eprj3) projects",
    )
    parser.add_argument("--version", action="version", version=f"beyond-drc {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_facts = sub.add_parser("facts", help="extract deterministic facts to JSON")
    p_facts.add_argument("project", help=".eprj3 folder or index file")
    p_facts.add_argument("--out", help="output directory (default: out/facts)")
    p_facts.set_defaults(func=cmd_facts)

    p_review = sub.add_parser("review", help="run rules and write report.json / report.md")
    p_review.add_argument("project", help=".eprj3 folder or index file")
    p_review.add_argument("--out", help="output directory (default: out/review)")
    p_review.add_argument("--params", help="optional design-intent JSON file (e.g. declared pull-ups)")
    p_review.add_argument("--datasheet", help="optional datasheet_facts JSON file with traceable device parameters")
    p_review.add_argument(
        "--drc",
        action="store_true",
        help="also run lceda-pro headless PCB/SCH DRC on a temp copy and record the result",
    )
    p_review.add_argument(
        "--drc-all-violations",
        action="store_true",
        help="with --drc, export the complete PCB violation list instead of the first 20 items",
    )
    p_review.set_defaults(func=cmd_review)
    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (ProjectError, RecordError, OSError, ValueError, TypeError, KeyError) as exc:
        _emit({"ok": False, "error": str(exc)})
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
