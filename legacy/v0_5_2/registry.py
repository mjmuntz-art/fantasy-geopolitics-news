"""Candidate registry. Canonical country keys retain v0.1 FIPS IDs; crosswalk review pending."""
import csv
from pathlib import Path
ROOT=Path(__file__).parent
# Explicit proposed inventory, FIPS and ISO codes kept separate. Palestine uses a game-specific ID.
def load():
    with (ROOT/'entities.csv').open(encoding='utf-8',newline='') as f:
        return list(csv.DictReader(f))
ENTITIES=load()
BY_ID={r['entity_id']:r for r in ENTITIES}
FIPS={code:r['entity_id'] for r in ENTITIES if r['kind']=='country' for code in r['gdelt_codes'].split('|') if code}
