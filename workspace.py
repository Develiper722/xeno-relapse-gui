"""A live, nonrecursive index of the selected local text workspace."""
from typing import NamedTuple

import gi

gi.require_version('Gtk', '4.0')
from gi.repository import Gio, GLib, Gtk


EXTENSIONS = frozenset('txt lua luau md json css py js xml toml ini log csv'.split())
MAX_SIZE = 4 * 1024 * 1024
_ATTRIBUTES = ('standard::name,standard::type,standard::is-symlink,'
               'standard::is-hidden,standard::size,time::modified,time::modified-usec')


class WorkspaceFile(NamedTuple):
    file: Gio.File
    name: str
    size: int
    modified: int
    extension: str


def _entries(directory):
    """Read only enumerated metadata. The editor validates text when opened."""
    entries = []
    for info in directory:
        if (info.get_file_type() != Gio.FileType.REGULAR or info.get_is_symlink()
                or info.get_is_hidden() or info.get_size() > MAX_SIZE):
            continue
        name = info.get_name()
        stem, _, suffix = name.rpartition('.')
        extension = suffix.lower()
        if not stem or name.startswith('.') or extension not in EXTENSIONS:
            continue
        # Native filenames may contain control characters and surrogate-escaped
        # bytes that don't round-trip through a one-line UTF-8 GTK label.
        if any(ord(c) < 32 or 0xDC80 <= ord(c) <= 0xDCFF for c in name):
            continue
        file = info.get_attribute_object('standard::file')
        modified = info.get_attribute_uint64('time::modified')
        micros = info.get_attribute_uint32('time::modified-usec')
        entry = WorkspaceFile(file, name, info.get_size(), modified, extension)
        entries.append(((-modified, -micros, name.casefold(), name), entry))
    entries.sort(key=lambda pair: pair[0])
    return [entry for _, entry in entries]


class Workspace:
    def __init__(self):
        self.folder = None
        self.files = []
        self.error = None
        self.loading = False
        self.on_change = None
        self._monitor = None
        self._directory = None
        self._timer = 0
        self._pending = False

    def _notify(self):
        if self.on_change:
            self.on_change()

    def set_folder(self, folder):
        self._stop()
        self.files = []
        self.error = None
        if folder is None or not folder.is_native():
            if folder is not None:
                self.error = 'Choose a local workspace folder.'
            self._notify()
            return
        self.folder = folder
        self.refresh()

    def refresh(self):
        if self.folder is None:
            return
        if self._monitor is None:
            # DirectoryList's built-in monitoring can miss in-place writes.
            # One GIO watch covers those and atomic saves, coalesced into one scan.
            try:
                self._monitor = self.folder.monitor_directory(
                    Gio.FileMonitorFlags.WATCH_MOVES, None)
                self._monitor.connect('changed', self._changed)
            except GLib.Error:
                # Manual refresh remains available on volumes without a monitor.
                pass
        self._cancel_timer()
        self._scan(True)

    def _scan(self, visible):
        if self._directory is not None:
            self._pending = True
            return
        directory = Gtk.DirectoryList.new(_ATTRIBUTES, None)
        directory.set_monitored(False)
        self._directory = directory
        self.loading = visible
        directory.connect('notify::loading', self._completed)
        directory.set_file(self.folder)
        if visible and self.loading:
            self._notify()

    def _completed(self, directory, _property):
        if directory is not self._directory or directory.is_loading():
            return
        self._directory = None
        self.loading = False
        error = directory.get_error()
        self.error = error.message if error else None
        self.files = [] if error else _entries(directory)
        if self._pending:
            self._pending = False
            self._scan(False)
        self._notify()

    def _changed(self, monitor, *args):
        if monitor is self._monitor and not self._timer:
            self._timer = GLib.timeout_add(120, self._rescan)

    def _rescan(self):
        self._timer = 0
        self._scan(False)
        return GLib.SOURCE_REMOVE

    def _cancel_timer(self):
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0

    def _stop(self):
        self._cancel_timer()
        self._pending = self.loading = False
        self.folder = None
        if self._monitor:
            self._monitor.cancel()
            self._monitor = None
        if self._directory is not None:
            old, self._directory = self._directory, None
            old.set_file(None)

    def close(self):
        self.on_change = None
        self._stop()
        self.files = []
        self.error = None
