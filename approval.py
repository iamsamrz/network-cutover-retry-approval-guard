"""Compare a reviewed retry bundle with its approval and current blockers."""

import argparse
import hashlib
from html import escape
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile


REVIEWED = ("plan.json", "planner-report.json", "check-rules.json")
LIVE = ("checks.json", "readiness-report.json")
EXIT_CODES = {"approved": 0, "needs_reapproval": 1, "blocked": 3}


def unique_keys(pairs):
    document = {}
    for key, value in pairs:
        if key in document:
            raise ValueError(f"duplicate JSON key: {key}")
        document[key] = value
    return document


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_keys)


def inspect_bundle(bundle, validator):
    files = {name: (bundle / name).read_bytes() for name in (*REVIEWED, *LIVE)}
    with tempfile.TemporaryDirectory() as temp:
        snapshot = Path(temp)
        for name, data in files.items():
            (snapshot / name).write_bytes(data)
        result = subprocess.run(
            [sys.executable, "-I", str(validator.resolve()), "--original", str(snapshot),
             "--revised", str(snapshot), "--format", "json"],
            cwd=snapshot, capture_output=True, text=True, timeout=30,
        )
    if result.returncode not in (0, 1):
        raise ValueError(f"Retry Plan Diff rejected the bundle: {result.stderr.strip()}")
    report = json.loads(result.stdout, object_pairs_hook=unique_keys)
    blockers = report["current_blockers"]
    if (not isinstance(blockers, list) or report["status"] != ("review_required" if blockers else "clear")
            or report["readiness"]["after"] != ("blocked" if blockers else "ready_for_retry")
            or result.returncode != int(bool(blockers))):
        raise ValueError("Retry Plan Diff returned inconsistent readiness results")
    return {name: hashlib.sha256(files[name]).hexdigest() for name in REVIEWED}, blockers


def make_record(bundle, validator, reviewer):
    if not isinstance(reviewer, str) or not reviewer.strip():
        raise ValueError("reviewer must be nonblank")
    hashes, blockers = inspect_bundle(bundle, validator)
    if blockers:
        raise ValueError("the reviewed bundle has readiness blockers")
    return {"schema_version": 1, "reviewer": reviewer.strip(), "sha256": hashes}


def verify(bundle, validator, record):
    if type(record["schema_version"]) is not int or record["schema_version"] != 1:
        raise ValueError("approval schema_version must be 1")
    reviewer, approved_hashes = record["reviewer"], record["sha256"]
    if not isinstance(reviewer, str) or not reviewer.strip():
        raise ValueError("approval reviewer must be nonblank")
    if (not isinstance(approved_hashes, dict) or approved_hashes.keys() != set(REVIEWED)
            or any(not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value)
                   for value in approved_hashes.values())):
        raise ValueError("approval must contain a SHA-256 hash for each reviewed file")
    current, blockers = inspect_bundle(bundle, validator)
    changed = [
        {"file": name, "approved_sha256": approved_hashes[name], "current_sha256": current[name]}
        for name in REVIEWED if approved_hashes[name] != current[name]
    ]
    status = "blocked" if blockers else "needs_reapproval" if changed else "approved"
    return {
        "status": status, "reviewer": reviewer, "changed_files": changed,
        "readiness_blockers": blockers,
    }


def markdown_text(value):
    return "".join("\\" + char if char in "\\`*_{}[]~|" else char
                   for char in escape(" ".join(value.split()), quote=False))


def markdown(report):
    labels = {"approved": "APPROVED", "needs_reapproval": "NEEDS REAPPROVAL", "blocked": "BLOCKED"}
    lines = [
        "# Cutover retry approval check", "", f"**{labels[report['status']]}**", "",
        f"- Reviewer on record: {markdown_text(report['reviewer'])}", "",
        "## Changed reviewed files", "",
    ]
    lines.extend([f"- `{item['file']}`" for item in report["changed_files"]] or ["None."])
    lines.extend(["", "## Current readiness blockers", ""])
    lines.extend([f"- {markdown_text(item['reason'])}" for item in report["readiness_blockers"]] or ["None."])
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    record = commands.add_parser("record", help="record the reviewed files for an approval")
    check = commands.add_parser("check", help="check an existing approval against a candidate bundle")
    for command in (record, check):
        command.add_argument("--bundle", type=Path, required=True)
        command.add_argument("--plan-diff", type=Path, required=True, help="trusted Retry Plan Diff v1.0.0 script")
    record.add_argument("--reviewer", required=True)
    check.add_argument("--approval", type=Path, required=True)
    check.add_argument("--format", choices=("json", "markdown"), default="markdown")
    args = parser.parse_args(argv)
    try:
        if args.command == "record":
            print(json.dumps(make_record(args.bundle, args.plan_diff, args.reviewer), indent=2))
            return 0
        report = verify(args.bundle, args.plan_diff, read_json(args.approval))
    except (OSError, ValueError, KeyError, TypeError, OverflowError, RecursionError,
            subprocess.TimeoutExpired) as exc:
        print(f"Invalid approval input: {exc}", file=sys.stderr)
        return 2
    print(markdown(report) if args.format == "markdown" else json.dumps(report, indent=2))
    return EXIT_CODES[report["status"]]


if __name__ == "__main__":
    sys.exit(main())
