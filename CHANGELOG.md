# Changelog

## A1 Stage 2: storage and missed-window recovery (2026-12-10, Agent: Claude, base `3919368`)
- Added the `fgnews/` package: slot arithmetic, durable atomic store, recovery planner with backoff, provider-gap and completeness reporting, deterministic derived rows, bounded idempotent collector with lock and time budget, monitoring, and a CLI. It reuses the unchanged legacy modules through `legacy_bridge.py`.
- Added `docs/A1_STORAGE_AND_RECOVERY.md`: guarantees, test map, data-branch vs release-asset comparison with storage estimates, runtime/cost notes, limitations.
- Added synthetic tests: `tests/test_fgnews_core.py`, `tests/test_fgnews_collector.py`, `tests/fg_fixtures.py`.
- Fixed during development: attempts are now stamped with the run clock, not the wall clock, so backoff is consistent under replay.
- No workflow, schedule, live collection or storage choice.

## A1 Stage 1: legacy acquisition import (2026-12-10, Agent: Claude, base `c71f430`)
- Imported 20 V0.5.2 collection files byte-identical into `legacy/v0_5_2/`, with a SHA-256 provenance manifest (`PROVENANCE.json`, `PROVENANCE.md`).
- Added `legacy/v0_5_2/run_legacy_tests.py`. Result: 35 original tests, 34 passed, 1 skipped (needs frozen blind forms that are excluded from this repository).
- Added `tools/check_repo_policy.py` and `tests/test_repo_policy.py`, which fail on archives, databases, extracts, evidence folders, label columns, scheduled workflows, private paths, oversized files and any edit to legacy files. Result: 9 tests passed, 0 violations.
- Extended `.gitignore` for raw archives, databases, retrieval outputs and holdout folders.
- No collection was activated, no workflow added, no scoring produced.

## Bootstrap (2026-12-10)
- Establish shared agent instructions, project requirements, architecture, decisions, roadmap and handoff.
- Preserve main pending review. No runtime implementation migrated or collection activated in this change.
