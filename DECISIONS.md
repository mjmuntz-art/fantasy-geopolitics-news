# Decision log

2026-12-10 — Adopt Architecture D research direction with safeguards; use GitHub as shared source of truth. Public news-only repository; private game engine repository planned separately. No paid APIs. Preserve GDELT and acquisition infrastructure. Conventional metadata screening and story clustering take precedence over required local AI inference.

Evidence: selected development pairs (107 total, 42 positive) showed original strict rules missed many relevant associations; Claude metadata rules recovered 34/42 positives but introduced 21 false positives, and contextual text rules recovered 34/42 with six false positives. These are development results, not independent qualification. The prior local Qwen compact pilot returned five abstentions. Do not promote either approach to official scoring.

Relative and hybrid scoring remain research candidates. Zero qualifying stories in a complete window should give zero points, not a positive smoothed credit. No final formula adopted. A2 V0.6.2.1 supports protected drafts and roster eligibility; do not overwrite it with the smaller independent prototype.

Repository bootstrap uses a feature branch and review; no scheduled workflows or license selection yet.
