"""Shared GTK widgets and the screenshot artwork."""
from functools import lru_cache
from pathlib import Path
import cairo
import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Gdk', '4.0')
from gi.repository import Gdk, GLib, Gtk as G

BASE = Path(__file__).resolve().parent


def style(widget, classes):
    for cls in classes.split():
        widget.add_css_class(cls)
    return widget


def box(*items, v=False, gap=0, c=''):
    b = G.Box(orientation=G.Orientation.VERTICAL if v else G.Orientation.HORIZONTAL, spacing=gap)
    for item in items:
        b.append(item)
    return style(b, c)


def label(text, c='', x=0):
    return style(G.Label(label=text, xalign=x), c)


def fill(widget):
    widget.set_hexpand(True)
    return widget


def space():
    return fill(box())


@lru_cache(maxsize=64)
def texture(name):
    # Each small control is drawn at its intrinsic size. Cairo's opaque PNG
    # surfaces have a spare byte, so composite onto ARGB32 before uploading.
    src = cairo.ImageSurface.create_from_png(str(BASE / 'art' / (name + '.png')))
    w, h = src.get_width(), src.get_height()
    buf = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
    ctx = cairo.Context(buf)
    ctx.set_source_surface(src)
    ctx.paint()
    buf.flush()
    return Gdk.MemoryTexture.new(w, h, Gdk.MemoryFormat.B8G8R8A8_PREMULTIPLIED,
                                 GLib.Bytes.new(bytes(buf.get_data())), buf.get_stride())


def img(name):
    tex = texture(name)
    pic = G.Picture.new_for_paintable(tex)
    if not name.startswith('cover'):
        pic.set_size_request(tex.get_width(), tex.get_height())
        pic.set_content_fit(G.ContentFit.SCALE_DOWN)
        pic.set_halign(G.Align.CENTER)
        pic.set_valign(G.Align.CENTER)
    return pic


def symbol(name, size=16):
    """Scalable line artwork. Keep the original pixel aspect ratio in HiDPI."""
    picture = G.Picture.new_for_paintable(texture('line-' + name))
    picture.set_content_fit(G.ContentFit.CONTAIN)
    picture.set_can_shrink(True)
    # Overlay children don't contribute their natural (72px) size to layout.
    icon = G.Overlay(child=box())
    icon.set_halign(G.Align.CENTER)
    icon.set_valign(G.Align.CENTER)
    icon.set_size_request(size, size)
    icon.add_overlay(picture)
    return style(icon, 'symbol')


def describe(widget, description):
    widget.set_tooltip_text(description)
    widget.update_property([G.AccessibleProperty.LABEL], [description])
    return widget


def btn(content, action=None, c=''):
    child = label(content, x=.5) if isinstance(content, str) else content
    widget = G.Button(child=child)
    if action is None:
        widget.set_sensitive(False)
        widget.set_tooltip_text('Unavailable in the offline preview')
    else:
        widget.connect('clicked', lambda _: action())
    return style(widget, c)


def scroll(widget, h=False):
    pane = G.ScrolledWindow(child=widget, hexpand=True, vexpand=not h,
                            overlay_scrolling=False)
    style(pane, 'thin-scroll')
    pane.set_policy(G.PolicyType.AUTOMATIC if h else G.PolicyType.NEVER,
                    G.PolicyType.NEVER if h else G.PolicyType.AUTOMATIC)
    return pane


def page(*items):
    pane = scroll(box(*items, v=True, gap=22, c='page'))
    pane.set_margin_top(28)
    pane.set_margin_bottom(26)
    return pane
