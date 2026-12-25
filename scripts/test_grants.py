"""Exercise the local grant authority without reading any application UI."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'platform'))
import grants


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
