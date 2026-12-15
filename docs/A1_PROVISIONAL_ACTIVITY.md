# A1 provisional daily news activity

Agent: Claude. Owner request (Mike, 2026-12-15) asked for:

- Run country scoring from week to week so students have a backlog of history when they draft in January.
- Backfill "Since Sept 1".
- Update daily instead of weekly.
- Show provisional figures now and official ones later ("option a").

## What it is

For every league day (America/Chicago, so 23 or 25 hours on daylight-saving changes) and every
draftable country and state, it records:

| field | meaning |
|---|---|
| articles | distinct article URLs whose GDELT location metadata names the entity |
| lead | articles where the entity is the most-mentioned draftable place (ties count for each) |

It also records coverage: verified 15-minute GDELT files out of those expected for the day.

## What it is not

- **Not points.** No formula from A2 is applied or invented here. The A2 formulas, roster rules and
  frozen research belong to the A2 owners. The website should label this "news activity
  (provisional)".
- **Not the qualified scorer.** Architecture D's verification and relevance screening are not
  applied. Counts are location metadata, so a story that only mentions a place counts. That is
  fine for a preseason "who is in the news" history. It is not acceptable for official results,
  which still need the roughly 200-pair adjudicated qualification set.
- No holdout labels are used or read.

## How it runs

The workflow is `.github/workflows/a1-provisional-activity.yml`, the only scheduled workflow, and
it is owner-approved. `tools/check_repo_policy.py` allows exactly one daily cron in exactly this file.

1. **plan.** Lists every day from 2026-09-01 through yesterday (Chicago) that has no day file, plus
   incomplete days within the last 7. The first run after merge therefore performs the whole
   backfill (about 105 days, 8 in parallel); later runs add one day. It downloads GDELT's master
   file list once and keeps only the lines for the planned days.
2. **collect.** One job per day (matrix). It runs `python3 -m fgnews.activity_cli activity-day`:
   - The existing collector (size- and MD5-verified fetch, crash-safe manifests, retries and
     backoff) collects all 92–100 slots in bounded passes.
   - `fgnews.activity.aggregate` then counts verified slots only, with URLs de-duplicated within the day.
   - Raw archives are deleted by the collector after deriving. Derived rows stay on the runner.
3. **publish.** Validates every day file and rebuilds `activity/history.json`. It refuses any file
   other than day files, the rollup and the README, runs the repository policy check, and commits
   to the `collector-data` branch.

### Storage choice: data branch vs release assets

The `collector-data` branch was chosen. The data is about 10 KB per day of plain JSON that
changes daily. A branch gives a reviewable diff for each day and one stable raw URL for the
website. A release asset would need a new upload each day and offers no history diff. History
stays under the 1 MB policy limit for a full school year: it is stored in columns, and a
worst-case test proves the limit holds.

## Commands

```
python3 -m fgnews.activity_cli activity-plan    --days DIR [--first D] [--last D] [--retry-days N]
python3 -m fgnews.activity_cli activity-listing --first D --last D --out FILE [--source SAVED_MASTERLIST]
python3 -m fgnews.activity_cli activity-day     --data WORKDIR --day D --out DIR [--provider-file FILE]
python3 -m fgnews.activity_cli activity-rollup  --days DIR --out FILE
```

`activity-day` exits 0 for a complete day and 2 for a day that was written but is incomplete.

## Open items

- **First-run measurement.** The sandbox cannot reach GDELT. Download size and time for one day
  are unmeasured. The job budget is 3 × 90 minutes per day, within a 330-minute job limit. Check
  the first run's logs.
- **Merge needed.** Schedules and manual runs only start from the default branch, so nothing runs
  until Mike merges this pull request.
- **A2 integration.** The website reads `activity/history.json` on the scouting and directory pages.
  This is tracked separately for the A2 owners.
