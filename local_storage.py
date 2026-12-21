"""Small, local-only preference and tab storage for the Xeno preview.

The preview stores plain editor preferences under the Xeno XDG directories. It
does not read or write settings belonging to another application.
"""

import configparser
import json
import os
from pathlib import Path
from urllib.parse import unquote, urlsplit


DEFAULT_EDITOR = {
    'font_size': 13,
    'word_wrap': False,
    'indent_width': 4,
    'directory': None,
    'restore_tabs': False,
    'hide_map': False,
    'hide_numbers': False,
}


def _xdg(name, fallback):
    return Path(os.environ.get(name, str(Path.home() / fallback)))


def _settings_path():
    return _xdg('XDG_CONFIG_HOME', '.config') / 'xeno-gtk' / 'settings.ini'


def _session_path():
    return _xdg('XDG_STATE_HOME', '.local/state') / 'xeno-gtk' / 'session.json'


def _default_directory():
    return _xdg('XDG_DATA_HOME', '.local/share') / 'xeno-gtk' / 'workspace'


def _read_parser(path):
    parser = configparser.ConfigParser(interpolation=None)
    try:
        with path.open('r', encoding='utf-8') as stream:
            parser.read_file(stream)
    except FileNotFoundError:
        return parser
    except (OSError, UnicodeError, configparser.Error) as exc:
        raise OSError(f'Could not read local settings from {path}: {exc}') from exc
    return parser


def _section(parser, name):
    if not parser.has_section(name):
        parser.add_section(name)
    return parser[name]


def _bool(section, name, default):
    try:
        raw = section.get(name, None)
        if raw is None:
            return default
        return configparser.ConfigParser.BOOLEAN_STATES[raw.strip().lower()]
    except (ValueError, TypeError):
        return default


def _integer(section, name, default, low, high):
    try:
        raw = section.get(name, None)
        if raw is None:
            return default
        value = int(raw.strip(), 10)
    except (ValueError, TypeError):
        return default
    return value if low <= value <= high else default


def _choice(section, name, default, choices):
    try:
        raw = section.get(name, None)
        if raw is None:
            return default
        value = int(raw.strip(), 10)
    except (ValueError, TypeError):
        return default
    return value if value in choices else default


def load_settings():
    parser = _read_parser(_settings_path())
    editor = parser['Editor'] if parser.has_section('Editor') else {}
    workspace = parser['Workspace'] if parser.has_section('Workspace') else {}
    session = parser['Session'] if parser.has_section('Session') else {}
    view = parser['View'] if parser.has_section('View') else {}
    directory = workspace.get('directory', str(_default_directory()))
    if not directory or not Path(directory).is_absolute():
        directory = str(_default_directory())
    return {
        'font_size': _integer(editor, 'font-size', 13, 8, 32),
        'word_wrap': _bool(editor, 'word-wrap', False),
        'indent_width': _choice(editor, 'indent-width', 4, (2, 4, 8)),
        'directory': directory,
        'restore_tabs': _bool(session, 'restore-tabs', False),
        'hide_map': _bool(view, 'hide-map', False),
        'hide_numbers': _bool(view, 'hide-numbers', False),
    }


def _atomic_write(path, text):
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    os.chmod(path.parent, 0o700)
    temporary = path.with_name(f'.{path.name}.tmp-{os.getpid()}')
    try:
        with temporary.open('w', encoding='utf-8') as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
        os.chmod(path, 0o600)
    except (OSError, UnicodeError) as exc:
        try:
            temporary.unlink()
        except OSError:
            pass
        raise OSError(f'Could not save local data to {path}: {exc}') from exc


def _write_parser(parser):
    from io import StringIO
    output = StringIO()
    parser.write(output)
    _atomic_write(_settings_path(), output.getvalue())


def _update(**changes):
    path = _settings_path()
    parser = _read_parser(path)
    for section_name, values in changes.items():
        section = _section(parser, section_name)
        section.update(values)
    _write_parser(parser)


def save_editor(font_size, word_wrap, indent_width):
    if isinstance(font_size, bool) or not isinstance(font_size, int) or not 8 <= font_size <= 32:
        raise OSError('Font size must be between 8 and 32.')
    if isinstance(indent_width, bool) or indent_width not in (2, 4, 8):
        raise OSError('Tab width must be 2, 4 or 8.')
    if not isinstance(word_wrap, bool):
        raise OSError('Word wrap must be a boolean.')
    _update(Editor={
        'font-size': str(font_size),
        'word-wrap': str(word_wrap).lower(),
        'indent-width': str(indent_width),
    })


def save_directory(directory):
    if not isinstance(directory, str) or not directory or not Path(directory).is_absolute():
        raise OSError('Workspace folder must be an absolute local path.')
    _update(Workspace={'directory': directory})


def save_restore(enabled):
    if not isinstance(enabled, bool):
        raise OSError('Restore tabs must be a boolean.')
    _update(Session={'restore-tabs': str(enabled).lower()})


def save_view(hide_map, hide_numbers):
    if not isinstance(hide_map, bool) or not isinstance(hide_numbers, bool):
        raise OSError('Editor view settings must be booleans.')
    _update(View={
        'hide-map': str(hide_map).lower(),
        'hide-numbers': str(hide_numbers).lower(),
    })


def _validate_uri(uri):
    if not isinstance(uri, str):
        raise TypeError('Tab URI must be text.')
    parsed = urlsplit(uri)
    if parsed.scheme != 'file' or parsed.netloc or parsed.query or parsed.fragment:
        raise ValueError('Tabs must use local file URIs.')
    if not parsed.path or parsed.path.startswith('//') or '%00' in parsed.path.lower():
        raise ValueError('Tab URI is invalid.')
    try:
        path = unquote(parsed.path)
    except (UnicodeError, ValueError) as exc:
        raise ValueError('Tab URI is invalid.') from exc
    if '\x00' in path:
        raise ValueError('Tab URI is invalid.')
    return uri


def _validate_tabs(tabs, active, number):
    if not isinstance(tabs, (list, tuple)) or len(tabs) > 512:
        raise ValueError('Too many saved tabs.')
    if isinstance(active, bool) or not isinstance(active, int):
        raise TypeError('Active tab must be an integer.')
    if isinstance(number, bool) or not isinstance(number, int) or number < 1:
        raise ValueError('Tab number must be positive.')
    if tabs and not 0 <= active < len(tabs):
        raise ValueError('Active tab is out of range.')
    if not tabs and active != 0:
        raise ValueError('Active tab is out of range.')
    clean = []
    seen = set()
    for item in tabs:
        if not isinstance(item, (list, tuple)) or len(item) != 2:
            raise ValueError('Tab records must contain a URI and cursor position.')
        uri, position = item
        _validate_uri(uri)
        if uri in seen:
            raise ValueError('A tab may only appear once.')
        seen.add(uri)
        if isinstance(position, bool) or not isinstance(position, int):
            raise TypeError('Cursor position must be a non-negative integer.')
        if position < 0:
            raise ValueError('Cursor position must be a non-negative integer.')
        clean.append((uri, position))
    return clean


def save_tabs(tabs, active, number):
    clean = _validate_tabs(tabs, active, number)
    records = []
    for uri, position in clean:
        name = Path(unquote(urlsplit(uri).path)).name or 'Untitled'
        records.append({
            'uri': uri,
            'name': name,
            'text': None,
            'modified': False,
            'cursor': position,
        })
    data = {'version': 1, 'tabs': records, 'active': active, 'number': number}
    _atomic_write(_session_path(), json.dumps(data, ensure_ascii=False, indent=2) + '\n')


def load_tabs():
    path = _session_path()
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return [], 0, 1
    except (OSError, UnicodeError, ValueError) as exc:
        raise OSError(f'Could not read local tab session from {path}: {exc}') from exc
    if not isinstance(data, dict) or not isinstance(data.get('tabs'), list):
        raise ValueError('Saved tab session is invalid.')
    records = []
    for item in data['tabs']:
        if not isinstance(item, dict):
            raise ValueError('Saved tab session is invalid.')
        records.append((item.get('uri'), item.get('cursor', 0)))
    clean = _validate_tabs(records, data.get('active', 0), data.get('number', 1))
    return clean, int(data.get('active', 0)), int(data.get('number', 1))
