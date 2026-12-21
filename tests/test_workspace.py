"""Headless checks of the GTK/GIO workspace index in temporary directories."""
import os
from pathlib import Path
import tempfile
import unittest
import warnings

from workspace import Gio, GLib, MAX_SIZE, Workspace


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.folder = Gio.File.new_for_path(str(self.root))
        self.index = Workspace()
        self.addCleanup(self.index.close)

    def wait(self, predicate=lambda: True):
        """Run the event loop only until the next matching snapshot or deadline."""
        def ready():
            return not self.index.loading and predicate()
        if ready():
            return
        loop = GLib.MainLoop()
        self.index.on_change = lambda: loop.quit() if ready() else None
        timeout = GLib.timeout_source_new(3000)
        timeout.set_callback(lambda *_: loop.quit())
        timeout.attach(loop.get_context())
        try:
            with warnings.catch_warnings():
                # PyGObject on Python 3.14 still uses the old asyncio policy API.
                warnings.filterwarnings('ignore', category=DeprecationWarning,
                                        module=r'gi\.events', message=r"'asyncio\..*")
                loop.run()
        finally:
            timeout.destroy()
            self.index.on_change = None
        self.assertTrue(ready(), (self.index.error, self.index.files))

    def names(self):
        return [f.name for f in self.index.files]

    def test_metadata_and_filters(self):
        older = self.root / 'München.LUAU'
        older.write_text('Something')
        os.utime(older, (10, 10))
        valid = self.root / 'new file.md'
        with valid.open('wb') as stream:
            stream.truncate(MAX_SIZE)
        for name in ['.hidden.txt', 'temp.unknown', 'noext', 'bad\nname.txt', 'bad\udcee.txt']:
            (self.root / name).touch()
        (self.root / 'linked.py').symlink_to(valid)
        ignored_dir = self.root / 'sub.txt'
        ignored_dir.mkdir()
        (ignored_dir / 'child.txt').touch()
        with (self.root / 'large.lua').open('wb') as stream:
            stream.truncate(MAX_SIZE + 1)
        self.index.set_folder(self.folder)
        self.wait()
        self.assertIsNone(self.index.error)
        self.assertEqual(self.names(), [valid.name, older.name])
        first, second = self.index.files
        self.assertEqual(first.size, MAX_SIZE)
        self.assertEqual(second.modified, 10)
        self.assertEqual(second.extension, 'luau')
        self.assertEqual(second.file.get_path(), str(older))

    def test_monitor_creation_modification_rename_removal(self):
        self.index.set_folder(self.folder)
        self.wait()
        self.assertEqual(self.index.files, [])
        path = self.root / 'document.txt'
        path.write_text('abc')
        self.wait(lambda: self.names() == [path.name])
        path.write_text('changed on disk')
        self.wait(lambda: bool(self.index.files) and self.index.files[0].size == 15)
        new = path.rename(self.root / 'renamed.csv')
        self.wait(lambda: self.names() == [new.name])
        new.unlink()
        self.wait(lambda: not self.index.files)

    def test_switch_folders_and_disconnect(self):
        (self.root / 'old.json').touch()
        target = self.root / 'target'
        target.mkdir()
        (target / 'new.txt').touch()
        self.index.set_folder(self.folder)
        self.index.set_folder(self.folder.get_child('target'))
        self.wait()
        self.assertEqual(self.names(), ['new.txt'])
        self.index.refresh()
        self.index.set_folder(None)
        self.assertFalse(self.index.loading)
        self.assertEqual(self.index.files, [])
        self.assertIsNone(self.index.error)
        self.index.set_folder(self.folder)
        self.index.close()
        self.assertFalse(self.index.loading)
        self.assertEqual(self.index.files, [])

    def test_failed_lookup_and_explicit_refresh(self):
        self.index.set_folder(self.folder.get_child('absent'))
        self.wait()
        self.assertTrue(self.index.error)
        self.assertFalse(self.index.files)
        (self.root / 'absent').mkdir()
        self.index.refresh()
        self.wait()
        self.assertIsNone(self.index.error)
        self.index.set_folder(Gio.File.new_for_uri('https://example.invalid'))
        self.assertFalse(self.index.loading)
        self.assertTrue(self.index.error)
        self.assertEqual(self.index.files, [])


if __name__ == '__main__':
    unittest.main()
