"""Repository content policy check (AGENTS.md, REVIEW_RECONCILIATION.md).

Fails if the tree contains content that must never be published here:
- raw evidence archives, databases or compressed data on code branches;
- publisher article extracts (files named like GDELT record IDs, or evidence/retrieval output folders);
- benchmark label columns in CSV files;
- scheduled GitHub Actions workflows, except the owner-approved ones listed in APPROVED_SCHEDULES;
- oversized files or private local paths.

Usage: python3 tools/check_repo_policy.py [ROOT]   (exit 1 on violations)
"""
from __future__ import annotations
import csv
import re
import sys
from pathlib import Path

FORBIDDEN_SUFFIXES = {'.zip', '.sqlite', '.sqlite3', '.db', '.gz', '.bz2', '.xz', '.7z', '.parquet', '.pkl', '.pickle'}
FORBIDDEN_DIRS = {'raw', 'batch_output', 'pilot_output', 'holdout', 'holdout_raw', 'holdout_retrieval', 'evidence', 'coordinator'}
LABEL_COLUMNS = {'topic_label', 'relevance_label', 'joint_truth', 'truth', 'duplicate_label', 'substantive_entities',
                 'same_reporting', 'entity_role', 'relevance', 'review_notes'}
ALLOWED_CSV = {'legacy/v0_5_2/entities.csv'}
EXTRACT_NAME = re.compile(r'^\d{14}-\d+\.(txt|html?)$')
PRIVATE_PATH = re.compile(r'/Users/[A-Za-z]|C:\\Users\\')
MAX_BYTES = 1_000_000
# Owner approval (Mike, 2026-12-15): daily provisional news activity, one run per day.
APPROVED_SCHEDULES = {'.github/workflows/a1-provisional-activity.yml': re.compile(r"^\s*-\s*cron:\s*'\d{1,2} \d{1,2} \* \* \*'\s*(#.*)?$")}
# Only the gated intraday publisher at minute 47. Review together with the schedule.
APPROVED_SCHEDULES['.github/workflows/a1-intraday.yml'] = re.compile(r"^\s*-\s*cron:\s*'47 \* \* \* \*'\s*$")
SKIP_DIRS = {'.git', '__pycache__'}
TEXT_SUFFIXES = {'.py', '.md', '.txt', '.json', '.yml', '.yaml', '.csv', '.toml', '.cfg', '.sh'}


def violations(root: Path) -> list[str]:
    out = []
    for p in sorted(root.rglob('*')):
        rel = p.relative_to(root)
        parts = set(rel.parts)
        if parts & SKIP_DIRS:
            continue
        if p.is_dir():
            if p.name in FORBIDDEN_DIRS:
                out.append(f'{rel}: forbidden directory name')
            continue
        s = rel.as_posix()
        if p.suffix.lower() in FORBIDDEN_SUFFIXES:
            out.append(f'{s}: forbidden archive/database/compressed file on a code branch')
        if EXTRACT_NAME.match(p.name):
            out.append(f'{s}: looks like a publisher article extract')
        if p.stat().st_size > MAX_BYTES:
            out.append(f'{s}: larger than {MAX_BYTES} bytes')
        if p.suffix.lower() == '.csv' and s not in ALLOWED_CSV:
            try:
                with p.open(newline='', encoding='utf-8') as f:
                    header = {h.strip().lower() for h in next(csv.reader(f), [])}
            except (UnicodeDecodeError, csv.Error):
                header = set()
            bad = header & LABEL_COLUMNS
            if bad:
                out.append(f'{s}: benchmark label columns {sorted(bad)}')
        if p.suffix.lower() in TEXT_SUFFIXES:
            text = p.read_text(encoding='utf-8', errors='replace')
            if PRIVATE_PATH.search(text) and 'check_repo_policy' not in s and 'test_repo_policy' not in s:
                out.append(f'{s}: contains a private local path')
            if s.startswith('.github/workflows/') and re.search(r'^\s*schedule\s*:', text, re.M):
                ok = APPROVED_SCHEDULES.get(s)
                crons = [ln for ln in text.splitlines() if re.match(r'^\s*-\s*cron\s*:', ln)]
                if not ok or len(crons) != 1 or not ok.match(crons[0]):
                    out.append(f'{s}: scheduled workflow trigger requires explicit owner approval')
    return out


def main(argv: list[str]) -> int:
    root = Path(argv[1]) if len(argv) > 1 else Path(__file__).resolve().parents[1]
    v = violations(root)
    for line in v:
        print('POLICY VIOLATION:', line)
    print(f'{len(v)} violation(s)')
    return 1 if v else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
