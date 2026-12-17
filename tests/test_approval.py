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

    def test_record_binds_exact_reviewed_bytes(self):
        args = ["record", "--bundle", str(EXAMPLES / "corrected"), "--plan-diff", str(PLAN_DIFF),
                "--reviewer", " Fictional change lead "]
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(args), 0)
        record = json.loads(out.getvalue())
        self.assertEqual(record, self.record)
        self.assertEqual(record["sha256"], {
            name: hashlib.sha256((EXAMPLES / "corrected" / name).read_bytes()).hexdigest()
            for name in REVIEWED
        })
        with tempfile.TemporaryDirectory() as temp:
            bundle = Path(temp) / "bundle"
            shutil.copytree(EXAMPLES / "corrected", bundle)
            path = bundle / "plan.json"
            path.write_bytes(path.read_bytes() + b"\n")
            report = verify(bundle, PLAN_DIFF, record)
            self.assertEqual(report["status"], "needs_reapproval")
            self.assertEqual([item["file"] for item in report["changed_files"]], ["plan.json"])

    def test_live_blocker_takes_precedence_over_changed_files(self):
        with tempfile.TemporaryDirectory() as temp:
            bundle = Path(temp) / "bundle"
            shutil.copytree(EXAMPLES / "live-blocker", bundle)
            path = bundle / "plan.json"
            path.write_bytes(path.read_bytes() + b"\n")
            report = verify(bundle, PLAN_DIFF, self.record)
            self.assertEqual(report["status"], "blocked")
            self.assertEqual([item["file"] for item in report["changed_files"]], ["plan.json"])
            self.assertEqual(len(report["readiness_blockers"]), 1)

    def test_rejects_invalid_records_and_blocked_approval(self):
        hashes = self.record["sha256"]
        for update in [
            {"schema_version": True}, {"schema_version": 2}, {"reviewer": 0}, {"reviewer": " "},
            {"sha256": []}, {"sha256": {}},
            {"sha256": {**hashes, "plan.json": 123}}, {"sha256": {**hashes, "plan.json": "bad"}},
        ]:
            with self.subTest(update=update), self.assertRaises(ValueError):
                verify(EXAMPLES / "corrected", PLAN_DIFF, {**self.record, **update})
        for reviewer in (None, "  "):
            with self.assertRaisesRegex(ValueError, "nonblank"):
                make_record(EXAMPLES / "corrected", PLAN_DIFF, reviewer)
        with self.assertRaisesRegex(ValueError, "readiness blockers"):
            make_record(EXAMPLES / "live-blocker", PLAN_DIFF, "Reviewer")

    def test_bad_validator_response_or_input_produces_no_success(self):
        for result, message in [
            (subprocess.CompletedProcess([], 2, "", "bad files"), "rejected"),
            (subprocess.CompletedProcess([], 0, '{"current_blockers":{}}', ""), "inconsistent"),
            (subprocess.CompletedProcess([], 0, '{"current_blockers":[],"status":"review_required"}', ""), "inconsistent"),
            (subprocess.CompletedProcess([], 0, '{"current_blockers":[],"status":"clear","readiness":{"after":"blocked"}}', ""),
             "inconsistent"),
            (subprocess.CompletedProcess([], 1, '{"current_blockers":[],"status":"clear","readiness":{"after":"ready_for_retry"}}', ""),
             "inconsistent"),
        ]:
            with self.subTest(message=message), patch("approval.subprocess.run", return_value=result):
                with self.assertRaisesRegex(ValueError, message):
                    inspect_bundle(EXAMPLES / "corrected", PLAN_DIFF)
        with tempfile.TemporaryDirectory() as folder:
            invalid = Path(folder) / "invalid.json"
            invalid.write_text('{"a":1,"a":2}')
            with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as error:
                self.assertEqual(main(["check", "--bundle", str(EXAMPLES / "corrected"),
                                       "--approval", str(invalid), "--plan-diff", str(PLAN_DIFF)]), 2)
            self.assertEqual(out.getvalue(), "")
            self.assertIn("duplicate JSON key", error.getvalue())
