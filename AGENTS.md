# Shared development instructions

Applies to ChatGPT, Claude, and human contributors.

- Read REQUIREMENTS.md, ARCHITECTURE.md, DECISIONS.md, ROADMAP.md and HANDOFF.md before working.
- Start each task from the latest approved base commit; use a separate feature branch (chatgpt/<task> or claude/<task>). Do not force-push or overwrite another contributor's work. Do not merge or enable live workflows without owner approval.
- Use small reviewed pull requests, report actual tests and failures, and update the changelog and handoff. Record baseline commit, data provenance, limitations and reproducible commands.
- Preserve previously frozen models and benchmarks. Never tune to holdout labels or claim synthetic or development results are production accuracy.
- No paid API, subscription, new hardware, or continuously running personal computer dependency.
- This public repository must not contain student names, grades, rosters, school records, credentials, full publisher article text, private benchmark labels, or raw evidence archives. Publish only code and metadata permitted for redistribution; review data rights before committing.
- Do not expose private paths, secrets or personal details in logs. Use synthetic fixtures in public tests.
- Missing data is unresolved, never silently zero. The United States is never draftable or a scoring entity. Incidental mentions and host-only locations do not qualify.
- Do not start website work here. Preserve the separate A2 league engine.
