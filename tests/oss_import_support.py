"""Shared fixtures for the OSS import tests (oss-auto-import feature).

The OSS import downloads objects through the real S3 storage backend
(``S3StorageBackend`` -> a real ``boto3`` client), so the tests drive a real
``boto3`` client against a local HTTP server that speaks just enough of the
S3 wire protocol (ListObjectsV2 XML, HeadObject, GetObject with ETag and
Range).  No request ever leaves this host.

The objects live in an in-memory ``FakeS3`` store; the server is a
``ThreadingHTTPServer`` on 127.0.0.1 with the path-style addressing the
backend uses for non-OSS endpoints (``S3_USE_PATH_STYLE=true``).
"""

import hashlib
import tempfile
import threading
import uuid
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlparse

import pytest

from src.app import app, db
from src.models import OssAutoImportObject, Recording, RecordingExternalRef, User

DEFAULT_BUCKET = 'speakr-test-bucket'
PREFIX = 'recording/'


def etag_for(body):
    return hashlib.md5(body).hexdigest()


def _iso(moment):
    return moment.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.000Z')


def _xml_escape(value):
    return (value.replace('&', '&amp;').replace('<', '&lt;')
            .replace('>', '&gt;').replace('"', '&quot;'))


class FakeS3:
    """The objects of one bucket, in memory; thread-safe."""

    def __init__(self, bucket=DEFAULT_BUCKET):
        self.bucket = bucket
        self.objects = {}
        self.lock = threading.Lock()
        self.calls = []
        self.list_page_size = 1000
        self.list_delay = 0.0
        self.download_delay = 0.0
        self.fail_downloads = set()
        self.fail_heads = set()
        # A hook called (once) while a download of `key` is being written.
        self.on_download = None
        self.download_started = threading.Event()

    def put(self, key, body, *, etag=None, age_seconds=3600, content_type='audio/mpeg'):
        if isinstance(body, str):
            body = body.encode('utf-8')
        moment = datetime.now(timezone.utc) - timedelta(seconds=age_seconds)
        with self.lock:
            self.objects[key] = {
                'body': body,
                'etag': etag or etag_for(body),
                'last_modified': moment,
                'content_type': content_type,
            }
        return self.objects[key]

    def remove(self, key):
        with self.lock:
            self.objects.pop(key, None)

    def keys(self):
        with self.lock:
            return sorted(self.objects)

    def replace(self, key, body, **kwargs):
        """Same key, new bytes (and therefore a new ETag)."""
        return self.put(key, body, **kwargs)


def make_handler(fake):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'

        def log_message(self, *args):
            pass

        def _record(self, method, key=None):
            with fake.lock:
                fake.calls.append((method, key, self.path))

        def _xml(self, status, body):
            data = body.encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', 'application/xml')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _empty(self, status):
            self.send_response(status)
            self.send_header('Content-Length', '0')
            self.end_headers()

        def _error(self, status, code, message):
            body = ('<?xml version="1.0" encoding="UTF-8"?>'
                    f'<Error><Code>{code}</Code><Message>{_xml_escape(message)}</Message></Error>')
            data = body.encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', 'application/xml')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _split(self):
            parsed = urlparse(self.path)
            path = unquote(parsed.path)
            parts = path.lstrip('/').split('/', 1)
            bucket, key = parts[0], (parts[1] if len(parts) > 1 else '')
            # urllib.parse.parse_qs handles the '+' of the query arguments
            from urllib.parse import parse_qs
            query = {k: v[0] for k, v in parse_qs(parsed.query).items()}
            return bucket, key, query

        def do_GET(self):
            bucket, key, query = self._split()
            with fake.lock:
                fake.calls.append(('GET', key or None, self.path))
            if fake.list_delay:
                threading.Event().wait(fake.list_delay)

            if not key and 'list-type' in query:
                return self._list(bucket, query)
            if not key:
                return self._error(400, 'InvalidRequest', 'missing key')

            fake.download_started.set()
            if fake.on_download is not None:
                hook = fake.on_download
                fake.on_download = None
                hook(key)
            if fake.download_delay:
                threading.Event().wait(fake.download_delay)

            with fake.lock:
                obj = fake.objects.get(key)
                if obj is None or key in fake.fail_downloads:
                    obj = None
                else:
                    body = obj['body']
                    etag = obj['etag']
                    content_type = obj['content_type']
                    last_modified = obj['last_modified']
            if obj is None:
                return self._error(404, 'NoSuchKey', 'The specified key does not exist.')

            start, end = 0, len(body) - 1
            status = 200
            header = self.headers.get('Range')
            if header and header.startswith('bytes='):
                spec = header[len('bytes='):].split('-')
                start = int(spec[0]) if spec[0] else 0
                end = int(spec[1]) if len(spec) > 1 and spec[1] else len(body) - 1
                end = min(end, len(body) - 1)
                status = 206
            chunk = body[start:end + 1]
            self.send_response(status)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(chunk)))
            self.send_header('ETag', f'"{etag}"')
            self.send_header('Last-Modified', last_modified.strftime('%a, %d %b %Y %H:%M:%S GMT'))
            self.end_headers()
            try:
                self.wfile.write(chunk)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def _list(self, bucket, query):
            prefix = query.get('prefix', '')
            token = query.get('continuation-token')
            max_keys = min(int(query.get('max-keys', '1000')), fake.list_page_size)
            with fake.lock:
                items = [(k, dict(v)) for k, v in sorted(fake.objects.items())
                         if k.startswith(prefix)]
            # The continuation token is the index into the filtered list; a
            # small list_page_size makes the server truncate a page so the
            # client's token loop is exercised.
            start = int(token) if token else 0
            page = items[start:start + max_keys]
            truncated = start + max_keys < len(items)
            next_token = str(start + max_keys) if truncated else None
            contents = ''.join(
                '<Contents>'
                f'<Key>{_xml_escape(k)}</Key>'
                f'<LastModified>{_iso(v["last_modified"])}</LastModified>'
                f'<ETag>"{_xml_escape(v["etag"])}"</ETag>'
                f'<Size>{len(v["body"])}</Size>'
                '<StorageClass>STANDARD</StorageClass>'
                '</Contents>'
                for k, v in page)
            body = ('<?xml version="1.0" encoding="UTF-8"?>'
                    '<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
                    f'<Name>{_xml_escape(bucket)}</Name>'
                    f'<Prefix>{_xml_escape(prefix)}</Prefix>'
                    f'<KeyCount>{len(page)}</KeyCount>'
                    f'<MaxKeys>{max_keys}</MaxKeys>'
                    f'<IsTruncated>{"true" if truncated else "false"}</IsTruncated>'
                    + (f'<NextContinuationToken>{next_token}</NextContinuationToken>' if truncated else '')
                    + contents + '</ListBucketResult>')
            self._xml(200, body)

        def do_HEAD(self):
            bucket, key, query = self._split()
            with fake.lock:
                fake.calls.append(('HEAD', key or None, self.path))
                obj = fake.objects.get(key)
                if key in fake.fail_heads:
                    obj = None
            if obj is None:
                return self._empty(404)
            self.send_response(200)
            self.send_header('Content-Type', obj['content_type'])
            self.send_header('Content-Length', str(len(obj['body'])))
            self.send_header('ETag', f'"{obj["etag"]}"')
            self.send_header('Last-Modified',
                             obj['last_modified'].strftime('%a, %d %b %Y %H:%M:%S GMT'))
            self.end_headers()

    return Handler


class FakeS3Server:
    """A FakeS3 store served by a real HTTP server on 127.0.0.1."""

    def __init__(self, bucket=DEFAULT_BUCKET):
        self.store = FakeS3(bucket)
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), make_handler(self.store))
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def port(self):
        return self.server.server_port

    @property
    def endpoint(self):
        return f'http://127.0.0.1:{self.port}'

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def fake_s3():
    server = FakeS3Server()
    try:
        yield server
    finally:
        server.close()


def backend_for(fake, bucket=DEFAULT_BUCKET):
    """A real S3StorageBackend (real boto3 client) pointing at the fake server."""
    from src.services.storage.s3 import S3StorageBackend
    return S3StorageBackend(
        bucket=bucket, region='us-east-1', endpoint_url=fake.endpoint,
        access_key_id='fake-access-key', secret_access_key='fake-secret-key',
        use_path_style=True, verify_ssl=False)


class _FakeStorageService:
    """The storage facade the services read: local backend is real (a temporary
    directory), the S3 backend is the real S3StorageBackend over the fake
    server.  Has every attribute the ingestion pipeline calls."""

    def __init__(self, s3_backend, local_root, staging):
        self.s3 = s3_backend
        self.local = None
        self.settings = None
        self._local_root = str(local_root)
        self._staging = str(staging)
        import os
        os.makedirs(self._local_root, exist_ok=True)
        os.makedirs(self._staging, exist_ok=True)

    def get_staging_dir(self):
        return self._staging

    def build_recording_key(self, original_filename, recording_id=None, *, now=None):
        from datetime import datetime as _dt
        now = now or _dt.utcnow()
        name = (original_filename or 'recording.bin').replace('\\', '_').replace('/', '_')
        rec_part = str(recording_id) if recording_id is not None else 'tmp'
        return f'recordings/{now.strftime("%Y/%m")}/{rec_part}/{now.strftime("%Y%m%d%H%M%S")}_{name}'

    def upload_local_file(self, local_path, key, *, content_type=None, delete_source=False):
        import os
        import shutil
        from src.services.storage.interfaces import StoredObject
        dst = os.path.join(self._local_root, key)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if os.path.abspath(local_path) != os.path.abspath(dst):
            if delete_source:
                shutil.move(local_path, dst)
            else:
                shutil.copy2(local_path, dst)
        return StoredObject(locator=f'local://{key}', key=key, size=os.path.getsize(dst),
                            content_type=content_type)

    def exists(self, locator):
        import os
        key = locator[len('local://'):] if locator.startswith('local://') else locator
        return os.path.exists(os.path.join(self._local_root, key))

    def delete(self, locator, missing_ok=True):
        import os
        key = locator[len('local://'):] if locator.startswith('local://') else locator
        path = os.path.join(self._local_root, key)
        if os.path.exists(path):
            os.remove(path)
            return True
        return bool(missing_ok)


def make_env(monkeypatch, *, enabled=True, prefix=PREFIX, storage_prefix='recordings',
             stability='30', timeout='600', max_import='50', extra=None):
    """Set the OSS_AUTO_IMPORT_* and FILE_STORAGE_KEY_PREFIX variables."""
    monkeypatch.setenv('OSS_AUTO_IMPORT_ENABLED', 'true' if enabled else 'false')
    monkeypatch.setenv('OSS_AUTO_IMPORT_PREFIX', prefix)
    monkeypatch.setenv('FILE_STORAGE_KEY_PREFIX', storage_prefix)
    monkeypatch.setenv('OSS_AUTO_IMPORT_STABILITY_SECONDS', stability)
    monkeypatch.setenv('OSS_AUTO_IMPORT_IMPORTING_TIMEOUT_SECONDS', timeout)
    monkeypatch.setenv('OSS_AUTO_IMPORT_MAX_IMPORT_PER_REQUEST', max_import)
    for key, value in (extra or {}).items():
        monkeypatch.setenv(key, value)


class World:
    """One admin, one non-admin, the fake S3 backend wired as the storage
    service and temporary local storage; cleaned up afterwards.

    The services under test read ``src.services.storage.get_storage_service``
    (via ``oss_import._s3_backend``) and the ingestion pipeline reads
    ``src.api.recordings.get_storage_service``; both are patched to the same
    facade for the life of the fixture.
    """

    def __init__(self, fake, tmp_path, monkeypatch):
        self.fake = fake
        self.tmp_path = tmp_path
        self.monkeypatch = monkeypatch
        self.bucket = fake.store.bucket
        self.local_root = tmp_path / 'uploads'
        self.staging = tmp_path / 'staging'
        # The download adapter makes its temp directory under
        # tempfile.gettempdir(); give this test a temp dir of its own so a
        # leftover check never sees another test's (or parallel run's) dirs.
        self.temp_root = tmp_path / 'tmp'
        self.temp_root.mkdir(parents=True, exist_ok=True)
        monkeypatch.setattr(tempfile, 'tempdir', str(self.temp_root))
        self.backend = backend_for(fake, self.bucket)
        self.storage = _FakeStorageService(self.backend, self.local_root, self.staging)
        self.uploads_patch = monkeypatch

        suffix = uuid.uuid4().hex[:8]
        self.admin = User(username=f'ossadm_{suffix}', email=f'ossadm_{suffix}@local.test',
                          password='x', is_admin=True)
        self.other_admin = User(username=f'ossadm2_{suffix}', email=f'ossadm2_{suffix}@local.test',
                                password='x', is_admin=True)
        self.normal = User(username=f'ossusr_{suffix}', email=f'ossusr_{suffix}@local.test',
                           password='x', is_admin=False)
        db.session.add_all([self.admin, self.other_admin, self.normal])
        db.session.commit()
        self.admin_id = self.admin.id
        self.other_admin_id = self.other_admin.id
        self.normal_id = self.normal.id
        self.recording_ids = []
        self.ledger_ids = []

        monkeypatch.setattr('src.services.storage.get_storage_service', lambda: self.storage)
        monkeypatch.setattr('src.api.recordings.get_storage_service', lambda: self.storage)
        # The pipeline's probe: the fake objects are real small media or
        # arbitrary bytes, and ffprobe/ffmpeg would depend on the host.
        monkeypatch.setattr('src.services.recording_ingestion.CONVERT_WORKERS', 0)
        monkeypatch.setattr('src.services.recording_ingestion.VIDEO_RETENTION', False)
        monkeypatch.setattr('src.services.recording_ingestion.VIDEO_PASSTHROUGH_ASR', False)
        monkeypatch.setattr('src.api.recordings.chunking_service', None)
        # Let the real job queue row be written (the recording's status and
        # the job row are part of what the import produces); no worker runs
        # because conftest sets every *_QUEUE_WORKERS to 0.

        # The job queue's app context and webhook sends are not needed.
        monkeypatch.setattr('src.services.webhook_dispatch.emit_recording_created',
                            lambda recording: None)

    # -- fixtures ---------------------------------------------------------

    def temp_dirs(self):
        """The download temp directories this test's import created."""
        return sorted(p.name for p in self.temp_root.iterdir())

    def object(self, key, body=b'RIFF' + b'\x00' * 2048, **kwargs):
        return self.fake.store.put(key, body, **kwargs)

    def recording_count(self, user_id=None):
        q = Recording.query
        if user_id is not None:
            q = q.filter_by(user_id=user_id)
        return q.count()

    def ledger_rows(self):
        return OssAutoImportObject.query.order_by(OssAutoImportObject.id).all()

    def cleanup(self):
        db.session.rollback()
        rec_ids = [r.id for r in Recording.query.filter(
            Recording.user_id.in_([self.admin_id, self.other_admin_id, self.normal_id])).all()]
        uids = [self.admin_id, self.other_admin_id, self.normal_id]
        RecordingExternalRef.query.filter(
            RecordingExternalRef.user_id.in_(uids)).delete(synchronize_session=False)
        if rec_ids:
            from src.models import ProcessingJob
            ProcessingJob.query.filter(ProcessingJob.recording_id.in_(rec_ids)).delete(
                synchronize_session=False)
            Recording.query.filter(Recording.id.in_(rec_ids)).delete(synchronize_session=False)
        OssAutoImportObject.query.filter(
            OssAutoImportObject.bucket == self.bucket).delete(synchronize_session=False)
        from src.models import RecordingTombstone
        RecordingTombstone.query.filter(
            RecordingTombstone.user_id.in_([self.admin_id, self.other_admin_id, self.normal_id])
        ).delete(synchronize_session=False)
        User.query.filter(User.id.in_([self.admin_id, self.other_admin_id, self.normal_id])).delete(
            synchronize_session=False)
        db.session.commit()


@pytest.fixture
def oss_world(fake_s3, tmp_path, monkeypatch):
    make_env(monkeypatch)
    with app.app_context():
        w = World(fake_s3, tmp_path, monkeypatch)
        try:
            yield w
        finally:
            w.cleanup()


def client_for(user):
    from tests.support import LoginClient, login
    c = LoginClient(app, app.response_class)
    login(c, user)
    return c
