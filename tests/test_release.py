import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "scripts"))

import build_release  # noqa: E402
from bdrc import __version__  # noqa: E402


class ReleasePackageTests(unittest.TestCase):
    def test_whitelist_includes_runtime_and_excludes_repo_assets(self):
        entries = build_release.release_entries()
        rels = [rel for _, rel in entries]
        for required in (
            "SKILL.md",
            "README.md",
            "LICENSE",
            "scripts/beyond_drc.py",
            "scripts/bdrc/rules.py",
            "references/output-contract.md",
            "examples/public-case/intent.json",
            "examples/public-case/expected.json",
            "examples/public-case/reproduce.py",
            "examples/public-case/AD5941-EIS/AD5941-EIS.eprj3",
            "examples/agent-walkthrough.md",
        ):
            self.assertIn(required, rels)
        for rel in rels:
            self.assertFalse(rel.startswith(("tools/", "tests/", "docs/", "out/", ".git")), rel)
            self.assertNotIn("__pycache__", rel)
            self.assertFalse(rel.endswith((".pyc", ".pyo")), rel)

    def test_zip_is_deterministic_and_has_no_forbidden_entries(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = Path(tmp) / "a.zip"
            second = Path(tmp) / "b.zip"
            result = build_release.build(first)
            build_release.build(second)
            self.assertTrue(result["ok"])
            self.assertEqual(first.read_bytes(), second.read_bytes())
            names = zipfile.ZipFile(first).namelist()
            self.assertTrue(all(name.startswith("beyond-drc/") for name in names))
            self.assertFalse(any("/tools/" in name or "/tests/" in name or "/docs/" in name for name in names))
            self.assertIn("beyond-drc/SKILL.md", names)
            self.assertIn("beyond-drc/scripts/bdrc/report.py", names)
            self.assertIn("beyond-drc/scripts/bdrc/schema.py", names)
            self.assertIn("beyond-drc/scripts/bdrc/interval.py", names)
            self.assertIn("beyond-drc/scripts/template_facts.py", names)
            self.assertIn("beyond-drc/scripts/bdrc/io_guard.py", names)
            self.assertIn("beyond-drc/scripts/bdrc/describe.py", names)
            self.assertIn("beyond-drc/scripts/bdrc/intent.py", names)
            self.assertIn("beyond-drc/scripts/bdrc/routing.py", names)
            self.assertIn("beyond-drc/scripts/bdrc/topology.py", names)
            self.assertIn("beyond-drc/scripts/bdrc/meander.py", names)
            self.assertIn("beyond-drc/scripts/bdrc/corner.py", names)
            self.assertIn("beyond-drc/references/rules.md", names)
            self.assertIn("beyond-drc/examples/public-case/AD5941-EIS/AD5941-EIS.eprj3", names)

    def test_cli_builds_zip_and_reports_sha256(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "release.zip"
            proc = subprocess.run(
                [sys.executable, str(ROOT / "tools" / "build_release.py"), "--out", str(out)],
                cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(proc.stdout.strip().splitlines()[-1])
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["version"], __version__)
            self.assertTrue(out.is_file())
            self.assertEqual(len(payload["sha256"]), 64)


if __name__ == "__main__":
    unittest.main()
