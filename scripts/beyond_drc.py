#!/usr/bin/env python3
"""beyond-drc command line: read-only design review for EasyEDA Pro (.eprj3)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from bdrc import __version__
from bdrc.cli_drc import run_drc
from bdrc.eprj3 import ProjectError, build_facts, write_facts
from bdrc.records import RecordError
from bdrc.report import build_report, write_report
from bdrc.rules import run_rules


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


def cmd_facts(args) -> int:
    facts = build_facts(args.project)
    out = Path(args.out) if args.out else Path("out") / "facts"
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
        params_display = f" --params {_display_path(params_path)}"
    runs, hits, loose_unknowns = run_rules(facts, params)
    drc = run_drc(args.project) if getattr(args, "drc", False) else None
    out = Path(args.out) if args.out else Path("out") / "review"
    input_display = _display_path(Path(args.project))
    command = f"python scripts/beyond_drc.py review {input_display}{params_display}"
    if drc is not None:
        command += " --drc"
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
    p_review.add_argument(
        "--drc",
        action="store_true",
        help="also run lceda-pro headless PCB/SCH DRC on a temp copy and record the result",
    )
    p_review.set_defaults(func=cmd_review)
    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (ProjectError, RecordError, OSError) as exc:
        _emit({"ok": False, "error": str(exc)})
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
