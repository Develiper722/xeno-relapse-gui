"""Local-only window, startup, appearance and diagnostics preferences."""
import json
import os
from pathlib import Path
import time

import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Gdk', '4.0')
from gi.repository import Gdk, Gio, GLib, Gtk as G, Pango

from ui import box, fill, img, label, symbol


PAGES = ('Dashboard', 'Executor', 'Scripthub', 'Client Manager', 'Settings')
DEFAULTS = {
    'restore_last': False, 'page': 0, 'last_page': 0,
    'window_width': 1080, 'window_height': 761,
    'window_auto': True, 'window_lock': False, 'rail_width': 255,
    'rail_auto': True, 'rail_lock': False, 'client_badge': True,
    'notification_sound': True, 'debug': False, 'background': '',
    'background_enabled': False, 'background_blur': 50,
}


def _config_file():
    return Path(GLib.get_user_config_dir()) / 'xeno-gtk' / 'ui.json'


def _load():
    path = _config_file()
    try:
        if path.stat().st_size > 64 * 1024:
            return dict(DEFAULTS)
        raw = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError, TypeError):
        return dict(DEFAULTS)
    if not isinstance(raw, dict):
        return dict(DEFAULTS)
    values = dict(DEFAULTS)
    for key, default in DEFAULTS.items():
        value = raw.get(key, default)
        if isinstance(default, bool):
            values[key] = value if isinstance(value, bool) else default
        elif key == 'background':
            values[key] = value if isinstance(value, str) and len(value) <= 4096 else ''
        elif isinstance(default, int):
            values[key] = value if isinstance(value, int) and not isinstance(value, bool) else default
    values['page'] = max(0, min(4, values['page']))
    values['last_page'] = max(0, min(4, values['last_page']))
    values['window_width'] = max(800, min(3840, values['window_width']))
    values['window_height'] = max(550, min(2160, values['window_height']))
    values['rail_width'] = max(220, min(420, values['rail_width']))
    values['background_blur'] = max(0, min(100, values['background_blur']))
    return values


def _save(values):
    path = _config_file()
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    os.chmod(path.parent, 0o700)
    raw = json.dumps(values, ensure_ascii=False, sort_keys=True).encode('utf-8') + b'\n'
    try:
        ok = GLib.file_set_contents_full(
            str(path), raw,
            GLib.FileSetContentsFlags.CONSISTENT | GLib.FileSetContentsFlags.DURABLE, 0o600)
    except GLib.Error as exc:
        raise OSError(f'Could not save local UI preferences to {path}: {exc.message}') from exc
    if not ok:
        raise OSError(f'Could not save local UI preferences to {path}')
    os.chmod(path, 0o600)


class Backdrop(G.Widget):
    """Full-window image with GTK's GPU-composited blur, enabled on request."""

    __gtype_name__ = 'XenoLocalBackdrop'

    def __init__(self):
        super().__init__(hexpand=True, vexpand=True, overflow=G.Overflow.HIDDEN)
        self.picture = G.Picture(content_fit=G.ContentFit.COVER,
                                 can_shrink=True, can_target=False)
        self.picture.set_parent(self)
        self.radius = 0

    def do_measure(self, orientation, for_size):
        return 0, 0, -1, -1

    def do_size_allocate(self, width, height, baseline):
        self.picture.allocate(width, height, baseline, None)

    def do_snapshot(self, snapshot):
        if self.picture.get_paintable():
            radius = self.radius
            if radius > 0:
                snapshot.push_blur(radius)
            self.snapshot_child(self.picture, snapshot)
            if radius > 0:
                snapshot.pop()

    def set_background(self, path):
        if not path:
            self.picture.set_paintable(None)
            return
        file = Gio.File.new_for_path(path)
        info = file.query_info('standard::type,standard::size',
                               Gio.FileQueryInfoFlags.NONE)
        if info.get_file_type() != Gio.FileType.REGULAR or info.get_size() > 24 * 1024**2:
            raise ValueError('Choose a local image up to 24 MiB.')
        texture = Gdk.Texture.new_from_file(file)
        if texture.get_width() > 12000 or texture.get_height() > 12000:
            raise ValueError('Choose an image up to 12000 pixels per side.')
        self.picture.set_paintable(texture)

    def set_blur(self, value):
        self.radius = round(max(0, min(100, value)) / 12)
        self.queue_draw()


class Interface:
    def __init__(self, win, layer, rail, stack, preferences, backdrop, names=PAGES):
        self.win, self.layer, self.rail, self.stack = win, layer, rail, stack
        self.preferences, self.names = preferences, tuple(names)
        self.values = _load()
        self.controls = {}
        self.compact = False
        self.rail_width = self.values['rail_width']
        self.saved_window = (self.values['window_width'], self.values['window_height'])
        self.saved_rail = self.rail_width
        self.start_page = self._last_page() if self.values['restore_last'] else self.values['page']
        self.client_count = 0
        self.client_icon = G.Overlay(child=box())
        self.client_icon.set_size_request(26, 26)
        self.client_icon.add_overlay(symbol('people', 16))
        self.client_badge = label('0', 'client-nav-count', .5)
        self.client_badge.set_size_request(13, 13)
        self.client_badge.set_halign(G.Align.END)
        self.client_badge.set_valign(G.Align.CENTER)
        self.client_badge.set_margin_top(-11)
        self.client_badge.set_margin_end(-5)
        self.client_icon.add_overlay(self.client_badge)
        self._window_size = self.values['window_width'], self.values['window_height']
        self._last_size_poll = 0
        self._last_window_write = 0
        self._last_rail_write = 0
        self._dragging = False
        self._debug = None
        self._debug_text = None
        self._debug_lines = []
        self._background = backdrop
        self._background.set_opacity(.34)
        self._background.set_blur(self.values['background_blur'])
        self._background.set_visible(self.values['background_enabled']
                                     and bool(self.values['background']))
        self.rail.set_size_request(self.rail_width, -1)

    @property
    def _settings(self):
        return self.preferences.controls

    def _last_page(self):
        try:
            value = int(_load().get('last_page', 0))
        except (ValueError, TypeError):
            return 0
        return max(0, min(len(self.names) - 1, value))

    def _commit(self, key, value):
        previous = self.values.get(key)
        self.values[key] = value
        try:
            _save(self.values)
        except OSError as exc:
            self.values[key] = previous
            self.preferences.alert('Could not save interface settings', exc)
            return False
        return True

    def _write_all(self):
        width, height = self.win.get_width(), self.win.get_height()
        if width >= 200 and height >= 200 and not self.win.is_maximized():
            self.values['window_width'], self.values['window_height'] = width, height
        if not self.compact:
            width = self.rail.get_width()
            if 220 <= width <= 420:
                self.values['rail_width'] = self.rail_width = width
        try:
            _save(self.values)
        except OSError as exc:
            self.preferences.alert('Could not save interface settings', exc)
            return False
        return True

    def bind(self):
        controls = self._settings
        controls['last'].set_active(self.values['restore_last'])
        controls['pages'][self.values['page']].set_active(True)
        controls['window_auto'].set_active(self.values['window_auto'])
        controls['window_lock'].set_active(self.values['window_lock'])
        controls['rail_auto'].set_active(self.values['rail_auto'])
        controls['rail_lock'].set_active(self.values['rail_lock'])
        controls['badge'].set_active(self.values['client_badge'])
        controls['sound'].set_active(self.values['notification_sound'])
        controls['debug'].set_active(self.values['debug'])
        controls['bg'].set_active(self.values['background_enabled'])
        controls['blur'].set_value(self.values['background_blur'])
        controls['window_update'].set_sensitive(not self.values['window_auto'])
        controls['rail_update'].set_sensitive(not self.values['rail_auto'])
        controls['bg_add'].connect('clicked', self.choose_background)
        controls['last'].connect('notify::active', self._restore_last_changed)
        for index, button in enumerate(controls['pages']):
            button.connect('toggled', lambda b, i=index: self._default_page_changed(b, i))
        controls['badge'].connect('notify::active', self._badge_changed)
        controls['sound'].connect('notify::active', self._sound_changed)
        controls['debug'].connect('notify::active', self._debug_changed)
        controls['window_lock'].connect('notify::active', self._window_lock_changed)
        controls['rail_lock'].connect('notify::active', self._rail_lock_changed)
        controls['window_auto'].connect('notify::active', self._window_auto_changed)
        controls['rail_auto'].connect('notify::active', self._rail_auto_changed)
        controls['bg'].connect('notify::active', self._background_changed)
        controls['blur'].connect('value-changed', self._blur_changed)
        controls['window_update'].connect('clicked', lambda *_: self._save_window_size())
        controls['window_reset'].connect('clicked', lambda *_: self._reset_window_size())
        controls['rail_update'].connect('clicked', lambda *_: self._save_rail_size())
        controls['rail_reset'].connect('clicked', lambda *_: self._reset_rail_size())
        self.win.set_default_size(*self._window_size)
        self.win.set_resizable(not self.values['window_lock'])
        self._set_window_readout()
        self._set_rail_readout()
        self.win.connect('notify::maximized', self._window_changed)
        self.win.add_tick_callback(self._geometry_tick)
        drag = G.GestureDrag.new()
        drag.set_button(Gdk.BUTTON_PRIMARY)
        drag.set_propagation_phase(G.PropagationPhase.CAPTURE)
        drag.connect('drag-begin', self._rail_drag_begin)
        drag.connect('drag-update', self._rail_drag_update)
        drag.connect('drag-end', self._rail_drag_end)
        self.layer.add_controller(drag)
        self.rail.set_tooltip_text('Drag the right edge to resize the sidebar')
        if self.values['background'] and controls['bg'].get_active():
            try:
                self._background.set_background(self.values['background'])
            except (GLib.Error, OSError, ValueError) as exc:
                controls['bg'].set_active(False)
                self._background.set_visible(False)
                self.preferences.alert('Background image unavailable', exc)
        self._debug_changed(controls['debug'])
        self.log('Interface preferences loaded')

    def page_changed(self, index):
        if 0 <= index < len(self.names):
            self.log('Viewed ' + self.names[index])

    def set_compact(self, compact):
        self.compact = bool(compact)
        if self.compact:
            self.rail.set_size_request(58, -1)
        else:
            self.rail.set_size_request(self.rail_width, -1)
            self._set_rail_readout()

    def set_count(self, count):
        self.client_count = max(0, int(count))
        self.client_badge.set_visible(self.values['client_badge'] and self.client_count > 0)
        self.client_badge.set_text(str(self.client_count) if self.client_count < 10 else '9+')

    def _set_window_readout(self):
        width, height = self._window_size
        self._settings['window_readout'].set_text(f'{width}px  ×  {height}px')

    def _set_rail_readout(self):
        self._settings['rail_readout'].set_text(f'{self.rail_width}px')

    def _window_changed(self, *_):
        self._record_window_size()

    def _record_window_size(self):
        if self.win.is_maximized():
            return
        width, height = self.win.get_width(), self.win.get_height()
        if width < 200 or height < 200 or (width, height) == self._window_size:
            return
        self._window_size = width, height
        self._set_window_readout()
        if self._settings.get('window_auto', G.Switch()).get_active():
            self.values['window_width'], self.values['window_height'] = width, height
            self._queue_save('window')

    def _geometry_tick(self, *_):
        now = time.monotonic()
        if now - self._last_size_poll > .18:
            self._last_size_poll = now
            self._record_window_size()
            if not self.compact and not self._dragging:
                width = self.rail.get_width()
                if 220 <= width <= 420 and width != self.rail_width:
                    self.rail_width = width
                    self._set_rail_readout()
                    if self._settings.get('rail_auto', G.Switch()).get_active():
                        self.values['rail_width'] = width
                        self._queue_save('rail')
        return GLib.SOURCE_CONTINUE

    def _queue_save(self, field):
        now = time.monotonic()
        key = '_last_' + field + '_write'
        if now - getattr(self, key) < .5:
            return
        setattr(self, key, now)
        try:
            _save(self.values)
        except OSError as exc:
            self.log('Could not save local interface preferences: ' + str(exc))

    def _save_window_size(self):
        self._record_window_size()
        if not self.win.is_maximized():
            self.values['window_width'], self.values['window_height'] = self._window_size
            self.values['window_auto'] = False
            _save(self.values)

    def _reset_window_size(self):
        self._window_size = 1080, 761
        self.win.unmaximize()
        self.win.set_default_size(*self._window_size)
        self._set_window_readout()
        if self._settings['window_auto'].get_active():
            self.values['window_width'], self.values['window_height'] = self._window_size
            _save(self.values)

    def _save_rail_size(self):
        if not self.compact:
            self.rail_width = max(220, min(420, self.rail.get_width()))
            self.values['rail_width'] = self.rail_width
            self._set_rail_readout()
            _save(self.values)

    def _reset_rail_size(self):
        self.rail_width = self.values['rail_width'] = 255
        if not self.compact:
            self.rail.set_size_request(self.rail_width, -1)
        self._set_rail_readout()
        if self._settings['rail_auto'].get_active():
            _save(self.values)

    def _rail_drag_begin(self, gesture, x, y):
        width = self.rail.get_width()
        if (self.compact or self._settings['rail_lock'].get_active()
                or x < width - 7 or x > width + 5 or y < 26):
            gesture.set_state(G.EventSequenceState.DENIED)
            self._dragging = False
            return
        self._dragging = True
        self._drag_start_width = width
        self._drag_origin = x
        gesture.set_state(G.EventSequenceState.CLAIMED)

    def _rail_drag_update(self, _gesture, offset_x, _offset_y):
        if not self._dragging:
            return
        width = max(220, min(420, round(self._drag_start_width + offset_x)))
        self.rail_width = width
        self.rail.set_size_request(width, -1)
        self._set_rail_readout()
        if self._settings['rail_auto'].get_active():
            self.values['rail_width'] = width
            self._queue_save('rail')

    def _rail_drag_end(self, _gesture, _x, _y):
        if self._dragging:
            self._dragging = False
            if not self._settings['rail_auto'].get_active():
                self._settings['rail_update'].set_sensitive(True)

    def _window_lock_changed(self, toggle, *_):
        self.values['window_lock'] = toggle.get_active()
        self.win.set_resizable(not toggle.get_active())
        self._save_change()

    def _rail_lock_changed(self, toggle, *_):
        self.values['rail_lock'] = toggle.get_active()
        self._save_change()

    def _restore_last_changed(self, toggle, *_):
        self.values['restore_last'] = toggle.get_active()
        self._save_change()

    def _default_page_changed(self, button, index):
        if not button.get_active():
            return
        self.values['page'] = index
        self._save_change()

    def _badge_changed(self, toggle, *_):
        self.values['client_badge'] = toggle.get_active()
        self.set_count(int(self.client_badge.get_text() or '0'))
        self._save_change()

    def _sound_changed(self, toggle, *_):
        self.values['notification_sound'] = toggle.get_active()
        self._save_change()

    def _debug_changed(self, toggle, *_):
        self.values['debug'] = toggle.get_active()
        if toggle.get_active():
            self._show_debug()
        elif self._debug:
            self._debug.set_visible(False)
        self._save_change()

    def _background_changed(self, toggle, *_):
        enabled = toggle.get_active()
        self.values['background_enabled'] = enabled
        self._background.set_visible(enabled and bool(self.values['background']))
        self._save_change()

    def _blur_changed(self, slider, *_):
        amount = round(slider.get_value())
        self.values['background_blur'] = amount
        self._background.set_blur(amount)
        self._queue_save('window')

    def _window_auto_changed(self, toggle, *_):
        enabled = toggle.get_active()
        self.values['window_auto'] = enabled
        self._settings['window_update'].set_sensitive(not enabled)
        if enabled:
            self._record_window_size()
        self._save_change()

    def _rail_auto_changed(self, toggle, *_):
        enabled = toggle.get_active()
        self.values['rail_auto'] = enabled
        self._settings['rail_update'].set_sensitive(not enabled)
        if enabled and not self.compact:
            self._save_rail_size()
        self._save_change()

    def _save_change(self):
        try:
            _save(self.values)
        except OSError as exc:
            self.log('Could not save local interface preferences: ' + str(exc))

    def choose_background(self, *_):
        dialog = G.FileDialog(title='Choose a local background image')
        filters = Gio.ListStore.new(G.FileFilter)
        images = G.FileFilter()
        images.set_name('Images')
        for glob in ('*.png', '*.jpg', '*.jpeg', '*.webp', '*.bmp'):
            images.add_pattern(glob)
        filters.append(images)
        dialog.set_filters(filters)
        dialog.open(self.win, None, self._background_selected)

    def _background_selected(self, dialog, result):
        try:
            file = dialog.open_finish(result)
            if not file.is_native():
                raise ValueError('Choose a local image.')
            self._background.set_background(file.get_path())
            self.values['background'] = file.get_path()
            self.values['background_enabled'] = True
            self._background.set_visible(True)
            self._settings['bg'].set_active(True)
            self._save_change()
            self.notify('Local background changed')
        except (GLib.Error, OSError, ValueError) as exc:
            if isinstance(exc, GLib.Error) and exc.matches(
                    Gio.io_error_quark(), Gio.IOErrorEnum.CANCELLED):
                return
            self.preferences.alert('Could not set background image', exc)

    def _show_debug(self):
        if self._debug:
            self._debug.set_visible(True)
            self._debug.present()
            return
        self._debug = G.Window(title='Xeno Debug Console', transient_for=self.win,
                               default_width=580, default_height=300)
        self._debug.add_css_class('xeno')
        output = G.TextView(editable=False, cursor_visible=False, monospace=True,
                            wrap_mode=G.WrapMode.WORD_CHAR)
        output.set_left_margin(12)
        output.set_top_margin(12)
        self._debug_text = output.get_buffer()
        self._debug.set_child(G.ScrolledWindow(child=output, hexpand=True, vexpand=True))
        self._debug.connect('close-request', lambda window: (window.set_visible(False), True)[1])
        self._debug.present()
        for item in self._debug_lines[-80:]:
            self._append_debug(item)

    def log(self, message):
        entry = time.strftime('%H:%M:%S ') + str(message)
        self._debug_lines.append(entry)
        if len(self._debug_lines) > 200:
            del self._debug_lines[:50]
        if self._debug and self._debug.get_visible():
            self._append_debug(entry)

    def _append_debug(self, text):
        if not self._debug_text:
            return
        end = self._debug_text.get_end_iter()
        self._debug_text.insert(end, text + '\n')
        if self._debug_text.get_char_count() > 16000:
            begin = self._debug_text.get_start_iter()
            tail = self._debug_text.get_iter_at_offset(12000)
            self._debug_text.delete(begin, tail)

    def notify(self, message):
        self.log(message)
        if self.values['notification_sound']:
            Gdk.Display.get_default().beep()

    def finish(self):
        if self.preferences.controls.get('last') and self._settings['last'].get_active():
            current = self.stack.get_visible_child_name()
            if current in self.names:
                self.values['last_page'] = self.names.index(current)
        self._write_all()

