# A1 Stage 2: storage, missed-window recovery and idempotent collection

**Agent:** Claude. Issue #2, Stage 2, revised for ChatGPT's review at `da40130`. Status: implemented and unit-tested with synthetic fixtures only. Not live-tested (Claude's sandbox cannot reach the GDELT host), no workflow added, no storage chosen.

## 1. Components (`fgnews/`)

| Module | Responsibility |
|---|---|
| `legacy_bridge.py` | Imports the unchanged V0.5.2 modules from `legacy/v0_5_2` (no copies, no edits) |
| `slots.py` | UTC quarter-hour slot arithmetic; settled-slot window with provider-lag allowance |
| `store.py` | Durable layout, atomic and deterministic writes, slot transition rules, derived files, run reports |
| `recovery.py` | Gap detection, retry/backoff and bounded backfill planning, scoring-window completeness |
| `schema.py` | Row schema v1 and required verified-record fields |
| `derive.py` | Archive → compact metadata rows (no article text). Non-web vs malformed accounting. URL-level read-time de-duplication |
| `collector.py` | One bounded run: plan → listing → verified fetch → derive → write → manifest; lock and time budget |
| `monitor.py` | Storage, integrity, runtime, minutes, cost and restore measurements, plus labeled projections |
| `__main__.py` | `python3 -m fgnews collect / recover-range / status / inventory / completeness / resolve-review` |

## 2. Data layout (data root = a checkout of the future data branch, a release staging dir, or a temp dir)

```
manifests/YYYY-MM-DD.json            per-slot records (status, provider size/MD5, archive SHA-256,
                                     derived SHA-256/bytes, row stats, last 10 attempts)
derived/YYYY/MM/DD/<slot>.jsonl.gz   compact rows: rid, seen, url, url_sha1, host, title, themes,
                                     locs {eligible ID: [count, first offset]}, us_ref
quarantine/<slot>.<n>.jsonl.gz       damaged payloads preserved before repair or reset (never deleted)
runs/YYYY-MM-DD/<run_id>.json        run reports (plan, audit, outcomes, seconds, network bytes, store size)
collector.json                       collection epoch
```

Never stored: raw GKG archives (deleted after each slot), article bodies, labels, student data.

## 3. Guarantees and how they are enforced (revised after ChatGPT review at `da40130`)

| Guarantee | Mechanism | Tests |
|---|---|---|
| **Fail-closed completeness** | `completeness()` and authoritative reads (`read_derived`, `iter_unique`) accept a slot only if the manifest is well-formed, the record is verified with all required fields, and the payload exists, matches SHA-256 and size, decompresses, parses, satisfies row schema v1 and has the recorded row count. Malformed manifests make a window incomplete; they never raise past it | `PayloadIntegrity.*` (delete, tamper, missing hash, invalid gzip, schema, row count), `test_completeness_fails_closed`, `test_iter_unique_fails_closed` |
| **Checksum-valid but unusable archives never count** | Expected non-web GKG rows (`rows_nonweb`) are separated from parse failures (`rows_malformed`). An empty archive, or one with more than 20% malformed records, raises `ArchiveContentError`; the slot fails and stays unresolved | `test_checksum_valid_but_malformed_or_empty_archive_rejected`, `test_checksum_valid_malformed_archive_never_counts` |
| **Repair without overwrite** | A verified slot whose payload fails verification is `needs_repair`. A repair succeeds only if the provider listing and archive SHA-256 equal the recorded ones *and* the re-derived payload equals the recorded derived SHA-256. Only then is the damaged file moved to `quarantine/` and the original bytes restored. Any mismatch becomes `review_required`. Repairs exhaust after `max_attempts` | `test_repair_restores_identical_bytes_with_quarantine`, `test_repair_blocked_when_rederived_payload_differs`, `test_damaged_payload_planned_for_repair_then_exhausts` |
| **Persistent epoch and unresolved inventory** | `collector.json` holds the collection epoch (set once). `inventory()` reports never-attempted ranges, terminal-unresolved slots (exhausted, repair-exhausted, provider gap, review required), needs-repair slots and recovered-after-failure counts from the epoch onward, independent of the 72 h lookback | `test_inventory_retains_gaps_beyond_lookback`, CLI `inventory` exit code 2 |
| **Bounded explicit historical recovery** | `recover-range START END` (`plan_range`) re-collects gaps oldest-first, bounded by `max_slots`. Exhausted slots are retried only with `--retry-exhausted`; unsettled ranges are refused | `test_plan_range_bounded_and_settled`, `test_outage_longer_than_lookback_recovered_by_explicit_range` |
| **Newest work executes first** | Each run executes the `reserve_recent` newest due slots newest-first, then the backlog oldest-first, so a time budget cannot starve fresh data. Policies are validated (non-negative ints, `reserve_recent <= max_slots`) | `test_newest_executed_first_then_oldest`, `test_full_recovery_then_idempotent_newest_first`, `test_invalid_policies_rejected` |
| **Changed provider archive detected** | Each run adds the recently verified slots (24 h, up to 96) to the listing request it already makes (no re-download) and compares size/MD5 with the recorded values. A change becomes `review_required`, which is **sticky** until an explicit `resolve-review` (`keep_original` or `reset_for_recollection`, with the old payload quarantined, never deleted). The original record and payload stay untouched | `test_provider_change_detected_by_audit_and_sticky`, `test_changed_archive_review_is_sticky_and_preserves_original`, `test_resolve_review` |
| **Interruption safety** | The payload is written before the manifest record. An interruption leaves an orphan payload but no verified record, so the slot is unresolved and redone byte-identically | `test_interrupted_between_payload_and_manifest`, `test_hard_abort_between_payload_and_manifest` |
| **Ownership-safe single writer** | `fcntl.flock` on an open descriptor; the file is never unlinked; the OS releases the lock if the holder dies, so there is no age-based breaking. This does **not** coordinate separate cloud runners: Stage 4 must add an Actions concurrency group | `test_real_two_process_lock_and_crash_recovery` (forked holder, SIGKILL, takeover) |
| Bounded retries, provider gaps | Failures back off 15→30→60 min … (6 h cap), exhausted after 6 attempts. Unlisted slots are rechecked hourly until 72 h old, then become provider gaps (scoring treatment is an owner decision) | `test_failed_backoff_and_exhaustion`, `test_provider_missing_becomes_gap` |
| Idempotent re-runs | Verified, intact slots are never planned or re-downloaded; deterministic JSON and gzip | `test_full_recovery_then_idempotent_newest_first` (tree hash unchanged, zero archive requests) |
| URL-level de-duplication (**not story-level**) | Within-slot canonical-URL dedup. Cross-slot same-URL repeats are resolved at read time (earliest slot wins), independent of collection order. Syndicated copies at different URLs are **not** merged; story clustering is Stage 3 | `test_iter_unique_url_level_earliest_wins_independent_of_order` |
| US never eligible | `locs` holds only the 247 draft-pool IDs (schema check rejects `country:US`); the US appears only as `us_ref` | `test_us_reference_only_in_stored_rows`, `test_schema_invalid_row_with_matching_hash` |
| Consistent clocks for replay | Attempts are stamped with the run clock | `test_bad_checksum_fails_then_recovers_after_backoff` |

Cost of fail-closed planning: each routine run fully verifies payloads of verified slots in the lookback window (≤ 288 files). `inventory()` checks manifests only unless `--check-payloads` is given; scoring gates must use `completeness()`.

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

Conditions from review before any storage is activated:
- **Rights first:** full-data release assets must not be published until the stored fields (URLs, titles, themes) have had a data-rights review; metadata permission is not assumed.
- **Durable between runs:** weekly uploads alone leave unsaved daily state on ephemeral runners. Before activation, demonstrate a per-run durable checkpoint, atomic manifest-to-bundle linkage, and restore integrity.
- **Lock file:** `.collector.lock` is local state and must never be committed to the data branch.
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
8. Tested on Python 3.11.18, 3.12.3 and 3.13.18 (Linux). macOS/Windows not tested; the collector requires `fcntl` (Linux/macOS).
