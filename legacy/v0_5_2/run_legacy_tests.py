"""Run the imported V0.5.2 tests unchanged, from this directory.

The legacy files are byte-identical to the V0.5.2 release (see PROVENANCE.json). One test is skipped
at runtime, without editing its file, because it needs data deliberately excluded from this public repo:

- test_freshness.Freshness.test_plan: reads the frozen blind review forms (validation/blind_*.csv) that
  define the private development benchmark sample. These stay offline per AGENTS.md / REVIEW_RECONCILIATION.md.

Usage: python3 legacy/v0_5_2/run_legacy_tests.py
"""
import os
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXCLUDED = {
    ('test_freshness', 'Freshness', 'test_plan'): 'requires frozen blind review forms excluded from the public repository',
}


def main() -> int:
    os.chdir(HERE)
    sys.path.insert(0, str(HERE))
    for (mod, cls, meth), why in EXCLUDED.items():
        m = __import__(mod)
        setattr(getattr(m, cls), meth, unittest.skip(why)(getattr(getattr(m, cls), meth)))
    suite = unittest.defaultTestLoader.discover(str(HERE), pattern='test_*.py', top_level_dir=str(HERE))
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__':
    sys.exit(main())
