"""Integration test for a disposable GTK display, using a fresh local profile."""
import os
from pathlib import Path
import sys
import tempfile


def check(home):
    os.environ['HOME'] = str(home)
    for key in ('config', 'state', 'data', 'cache'):
        os.environ[f'XDG_{key.upper()}_HOME'] = str(home / key)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import xeno
    import local_storage as api
    from gi.repository import Gtk, Gio, GLib
    from time import monotonic

    def wait_until(predicate):
        deadline = monotonic() + 4
        context = GLib.MainContext.default()
        while not predicate() and monotonic() < deadline:
            context.iteration(False)
            GLib.usleep(3000)
        assert predicate(), 'Workspace update timed out'
    app = Gtk.Application(application_id='local.preview.Xeno.Test',
                          flags=Gio.ApplicationFlags.NON_UNIQUE)
    app.register(None)
    win = xeno.start(app)
    rail, stack = win.interface.rail, win.interface.stack
    buttons = [button for button in rail if button.has_css_class("nav")][:len(xeno.NAMES)]
    for name, button in zip(xeno.NAMES, buttons, strict=True):
        button.emit('clicked')
        assert stack.get_visible_child_name() == name

    def walk(widget):
        yield widget
        for child in widget:
            yield from walk(child)

    controls = {w.get_tooltip_text(): w for w in walk(stack.get_visible_child())
                if isinstance(w, (Gtk.Switch, Gtk.SpinButton, Gtk.DropDown))}
    controls['Restore Tabs'].set_active(True)
    controls['Editor Word Wrap'].set_active(True)
    controls['Editor Minimap'].set_active(False)
    controls['Font size in pixels'].set_value(17)
    controls['Tab width'].set_selected(2)
    prefs = win.preferences
    assert prefs.change('directory', str(home))
    assert api.load_settings()['word_wrap']
    buttons[1].emit('clicked')
    editor = prefs.editor
    initial = editor.current
    assert initial.tab.get_size_request()[0] == 201
    extra = editor.new_document()
    assert editor.tabs.has_css_class('multiple')
    assert all(doc.tab.get_size_request()[0] == 201 for doc in editor.docs)
    medium = [editor.new_document() for _ in range(2)]
    wait_until(lambda: editor.docs[-1].tab.get_size_request()[0] < 201)
    assert all(120 <= doc.tab.get_size_request()[0] < 201 for doc in editor.docs)
    overflow = [editor.new_document() for _ in range(4)]
    wait_until(lambda: editor.docs[-1].tab.get_size_request()[0] == 120)
    assert all(doc.tab.get_size_request()[0] == 120 for doc in editor.docs)
    for doc in reversed(overflow + medium):
        editor.close_doc(doc)
    editor.close_doc(extra)
    assert not editor.tabs.has_css_class('multiple')
    assert editor.current is initial and initial.tab.get_size_request()[0] == 201
    assert editor.current.view.get_wrap_mode() == Gtk.WrapMode.WORD_CHAR
    assert editor.workspace_folder.get_path() == str(home)
    assert not editor.current.map.get_visible()
    assert editor.font_size == 17 and editor.indent_width == 8
    for i in range(2):
        path = home / ('text %d.txt' % i)
        doc = editor.new_document('Hello, world!\nsecond line')
        assert not doc.map.get_visible()
        editor._write(doc, Gio.File.new_for_path(str(path)))
        assert path.read_text() == 'Hello, world!\nsecond line'
        doc.buf.place_cursor(doc.buf.get_iter_at_offset(7 + i))
    browser = win.files
    browser.open_browser(True)
    wait_until(lambda: len(browser.matches) == 2)
    browser.order.set_selected(1)
    assert browser.matches[0].name == 'text 0.txt'
    browser.query.set_text('text 1')
    assert len(browser.matches) == 1
    browser.query.emit('activate')
    assert stack.get_visible_child_name() == 'Executor'
    assert editor.current.name == 'text 1.txt' and len(editor.docs) == 3
    editor.actions['trash'].emit('clicked')
    assert editor.current.buf.get_char_count() == 0
    editor.actions['undo'].emit('clicked')
    assert editor.current.buf.props.text == 'Hello, world!\nsecond line'
    editor.show_find()
    editor.query.set_text('l')
    editor.find()
    assert editor.result.get_text().endswith('of 4'), editor.result.get_text()
    editor.hide_find()
    editor.select(editor.docs[1])
    assert editor.current.buf.props.cursor_position == 7
    print('PASS: workspace monitoring, sorting, search, existing tab selection and undo')
    prefs.finish()
    assert api.load_tabs()[1] == 0
    (home / 'text 1.txt').write_text('New')
    win = xeno.create_window(app)
    prefs = win.preferences
    prefs.restore()
    ed = prefs.editor
    assert len(ed.docs) == 2 and ed.current == ed.docs[0]
    assert ed.current.buf.props.cursor_position == 7
    assert ed.docs[1].buf.props.cursor_position == 3
    assert ed.docs[1].buf.props.text == 'New'
    assert ed.font_size == 17 and ed.hide_map and ed.word_wrap
    assert prefs.change('restore_tabs', False)
    assert api.load_tabs()[0] == []
    win.files.index.close()
    prefs.finish()
    print('PASS: 5 pages, GTK settings controls, UTF-8 files, tab selection and restart')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='xeno-ui-') as tmp:
        check(Path(tmp))
