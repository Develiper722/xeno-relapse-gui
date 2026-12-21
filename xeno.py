#!/usr/bin/python3
"""Xeno GTK, local text workspace."""
import sys
import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Gdk', '4.0')
from gi.repository import Gtk as G, Gdk, Gio, GLib
from ui import BASE, box, btn, describe, img, label, space, style
from interface import Interface, Backdrop
from editor import editor
from preferences import Preferences
from library_views import hub
from client_panel import clients
from relapse_api import Manager
from workspace_view import Files
from dashboard import dashboard

NAMES = ('Dashboard', 'Executor', 'Scripthub', 'Client Manager', 'Settings')


def create_window(app):
    win = style(G.ApplicationWindow(application=app, title='Xeno',
                                    default_width=1080, default_height=761), 'xeno')
    stack = G.Stack(hexpand=True, vexpand=True)
    rail = box(v=True, c='rail')
    rail.set_hexpand(False)
    names, nav = [], []
    workspace = editor(win)
    prefs = Preferences(workspace)
    background = Backdrop()
    content = box(rail, stack)
    layer = G.Overlay(child=background)
    layer.add_overlay(content)
    layer.set_measure_overlay(content, True)
    win.set_child(layer)
    interface = Interface(win, layer, rail, stack, prefs, background, NAMES)
    win.interface = interface

    def show(index):
        if index == 2:
            files.choose_view('Examples')
        stack.set_visible_child_name(NAMES[index])
        for i, button in enumerate(nav):
            (button.add_css_class if i == index else button.remove_css_class)('selected')
            button.update_state([G.AccessibleState.SELECTED], [i == index])
        if index == 1:
            workspace.current.view.grab_focus()
        interface.page_changed(index)

    files = Files(prefs, show)
    workspace.on_opened = lambda: show(1)

    def open_document(text, name):
        workspace.new_document(text, name)
        show(1)

    def toggle_rail():
        collapse = brand.get_visible()
        brand.set_visible(not collapse)
        (rail.add_css_class if collapse else rail.remove_css_class)('compact')
        interface.set_compact(collapse)
        for text in names:
            text.set_visible(not collapse)
        arrow.set_child(img('right' if collapse else 'chevron'))
        describe(arrow, ('Expand' if collapse else 'Collapse') + ' sidebar (Ctrl+B)')

    def maximize():
        if not win.get_resizable():
            return
        if win.is_maximized():
            win.unmaximize()
        else:
            win.maximize()

    def window_button(icon, hint, callback):
        return describe(btn(img(icon), callback, 'control ' + icon), hint)

    controls = box(space(), window_button('min', 'Minimize', win.minimize),
                   window_button('expand', 'Maximize or restore', maximize),
                   window_button('close', 'Close', win.close), c='top')
    win.set_titlebar(style(G.WindowHandle(child=controls), 'frame-header'))
    brand = img('brand')
    arrow = describe(btn(img('chevron'), toggle_rail, 'fold'), 'Collapse sidebar (Ctrl+B)')
    rail.append(box(brand, space(), arrow, c='brand'))
    manifest = hub(open_document, interface.notify)
    manager = Manager(dispatch=GLib.idle_add)
    samples = clients(manager, interface.set_count)
    manager.set_handler(samples.handle)
    manager.start()

    def execute_document(name, source):
        clients_found = manager.snapshot()
        if not clients_found:
            samples.record('No Relapse clients attached.', 'error')
            interface.notify('No Relapse clients attached')
            return
        targets = samples.targets()
        if not targets:
            samples.record('No clients selected.', 'error')
            interface.notify('Select at least one client')
            return
        results = manager.execute(name, source, targets)
        for profile, result in results:
            if result == 'queued':
                samples.record(f'{profile}  queued {name}', 'info')
            else:
                samples.record(f'{profile}  not sent: {result}', 'error')
        if any(result == 'queued' for _, result in results):
            interface.log(f'Sent {name} to ' + ', '.join(
                profile for profile, result in results if result == 'queued'))

    workspace.on_execute = execute_document
    workspace.on_attach = manager.refresh
    for i, widget in enumerate((dashboard(), workspace, files.hub(manifest),
                                samples, prefs.panel())):
        stack.add_named(widget, NAMES[i])
        text = label(NAMES[i])
        names.append(text)
        icon = interface.client_icon if i == 3 else img(f'nav{i}')
        button = btn(box(icon, text, gap=7), lambda i=i: show(i), 'nav')
        describe(button, f'{NAMES[i]} (Ctrl+{i+1})')
        nav.append(button)
        rail.append(button)

    def key(_controller, keyval, _code, state):
        if keyval == Gdk.KEY_Escape and stack.get_visible_child_name() == 'Scripthub' and files.switch.get_visible_child_name() == 'Workspace':
            files.choose_view('Examples')
            return True
        if not state & Gdk.ModifierType.CONTROL_MASK:
            return False
        keyval = Gdk.keyval_to_lower(keyval)
        if Gdk.KEY_1 <= keyval <= Gdk.KEY_5:
            show(keyval - Gdk.KEY_1)
        elif keyval == Gdk.KEY_b:
            toggle_rail()
        elif (keyval == Gdk.KEY_m and state & Gdk.ModifierType.SHIFT_MASK
              and stack.get_visible_child() == samples):
            samples.open_preview()
        elif keyval == Gdk.KEY_q:
            win.close()
        elif keyval == Gdk.KEY_p:
            files.open_browser(True)
        elif not workspace.get_mapped() and keyval in (Gdk.KEY_t, Gdk.KEY_n):
            files.new_doc()
        elif not workspace.get_mapped() and keyval == Gdk.KEY_o:
            workspace.open()
        else:
            return False
        return True

    def request_close(window):
        workspace.confirm_close(prefs.finish)
        return True

    def drop(_target, value, _x, _y):
        if workspace.busy:
            return False
        return workspace.open_file(value) is not None

    drop_target = G.DropTarget.new(Gio.File, Gdk.DragAction.COPY)
    drop_target.connect('drop', drop)
    win.add_controller(drop_target)
    keys = G.EventControllerKey.new()
    keys.set_propagation_phase(G.PropagationPhase.CAPTURE)
    keys.connect('key-pressed', key)
    win.add_controller(keys)
    win.connect('close-request', request_close)
    def closed(*_):
        samples.close()
        files.index.close()
        manager.close()
    win.connect('destroy', closed)
    win.connect('unrealize', lambda *_: files.index.close())
    interface.bind()
    show(interface.start_page)
    win.preferences = prefs
    win.files = files
    win.samples = samples
    win.manager = manager
    win.navigate = show
    return win


def start(app):
    win = app.get_active_window()
    if win:
        win.present()
        return win
    settings = G.Settings.get_default()
    if settings is None:
        raise RuntimeError('Xeno requires a desktop display (Wayland or X11).')
    if settings.find_property('gtk-interface-color-scheme'):
        settings.set_property('gtk-interface-color-scheme', G.InterfaceColorScheme.DARK)
    else:
        settings.set_property('gtk-application-prefer-dark-theme', True)
    for sheet in ('theme.css', 'editor.css', 'library_views.css', 'clients.css', 'settings.css'):
        css = G.CssProvider()
        css.load_from_path(str(BASE / sheet))
        G.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css, 801)
    win = create_window(app)
    win.present()
    win.preferences.restore()
    return win


def open_files(app, files, _count, _hint):
    win = start(app)
    for file in files:
        win.preferences.editor.open_file(file)


if __name__ == '__main__':
    app = G.Application(application_id='local.preview.Xeno',
                        flags=Gio.ApplicationFlags.NON_UNIQUE | Gio.ApplicationFlags.HANDLES_OPEN)
    app.connect('activate', start)
    app.connect('open', open_files)
    sys.exit(app.run(sys.argv))
