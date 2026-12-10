# A1 Stage 3E.3 — Offline validation and pre-cloud gate

Agent: ChatGPT. Source under audit: a9faab6dc487f548586dbacb1672f8ebf6549d0c. This branch-only test check is not a live collection workflow. It runs on pushes to chatgpt/a1-stage3-candidate-screen, uses the exact pushed SHA, read-only repository permissions, pinned checkout, Ubuntu standard runner, five-minute timeout, no secrets, no artifacts, no package installation and no schedule. Test commands run inside a network namespace with no external network interface; a namespace failure fails the check rather than enabling network access. Repository checkout itself needs GitHub access. No GDELT, GeoNames or publisher requests. Do not add a scheduled trigger or merge without owner approval.

## Validation protocol
- Run all repository tests including provenance, storage, synthetic collector, real-store pipeline integration and Stage 3.
- Run the unchanged legacy suite; its documented private benchmark test is intentionally skipped.
- Run repository policy and exact-byte candidate freeze verification.
- Record actual run ID, head SHA, platform, test counts, skip reasons, failures, and remediation. A workflow definition is not evidence of a successful run. Do not claim a pass until logs verify it.
- Direct local checkout still blocked by DNS in ChatGPT execution environment. The prior 64 tests used a partial checkout, not full validation.
- Keep independent author review distinct from independent reviewer approval.

## Pre-cloud readiness gates
| Gate | Status at start of validation |
|---|---|
| Complete repository regressions and frozen legacy provenance | Pending check |
| No prohibited public files or scheduled collection | Pending check |
| Collector/recovery safety audit | Partial, residual gaps |
| Actual GeoNames download, checksums, crosswalk, attribution | Missing |
| Reproduce and freeze statistical classifier, training provenance and dependencies | Missing |
| Safe live HTTP with robots/terms, redirects/DNS, time/size/request bounds | Missing |
| Durable evidence ledger, checkpoint/restore, storage rights | Missing |
| Explicit owner approval of bounded manual cloud collection | Not granted by this task |
| Fresh blinded story-grouped qualification and scoring contract | Not complete |

Review priorities: epoch and slot alignment, manifest/payload resource limits, source-collection codes, repair backoff and acknowledgment of reviewed provider metadata, trusted callback and cached evidence schema, cross-run identity, long-term index scaling, no post-window evidence misrepresented as available, no official score on incomplete or unqualified coverage. Any fix to pinned runtime requires a replacement research manifest and a new exact-revision test. No tuning against old labels or holdout.

Next: complete the offline test results and review, then make a separate bounded manual cloud-readiness proposal. No recurring jobs, official scoring, live retrieval, or website enabled.
