# A1 independent qualification annotation rubric (blank; not a live sample)

Do not show candidate identity, predicted scores, classifier outputs, retrieval priority or historical development labels to reviewers. Use private approved evidence access. Reviewers record independent judgments before adjudication. Do not copy article bodies into public Git. Unknown and inaccessible are not negative.

## Story/entity record fields
- blind_id; story_group_id (assigned by independent custodian); eligible_entity_id; evidence reference; observation interval UTC; evidence availability: usable / partial / inaccessible / unknown.
- topic: eligible public affairs / excluded routine content / unknown. Eligible politics, government, economy/public policy, international affairs, disaster and public health; exclude routine sports, entertainment, ordinary crime, advertising, personal finance and routine travel advice unless independently substantive public affairs.
- entity_role: substantive actor / directly affected / host only / incidental mention / national US reference / unknown. Foreign subnational substantive events may count toward country; federal US news does not automatically count toward any state or DC. Geographic prominence alone is insufficient.
- publication: original timestamp confirmed / date only / conflicting / missing; event_novelty: meaningful new development in scoring window / recycled or unchanged / unknown.
- story identity: distinct development / duplicate of independently assigned group / unknown. Similarity is not proof of duplicate; material new developments separate.
- final_eligibility: yes / no / unknown, using the owner-approved scoring contract, with reason and evidence reference. Incomplete access stays unknown unless independently available lawful evidence establishes the answer. No national US score. 
- reviewer_id, reviewed_at_utc, adjudication status; disagreement resolved by independent second review, never by candidate output.

## Separate duplicate-pair form
blind_pair_id, evidence references A/B, same substantive development: yes/no/unknown, reason, reviewer_id, review time. Distinguish syndication/translation/update from a genuinely new development.

## Custody / execution
No actual evidence rows or labels included. Custodian records source snapshot and selection seed/hash before labels, assigns opaque IDs and separates public aggregate results from private evidence, labels and predictions. Seal candidate manifest, eligible frame and predictions before labels are revealed. Use SHA256 and independently trusted timestamps/custody; hash alone does not establish independence. Do not evaluate on Stage4A.7, old holdout or development data. See A1_QUALIFICATION_PROTOCOL.md. Minimum 200 adjudicated independent story/entity pairs, plus separately sampled duplicate pairs and challenge cases. Sample both selected and missed/deferred entities; report weighted estimates if sampling unequal. Final sample sizes, allocation, interval criteria and exact scoring window approved before first live collection. No live collection/schedule authorized by this template.
