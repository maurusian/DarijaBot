import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch, call

import welcome as w


class WelcomeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / 'save_users_initial.txt').touch()
        self.site = Mock()
        self.site.recentchanges.return_value = []
        self.sleep = Mock()
        self.accounts = Mock(return_value=[])
        self.user = Mock()
        self.user.groups.return_value = []
        self.talk = self.user.getUserTalkPage.return_value
        self.talk.text = ''
        self.talk.exists.return_value = False
        for obj, attr, value in [
                (w, 'site', self.site), (w, 'local_folder', str(self.root)),
                (w, 'sleep', self.sleep), (w, 'get_new_users', self.accounts),
                (w, 'get_time_string', lambda: 'now'),
                (w.pywikibot, 'User', Mock(return_value=self.user))]:
            patcher = patch.object(obj, attr, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.runtime = self.root / 'runtime'
        self.job = w.WelcomeRun(self.runtime)
        self.error = w.pywikibot.exceptions.ServerError('503 Service Unavailable')

    def test_direct_editors_and_backoff(self):
        self.site.recentchanges.return_value = [{'user': 'A'}, {'user': 'A'}, {}]
        self.talk.exists.side_effect = [self.error] * 3 + [False]
        self.job.execute(['-l'])
        self.assertEqual(self.sleep.call_args_list, [call(10), call(30), call(60)])
        self.talk.save.assert_called_once()
        self.assertIn('A', self.job.history)
        self.talk.contributors.assert_not_called()

    def test_exhausted_read_continues_and_retries(self):
        self.talk.exists.side_effect = [self.error] * 4 + [False]
        self.site.recentchanges.return_value = [{'user': 'A'}, {'user': 'B'}]
        self.job.execute(['-l'])
        self.assertIn('B', self.job.history)
        again = w.WelcomeRun(self.runtime)
        self.assertIn('A', again.pending)
        self.talk.text = ''
        self.talk.exists.side_effect = None
        again.execute([])
        self.assertIn('A', again.history)
        self.assertFalse(again.pending)

    def test_ambiguous_save_rechecks_talk(self):
        self.talk.save.side_effect = self.error
        self.job.visit('A', True)
        w.WelcomeRun(self.runtime).execute([])
        self.talk.save.assert_called_once()
        self.sleep.assert_not_called()

    @patch('welcome.traceback.print_exc')
    def test_interrupted_feed_still_welcomes_new_accounts(self, trace):
        def feed(**kwargs):
            for _ in range(25):
                yield {'timestamp': '2026-12-16T00:01:02Z'}
            raise self.error
        self.site.recentchanges.side_effect = feed
        self.accounts.return_value = [Mock(username='New')]
        with self.assertRaises(RuntimeError):
            self.job.execute(['-l'])
        self.assertEqual((self.runtime / 'last_run.txt').read_text(), '2026-12-16 00:01:02')
        self.assertIn('New', self.job.history)
        self.assertEqual(self.site.recentchanges.call_count, 4)
