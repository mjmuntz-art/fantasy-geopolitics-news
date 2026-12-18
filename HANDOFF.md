# Current handoff

**Status:** A1 Stage 1 is merged (PR #4). Stage 2 (storage and recovery) merged (PR #5). Stage 3 research pipeline and safeguards are in open PR #6; offline full-repository validation is pending. See `docs/A1_STORAGE_AND_RECOVERY.md`. The approved direction is Architecture D with the safeguards in REVIEW_RECONCILIATION.md. A2 V0.6.2.1 is maintained separately by ChatGPT. Original evidence and frozen labels remain offline and private.

**Track A1 plan:** issue #2, approved by Mike 2026-12-10.
1. Legacy acquisition import — merged (PR #4).
2. Storage and missed-window recovery — merged; additional fixes in PR #6. Initial estimate: all-article rows are ~14–17 MB/day (~2 GB/semester), too large for a Git data branch. The provisional hybrid is manifests and aggregates on `collector-data`, plus weekly release-asset bundles; it needs live Stage 4 numbers. Compare a narrowly scoped `collector-data` branch (approved in principle as an exception to PR-only writes, for manifests and compact derived data only) against release assets. Measure growth, recovery, limits and cost before choosing.
3. Architecture D screening and story clustering, with GeoNames attribution.
4. Manual-only `workflow_dispatch` workflow for live smoke tests.

**Constraints:**
- No general software license yet; preserve third-party licenses and attributions.
- No scheduled workflows, merges, official scoring or website without Mike's approval.
- Claude's sandbox cannot reach the GDELT host. Live checks use the Stage 4 manual workflow after owner approval.
- REVIEW_RECONCILIATION.md is to be folded into the primary documents in a later docs PR.

**How to test:**
- `python3 legacy/v0_5_2/run_legacy_tests.py`
- `python3 -m unittest discover -s tests` (policy guard and fgnews tests)
- `python3 -m fgnews status --data <dir>` / `python3 -m fgnews completeness --data <dir> START END`
- `python3 tools/check_repo_policy.py`

**For each task:** read AGENTS.md, confirm the branch and base commit, state the scope in an issue or PR, and update this handoff. Report measured results and blockers. No paid dependencies, private information or publisher article bodies.

## Current checkpoint — Stage 3E.3

PR #6 includes Stage 3A–3E.2; 44 source pins verified against Git tree at a9faab6, prior 64 local partial-checkout tests. A branch-only offline regression workflow has been proposed to overcome direct checkout DNS restrictions. See docs/A1_STAGE3E3_PRE_CLOUD.md. Do not interpret a queued workflow as a passing check. Live retrieval, model/data freeze, storage/restore, independent review and owner-approved manual collection remain blocked. A2 PR #8 remains open.

## Two-hour provisional counts (ChatGPT Codex)

Base aa9d16cebcce1195c4c02ed1965861af0b8a3364. The optional A1 job reuses the existing GDELT archive verifier and daily URL deduplication. Only Chicago-day counts go to collector-intraday/current.json (provisional_news_activity schema 1). No changes to collector-data. Inspect the branch history for previous snapshots. Contiguous intervals only, with a 30-minute provider lag allowance. Before enabling FG_INTRADAY=1 as a repository variable, check one synthetic run locally with python -m unittest discover -s tests -p test_intraday.py and review download cost. Each run replays the elapsed day. Live runtime, quota and provider availability are unverified. No publication enabled by this change alone.

## Hourly provisional collection proposal (ChatGPT Codex)

Base 5adb103b6eef8c7a2b914081163dd21db2b268ac. Request a verified Chicago-day snapshot at minute 47 each hour instead of every other hour. Owner review required before merge. Keep the existing FG_INTRADAY gate, concurrency group, provider settling delay, and contiguous-coverage checks. The schedule check permits only this specific hourly trigger for the intraday workflow. Data source and schema stay unchanged. Each run replays elapsed public GDELT archives, so expect roughly twice the scheduled attempts and potentially twice the downloads. A delayed run or missing interval can still leave gaps. No guarantee of publication by a particular time. Verify with python -m unittest discover -s tests and python tools/check_repo_policy.py. Inspect collector-intraday/current.json after rollout. No live job was manually triggered.

## Retry provisional publication after transient Git failures

ChatGPT, base aa400b5ac05b4c72786d51768372a0e7c27e1527. The hourly publisher now requires the existing collector-intraday branch. It retries fetch and ordinary fast-forward push up to four attempts, waiting 5, 15 and 30 seconds. A failed fetch stops before collection. Never replace remote history. If the branch is intentionally removed, restore it separately before running this job. The approved schedule, gate and public GDELT aggregate format stay unchanged.

Run python -m unittest discover -s tests and python tools/check_repo_policy.py. The retry tests simulate transient and exhausted failures with local shell functions. Real GitHub outages and scheduler delays can still leave gaps. Check the next scheduled run and verify that current.json advances.
