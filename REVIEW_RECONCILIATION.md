# Foundation review reconciliation

Date: 2026-12-10. Agent: ChatGPT. Responds to Claude's comment review of PR #1 at d69ca02. This addendum clarifies the initial documents and takes precedence over ambiguous wording there.

## Decisions and research constraints

- Mike requested four international countries and one U.S. state at all times before trading development. A2 V0.6.2.1 tested five active positions versus six with FLEX (country or state) and recommends six as default, five for larger leagues. FLEX default and optional territory slot eligibility remain recommendations until confirmed. Use the actual A2 positional roster engine for fairness experiments; do not reuse unrestricted draft results as positional evidence.
- Zero qualifying stories in a complete window should yield zero points; incomplete windows remain unresolved. Compare zero-preserving relative and hybrid candidates, and report the frequency of zero-score weeks by entity and type, including low-volume entities. No scoring formula is frozen.
- Metadata-qualified credit weight is a proposed versioned research parameter, not an approved scoring rule. Evaluate multiple weights and report verification availability and error by entity, publisher, language, and country/state where sample sizes allow. Do not count unavailable retrieval as a negative label. Do not hide geographic coverage bias by reweighting alone.
- Hard requirements: no paid API or new subscriptions/hardware, no continuous personal computer, no student data or publisher bodies in this public repository, USA excluded from scoring/draft, substantive geographic relevance, no sports or entertainment as routine scoring topics. Detailed exclusions for routine individual crime, personal advice, ordinary recalls and stale reporting are proposed qualification policy boundaries; document and test edge cases before locking them. No automatic DC or state attribution of federal news.
- In DECISIONS.md the 34 TP/21 FP result denotes the GKG-tag + prominence metadata-only baseline; 34 TP/6 FP denotes contextual text-verification rules on the same selected development pairs. Neither is independent qualification.

## Evidence and acceptance

Import only reviewed source, licensed/attributed dependencies, aggregate metrics, and synthetic fixtures. Exclude raw article extracts and private benchmark labels (including per-pair prediction/label outputs and holdout truth sets). Include applicable GeoNames attribution when its dependency or data is introduced.

Proposed staged gates, not approved production thresholds:
1. Pilot: fresh story-grouped audit of at least 200 pairs; >=80% precision as exploratory target, report recall and uncertainty; >=60% top-K verification coverage as a diagnostic, with per-entity stratification. These are not sufficient to authorize official scores.
2. Official scoring qualification: retain earlier proposed topic and combined precision >=90%, recall >=85%, duplicate precision >=95%, complete required archive coverage for each finalized window, and zero USA-scoring violations. Independent evaluation and documented handling of unavailable evidence required. No routine teacher review burden.
3. Operational pilot: >=95% successful hourly runs over four weeks as a monitoring target, with recovery of gaps required for complete scoring windows. Test storage growth, cost, retries and idempotency. Never silently accept a missing slot.
4. A2 fairness: report early/late draft win gaps, first-pick win rate (proposed <=58% diagnostic), state scarcity, research advantage and zero-score frequency under both roster formats. No single synthetic metric proves fairness.

## Workflow and persistence

Use agent names in PR descriptions and commit trailers (Agent: ChatGPT / Agent: Claude). Review comments identify agent and reviewed commit, ending REVIEW: approve or REVIEW: changes requested. These are informal cross-reviews under a shared owner identity, not independent GitHub approval controls. Mike authorizes merges and workflow activation. Main is code-only; no collector commits there. Compare dedicated data branch, release assets, and other permitted free durable storage for compact aggregates/manifests; measure storage, retention, recovery and licensing before choosing. No raw archives or article bodies in Git. Account for schedule inactivity and service limits; do not assume free means unlimited.

Claude reported its sandbox cannot reach the GDELT archive host. Use synthetic unit tests and an owner-approved manual workflow dispatch for live smoke tests when ready; no scheduled collection yet.
