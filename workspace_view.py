"""Workspace browser and dashboard for the local editor."""
from datetime import datetime
from pathlib import Path

from gi.repository import Gio, GLib, Gtk as G, Pango
from ui import box, btn, describe, fill, label, page, scroll, space, style, symbol, texture
from workspace import Workspace


def short(text, css='', width=1):
    title = fill(label(text, css))
    title.set_single_line_mode(True)
    title.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
    title.set_max_width_chars(width)
    if len(text) > 32:
        title.set_tooltip_text(text)
    return title


def action(icon, text, callback, css=''):
    contents = box(symbol(icon), label(text), gap=8)
    contents.set_halign(G.Align.CENTER)
    return btn(contents, callback, css)


def strip(container):
    while (child := container.get_first_child()) is not None:
        container.remove(child)


def doc_icon(extension):
    name = {'json': 'braces', 'md': 'book', 'txt': 'page', 'log': 'page',
            'csv': 'list', 'luau': 'luau', 'lua': 'luau'}.get(extension, 'code')
    tile = box(symbol(name, 18), c='file-icon file-' + name)
    tile.set_valign(G.Align.CENTER)
    return tile


def file_time(timestamp):
    date = datetime.fromtimestamp(timestamp)
    today = datetime.now().date()
    if date.date() == today:
        return date.strftime('Today, %H:%M')
    if date.year != today.year:
        return date.strftime('%d %b %Y')
    return date.strftime('%d %b, %H:%M')


def entry_button(item, open_file):
    details = short(item.name, 'file-name')
    size = label(GLib.format_size(item.size), 'small-meta')
    size.set_size_request(78, -1)
    changed = label(file_time(item.modified), 'small-meta')
    changed.set_size_request(108, -1)
    return describe(btn(box(doc_icon(item.extension), details, size, changed,
                            symbol('right', 15), gap=14),
                        lambda: open_file(item.file), 'file-row'), 'Open ' + item.name)


class Files:
    """Share one live folder model between the sidebar, dashboard and Scripthub."""
    def __init__(self, prefs, navigate):
        self.prefs = prefs
        self.editor = prefs.editor
        self.navigate = navigate
        self.index = Workspace()
        self.query = G.Entry(placeholder_text='Search workspace files', hexpand=True, width_chars=8)
        self.query.update_property([G.AccessibleProperty.LABEL], ['Search workspace files'])
        self.query.connect('changed', self.reset)
        self.query.connect('activate', self.activate)
        self.order = describe(G.DropDown.new_from_strings(['Last modified', 'Name', 'Size']), 'Sort files')
        self.order.connect('notify::selected', self.reset)
        self.name = short('', 'folder-name')
        self.path = short('', 'small-meta')
        self.badge = label('', 'small-meta')
        self.switch = G.Stack(hexpand=True, vexpand=True)
        self.rows = box(v=True, c='file-group')
        self.folder_label = short('Workspace', 'folder-caption')
        self.offset = 0
        self.matches = []
        self.discover_button = btn('Examples', lambda: self.choose_view('Examples'), 'segment')
        self.local_button = btn('Workspace', lambda: self.choose_view('Workspace'), 'segment')
        self.count = label('', 'small-meta')
        self.prev = describe(btn(symbol('left'), lambda: self.paginate(-1), 'square'), 'Previous files')
        self.next = describe(btn(symbol('right'), lambda: self.paginate(1), 'square'), 'Next files')
        self.pager = box(self.count, space(), self.prev, self.next, gap=6, c='pager')
        self.library = self.make_browser()
        self.index.on_change = self.update
        self.prefs.on_folder_changed = self.set_folder
        self.set_folder()

    def set_folder(self):
        path = self.prefs.values['directory']
        folder = Gio.File.new_for_path(path)
        has_folder = self.editor.workspace_folder is not None
        name = (folder.get_basename() or path) if has_folder else 'Choose a folder'
        for widget, text in ((self.path, path if has_folder else 'No folder selected'),
                             (self.name, name if has_folder else 'Local files'),
                             (self.folder_label, name)):
            widget.set_text(text)
            widget.set_tooltip_text(path if has_folder else None)
        self.offset = 0
        self.query.set_text('')
        self.index.set_folder(folder if has_folder else None)

    def make_browser(self):
        self.folder_button = btn('Choose folder', self.prefs.choose_folder)
        self.refresh_button = describe(btn(symbol('refresh'), self.refresh, 'square'), 'Refresh files')
        row = box(symbol('folder', 20), box(self.name, self.path, v=True, gap=2),
                  self.refresh_button, self.folder_button, gap=12, c='folder-line')
        self.clear_query = describe(btn(symbol('x'), lambda: self.query.set_text(''), 'square flat'),
                                    'Clear search')
        bar = box(symbol('search', 17), self.query, self.clear_query, gap=6, c='files-search')
        return box(row, box(fill(bar), self.order, gap=10), self.rows, self.pager,
                   v=True, gap=14)

    def refresh(self):
        if self.index.folder:
            self.index.refresh()
        else:
            self.prefs.sync_folder()

    def open_browser(self, focus=False):
        self.navigate(2)
        self.choose_view('Workspace')
        if focus:
            self.query.grab_focus()
            self.query.select_region(0, -1)

    def choose_view(self, view):
        self.switch.set_visible_child_name(view)
        for b in (self.local_button, self.discover_button):
            (b.add_css_class if b.get_child().get_text() == view else b.remove_css_class)('chosen')

    def hub(self, examples):
        self.switch.set_vhomogeneous(False)
        close = btn('Back to Scripthub', lambda: self.choose_view('Examples'))
        panel = box(box(label('Workspace', 'section-title'), space(), close), self.library,
                    v=True, gap=20, c='library-content')
        self.switch.add_named(scroll(panel), 'Workspace')
        self.switch.add_named(examples, 'Examples')
        self.choose_view('Examples')
        return self.switch

    def reset(self, *_):
        self.offset = 0
        self.update_browser()

    def activate(self, *_):
        if self.matches:
            self.editor.open_file(self.matches[self.offset].file)

    def paginate(self, direction):
        self.offset += direction * 30
        self.update_browser()
        pane = self.library.get_ancestor(G.ScrolledWindow)
        if pane:
            pane.get_vadjustment().set_value(0)

    def update_browser(self):
        configured = self.index.folder is not None
        self.refresh_button.set_visible(configured)
        self.folder_button.set_visible(configured)
        self.order.set_sensitive(configured)
        words = self.query.get_text().casefold().split()
        self.clear_query.set_visible(bool(words))
        files = [f for f in self.index.files if all(w in f.name.casefold() for w in words)]
        order = self.order.get_selected()
        if order == 1:
            files.sort(key=lambda f: f.name.casefold())
        elif order == 2:
            files.sort(key=lambda f: -f.size)
        self.matches = files
        total = len(files)
        self.offset = min(max(0, self.offset), max(0, (total - 1) // 30) * 30)
        strip(self.rows)
        for item in files[self.offset:self.offset + 30]:
            self.rows.append(entry_button(item, self.editor.open_file))
        if not files:
            self.rows.append(self.empty(bool(words)))
        self.pager.set_visible(total > 0)
        self.prev.set_visible(total > 30)
        self.next.set_visible(total > 30)
        self.prev.set_sensitive(self.offset > 0)
        self.next.set_sensitive(self.offset + 30 < total)
        part = f'{self.offset + 1}–{min(total, self.offset + 30)} of ' if total > 30 else ''
        self.count.set_text(f"{part}{total} file{'s' if total != 1 else ''}")

    def empty(self, searching=False, compact=False):
        if self.index.loading:
            title, details, action_name, action_fn = 'Loading files…', '', '', None
        elif self.index.error:
            title, details = 'Folder unavailable', 'Choose a different workspace folder.'
            action_name, action_fn = 'Choose folder', self.prefs.choose_folder
        elif self.index.folder is None:
            title, details = 'Choose a workspace', 'Browse local scripts and text files in one folder.'
            action_name, action_fn = 'Choose folder', self.prefs.choose_folder
        elif searching:
            title, details = 'No matching files', 'Try a shorter filename or a different extension.'
            action_name, action_fn = 'Clear search', lambda: self.query.set_text('')
        else:
            title, details = 'No text files here yet', 'Start a new script and save it in this folder.'
            action_name, action_fn = 'New script', self.new_doc
        inner = box(label(title, 'file-name'), label(details, 'small-meta'), v=True, gap=3)
        inner.set_valign(G.Align.CENTER)
        row = box(box(symbol('folder', 20), c='file-icon'), fill(inner), gap=14,
                  c='file-empty' if compact else 'file-empty spacious')
        if action_fn:
            button = btn(action_name, action_fn, 'secondary')
            button.set_valign(G.Align.CENTER)
            row.append(button)
        return row

    def update(self):
        self.update_browser()

    def new_doc(self):
        self.editor.new_document()
        self.navigate(1)

