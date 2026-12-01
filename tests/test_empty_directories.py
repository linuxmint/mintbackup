"""Round-trip real directory trees through the backup and restore workers."""
import importlib.util
import os
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import Mock, patch

from gi.repository import GLib


class EmptyDirectoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.import_home = tempfile.TemporaryDirectory()
        path = Path(__file__).resolve().parents[1] / 'usr/lib/linuxmint/mintbackup/mintbackup.py'
        spec = importlib.util.spec_from_file_location('mintbackup', path)
        cls.module = importlib.util.module_from_spec(spec)
        with patch.object(GLib, 'get_user_special_dir', return_value=cls.import_home.name):
            spec.loader.exec_module(cls.module)

    @classmethod
    def tearDownClass(cls):
        cls.import_home.cleanup()

    def test_backup_restore_tree(self):
        for follow_links in (False, True):
            with self.subTest(follow_links=follow_links), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                home, dest, restored = [root / name for name in ('home', 'backups', 'restore')]
                for directory in (home, dest, restored):
                    directory.mkdir()
                for name in ('empty', 'nested/leaf', 'filled', '.hidden', '.included', 'excluded'):
                    (home / name).mkdir(parents=True)
                (home / 'filled/data').write_bytes(b'preserved data')
                (home / 'excluded/secret').write_text('excluded')
                (home / '.hidden/secret').write_text('hidden')
                (home / 'excluded-link').symlink_to(home / 'empty', target_is_directory=True)
                (home / 'linked-empty').symlink_to(home / 'empty', target_is_directory=True)
                (home / 'empty').chmod(0o750)
                app = self.module.MintBackup.__new__(self.module.MintBackup)
                app.home_directory, app.backup_dest = str(home), str(dest)
                app.follow_links = follow_links
                app.included_files = []
                app.included_dirs = [str(home / '.included')]
                app.excluded_files = []
                app.excluded_dirs = [str(home / 'excluded'), str(home / 'excluded-link')]
                app.errors = []
                app.settings = Mock()
                app.settings.get_string.return_value = 'tar'
                for name in ('set_widgets_before_backup', 'set_widgets_after_backup', 'set_progress',
                             'set_widgets_before_restore', 'set_widgets_after_restore', 'set_restore_progress'):
                    setattr(app, name, Mock())
                previous = os.getcwd()
                try:
                    with patch.object(self.module.GLib, 'idle_add', side_effect=lambda f, *args: f(*args)):
                        app.backup()
                        self.assertEqual(app.errors, [])
                        expected_count = 5 if follow_links else 4
                        with tarfile.open(app.filename) as archive:
                            expected = {
                                '.meta.mint', 'empty', 'nested/leaf',
                                'filled/data', '.included'}
                            if follow_links:
                                expected.add('linked-empty')
                            self.assertEqual(set(archive.getnames()), expected)
                        self.assertEqual(app.num_files, expected_count)
                        self.assertEqual(app.archived_files, expected_count)
                        app.home_directory = str(restored)
                        app.overwrite_existing_files = False
                        app.tar_archive = tarfile.open(app.filename)
                        app.restore()
                        self.assertEqual(app.errors, [])
                        self.assertEqual(app.restored_files, expected_count)
                        for name in ('empty', 'nested/leaf', '.included'):
                            self.assertTrue((restored / name).is_dir())
                        self.assertEqual((restored / 'empty').stat().st_mode & 0o777, 0o750)
                        self.assertEqual((restored / 'filled/data').read_bytes(), b'preserved data')
                        # Repeating a restore must also count existing directories correctly.
                        app.tar_archive = tarfile.open(app.filename)
                        app.restore()
                        self.assertEqual(app.errors, [])
                        self.assertEqual(app.restored_files, expected_count)
                finally:
                    os.chdir(previous)


if __name__ == '__main__':
    unittest.main()
