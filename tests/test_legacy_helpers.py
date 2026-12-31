"""Run the archived sweep, secret-scan and resolve helpers for real in a scratch HOME and repo.

Intent: stored text and config are data, never code, and nothing auto-commits unless the
scanner finished clean. Source: the owner-approved December 2026 audit of these helpers.
"""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

SKILL = Path(__file__).resolve().parents[1] / 'collection/closing-time'
SETTLED = 1788523200  # 2026-09-04; sweep skips files younger than five minutes


class Scratch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.env = {**os.environ, 'HOME': str(self.root), 'CLOSING_TIME_STATE': str(self.root / 'state'),
                    'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1',
                    'GIT_AUTHOR_NAME': 'Example', 'GIT_AUTHOR_EMAIL': 'example@example.com',
                    'GIT_COMMITTER_NAME': 'Example', 'GIT_COMMITTER_EMAIL': 'example@example.com'}
        for name in ('PATTERNS_FILE', 'CLOSING_TIME_RESOLVED', 'CLOSING_TIME_UPSTREAM_DIR'):
            self.env.pop(name, None)


class SweepTests(Scratch):
    def setUp(self):
        super().setUp()
        self.skill = self.root / 'skill'
        shutil.copytree(SKILL, self.skill)
        self.patterns = self.skill / 'config/sensitivity-patterns.txt'
        self.repo = self.make_repo('notes')

    def git(self, *args, repo=None):
        return subprocess.run(['git', *args], cwd=repo or self.repo, env=self.env,
                              capture_output=True, text=True, check=True).stdout

    def make_repo(self, name):
        repo = self.root / name
        repo.mkdir()
        self.git('init', '-q', repo=repo)
        self.git('commit', '-q', '--allow-empty', '-m', 'start', repo=repo)
        return repo

    def add(self, name, text, repo=None):
        path = (repo or self.repo) / name
        path.write_text(text)
        os.utime(path, (SETTLED, SETTLED))

    def sweep(self, repo_column='~/notes', mode='worker', end='\n'):
        (self.skill / 'config/sweep-paths.conf').write_text(f'{repo_column} | *.md | false{end}')
        result = subprocess.run(['bash', str(self.skill / 'scripts/sweep.sh'), mode, 'tag'],
                                env=self.env, cwd=self.root, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        return (self.root / 'state/sweep/closing-sweep-tag.status').read_text()

    def commits(self, repo=None):
        return int(self.git('rev-list', '--count', 'HEAD', repo=repo))

    def assert_blocked(self, status, reason):
        self.assertIn(reason, status)
        self.assertEqual(self.commits(), 1)
        self.assertEqual(self.git('diff', '--cached', '--name-only'), '')

    def test_clean_file_commits(self):
        self.add('day.md', 'Planted the garlic.\n')
        self.assertIn('1 new file(s) auto-committed', self.sweep())
        self.assertEqual(self.commits(), 2)

    def test_secrets_block_the_commit(self):
        for name, text in (('key.md', 'AWS_ACCESS_KEY_ID=example\n'),
                           ('pem.md', '-----BEGIN ' + 'OPENSSH PRIVATE KEY-----\nexample\n')):
            with self.subTest(name=name):
                self.add(name, text)
                self.assert_blocked(self.sweep(), 'secret-scan blocked commit (1 matches')
                (self.repo / name).unlink()

    def test_secret_already_staged_under_an_accented_name_blocks_the_commit(self):
        self.add('café.md', 'GITHUB_TOKEN=example\n')
        self.git('add', 'café.md')
        self.add('day.md', 'Planted the garlic.\n')
        self.assert_blocked(self.sweep(), 'secret-scan blocked commit (1 matches')

    def test_scanner_that_cannot_finish_blocks_the_commit(self):
        self.add('key.md', 'AWS_ACCESS_KEY_ID=example\n')
        for label, patterns in (('missing', None), ('empty', '# none yet\n'), ('broken', 'AWS_(\n')):
            with self.subTest(patterns=label):
                self.patterns.unlink(missing_ok=True)
                if patterns is not None:
                    self.patterns.write_text(patterns)
                self.assert_blocked(self.sweep(), 'secret-scan failed (exit 2); commit blocked')

    def test_last_pattern_without_a_newline_still_counts(self):
        self.patterns.write_text('api_key\nAWS_SECRET')
        self.add('key.md', 'AWS_SECRET=example\n')
        self.assert_blocked(self.sweep(), 'secret-scan blocked commit')

    def test_scanner_reads_every_named_file(self):
        for name in ('last.md', '-dash.md', 'charset=binary.md'):
            with self.subTest(name=name):
                self.add(name, 'AWS_ACCESS_KEY_ID=example\n')
                result = subprocess.run(['bash', str(self.skill / 'scripts/secret-scan.sh')], input=name,
                                        env=self.env, cwd=self.repo, capture_output=True, text=True)
                self.assertEqual((result.returncode, result.stderr), (1, ''))
                self.assertIn(f'{name}:1:AWS_ACCESS_KEY_ID', result.stdout)

    def test_last_repo_without_a_newline_is_swept(self):
        self.add('day.md', 'Planted the garlic.\n')
        self.assertIn('1 new file(s) auto-committed', self.sweep(end=''))

    def test_repo_path_with_a_space_is_swept_and_pushed(self):
        repo = self.make_repo('field notes')
        self.git('init', '-q', '--bare', str(self.root / 'remote.git'), repo=repo)
        self.git('remote', 'add', 'origin', str(self.root / 'remote.git'), repo=repo)
        self.git('push', '-q', '-u', 'origin', 'HEAD', repo=repo)
        self.add('day.md', 'Planted the garlic.\n', repo=repo)
        self.assertIn('1 new file(s) auto-committed', self.sweep('  ~/field notes  '))
        self.assertEqual(self.commits(repo), 2)
        self.assertIn('pushed 1 commit(s)', self.sweep('  ~/field notes  ', mode='push'))

    def test_repo_path_is_never_run_as_code(self):
        self.sweep('~/notes$(touch${IFS}ran)')
        self.assertFalse((self.root / 'ran').exists())


class ResolveTests(Scratch):
    def resolve(self, *args, code=0):
        result = subprocess.run(['bash', str(SKILL / 'scripts/resolve.sh'), *args],
                                env=self.env, cwd=self.root, capture_output=True, text=True)
        self.assertEqual(result.returncode, code, result.stderr)
        return result.stdout

    def test_quotes_in_items_queries_and_paths_are_plain_text(self):
        self.env['CLOSING_TIME_RESOLVED'] = str(self.root / "it's done.jsonl")
        item = "Fix '''triple''' and \"double\" quotes \\"
        self.resolve('done', item, 'shipped')
        found = f'[done] "{item}" -- shipped ('
        self.assertIn(found, self.resolve('check', item.upper()))
        listed = self.resolve('list', '--days', '3')
        self.assertIn(found, listed)
        self.assertTrue(listed.endswith('\n\n1 items resolved in the last 3 days.\n'), listed)

    def test_arguments_never_run_as_python(self):
        self.resolve('park', 'Paint the fence', 'spring')
        code = "open('ran','w')"
        self.assertEqual(self.resolve('check', f"'''+str({code})+'''"), 'Not found in resolved items.\n')
        self.resolve('list', '--days', f"7' if {code} else '7", code=1)
        self.assertFalse((self.root / 'ran').exists())


if __name__ == '__main__':
    unittest.main()
