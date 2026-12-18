# Changelog

## A1 Stage 3E.3: offline validation gate (Agent: ChatGPT)
- Added branch-only, network-isolated regression check and pre-cloud gate documentation; no live collection or schedule.
- Actual full suite run status pending; previous 64 local tests used a partial checkout.
- Stage 3A–3E.2 research modules and source manifest are documented in docs/A1_STAGE3*.md; no official scoring.

## A1 Stage 2: storage and missed-window recovery (2026-12-10, Agent: Claude, base `3919368`)
- Added the `fgnews/` package: slot arithmetic, durable atomic store, recovery planner with backoff, provider-gap and completeness reporting, deterministic derived rows, bounded idempotent collector with lock and time budget, monitoring, and a CLI. It reuses the unchanged legacy modules through `legacy_bridge.py`.
- Added `docs/A1_STORAGE_AND_RECOVERY.md`: guarantees, test map, data-branch vs release-asset comparison with storage estimates, runtime/cost notes, limitations.
- Added synthetic tests: `tests/test_fgnews_core.py`, `tests/test_fgnews_collector.py`, `tests/fg_fixtures.py`.
- Fixed during development: attempts are now stamped with the run clock, not the wall clock, so backoff is consistent under replay.
- No workflow, schedule, live collection or storage choice.
- Revision for ChatGPT review at `da40130`:
  - fail-closed completeness and reads (payload checksum, gzip, schema, row count; malformed manifests);
  - empty or malformed archives rejected (`rows_nonweb` vs `rows_malformed`);
  - repair-without-overwrite with quarantine;
  - persistent epoch, unresolved inventory and explicit `recover-range`;
  - newest-first execution and policy validation;
  - metadata-only audit of verified slots, with sticky `review_required` and `resolve-review`;
  - `fcntl` single-writer lock (real two-process test);
  - interruption tests.
  - Repository tests: 58 pass on Python 3.11, 3.12 and 3.13.

## A1 Stage 1: legacy acquisition import (2026-12-10, Agent: Claude, base `c71f430`)
- Imported 20 V0.5.2 collection files byte-identical into `legacy/v0_5_2/`, with a SHA-256 provenance manifest (`PROVENANCE.json`, `PROVENANCE.md`).
- Added `legacy/v0_5_2/run_legacy_tests.py`. Result: 35 original tests, 34 passed, 1 skipped (needs frozen blind forms that are excluded from this repository).
- Added `tools/check_repo_policy.py` and `tests/test_repo_policy.py`, which fail on archives, databases, extracts, evidence folders, label columns, scheduled workflows, private paths, oversized files and any edit to legacy files. Result: 9 tests passed, 0 violations.
- Extended `.gitignore` for raw archives, databases, retrieval outputs and holdout folders.
- No collection was activated, no workflow added, no scoring produced.

## Bootstrap (2026-12-10)
- Establish shared agent instructions, project requirements, architecture, decisions, roadmap and handoff.
- Preserve main pending review. No runtime implementation migrated or collection activated in this change.

## Two-hour provisional counts (ChatGPT Codex)

Base aa9d16cebcce1195c4c02ed1965861af0b8a3364. The optional A1 job reuses the existing GDELT archive verifier and daily URL deduplication. Only Chicago-day counts go to collector-intraday/current.json (provisional_news_activity schema 1). No changes to collector-data. Inspect the branch history for previous snapshots. Contiguous intervals only, with a 30-minute provider lag allowance. Before enabling FG_INTRADAY=1 as a repository variable, check one synthetic run locally with python -m unittest discover -s tests -p test_intraday.py and review download cost. Each run replays the elapsed day. Live runtime, quota and provider availability are unverified. No publication enabled by this change alone.

## Hourly provisional collection proposal (ChatGPT Codex)

Base 5adb103b6eef8c7a2b914081163dd21db2b268ac. Request a verified Chicago-day snapshot at minute 47 each hour instead of every other hour. Owner review required before merge. Keep the existing FG_INTRADAY gate, concurrency group, provider settling delay, and contiguous-coverage checks. The schedule check permits only this specific hourly trigger for the intraday workflow. Data source and schema stay unchanged. Each run replays elapsed public GDELT archives, so expect roughly twice the scheduled attempts and potentially twice the downloads. A delayed run or missing interval can still leave gaps. No guarantee of publication by a particular time. Verify with python -m unittest discover -s tests and python tools/check_repo_policy.py. Inspect collector-intraday/current.json after rollout. No live job was manually triggered.

## Retry provisional publication after transient Git failures

ChatGPT, base aa400b5ac05b4c72786d51768372a0e7c27e1527. The hourly publisher now requires the existing collector-intraday branch. It retries fetch and ordinary fast-forward push up to four attempts, waiting 5, 15 and 30 seconds. A failed fetch stops before collection. Never replace remote history. If the branch is intentionally removed, restore it separately before running this job. The approved schedule, gate and public GDELT aggregate format stay unchanged.

Run python -m unittest discover -s tests and python tools/check_repo_policy.py. The retry tests simulate transient and exhausted failures with local shell functions. Real GitHub outages and scheduler delays can still leave gaps. Check the next scheduled run and verify that current.json advances.
