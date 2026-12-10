# Architecture

Approved research direction: Claude Architecture D, with safeguards. Count wide, verify narrow, score relative or hybrid after comparative validation.

GDELT archive acquisition -> integrity and slot manifest -> normalized metadata and geographic screening -> cross-window story clustering -> candidate story/entity ledger -> selective evidence verification -> versioned export for A2 scoring.

Use conventional programming. Local LLM experiments are archived, not a required component. The metadata route is provisional, not automatically entitled to full points. Preserve rejected and unresolved records for audits.

Cloud target: standard GitHub Actions runners in this public repository, subject to GitHub policy and measured storage/runtime constraints. Scheduled jobs must be explicitly approved after manual qualification. Persist permitted durable data and coverage manifests independently of ephemeral runners; design missed-slot recovery, idempotency, bounded storage, retries and concurrency. Do not commit raw archives or publisher bodies.

Proposed shared contract: schema version, entity ID, story ID, scoring window start/end UTC, source observation timestamps, evidence/provenance references, classifier and clustering versions, verification status, expected/received slots and completeness. Verified, metadata-qualified, rejected and insufficient-evidence statuses must remain distinct. Complete zero counts differ from unknown counts. The ledger is not yet implemented or finalized.

A2 remains independent: receive immutable exports, apply frozen scoring policy, update game results only on complete qualified windows. No student or league records flow back to this public collector.
