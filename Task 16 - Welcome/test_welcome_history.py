import tempfile
import unittest
from pathlib import Path

from datetime import datetime, timedelta, timezone
from welcome_history import WelcomeHistory, checkpoint_start, save_checkpoint


class HistoryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.runtime = self.folder / 'runtime'
        self.seed = self.folder / 'save_users_initial.txt'
        self.seed.write_text('First Last\n', encoding='utf-8')

    def test_checkpoint_recovery(self):
        end = datetime(2026, 12, 13, 10, 30, 42, tzinfo=timezone.utc)
        for value in (None, '', 'broken', '2099-12-13 12:00'):
            with self.subTest(value=value):
                if value is not None:
                    self.runtime.mkdir(exist_ok=True)
                    (self.runtime / 'last_run.txt').write_text(value)
                self.assertEqual(checkpoint_start(self.folder, self.runtime, end),
                                 end - timedelta(days=1))
        save_checkpoint(self.runtime, end)
        self.assertEqual(checkpoint_start(self.folder, self.runtime, end), end)

    def test_checkpoint_migration(self):
        end = datetime(2026, 12, 13, 10, 30, 42, tzinfo=timezone.utc)
        legacy = self.folder / 'last_run.txt'
        legacy.write_text('2026-12-13 10:30')
        self.assertEqual(checkpoint_start(self.folder, self.runtime, end),
                         end.replace(second=0))
        save_checkpoint(self.runtime, end)
        self.assertEqual(checkpoint_start(self.folder, self.runtime, end), end)
        self.assertEqual(legacy.read_text(), '2026-12-13 10:30')

    def test_stale_checkpoint(self):
        end = datetime(2026, 12, 16, tzinfo=timezone.utc)
        save_checkpoint(self.runtime, datetime(2024, 4, 8, tzinfo=timezone.utc))
        self.assertEqual(checkpoint_start(self.folder, self.runtime, end), end - timedelta(days=1))

    def test_seed_and_restart(self):
        history = WelcomeHistory(self.folder, self.runtime)
        self.assertIn('First_Last', history)
        self.assertNotIn('First', history)
        history.record('اسم جديد')
        history.record('اسم_جديد')
        self.assertEqual(self.seed.read_text(encoding='utf-8'), 'First Last\n')
        self.seed.write_text('Another\n', encoding='utf-8')
        again = WelcomeHistory(self.folder, self.runtime)
        self.assertEqual(again.names, {'First Last', 'اسم جديد', 'Another'})
        self.assertEqual(len(again.path.read_text(encoding='utf-8').splitlines()), 3)

    def test_merge_legacy_without_overwriting_live(self):
        self.runtime.mkdir()
        live = self.runtime / 'save_users.txt'
        live.write_text('Existing', encoding='utf-8')
        (self.folder / 'save_users.txt').write_text('Legacy\nExisting', encoding='utf-8')
        WelcomeHistory(self.folder, self.runtime)
        before = live.read_bytes()
        history = WelcomeHistory(self.folder, self.runtime)
        self.assertEqual(history.names, {'Existing', 'Legacy', 'First Last'})
        self.assertEqual(before, live.read_bytes())
