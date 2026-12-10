# Current handoff

**Status:** A1 Stage 1 is merged (PR #4). Stage 2 (storage and recovery) is open as a PR from `claude/a1-storage-recovery`, based on `3919368`. See `docs/A1_STORAGE_AND_RECOVERY.md`. The approved direction is Architecture D with the safeguards in REVIEW_RECONCILIATION.md. A2 V0.6.2.1 is maintained separately by ChatGPT. Original evidence and frozen labels remain offline and private.

**Track A1 plan:** issue #2, approved by Mike 2026-12-10.
1. Legacy acquisition import — merged (PR #4).
2. Storage and missed-window recovery — PR open. Initial estimate: all-article rows are ~14–17 MB/day (~2 GB/semester), too large for a Git data branch. The provisional hybrid is manifests and aggregates on `collector-data`, plus weekly release-asset bundles; it needs live Stage 4 numbers. Compare a narrowly scoped `collector-data` branch (approved in principle as an exception to PR-only writes, for manifests and compact derived data only) against release assets. Measure growth, recovery, limits and cost before choosing.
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
