# Roadmap

1. Bootstrap shared documentation and review process.
2. Import reviewed A1 acquisition code and isolated Claude prototypes; keep frozen versions distinct. Audit dependencies, public data rights and secrets; run regression tests with synthetic fixtures.
3. Implement durable slot manifests, bounded persistence and missing-window recovery. Validate manual cloud execution, retries and idempotency before scheduling.
4. Integrate candidate screening and cross-hour story clustering; preserve provenance and verification states. Validate on a fresh independently reviewed sample.
5. Define/test the versioned A1-to-A2 export contract, including incomplete windows and zero counts.
6. Collect historical baseline windows after approved activation. Compare zero-preserving relative, compressed and hybrid scoring using A2; no production scoring until qualification.
7. Continue A2 trading/calendar/scouting in a separate repository. Website deferred until integrated foundation is ready.

No milestone is considered operational simply because code exists. Record tests, live evidence and known blockers.
