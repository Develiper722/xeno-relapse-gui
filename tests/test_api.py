"""Check the Relapse local socket protocol against a fake executor."""
import os
from pathlib import Path
import socket
import tempfile
import threading
import time
import unittest
from unittest import mock

import relapse_api as api
import avatars


def wait(predicate, timeout=4):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(.01)
    return predicate()


class FakeExecutor:
    """Minimal executor socket that records requests and sends scripted events."""

    def __init__(self, path, profile='demo', pid=4321, session=7, ready=True):
        self.path = Path(path)
        self.profile = profile
        self.pid = pid
        self.session = session
        self.ready = ready
        self.requests = []
        self.channels = []
        self.connection = None
        self.place_connection = None
        self.connected = threading.Event()
        self.place_connected = threading.Event()
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._streams = []
        self._listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._listener.bind(str(self.path))
        self._listener.listen(4)
        self._listener.settimeout(.1)
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self):
        while not self._stop.is_set():
            try:
                conn, _ = self._listener.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            with self._lock:
                self._streams.append(conn)
            threading.Thread(target=self._serve_connection, args=(conn,),
                             daemon=True).start()

    def _serve_connection(self, conn):
        try:
            opening = api.receive(conn, api.MAX_OPENING_BYTES)
            channel = opening.get('channel') if isinstance(opening, dict) else None
            assert opening.get('version') == 1 and channel in ('@main', api.PLACE_CHANNEL), opening
            with self._lock:
                self.channels.append(channel)
            conn.sendall(api.encode({'ok': True, 'version': 1,
                                     'max_message_bytes': 1024 * 1024}))
            if channel == '@main':
                with self._lock:
                    self.connection = conn
                conn.sendall(api.encode({'type': 'hello', 'ready': self.ready,
                                         'session': self.session, 'pid': self.pid,
                                         'profile': self.profile}))
                self.connected.set()
            else:
                with self._lock:
                    self.place_connection = conn
                self.place_connected.set()
            conn.settimeout(.1)
            while not self._stop.is_set():
                try:
                    message = api.receive(conn, 1024 * 1024)
                except socket.timeout:
                    continue
                except (OSError, ValueError):
                    break
                if channel == '@main':
                    with self._lock:
                        self.requests.append(message)
        finally:
            try:
                conn.close()
            except OSError:
                pass
            with self._lock:
                if self.connection is conn:
                    self.connection = None
                if self.place_connection is conn:
                    self.place_connection = None
                if conn in self._streams:
                    self._streams.remove(conn)

    def send(self, message):
        with self._lock:
            connection = self.connection
        if connection is not None:
            connection.sendall(api.encode(message))

    def send_place(self, message):
        deadline = time.monotonic() + 4
        while self.place_connection is None and time.monotonic() < deadline:
            time.sleep(.01)
        with self._lock:
            connection = self.place_connection
        if connection is not None:
            connection.sendall(api.encode(message))

    def close(self):
        self._stop.set()
        with self._lock:
            streams = list(self._streams)
        for stream in streams:
            try:
                stream.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                stream.close()
            except OSError:
                pass
        try:
            self._listener.close()
        except OSError:
            pass
        self.thread.join(2)
        try:
            self.path.unlink()
        except OSError:
            pass


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(tempfile.mkdtemp(prefix='xeno-api-'))
        self.addCleanup(self._cleanup)
        self.manager = None
        self.executors = []

    def _cleanup(self):
        if self.manager is not None:
            self.manager.close()
        for executor in self.executors:
            executor.close()
        for item in self.directory.iterdir():
            item.unlink()
        self.directory.rmdir()

    def executor(self, name='relapse-demo.sock', **kwargs):
        fake = FakeExecutor(self.directory / name, **kwargs)
        self.executors.append(fake)
        return fake

    def test_frame_encoding_and_limits(self):
        frame = api.encode({'type': 'hello', 'ready': True})
        self.assertEqual(int.from_bytes(frame[:4], 'big'), len(frame) - 4)
        left, right = socket.socketpair()
        self.addCleanup(left.close)
        self.addCleanup(right.close)
        left.sendall(frame)
        self.assertEqual(api.receive(right), {'type': 'hello', 'ready': True})
        left.sendall(b'\0\0\0\0')
        with self.assertRaises(api.ProtocolError):
            api.receive(right)
        left.sendall((api.MAX_MESSAGE_BYTES + 1).to_bytes(4, 'big'))
        with self.assertRaises(api.ProtocolError):
            api.receive(right)

    def test_execute_and_events(self):
        fake = self.executor()
        events = []
        condition = threading.Condition()

        def on_event(event):
            with condition:
                events.append(event)
                condition.notify_all()

        self.manager = api.Manager(on_event=on_event, directory=str(self.directory),
                                   interval=.05)
        self.manager.start()
        self.assertTrue(wait(lambda: any(
            client['state'] == 'ready' for client in self.manager.snapshot())))
        snapshot = self.manager.snapshot()[0]
        self.assertEqual((snapshot['profile'], snapshot['pid'], snapshot['session']),
                         ('demo', 4321, 7))
        self.assertEqual(snapshot['state'], 'ready')
        # A regular file with a matching name is never treated as a socket.
        (self.directory / 'relapse-fake.sock').write_text('not a socket')
        self.assertEqual(len(self.manager.snapshot()), 1)

        # The client injects the place helper once and opens its own channel.
        self.assertTrue(wait(lambda: fake.requests))
        helper = fake.requests[0]
        self.assertEqual((helper['name'], helper['script_id'], helper['session']),
                         ('xeno-place.luau', 1, 7))
        self.assertIn('RelapseChannel.new("' + api.PLACE_CHANNEL + '")',
                      helper['source'])
        self.assertIn('player.UserId', helper['source'])
        self.assertTrue(wait(lambda: fake.place_connected.is_set()))
        self.assertIn(api.PLACE_CHANNEL, fake.channels)
        fake.send_place({'type': 'place', 'user': 'Player1', 'display': 'One',
                         'userId': '777', 'placeId': '1234', 'jobId': 'job-abc',
                         'name': 'The Local Maze'})
        self.assertTrue(wait(lambda: (
            self.manager.snapshot()[0]['username'] == 'Player1'
            and self.manager.snapshot()[0]['game'] == 'The Local Maze')))
        snapshot = self.manager.snapshot()[0]
        self.assertEqual((snapshot['display'], snapshot['user_id'],
                          snapshot['place'], snapshot['job']),
                         ('One', '777', '1234', 'job-abc'))

        self.assertEqual(self.manager.execute('demo.luau', 'print("hi")'),
                         [('demo', 'queued')])
        self.assertTrue(wait(lambda: len(fake.requests) == 2))
        request = fake.requests[1]
        self.assertEqual(request, {
            'op': 'execute', 'script_id': 2, 'session': 7,
            'name': 'demo.luau', 'source': 'print("hi")',
        })
        self.assertEqual(self.manager.execute('demo.luau', 'return 1'),
                         [('demo', 'queued')])
        self.assertTrue(wait(lambda: len(fake.requests) == 3))
        self.assertEqual(fake.requests[2]['script_id'], 3)
        self.assertEqual(self.manager.execute('demo.luau', 'return 2', []), [])
        self.assertEqual(self.manager.execute('demo.luau', 'return 2',
                                              ['/tmp/not-this-client.sock']), [])

        fake.send({'type': 'exec_result', 'script_id': 2, 'phase': 'submitted'})
        fake.send({'type': 'log', 'level': 'info', 'text': 'hello from executor'})
        fake.send({'type': 'exec_result', 'script_id': 3, 'phase': 'error',
                   'detail': 'syntax error'})
        fake.send({'type': 'status', 'ready': False, 'session': 0})
        self.assertTrue(wait(lambda: any(event.get('text') == 'hello from executor'
                                         for event in events)))
        self.assertTrue(wait(lambda: any(event.get('detail') == 'syntax error'
                                         for event in events)))
        self.assertTrue(wait(lambda: self.manager.snapshot()[0]['state'] == 'waiting'))
        self.assertEqual(self.manager.execute('demo.luau', 'return 2'),
                         [('demo', 'not-ready')])
        self.assertEqual(len(fake.requests), 3)

    def test_invalid_channel_reply_is_reported(self):
        path = self.directory / 'relapse-bad.sock'
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        listener.bind(str(path))
        listener.listen(1)
        self.addCleanup(listener.close)

        def reject():
            conn, _ = listener.accept()
            with conn:
                api.receive(conn, api.MAX_OPENING_BYTES)
                conn.sendall(api.encode({'ok': False, 'error': 'channel rejected'}))

        server = threading.Thread(target=reject, daemon=True)
        server.start()
        events = []
        self.manager = api.Manager(on_event=events.append, directory=str(self.directory),
                                   interval=.05)
        self.manager.start()
        self.assertTrue(wait(lambda: any(event.get('kind') == 'error' and
                                         event.get('detail') == 'channel rejected'
                                         for event in events)))
        self.assertFalse(self.manager.snapshot()[0]['ready'])


class AvatarTests(unittest.TestCase):
    def test_ids_and_local_cache(self):
        self.assertTrue(avatars.valid_id('1'))
        self.assertFalse(avatars.valid_id('0'))
        self.assertFalse(avatars.valid_id('12x'))
        self.assertFalse(avatars.valid_id(12))
        with tempfile.TemporaryDirectory(prefix='xeno-avatar-') as tmp:
            with mock.patch.dict(os.environ, {'XDG_CACHE_HOME': tmp}):
                path = avatars.cache_path('12345')
                self.assertEqual(path, Path(tmp) / 'xeno-gtk' / 'avatars' / '12345.png')
                path.parent.mkdir(parents=True)
                path.write_bytes(avatars.PNG + b'cached')
                self.assertEqual(avatars.cached('12345'), path)
                self.assertEqual(avatars.fetch('12345'), path)
                path.write_bytes(b'not a png')
                self.assertIsNone(avatars.cached('12345'))
                with self.assertRaises(ValueError):
                    avatars.cache_path('../../escape')
                with self.assertRaises(ValueError):
                    avatars.cache_path('0')


if __name__ == '__main__':
    unittest.main()