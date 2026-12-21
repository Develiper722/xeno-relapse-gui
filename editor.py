"""Local UTF-8 text editor with file tabs and incremental search."""
from array import array
from bisect import bisect_left, bisect_right
from functools import lru_cache
import re

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Graphene", "1.0")
from gi.repository import Gdk, Gio, GLib, Graphene, Gtk as G, Pango

from ui import box, btn, describe, fill, img, label, scroll, style, symbol


@lru_cache(maxsize=1)
def install_font_sizes(display):
    # CSS is shared by the display. Each editor picks its own size class.
    provider = G.CssProvider()
    css = '\n'.join(
        f'.editor-size-{size} textview.code, .editor-size-{size} textview.code text '
        f'{{ font-size: {size}px; }}' for size in range(8, 33))
    if hasattr(provider, 'load_from_string'):
        provider.load_from_string(css)
    else:  # GTK 4.10
        provider.load_from_data(css.encode())
    G.StyleContext.add_provider_for_display(display, provider, 802)


def rgba(code):
    value = Gdk.RGBA()
    value.parse(code)
    return value


PALETTE = {
    'comment': '#6a9955', 'string': '#ce9178', 'keyword': '#c586c0',
    'literal': '#569cd6', 'number': '#b5cea8', 'outer': '#ffd700',
    'inner': '#da70d6', 'third': '#179fff',
}
TOKENS = re.compile(
    r'(?P<comment>--\[\[.*?(?:\]\]|\Z)|--[^\n]*)'
    r'|(?P<string>"(?:\\.|[^"\\\n])*"?|\'(?:\\.|[^\'\\\n])*\'?|\[\[.*?(?:\]\]|\Z))'
    r'|(?P<keyword>\b(?:local|function|end|if|then|else|elseif|for|in|break|continue|do|'
    r'repeat|until|while|return|and|or|not|type|export)\b)'
    r'|(?P<literal>\b(?:true|false|nil)\b)'
    r'|(?P<number>\b(?:0x[\da-fA-F]+|\d+(?:\.\d+)?)\b)'
    r'|(?P<bracket>[()\[\]{}])', re.S,
)


def highlight(buf):
    """Debounced colouring. Large documents keep normal plain text editing."""
    buf.remove_all_tags(*buf.get_bounds())
    if buf.get_char_count() > 128_000:
        return
    text = buf.get_text(*buf.get_bounds(), True)
    if any(len(line) > 4_096 for line in text.splitlines()):
        return
    depth = 0
    for i, match in enumerate(TOKENS.finditer(text)):
        if i >= 8_000:
            break
        tag = match.lastgroup
        if tag == 'bracket':
            closing = match.group() in ')]}'
            if closing:
                depth = max(depth - 1, 0)
            tag = ('outer', 'inner', 'third')[depth % 3]
            if not closing:
                depth += 1
        buf.apply_tag_by_name(tag, buf.get_iter_at_offset(match.start()),
                              buf.get_iter_at_offset(match.end()))


class CodeView(G.TextView):
    line_color = rgba('#303030')

    def do_snapshot_layer(self, layer, snapshot):
        if layer != G.TextViewLayer.BELOW_TEXT:
            return
        buf = self.get_buffer()
        pos = buf.get_iter_at_mark(buf.get_insert())
        y, h = self.get_line_yrange(pos)
        rect = self.get_visible_rect()
        for offset in (0, h - 1):
            snapshot.append_color(self.line_color,
                                  Graphene.Rect().init(rect.x, y + offset, rect.width, 1))


class Numbers(G.Widget):
    """Render just the line numbers that intersect the text viewport."""
    normal = rgba('#858585')
    active = rgba('#d4d4d4')

    def __init__(self, view):
        super().__init__(width_request=59, can_target=False)
        self.view = view

    def do_snapshot(self, snapshot):
        view = self.view
        rect = view.get_visible_rect()
        buf = view.get_buffer()
        selected = buf.get_iter_at_mark(buf.get_insert()).get_line()
        it, _ = view.get_line_at_y(max(rect.y, 0))
        it.set_line_offset(0)
        layout = view.create_pango_layout('')
        while True:
            # The first character is on the first visual row. The entire
            # logical line could be many rows tall when wrapping is enabled.
            first = view.get_iter_location(it)
            if first.y >= rect.y + rect.height:
                return
            line = it.get_line()
            layout.set_text(str(line + 1), -1)
            w, h = layout.get_pixel_size()
            snapshot.save()
            snapshot.translate(Graphene.Point().init(self.get_width() - 24 - w,
                               first.y - rect.y + (first.height - h) // 2))
            snapshot.append_layout(layout, self.active if selected == line else self.normal)
            snapshot.restore()
            if not it.forward_line() and it.get_line() == line:
                return


class Overview(G.Widget):
    """A clickable line overview, using only the current local buffer."""
    ink = rgba('#535353')
    accent = rgba('#835d50')
    glass = rgba('#ffffff0d')
    edge = rgba('#222222')
    marker = rgba('#a7a7a7')

    def __init__(self, view):
        super().__init__(width_request=90)
        self.view = view
        self.set_tooltip_text('Click to jump to a line')
        click = G.GestureClick.new()
        click.connect('pressed', self.jump)
        self.add_controller(click)
        self.set_cursor_from_name('pointer')

    def region(self):
        buf = self.view.get_buffer()
        first = self.view.get_line_at_y(max(self.view.get_visible_rect().y, 0))[0].get_line()
        return min(max(0, buf.get_line_count() - self.get_height() // 2), first)

    def jump(self, _gesture, _n, _x, y):
        buf = self.view.get_buffer()
        line = min(buf.get_line_count() - 1, self.region() + max(0, int(y / 2)))
        _, it = buf.get_iter_at_line(line)
        buf.place_cursor(it)
        self.view.scroll_to_iter(it, 0, True, 0, .5)
        self.view.grab_focus()

    def do_snapshot(self, snapshot):
        # Limit work to the visible minimap lines. Large files can contain
        # millions of blank lines, which must not become a second text buffer.
        buf = self.view.get_buffer()
        count = buf.get_line_count()
        # The rightmost track shows the caret's position in the whole file.
        track = self.get_width() - 12
        height = self.get_height()
        current = buf.get_iter_at_mark(buf.get_insert()).get_line()
        row_height = max(1, self.view.get_line_yrange(buf.get_start_iter())[1])
        span = max(count + 1, height / row_height)
        marker_y = min(height - 1, int((current + 1) * height / span))
        snapshot.append_color(self.edge, Graphene.Rect().init(track, 0, 1, height))
        snapshot.append_color(self.marker, Graphene.Rect().init(track, marker_y, 12, 1))
        start = self.region()
        _, it = buf.get_iter_at_line(start)
        for i in range(min(count - start, self.get_height() // 2)):
            end = it.copy()
            end.forward_chars(min(74, it.get_chars_in_line()))
            line = buf.get_text(it, end, True)
            it.forward_line()
            trimmed = line.rstrip('\r\n').lstrip()
            if not trimmed:
                continue
            x = 5 + len(line) - len(line.lstrip())
            width = max(1, int(len(trimmed) * .76))
            snapshot.append_color(self.ink, Graphene.Rect().init(x, 1 + 2*i, width, 1))
            if '"' in trimmed or "'" in trimmed:
                snapshot.append_color(self.accent, Graphene.Rect().init(
                    x + width // 3, 1 + 2*i, width * 2 // 3, 1))
        adj = self.view.get_vadjustment()
        if adj and adj.get_page_size() < adj.get_upper():
            first = self.view.get_line_at_y(max(0, self.view.get_visible_rect().y))[0].get_line()
            visible = adj.get_page_size() / adj.get_upper() * count
            snapshot.append_color(self.glass, Graphene.Rect().init(
                0, 2*(first - start), self.get_width(), max(2, visible * 2)))


class Document:
    def __init__(self, owner, name, text):
        self.name = name
        self.file = self.etag = None
        self.pending = 0
        self.bindings = []
        self.buf = G.TextBuffer(enable_undo=True)
        self.buf.set_max_undo_levels(250)
        for tag, color in PALETTE.items():
            self.buf.create_tag(tag, foreground=color)
        self.buf.set_text(text)
        self.buf.place_cursor(self.buf.get_start_iter())
        self.buf.set_modified(False)
        self.view = style(CodeView(buffer=self.buf, top_margin=18, bottom_margin=18,
                                   monospace=True, hexpand=True), 'code')
        self.numbers = Numbers(self.view)
        self.map = Overview(self.view)
        self.scroller = G.ScrolledWindow(child=self.view, vexpand=True, hexpand=True)
        self.page = box(self.numbers, self.scroller, self.map)
        self.bind(self.view, 'map', self.update_metrics)
        self.bind(self.scroller.get_vadjustment(), 'value-changed', self.redraw)
        self.bind(self.buf, 'notify::cursor-position', self.redraw)
        self.bind(self.buf, 'changed', self.changed)
        self.bind(self.buf, 'modified-changed', self.title)
        self.bind(self.buf, 'changed', owner.invalidate_search)
        for signal in ('notify::cursor-position', 'modified-changed',
                       'notify::can-undo', 'notify::can-redo', 'changed'):
            self.bind(self.buf, signal, owner.refresh_status)
        self.caption = fill(label(name))
        self.caption.set_ellipsize(Pango.EllipsizeMode.END)
        self.caption.set_single_line_mode(True)
        # Let the tab determine the text width even for a very long filename.
        self.caption.set_max_width_chars(1)
        select = btn(self.caption, lambda: owner.select(self), 'doc-select')
        close = btn('×', lambda: owner.close_doc(self), 'doc-close')
        close.update_property([G.AccessibleProperty.LABEL], ['Close tab'])
        close.set_tooltip_text('Close tab (Ctrl+W)')
        self.tab = box(fill(select), close, c='doc-tab')
        # The select button fills this tab, never the rest of the strip.
        self.tab.set_hexpand(False)
        self.apply_preferences(owner)
        self.title()
        self.recolor()

    def apply_preferences(self, owner):
        self.indent_width = owner.indent_width
        self.map.set_visible(not owner.hide_map)
        self.numbers.set_visible(not owner.hide_numbers)
        self.view.set_left_margin(18 if owner.hide_numbers else 0)
        self.view.set_wrap_mode(G.WrapMode.WORD_CHAR if owner.word_wrap else G.WrapMode.NONE)
        if self.view.get_mapped():
            self.update_metrics()
        self.redraw()

    def update_metrics(self, *_):
        # Use the resolved monospace font rather than guessing a column width.
        layout = self.view.create_pango_layout(' ' * self.indent_width)
        stops = Pango.TabArray.new(1, False)
        stops.set_tab(0, Pango.TabAlign.LEFT, max(1, layout.get_size()[0]))
        self.view.set_tabs(stops)
        self.resize_gutter()

    def resize_gutter(self):
        digits = len(str(self.buf.get_line_count()))
        width = self.view.create_pango_layout('0' * digits).get_pixel_size()[0]
        self.numbers.set_size_request(max(59, width + 32), -1)

    def bind(self, obj, signal, callback):
        self.bindings.append((obj, obj.connect(signal, callback)))

    def dispose(self):
        if self.pending:
            GLib.source_remove(self.pending)
        for obj, handler in self.bindings:
            obj.disconnect(handler)
        self.bindings.clear()
        # Release the buttons and callbacks holding references to this document.
        while child := self.tab.get_first_child():
            self.tab.remove(child)

    def title(self, *_):
        self.caption.set_text(self.name + ('  •' if self.buf.get_modified() else ''))
        self.tab.set_tooltip_text(self.file.get_parse_name() if self.file else self.name)

    def redraw(self, *_):
        self.view.queue_draw()
        self.numbers.queue_draw()
        self.map.queue_draw()

    def changed(self, *_):
        if self.pending:
            GLib.source_remove(self.pending)
        self.pending = GLib.timeout_add(100, self.recolor)

    def recolor(self):
        self.pending = 0
        highlight(self.buf)
        self.resize_gutter()
        self.redraw()
        return GLib.SOURCE_REMOVE


class Editor(G.Box):
    MAX_TAB_WIDTH = 201
    MIN_TAB_WIDTH = 120
    TAB_INSET = 18  # Horizontal padding on .doc-tabs

    def __init__(self, win):
        super().__init__(orientation=G.Orientation.VERTICAL)
        self.win = win
        self.workspace_folder = None
        self.on_opened = None
        self.on_execute = None
        self.on_attach = None
        self.docs = []
        self.number = 0
        self.busy = False
        self.current = None
        self.add_css_class('local-editor')
        install_font_sizes(self.get_display())
        self.font_size = 13
        self.apply_preferences(13, False, 4, False, False)
        self.tabs = box(gap=6, c='doc-tabs')
        add = btn('+', self.new_document, 'doc-add')
        add.set_tooltip_text('New tab (Ctrl+T)')
        add.update_property([G.AccessibleProperty.LABEL], ['New tab'])
        self.tabs.append(add)
        self.strip = scroll(self.tabs, True)
        self._tab_width = None
        self._tab_sync = 0
        # The adjustment tracks the actual viewport, including changes when
        # the sidebar is resized or folded. Manual scrolling only changes its
        # value, so browsing the strip won't snap back to the selected tab.
        self.strip.get_hadjustment().connect('changed', self._queue_tab_sync)
        self.strip.connect('map', self._queue_tab_sync)
        wheel = G.EventControllerScroll.new(G.EventControllerScrollFlags.VERTICAL)
        wheel.set_propagation_phase(G.PropagationPhase.CAPTURE)
        wheel.connect('scroll', self._scroll_tabs)
        self.strip.add_controller(wheel)
        self.append(self.strip)
        self.tools = box(gap=11, c='doc-tools')
        self.actions = {'new': add}
        # Local text operations and the executor API are connected. Kill Roblox
        # remains a visual placeholder because Xeno never manages game processes.
        tools = (
            ('Execute', self.execute_current, 99, 'execute', 'Send this tab to attached Relapse clients'),
            ('Clear', self.clear, 84, 'trash', 'Clear text (Ctrl+Z to undo)'),
            ('Kill Roblox', None, 114, None, None),
            ('Save', self.save, 82, 'save', 'Save (Ctrl+S) or Save As (Ctrl+Shift+S)'),
            ('Open', self.open, 83, 'open', 'Open a text file (Ctrl+O)'),
            ('Attach', self.attach, 90, 'attach', 'Refresh local Relapse clients'),
        )
        for i, (name, action, width, key, hint) in enumerate(tools):
            content = box(img(f'tool{i}'), label(name), gap=7)
            content.set_halign(G.Align.CENTER)
            button = btn(content, action)
            button.set_size_request(width, -1)
            if key:
                self.actions[key] = describe(button, hint)
            self.tools.append(button)
        self.append(scroll(self.tools, True))
        self.pages = G.Stack(vexpand=True, hexpand=True)
        self.append(self.pages)
        self._hits = None
        self._pending_search = 0
        self.query = G.Entry(placeholder_text='Find in tab', hexpand=True, width_chars=8,
                             max_length=1024)
        self.query.update_property([G.AccessibleProperty.LABEL], ['Find in tab'])
        self.query.connect('activate', lambda _: self.find())
        self.query.connect('changed', self.invalidate_search)
        self.result = label('', 'muted')
        self.previous = describe(btn('Previous', lambda: self.find(True)), 'Previous match (Shift+F3)')
        self.next = describe(btn('Next', self.find), 'Next match (F3)')
        self.search = box(symbol('search', 16), self.query, self.result, self.previous, self.next,
                          describe(btn('×', self.hide_find, 'dismiss-find'), 'Close search (Esc)'),
                          gap=8, c='doc-find')
        self.search.set_visible(False)
        self.append(self.search)
        self.filename = fill(label('', 'doc-filename'))
        self.filename.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        self.filename.set_max_width_chars(1)
        self.filename.set_single_line_mode(True)
        self.modified = label('Modified', 'doc-modified')
        self.position = label('')
        self.indent = label('')
        self.status = box(self.filename, self.modified, self.position, self.indent,
                          label('UTF-8'), gap=12, c='doc-status')
        for key, action, hint in (('undo', self.undo, 'Undo (Ctrl+Z)'),
                                  ('redo', self.redo, 'Redo (Ctrl+Y)'),
                                  ('search', self.show_find, 'Find in tab (Ctrl+F)')):
            button = describe(btn(symbol(key, 15), action), hint)
            self.actions[key] = button
            self.status.append(button)
        self.status.set_visible(False)
        self.append(self.status)
        keys = G.EventControllerKey()
        keys.set_propagation_phase(G.PropagationPhase.CAPTURE)
        keys.connect('key-pressed', self.key)
        win.add_controller(keys)
        self.new_document('print(("Hello WEAO!"))')

    def apply_preferences(self, font_size, word_wrap, indent_width, hide_map, hide_numbers):
        self.remove_css_class(f'editor-size-{self.font_size}')
        self.font_size = max(8, min(32, int(font_size)))
        self.add_css_class(f'editor-size-{self.font_size}')
        self.word_wrap = bool(word_wrap)
        self.indent_width = indent_width if indent_width in (2, 4, 8) else 4
        self.hide_map, self.hide_numbers = bool(hide_map), bool(hide_numbers)
        for doc in self.docs:
            doc.apply_preferences(self)
        if self.current:
            self.refresh_status()

    def refresh_status(self, buf=None, *_):
        doc = self.current
        if not doc or (buf is not None and buf is not doc.buf):
            return
        buf = doc.buf
        pos = buf.get_iter_at_mark(buf.get_insert())
        self.filename.set_text(doc.name)
        self.filename.set_tooltip_text(doc.tab.get_tooltip_text())
        self.modified.set_visible(buf.get_modified())
        self.position.set_text(f'Ln {pos.get_line() + 1}, Col {pos.get_line_offset() + 1}')
        self.indent.set_text(f'Tab width {self.indent_width}')
        self.actions['undo'].set_sensitive(buf.get_can_undo())
        self.actions['redo'].set_sensitive(buf.get_can_redo())
        self.actions['trash'].set_sensitive(bool(buf.get_char_count()))

    def _scroll_tabs(self, controller, _dx, dy):
        adj = self.strip.get_hadjustment()
        if not dy or adj.get_upper() <= adj.get_page_size():
            return False
        # Mouse wheels report steps, while a touchpad may already report pixels.
        step = 1 if controller.get_unit() == Gdk.ScrollUnit.SURFACE else 80
        adj.set_value(adj.get_value() + step * dy)
        return True

    def execute_current(self):
        doc = self.current
        if doc is None:
            return
        text = doc.buf.get_text(*doc.buf.get_bounds(), True)
        name = doc.name if '.' in doc.name else doc.name + '.luau'
        if self.on_execute is not None:
            self.on_execute(name, text)

    def attach(self):
        if self.on_attach is not None:
            self.on_attach()

    def new_document(self, text='', name=None):
        if not name:
            self.number += 1
            name = f'Script {self.number}'
        doc = Document(self, name, text)
        self.tabs.insert_child_after(doc.tab, self.docs[-1].tab if self.docs else None)
        self.docs.append(doc)
        self.resize_tabs(doc)
        self.pages.add_child(doc.page)
        self.select(doc)
        return doc

    def resize_tabs(self, added=None):
        count = len(self.docs)
        if not count:
            return
        (self.tabs.add_css_class if count > 1 else self.tabs.remove_css_class)('multiple')
        viewport = int(self.strip.get_hadjustment().get_page_size())
        width = self.MAX_TAB_WIDTH
        if viewport:
            add_width = self.actions['new'].measure(G.Orientation.HORIZONTAL, -1).natural
            usable = viewport - 2 * self.TAB_INSET - add_width - count * self.tabs.get_spacing()
            width = min(self.MAX_TAB_WIDTH, max(self.MIN_TAB_WIDTH, usable // count))
        if self._tab_width != width:
            self._tab_width = width
            for doc in self.docs:
                doc.tab.set_size_request(width, -1)
        elif added:
            added.tab.set_size_request(width, -1)

    def _queue_tab_sync(self, *_):
        # Adjustment notifications can arrive during layout. Coalesce them
        # and apply requests outside GTK's size allocation pass.
        if not self._tab_sync:
            self._tab_sync = GLib.idle_add(self._sync_tabs)

    def _sync_tabs(self):
        self._tab_sync = 0
        if not self.strip.get_mapped() or not self.docs:
            return GLib.SOURCE_REMOVE
        self.resize_tabs()
        adj = self.strip.get_hadjustment()
        if self.current is self.docs[0]:
            adj.set_value(0)
        elif self.current is self.docs[-1]:
            # Keep the new-tab button visible beside the last document.
            adj.set_value(max(0, adj.get_upper() - adj.get_page_size()))
        else:
            ok, bounds = self.current.tab.compute_bounds(self.tabs)
            if ok:
                start = bounds.get_x()
                adj.clamp_page(start, start + bounds.get_width() + 2 * self.TAB_INSET)
        return GLib.SOURCE_REMOVE

    def select(self, doc):
        if self.current:
            self.current.tab.remove_css_class('selected')
        self.current = doc
        doc.tab.add_css_class('selected')
        self.pages.set_visible_child(doc.page)
        self.refresh_status()
        self.invalidate_search(doc.buf)
        if self.get_mapped():
            doc.view.grab_focus()
        self._queue_tab_sync()

    def clear(self):
        buf = self.current.buf
        buf.begin_user_action()
        buf.delete(*buf.get_bounds())
        buf.end_user_action()
        self.current.view.grab_focus()

    def undo(self):
        if self.current.buf.get_can_undo():
            self.current.buf.undo()
        self.current.view.grab_focus()

    def redo(self):
        if self.current.buf.get_can_redo():
            self.current.buf.redo()
        self.current.view.grab_focus()

    def key(self, _ctl, key, _code, state):
        if not self.get_mapped() or self.busy:
            return False
        shift = bool(state & Gdk.ModifierType.SHIFT_MASK)
        if key == Gdk.KEY_Escape and self.search.get_visible():
            self.hide_find()
            return True
        if key == Gdk.KEY_F3 or (self.search.get_visible() and key == Gdk.KEY_Return and shift):
            self.find(shift)
            return True
        if not state & Gdk.ModifierType.CONTROL_MASK:
            return False
        key = Gdk.keyval_to_lower(key)
        if key in (Gdk.KEY_Tab, Gdk.KEY_ISO_Left_Tab):
            i = self.docs.index(self.current) + (-1 if shift else 1)
            self.select(self.docs[i % len(self.docs)])
        elif key == Gdk.KEY_w:
            self.close_doc(self.current)
        elif key in (Gdk.KEY_t, Gdk.KEY_n):
            self.new_document()
        elif key == Gdk.KEY_o:
            self.open()
        elif key == Gdk.KEY_s:
            self.save(shift)
        elif key == Gdk.KEY_f:
            self.show_find()
        elif key == Gdk.KEY_i and shift:
            self.status.set_visible(not self.status.get_visible())
        elif key == Gdk.KEY_y and self.current.view.has_focus():
            self.redo()
        else:
            return False
        return True

    def show_find(self):
        bounds = self.current.buf.get_selection_bounds()
        self.search.set_visible(True)
        if bounds and 0 < bounds[1].get_offset() - bounds[0].get_offset() <= 256:
            selected = self.current.buf.get_text(*bounds, True)
            if '\n' not in selected:
                self.query.set_text(selected)
        self.query.grab_focus()
        self.query.select_region(0, -1)
        self.invalidate_search(self.query)

    def hide_find(self):
        self.search.set_visible(False)
        self.invalidate_search(self.query)
        self.current.view.grab_focus()

    def invalidate_search(self, source):
        if source is not self.query and source is not self.current.buf:
            return
        self._hits = None
        if self._pending_search:
            GLib.source_remove(self._pending_search)
            self._pending_search = 0
        self.result.set_text('')
        if self.search.get_visible():
            ready = bool(self.query.get_text())
            self.previous.set_sensitive(ready)
            self.next.set_sensitive(ready)
            if ready:
                self._pending_search = GLib.timeout_add(130, self._update_search, source is self.query)

    def _update_search(self, select):
        self._pending_search = 0
        self.find(incremental=True, select=select)
        return GLib.SOURCE_REMOVE

    def find(self, reverse=False, incremental=False, select=True):
        query = self.query.get_text()
        if not self.search.get_visible() or not query:
            self.show_find()
            return
        if self._pending_search:
            GLib.source_remove(self._pending_search)
            self._pending_search = 0
        buf = self.current.buf
        # Store one integer per literal match. Python and GtkTextIter both use
        # Unicode character offsets, so a multibyte prefix needs no conversion.
        if self._hits is None:
            pattern = re.compile(re.escape(query), re.IGNORECASE)
            contents = buf.get_text(*buf.get_bounds(), True)
            self._hits = array('I', (m.start() for m in pattern.finditer(contents)))
        count = len(self._hits)
        self.previous.set_sensitive(bool(count))
        self.next.set_sensitive(bool(count))
        if not count:
            self.result.set_text('No matches')
            return
        if not select:
            self.result.set_text('1 match' if count == 1 else f'{count:,} matches')
            return
        selection = buf.get_selection_bounds()
        index = 0 if reverse or incremental else 1
        pos = selection[index].get_offset() if selection else buf.props.cursor_position
        if reverse:
            hit = (bisect_right(self._hits, pos - len(query)) - 1) % count
        else:
            hit = bisect_left(self._hits, pos) % count
        offset = self._hits[hit]
        buf.select_range(buf.get_iter_at_offset(offset), buf.get_iter_at_offset(offset + len(query)))
        self.result.set_text(f'{hit + 1:,} of {count:,}')
        self.current.view.scroll_to_mark(buf.get_insert(), .05, False, 0, 0)

    def close_doc(self, doc):
        def remove():
            index = self.docs.index(doc)
            self.docs.remove(doc)
            self.tabs.remove(doc.tab)
            self.resize_tabs()
            self.pages.remove(doc.page)
            doc.dispose()
            if not self.docs:
                self.new_document()
            elif doc is self.current:
                self.select(self.docs[min(index, len(self.docs)-1)])
        self._confirm([doc], remove)

    def confirm_close(self, callback):
        self._confirm(self.docs, callback)

    def _confirm(self, docs, callback):
        if self.busy:
            return
        dirty = [doc.name for doc in docs if doc.buf.get_modified()]
        if not dirty:
            callback()
            return
        prompt = G.AlertDialog(message='Discard unsaved changes?', detail='\n'.join(dirty),
                               buttons=['Cancel', 'Discard'], default_button=0, cancel_button=0)
        self.busy = True
        def chosen(dialog, result):
            self.busy = False
            try:
                if dialog.choose_finish(result) == 1:
                    callback()
            except GLib.Error as exc:
                self._error(exc)
        prompt.choose(self.win, None, chosen)

    def _error(self, exc):
        message, detail = 'File operation failed', str(exc)
        if isinstance(exc, GLib.Error):
            if (exc.matches(Gio.io_error_quark(), Gio.IOErrorEnum.CANCELLED)
                    or any(exc.matches(G.DialogError.quark(), code) for code in
                           (G.DialogError.CANCELLED, G.DialogError.DISMISSED))):
                return
            detail = exc.message
            if exc.matches(Gio.io_error_quark(), Gio.IOErrorEnum.WRONG_ETAG):
                message = 'This file changed on disk'
                detail = 'Your changes are still in this tab. Press Ctrl+Shift+S to save a copy.'
        G.AlertDialog(message=message, detail=detail).show(self.win)

    def _choose(self, dialog, save, callback):
        if self.busy:
            return
        self.busy = True
        def finished(dialog, result):
            self.busy = False
            try:
                file = (dialog.save_finish if save else dialog.open_finish)(result)
                callback(file)
            except (GLib.Error, ValueError) as exc:
                self._error(exc)
        (dialog.save if save else dialog.open)(self.win, None, finished)

    def open(self):
        dialog = G.FileDialog(title='Open text file')
        if self.workspace_folder is not None:
            dialog.set_initial_folder(self.workspace_folder)
        self._choose(dialog, False, self.open_file)

    def open_file(self, file):
        """Open or focus a local file, then show the editor on success."""
        try:
            doc = self._read(file)
        except (GLib.Error, ValueError) as exc:
            self._error(exc)
            return None
        if self.on_opened:
            self.on_opened()
        return doc

    def _read(self, file):
        if not file.is_native():
            raise ValueError('Choose a local text file.')
        for doc in self.docs:
            if doc.file and file.equal(doc.file):
                self.select(doc)
                return doc
        info = file.query_info('standard::type,standard::size', Gio.FileQueryInfoFlags.NONE)
        if info.get_file_type() != Gio.FileType.REGULAR or info.get_size() > 4 * 1024**2:
            raise ValueError('Open a regular UTF-8 text file of up to 4 MiB.')
        _, raw, etag = file.load_contents()
        try:
            text = raw.decode('utf-8')
        except UnicodeDecodeError as exc:
            raise ValueError('This file is not UTF-8 text. Choose a UTF-8 text file.') from exc
        if '\0' in text:
            raise ValueError('This appears to be a binary file.')
        doc = self.new_document(text, file.get_basename())
        doc.file, doc.etag = file, etag
        doc.title()
        self.refresh_status(doc.buf)
        return doc

    def save(self, save_as=False):
        doc = self.current
        if doc.file and not save_as:
            try:
                self._write(doc, doc.file)
            except (GLib.Error, ValueError) as exc:
                self._error(exc)
            return
        dialog = G.FileDialog(title='Save text file')
        if doc.file:
            dialog.set_initial_file(doc.file)
        else:
            if self.workspace_folder is not None:
                dialog.set_initial_folder(self.workspace_folder)
            name = doc.name.replace('/', '-')
            dialog.set_initial_name(name if '.' in name else name + '.luau')
        self._choose(dialog, True, lambda file: self._write(doc, file))

    def _write(self, doc, file):
        if not file.is_native():
            raise ValueError('Choose a local text file.')
        if any(other is not doc and other.file and file.equal(other.file) for other in self.docs):
            raise ValueError('That file is already open in another tab.')
        raw = doc.buf.get_text(*doc.buf.get_bounds(), True).encode('utf-8')
        etag = doc.etag if doc.file and file.equal(doc.file) else None
        saved, new_etag = file.replace_contents(raw, etag, False, Gio.FileCreateFlags.NONE)
        if not saved:
            raise ValueError('Could not save this file. Your changes are still in the editor.')
        doc.file, doc.etag, doc.name = file, new_etag, file.get_basename()
        doc.buf.set_modified(False)
        doc.title()
        self.refresh_status(doc.buf)


def editor(win):
    return Editor(win)
