# Fantasy Geopolitics — News Intelligence

Public research and collection component for an educational fantasy current-events game. This repository contains no student or private league data.

Status: architecture approved; implementation migration and operational qualification pending. No scheduled collection is active. No official scoring is produced.

Start with [AGENTS.md](AGENTS.md), [REQUIREMENTS.md](REQUIREMENTS.md), [ARCHITECTURE.md](ARCHITECTURE.md), [ROADMAP.md](ROADMAP.md), and [HANDOFF.md](HANDOFF.md).

Development uses reviewed feature branches and pull requests. No paid APIs or new hardware are required by design. License selection is pending; public visibility does not itself grant a software license.

## Running tests
- `python3 legacy/v0_5_2/run_legacy_tests.py`: imported V0.5.2 tests. These files are unchanged; see `legacy/v0_5_2/PROVENANCE.md`.
- `python3 -m unittest discover -s tests`: repository policy, provenance and collector (fgnews) tests. All use synthetic fixtures; no network.
- `python3 tools/check_repo_policy.py`: content policy check (no archives, extracts, labels or scheduled workflows).
