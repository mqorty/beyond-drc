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
from bdrc.describe import (
    apply_answers,
    apply_corrections,
    describe_facts,
    project_digest,
    validate_hypothesis,
    verify_confirmed,
    write_confirmed,
    write_corrected,
    write_describe,
)
from bdrc.intent import (
    analyze_params_provenance,
    build_intent,
    build_intent_plan,
    write_intent,
    write_intent_draft,
)
from bdrc.eprj3 import ProjectError, build_facts, write_facts
from bdrc.io_guard import ensure_output_safe
from bdrc.nl_correct import build_main_function_correction_doc
from bdrc.origins import (
    compare_observed_projection,
    normalize_declared_origins,
    verify_generated_requirements,
)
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


def _split_multi(values):
    out = []
    for raw in values or []:
        for part in str(raw).split(","):
            part = part.strip()
            if part and part not in out:
                out.append(part)
    return out


def cmd_describe(args) -> int:
    out = Path(args.out) if args.out else Path("out") / "describe"
    _ensure_out_outside_project(
        out, args.project, ("board_function.json", "board_function.md", "answers.template.json")
    )
    rules = _split_multi(getattr(args, "rule", None))
    nets = _split_multi(getattr(args, "net", None))
    if nets and not rules:
        raise ProjectError("--net 需与 --rule 同时使用（单项确认模式必须指定目标规则）")
    facts = build_facts(args.project)
    try:
        board_function = describe_facts(
            facts,
            input_display=_display_path(Path(args.project)),
            focus_rules=rules or None,
            target_nets=nets or None,
        )
    except ValueError as exc:
        raise ProjectError(str(exc))
    written = write_describe(board_function, out)
    scope = board_function.get("confirmation_scope")
    payload = {
        "ok": True,
        "out": _display_path(out),
        "files": [p.name for p in written],
        "headline": board_function["summary"]["headline"],
        "blocks": len(board_function["blocks"]),
        "questions": len(board_function["questions"]),
        "unknowns": len(board_function["unknowns"]),
    }
    if scope:
        payload["scope"] = {
            "mode": scope.get("mode"),
            "rules": scope.get("rules"),
            "target_nets": scope.get("target_nets"),
            "in_scope_blocks": scope.get("in_scope_blocks"),
            "out_of_scope_blocks": scope.get("out_of_scope_blocks"),
            "required_questions": scope.get("required_questions"),
            "skipped_questions": scope.get("skipped_questions"),
            "label": scope.get("label"),
            "partial": True,
            "whole_board_confirmed": False,
        }
    _emit(payload)
    return 0


def cmd_confirm(args) -> int:
    bf_path = Path(args.board_function)
    try:
        board_function = json.loads(bf_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ProjectError(f"{bf_path}: board_function 文件无法读取或不是合法 JSON ({exc})")
    try:
        validate_hypothesis(board_function)
    except ValueError as exc:
        raise ProjectError(f"{bf_path}: {exc}")
    out = Path(args.out) if args.out else (bf_path.parent if str(bf_path.parent) else Path("."))
    project_path = (board_function.get("project") or {}).get("path") or ""
    if project_path and Path(project_path).exists():
        _ensure_out_outside_project(
            out, project_path, ("board_function.confirmed.json", "board_function.confirmed.md")
        )
    ans_path = Path(args.answers)
    try:
        answers = json.loads(ans_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ProjectError(f"{ans_path}: answers 文件无法读取或不是合法 JSON ({exc})")
    try:
        confirmed = apply_answers(board_function, answers)
    except ValueError as exc:
        raise ProjectError(f"{ans_path}: {exc}")
    written = write_confirmed(confirmed, out)
    conf_scope = confirmed["confirmation"].get("scope")
    payload = {
        "ok": True,
        "out": _display_path(out),
        "files": [p.name for p in written],
        "status": confirmed["confirmation"]["status"],
        "mismatches": len(confirmed["confirmation"]["mismatches"]),
        "digest": confirmed["confirmation"]["digest"],
    }
    if conf_scope:
        payload["partial"] = True
        payload["scope"] = {
            "rules": conf_scope.get("rules"),
            "target_nets": conf_scope.get("target_nets"),
            "label": conf_scope.get("label"),
            "whole_board_confirmed": False,
        }
    _emit(payload)
    return 0


def cmd_parse_correction(args) -> int:
    bf_path = Path(args.board_function)
    try:
        board_function = json.loads(bf_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ProjectError(f"{bf_path}: board_function 文件无法读取或不是合法 JSON ({exc})")
    try:
        validate_hypothesis(board_function)
        result = build_main_function_correction_doc(board_function, args.text)
    except ValueError as exc:
        raise ProjectError(str(exc))
    doc = result["corrections_doc"]
    parsed = result["parsed"]
    written_path = None
    if args.out:
        out_path = Path(args.out)
        if out_path.exists() and out_path.is_dir():
            raise ProjectError(
                f"--out ({out_path}) 是目录：parse-correction 的 --out 需为 corrections JSON 文件路径"
            )
        project_path = (board_function.get("project") or {}).get("path") or args.project or ""
        if project_path and Path(project_path).exists():
            try:
                ensure_output_safe(project_path, out_path.parent, (out_path.name,))
            except ValueError as exc:
                raise ProjectError(f"--out ({out_path})：{exc}") from exc
        try:
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(
                json.dumps(doc, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8", newline="\n",
            )
        except OSError as exc:
            raise ProjectError(f"{out_path}: 无法写出更正 JSON ({exc})")
        written_path = out_path
    _emit(
        {
            "ok": True,
            "status": "correction_json_ready",
            "main_function": parsed["main_function"],
            "devices": parsed["devices"],
            "excluded_devices": parsed["excluded_devices"],
            "note": parsed["note"],
            "parsed": parsed,
            "corrections_doc": doc,
            "out": _display_path(written_path) if written_path else None,
        }
    )
    return 0


def cmd_correct(args) -> int:
    bf_path = Path(args.board_function)
    try:
        board_function = json.loads(bf_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ProjectError(f"{bf_path}: board_function 文件无法读取或不是合法 JSON ({exc})")
    out = Path(args.out) if args.out else (bf_path.parent / "corrected")
    project_path = (board_function.get("project") or {}).get("path") or ""
    if project_path and Path(project_path).exists():
        _ensure_out_outside_project(
            out,
            project_path,
            (
                "board_function.corrected.json",
                "board_function.corrected.md",
                "answers.corrected.template.json",
                "corrections.nl.json",
            ),
        )
    corr_path = None
    parsed_nl = None
    if getattr(args, "text", None) is not None:
        try:
            nl_result = build_main_function_correction_doc(board_function, args.text)
        except ValueError as exc:
            raise ProjectError(str(exc))
        corrections = nl_result["corrections_doc"]
        parsed_nl = nl_result["parsed"]
    else:
        corr_path = Path(args.corrections)
        try:
            corrections = json.loads(corr_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ProjectError(f"{corr_path}: corrections 文件无法读取或不是合法 JSON ({exc})")
    try:
        validate_hypothesis(board_function)
    except ValueError as exc:
        raise ProjectError(f"{bf_path}: {exc}")
    facts = build_facts(project_path or args.project)
    source_label = str(corr_path) if corr_path is not None else "--text"
    try:
        result = apply_corrections(board_function, corrections, facts)
    except ValueError as exc:
        raise ProjectError(f"{source_label}: {exc}")
    corrected = result["board_function"]
    written = write_corrected(corrected, out)
    extra_files = []
    generated_corr = None
    if parsed_nl is not None:
        generated_corr = out / "corrections.nl.json"
        try:
            generated_corr.write_text(
                json.dumps(corrections, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8", newline="\n",
            )
        except OSError as exc:
            raise ProjectError(f"{generated_corr}: 无法写出解析出的更正 JSON ({exc})")
        extra_files.append(generated_corr.name)
    main_info = corrected.get("main_function") or {}
    payload = {
        "ok": True,
        "out": _display_path(out),
        "files": [p.name for p in written] + extra_files,
        "corrections_source": "natural_language" if parsed_nl is not None else "file",
        "corrections_applied": len(corrected.get("corrections_applied") or []),
        "status": "unconfirmed_after_correction",
        "impact": result["impact"],
        "headline": corrected["summary"]["headline"],
        "main_function": main_info.get("label"),
        "main_function_source": main_info.get("source"),
        "carried_over_questions": [
            c.get("question") for c in corrected.get("carried_over_answers") or []
        ],
        "affected_questions": corrected.get("affected_questions") or [],
        "external_rails": corrected["summary"]["external_rails"],
        "unknown_rails": corrected["summary"].get("unknown_rails") or [],
    }
    if parsed_nl is not None:
        payload["corrections_json"] = _display_path(generated_corr)
        payload["nl_parsed"] = {
            "main_function": parsed_nl["main_function"],
            "devices": parsed_nl["devices"],
            "excluded_devices": parsed_nl["excluded_devices"],
            "note": parsed_nl["note"],
            "unparsed_clauses": parsed_nl["unparsed_clauses"],
            "warnings": parsed_nl["warnings"],
        }
    _emit(payload)
    return 0


def cmd_intent(args) -> int:
    bf_path = Path(args.board_function)
    try:
        board_function = json.loads(bf_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ProjectError(f"{bf_path}: board_function 文件无法读取或不是合法 JSON ({exc})")
    out = Path(args.out) if args.out else Path("out") / "intent"
    _ensure_out_outside_project(
        out,
        args.project,
        ("intent.draft.json", "intent.json", "intent.md", "intent.answers.template.json"),
    )
    facts = build_facts(args.project)
    try:
        verify_confirmed(board_function, facts)
    except ValueError as exc:
        raise ProjectError(f"{bf_path}: {exc}")
    requirements = None
    req_path = None
    if getattr(args, "requirements", None):
        req_path = Path(args.requirements)
        try:
            requirements = json.loads(req_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ProjectError(f"{req_path}: requirements 文件无法读取或不是合法 JSON ({exc})")
        if not isinstance(requirements, dict):
            raise ProjectError(
                f"{req_path}: --requirements 必须是 JSON 对象（不能是 null/数组/标量）；"
                "不声明独立要求时请省略该选项"
            )
    try:
        plan = build_intent_plan(facts, board_function, requirements=requirements)
    except ValueError as exc:
        raise ProjectError(f"{req_path or bf_path}: {exc}")
    if req_path is not None:
        plan["requirements_path"] = _display_path(req_path)
    if getattr(args, "answers", None):
        ans_path = Path(args.answers)
        try:
            answers = json.loads(ans_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ProjectError(f"{ans_path}: answers 文件无法读取或不是合法 JSON ({exc})")
        try:
            result = build_intent(facts, board_function, answers, plan=plan)
        except ValueError as exc:
            raise ProjectError(f"{ans_path}: {exc}")
        written = write_intent(result, out)
        _emit(
            {
                "ok": True,
                "out": _display_path(out),
                "files": [p.name for p in written],
                "questions": len(plan["questions"]),
                "answered": len(result["answered"]),
                "skipped": [item["id"] for item in result["skipped"]],
                "required_pullups": len(plan.get("required_pullups") or []),
                "observed_pullups": len(plan["derived_pullups"]),
                "requirement_origins": result["generated"].get("requirement_origins"),
                "requirements_digest": result["generated"].get("requirements_digest"),
                "requirements_change": result["generated"].get("requirements_change"),
                "sections": result["generated"]["sections"],
                "answers_digest": result["generated"]["answers_digest"],
            }
        )
        return 0
    written = write_intent_draft(plan, out)
    _emit(
        {
            "ok": True,
            "out": _display_path(out),
            "files": [p.name for p in written],
            "questions": len(plan["questions"]),
            "derived_pullups": len(plan["derived_pullups"]),
            "observed_pullups": len(plan["derived_pullups"]),
            "required_pullups": len(plan.get("required_pullups") or []),
            "requirements_digest": plan.get("requirements_digest"),
            "requirements_snapshot": plan.get("requirements_snapshot"),
            "question_kinds": sorted({q["kind"] for q in plan["questions"]}),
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
    binding = None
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
        binding = None
        if isinstance(params.get("_generated"), dict):
            try:
                binding = verify_generated_requirements(params)
            except ValueError as exc:
                raise ProjectError(f"{params_path}: {exc}")
        try:
            digest = hashlib.sha256(params_path.read_bytes()).hexdigest()
        except OSError as exc:
            raise ProjectError(f"{params_path}: 无法读取参数文件 ({exc})")
        params_display = f" --params {_quote(_display_path(params_path))}"
        provenance = analyze_params_provenance(params)
        params["_meta"] = {"path": _display_path(params_path), "sha256": digest}
        facts["_params_meta"] = {
            **params["_meta"],
            "provenance": provenance,
            "requirements_binding": binding,
        }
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
    board_function = None
    bf_display = ""
    if getattr(args, "board_function", None):
        bf_path = Path(args.board_function)
        try:
            board_function = json.loads(bf_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ProjectError(f"{bf_path}: board_function 文件无法读取或不是合法 JSON ({exc})")
        try:
            verify_confirmed(board_function, facts)
        except ValueError as exc:
            raise ProjectError(f"{bf_path}: {exc}")
        try:
            bf_digest = hashlib.sha256(bf_path.read_bytes()).hexdigest()
        except OSError as exc:
            raise ProjectError(f"{bf_path}: 无法读取功能假设文件 ({exc})")
        bf_display = f" --board-function {_quote(_display_path(bf_path))}"
        facts["_board_function_meta"] = {
            "path": _display_path(bf_path),
            "sha256": bf_digest,
            "confirmation_digest": board_function["confirmation"]["digest"],
            "status": board_function["confirmation"]["status"],
        }
    if (
        board_function is not None
        and (board_function.get("confirmation") or {}).get("status") == "revised"
    ):
        unresolved = (board_function.get("confirmation") or {}).get("unresolved_blocks") or []
        if params is not None:
            raise ProjectError(
                "功能假设已答复但尚未达成一致（status=revised，未解决块："
                f"{', '.join(unresolved) or '见 mismatches'}）：旧假设生成的 --params 意图不得继续生效；"
                "请先运行 correct 提交结构化更正并重新 confirm，再重新生成 intent"
            )
        if getattr(args, "datasheet", None):
            # datasheet facts alone do not depend on disputed structural blocks;
            # keep them allowed so evidence checks can continue.
            pass
    compare_observed = bool(getattr(args, "compare_observed", False))
    current_digest = project_digest(facts)
    params_for_rules = params
    if compare_observed:
        if params is None:
            raise ProjectError(
                "--compare-observed 需要同时提供 --params（旧工程纯 observed 上拉观察意图）："
                "未提供对比文件时不能进入比较模式"
            )
        try:
            projected, compare_info = compare_observed_projection(params)
        except ValueError as exc:
            raise ProjectError(f"{params_path}: {exc}")
        generated_meta = (
            params.get("_generated") if isinstance(params.get("_generated"), dict) else {}
        )
        facts["_compare_observed"] = {
            "previous_project_digest": generated_meta.get("project_digest"),
            "current_project_digest": current_digest,
            **compare_info,
        }
        params_for_rules = projected
    if params is not None and isinstance(params.get("_generated"), dict):
        generated = params["_generated"]
        if not compare_observed and generated.get("project_digest") != current_digest:
            raise ProjectError(
                "params 是由另一个工程版本生成的 intent（project digest 不一致）："
                "请针对当前工程重新运行 intent（独立规格用 --requirements 重新合并）；"
                "如仅需查看旧工程观察在本次工程中的漂移，可加 --compare-observed（仅纯 observed）"
            )
        if board_function is not None and generated.get("board_function_confirmation_digest") != board_function["confirmation"]["digest"]:
            raise ProjectError(
                "params 是由另一个功能假设确认生成的 intent（confirmation digest 不一致）："
                "请基于当前的 board_function.confirmed.json 重新运行 intent，并使用其生成的 intent.json"
            )
    review_scope = None
    only_rules = None
    if isinstance(board_function, dict):
        candidate_scope = board_function.get("confirmation_scope")
        if isinstance(candidate_scope, dict) and candidate_scope.get("mode") == "rule_focus":
            review_scope = candidate_scope
            only_rules = list(candidate_scope.get("rules") or [])
    all_violations = bool(getattr(args, "drc_all_violations", False))
    drc = run_drc(args.project, all_violations=all_violations) if getattr(args, "drc", False) else None
    runs, hits, loose_unknowns = run_rules(facts, params_for_rules, only_rules=only_rules)
    apply_netlist_gate(hits, loose_unknowns, drc)
    input_display = _display_path(Path(args.project))
    out_display = _display_path(out)
    command = (
        f"python scripts/beyond_drc.py review {_quote(input_display)}"
        f"{params_display}{datasheet_display}{bf_display} --out {_quote(out_display)}"
    )
    if compare_observed and params is not None and isinstance(params.get("_generated"), dict):
        command += " --compare-observed"
    if drc is not None:
        command += " --drc"
        if all_violations:
            command += " --drc-all-violations"
    report = build_report(
        facts, runs, hits, loose_unknowns, input_display, command, drc=drc,
        board_function=board_function,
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
    req = report["summary"].get("requirements") or {}
    payload["requirements"] = {
        "required_declared": req.get("required_declared", 0),
        "required_assessed": req.get("required_assessed", 0),
        "required_satisfied": req.get("required_satisfied", 0),
        "required_violated": req.get("required_violated", 0),
        "required_unverified": req.get("required_unverified", 0),
        "observed_declarations": req.get("observed_declarations", 0),
        "observed_drift": len(req.get("observed_drift") or []),
    }
    if binding is not None:
        payload["requirements_binding"] = {
            "bound": binding.get("bound"),
            "verified": binding.get("verified"),
            "removed": binding.get("removed", []),
            "changed": binding.get("changed", []),
            "added": binding.get("added", []),
        }
    if compare_observed and isinstance(facts.get("_compare_observed"), dict):
        payload["comparison"] = {
            "mode": facts["_compare_observed"].get("mode"),
            "ignored_sections": (facts["_compare_observed"].get("projection") or {}).get(
                "ignored_sections", []
            ),
        }
    if review_scope:
        payload["partial"] = True
        payload["scope"] = {
            "rules": review_scope.get("rules"),
            "target_nets": review_scope.get("target_nets"),
            "label": review_scope.get("label"),
            "whole_board_confirmed": False,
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

    p_desc = sub.add_parser(
        "describe", help="infer what the board does from the project and list confirmation questions"
    )
    p_desc.add_argument("project", help=".eprj3 folder or index file")
    p_desc.add_argument(
        "--rule", action="append",
        help="single-item focus: target rule id(s) such as R-004 (repeatable or comma-separated); "
             "only related blocks/questions are included in confirmation_scope",
    )
    p_desc.add_argument(
        "--net", action="append",
        help="with --rule: target net or DESIGNATOR.PIN / pin name for a focused check "
             "(e.g. NRST or U1.NRST); recorded as target facts in confirmation_scope",
    )
    p_desc.add_argument("--out", help="output directory (default: out/describe)")
    p_desc.set_defaults(func=cmd_describe)

    p_conf = sub.add_parser(
        "confirm", help="record the user's answers and write a confirmed board_function"
    )
    p_conf.add_argument("board_function", help="board_function.json produced by describe")
    p_conf.add_argument("--answers", required=True, help="answers JSON (see answers.template.json)")
    p_conf.add_argument("--out", help="output directory (default: next to the board_function file)")
    p_conf.set_defaults(func=cmd_confirm)

    p_parse_corr = sub.add_parser(
        "parse-correction",
        help="parse a natural-language main-function correction into corrections JSON (without applying)",
    )
    p_parse_corr.add_argument(
        "board_function", help="board_function.confirmed.json with status=revised"
    )
    p_parse_corr.add_argument(
        "--text", required=True,
        help="user's original words, e.g. 这是一块模拟信号调理板，U8 仅负责供电",
    )
    p_parse_corr.add_argument("project", nargs="?", help="project path (optional; normally in board_function)")
    p_parse_corr.add_argument(
        "--out", help="optional file path to write the generated corrections JSON (stdout always includes it)"
    )
    p_parse_corr.set_defaults(func=cmd_parse_correction)

    p_correct = sub.add_parser(
        "correct",
        help="apply corrections to a revised confirmation and write an unconfirmed corrected hypothesis",
    )
    p_correct.add_argument("board_function", help="board_function.confirmed.json with status=revised")
    corr_group = p_correct.add_mutually_exclusive_group(required=True)
    corr_group.add_argument(
        "--corrections",
        help="corrections JSON with user quote, structured target/value and source",
    )
    corr_group.add_argument(
        "--text",
        help="natural-language main-function correction (parsed directly into corrections JSON and applied; "
             "the generated JSON is saved as corrections.nl.json)",
    )
    p_correct.add_argument("project", nargs="?", help="project path (optional; normally in board_function)")
    p_correct.add_argument("--out", help="output directory (default: next to the board_function file /corrected)")
    p_correct.set_defaults(func=cmd_correct)

    p_intent = sub.add_parser(
        "intent",
        help="turn a confirmed board_function into --params intent (draft+questions, then answers -> intent.json)",
    )
    p_intent.add_argument("project", help=".eprj3 folder or index file")
    p_intent.add_argument("--board-function", required=True, help="confirmed board_function JSON")
    p_intent.add_argument(
        "--answers",
        help="answers JSON (see intent.answers.template.json); omit to write the draft and template",
    )
    p_intent.add_argument(
        "--requirements",
        help="optional independent requirements JSON (required pullups with quote/source); merged as origin=required",
    )
    p_intent.add_argument("--out", help="output directory (default: out/intent)")
    p_intent.set_defaults(func=cmd_intent)

    p_review = sub.add_parser("review", help="run rules and write report.json / report.md")
    p_review.add_argument("project", help=".eprj3 folder or index file")
    p_review.add_argument("--out", help="output directory (default: out/review)")
    p_review.add_argument("--params", help="optional design-intent JSON file (e.g. declared pull-ups)")
    p_review.add_argument(
        "--compare-observed",
        action="store_true",
        help="allow a pure-observed intent generated for another project version to be compared "
             "(observed drift listing only; required entries still rejected)",
    )
    p_review.add_argument("--datasheet", help="optional datasheet_facts JSON file with traceable device parameters")
    p_review.add_argument(
        "--board-function",
        help="confirmed board_function JSON from describe + confirm (checked before review)",
    )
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
