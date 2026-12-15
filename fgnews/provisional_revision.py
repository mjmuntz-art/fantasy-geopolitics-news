"""Rebuild a complete synthetic score correction from both reviewed decision frames."""
from .provisional_score import build
from .qualification import digest,require_id

VERSION='provisional-revision-v1'
REASONS=('attribution','duplicate','novelty','omission','review_error')

def build_revision(original,replacement,*,original_input_sha256,replacement_input_sha256,previous_packet_sha256,revision_id,reason,evidence_ref):
    require_id(revision_id);require_id(evidence_ref)
    if reason not in REASONS:raise ValueError('invalid revision reason')
    if original_input_sha256==replacement_input_sha256:raise ValueError('new reviewed input required')
    a=build(**original,expected_input_sha256=original_input_sha256)
    b=build(**replacement,expected_input_sha256=replacement_input_sha256)
    if digest(a)!=previous_packet_sha256:raise ValueError('previous packet digest mismatch')
    if not a['settlement_allowed'] or not b['settlement_allowed']:raise ValueError('complete synthetic packets only')
    for k in ('version','official','model','provenance','round','start','end_exclusive','expected_slots','verified_slots','frame_scope'):
        if a[k]!=b[k]:raise ValueError('revision contract mismatch')
    if set(a['rows'])!=set(b['rows']):raise ValueError('revision pool mismatch')
    changes={e:[a['rows'][e]['points'],b['rows'][e]['points']] for e in sorted(a['rows']) if a['rows'][e]['points']!=b['rows'][e]['points']}
    if not changes:raise ValueError('no score change; evidence-only amendments require separate record')
    return dict(version=VERSION,official=False,revision_id=revision_id,reason=reason,evidence_ref=evidence_ref,
                previous_sha256=previous_packet_sha256,replacement_sha256=digest(b),changes=changes,packet=b)
