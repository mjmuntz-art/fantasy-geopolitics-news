# A1 Stage 2: storage, missed-window recovery and idempotent collection

**Agent:** Claude. Issue #2, Stage 2. Status: implemented and unit-tested with synthetic fixtures only. Not live-tested (Claude's sandbox cannot reach the GDELT host), no workflow added, no storage chosen.

## 1. Components (`fgnews/`)

| Module | Responsibility |
|---|---|
| `legacy_bridge.py` | Imports the unchanged V0.5.2 modules from `legacy/v0_5_2` (no copies, no edits) |
| `slots.py` | UTC quarter-hour slot arithmetic; settled-slot window with provider-lag allowance |
| `store.py` | Durable layout, atomic and deterministic writes, slot transition rules, derived files, run reports |
| `recovery.py` | Gap detection, retry/backoff and bounded backfill planning, scoring-window completeness |
| `derive.py` | Archive → compact metadata rows (no article text). Read-time cross-slot de-duplication |
| `collector.py` | One bounded run: plan → listing → verified fetch → derive → write → manifest; lock and time budget |
| `monitor.py` | Storage, integrity, runtime, minutes, cost and restore measurements, plus labeled projections |
| `__main__.py` | `python3 -m fgnews collect / status / completeness` |

## 2. Data layout (data root = a checkout of the future data branch, a release staging dir, or a temp dir)

```
manifests/YYYY-MM-DD.json            per-slot records (status, provider size/MD5, archive SHA-256,
                                     derived SHA-256/bytes, row stats, last 10 attempts)
derived/YYYY/MM/DD/<slot>.jsonl.gz   compact rows: rid, seen, url, url_sha1, host, title, themes,
                                     locs {eligible ID: [count, first offset]}, us_ref
runs/YYYY-MM-DD/<run_id>.json        run reports (plan, outcomes, seconds, network bytes, store size)
```

Never stored: raw GKG archives (deleted after each slot), article bodies, labels, student data.

## 3. Guarantees and how they are enforced

| Guarantee | Mechanism | Test |
|---|---|---|
| No missing window treated as zero | Only verified slots are read. `completeness()` lists failed, provider-missing, review-required and never-attempted slots separately | `test_completeness`, `test_iter_unique_skips_unverified` |
| Missed windows detected and recovered | Trailing 72 h window of settled slots. Each run reserves 4 newest, then fills oldest-first up to `max_slots` | `test_reserve_recent_then_oldest`, `test_full_recovery_then_idempotent` |
| Bounded retries | Failures back off 15→30→60 min … capped at 6 h; exhausted after 6 attempts and reported as unresolved | `test_failed_backoff_and_exhaustion`, `test_bad_checksum_fails_then_recovers_after_backoff` |
| Provider gaps explicit | Unlisted slots rechecked hourly until 72 h old, then reported as `provider_gaps`. Scoring policy for gaps is an owner decision | `test_provider_missing_becomes_gap`, `test_provider_missing_then_gap_not_retried` |
| Idempotent re-runs | Verified slots never planned or re-downloaded. Deterministic JSON and gzip (mtime 0) give byte-identical files | `test_full_recovery_then_idempotent` (tree hash unchanged, zero archive requests) |
| Collection-order independence | Derived file = pure function of its archive. Cross-slot repeats resolved at read time (earliest slot wins) | `test_iter_unique_earliest_wins_independent_of_order` |
| Duplicate prevention | Slot-level manifest; archive SHA-256 conflicts go to `review_required` (never overwritten); within-slot canonical-URL dedup; cross-slot `iter_unique` | `test_changed_archive_requires_review`, `test_rows_dedup_us_reference_and_rejects` |
| Integrity | Size + MD5 vs provider listing (legacy `acquire.fetch`), declared-length cap, ZIP CRC, SHA-256. Monitor re-checks derived checksums | `test_truncated_or_oversized_archive_fails_cleanly`, `test_monitor_flags_lost_or_altered_derived_files` |
| Listing outage burns no attempts | Listing failure aborts the run before any slot record changes | `test_listing_failure_burns_no_attempts` |
| No concurrent writers | Exclusive lock file; stale (> 2 h) locks broken and reported. The Stage 4 workflow will also use an Actions concurrency group | `test_lock_blocks_concurrent_and_breaks_stale` |
| Verified never downgraded | Transition rules in `Store.record_attempt` | `test_verified_never_downgraded` |
| US never eligible | `locs` holds only the 247 draft-pool IDs; the US appears only as `us_ref` | `test_us_reference_only_in_stored_rows` |
| Consistent clocks for replay | Attempts are stamped with the run clock (`--now`), not the wall clock | `test_bad_checksum_fails_then_recovers_after_backoff` (caught a real bug) |

## 4. Storage comparison: collector-data branch vs release assets

**Measured (estimate inputs):** real titles, URLs and GKG entity tags from the 4,333-article hour in V0.5.2 evidence (`hour_v04`) were serialized in this schema. This was computed locally; no data committed. Theme lists were synthesized at 20, 50 and 100 per article because themes are not in that evidence.

| Stored content | Size per slot (gzip) | Per day | Per 18-week semester |
|---|---|---|---|
| All articles, full v1 rows | ~148–174 KB | ~14–17 MB | **~1.8–2.1 GB** |
| Manifests only (estimate: ~96 records/day) | — | ~70 KB current; ~0.4 MB/day of Git history at 24 revisions/day | ~50 MB of history |

| Criterion | `collector-data` branch | Weekly release assets |
|---|---|---|
| Fits all-article rows for a semester | **No.** A ~1 GB ceiling would be reached in ~2 months at 14–17 MB/day; Git keeps every manifest revision | **Yes.** ~100–120 MB per weekly bundle, well under the per-asset limit (re-verify current GitHub limits) |
| Recovery/restore | Checkout or `git fetch` of one branch; diffable; partial history possible | Download the needed weekly bundles; whole-bundle granularity |
| Durability timing | Each run's commit is durable immediately | Data must sit in a durable place until the weekly upload, so manifests or daily partials still need somewhere to live |
| Auditability | Every change visible in Git history | Release notes plus asset checksums; less granular |
| Operating limits | Repo-size guidance; PR-only exception must stay narrow | Release API, asset count/size limits; needs `contents: write` token in workflow |
| Cost | $0 on a public repo | $0 on a public repo |

**Provisional recommendation (not a decision; to confirm with live Stage 4 measurements):** use a hybrid.
- **The `collector-data` branch** holds only manifests, run reports and, after Stage 3, small per-entity story aggregates: KBs per day.
- **Weekly release assets** hold the full derived row bundles.

Stage 3 should also cut row volume: keep only topic-screened rows with eligible locations (~45% of articles in the measured hour) and narrow `themes`. That shrinks bundles further.

## 5. Runtime and cost (estimates; real numbers come from Stage 4 run reports)
- **Measured:** the legacy ingest took ~0.25 s per archive on the Mac; derive + write here took milliseconds per synthetic slot. The monitor computes billed minutes (rounded up per run) from run reports.
- **Expected:** ~1–2 billed minutes per hourly run. That is $0 on a public repo with standard runners; on a private repo, 720–1,440 of the 2,000 free minutes per month.
- **Unknown:** the size of `masterfilelist.txt`, downloaded once per run that plans slots. It is the main network cost and must be measured in Stage 4. If it is large, add a `lastupdate.txt` fast path for the newest slot and keep the master list for backfill only.

## 6. Unresolved items and limitations
1. No live GDELT run yet. Listing size, real derived size, real runtime and provider lag are unmeasured.
2. Storage is not chosen. Mike approved the data-branch exception in principle, pending this comparison and live numbers.
3. Scoring treatment of permanent provider gaps (`provider_gaps`) is an owner policy decision.
4. Backoff, attempt caps, the 72 h lookback and the 30 min settle time are initial engineering defaults, not tuned.
5. `review_required` slots need a human-readable resolution procedure (Stage 4 docs).
6. Derived rows keep full theme lists for now (Stage 3 decides the screened schema). Row schema v1 is not the A1→A2 export contract.
7. The FIPS crosswalk is still unverified (inherited from V0.5.2).
8. Python 3.13 tested only.
