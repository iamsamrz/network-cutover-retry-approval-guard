import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from approval import REVIEWED, inspect_bundle, main, make_record, read_json, verify

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
PLAN_DIFF = Path(os.environ.get("RETRY_PLAN_DIFF", ROOT.parent / "network-cutover-retry-plan-diff/plan_diff.py"))


class ApprovalTests(unittest.TestCase):
    def setUp(self):
        self.record = read_json(EXAMPLES / "approval.json")

    def test_three_verdicts_in_both_formats(self):
        for case, code, status, label, changed, blockers in [
            ("corrected", 0, "approved", "APPROVED", [], []),
            ("missing-optics", 1, "needs_reapproval", "NEEDS REAPPROVAL", ["check-rules.json"], []),
            ("live-blocker", 3, "blocked", "BLOCKED", [], ["check_unresolved"]),
        ]:
            with self.subTest(case=case):
                args = ["check", "--bundle", str(EXAMPLES / case), "--plan-diff", str(PLAN_DIFF),
                        "--approval", str(EXAMPLES / "approval.json")]
                result = subprocess.run([sys.executable, str(ROOT / "approval.py"), *args],
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, code, result.stderr)
                self.assertIn(f"**{label}**", result.stdout)
                for fmt in ("json", "markdown"):
                    with contextlib.redirect_stdout(io.StringIO()) as out:
                        self.assertEqual(main([*args, "--format", fmt]), code)
                    if fmt == "markdown":
                        self.assertEqual(result.stdout, out.getvalue())
                    else:
                        report = json.loads(out.getvalue())
                        self.assertEqual(report["status"], status)
                        self.assertEqual([entry["file"] for entry in report["changed_files"]], changed)
                        self.assertEqual([entry["code"] for entry in report["readiness_blockers"]], blockers)
                        if blockers:
                            self.assertEqual(report["readiness_blockers"][0]["check"], "Site B replacement optics")
