"""Check research merge lineage and source pins without live requests."""
import json
import unittest
from pathlib import Path
from fgnews.pipeline import git_blob, verify_freeze

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = 'docs/frozen/a1-pr6-source-freeze.json'

class MergeFreezeTests(unittest.TestCase):
    def test_original_freeze_and_research_pins(self):
        raw = (ROOT / ARCHIVE).read_bytes()
        old = json.loads(raw)
        new = json.loads((ROOT / 'candidate_freeze.json').read_text())
        self.assertEqual(git_blob(raw), 'a700fe7ad94d246af947a2ee65a8b19351f7bd6f')
        self.assertEqual(len(old['files']), 80)
        self.assertIs(old['official'], False)
        self.assertIs(old['qualification_ready'], False)
        self.assertIs(new['official'], False)
        self.assertIs(new['qualification_ready'], False)
        self.assertEqual(new['integration']['original_candidate_commit'], '6f55bcff4f4c7d3303a1ce5930dd10c30b1af0bd')
        self.assertEqual(new['integration']['provisional_activity_main'], 'd6af48a4866ddd0893bbad93ee351cc5d9c8859e')
        self.assertEqual(set(new['files']) - set(old['files']), {'fgnews/activity.py', ARCHIVE})
        self.assertEqual({p for p in old['files'] if new['files'][p] != old['files'][p]}, {'fgnews/__main__.py'})
        self.assertEqual(new['research_defaults'], old['research_defaults'])
        self.assertEqual(new['archived_candidate_sources'], old['archived_candidate_sources'])
        verify_freeze(ROOT, new)
        for p in ('statistical_candidate_freeze.json', 'qualification_candidate_plan.json'):
            data = json.loads((ROOT / p).read_text())
            self.assertIs(data['official'], False)
            self.assertIs(data['qualification_ready'], False)
            self.assertEqual(git_blob((ROOT / p).read_bytes()), old['files'][p])

    def test_existing_activity_workflow_and_manual_guard(self):
        self.assertEqual(git_blob((ROOT / '.github/workflows/a1-provisional-activity.yml').read_bytes()), '2eb80fc6ace080056ee7a491c4d96fb7b41d4694')
        self.assertEqual(git_blob((ROOT / '.github/workflows/a1-manual-smoke.yml').read_bytes()), '5bab767ecf6d742d698dd757a62b437d0927f396')
