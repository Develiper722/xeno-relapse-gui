"""Check local editor storage without a display or user data."""
from functools import wraps
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

worker = __name__ == '__main__' and sys.argv[1:2] == ['--isolated']


def isolated(test):
    """GLib caches XDG locations, so run each test in a fresh interpreter."""
    @wraps(test)
    def run(self):
        if worker:
            return test(self)
        child = subprocess.run(
            [sys.executable, '-I', '-B', str(Path(__file__).resolve()),
             '--isolated', test.__qualname__],
            capture_output=True, text=True, timeout=15,
        )
        self.assertEqual(child.returncode, 0, child.stdout + child.stderr)
    return run


class LocalTests(unittest.TestCase):
    @isolated
    def test_defaults_are_private_and_read_only(self):
        self.assertEqual(api.load_settings(), {
            'font_size': 13, 'word_wrap': False, 'indent_width': 4,
            'directory': str(home / 'data' / 'xeno-gtk' / 'workspace'),
            'restore_tabs': False, 'hide_map': False, 'hide_numbers': False,
        })
        self.assertEqual(api.load_tabs(), ([], 0, 1))
        self.assertFalse(settings.exists())
        self.assertFalse(session.exists())

    @isolated
    def test_preference_groups_preserve_each_other(self):
        directory = str(home / 'My notes – 文字')
        api.save_directory(directory)
        api.save_editor(32, True, 8)
        api.save_restore(True)
        api.save_view(True, False)
        self.assertEqual(api.load_settings(), {
            'font_size': 32, 'word_wrap': True, 'indent_width': 8,
            'directory': directory, 'restore_tabs': True,
            'hide_map': True, 'hide_numbers': False,
        })
        self.assertEqual(settings.stat().st_mode & 0o777, 0o600)
        api.save_editor(8, False, 2)
        api.save_view(False, True)
        values = api.load_settings()
        self.assertEqual(values['font_size'], 8)
        self.assertEqual(values['indent_width'], 2)
        self.assertTrue(values['hide_numbers'])
        self.assertFalse(values['word_wrap'])
        self.assertFalse(values['hide_map'])
        self.assertEqual(values['directory'], directory)
        self.assertFalse((home / 'config' / 'other-app').exists())

    @isolated
    def test_invalid_settings_keep_previous_values(self):
        api.save_editor(17, True, 2)
        before = settings.read_bytes()
        for size, indent in [(7, 4), (33, 4), (13, 3)]:
            with self.assertRaises(OSError):
                api.save_editor(size, False, indent)
        for directory in ['', 'relative/path']:
            with self.assertRaises(OSError):
                api.save_directory(directory)
        self.assertEqual(settings.read_bytes(), before)
        settings.write_text('[Editor]\nfont-size=100\nindent-width=3\n')
        values = api.load_settings()
        self.assertEqual((values['font_size'], values['indent_width']), (13, 4))
        settings.write_text('bad file\n')
        with self.assertRaises(OSError):
            api.load_settings()

    @isolated
    def test_saved_files_round_trip_without_contents(self):
        paths = [home / 'one two.txt', home / 'é #%.txt']
        records = [(paths[0].as_uri(), 0), (paths[1].as_uri(), 31)]
        api.save_tabs(records, 1, 4)
        self.assertEqual(api.load_tabs(), (records, 1, 4))
        self.assertEqual(session.stat().st_mode & 0o777, 0o600)
        self.assertFalse((home / 'state' / 'other-app').exists())
        for path, row in zip(paths, json.loads(session.read_text())['tabs'], strict=True):
            self.assertEqual(row['name'], path.name)
            self.assertIsNone(row['text'])
            self.assertFalse(row['modified'])
            self.assertFalse(path.exists())
        api.save_tabs([], 0, 5)
        self.assertEqual(api.load_tabs(), ([], 0, 5))

    @isolated
    def test_reject_invalid_tabs_before_overwriting(self):
        uri = (home / 'example.txt').as_uri()
        saved = [(uri, 11)]
        api.save_tabs(saved, 0, 2)
        for invalid in ['relative', 'https://example.invalid/file', 'file://host/name',
                        'file:////host/name', 'file:///bad%00path', 'file:///file#part']:
            with self.subTest(uri=invalid), self.assertRaises(ValueError):
                api.save_tabs([(invalid, 0)], 0, 1)
        for args in [(saved * 2, 0, 1), ([(uri, -1)], 0, 1), (saved, -1, 1),
                     (saved, 1, 1), (saved, 0, 0), (saved * 513, 0, 1)]:
            with self.assertRaises(ValueError):
                api.save_tabs(*args)
        with self.assertRaises(TypeError):
            api.save_tabs([(uri, 'text')], 0, 1)
        self.assertEqual(api.load_tabs(), (saved, 0, 2))

    @isolated
    def test_malformed_session_is_rejected(self):
        api.save_tabs([((home / 'demo.txt').as_uri(), 0)], 0, 2)
        snapshot = json.loads(session.read_text())
        snapshot['tabs'][0]['uri'] = 'https://example.invalid/'
        session.write_text(json.dumps(snapshot))
        with self.assertRaises(ValueError):
            api.load_tabs()
        session.write_text('{')
        with self.assertRaises(OSError):
            api.load_tabs()
        self.assertEqual(session.read_text(), '{')

    @isolated
    def test_storage_failures_surface_as_os_errors(self):
        # A regular file in place of a directory also fails under root.
        (home / 'state').touch()
        (home / 'config').touch()
        with self.assertRaises(OSError):
            api.save_tabs([], 0, 1)
        with self.assertRaises(OSError):
            api.save_restore(True)


if worker:
    with tempfile.TemporaryDirectory(prefix='xeno-test-') as scratch:
        home = Path(scratch).resolve()
        os.environ['HOME'] = str(home)
        for key in ('config', 'data', 'state', 'cache'):
            os.environ[f'XDG_{key.upper()}_HOME'] = str(home / key)
        settings = home / 'config' / 'xeno-gtk' / 'settings.ini'
        session = home / 'state' / 'xeno-gtk' / 'session.json'
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        import local_storage as api
        unittest.main(argv=[sys.argv[0], sys.argv[2]])
elif __name__ == '__main__':
    unittest.main()
