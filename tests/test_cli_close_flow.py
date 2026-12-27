"""Exercise the delegated close against real scripts with all side effects in temp HOME.

Intent: a delegated close has no operator scores, so it seals the session without a Ghost
Hours row. Source: the owner's 2026-12-26 ruling that the log takes only the operator's own
scores, and the owner's standing choice that closing a session asks for no scores.
"""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'collection/closing-time/scripts/cli-close.py'
spec = importlib.util.spec_from_file_location('close_fixtures', Path(__file__).with_name('test_cli_extractor.py'))
fixtures = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixtures)
SID = fixtures.SID
# A delegated row as the close wrote it before 2026-12-26.
OLD_ROW = {
    'session_id': SID, 'schema_version': '1.0', 'ts': '2026-09-04T12:03:00Z', 'date': '2026-09-04',
    'type': 'speed', 'entry_class': 'human', 'human_mins': 2, 'gh_mins': 10, 'desc': 'Shipped adapter',
    'source': 'codex-cli', 'seat': 'assistant-b', 'tags': ['operator-override-fill'],
    'fwc': 7, 'fwc_source': 'eom-blind', 'fwc_eom': 4, 'note': 'Ship the adapter',
}


class CloseFlowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.gh_log = self.root / 'measurements.jsonl'
        self.env = {**os.environ, 'HOME': str(self.root),
                    'GHOST_HOURS_LOG': str(self.gh_log),
                    'CLOSING_TIME_STATE': str(self.root / 'custom-state')}
        self.env.pop('CLOSING_TIME_UPSTREAM_DIR', None)
        self.binding = self.root / 'custom-state/closing-time-cli' / (SID + '.json')
        self.marker = self.root / 'custom-state/closing-time' / (SID + '.json')
        self.sheet = self.root / 'facts.md'
        self.sheet.write_text(f'Session {SID}\n')

    def call(self, *args, stdin=None, cwd=None):
        return subprocess.run([sys.executable, str(SCRIPT), *map(str, args)],
                              env=self.env, input=stdin, cwd=cwd, capture_output=True, text=True)

    def prepare(self, runtime='codex', sid=SID, score=4, via='stdin'):
        path = getattr(fixtures.ExtractorTests, runtime)(self)
        base = ['prepare', '--runtime', runtime, '--seat',
                {'claude': 'assistant-a', 'codex': 'assistant-b', 'grok': 'assistant-c'}[runtime],
                '--session-id', sid, '--transcript', path]
        if via == 'file':
            score_file = self.root / f'score-{sid}-{score}.txt'
            score_file.write_text(f'{score}\n', encoding='utf-8')
            return self.call(*base, '--blind-score-file', score_file)
        return self.call(*base, '--blind-score-stdin', stdin=f'{score}\n')

    def seal(self):
        return self.call('seal', '--binding', self.binding, '--fact-sheet', self.sheet)

    def assert_ok(self, result):
        self.assertEqual(result.returncode, 0, result.stderr)

    def rows(self, path):
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def events(self):
        return self.rows(self.root / '.closing-time/events.jsonl')

    def test_three_hosts_seal_unscored_without_a_row(self):
        for runtime, seat in [('claude', 'assistant-a'), ('codex', 'assistant-b'), ('grok', 'assistant-c')]:
            with self.subTest(runtime=runtime):
                self.assert_ok(self.prepare(runtime))
                result = self.seal()
                self.assert_ok(result)
                self.assertFalse(self.gh_log.exists())
                self.assertTrue(self.marker.exists())
                self.assertEqual([(e['type'], e['body']) for e in self.events()], [
                    ('closing_time_cli_facts_emitted',
                     f'mode=delegated fwc_mode=unscored seat={seat} runtime={runtime}')])
                self.assertEqual(json.loads(result.stdout)['session_id'], SID)
                self.assertNotIn('blind', result.stdout)
                self.binding.unlink()
                self.marker.unlink()
                (self.root / '.closing-time/events.jsonl').unlink()

    def test_agent_appraisal_cannot_reach_the_log(self):
        self.assert_ok(self.prepare())
        appraisal = self.root / 'appraisal.json'
        appraisal.write_text(json.dumps({'type': 'speed', 'gh_mins': 10, 'fwc': 7,
                                         'desc': 'Shipped adapter', 'note': 'Ship the adapter'}))
        self.sheet.write_text(f'Session {SID}\nAgent-estimated appraisal.\n')
        result = self.call('log', '--binding', self.binding, '--appraisal', appraisal,
                           '--fact-sheet', self.sheet)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.gh_log.exists())

    def test_wrong_session_cannot_seal_despite_newer_claude(self):
        fixtures.write_jsonl(self.root / '.claude/projects/example/newer.jsonl', [
            {'sessionId': 'newer', 'type': 'user', 'timestamp': fixtures.T1,
             'message': {'content': 'Another session'}}])
        result = self.prepare(sid='wrong-session')
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.binding.exists())
        self.assertFalse(self.marker.exists())
        self.assertEqual(self.events(), [])

    def test_missing_or_other_sessions_fact_sheet_cannot_seal(self):
        self.assert_ok(self.prepare())
        self.sheet.write_text('Session 99999999-9999-4999-8999-999999999999\n')
        self.assertNotEqual(self.seal().returncode, 0)
        self.sheet.unlink()
        self.assertNotEqual(self.seal().returncode, 0)
        self.assertFalse(self.marker.exists())
        self.assertEqual(self.events(), [])

    def test_retry_keeps_one_completion_and_original_blind_score(self):
        self.assert_ok(self.prepare())
        self.assert_ok(self.seal())
        original_marker = self.marker.read_bytes()
        self.assert_ok(self.prepare(score=9))
        self.assert_ok(self.seal())
        self.assertEqual(json.loads(self.binding.read_text())['blind_fwc'], 4)
        self.assertEqual(len(self.events()), 1)
        self.assertEqual(self.marker.read_bytes(), original_marker)

    def test_blind_score_cli_flag_is_rejected_even_with_matching_filename(self):
        """Source: blind protocol privacy; keep the blind score off argv and shell history."""
        path = fixtures.ExtractorTests.codex(self)
        # Create a file named '4' in cwd so neither the old flag nor any option abbreviation can read it.
        (self.root / '4').write_text('4\n', encoding='utf-8')
        result = self.call('prepare', '--runtime', 'codex', '--seat', 'assistant-b',
                           '--session-id', SID, '--transcript', path, '--blind-score', '4',
                           cwd=self.root)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.binding.exists())
        self.assertFalse(self.marker.exists())

    def test_blind_score_file_locks_score_off_argv_and_keeps_original_on_retry(self):
        """Source: blind protocol privacy; private file input locks blind_fwc without stdout exposure."""
        first = self.prepare(score=6, via='file')
        self.assert_ok(first)
        self.assertNotIn('blind_fwc', first.stdout)
        self.assertEqual(json.loads(self.binding.read_text())['blind_fwc'], 6)
        self.assert_ok(self.prepare(score=2, via='file'))
        self.assertEqual(json.loads(self.binding.read_text())['blind_fwc'], 6)

    def test_invalid_or_missing_blind_score_rejected_without_echoing_input(self):
        """Source: blind protocol privacy; reject bad scores cleanly without echoing input to stderr."""
        path = fixtures.ExtractorTests.codex(self)
        base = ['prepare', '--runtime', 'codex', '--seat', 'assistant-b',
                '--session-id', SID, '--transcript', path]
        expected_err = 'Close incomplete: Blind score must be an integer from 1 to 10'
        for raw in ('', '0', '11', '-1', '04', '4.5', '4\n5', 'secret99', '4\n' + (' ' * 80) + 'x'):
            with self.subTest(raw=raw[:16]):
                res = self.call(*base, '--blind-score-stdin', stdin=raw)
                self.assertNotEqual(res.returncode, 0)
                self.assertEqual(res.stderr.strip(), expected_err)
                self.assertEqual(res.stdout, '')
                self.assertFalse(self.binding.exists())

        binary_file = self.root / 'binary.score'
        binary_file.write_bytes(b'\xff\xfe4\n')
        bad_bytes = self.call(*base, '--blind-score-file', binary_file)
        self.assertNotEqual(bad_bytes.returncode, 0)
        self.assertEqual(bad_bytes.stderr.strip(), expected_err)
        self.assertFalse(self.binding.exists())

        missing = self.call(*base, '--blind-score-file', self.root / 'does-not-exist.score')
        self.assertNotEqual(missing.returncode, 0)
        self.assertFalse(self.binding.exists())

        neither = self.call(*base)
        self.assertNotEqual(neither.returncode, 0)
        self.assertFalse(self.binding.exists())

        both = self.call(*base, '--blind-score-stdin', '--blind-score-file', self.root / 'any.score', stdin='4\n')
        self.assertNotEqual(both.returncode, 0)
        self.assertFalse(self.binding.exists())

    def test_close_leaves_a_row_logged_before_the_ruling_as_it_is(self):
        self.gh_log.write_text(json.dumps(OLD_ROW) + '\n')
        before = self.gh_log.read_bytes()
        self.assert_ok(self.prepare())
        self.assert_ok(self.seal())
        self.assertEqual(self.gh_log.read_bytes(), before)

    def test_export_preserves_local_legacy_and_strips_seat(self):
        self.gh_log.write_text(json.dumps(OLD_ROW) + '\n')
        before = self.gh_log.read_bytes()
        result = subprocess.run(['bash', str(ROOT / 'scripts/ghost-hours-share.sh'), '--yes'],
                                env=self.env, text=True, capture_output=True)
        self.assert_ok(result)
        exported = json.loads(next((self.root / 'share').glob('*-export.json')).read_text())
        self.assertEqual(exported['entries'][0]['fwc_source'], 'agent-blind')
        self.assertNotIn('seat', exported['entries'][0])
        self.assertNotIn('session_id', exported['entries'][0])
        self.assertEqual(self.gh_log.read_bytes(), before)


if __name__ == '__main__':
    unittest.main()
