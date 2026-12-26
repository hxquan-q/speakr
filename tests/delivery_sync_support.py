"""Shared fixtures for the delivery-platform-sync tests.

The feature now writes Markdown documents straight to object storage under
``recordings-docs/``.  ``FakeDocsBackend`` stands in for the S3 backend of the
storage service: its ``_get_client()`` returns a small fake ``put_object``
client that records every call and keeps the objects in memory (so overwrites
and retained old keys can be checked).  No network is used here.

``ds_world`` creates the users and recordings the service and route tests
need and removes them afterwards (InternalShare included).
"""

import hashlib
import uuid
from datetime import datetime
from types import SimpleNamespace

import pytest

from src.app import app
from src.database import db
from src.models import InternalShare, OssAutoImportObject, ProcessingJob, Recording, User

BUCKET = 'docs-test-bucket'
APP_BASE = 'https://speakr.example.test'
CREATED = datetime(2026, 12, 24, 6, 2, 22, 123456)
MEETING = datetime(2026, 12, 24, 6, 2, 22)
SEGMENT = ('[{"speaker": "SPEAKER_00", "sentence": "Hello there.", '
           '"start_time": 0, "end_time": 1}, '
           '{"speaker": "SPEAKER_01", "sentence": "Hi.", '
           '"start_time": 1, "end_time": 2}]')
_LABELS = {'transcript': '原文', 'summary': '摘要'}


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


_UNSET = object()


class FakeDocsClient:
    """Records ``put_object``/``head_object`` calls and keeps objects in memory.

    ``head_object`` mirrors S3/OSS: it returns the stored object's
    ``ContentLength`` and MD5 ``ETag`` (quoted), or a 404 ``ClientError`` when
    the key is absent.  Tests can turn it off (``head_enabled = False``), make
    it raise (``head_error``) or replace its response (``head_response``) to
    exercise the fallbacks.
    """

    def __init__(self):
        self.calls = []
        self.objects = {}
        self.delete_calls = []
        self.head_calls = []
        self.fail = None
        self.head_enabled = True
        self.head_error = None
        self.head_response = _UNSET

    @staticmethod
    def _etag(body):
        return '"%s"' % hashlib.md5(body).hexdigest()

    @staticmethod
    def _missing():
        from botocore.exceptions import ClientError
        return ClientError({
            'Error': {'Code': '404', 'Message': 'Not Found'},
            'ResponseMetadata': {'HTTPStatusCode': 404},
        }, 'HeadObject')

    def head_object(self, **kwargs):
        self.head_calls.append(dict(kwargs))
        if self.head_response is not _UNSET:
            response = self.head_response
            if isinstance(response, BaseException):
                raise response
            if callable(response):
                response = response(**kwargs)
            return response
        if not self.head_enabled:
            raise self._missing()
        if self.head_error is not None:
            error = (self.head_error(**kwargs) if callable(self.head_error)
                     else self.head_error)
            if error is not None:
                raise error
        key = kwargs.get('Key')
        body = self.objects.get(key)
        if body is None:
            raise self._missing()
        return {'ContentLength': len(body), 'ETag': self._etag(body)}

    def put_object(self, **kwargs):
        self.calls.append(dict(kwargs))
        if self.fail is not None:
            exc = self.fail(**kwargs)
            if exc is not None:
                raise exc
        self.objects[kwargs['Key']] = kwargs['Body']
        return {'ETag': self._etag(kwargs['Body'])}

    def delete_object(self, **kwargs):
        self.delete_calls.append(dict(kwargs))
        self.objects.pop(kwargs.get('Key'), None)
        return {}

    def keys(self):
        return list(self.objects)


class FakeDocsBackend:
    """A storage backend whose boto3 client is ``FakeDocsClient``."""

    def __init__(self, bucket=BUCKET, client=None, client_error=None):
        self.bucket = bucket
        self.client = client or FakeDocsClient()
        self.client_error = client_error
        self.get_client_calls = 0

    def _get_client(self):
        self.get_client_calls += 1
        if self.client_error is not None:
            raise self.client_error
        return self.client


def set_delivery_env(monkeypatch, *, enabled=True):
    """Set the only delivery switch; keep APP_BASE_URL at a fake .test host."""
    monkeypatch.setenv('DELIVERY_PLATFORM_ENABLED', 'true' if enabled else 'false')
    monkeypatch.setenv('APP_BASE_URL', APP_BASE)


def point_storage_at(monkeypatch, s3_backend):
    """Make the storage service expose ``s3_backend`` as its S3 backend."""
    service = SimpleNamespace(s3=s3_backend)
    monkeypatch.setattr('src.services.storage.get_storage_service', lambda: service)


@pytest.fixture
def docs_backend(monkeypatch):
    """An enabled feature with a working fake S3 backend."""
    backend = FakeDocsBackend()
    point_storage_at(monkeypatch, backend)
    set_delivery_env(monkeypatch, enabled=True)
    return backend


def payload_for(recording_id=1, kinds=('transcript', 'summary'), title='测试会议'):
    """A minimal valid payload for the storage tests."""
    documents = [{'kind': kind,
                  'filename': f'{title}_2026-12-24_张三、李四_{_LABELS[kind]}.md',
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
        row = OssAutoImportObject(bucket=BUCKET, key=key, etag=etag,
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
