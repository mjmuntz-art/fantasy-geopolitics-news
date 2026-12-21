"""Exercise the actual workflow shell offline, including failed remote operations."""
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from textwrap import dedent
from unittest import TestCase

WORKFLOW = Path(__file__).resolve().parents[1] / '.github/workflows/a1-intraday.yml'


class PublishRetry(TestCase):
    def run_step(self, fetch_failures=0, push_failures=0):
        script = dedent(WORKFLOW.read_text().split('run: |', 1)[1])
        fake = """
        sleep() { :; }
        python() { touch "$RUNNER_TEMP/news-live/current.json"; }
        git() {
            echo "$1" >> "$RUNNER_TEMP/log"
            case "$1" in
                fetch) (( ++fetches > FETCH_FAILURES ));;
                worktree) mkdir "$dest";;
                diff) return 1;;
                ls-files) echo current.json;;
                add|-c) return 0;;
                push) (( ++pushes > PUSH_FAILURES ));;
                *) exit 70;;
            esac
        }
        fetches=0
        pushes=0
        """
        with TemporaryDirectory() as root:
            env = dict(os.environ, RUNNER_TEMP=root, FETCH_FAILURES=str(fetch_failures),
                       PUSH_FAILURES=str(push_failures))
            result = subprocess.run(['bash','-c',dedent(fake)+script],cwd=root,env=env)
            return result.returncode, (Path(root)/'log').read_text().splitlines()

    def test_transient_failures_preserve_single_commit(self):
        status, log = self.run_step(1,2)
        self.assertEqual(status,0)
        self.assertEqual((log.count('fetch'),log.count('-c'),log.count('push')),(2,1,3))

    def test_missing_or_unreachable_remote_stops_before_publish(self):
        status, log = self.run_step(10)
        self.assertNotEqual(status,0)
        self.assertEqual(log,['fetch']*4)

    def test_exhausted_push_is_not_success(self):
        status, log = self.run_step(0,10)
        self.assertNotEqual(status,0)
        self.assertEqual(log.count('push'),4)
