"""Live Relapse client list and script output for the Client Manager page."""
import threading
import time

import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Gdk', '4.0')
from gi.repository import Gdk, GLib, Gtk, Pango

import avatars
from ui import box, btn, describe, fill, img, label, page, scroll, space, style


STATES = {
    'ready': ('Attached', 'attached'),
    'waiting': ('Attaching', 'attaching'),
    'connecting': ('Attaching', 'attaching'),
}
FAILED = ('Failed', 'failed')


def _icon(name, size=14, classes=''):
    image = style(img(name), classes)
    image.set_valign(Gtk.Align.CENTER)
    image.set_halign(Gtk.Align.CENTER)
    image.set_size_request(size, size)
    return image


def _status(client):
    return STATES.get(client['state'], FAILED)


def _details(client):
    info = Gtk.Popover(has_arrow=False)
    lines = [
        label(client['profile'], 'bold'),
        label(client['path'], 'muted'),
        label('Session ' + (str(client['session']) if client['session'] else 'not ready'),
              'muted'),
    ]
    if client['display'] and client['display'] != client['username']:
        lines.append(label('Display name: ' + client['display'], 'muted'))
    if client['place'] or client['game']:
        lines.append(label('Place: ' + (client['game'] or client['place']), 'muted'))
    if client['job']:
        lines.append(label('Job: ' + client['job'], 'muted'))
    if client['error']:
        lines.append(label(client['error'], 'muted'))
    info.set_child(box(*lines, v=True, gap=6, c='library-options'))
    details = describe(Gtk.MenuButton(popover=info), 'Show client details')
    style(details, 'client-details')
    details.set_child(_icon('search'))
    return details


def client_row(client, selected, on_toggle, avatar, username):
    """Build one live client row from a manager snapshot."""
    state, css = _status(client)
    failed = css == 'failed'
    user = fill(label(username, 'client-name'))
    user.set_ellipsize(Pango.EllipsizeMode.END)
    person = box(avatar, box(_icon('user'), user, gap=7), gap=14)

    game_name = client['game'] or 'Unknown Game'
    game_title = fill(label(game_name, 'client-location'))
    game_title.set_ellipsize(Pango.EllipsizeMode.END)
    game = box(_icon('game', 28),
               box(game_title, label(client['profile'], 'client-game'), v=True, gap=2),
               _details(client), gap=11)
    game.set_valign(Gtk.Align.CENTER)

    bullet = label('!', 'client-warning', .5) if failed else box(c='client-ring')
    badge = box(bullet, label(state.upper()), gap=6, c='client-badge ' + css)
    badge.set_tooltip_text(client['error'] or 'Live Relapse client')
    badge.set_valign(Gtk.Align.CENTER)
    badge.get_first_child().set_valign(Gtk.Align.CENTER)
    status = box(label(f"# PID: {client['pid'] or '—'}", 'client-pid'), badge, gap=18)
    if failed:
        power = box(_icon('tool2'), c='client-power')
        power.set_valign(Gtk.Align.CENTER)
        power.set_tooltip_text(client['error'] or 'Client is not attached')
        status.insert_child_after(power, status.get_first_child())
    status.set_margin_start(25)
    row = style(Gtk.ToggleButton(active=selected), 'client-row')
    row.set_child(box(person, game, status, gap=18))
    row.set_size_request(-1, 60)
    row.update_property([Gtk.AccessibleProperty.LABEL],
                        [f"Select {username} • {state}"])
    row.set_tooltip_text(client['path'])
    row.connect('toggled', lambda button: on_toggle(client['path'], button.get_active()))
    return row, user


def clients(manager, on_count=None):
    """Return the Client Manager page and subscribe it to manager events."""
    rows = {}
    selected = set()
    signature = None
    active = True
    status = label('Scanning local executor sockets…', 'muted')
    counter = label('', 'muted')
    empty = label('No clients found. Start Relapse to attach.', 'muted', .5)
    empty.set_margin_top(82)
    listing = box(v=True, gap=22, c='client-list')

    output = Gtk.TextView(editable=False, cursor_visible=False, monospace=True,
                          wrap_mode=Gtk.WrapMode.WORD_CHAR, top_margin=10,
                          left_margin=12, right_margin=12, bottom_margin=10)
    output.add_css_class('client-output')
    output.get_buffer().create_tag('error', foreground='#ed4246')
    output.get_buffer().create_tag('info', foreground='#9a9a9a')
    text = output.get_buffer()
    lines = []

    def record(line, level='info'):
        lines.append((time.strftime('%H:%M:%S  ') + line, level == 'error'))
        if len(lines) > 200:
            del lines[:50]
        text.set_text('\n'.join(item for item, _ in lines))
        if level == 'error':
            # Tags are positional, so only the newest error line needs styling.
            line = max(0, text.get_line_count() - 1)
            if text.get_line_count():
                begin = text.get_iter_at_line(line)[1]
                end = text.get_iter_at_line(line)[1]
                end.forward_to_line_end()
                text.apply_tag_by_name('error', begin, end)
        end = text.get_end_iter()
        text.place_cursor(end)
        output.scroll_to_iter(end, 0, False, 0, 1)

    def append_event(event):
        kind, profile = event.get('kind'), event.get('profile', '')
        if kind == 'log':
            record(f"{profile}  {event.get('level', 'info')}: {event.get('text', '')}")
        elif kind == 'result':
            detail = event.get('detail') or ('submitted' if event.get('submitted')
                                             else 'script rejected')
            record(f"{profile}  {detail}",
                   'info' if event.get('submitted') else 'error')
        elif kind == 'error':
            record(f"{profile}  {event.get('detail', 'Client error')}", 'error')
        elif kind == 'removed':
            record(f"{profile}  disconnected")

    def toggle(path, active):
        (selected.add if active else selected.discard)(path)
        row = rows.get(path)
        if row is not None and row.get_active() != active:
            row.set_active(active)
        count()

    def count():
        snapshot = manager.snapshot()
        ready = sum(item['ready'] for item in snapshot)
        selected_count = sum(item['path'] in selected for item in snapshot)
        counter.set_text(f'{selected_count} of {len(snapshot)} selected')
        status.set_text(
            f'{len(snapshot)} client{"s" if len(snapshot) != 1 else ""} · {ready} ready'
            if snapshot else 'No clients found. Start Relapse to attach.')
        if on_count is not None:
            on_count(ready)

    textures = {}
    pending = set()
    attempted = set()
    pictures = {}
    names = {}
    profiles = {}

    def install_avatar(picture, user_id):
        texture = textures.get(user_id)
        if texture is None:
            path = avatars.cached(user_id)
            if path is None:
                return False
            try:
                texture = Gdk.Texture.new_from_filename(str(path))
            except (GLib.Error, OSError):
                return False
            textures[user_id] = texture
        picture.set_paintable(texture)
        return True

    def avatar_done(user_id, path, profile):
        pending.discard(user_id)
        if not active:
            return False
        if profile:
            profiles[user_id] = profile
            for uid, label in list(names.values()):
                if uid == user_id:
                    label.set_text(profile['name'])
                    label.set_tooltip_text(profile['display'])
        if path is not None:
            try:
                texture = Gdk.Texture.new_from_filename(str(path))
            except (GLib.Error, OSError):
                return False
            textures[user_id] = texture
            for uid, picture in list(pictures.values()):
                if uid == user_id:
                    picture.set_paintable(texture)
                    picture.set_tooltip_text('Roblox avatar')
        return False

    def avatar_for(client):
        picture = Gtk.Picture(can_shrink=True, content_fit=Gtk.ContentFit.CONTAIN)
        picture.set_size_request(29, 29)
        picture.set_valign(Gtk.Align.CENTER)
        style(picture, 'client-avatar')
        user_id = client['user_id']
        pictures[client['path']] = user_id, picture
        if avatars.valid_id(user_id) and not install_avatar(picture, user_id):
            picture.set_tooltip_text('Loading Roblox avatar…')
            if user_id not in pending and user_id not in attempted:
                pending.add(user_id)
                attempted.add(user_id)
                def fetch():
                    try:
                        path = avatars.fetch(user_id)
                    except Exception:
                        path = None
                    try:
                        profile = avatars.user(user_id)
                    except Exception:
                        profile = None
                    GLib.idle_add(avatar_done, user_id, path, profile)
                threading.Thread(target=fetch, daemon=True,
                                 name='xeno-avatar-' + user_id).start()
        return picture

    def rebuild(snapshot):
        nonlocal signature
        key = tuple((item['path'], item['state'], item['profile'], item['pid'],
                     item['session'], item['username'], item['display'],
                     item['user_id'], item['game'], item['place'], item['job'],
                     item['error'])
                    for item in snapshot)
        if key == signature:
            return
        signature = key
        for path in [path for path in selected
                     if path not in {item['path'] for item in snapshot}]:
            selected.discard(path)
        for path in {item['path'] for item in snapshot} - selected:
            if path not in rows:
                selected.add(path)
        rows.clear()
        while (child := listing.get_first_child()) is not None:
            listing.remove(child)
        present = {item['path'] for item in snapshot}
        for path in [path for path in pictures if path not in present]:
            del pictures[path]
        for path in [path for path in names if path not in present]:
            del names[path]
        for item in snapshot:
            user_id = item['user_id']
            profile = profiles.get(user_id)
            username = ((profile or {}).get('name')
                        or item['username'] or item['profile'])
            row, name = client_row(item, item['path'] in selected, toggle,
                                   avatar_for(item), username)
            rows[item['path']] = row
            names[item['path']] = user_id, name
            listing.append(row)
        listing.append(empty)
        while (child := options.get_last_child()) is not None and child is not options.get_first_child():
            options.remove(child)
        for item in snapshot:
            state, _ = _status(item)
            options.append(btn(f"{item['profile']} · {state}",
                               lambda item=item: (toggle(item['path'], True), popup.popdown())))

    def refresh(*_):
        snapshot = manager.snapshot()
        rebuild(snapshot)
        empty.set_visible(not snapshot)
        for item in snapshot:
            if item['path'] in rows:
                rows[item['path']].set_visible(True)
        count()

    def handle(event):
        if not active:
            return
        append_event(event)
        refresh()

    def set_all(active):
        for item in manager.snapshot():
            (selected.add if active else selected.discard)(item['path'])
            row = rows.get(item['path'])
            if row is not None and row.get_active() != active:
                row.set_active(active)
        refresh()

    def targets():
        available = {item['path'] for item in manager.snapshot()}
        return {path for path in selected if path in available}

    popup = Gtk.Popover(has_arrow=False)
    picker = style(Gtk.MenuButton(popover=popup), 'client-picker')
    describe(picker, 'Choose attached clients (Ctrl+Shift+M)')
    picker.set_child(box(_icon('people', 14, 'client-counter'), counter, gap=7))
    options = box(label('Live clients', 'client-menu-heading'), v=True, gap=3,
                  c='client-menu')
    popup.set_child(options)

    select_all = btn('Select All', lambda: set_all(True))
    deselect = btn('Deselect All', lambda: set_all(False))
    header = box(select_all, deselect, space(), picker, gap=7,
                 c='card small client-actions')
    listing.append(empty)
    content = box(header, status, listing,
                  box(label('Execution Output', 'heading'),
                      scroll(output), v=True, gap=9, c='card client-output-card'),
                  v=True, gap=18, c='client-list')
    pane = page(content)
    pane.open_preview = picker.popup
    pane.record = record
    pane.refresh = refresh
    pane.handle = handle
    pane.targets = targets
    pane.manager = manager
    def close_panel():
        nonlocal active
        active = False
    pane.close = close_panel
    refresh()
    return pane
