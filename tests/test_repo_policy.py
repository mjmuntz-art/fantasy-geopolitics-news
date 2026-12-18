import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import check_repo_policy as pol  # noqa: E402


class RepositoryPolicy(unittest.TestCase):
    def test_repository_is_clean(self):
        self.assertEqual(pol.violations(ROOT), [])

    def _tree(self, files: dict[str, str | bytes]) -> list[str]:
        with tempfile.TemporaryDirectory() as d:
            for rel, content in files.items():
                p = Path(d) / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(content if isinstance(content, bytes) else content.encode())
            return pol.violations(Path(d))

    def test_detects_archives_and_databases(self):
        self.assertEqual(len(self._tree({'a/x.gkg.csv.zip': b'PK', 'db.sqlite': b'x'})), 2)

    def test_detects_extracts_and_evidence_dirs(self):
        v = self._tree({'out/20261209180000-1.txt': 'body', 'evidence/readme.md': 'x'})
        self.assertTrue(any('extract' in x for x in v))
        self.assertTrue(any('forbidden directory' in x for x in v))

    def test_detects_label_columns(self):
        v = self._tree({'labels.csv': 'review_id,topic_label,relevance_label\nR1,yes,no\n'})
        self.assertTrue(any('label columns' in x for x in v))

    def test_owner_approved_daily_schedule_only(self):
        ok = "on:\n  schedule:\n    - cron: '41 7 * * *'   # daily\n"
        self.assertEqual(self._tree({'.github/workflows/a1-provisional-activity.yml': ok}), [])
        for bad in ("on:\n  schedule:\n    - cron: '*/15 * * * *'\n",
                    "on:\n  schedule:\n    - cron: '41 7 * * *'\n    - cron: '41 19 * * *'\n"):
            v = self._tree({'.github/workflows/a1-provisional-activity.yml': bad})
            self.assertTrue(any('scheduled' in x for x in v), bad)
        v = self._tree({'.github/workflows/other.yml': ok})
        self.assertTrue(any('scheduled' in x for x in v))

    def test_hourly_intraday_publisher_only(self):
        path = '.github/workflows/a1-intraday.yml'
        hourly = "on:\n  schedule:\n    - cron: '47 * * * *'\n"
        self.assertEqual(self._tree({path: hourly}), [])
        for bad in (hourly.replace('47', '*/15'), hourly + "    - cron: '48 * * * *'\n"):
            self.assertTrue(self._tree({path: bad}))
        self.assertTrue(self._tree({'.github/workflows/other.yml': hourly}))

    def test_detects_scheduled_workflow(self):
        v = self._tree({'.github/workflows/c.yml': 'on:\n  schedule:\n    - cron: "0 * * * *"\n'})
        self.assertTrue(any('scheduled' in x for x in v))

    def test_manual_workflow_allowed(self):
        self.assertEqual(self._tree({'.github/workflows/c.yml': 'on:\n  workflow_dispatch: {}\n'}), [])

    def test_detects_private_paths_and_size(self):
        v = self._tree({'n.md': 'see /Users/someone/Downloads', 'big.json': '0' * (pol.MAX_BYTES + 1)})
        self.assertEqual(len(v), 2)


class LegacyProvenance(unittest.TestCase):
    def test_legacy_files_unchanged(self):
        d = ROOT / 'legacy' / 'v0_5_2'
        m = json.loads((d / 'PROVENANCE.json').read_text())
        for rel, h in m['files'].items():
            self.assertEqual(hashlib.sha256((d / rel).read_bytes()).hexdigest(), h, rel)

    def test_no_untracked_additions_in_legacy(self):
        d = ROOT / 'legacy' / 'v0_5_2'
        m = json.loads((d / 'PROVENANCE.json').read_text())
        allowed = set(m['files']) | {'PROVENANCE.json', 'PROVENANCE.md', 'run_legacy_tests.py'}
        present = {p.relative_to(d).as_posix() for p in d.rglob('*') if p.is_file() and '__pycache__' not in p.parts}
        self.assertEqual(present - allowed, set())


if __name__ == '__main__':
    unittest.main()
