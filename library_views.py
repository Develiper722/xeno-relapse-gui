"""Offline catalogue and sample client for the GTK preview."""
from typing import NamedTuple

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk, GLib, Pango

from ui import box, btn, fill, img, label, page, space, style


class Listing(NamedTuple):
    title: str
    game: str
    date: str
    views: int
    stars: int
    verified: bool

    def note(self):
        return (
            f"-- {self.title}\n"
            f"-- {self.game}\n"
            f"-- {self.date}  ·  {self.views:,} views  ·  {self.stars} stars\n"
            "-- Offline catalogue entry. This tab contains the listing details only.\n"
        )


# Incomplete fields below the fold of the supplied reference use sample values.
_ITEMS = (
    Listing("OVERFLOW | GODMODE, INSTANT GRAB, FREE VIP + MORE",
            "Escape Tsunami For Brainrots!", "1/30/2026", 4972, 2, True),
    Listing("LUMIN HUB | TP TO END IN 1 SECOND",
            "Escape Tsunami For Brainrots!", "1/11/2026", 5524, 3, True),
    Listing("Predictor And AutoObby Ioduadro EASY KEY NO ADS",
            "Obby", "1/11/2026", 1207, 1, False),
    Listing("AUTO FARM | DUPE | TOWER TRIALS | ULTIMATUM | MACHINES",
            "Tower Trials", "1/11/2026", 2843, 2, False),
)


def _icon(name, size=14, classes=""):
    image = style(img(name), classes)
    image.set_valign(Gtk.Align.CENTER)
    image.set_halign(Gtk.Align.CENTER)
    image.set_size_request(size, size)
    return image


def _describe(widget, description):
    widget.update_property([Gtk.AccessibleProperty.LABEL], [description])
    widget.set_tooltip_text(description)
    return widget


def _chip(icon, text):
    chip = box(_icon(icon, 11, "library-ink"), label(text), gap=4,
               c="library-chip library-" + icon)
    chip.set_halign(Gtk.Align.START)
    return chip


def _stat(icon, text):
    return box(_icon(icon, 12), label(text), gap=5, c="library-stat")


def _listing(index, item, open_document, on_notify=None):
    # Overlay keeps the fixed crop height when a narrower window reflows the grid.
    picture = img(f"cover{index}")
    picture.set_content_fit(Gtk.ContentFit.COVER)
    cover = style(Gtk.Overlay(child=box()), "library-cover")
    cover.set_size_request(-1, 146)
    cover.set_overflow(Gtk.Overflow.HIDDEN)
    cover.add_overlay(picture)

    title = fill(label(item.title, "library-title"))
    title.set_ellipsize(Pango.EllipsizeMode.END)
    title.set_max_width_chars(24)
    title.set_wrap(True)
    title.set_lines(2)
    title.set_valign(Gtk.Align.START)
    title.set_tooltip_text(item.title)
    tags = box(v=True, gap=6, c="verified-tags" if item.verified else "")
    if item.verified:
        tags.append(_chip("check", "VERIFIED"))
    tags.append(_chip("key", "KEY"))
    meta = box(title, tags, gap=8, c="library-meta" if item.verified else "library-meta unverified")
    game = label(item.game, "library-game")
    game.set_ellipsize(Pango.EllipsizeMode.END)
    stats = box(_stat("eye", f"{item.views:,}"), _stat("star", str(item.stars)),
                _stat("download", "free"), gap=15, c="library-stats")

    copy_icon = _icon("copy")
    copy_feedback = _icon("check")
    copy_button = _describe(style(Gtk.Button(child=copy_icon), "library-copy"),
                            "Copy listing title")
    blink = None

    def reset_copy():
        nonlocal blink
        copy_button.set_child(copy_icon)
        blink = None
        return GLib.SOURCE_REMOVE

    def copy_title(button):
        nonlocal blink
        button.get_clipboard().set(item.title)
        if blink is not None:
            GLib.source_remove(blink)
        button.set_child(copy_feedback)
        blink = GLib.timeout_add(1200, reset_copy)

    copy_button.connect("clicked", copy_title)

    def open_note():
        name = item.title.split("|")[0].strip().split(" ")[0].title()
        open_document(item.note(), name + ".txt")
        if on_notify is not None:
            on_notify('Opened a local catalogue note')

    open_button = btn("Open in Tab", open_note, "library-open")
    open_button.set_tooltip_text("Open this listing as a text note")
    date = fill(label(item.date, "muted"))
    date.set_ellipsize(Pango.EllipsizeMode.END)
    date.set_max_width_chars(9)
    date.set_tooltip_text(item.date)
    footer = box(date, copy_button, open_button, btn("Execute Script", c="library-execute"),
                 gap=7, c="library-footer small")
    return box(cover, meta, game, stats, footer, v=True, c="library-card card")


def hub(open_document, on_notify=None):
    query = style(Gtk.Entry(placeholder_text="Search scripts...", hexpand=True,
                            has_frame=False), "library-query")
    query.set_width_chars(6)
    query.update_property([Gtk.AccessibleProperty.LABEL], ["Search catalogue"])
    source = label("POWERED BY SCRIPTBLOX", "library-source")
    source.set_tooltip_text("Offline sample catalogue")
    source.set_hexpand(False)
    verified = Gtk.CheckButton(label="Verified only")
    sort = Gtk.CheckButton(label="Most viewed first")
    filters = Gtk.Popover(has_arrow=False)
    options = box(verified, sort, v=True, gap=10, c="library-options")
    filters.set_child(options)
    menu = style(Gtk.MenuButton(popover=filters), "library-filter")
    filter_text = label("Filter")
    menu.set_child(box(_icon("filter"), filter_text, gap=7))
    menu.set_tooltip_text("Filter or sort the sample catalogue")

    results = style(Gtk.FlowBox(homogeneous=True, min_children_per_line=1,
                                max_children_per_line=2, column_spacing=22,
                                row_spacing=22, selection_mode=Gtk.SelectionMode.NONE,
                                valign=Gtk.Align.START), "library-grid")
    cards = [_listing(i, item, open_document, on_notify) for i, item in enumerate(_ITEMS)]
    empty = box(label("No matching scripts", "bold", .5), v=True, gap=12,
                c="library-empty")
    empty.set_halign(Gtk.Align.CENTER)

    def search(*_):
        words = query.get_text().casefold().split()
        matched = [
            i for i, item in enumerate(_ITEMS)
            if (not verified.get_active() or item.verified)
            and all(word in (item.title + " " + item.game).casefold() for word in words)
        ]
        if sort.get_active():
            matched.sort(key=lambda i: _ITEMS[i].views, reverse=True)
        filter_count = int(verified.get_active()) + int(sort.get_active())
        filter_text.set_text(f"Filter ({filter_count})" if filter_count else "Filter")
        # FlowBox wraps each card in a FlowBoxChild. Detach cards for reuse.
        while (child := results.get_first_child()) is not None:
            child.set_child(None)
            results.remove(child)
        for i in matched:
            results.append(cards[i])
        results.set_visible(bool(matched))
        empty.set_visible(not matched)

    def reset():
        query.set_text("")
        verified.set_active(False)
        sort.set_active(False)
        query.grab_focus()

    empty.append(btn("Reset search", reset))
    for element, signal in ((query, "changed"), (query, "activate"),
                            (verified, "toggled"), (sort, "toggled")):
        element.connect(signal, search)
    find = btn(box(_icon("search", 14, "library-ink"), label("Search"), gap=8),
               search, "library-submit")
    toolbar = box(query, source, menu, find, c="library-bar")
    search()
    return style(page(toolbar, results, empty), "examples")


def _attached_fields():
    info = Gtk.Popover(has_arrow=False)
    info.set_child(box(label("Sample client", "bold"), label("Username"),
                       label("[UP] Just a baseplate."), label("The Local Maze", "muted"),
                       label("PID 26064 • Offline preview", "muted"), v=True, gap=6,
                       c="library-options"))
    details = _describe(Gtk.MenuButton(popover=info), "Show sample client details")
    style(details, "client-details")
    details.set_child(_icon("search"))

    user = fill(label("Username", "client-name"))
    user.set_ellipsize(Pango.EllipsizeMode.END)
    person = box(_icon("avatar", 29), box(_icon("user"), user, gap=7), gap=14)
    game_title = label("[UP] Just a baseplate.", "client-location")
    game_title.set_ellipsize(Pango.EllipsizeMode.END)
    game = box(_icon("game", 28), box(game_title, label("The Local Maze", "client-game"),
                                      v=True, gap=2), details, gap=11)
    game.set_valign(Gtk.Align.CENTER)
    return person, game


def _unknown_fields(failed):
    name = fill(label("[!] Failed" if failed else "Sample", "client-value"))
    name.set_ellipsize(Pango.EllipsizeMode.END)
    person = box(_icon("user"), label("Username:", "client-name"), name, gap=8)
    if not failed:
        avatar = box(_icon("user"), c="client-placeholder")
        avatar.set_valign(Gtk.Align.CENTER)
        person.prepend(avatar)
    game = fill(box(label("N/A", "game-placeholder", .5),
                    label("Unknown Game", "client-value muted"), gap=11))
    game.set_valign(Gtk.Align.CENTER)
    return person, game


def _client_row(state, pid):
    """Each row is a static illustration. Only its selection can change."""
    row = style(Gtk.ToggleButton(active=True), "client-row")
    row.update_property([Gtk.AccessibleProperty.LABEL], [f"Select sample client • {state}"])
    row.set_tooltip_text("Offline sample client • Select or deselect this row")
    failed = state == "Failed"
    person, game = _attached_fields() if state == "Attached" else _unknown_fields(failed)
    bullet = label("!", "client-warning", .5) if failed else box(c="client-ring")
    badge = box(bullet, label(state.upper()), gap=6, c="client-badge " + state.lower())
    badge.set_tooltip_text("Offline sample status")
    badge.set_valign(Gtk.Align.CENTER)
    badge.get_first_child().set_valign(Gtk.Align.CENTER)
    status = box(label(f"# PID: {pid}", "client-pid"), badge, gap=18)
    if failed:
        power = box(_icon("tool2"), c="client-power")
        power.set_valign(Gtk.Align.CENTER)
        power.set_tooltip_text("Offline preview only")
        status.insert_child_after(power, status.get_first_child())
    status.set_margin_start(25)
    row.set_child(box(person, game, status, gap=18))
    row.set_size_request(-1, 60)

    return row


def clients(on_count=None):
    """Switch between local examples using the existing selection counter."""
    rows = {state: _client_row(state, pid) for state, pid in (
        ("Attached", 26064), ("Attaching", 7376), ("Failed", 1660))}
    count = label("", "muted")
    popup = Gtk.Popover(has_arrow=False)
    picker = style(Gtk.MenuButton(popover=popup), "client-picker")
    _describe(picker, "Choose an offline client preview (Ctrl+Shift+M)")
    picker.set_child(box(_icon("people", 14, "client-counter"), count, gap=7))
    options = box(label("Offline preview", "client-menu-heading"), v=True, gap=3,
                  c="client-menu")
    popup.set_child(options)
    empty = label("No clients found.", "muted", .5)
    empty.set_margin_top(82)
    selected_scene = None
    active_rows = []

    def update_count(*_):
        selected = sum(row.get_active() for row in active_rows)
        count.set_text(f"{selected} of {len(active_rows)} selected")
        picker.update_property([Gtk.AccessibleProperty.LABEL],
                               [count.get_text() + " • Choose an offline client preview"])

    def select_all(active):
        for row in active_rows:
            row.set_active(active)

    select = btn("Select All", lambda: select_all(True))
    deselect = btn("Deselect All", lambda: select_all(False))
    header = box(select, deselect, space(), picker, gap=7, c="card small client-actions")
    content = box(header, *rows.values(), empty, v=True, gap=22, c="client-list")
    for row in rows.values():
        row.connect("toggled", update_count)

    def show_scene(name):
        nonlocal selected_scene
        popup.popdown()
        if name == selected_scene:
            return
        active_rows.clear()
        for state, row in rows.items():
            visible = name in (state, "Multiple clients")
            row.set_visible(visible)
            if visible:
                active_rows.append(row)
        empty.set_visible(not active_rows)
        select.set_sensitive(bool(active_rows))
        deselect.set_sensitive(bool(active_rows))
        select_all(True)
        update_count()
        for scene, button in choices.items():
            (button.add_css_class if scene == name else button.remove_css_class)("chosen")
        if on_count is not None:
            on_count(len(active_rows) if name in ("Attached", "Multiple clients") else 0)
        selected_scene = name

    choices = {}
    for name in (*rows, "No clients", "Multiple clients"):
        button = btn(label(name), lambda name=name: show_scene(name), "client-option")
        options.append(button)
        choices[name] = button
    show_scene("Attached")
    pane = page(content)
    pane.open_preview = picker.popup
    return pane
