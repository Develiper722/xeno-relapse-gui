"""Roblox avatar headshots cached under the Xeno XDG cache directory."""
import json
import os
from pathlib import Path
import urllib.request
from urllib.parse import urlsplit

MAX_RESPONSE = 256 * 1024
MAX_IMAGE = 2 * 1024 * 1024
THUMBNAILS = ('https://thumbnails.roblox.com/v1/users/avatar-headshot'
              '?userIds={}&size=48x48&format=Png&isCircular=true')
USERS = 'https://users.roblox.com/v1/users/{}'
PNG = b'\x89PNG\r\n\x1a\n'


def valid_id(value):
    """Return true for a plausible numeric Roblox user id."""
    return (isinstance(value, str) and value.isdigit() and 0 < len(value) <= 20
            and int(value) > 0)


def cache_directory():
    base = Path(os.environ.get('XDG_CACHE_HOME', str(Path.home() / '.cache')))
    return base / 'xeno-gtk' / 'avatars'


def cache_path(user_id):
    if not valid_id(user_id):
        raise ValueError('Invalid Roblox user id.')
    return cache_directory() / (user_id + '.png')


def cached(user_id):
    """Return an existing valid headshot file, or ``None``."""
    try:
        path = cache_path(user_id)
        info = path.stat()
        if info.st_size > MAX_IMAGE:
            return None
        with path.open('rb') as stream:
            return path if stream.read(len(PNG)) == PNG else None
    except (OSError, ValueError):
        return None


def _download(url, limit):
    request = urllib.request.Request(url, headers={
        'User-Agent': 'Xeno/1.0 (local GTK script editor)',
        'Accept': '*/*',
    })
    with urllib.request.urlopen(request, timeout=6) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise OSError('Roblox avatar response is too large.')
    return data


def _image_url(user_id):
    body = json.loads(_download(THUMBNAILS.format(user_id), MAX_RESPONSE)
                      .decode('utf-8'))
    if not isinstance(body, dict) or not isinstance(body.get('data'), list):
        raise ValueError('Roblox returned no avatar data.')
    for item in body['data']:
        if (not isinstance(item, dict) or item.get('targetId') != int(user_id)
                or item.get('state') != 'Completed'):
            continue
        url = item.get('imageUrl')
        if not isinstance(url, str):
            raise ValueError('Roblox returned no avatar image.')
        parsed = urlsplit(url)
        host = (parsed.hostname or '').lower()
        if (parsed.scheme != 'https' or parsed.query
                or not (host == 'rbxcdn.com' or host.endswith('.rbxcdn.com')
                        or host.endswith('.roblox.com'))):
            raise ValueError('Roblox returned an invalid avatar URL.')
        return url
    raise ValueError('Roblox avatar is not ready.')


def user(user_id):
    """Look up a Roblox account by numeric user id."""
    if not valid_id(user_id):
        raise ValueError('Invalid Roblox user id.')
    body = json.loads(_download(USERS.format(user_id), MAX_RESPONSE).decode('utf-8'))
    if not isinstance(body, dict) or body.get('id') != int(user_id):
        raise ValueError('Roblox user lookup failed.')
    name, display = body.get('name'), body.get('displayName')
    if not isinstance(name, str) or not name:
        raise ValueError('Roblox returned no username.')
    return {
        'name': name[:20],
        'display': display[:100] if isinstance(display, str) else name[:20],
    }


def fetch(user_id):
    """Download and cache a Roblox headshot, returning its local path."""
    existing = cached(user_id)
    if existing is not None:
        return existing
    data = _download(_image_url(user_id), MAX_IMAGE)
    if not data.startswith(PNG):
        raise ValueError('Roblox returned an unsupported avatar format.')
    directory = cache_directory()
    directory.mkdir(parents=True, mode=0o700, exist_ok=True)
    os.chmod(directory, 0o700)
    target = cache_path(user_id)
    temporary = target.with_name(f'.{target.name}.tmp-{os.getpid()}')
    try:
        with temporary.open('wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, target)
        os.chmod(target, 0o600)
    except OSError:
        try:
            temporary.unlink()
        except OSError:
            pass
        raise
    return target
