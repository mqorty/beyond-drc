"""Build a whitelist release ZIP for the beyond-drc Agent Skill.

Usage:
    python tools/build_release.py [--out dist/beyond-drc-<version>.zip]

Only files needed to run the skill are included: SKILL.md, README.md, LICENSE,
scripts/, references/, examples/. Repository-level assets (tests/, docs/,
tools/, .git/, out/, .workbuddy/) are excluded on purpose. Archive entry
timestamps are fixed so repeated builds are byte-identical.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOP = "beyond-drc"
FIXED_TIME = (2026, 12, 17, 0, 0, 0)

INCLUDE_FILES = ("SKILL.md", "README.md", "LICENSE")
INCLUDE_DIRS = ("scripts", "references", "examples")
# The public demo fixture lives under tests/fixtures in the repository but is
# bundled into examples/public-case in the release so reproduce.py works from
# an extracted release ZIP without shipping tests/ itself.
BUNDLED_FIXTURE = "tests/fixtures/AD5941-EIS"
BUNDLED_FIXTURE_TARGET = "examples/public-case/AD5941-EIS"
EXCLUDED_SUFFIXES = (".pyc", ".pyo")


def version() -> str:
    text = (ROOT / "scripts" / "bdrc" / "__init__.py").read_text(encoding="utf-8")
    match = re.search(r'__version__\s*=\s*"([^"]+)"', text)
    if not match:
        raise SystemExit("cannot read version from scripts/bdrc/__init__.py")
    return match.group(1)


def release_entries() -> list:
    """Return sorted (source_path, archive_relative_path) pairs."""
    entries = []
    for name in INCLUDE_FILES:
        path = ROOT / name
        if not path.is_file():
            raise SystemExit(f"missing required release file: {name}")
        entries.append((path, name))
    for dirname in INCLUDE_DIRS:
        base = ROOT / dirname
        if not base.is_dir():
            raise SystemExit(f"missing required release directory: {dirname}")
        for path in sorted(base.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(ROOT)
            if "__pycache__" in rel.parts or path.suffix in EXCLUDED_SUFFIXES:
                continue
            entries.append((path, rel.as_posix()))
    fixture = ROOT / BUNDLED_FIXTURE
    if not fixture.is_dir():
        raise SystemExit(f"missing public fixture: {BUNDLED_FIXTURE}")
    for path in sorted(fixture.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(fixture).as_posix()
        entries.append((path, f"{BUNDLED_FIXTURE_TARGET}/{rel}"))
    return sorted(entries, key=lambda item: item[1])


def release_paths() -> list:
    return [path for path, _ in release_entries()]


def build(out_path: Path) -> dict:
    entries = []
    for path, rel in release_entries():
        data = path.read_bytes()
        entries.append((f"{TOP}/{rel}", data))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in sorted(entries):
            info = zipfile.ZipInfo(name, date_time=FIXED_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zf.writestr(info, data)
    digest = hashlib.sha256(out_path.read_bytes()).hexdigest()
    return {
        "ok": True,
        "out": out_path.as_posix(),
        "version": version(),
        "files": [name for name, _ in sorted(entries)],
        "count": len(entries),
        "bytes": out_path.stat().st_size,
        "sha256": digest,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", help="output zip path (default: dist/beyond-drc-<version>.zip)")
    args = parser.parse_args(argv)
    out = Path(args.out) if args.out else ROOT / "dist" / f"beyond-drc-{version()}.zip"
    result = build(out)
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
