# Network Cutover Retry Approval Guard

[![Tests](https://github.com/iamsamrz/network-cutover-retry-approval-guard/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/iamsamrz/network-cutover-retry-approval-guard/actions/workflows/tests.yml)
[![Latest release](https://img.shields.io/github/v/release/iamsamrz/network-cutover-retry-approval-guard)](https://github.com/iamsamrz/network-cutover-retry-approval-guard/releases/latest)
[![MIT license](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.9%2B-blue)](#quick-start)
[![Coverage](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fiamsamrz%2Fnetwork-cutover-retry-approval-guard%2Fcoverage-badge%2Fcoverage-badge.json)](https://github.com/iamsamrz/network-cutover-retry-approval-guard/actions/workflows/tests.yml)

Check whether a network cutover retry still matches its reviewed plan and has cleared its current readiness blockers. The offline CLI compares exact file hashes and exports a Markdown review or JSON verdict.

## Quick start

Use Python 3.9 or later. From the repo root, fetch the tested Retry Plan Diff release in a sibling directory.

```sh
git clone --branch v1.0.0 --depth 1 https://github.com/iamsamrz/network-cutover-retry-plan-diff.git ../network-cutover-retry-plan-diff
python3 approval.py check --bundle examples/corrected \
  --plan-diff ../network-cutover-retry-plan-diff/plan_diff.py \
  --approval examples/approval.json --format markdown
```

The fictional two-site retry has a reviewed, corrected window and two replacement optics checks. Switch the bundle and pass `--format json` to inspect the machine-readable verdict.

| Bundle | Result | Exit |
| --- | --- | --- |
| `examples/corrected` | **APPROVED**. The reviewed files match and there are no active blockers. | 0 |
| `examples/missing-optics` | **NEEDS REAPPROVAL**. Site B’s optics check was removed, changing the reviewed check rules. | 1 |
| `examples/live-blocker` | **BLOCKED**. The reviewed files match, but Site B’s current optics observation is missing. | 3 |
| Invalid input | Error on stderr | 2 |

## Record and verify an approval

Use your existing review process to approve the exact bundle. A trusted reviewer or workflow can then record it.

```sh
python3 approval.py record --bundle examples/corrected \
  --plan-diff ../network-cutover-retry-plan-diff/plan_diff.py \
  --reviewer "Fictional change lead" > approval.json
```

The record holds SHA-256 hashes of `plan.json`, `planner-report.json`, and `check-rules.json`. Refresh the bundle’s `checks.json` and `readiness-report.json` from trusted current observations before checking it. These two reports can change between review and execution. The guard snapshots the five files and uses Retry Plan Diff to validate their consistency. A current blocker takes precedence over a hash mismatch, and the verdict shows both when present.

Keep approval records and the tools that generate readiness evidence in your trusted review workflow. For GitHub Actions, load the approval record from a protected source and run the guard against the candidate bundle with the trusted script versions. The reviewer field records the identity supplied by that workflow. The file hashes bind the record to reviewed bytes.

CI replays all three examples from pinned v1.0.0 upstream releases. See the [changelog](CHANGELOG.md) and [contribution guide](CONTRIBUTING.md).
