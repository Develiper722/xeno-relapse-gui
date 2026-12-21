"""Local Relapse executor API client.

The executor listens on ``/tmp/relapse-sock`` style Unix sockets. Every frame
is a four-byte big-endian length followed by one UTF-8 JSON object. This module
implements the channel handshake, executor events, and the execute request used
by the relapse-tui and RelapseGtk example clients.

No game, process, or network access is involved: only local sockets owned by
the current user are discovered.
"""
import json
import os
from pathlib import Path
import socket
import stat
import threading
import time

PROTOCOL_VERSION = 1
MAX_OPENING_BYTES = 4096
MAX_MESSAGE_BYTES = 8 * 1024 * 1024
MAX_NAME_LENGTH = 255
MAX_SCRIPT_ID = 2**63 - 1
DEFAULT_DIRECTORY = '/tmp'
DEFAULT_CHANNEL = '@main'
PLACE_CHANNEL = 'xeno.place.v2'
RECONNECT_SECONDS = 1.0

# Runs once per executor session. The helper opens a named executor channel and
# reports the local player and place, following the example place helper.
PLACE_HELPER = '''
local key = "__xeno_place_v2"
local env = getgenv()
if env[key] then return end
local peers = {}
local current, name
local function report(target)
    local data = {type = "place"}
    local player = game:GetService("Players").LocalPlayer
    if player then
        data.user = player.Name
        data.display = player.DisplayName
        data.userId = string.format("%.0f", player.UserId)
    end
    local place, job = game.PlaceId, game.JobId
    if place > 0 then
        data.placeId = string.format("%.0f", place)
        if job ~= "" then data.jobId = job end
        if current == place then data.name = name end
    end
    for peer in peers do
        if target == nil or peer == target then
            if not peer.Connected or not pcall(peer.Send, peer, data) then
                peers[peer] = nil
            end
        end
    end
    if place <= 0 or current == place then return end
    current, name = place, nil
    task.defer(function()
        local ok, info = pcall(function()
            return game:GetService("MarketplaceService"):GetProductInfoAsync(
                place, Enum.InfoType.Asset)
        end)
        if ok and current == place and type(info) == "table"
            and type(info.Name) == "string" and info.Name ~= "" then
            name = string.sub(info.Name, 1, 255)
            report()
        end
    end)
end
local channel = RelapseChannel.new("xeno.place.v2")
channel.Connected:Connect(function(connection)
    peers[connection] = true
    connection.Disconnected:Connect(function() peers[connection] = nil end)
    report(connection)
end)
game:GetPropertyChangedSignal("PlaceId"):Connect(function() task.defer(report) end)
game:GetPropertyChangedSignal("JobId"):Connect(function() task.defer(report) end)
env[key] = true
'''


class ProtocolError(Exception):
    """The peer sent a frame that does not match the executor protocol."""


class ConnectionClosed(ConnectionError):
    """The peer closed the socket before a complete frame arrived."""


def encode(message):
    """Return one framed JSON message."""
    data = json.dumps(message, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    if len(data) > MAX_MESSAGE_BYTES:
        raise ValueError('Message exceeds the executor limit.')
    return len(data).to_bytes(4, 'big') + data


def _read_exact(stream, size):
    data = bytearray()
    while len(data) < size:
        chunk = stream.recv(size - len(data))
        if not chunk:
            raise ConnectionClosed('The executor closed the connection.')
        data.extend(chunk)
    return bytes(data)


def receive(stream, limit=MAX_MESSAGE_BYTES):
    """Read one framed JSON object, rejecting oversized or invalid frames."""
    size = int.from_bytes(_read_exact(stream, 4), 'big')
    if size == 0 or size > limit:
        raise ProtocolError('Frame exceeds the message limit.')
    body = _read_exact(stream, size)
    try:
        message = json.loads(body.decode('utf-8'))
    except (UnicodeError, ValueError) as exc:
        raise ProtocolError('The executor sent invalid JSON.') from exc
    if not isinstance(message, dict):
        raise ProtocolError('The executor sent a non-object message.')
    return message


def socket_paths(directory=DEFAULT_DIRECTORY):
    """Return live-looking executor sockets owned by the current user."""
    uid = os.getuid()
    found = []
    try:
        entries = os.listdir(directory)
    except OSError:
        return found
    for name in entries:
        if name != 'relapse.sock' and not (
                name.startswith('relapse-') and name.endswith('.sock')):
            continue
        path = Path(directory) / name
        try:
            info = os.lstat(path)
        except OSError:
            continue
        if stat.S_ISSOCK(info.st_mode) and info.st_uid == uid:
            found.append(path)
    found.sort(key=lambda item: item.name)
    return found


def profile_name(path, fallback=''):
    """Derive the profile label from ``relapse-<profile>.sock``."""
    name = Path(path).name
    if name.startswith('relapse-') and name.endswith('.sock'):
        return name[8:-5] or 'default'
    return fallback or 'default'


def _string(message, name):
    value = message.get(name)
    return value if isinstance(value, str) else None


def _session(message):
    ready = message.get('ready')
    session = message.get('session')
    if not isinstance(ready, bool) or isinstance(session, bool) or not isinstance(session, int):
        raise ProtocolError('Invalid executor status message.')
    if session < 0 or (ready and session == 0):
        raise ProtocolError('Invalid executor session.')
    return ready, session


def _channel_reply(message):
    if not isinstance(message.get('ok'), bool):
        raise ProtocolError('Missing channel response status.')
    if not message['ok']:
        detail = _string(message, 'error') or 'Channel rejected.'
        raise ProtocolError(detail)
    version = message.get('version')
    limit = message.get('max_message_bytes')
    if (isinstance(version, bool) or version != PROTOCOL_VERSION
            or isinstance(limit, bool) or not isinstance(limit, int)
            or limit <= 0 or limit > 0xFFFFFFFF):
        raise ProtocolError('Invalid channel version or message limit.')
    return min(limit, MAX_MESSAGE_BYTES)


class Client:
    """One executor socket with an automatic reconnect loop."""

    def __init__(self, path, notify):
        self.path = Path(path)
        self.profile = profile_name(path)
        self._notify = notify
        self._stop = threading.Event()
        self._lock = threading.RLock()
        self._stream = None
        self._script_id = 1
        self._last_error = ''
        self._limit = MAX_MESSAGE_BYTES
        self._place_stop = None
        self._place_stream = None
        self._place_thread = None
        self._place_session = 0
        self.state = 'connecting'
        self.ready = False
        self.session = 0
        self.pid = 0
        self.username = ''
        self.display = ''
        self.user_id = ''
        self.game = ''
        self.place_id = ''
        self.job_id = ''
        self.error = ''
        self.thread = threading.Thread(target=self._run, daemon=True,
                                       name='relapse-' + self.profile)

    def start(self):
        self.thread.start()

    def snapshot(self):
        with self._lock:
            return {
                'path': str(self.path), 'profile': self.profile,
                'state': self.state, 'ready': self.ready,
                'session': self.session, 'pid': self.pid,
                'username': self.username, 'display': self.display,
                'user_id': self.user_id, 'game': self.game,
                'place': self.place_id, 'job': self.job_id,
                'error': self.error,
            }

    def _publish(self, kind, **fields):
        event = {'kind': kind, 'path': str(self.path), 'profile': self.profile,
                 'time': time.time()}
        event.update(fields)
        self._notify(event)

    def _set_state(self, state, error=''):
        with self._lock:
            changed = (self.state, self.error) != (state, error)
            self.state, self.error = state, error
        if changed:
            self._publish('state')

    def _apply_status(self, message):
        ready, session = _session(message)
        with self._lock:
            self.ready, self.session = ready, session
        self._set_state('ready' if ready else 'waiting')

    def _hello(self, message):
        if message.get('type') == 'hello':
            pid = message.get('pid')
            if not isinstance(pid, int) or isinstance(pid, bool) or pid < 0:
                raise ProtocolError('Invalid executor hello message.')
            fallback = _string(message, 'profile')
            if fallback:
                fallback = fallback.strip()
                with self._lock:
                    if self.profile == 'default' and fallback:
                        self.profile = fallback[:64]
            with self._lock:
                self.pid = pid
        self._apply_status(message)

    def _handle(self, message):
        kind = message.get('type')
        if kind in ('hello', 'status'):
            self._apply_status(message)
            self._sync_place()
        elif kind == 'exec_result':
            script_id = message.get('script_id')
            phase = _string(message, 'phase')
            detail = _string(message, 'detail') or ''
            if (isinstance(script_id, bool) or not isinstance(script_id, int)
                    or phase not in ('submitted', 'error')):
                raise ProtocolError('Invalid executor result message.')
            self._publish('result', submitted=phase == 'submitted',
                          detail=detail[:4096])
        elif kind == 'log':
            level = _string(message, 'level')
            text = _string(message, 'text')
            if not level or text is None:
                raise ProtocolError('Invalid executor log message.')
            self._publish('log', level=level[:32], text=text[:16384])
        elif kind == 'error':
            detail = _string(message, 'detail') or 'Request failed'
            self._publish('error', detail=detail[:4096])
        # Unknown message kinds are ignored, like the example clients do.

    def _channel(self, name):
        """Connect and open one executor channel, returning its stream and limit."""
        stream = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        stream.settimeout(4)
        try:
            stream.connect(str(self.path))
            stream.settimeout(2)
            stream.sendall(encode({'version': PROTOCOL_VERSION, 'channel': name}))
            limit = _channel_reply(receive(stream, MAX_OPENING_BYTES))
            stream.settimeout(4)
            return stream, limit
        except Exception:
            stream.close()
            raise

    def _connect(self):
        stream, limit = self._channel(DEFAULT_CHANNEL)
        try:
            hello = receive(stream, limit)
            if hello.get('type') != 'hello':
                raise ProtocolError('The executor did not send a hello message.')
            self._hello(hello)
            stream.settimeout(None)
            with self._lock:
                self._stream = stream
                self._limit = limit
            self._set_state('ready' if self.ready else 'waiting')
            return stream, limit
        except Exception:
            stream.close()
            raise

    def _stop_place(self):
        with self._lock:
            stop, self._place_stop = self._place_stop, None
            stream, self._place_stream = self._place_stream, None
            thread, self._place_thread = self._place_thread, None
            self._place_session = 0
        if stop is not None:
            stop.set()
        if stream is not None:
            try:
                stream.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                stream.close()
            except OSError:
                pass
        if (thread is not None and thread.is_alive()
                and thread is not threading.current_thread()):
            thread.join(2)

    def _apply_place(self, message):
        changed = False
        with self._lock:
            for key, limit in (('user', 100), ('display', 100), ('name', 255),
                               ('placeId', 32), ('jobId', 128), ('userId', 20)):
                value = _string(message, key)
                if value is None:
                    continue
                value = value.strip()[:limit]
                attr = {'user': 'username', 'display': 'display', 'name': 'game',
                        'placeId': 'place_id', 'jobId': 'job_id',
                        'userId': 'user_id'}[key]
                if getattr(self, attr) != value:
                    setattr(self, attr, value)
                    changed = True
        if changed:
            self._publish('state')

    def _place_loop(self, session, stop):
        while not stop.is_set() and not self._stop.is_set():
            stream = None
            try:
                stream, limit = self._channel(PLACE_CHANNEL)
                with self._lock:
                    if stop.is_set() or self._stop.is_set():
                        stream.close()
                        return
                    self._place_stream = stream
                stream.settimeout(None)
                while not stop.is_set() and not self._stop.is_set():
                    message = receive(stream, limit)
                    if message.get('type') == 'place':
                        self._apply_place(message)
            except (OSError, ProtocolError, ConnectionClosed):
                pass
            finally:
                with self._lock:
                    if self._place_stream is stream:
                        self._place_stream = None
                if stream is not None:
                    try:
                        stream.close()
                    except OSError:
                        pass
            if not stop.is_set():
                stop.wait(RECONNECT_SECONDS)

    def _sync_place(self):
        """Inject the place helper and watch its channel once per session."""
        with self._lock:
            session = self.session
            ready = self.ready and self.state == 'ready'
            if self._place_session == session and self._place_thread is not None:
                return
        if not ready or session <= 0:
            if self._place_session:
                self._stop_place()
            return
        self._stop_place()
        with self._lock:
            self._place_session = session
            stop = threading.Event()
            self._place_stop = stop
            thread = threading.Thread(target=self._place_loop, args=(session, stop),
                                      daemon=True,
                                      name='relapse-place-' + self.profile)
            self._place_thread = thread
        self.execute('xeno-place.luau', PLACE_HELPER)
        thread.start()

    def _run(self):
        while not self._stop.is_set():
            stream = None
            failed = False
            try:
                if self.state != 'failed':
                    self._set_state('connecting')
                stream, limit = self._connect()
                self._last_error = ''
                self._sync_place()
                while not self._stop.is_set():
                    self._handle(receive(stream, limit))
            except (OSError, ProtocolError, ConnectionClosed) as exc:
                detail = str(exc) or exc.__class__.__name__
                if self._stop.is_set():
                    break
                failed = True
                with self._lock:
                    self.ready = False
                    self.session = 0
                self._set_state('failed', detail)
                if detail != self._last_error:
                    self._last_error = detail
                    self._publish('error', detail=detail[:4096])
            finally:
                self._stop_place()
                with self._lock:
                    self._stream = None
                    self.ready = False
                    if not failed:
                        self.session = 0
                if stream is not None:
                    try:
                        stream.close()
                    except OSError:
                        pass
                if not failed:
                    self._set_state('disconnected')
            self._stop.wait(RECONNECT_SECONDS)

    def execute(self, name, source):
        """Send one execute request. Return ``queued`` or a failure code."""
        if not isinstance(source, str):
            raise TypeError('Script source must be text.')
        name = (name or 'editor.luau').strip() or 'editor.luau'
        if len(name) > MAX_NAME_LENGTH:
            name = 'editor.luau'
        with self._lock:
            if self.state != 'ready' or not self.ready or self.session <= 0:
                return 'not-ready'
            stream = self._stream
            if stream is None:
                return 'not-ready'
            if self._script_id > MAX_SCRIPT_ID:
                return 'ids-exhausted'
            message = {
                'op': 'execute', 'script_id': self._script_id,
                'session': self.session, 'name': name, 'source': source,
            }
            try:
                frame = encode(message)
            except ValueError:
                return 'too-large'
            if len(frame) - 4 > self._limit:
                return 'too-large'
            try:
                stream.sendall(frame)
            except OSError:
                self.ready = False
                return 'not-ready'
            self._script_id += 1
            return 'queued'

    def close(self):
        self._stop.set()
        self._stop_place()
        with self._lock:
            stream = self._stream
        if stream is not None:
            try:
                stream.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                stream.close()
            except OSError:
                pass
        if self.thread.is_alive() and self.thread is not threading.current_thread():
            self.thread.join(2)


class Manager:
    """Discover local executor sockets and expose their events to the UI."""

    def __init__(self, on_event=None, dispatch=None, directory=DEFAULT_DIRECTORY,
                 interval=1.0):
        self._on_event = on_event or (lambda event: None)
        self._dispatch = dispatch or (lambda callback: callback())
        self.directory = directory
        self.interval = max(.1, interval)
        self._clients = {}
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread = None
        self._wake = threading.Event()

    def start(self):
        if self._thread:
            return
        self._thread = threading.Thread(target=self._run, daemon=True,
                                        name='relapse-discovery')
        self._thread.start()

    def set_handler(self, callback):
        """Replace the event callback. Events keep the configured dispatch."""
        self._on_event = callback or (lambda event: None)

    def _emit(self, event):
        callback = self._on_event
        self._dispatch(lambda: callback(event))

    def _client_event(self, event):
        self._emit(event)

    def _run(self):
        while not self._stop.is_set():
            self._scan()
            self._wake.wait(self.interval)
            self._wake.clear()

    def _scan(self):
        paths = set(socket_paths(self.directory))
        with self._lock:
            for path in list(self._clients):
                if path not in paths:
                    client = self._clients.pop(path)
                    client.close()
                    self._emit({'kind': 'removed', 'path': str(path),
                                'profile': client.profile, 'time': time.time()})
            for path in paths:
                if path not in self._clients:
                    client = Client(path, self._client_event)
                    self._clients[path] = client
                    client.start()
                    self._emit({'kind': 'added', 'path': str(path),
                                'profile': client.profile, 'time': time.time()})

    def refresh(self):
        self._wake.set()

    def snapshot(self):
        with self._lock:
            clients = list(self._clients.values())
        return [client.snapshot() for client in sorted(clients,
                                                       key=lambda item: item.profile.casefold())]

    def execute(self, name, source, paths=None):
        """Send a script to ready clients.

        ``paths`` limits the broadcast to the selected sockets; ``None`` sends
        to every discovered client. Returns ``(profile, status)`` pairs, where
        status is ``queued`` or one of the failure codes from
        :meth:`Client.execute`.
        """
        wanted = None if paths is None else {str(path) for path in paths}
        with self._lock:
            clients = [client for client in self._clients.values()
                       if wanted is None or str(client.path) in wanted]
        return [(client.profile, client.execute(name, source))
                for client in sorted(clients, key=lambda item: item.profile.casefold())]

    def close(self):
        self._stop.set()
        self._wake.set()
        with self._lock:
            clients = list(self._clients.values())
            self._clients.clear()
        for client in clients:
            client.close()
        if self._thread is not None:
            self._thread.join(3)
