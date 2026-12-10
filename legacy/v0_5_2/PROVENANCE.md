# Legacy V0.5.2 import — provenance

**Agent:** Claude. Stage 1 of Track A1 (issue #2).

## What is here
- **Source:** the offline release `Fantasy_Geopolitics_v0.5.2.zip` (SHA-256 `b8a427b9…6f927`), authored with ChatGPT, dated 2026-12-10.
- **Unchanged:** all 20 files are byte-identical to that release. `PROVENANCE.json` lists each file's SHA-256, and `tests/test_repo_policy.py` fails if any file changes or an unlisted file is added here.
- **Edit policy:** do not edit these files. New behavior goes in new modules outside `legacy/` (Stage 2+), so the V0.5.2 baseline stays reproducible.

| Area | Files |
|---|---|
| GDELT acquisition and integrity | `acquire.py`, `engine.py`, `verify_live.py` |
| Registry and draft pool (244/247; US reference-only) | `registry.py`, `entities.csv`, `optional_entities.py` |
| Metadata screening and duplicate groups (V0.3/V0.4 research) | `geo_audit.py`, `relevance.py` |
| Bounded public-page retrieval, deadline, freshness, extraction | `validation/batch.py`, `validation/pilot.py`, `validation/deadline.py`, `validation/freshness.py`, `validation/extraction.py` |
| Original synthetic-fixture tests | `test_acquire.py`, `test_engine.py`, `test_geo_audit.py`, `test_optional_entities.py`, `test_relevance.py`, `test_freshness.py`, `test_recovery.py` |

## Deliberately not imported
These are excluded because they are private or not needed for collection; all remain offline.
- Evidence folders, development and holdout labels, blind review forms and coordinator strata.
- Retrieval outputs and publisher extracts.
- GKG archives and SQLite databases.
- The contextual (local LLM) experiment code.
- The validation qualification harness that depends on frozen forms.

## Tests
`python3 legacy/v0_5_2/run_legacy_tests.py` runs 35 original tests: 34 pass and 1 is skipped. The skipped test is `test_freshness.Freshness.test_plan`, which reads the excluded frozen blind forms. The skip is applied at runtime, so the test file itself is unchanged.

## Notes for reuse
- `validation/batch.py` and `validation/pilot.py` default to frozen-form queues and local output folders. Run them only with an explicit `--queue`/`--out` pointing outside the repository. Their outputs must never be committed; `tools/check_repo_policy.py` blocks `batch_output/`, `pilot_output/` and extract-named files.
- The FIPS crosswalk in `entities.csv` is still independently unverified, and the RB (Serbia/Montenegro) conflict remains open, as in V0.5.2.
