# collector-data: provisional news activity

**Not official scoring.** This branch is written only by the `A1 provisional news activity`
workflow. It gives students a preseason history of how often each draftable country and U.S.
state appeared in the news. Official points come later from the qualified A1 scorer and the A2
rules, and this history will be re-scored then.

## Files

- `activity/days/YYYY/YYYY-MM-DD.json` holds one league day (America/Chicago, midnight to midnight):
  - `slots_expected` / `slots_verified`: GDELT's 15-minute files for that day, and how many were
    downloaded and verified. `complete` is true when all of them were.
  - `missing_slots`: files that were not available. Missing data is reported, never filled in.
  - `articles_total`: distinct article URLs that day.
  - `entities`: `{entity_id: [articles, lead]}`.
    - `articles` counts distinct articles whose GDELT location metadata names the entity.
    - `lead` counts the articles where it is the most-mentioned draftable place (ties count for each).
- `activity/history.json` holds all days in columns, for the website:
  - `days[i]`: the day.
  - `coverage[i]`: `[slots_verified, slots_expected, articles_total]`.
  - `entities[id][i]`: `[articles, lead]`.

## What is never stored here

No article URLs, titles or text. No raw GDELT archives or derived rows, no student data, no
benchmark labels and no credentials. Everything here can be rebuilt from GDELT's public archives
by running `python3 -m fgnews.activity_cli activity-day` for any day.

The United States (`country:US`) is never draftable and never appears.

Source data: the GDELT Project (https://www.gdeltproject.org/), used under its open terms with
citation. Place names come through the GeoNames-derived registry in the code repository; its
attribution is kept there.
