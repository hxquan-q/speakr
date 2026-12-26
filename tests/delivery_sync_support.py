"""Shared fixtures for the delivery-platform-sync tests.

A real ``ThreadingHTTPServer`` on 127.0.0.1 stands in for the delivery
platform: it records every request (method, path, headers, raw body and the
parsed JSON) and answers either with the default contract success or with a
behaviour configured per test.  No request ever leaves this host.

``ds_world`` creates the users and recordings the service and route tests
need and removes them afterwards (InternalShare included).
"""

import json
import socket
import threading
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from src.app import app
from src.database import db
from src.models import InternalShare, OssAutoImportObject, ProcessingJob, Recording, User

API_KEY = 'test-delivery-api-key-not-real'
BASE_URL = 'https://speakr.example.test'
SECRET_TEXT = 'fake-delivery-key-9f3c'
SYNC_PATH = '/api/v1/recordings/files/sync'
CREATED = datetime(2026, 12, 24, 6, 2, 22, 123456)
MEETING = datetime(2026, 12, 24, 6, 2, 22)
SEGMENT = json.dumps([
    {'speaker': 'SPEAKER_00', 'sentence': 'Hello there.', 'start_time': 0, 'end_time': 1},
    {'speaker': 'SPEAKER_01', 'sentence': 'Hi.', 'start_time': 1, 'end_time': 2},
])


def stub_recording(**overrides):
    """A transient recording-like object for pure build_payload tests."""
    values = dict(
        id=999999, title='测试会议', participants='张三,李四',
        transcription='大家好，这是原文。', summary='这是摘要。',
        transcription_translation=None, meeting_date=MEETING,
        created_at=CREATED, updated_at=datetime(2026, 12, 25, 9, 0, 0), owner=None,
    )
    values.update(overrides)
    return SimpleNamespace(**values)


def saved_body(kinds):
    """The platform success response for the given document kinds."""
    return {'success': True,
            'data': {'documents': [
                {'kind': kind, 'key': f'recordings-docs/2026-12-24/r1-{kind}.md',
                 'status': 'saved', 'error_code': None} for kind in kinds]}}


class FakePlatform:
    """An in-memory delivery platform HTTP server on 127.0.0.1."""

    def __init__(self):
        self.requests = []
        self.lock = threading.Lock()
        self.responder = None
        self.drop = False
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), self._handler())
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever,
                                       kwargs={'poll_interval': 0.02}, daemon=True)
        self.thread.start()

    @property
    def port(self):
        return self.server.server_port

    @property
    def base_url(self):
        return f'http://127.0.0.1:{self.port}'

    def reset(self):
        with self.lock:
            self.requests.clear()
        self.responder = None
        self.drop = False

    def drop_connections(self):
        """Close every connection right after reading the request."""
        self.drop = True

    def reply(self, status=200, body=None, headers=None, delay=0.0):
        """Answer every request the same way; body may be a dict or bytes."""
        if body is None:
            body = saved_body(['transcript', 'summary'])
        self.responder = lambda req: (status, headers or {}, body, delay)

    def reply_with(self, callback, delay=0.0):
        """callback(request) -> (status, headers, body)."""
        def wrapped(req):
            status, headers, body = callback(req)
            return status, headers, body, delay
        self.responder = wrapped

    def _default(self, req):
        kinds = [doc.get('kind') for doc in (req.get('json') or {}).get('documents', [])
                 if isinstance(doc, dict)]
        return 200, {}, saved_body(kinds), 0.0

    def received(self):
        with self.lock:
            return list(self.requests)

    def _handler(self):
        platform = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'

            def log_message(self, *args):
                pass

            def do_POST(self):
                length = int(self.headers.get('Content-Length') or 0)
                raw = self.rfile.read(length) if length else b''
                try:
                    parsed = json.loads(raw.decode('utf-8'))
                except (ValueError, UnicodeDecodeError):
                    parsed = None
                record = {'method': self.command, 'path': self.path,
                          'headers': {k: v for k, v in self.headers.items()},
                          'raw': raw, 'json': parsed}
                with platform.lock:
                    platform.requests.append(record)
                if platform.drop:
                    self.close_connection = True
                    try:
                        self.connection.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                    self.connection.close()
                    return
                responder = platform.responder
                if responder is None:
                    status, headers, body, delay = platform._default(record)
                else:
                    status, headers, body, delay = responder(record)
                if delay:
                    threading.Event().wait(delay)
                if isinstance(body, (dict, list, int, float, bool)):
                    data = json.dumps(body, ensure_ascii=False).encode('utf-8')
                    headers = {'Content-Type': 'application/json; charset=utf-8', **headers}
                elif isinstance(body, str):
                    data = body.encode('utf-8')
                else:
                    data = body or b''
                self.send_response(status)
                for key, value in headers.items():
                    self.send_header(key, value)
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                try:
                    self.wfile.write(data)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                    pass

        return Handler

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def fake_platform():
    platform = FakePlatform()
    try:
        yield platform
    finally:
        platform.close()


def set_platform_env(monkeypatch, platform=None, *, enabled=True,
                     base_url=None, api_key=API_KEY, timeout='30'):
    """Point the DELIVERY_PLATFORM_* variables at the fake platform."""
    if base_url is None and platform is not None:
        base_url = platform.base_url
    monkeypatch.setenv('DELIVERY_PLATFORM_ENABLED', 'true' if enabled else 'false')
    monkeypatch.setenv('DELIVERY_PLATFORM_BASE_URL', base_url or '')
    monkeypatch.setenv('DELIVERY_PLATFORM_API_KEY', api_key)
    monkeypatch.setenv('DELIVERY_PLATFORM_TIMEOUT_SECONDS', str(timeout))
    monkeypatch.delenv('DELIVERY_PLATFORM_API_KEY_FILE', raising=False)
    monkeypatch.setenv('APP_BASE_URL', BASE_URL)


def payload_for(recording_id=1, kinds=('transcript', 'summary'), title='测试会议'):
    """A minimal valid payload for the client tests."""
    documents = [{'kind': kind, 'filename': f'文档_{kind}.md',
                  'content_md': f'# {title}\n\n正文 {kind}\n'} for kind in kinds]
    return {'source': 'speakr', 'recording_id': recording_id,
            'recording_uid': f'r{recording_id}-20261224T060222123456Z',
            'oss_key': None, 'title': title, 'meeting_date': '2026-12-24T06:02:22Z',
            'date_dir': '2026-12-24', 'participants': '张三、李四',
            'documents': documents}


def make_user(prefix, admin=False, **extra):
    suffix = uuid.uuid4().hex[:8]
    user = User(username=f'{prefix[:9]}_{suffix}', email=f'{prefix}_{suffix}@local.test',
                password='x', is_admin=admin, **extra)
    db.session.add(user)
    db.session.commit()
    return user


def make_recording(owner, **extra):
    from src.app import bcrypt  # noqa: F401  (ensures app module loaded)
    values = dict(
        user_id=owner.id,
        title='项目会议',
        participants='张三,李四',
        transcription='大家好，今天讨论项目进度。',
        summary='## 摘要\n\n- 讨论了 ([录音](/recordings/1))\n',
        status='COMPLETED',
        created_at=datetime(2026, 12, 24, 6, 2, 22, 123456),
        meeting_date=datetime(2026, 12, 24, 6, 2, 22),
    )
    values.update(extra)
    recording = Recording(**values)
    db.session.add(recording)
    db.session.commit()
    return recording


class SyncWorld:
    """Users, recordings and ledger rows for one test, cleaned up afterwards."""

    def __init__(self):
        suffix = uuid.uuid4().hex[:8]
        self.admin = make_user(f'adm{suffix}', admin=True, timezone='UTC')
        self.other_admin = make_user(f'oad{suffix}', admin=True, timezone='UTC')
        self.normal = make_user(f'usr{suffix}', admin=False, timezone='UTC')
        self.user_ids = [self.admin.id, self.other_admin.id, self.normal.id]
        self.recording_ids = []
        self.ledger_ids = []

    def recording(self, owner=None, **extra):
        recording = make_recording(owner or self.admin, **extra)
        self.recording_ids.append(recording.id)
        return recording

    def ledger(self, recording, key, *, status='imported', etag='etag1'):
        row = OssAutoImportObject(bucket='test-bucket', key=key, etag=etag,
                                  status=status, recording_id=recording.id)
        db.session.add(row)
        db.session.commit()
        self.ledger_ids.append(row.id)
        return row

    def share(self, recording, user):
        db.session.add(InternalShare(recording_id=recording.id, owner_id=recording.user_id,
                                     shared_with_user_id=user.id))
        db.session.commit()

    def cleanup(self):
        db.session.rollback()
        ids = list(self.recording_ids)
        if ids:
            InternalShare.query.filter(InternalShare.recording_id.in_(ids)).delete(
                synchronize_session=False)
            ProcessingJob.query.filter(ProcessingJob.recording_id.in_(ids)).delete(
                synchronize_session=False)
            from src.models import RecordingExternalRef
            RecordingExternalRef.query.filter(RecordingExternalRef.recording_id.in_(ids)).delete(
                synchronize_session=False)
            OssAutoImportObject.query.filter(
                OssAutoImportObject.recording_id.in_(ids)).delete(synchronize_session=False)
            Recording.query.filter(Recording.id.in_(ids)).delete(synchronize_session=False)
        InternalShare.query.filter(
            InternalShare.shared_with_user_id.in_(self.user_ids)).delete(synchronize_session=False)
        User.query.filter(User.id.in_(self.user_ids)).delete(synchronize_session=False)
        db.session.commit()


@pytest.fixture
def ds_world():
    """Users, recordings and ledger rows, with the sharing flag turned on.

    The flag is served by ``src.app``'s module ``__getattr__`` unless a test
    patches it.  Setting the plain module attribute shadows that reader, so on
    teardown restore the attribute only when it was really there before (else
    remove it again).  The restore also runs when ``SyncWorld()`` raises.
    """
    import src.app as app_module
    missing = object()
    saved = app_module.__dict__.get('ENABLE_INTERNAL_SHARING', missing)
    app_module.ENABLE_INTERNAL_SHARING = True
    try:
        with app.app_context():
            world = SyncWorld()
            try:
                yield world
            finally:
                world.cleanup()
    finally:
        if saved is missing:
            app_module.__dict__.pop('ENABLE_INTERNAL_SHARING', None)
        else:
            app_module.__dict__['ENABLE_INTERNAL_SHARING'] = saved
