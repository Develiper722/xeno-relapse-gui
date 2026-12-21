"""Version text and update notes from the Windows reference image."""
from gi.repository import Gtk as G
from ui import box, btn, img, label, page, scroll

CHANGES = (
    'Fixed an issue with RBXScriptSignal.Wait which impacted some scripts (v1.3.25b+)',
    'Added more checks for vulns (v1.3.25b+)',
    'More accurate game client manager (v1.3.25+)',
    'Major vulnerability patch and security update (v1.3.25+)',
    'Better performance improvement (v1.3.25+)',
    'Better function handling (v1.3.25+)',
    'improved many executor functions (v1.3.25+)',
    'Fixed request issues (v1.3.25+)',
    'Fixed game:HttpPost bug (v1.3.25+)',
)


def dashboard():
    links = box(c='card dash-links')
    links.set_homogeneous(True)
    for i, (title, action) in enumerate((
        ('Visit Our Website', 'Open Website'),
        ('Version: v1.3.25b', 'Download Latest'),
        ('Join Our Community', 'Join Discord'),
    )):
        content = box(img('link'), label(action), gap=7)
        content.set_halign(G.Align.CENTER)
        button = btn(content)
        button.set_halign(G.Align.CENTER)
        button.set_size_request(165, 36)
        tile = box(img(f'dash{i}'), label(title, 'heading', .5), button, v=True, gap=15)
        tile.set_valign(G.Align.CENTER)
        links.append(tile)

    def card(icon, title, detail, extra):
        return box(img(icon), label(title, 'heading', .5), label(detail, 'muted', .5),
                   extra, v=True, c='card dash-section', gap=7)

    rows = box(*(label(line, 'update') for line in CHANGES), v=True)
    changes = scroll(rows)
    changes.set_vexpand(False)
    changes.set_size_request(-1, 274)
    changes.set_margin_top(5)
    credits = box(label('Xeno  ·  Interface reference', 'bold', .5),
                  label('GTK 4  ·  PyGObject  ·  Cairo', 'muted', .5),
                  label('Local editor settings and tabs', 'muted', .5), v=True, gap=8)
    credits.set_margin_top(30)
    return page(links, card('updates', 'Latest Updates',
                            'Stay updated with the latest features and improvements', changes),
                card('credits', 'Credits', 'Thanks to our contributors', credits))
