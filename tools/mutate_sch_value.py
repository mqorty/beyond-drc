"""Create a mutated copy of an .eprj3 project by changing one schematic Value.

Usage:
    python tools/mutate_sch_value.py <src_project_dir> <dst_dir> --designator R2 --value 100k

The destination folder must not exist. Only the instance Value attribute on
the schematic page is rewritten, leaving the netlist unchanged (so DRC/ERC
remains green). A mutation.json log is written into the destination folder.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from bdrc.eprj3 import load_project  # noqa: E402
from bdrc.records import read_documents  # noqa: E402


def _rewrite_line(line: str, record: dict, attrs: dict) -> str:
    body = json.dumps(record, ensure_ascii=False, separators=(",", ":"))
    attr_text = json.dumps(attrs, ensure_ascii=False, separators=(",", ":"))
    return f"{body}||{attr_text}|"


def _mutate_pcb_value(target: Path, rel: str, designator: str, new_value: str, changes: list):
    docs = read_documents(target)
    lines = target.read_text(encoding="utf-8").splitlines()
    changed = False
    for doc in docs:
        if doc.doc_type != "PCB":
            continue
        cid = None
        for item in doc.items:
            if (
                item.record.get("type") == "ATTR"
                and item.attrs.get("key") == "Designator"
                and item.attrs.get("value") == designator
            ):
                cid = item.attrs.get("parentId")
        if cid is None:
            continue
        for item in doc.items:
            if item.record.get("type") == "COMPONENT" and item.record.get("id") == cid:
                new_attrs = json.loads(json.dumps(item.attrs))
                inst = new_attrs.get("attrs")
                if not isinstance(inst, dict):
                    inst = {}
                    new_attrs["attrs"] = inst
                inst["Value"] = new_value
                idx = item.line - 1
                lines[idx] = _rewrite_line(lines[idx], item.record, new_attrs)
                changes.append({"file": rel, "line": item.line, "old": None, "new": new_value, "where": "pcb_instance"})
                changed = True
    if changed:
        target.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def mutate(src: Path, dst: Path, designator: str, new_value: str) -> dict:
    project = load_project(src)
    if dst.exists():
        raise SystemExit(f"destination already exists: {dst}")
    shutil.copytree(project.root, dst, ignore=shutil.ignore_patterns(".git", "__pycache__"))

    changes = []
    old_values = []
    for sheet in project.sheets:
        rel = sheet["path"]
        target = dst / rel
        if not target.is_file():
            continue
        docs = read_documents(target)
        lines = target.read_text(encoding="utf-8").splitlines()
        for doc in docs:
            if doc.doc_type != "SCH_PAGE":
                continue
            cid = None
            attr_lines = []
            for item in doc.items:
                if item.record.get("type") == "COMPONENT":
                    continue
                if item.record.get("type") == "ATTR":
                    if item.attrs.get("key") == "Designator" and item.attrs.get("value") == designator:
                        cid = item.attrs.get("parentId")
            if cid is None:
                continue
            for item in doc.items:
                if item.record.get("type") != "ATTR":
                    continue
                if item.attrs.get("parentId") == cid and item.attrs.get("key") == "Value":
                    attr_lines.append(item)
            for item in attr_lines:
                old_values.append(item.attrs.get("value"))
                new_attrs = dict(item.attrs)
                new_attrs["value"] = new_value
                idx = item.line - 1
                lines[idx] = _rewrite_line(lines[idx], item.record, new_attrs)
                changes.append({"file": rel, "line": item.line, "old": item.attrs.get("value"), "new": new_value})
        if changes:
            target.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")

    for pcb in project.pcbs:
        pcb_path = dst / pcb["path"]
        if pcb_path.is_file():
            _mutate_pcb_value(pcb_path, pcb["path"], designator, new_value, changes)

    if not changes:
        raise SystemExit(f"no Value attribute found for designator {designator}")

    log = {
        "source": str(project.root),
        "designator": designator,
        "attribute": "Value",
        "old": sorted(set(old_values)),
        "new": new_value,
        "changes": changes,
    }
    (dst / "mutation.json").write_text(json.dumps(log, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return log


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("src")
    parser.add_argument("dst")
    parser.add_argument("--designator", required=True)
    parser.add_argument("--value", required=True)
    args = parser.parse_args(argv)
    log = mutate(Path(args.src), Path(args.dst), args.designator, args.value)
    print(json.dumps({"ok": True, "changes": len(log["changes"]), "old": log["old"], "new": log["new"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
