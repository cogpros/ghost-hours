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

    def call(self, *args, cwd=None):
        return subprocess.run([sys.executable, str(SCRIPT), *map(str, args)],
                              env=self.env, cwd=cwd, capture_output=True, text=True)

    def prepare(self, runtime='codex', sid=SID, *extra):
        path = getattr(fixtures.ExtractorTests, runtime)(self)
        return self.call('prepare', '--runtime', runtime, '--seat',
                         {'claude': 'assistant-a', 'codex': 'assistant-b', 'grok': 'assistant-c'}[runtime],
                         '--session-id', sid, '--transcript', path, *extra)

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

    def test_retry_keeps_one_completion(self):
        self.assert_ok(self.prepare())
        self.assert_ok(self.seal())
        original_marker = self.marker.read_bytes()
        self.assert_ok(self.prepare())
        self.assert_ok(self.seal())
        self.assertEqual(len(self.events()), 1)
        self.assertEqual(self.marker.read_bytes(), original_marker)

    def test_delegated_close_neither_takes_nor_keeps_an_agent_score(self):
        """Source: the owner's 2026-12-27 ask to stop collecting a score that nothing reads."""
        score_file = self.root / 'silent-score'
        score_file.write_text('4\n', encoding='utf-8')
        self.assertNotEqual(self.prepare('codex', SID, '--blind-score-file', score_file).returncode, 0)
        self.assertFalse(self.binding.exists())
        self.assert_ok(self.prepare())
        self.assertEqual([key for key in json.loads(self.binding.read_text()) if 'blind' in key or 'fwc' in key], [])

    def test_binding_an_earlier_version_saved_with_a_score_still_seals(self):
        """Source: closes prepared before 2026-12-27 hold blind_fwc and may be sealed after an update."""
        self.assert_ok(self.prepare())
        saved = json.loads(self.binding.read_text())
        self.binding.write_text(json.dumps({**saved, 'blind_fwc': 4}))
        self.assert_ok(self.prepare())
        self.assert_ok(self.seal())
        self.assertTrue(self.marker.exists())

    def test_close_leaves_a_row_logged_before_the_ruling_as_it_is(self):
        self.gh_log.write_text(json.dumps(OLD_ROW) + '\n')
        before = self.gh_log.read_bytes()
        self.assert_ok(self.prepare())
        self.assert_ok(self.seal())
        self.assertEqual(self.gh_log.read_bytes(), before)

    def test_export_preserves_local_legacy_and_strips_seat(self):
        # An agent-supplied score ships only after a look-back.
        look_back = {'type': 'retrospection', 'schema_version': '1.0', 'ts': '2026-10-04T12:00:00Z',
                     'session_id': SID, 'fwr': 6, 'fwr_source': 'manual', 'source': 'codex-cli'}
        self.gh_log.write_text(json.dumps(OLD_ROW) + '\n' + json.dumps(look_back) + '\n')
        before = self.gh_log.read_bytes()
        result = subprocess.run(['bash', str(ROOT / 'scripts/ghost-hours-share.sh'), '--yes'],
                                env=self.env, text=True, capture_output=True)
        self.assert_ok(result)
        exported = json.loads(next((self.root / 'share').glob('*-export.json')).read_text())
        self.assertEqual(exported['entries'][0]['fwc_source'], 'agent-blind')
        self.assertNotIn('seat', exported['entries'][0])
        self.assertNotIn('session_id', exported['entries'][0])
        self.assertEqual(self.gh_log.read_bytes(), before)

    def test_binding_path_may_start_with_a_tilde(self):
        """Source: December 2026 audit; seal expanded every path but this one."""
        self.assert_ok(self.prepare())
        self.assert_ok(self.call('seal', '--binding', '~/' + str(self.binding.relative_to(self.root)),
                                 '--fact-sheet', self.sheet))
        self.assertTrue(json.loads(self.binding.read_text())['event_emitted'])

    def test_interrupted_grok_session_prepares_and_seals(self):
        """Source: the owner's ask that an interrupted Grok session can still be closed."""
        path = fixtures.ExtractorTests.interrupted_grok(self)
        self.assert_ok(self.call('prepare', '--runtime', 'grok', '--seat', 'assistant-c',
                                 '--session-id', SID, '--transcript', path))
        self.assert_ok(self.seal())
        self.assertEqual(json.loads(self.marker.read_text())['session_id'], SID)

    def mark(self, *args):
        return subprocess.run(['bash', str(SCRIPT.with_name('mark-closed.sh')), *args],
                              env=self.env, capture_output=True, text=True)

    def test_marker_refuses_an_id_that_could_leave_its_folder(self):
        """Source: December 2026 audit; the ID names the marker file."""
        state = self.root / 'custom-state'
        for sid in ('../escaped', 'a/b', '.hidden', f'{SID}\nmore', 'é', 'a' * 161):
            with self.subTest(sid=sid):
                result = self.mark(sid)
                self.assertEqual(result.returncode, 1)
                self.assertNotIn(sid, result.stderr)
                self.assertFalse(state.exists())
        state.mkdir()
        (state / 'current-session-id.txt').write_text('../escaped\n')
        self.assertEqual(self.mark().returncode, 1)
        self.assertEqual([p.name for p in state.iterdir()], ['current-session-id.txt'])

    def test_marker_accepts_the_longest_allowed_id(self):
        sid = 'a' * 160
        self.assert_ok(self.mark(sid))
        self.assertEqual(json.loads((self.marker.parent / f'{sid}.json').read_text())['session_id'], sid)


if __name__ == '__main__':
    unittest.main()
