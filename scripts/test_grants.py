"""Exercise the local grant authority without reading any application UI."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'platform'))
import grants
import media


class RecordingChecks(unittest.TestCase):
    def setUp(self):
        self.grant, self.target = Mock(), Mock()
        self.target.transform = {'windows': [{'scale': 1, 'origin': [30, 10]}]}
        self.target.captured_scope = (30, 10, 200, 100)
        self.scope = patch.object(media.live, '_scope', return_value=self.target.captured_scope)
        self.scope.start()
        self.addCleanup(self.scope.stop)
        self.window = [{'box': [0, 0, 200, 100], 'children': []}]

    def check(self):
        return media._check_mac_recording(self.grant, self.target, (200, 100))

    def test_reparent_during_stop(self):
        self.target.native.side_effect = [(self.window, ['ax_partial']),
                                          (self.window, ['ax_duplicate_reference']),
                                          (self.window, ['polling'])]
        self.assertEqual(self.check(), (200, 100))
        self.target.capture.assert_not_called()

    def test_busy_window_list_needs_a_fresh_complete_tree(self):
        self.target.native.side_effect = [([], ['ax_busy']), (self.window, [])]
        self.assertEqual(self.check(), (200, 100))
        self.target.native.side_effect = [([], ['ax_busy'])]*3
        with self.assertRaisesRegex(RuntimeError, 'INCOMPLETE_CAPTURE_TREE'):
            self.check()
        self.target.native.side_effect = [([], ['ax_busy']), ([], ['ax_permission_missing'])]
        with self.assertRaisesRegex(RuntimeError, 'CAPTURE_DENIED'):
            self.check()

    def test_incomplete_or_untrusted_never_publishes(self):
        self.target.native.return_value = self.window, ['ax_partial']
        with self.assertRaisesRegex(RuntimeError, 'INCOMPLETE_CAPTURE_TREE'):
            self.check()
        self.target.native.reset_mock()
        self.target.native.return_value = self.window, ['ax_permission_missing', 'ax_partial']
        with self.assertRaisesRegex(RuntimeError, 'CAPTURE_DENIED'):
            self.check()
        self.target.native.assert_called_once()
        self.window[0]['children'].append({'sensitive': True})
        with self.assertRaisesRegex(RuntimeError, 'CAPTURE_REDACTED'):
            self.check()

    def test_revocation_or_resize_during_retry(self):
        self.target.native.return_value = self.window, ['ax_partial']
        self.grant.check.side_effect = [None, None, RuntimeError('GRANT_REVOKED')]
        with self.assertRaisesRegex(RuntimeError, 'GRANT_REVOKED'):
            self.check()
        self.grant.check.side_effect = None
        self.target.native.return_value = self.window, []
        self.window[0]['box'][2] += 1
        with self.assertRaisesRegex(RuntimeError, 'STALE_FRAME'):
            self.check()

    def test_screenshot_only_captures_after_complete_read(self):
        self.target.native.side_effect = [(self.window, ['ax_partial']), (self.window, [])]
        self.grant.masks = []
        with patch.object(sys, 'platform', 'darwin'), patch.object(media.live, 'capture') as capture:
            capture.return_value = ('frame', {})
            self.assertEqual(media._frame(self.grant, self.target), 'frame')
            capture.assert_called_once_with(self.target, self.window)


class Permissions(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)/'private'
        env = patch.dict(os.environ, MAGISTER_GRANTS=str(self.directory))
        env.start()
        self.addCleanup(env.stop)
        self.issue = dict(op='grant', app='Editor', pid=os.getpid(), ttl=60)
        self.revoke = dict(op='revoke', app='Editor')

    def test_revoke_and_reissue(self):
        self.assertEqual(grants.manage(dict(op='list')), dict(grants=[]))
        result = grants.manage(self.issue)
        self.assertFalse(result['capture'] or result['sdk'])
        first = grants.Grant('Editor')
        first.check()
        with self.assertRaisesRegex(RuntimeError, '^GRANT_EXISTS$'):
            grants.manage(self.issue)
        first.check()
        self.assertEqual(grants.manage(self.revoke), {'app': 'Editor', 'revoked': True})
        with self.assertRaisesRegex(RuntimeError, '^GRANT_REVOKED$'):
            first.check()
        with self.assertRaisesRegex(RuntimeError, '^TARGET_NOT_GRANTED$'):
            grants.Grant('Editor')
        grants.manage(self.issue)
        grants.Grant('Editor').check()
        with self.assertRaisesRegex(RuntimeError, '^GRANT_REVOKED$'):
            first.check()

    def test_window_and_expiry(self):
        with patch('time.time_ns', return_value=10**12):
            public = grants.manage(dict(self.issue, window=31, masks=[[1, 2, 30, 40]]))
            self.assertEqual(grants.manage(dict(op='list'))['grants'], [dict(public, status='active')])
            self.assertTrue(public['capture'])
            self.assertEqual(public['maskCount'], 1)
            self.assertFalse({'id', 'birth', 'pin', 'masks'} & public.keys())
            held = grants.Grant('Editor')
            self.assertEqual(held.masks, [[1, 2, 30, 40]])
            self.assertEqual(held.window, 31)
            held.check()
            with patch('time.monotonic', return_value=float('inf')):
                with self.assertRaisesRegex(RuntimeError, '^GRANT_EXPIRED$'):
                    held.check()
        with patch('time.time_ns', return_value=10**12 + 60*10**9):
            with self.assertRaisesRegex(RuntimeError, '^GRANT_EXPIRED$'):
                held.check()
            with self.assertRaisesRegex(RuntimeError, '^GRANT_EXPIRED$'):
                grants.Grant('Editor')
            self.assertEqual(grants.manage(dict(op='list'))['grants'][0]['status'], 'GRANT_EXPIRED')

    def test_legacy_window_grants_remain_read_only(self):
        grants.manage(dict(self.issue, window=31))
        file, = self.directory.glob('*.grant')
        data = json.loads(file.read_text())
        data['version'] = 1
        for field in ('pointer', 'keyboard', 'record', 'output', 'outputIdentity'):
            del data[field]
        file.write_text(json.dumps(data))
        old = grants.Grant('Editor')
        old.check()
        self.assertTrue(old.public()['capture'])
        self.assertFalse(old.pointer or old.keyboard or old.record or old.output)
        self.assertFalse(old.public()['screenshot'])
        file.write_text(json.dumps(dict(data, pointer=True)))
        with self.assertRaisesRegex(RuntimeError, '^INVALID_GRANT$'):
            grants.Grant('Editor')

    def test_independent_window_capabilities(self):
        output = self.directory.parent/'captures'
        grants.manage(dict(self.issue, window=31, pointer=True))
        pointer = grants.Grant('Editor')
        self.assertTrue(pointer.pointer)
        self.assertFalse(pointer.keyboard or pointer.output or pointer.record)
        grants.manage(self.revoke)
        public = grants.manage(dict(self.issue, window=31, keyboard=True, output=str(output)))
        self.assertTrue(public['keyboard'] and public['screenshot'])
        self.assertFalse(public['pointer'] or public['record'])
        self.assertFalse({'output', 'outputIdentity'} & public.keys())
        self.assertTrue(output.is_dir())
        self.assertEqual(grants.manage(dict(op='list'))['grants'], [dict(public, status='active')])
        grants.manage(self.revoke)
        grants.manage(dict(self.issue, window=31, output=str(output), record=True))
        recording = grants.Grant('Editor')
        self.assertEqual(recording.output, str(output))
        self.assertTrue(recording.record)
        self.assertFalse(recording.app_audio or recording.public()['appAudio'])
        self.assertFalse(recording.keyboard or recording.pointer)
        recording.check()
        output.rename(output.with_name('original'))
        output.mkdir(mode=0o700)
        with self.assertRaisesRegex(RuntimeError, '^OUTPUT_DIRECTORY_UNSAFE$'):
            recording.check()
        with self.assertRaisesRegex(RuntimeError, '^OUTPUT_DIRECTORY_UNSAFE$'):
            grants.Grant('Editor')
        status, = grants.manage(dict(op='list'))['grants']
        self.assertEqual(status['status'], 'OUTPUT_DIRECTORY_UNSAFE')
        grants.manage(self.revoke)
        with self.assertRaisesRegex(RuntimeError, '^GRANT_REVOKED$'):
            recording.check()

    def test_app_audio_is_separate_and_unmasked(self):
        args = dict(self.issue, window=31, output=str(self.directory.parent/'media'), appAudio=True)
        for request in (args, dict(args, record=True, masks=[[1, 2, 3, 4]]),
                        dict(args, record=True, appAudio=1)):
            with self.assertRaisesRegex(RuntimeError, '^INVALID_GRANT$'):
                grants.manage(request)
        if sys.platform not in ('darwin', 'win32'):
            with self.assertRaisesRegex(RuntimeError, '^INVALID_GRANT$'):
                grants.manage(dict(args, record=True))
            return
        grant = grants.manage(dict(args, record=True))
        self.assertTrue(grant['appAudio'])
        session = grants.Grant('Editor')
        self.assertTrue(session.app_audio)
        grants.manage(self.revoke)
        with self.assertRaisesRegex(RuntimeError, '^GRANT_REVOKED$'):
            session.check()

    def test_output_separate_from_registry(self):
        with self.assertRaisesRegex(RuntimeError, '^OUTPUT_DIRECTORY_UNSAFE$'):
            grants.manage(dict(self.issue, window=31, output=str(self.directory)))
        self.assertEqual(grants.manage(dict(op='list'))['grants'], [])

    def test_process_lifetime(self):
        with subprocess.Popen([sys.executable, '-c', 'import sys; sys.stdin.read()'],
                              stdin=subprocess.PIPE) as child:
            try:
                grants.manage(dict(self.issue, pid=child.pid))
                held = grants.Grant('Editor')
                held.check()
                with patch.object(grants, '_birth', return_value='replacement'):
                    with self.assertRaisesRegex(RuntimeError, '^TARGET_CHANGED$'):
                        held.check()
            finally:
                child.communicate(timeout=10)
        with self.assertRaisesRegex(RuntimeError, '^TARGET_GONE$'):
            held.check()

    def test_unsafe_requests(self):
        for changes in (dict(app='../other'), dict(app='StudioDemo'), dict(app=''),
                        dict(pid=0), dict(pid=True), dict(ttl=0), dict(ttl=86401),
                        dict(window=0), dict(sdk='relative'), dict(window=1, sdk=str(self.directory)),
                        dict(pointer=True), dict(keyboard=True), dict(output=str(self.directory)),
                        dict(sdk=str(self.directory), pointer=True), dict(window=1, record=True),
                        dict(window=1, output='relative'), dict(window=1, output=True),
                        dict(window=1, keyboard=1), dict(window=1, pointer='yes'),
                        dict(window=1, output=str(self.directory), record=1),
                        dict(masks=[[1, 2, 3, 4]]), dict(window=1, masks=[[0, 0, 0, 1]]),
                        dict(window=1, masks=[[1, 2, 3, 4]]*65)):
            with self.subTest(changes=changes), self.assertRaisesRegex(RuntimeError, '^INVALID_GRANT$'):
                grants.manage(dict(self.issue, **changes))
        self.assertFalse(self.directory.exists())
        for value in ('', 'relative'):
            with patch.dict(os.environ, MAGISTER_GRANTS=value):
                with self.assertRaisesRegex(RuntimeError, '^GRANT_DIRECTORY_REQUIRED$'):
                    grants.manage(self.issue)

    def test_missing_malformed_and_replaced_records(self):
        grants.manage(self.issue)
        held = grants.Grant('Editor')
        file, = self.directory.glob('*.grant')
        initial = file.read_text()
        file.write_text(json.dumps(dict(json.loads(initial), window=91)))
        with self.assertRaisesRegex(RuntimeError, '^GRANT_REVOKED$'):
            held.check()
        for invalid in ('{}', '[]', '['*2000, ' '*20000, initial[:10]):
            file.write_text(invalid)
            with self.assertRaisesRegex(RuntimeError, '^INVALID_GRANT$'):
                grants.Grant('Editor')
        grants.manage(self.revoke)

    @unittest.skipIf(os.name == 'nt', 'Unix owner and permission modes')
    def test_output_directory_access_changes(self):
        output = self.directory.parent/'captures'
        request = dict(self.issue, window=31, output=str(output))
        grants.manage(request)
        held = grants.Grant('Editor')
        self.assertFalse(output.stat().st_mode & 0o077)
        output.chmod(0o755)
        with self.assertRaisesRegex(RuntimeError, '^OUTPUT_DIRECTORY_UNSAFE$'):
            held.check()
        output.chmod(0o700)
        original = output.rename(output.with_name('original'))
        output.symlink_to(original, target_is_directory=True)
        with self.assertRaisesRegex(RuntimeError, '^OUTPUT_DIRECTORY_UNSAFE$'):
            held.check()
        grants.manage(self.revoke)
        with self.assertRaisesRegex(RuntimeError, '^OUTPUT_DIRECTORY_UNSAFE$'):
            grants.manage(request)

    @unittest.skipIf(os.name == 'nt', 'Unix owner and permission modes')
    def test_shared_directory_and_symlinks(self):
        self.directory.mkdir(mode=0o700)
        self.directory.chmod(0o755)
        with self.assertRaisesRegex(RuntimeError, '^GRANT_DIRECTORY_UNSAFE$'):
            grants.manage(self.issue)
        self.directory.chmod(0o700)
        grants.manage(self.issue)
        file, = self.directory.glob('*.grant')
        file.chmod(0o644)
        with self.assertRaisesRegex(RuntimeError, '^INVALID_GRANT$'):
            grants.Grant('Editor')
        file.chmod(0o600)
        copy = file.rename(file.with_suffix('.copy'))
        file.symlink_to(copy)
        with self.assertRaisesRegex(RuntimeError, '^INVALID_GRANT$'):
            grants.Grant('Editor')
        target = self.directory.rename(self.directory.with_name('moved'))
        self.directory.symlink_to(target)
        with self.assertRaisesRegex(RuntimeError, '^GRANT_DIRECTORY_UNSAFE$'):
            grants.manage(self.issue)


if __name__ == '__main__':
    unittest.main()
