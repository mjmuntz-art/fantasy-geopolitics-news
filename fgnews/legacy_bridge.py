"""Expose the unchanged V0.5.2 modules (legacy/v0_5_2) to fgnews without copying or editing them."""
import sys
from pathlib import Path

LEGACY = Path(__file__).resolve().parents[1] / 'legacy' / 'v0_5_2'
if str(LEGACY) not in sys.path:
    sys.path.insert(0, str(LEGACY))

import acquire  # noqa: E402  manifest parsing, slot stamps, size/MD5-verified fetch
import engine  # noqa: E402  GKG record parsing, canonical URLs, location -> registry IDs
import geo_audit  # noqa: E402  location mentions with character offsets
import optional_entities  # noqa: E402  DC / Puerto Rico / Taiwan attribution and draft pool
import relevance  # noqa: E402  PAGE_TITLE extraction helper

__all__ = ['acquire', 'engine', 'geo_audit', 'optional_entities', 'relevance', 'LEGACY']
