# Changelog

## A1 Stage 1: legacy acquisition import (2026-12-10, Agent: Claude, base `c71f430`)
- Imported 20 V0.5.2 collection files byte-identical into `legacy/v0_5_2/`, with a SHA-256 provenance manifest (`PROVENANCE.json`, `PROVENANCE.md`).
- Added `legacy/v0_5_2/run_legacy_tests.py`. Result: 35 original tests, 34 passed, 1 skipped (needs frozen blind forms that are excluded from this repository).
- Added `tools/check_repo_policy.py` and `tests/test_repo_policy.py`, which fail on archives, databases, extracts, evidence folders, label columns, scheduled workflows, private paths, oversized files and any edit to legacy files. Result: 9 tests passed, 0 violations.
- Extended `.gitignore` for raw archives, databases, retrieval outputs and holdout folders.
- No collection was activated, no workflow added, no scoring produced.

## Bootstrap (2026-12-10)
- Establish shared agent instructions, project requirements, architecture, decisions, roadmap and handoff.
- Preserve main pending review. No runtime implementation migrated or collection activated in this change.
