# Stage 3E.1 — Comparative classification and metadata-only retrieval planning

Agent: ChatGPT. Extends open PR #6 at a3f23294a88c14e8f1a97f7982e53596cb6e3664. No paid APIs, new publisher requests, deployed transport, scoring changes, public evidence upload, or Claude credits.

## Classification comparison
Recomputed confusion counts from existing independent-architecture development prediction CSV (five archived prediction columns) and reran Stage 3E strict content diagnostic on the same 107 definite joint topic/role labels using the existing private cache. 42 positive, 65 negative, 18 unknown excluded. No holdout or new labels. Earlier Claude models were NOT independently rerun/retrained. Statistical topic model used earlier article-level leave-one-out predictions, not a fresh story-grouped qualification sample; four negative cases abstained. Precision excludes abstentions; recall includes positive abstentions in denominator. Freshness, story uniqueness and actual new development not labeled.

| Candidate | TP | FP | FN | TN | Abstain negative | Precision | Recall |
|---|---:|---:|---:|---:|---:|---:|---:|
| archived joint GKG |34|21|8|44|0|61.8%|81.0%|
| archived original strict |15|0|27|65|0|100%|35.7%|
| archived expanded |27|2|15|63|0|93.1%|64.3%|
| archived T-RULE + E-RULE |34|6|8|59|0|85.0%|81.0%|
| archived T-ML + E-RULE |38|2|4|59|4|95.0%|90.5%|
| current Stage 3E strict content |1|0|41|65|0|100%|2.4%|

Preserve archived statistical and conventional text candidates as leading research alternatives. The actual model and gazetteer dependencies are not imported or frozen for qualification in this slice. Earlier archived results may be optimistic; prominence does not prove substantive role. Do not tune more thresholds on these same labels, select an official model, or imply qualification.

## Metadata-only planning experiment
Greedy selection of unique (record ID, URL) records by number of new entities, then new story/entity pairs, then priority and deterministic key; hostname cap four; no labels, extract availability or cached outcomes used for selection. This is a static planning alternative, not adaptive alternate-source fallback or a live retrieval replacement. A selected record can serve multiple pairs. Planner and comparator are read-only research tools.

Same four development slots and private evidence cache as Stage 3E. Queue 3,399 pairs across 214 entities. Comparison to earlier Stage 3E callback routing:
| Budget | Prior pairs attempted | New pairs targeted | Prior entities attempted | New entities targeted | Prior usable pairs | New usable pairs | Prior entities with usable text | New entities with usable text |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
|100|344|797|160|214|36|100|32|58|
|300|1093|1735|214|214|128|230|73|85|

100 planned attempts: 11 previously cached extracts, 86 never retrieved, 3 previously unavailable. 300: 38 cached extracts, 249 never retrieved, 13 previously unavailable. 100- and 300-attempt plans reached all queued entities, not all 247 eligible entities. Cache is nonrepresentative and no new HTTP requests were made; cannot estimate live success or infer true relevance from coverage. Coverage objective may favor multi-entity noisy articles. Static plan does not retry failed sources; use alongside adaptive routing and compare on fresh observations.

## Reproduction and verification
Local minimal Stage 3 checkout Python: 58/58 unittest tests passed (54 prior plus four new); full Stage 2 suite not rerun. Exact new blobs match locally tested/executed files. Run python -m unittest discover -s tests -q; python -m fgnews.optimization_replay --evidence-zip PRIVATE_DEVELOPMENT_ZIP --development-predictions PRIVATE_DEVELOPMENT_CSV DEVELOPMENT_ARCHIVES... . No private files or actual source content committed.

## Next gate
Stop recycling the development hour. Before Stage 3F independent qualification, freeze reproducible leading candidates (review code/data rights, actual gazetteer import, article/story-grouped evaluation protocol, version/hash manifest), fix Stage 2 integrity and writer-lock gaps, integrate verified collector inputs, establish manual live transport and bounded retrieval honoring publisher restrictions, evidence ledger and fresh blinded sample. Stage 4 manual collection may be needed BEFORE independent qualification; no recurring schedule without explicit owner approval. No official scores, production launch, or merge authorization.
