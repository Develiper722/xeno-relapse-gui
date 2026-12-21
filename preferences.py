"""Local editor preferences and file restoration."""
from pathlib import Path
import gi

gi.require_version('Gtk', '4.0')
from gi.repository import Gio, GLib, Gtk as G, Pango

import local_storage as storage
from ui import box, btn, describe, fill, img, label, scroll, style


class Preferences:
    def __init__(self, editor):
        self.editor = editor
        self.win = editor.win
        self._error = None
        self.on_folder_changed = None
        try:
            self.values = storage.load_settings()
        except (OSError, ValueError) as exc:
            self._error = str(exc)
            self.values = dict(font_size=13, word_wrap=False, indent_width=4,
                               hide_map=False, hide_numbers=False, restore_tabs=False,
                               directory=str(Path(GLib.get_user_data_dir()) / 'xeno-gtk' / 'workspace'))
        self._apply()

    def _apply(self):
        v = self.values
        self.editor.apply_preferences(v['font_size'], v['word_wrap'], v['indent_width'],
                                      v['hide_map'], v['hide_numbers'])
        if not self.editor.workspace_folder or self.editor.workspace_folder.get_path() != v['directory']:
            self.sync_folder()

    def sync_folder(self):
        path = self.values['directory']
        folder = Gio.File.new_for_path(path)
        is_folder = folder.query_file_type(Gio.FileQueryInfoFlags.NONE) == Gio.FileType.DIRECTORY
        self.editor.workspace_folder = folder if is_folder else None
        if hasattr(self, 'path'):
            self.path.set_text(path)
            self.path.set_tooltip_text(path)
        if self.on_folder_changed:
            self.on_folder_changed()

    def alert(self, title, detail):
        G.AlertDialog(message=title, detail=str(detail)).show(self.win)

    def change(self, key, value):
        if self.values[key] == value:
            return True
        updated = dict(self.values)
        updated[key] = value
        try:
            if self._error:
                raise OSError(self._error)
            if key == 'directory':
                storage.save_directory(value)
            elif key == 'restore_tabs':
                if not value:
                    storage.save_tabs([], 0, 1)
                storage.save_restore(value)
            elif key in ('hide_map', 'hide_numbers'):
                storage.save_view(updated['hide_map'], updated['hide_numbers'])
            else:
                storage.save_editor(updated['font_size'], updated['word_wrap'], updated['indent_width'])
        except (OSError, ValueError) as exc:
            self.alert('Could not save preferences', exc)
            return False
        self.values = updated
        self._apply()
        return True

    def restore(self):
        if self._error:
            self.alert('Could not load editor preferences', self._error)
            return
        if not self.values['restore_tabs']:
            return
        try:
            tabs, active, number = storage.load_tabs()
        except (OSError, ValueError) as exc:
            self.alert('Could not load saved tabs', exc)
            return
        editor = self.editor
        initial = editor.current
        chosen = None
        skipped = []
        for index, (uri, position) in enumerate(tabs):
            file = Gio.File.new_for_uri(uri)
            try:
                doc = editor._read(file)
            except (ValueError, GLib.Error):
                skipped.append(file.get_basename())
                continue
            doc.buf.place_cursor(doc.buf.get_iter_at_offset(min(position, doc.buf.get_char_count())))
            doc.view.scroll_mark_onscreen(doc.buf.get_insert())
            if index == active:
                chosen = doc
        if len(editor.docs) > 1:
            editor.close_doc(initial)
            editor.number = number - 1
            editor.select(chosen or editor.docs[0])
        if skipped:
            self.alert('Some files could not be reopened', '\n'.join(skipped))

    def finish(self):
        if self.values['restore_tabs']:
            stored = [doc for doc in self.editor.docs if doc.file]
            current = self.editor.current
            active = stored.index(current) if current in stored else 0
            tabs = [(doc.file.get_uri(), doc.buf.props.cursor_position) for doc in stored]
            try:
                storage.save_tabs(tabs, active, self.editor.number + 1)
            except (OSError, ValueError) as exc:
                def done(dialog, result):
                    try:
                        if dialog.choose_finish(result) == 1:
                            self.win.destroy()
                    except GLib.Error:
                        pass
                prompt = G.AlertDialog(message='Could not remember open files', detail=str(exc),
                                       buttons=['Cancel', 'Close anyway'], default_button=0,
                                       cancel_button=0)
                prompt.choose(self.win, None, done)
                return
        self.win.destroy()

    def choose_folder(self):
        def selected(dialog, result):
            try:
                folder = dialog.select_folder_finish(result)
                if not folder.is_native():
                    raise ValueError('Choose a local folder.')
                if self.values['directory'] == folder.get_path():
                    self.sync_folder()
                else:
                    self.change('directory', folder.get_path())
            except (GLib.Error, ValueError) as exc:
                self.editor._error(exc)
        chooser = G.FileDialog(title='Choose workspace folder')
        if self.editor.workspace_folder:
            chooser.set_initial_folder(self.editor.workspace_folder)
        chooser.select_folder(self.win, None, selected)

    def open_workspace(self):
        folder = Path(self.values['directory'])
        try:
            if folder == Path(GLib.get_user_data_dir()) / 'xeno-gtk' / 'workspace':
                folder.mkdir(parents=True, mode=0o700, exist_ok=True)
            if not folder.is_dir():
                raise ValueError('Choose an existing workspace in the Editor settings.')
            self.sync_folder()
        except (OSError, ValueError) as exc:
            self.alert('Could not open workspace', exc)
            return

        def launched(launcher, result):
            try:
                launcher.launch_finish(result)
            except GLib.Error as exc:
                self.editor._error(exc)
        G.FileLauncher(file=self.editor.workspace_folder).launch(self.win, None, launched)

    def _editor_settings(self):
        size = describe(G.SpinButton.new_with_range(8, 32, 1), 'Font size in pixels')
        size.set_value(self.values['font_size'])

        def resize(widget):
            if not self.change('font_size', widget.get_value_as_int()):
                widget.set_value(self.values['font_size'])

        size.connect('value-changed', resize)
        widths = (2, 4, 8)
        indent = describe(G.DropDown.new_from_strings([str(i) for i in widths]), 'Tab width')
        indent.set_selected(widths.index(self.values['indent_width']))

        def tab_width(widget, _prop):
            if not self.change('indent_width', widths[widget.get_selected()]):
                widget.set_selected(widths.index(self.values['indent_width']))

        indent.connect('notify::selected', tab_width)
        self.path = label(self.values['directory'], 'muted')
        return (
            _card('Workspace Folder', self.path, btn('Choose Folder', self.choose_folder)),
            self._setting('Restore Tabs', 'Reopen saved files at their last cursor position',
                          'restore_tabs'),
            _card('Font Size', 'Set the editor text size in pixels', size),
            _card('Tab Width', 'Set the number of columns per tab', indent),
        )

    def _setting(self, title, detail, key, *, inverted=False):
        # Minimap and line-number controls display positive labels while the
        # local settings file stores the corresponding hide flags.
        def checked():
            return bool(self.values[key]) != inverted

        def changed(widget, _prop):
            if not self.change(key, widget.get_active() != inverted):
                widget.set_active(checked())

        toggle = _switch(title, checked())
        toggle.connect('notify::active', changed)
        return _card(title, detail, toggle)

    def _option(self, title, detail, name=None, *, active=False):
        toggle = _switch(title, active)
        if name is None:
            toggle.set_sensitive(False)
            describe(toggle, title + ' • Preview only')
        else:
            self.controls[name] = toggle
        return _card(title, detail, toggle)

    def _startup_page(self):
        buttons = []
        for name in ('Dashboard', 'Executor', 'Scripthub', 'Client Manager', 'Settings'):
            button = G.ToggleButton(child=label(name, x=.5))
            describe(button, 'Start on ' + name)
            if buttons:
                button.set_group(buttons[0])
            buttons.append(button)
        buttons[0].set_active(True)
        self.controls['pages'] = buttons
        return _card('Default Page on Restart', 'Choose which page to open when Xeno starts',
                     box(*buttons, gap=6, c='pref-buttons startup-pages'))

    def _background(self):
        controls = self.controls
        controls['bg'] = _switch('Custom Background')
        controls['bg_add'] = _action('Add Backgrounds')
        scale = G.Scale.new_with_range(G.Orientation.HORIZONTAL, 0, 100, 1)
        scale.set_draw_value(False)
        scale.set_value(50)
        scale.set_size_request(130, -1)
        controls['blur'] = describe(scale, 'Background blur')
        level = label('50%')
        level.set_width_chars(5)
        scale.connect('value-changed', lambda s: level.set_text(f'{s.get_value():.0f}%'))
        row = box(controls['bg_add'], label('Blur'), scale, level, gap=9, c='pref-buttons')
        row.set_halign(G.Align.START)
        return _card('Custom Background', 'Set a background and choose your blur',
                     controls['bg'], extra=row)

    def _size_card(self, key, title, default):
        controls = self.controls
        dimension = label(default)
        controls[key + '_readout'] = dimension
        icon = img('dash0')
        value = box(icon, dimension, gap=9, c='size-readout')
        value.set_halign(G.Align.END)
        update = _action('Update Size')
        reset = _action('Reset')
        controls[key + '_update'] = update
        controls[key + '_reset'] = reset
        actions = box(value, box(update, reset, gap=8, c='pref-buttons'), gap=10, v=True)
        auto = _switch('Auto-save ' + title.lower(), True)
        controls[key + '_auto'] = auto
        caption = label('', 'muted')
        controls[key + '_caption'] = caption
        row = box(label('Auto-save'), auto, gap=10, c='size-auto')
        row.set_halign(G.Align.START)

        def changed(switch, *_):
            text = ('Auto-save enabled - ' + title.lower() + ' will be saved automatically'
                    if switch.get_active() else 'Use Update Size to save the current ' + title.lower())
            caption.set_text(text)
            caption.set_tooltip_text(text)

        auto.connect('notify::active', changed)
        changed(auto)
        return _card(title, caption, actions, extra=row)

    def panel(self):
        self.controls = {}
        groups = (
            ('General', 'Core app behavior', (
                _card('Folders', 'Quickly open important Xeno folders',
                      box(btn('Open Workspace', self.open_workspace), btn('Open Autoexec'),
                          gap=7, c='small folders')),
                self._option('Always on Top', 'Keep Xeno window above other applications'),
                self._option('Auto Attach', 'Automatically attach to Roblox processes'),
                self._option('System Tray', 'Hide to tray instead of quitting when closing'),
            )),
            ('Integrations', 'Connections and diagnostics', (
                self._option('Discord RPC', 'Show Xeno status in Discord'),
                self._option('Debug Console', 'Enable console window for debugging', 'debug'),
                self._option('Notification Sound', 'Play a sound when in-app notifications appear',
                             'sound', active=True),
                self._option('Sidebar Client Count', 'Show attached clients count badge in sidebar',
                             'badge', active=True),
                self._option('Taskbar Client Count', 'Show attached clients count on taskbar overlay',
                             active=True),
            )),
            ('Startup', 'How Xeno opens', (
                self._option('Restore Last Page',
                             'Automatically open the last viewed page when Xeno starts', 'last'),
                self._startup_page(),
            )),
            ('Appearance', 'Personalise the look', (
                self._setting('Editor Minimap', 'Show preview map on the right side',
                              'hide_map', inverted=True),
                self._setting('Editor Word Wrap', 'Wrap long lines in the editor', 'word_wrap'),
                self._setting('Editor Line Numbers', 'Show line numbers in the editor',
                              'hide_numbers', inverted=True),
                self._background(),
            )),
            ('Window', 'Sizing and layout', (
                self._option('Lock Window Size', 'Disable resizing from window borders and corners',
                             'window_lock'),
                self._size_card('window', 'Window Size', '1080px  ×  761px'),
                self._option('Lock Sidebar Width', 'Disable resizing the sidebar width by dragging',
                             'rail_lock'),
                self._size_card('rail', 'Sidebar Width', '255px'),
            )),
            ('Editor', 'Local files and editor preferences', self._editor_settings()),
        )
        return _settings_view(groups)


def _switch(title, active=False):
    toggle = style(G.Switch(active=active, valign=G.Align.CENTER), 'preference')
    return describe(toggle, title)


def _action(text):
    return G.Button(child=label(text, x=.5))


def _card(title, detail, control, *, extra=None):
    control.set_valign(G.Align.CENTER)
    caption = label(detail, 'muted') if isinstance(detail, str) else detail
    caption.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
    caption.set_max_width_chars(1)
    caption.set_tooltip_text(caption.get_text())
    name = label(title, 'pref-title')
    name.set_ellipsize(Pango.EllipsizeMode.END)
    name.set_max_width_chars(1)
    texts = box(name, caption, v=True, gap=9)
    texts.set_valign(G.Align.CENTER)
    if extra is not None:
        texts.append(extra)
    else:
        texts.set_margin_bottom(10)
    return box(fill(texts), control, c='card pref', gap=10)


def _settings_view(groups):
    # Keep the shortcuts pinned as the continuous list scrolls underneath.
    navigation = box(gap=8, c='card settings-nav pref-buttons')
    content = box(v=True, c='page settings-content')
    pane = scroll(content)
    pane.set_margin_bottom(26)
    adjustment = pane.get_vadjustment()

    def jump(target):
        adjustment.set_value(target.get_allocation().y)

    for name, detail, cards in groups:
        rule = fill(box(c='rule'))
        rule.set_valign(G.Align.CENTER)
        heading = box(box(label(name.upper(), 'section'), rule, gap=10),
                      label(detail, 'caption'), gap=7, v=True, c='settings-heading')
        group = box(heading, *cards, v=True, gap=14)
        content.append(group)
        if name != 'Editor':
            shortcut = btn(name, lambda target=group: jump(target))
            navigation.append(describe(shortcut, 'Jump to ' + name))
    return box(navigation, pane, v=True, c='settings-panel')
