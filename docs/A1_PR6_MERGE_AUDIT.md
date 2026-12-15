# A1 PR #6 integration audit — candidate, 2026-12-15
Agent: ChatGPT. Owner requested audit and preparation, not activation.
Original PR #6 head 6f55bcff4f4c7d3303a1ce5930dd10c30b1af0bd (27 linear commits, 106 changed paths);
common ancestor e018aa45d0a052c98dcbdddb4f5c259e4d094909; current main d6af48a4866ddd0893bbad93ee351cc5d9c8859e (Claude PR #7 merged).
GitHub PR #6 initially reports dirty. Exact recursive tree comparison:
only overlapping path fgnews/__main__.py; main has 8 changed paths.
No legacy source changed in PR #6.

## Audit inventory
- 3A/3B/3C/3D: candidate screen, pinned gazetteer, topic/role routing,
  persistent story index; provisional evidence only.
- 3E/3E.1/3E.2/3E.3: bounded retrieval diagnostics, comparison,
  source freeze, collector hardening, branch-only offline validation.
- 4A.1/4A.3/4A.4/4A.4.1 and listing/GeoNames fix: resource bounds,
  manual opt-in smoke, geographic provenance, catalog/checkpoints.
- 4A.5/4A.5.1 and diagnostics follow-up: opt-in bounded publisher
  retrieval/private journal, adaptive extraction/publication evidence.
- 4A.6/4A.7/4A.8/4A.9: model freeze, source pilot, geographic authority
  comparison, original role reproduction; development only.
- 3F.1 and duplicate-frame/custody follow-up: proposed prospective
  protocol; 3F.2 and forms follow-up: synthetic blind rehearsal;
  3F.3/4/5: budgeted replay, synthetic packets/season/revisions.
All 27 commit titles and final tree inspected; targeted diff review of
shared collector, derive, schema, recovery, store and CLI, qualification
guards, freeze and workflows. Not a full independent security/source-rights
audit of every line or independent classifier qualification.

## Prior test evidence
Run 48718636096, job 149759288113: log verifies exact PR6 SHA,
Python 3.12.3, 215 repository tests OK, 35 legacy tests (34 pass,
one skip), zero policy violations, 80 source pins, original freeze
digest 893a92ff5cd637a9d019a95dd8bb20e6d3baf20449260c290b2572274604611d.
PR7 describes 76/76 (17 new) and zero policy violations; that is
Claude's report, not independently reproduced before this candidate.
Main's provisional activity workflow is active, but no main/Claude
activity run found and collector-data branch absent at audit time.
No backfill success claimed.

## Resolution
Two-parent candidate preserves exact original branch and main histories.
Keep all main PR7 files byte-identical except shared CLI. Use PR7 CLI
activity imports, arguments and dispatch plus PR6 Lock wrappers and
strict inventory exit semantics. Retain 7 other changed main paths
unchanged, including existing provisional schedule and policy exception.
PR6 research modules, model/role/alias digests, qualification plan,
legacy files and manual opt-in workflow unchanged. Original 80-pin
manifest retained verbatim at docs/frozen/a1-pr6-source-freeze.json, and original source remains
at PR6 head. Current integration manifest changes only the CLI pin,
adds activity and archive pins, records provenance and keeps both
official and qualification_ready false. This is a distinct runtime
freeze; do not silently reuse any prior prospective receipt or seal.
No private model, alias data, holdout labels or raw source archives
added; sample metadata and public code already present. Full public
data-rights and independent retrieval/security review remain open.

## Merge gates
Offline workflow limited to named research branches, network-isolated
tests, read-only token. Candidate branch push is not a live dispatch;
scheduled workflow runs only on default branch and is not changed.
No main merge, schedule change, workflow dispatch, dataset publication,
official scoring, qualification activation or A2 website modification.
Actual combined regression counts and logs must be read from fresh
candidate run, not inferred. Preserve legacy skip. Require zero policy
violations, all current pins valid, and actual activity CLI fixture/
collection tests. Existing provisional activity is not qualified
scoring; incomplete days must be interpreted via coverage.
PR7's validation currently checks internal coverage agreement but
not exact slot membership or all eligible entity IDs; separate
hardening/review advisable before consuming aggregates as trusted
student history. No changes to PR7's aggregation schema in this audit.
Review candidate diff and owner authorization before merge. A1
independent qualification/custody, scoring formula, lawful retrieval,
and operational qualification remain separately gated.
