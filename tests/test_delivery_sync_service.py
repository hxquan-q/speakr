"""delivery_sync.sync_recordings: VIEW permission per recording, ordering,
failure isolation, switch/backend gating, audit events and exception fallback
(AC-1..AC-5 of the original spec, storage write rules of the 2026-12-26 change).
"""

import json
import logging
import re
from types import SimpleNamespace

import pytest

from src.services import audit as audit_service
from src.services import delivery_sync
from src.services.delivery_sync import sync_recordings
from tests.audit_log_support import max_id, reset_audit_settings, rows_after
from tests.delivery_sync_support import (
    BUCKET, docs_backend, ds_world, point_storage_at, set_delivery_env,
)

UID_RE = re.compile(r'^r\d+-[0-9]{8}T[0-9]{12}Z$')
SENSITIVE_TITLE = '秘密会议标题-不应进审计'
SENSITIVE_PARTICIPANTS = '张三秘密,李四'
SAVED_BOTH = [
    {'kind': 'transcript', 'status': 'saved'},
    {'kind': 'summary', 'status': 'saved'},
]
UNCHANGED_BOTH = [
    {'kind': 'transcript', 'status': 'unchanged'},
    {'kind': 'summary', 'status': 'unchanged'},
]


@pytest.fixture
def storage_env(docs_backend, ds_world):
    reset_audit_settings()
    # Drain audit rows queued by earlier tests so this test's max_id() is a
    # clean boundary.
    assert audit_service.flush(timeout=15)
    return docs_backend


def _put_keys(backend):
    return [call['Key'] for call in backend.client.calls]


# ---------------------------------------------------------------------------
# Permissions: owner, shared, admin has no extra view right
# ---------------------------------------------------------------------------

def test_view_access_owner_shared_and_admin_no_extra_right(storage_env, ds_world):
    w = ds_world
    own = w.recording()
    secret = w.recording(owner=w.other_admin, title=SENSITIVE_TITLE)
    shared = w.recording(owner=w.other_admin)
    w.share(shared, w.admin)
    missing_id = max(own.id, secret.id, shared.id) + 100000

    results, error = sync_recordings(w.admin, [own.id, secret.id, shared.id, missing_id])
    assert error is None
    assert [r['recording_id'] for r in results] == [own.id, secret.id, shared.id, missing_id]
    assert [r['ok'] for r in results] == [True, False, True, False]
    assert results[0]['documents'] == SAVED_BOTH
    assert results[1]['code'] == 'delivery_sync_recording_not_found'
    assert results[2]['documents'] == SAVED_BOTH
    assert results[3]['code'] == 'delivery_sync_recording_not_found'
    # The inaccessible recording is treated as missing: not leaked in the result
    # and never written.
    assert SENSITIVE_TITLE not in json.dumps(results, ensure_ascii=False)
    keys = _put_keys(storage_env)
    own_keys = [key for key in keys if f'r{own.id}-' in key]
    shared_keys = [key for key in keys if f'r{shared.id}-' in key]
    assert len(keys) == 4 and len(own_keys) == 2 and len(shared_keys) == 2
    assert not any(f'r{secret.id}-' in key for key in keys)
    assert not any(f'r{missing_id}-' in key for key in keys)
    for key in keys:
        parts = key.split('/')
        assert parts[0] == 'recordings-docs' and parts[1] == '2026-12-24'
        assert UID_RE.fullmatch(parts[2])
        assert key.endswith('_原文.md') or key.endswith('_摘要.md')
    assert SENSITIVE_TITLE not in repr(storage_env.client.calls)


def test_admin_has_no_extra_view_right_over_another_users_recording(storage_env, ds_world):
    w = ds_world
    other = w.recording(owner=w.other_admin)
    results, error = sync_recordings(w.admin, [other.id])
    assert error is None
    assert results == [{'recording_id': other.id, 'ok': False,
                        'code': 'delivery_sync_recording_not_found'}]
    assert _put_keys(storage_env) == []


def test_non_admin_owner_can_sync_own_recording_but_not_others(storage_env, ds_world):
    w = ds_world
    own = w.recording(owner=w.normal)
    other = w.recording(owner=w.admin)
    results, error = sync_recordings(w.normal, [own.id, other.id])
    assert error is None
    assert [r['ok'] for r in results] == [True, False]
    assert results[1]['code'] == 'delivery_sync_recording_not_found'
    keys = _put_keys(storage_env)
    assert len(keys) == 2 and all(f'r{own.id}-' in key for key in keys)
    assert not any(f'r{other.id}-' in key for key in keys)


def test_nonexistent_recording_does_not_write(storage_env, ds_world):
    w = ds_world
    missing_id = max(w.recording_ids or [0]) + 100000
    results, error = sync_recordings(w.admin, [missing_id])
    assert error is None
    assert results == [{'recording_id': missing_id, 'ok': False,
                        'code': 'delivery_sync_recording_not_found'}]
    assert _put_keys(storage_env) == []


# ---------------------------------------------------------------------------
# Ordering and failure isolation
# ---------------------------------------------------------------------------

def test_results_and_writes_keep_request_order(storage_env, ds_world):
    w = ds_world
    recs = [w.recording(title=f'会议{i}') for i in range(3)]
    order = [recs[2].id, recs[0].id, recs[1].id]
    results, error = sync_recordings(w.admin, order)
    assert error is None
    assert [r['recording_id'] for r in results] == order
    assert all(r['ok'] for r in results)
    keys = _put_keys(storage_env)
    assert len(keys) == 6
    transcripts = [key for key in keys if key.endswith('_原文.md')]
    assert [key.split('/')[-1].split('_')[0] for key in transcripts] == [
        '会议2', '会议0', '会议1']
    for index, recording in enumerate((recs[2], recs[0], recs[1])):
        assert all(f'r{recording.id}-' in key for key in keys[index * 2:index * 2 + 2])


def test_one_failure_does_not_stop_the_rest(storage_env, ds_world):
    w = ds_world
    r1 = w.recording(title='第一场')
    r2 = w.recording(title='第二场')
    r3 = w.recording(title='第三场')
    storage_env.client.fail = (
        lambda **kwargs: OSError('storage boom')
        if f'r{r2.id}-' in kwargs['Key'] else None)
    results, error = sync_recordings(w.admin, [r1.id, r2.id, r3.id])
    assert error is None
    assert [r['recording_id'] for r in results] == [r1.id, r2.id, r3.id]
    assert [r['ok'] for r in results] == [True, False, True]
    assert results[1]['code'] == 'delivery_sync_document_failed'
    assert results[1]['documents'] == [
        {'kind': 'transcript', 'status': 'failed'},
        {'kind': 'summary', 'status': 'failed'},
    ]
    assert results[0]['documents'] == SAVED_BOTH
    assert results[2]['documents'] == SAVED_BOTH
    assert len(_put_keys(storage_env)) == 6


def test_document_failed_result_keeps_documents(storage_env, ds_world):
    w = ds_world
    rec = w.recording()
    storage_env.client.fail = (
        lambda **kwargs: OSError('summary write failed')
        if kwargs['Key'].endswith('_摘要.md') else None)
    results, error = sync_recordings(w.admin, [rec.id])
    assert error is None
    result = results[0]
    assert result['ok'] is False
    assert result['code'] == 'delivery_sync_document_failed'
    assert result['documents'] == [
        {'kind': 'transcript', 'status': 'saved'},
        {'kind': 'summary', 'status': 'failed'},
    ]


def test_repeated_sync_reports_unchanged_with_ok_true_and_writes_changed_only(
        storage_env, ds_world):
    from src.database import db
    w = ds_world
    rec = w.recording()
    results, error = sync_recordings(w.admin, [rec.id])
    assert error is None
    assert results[0]['ok'] is True
    assert results[0]['documents'] == SAVED_BOTH
    assert len(_put_keys(storage_env)) == 2

    results, error = sync_recordings(w.admin, [rec.id])
    assert error is None
    assert results[0]['ok'] is True
    assert 'code' not in results[0]
    assert results[0]['documents'] == UNCHANGED_BOTH
    assert len(_put_keys(storage_env)) == 2

    rec.summary = '## 摘要\n\n更新后的摘要。\n'
    db.session.commit()
    results, error = sync_recordings(w.admin, [rec.id])
    assert error is None
    assert results[0]['ok'] is True
    assert results[0]['documents'] == [
        {'kind': 'transcript', 'status': 'unchanged'},
        {'kind': 'summary', 'status': 'saved'},
    ]
    assert len(_put_keys(storage_env)) == 3


def test_no_content_recording_fails_without_write(storage_env, ds_world):
    w = ds_world
    rec = w.recording(transcription=None, summary=None)
    ok = w.recording()
    results, error = sync_recordings(w.admin, [rec.id, ok.id])
    assert error is None
    assert results[0] == {'recording_id': rec.id, 'ok': False,
                          'code': 'delivery_sync_no_content'}
    assert results[1]['ok'] is True
    keys = _put_keys(storage_env)
    assert len(keys) == 2 and all(f'r{ok.id}-' in key for key in keys)


# ---------------------------------------------------------------------------
# Feature switch and storage backend gating
# ---------------------------------------------------------------------------

def test_disabled_returns_top_level_code(storage_env, ds_world, monkeypatch):
    w = ds_world
    rec = w.recording()
    set_delivery_env(monkeypatch, enabled=False)
    assert sync_recordings(w.admin, [rec.id]) == (None, 'delivery_sync_disabled')
    assert _put_keys(storage_env) == []


@pytest.mark.parametrize('s3', [
    None, SimpleNamespace(bucket=''), SimpleNamespace(), object(),
], ids=['none', 'empty-bucket', 'no-bucket-attr', 'plain-object'])
def test_not_configured_returns_top_level_code(storage_env, ds_world, monkeypatch, s3):
    w = ds_world
    rec = w.recording()
    point_storage_at(monkeypatch, s3)
    results, error = sync_recordings(w.admin, [rec.id])
    assert results is None
    assert error == 'delivery_sync_not_configured'
    assert _put_keys(storage_env) == []


def test_old_http_env_does_not_configure_the_feature(storage_env, ds_world, monkeypatch):
    w = ds_world
    rec = w.recording()
    point_storage_at(monkeypatch, None)
    monkeypatch.setenv('DELIVERY_PLATFORM_BASE_URL', 'https://old.invalid')
    monkeypatch.setenv('DELIVERY_PLATFORM_API_KEY', 'old-key-not-real')
    assert sync_recordings(w.admin, [rec.id]) == (None, 'delivery_sync_not_configured')
    assert _put_keys(storage_env) == []


# ---------------------------------------------------------------------------
# Audit events
# ---------------------------------------------------------------------------

def test_each_attempt_writes_audit_with_only_count_and_code(storage_env, ds_world):
    w = ds_world
    rec_ok = w.recording(title=SENSITIVE_TITLE, participants=SENSITIVE_PARTICIPANTS,
                         transcription='秘密正文-不可进审计', summary='秘密摘要-不可进审计')
    w.ledger(rec_ok, 'recordings/dev/2026-12-24/secret-name.wav')
    rec_empty = w.recording(transcription=None, summary=None)
    rec_fail = w.recording(title=SENSITIVE_TITLE)
    storage_env.client.fail = (
        lambda **kwargs: OSError('secret write failure')
        if f'r{rec_fail.id}-' in kwargs['Key'] else None)

    missing_id = max(rec_ok.id, rec_empty.id, rec_fail.id) + 100000
    start = max_id()
    results, error = sync_recordings(w.admin, [rec_ok.id, rec_empty.id, missing_id, rec_fail.id])
    assert error is None
    assert [r['ok'] for r in results] == [True, False, False, False]

    rows = rows_after(start, 'recording.delivery_synced')
    assert len(rows) == 4
    assert [row.recording_id for row in rows] == [rec_ok.id, rec_empty.id, missing_id, rec_fail.id]
    assert [row.outcome for row in rows] == ['success', 'failed', 'failed', 'failed']
    assert rows[0].details == {'count': 2}
    assert rows[1].details == {'count': 0, 'code': 'delivery_sync_no_content'}
    assert rows[2].details == {'count': 0, 'code': 'delivery_sync_recording_not_found'}
    assert rows[3].details == {'count': 2, 'code': 'delivery_sync_document_failed'}
    for row in rows:
        assert set((row.details or {}).keys()) <= {'count', 'code'}
    dump = json.dumps([row.to_dict() for row in rows], ensure_ascii=False)
    for secret in (SENSITIVE_TITLE, SENSITIVE_PARTICIPANTS, '秘密正文-不可进审计',
                   '秘密摘要-不可进审计', 'secret-name.wav', BUCKET, 'secret write failure'):
        assert secret not in dump, secret
    # This sync only emits its own event; existing events are untouched.
    all_rows = rows_after(start)
    assert {row.event for row in all_rows} == {'recording.delivery_synced'}


# ---------------------------------------------------------------------------
# Exception fallback
# ---------------------------------------------------------------------------

def test_unexpected_exception_is_contained_and_logged_safely(
        storage_env, ds_world, monkeypatch, caplog):
    w = ds_world
    bad = w.recording(title='坏录音')
    good = w.recording(title='好录音')
    original = delivery_sync.delivery_sync_documents.build_payload
    boom_text = 'SECRET-EXCEPTION-TEXT do-not-log-body'

    def flaky(recording):
        if recording.id == bad.id:
            raise RuntimeError(boom_text)
        return original(recording)

    monkeypatch.setattr(delivery_sync.delivery_sync_documents, 'build_payload', flaky)
    caplog.set_level(logging.DEBUG)
    start = max_id()
    results, error = sync_recordings(w.admin, [bad.id, good.id])
    assert error is None
    assert results[0] == {'recording_id': bad.id, 'ok': False, 'code': 'delivery_sync_failed'}
    assert results[1]['recording_id'] == good.id and results[1]['ok'] is True
    rows = rows_after(start, 'recording.delivery_synced')
    assert [(row.recording_id, row.outcome, row.details) for row in rows] == [
        (bad.id, 'failed', {'count': 0, 'code': 'delivery_sync_failed'}),
        (good.id, 'success', {'count': 2}),
    ]
    assert 'RuntimeError' in caplog.text
    assert boom_text not in caplog.text
    assert boom_text not in json.dumps(results)
    assert BUCKET not in caplog.text


def test_exception_from_storage_write_is_also_contained(
        storage_env, ds_world, monkeypatch, caplog):
    w = ds_world
    rec = w.recording()

    def boom(payload, backend):
        raise ValueError('SECRET-WRITE-TEXT do-not-log-body')

    monkeypatch.setattr(delivery_sync.delivery_docs_storage, 'write_documents', boom)
    caplog.set_level(logging.DEBUG)
    results, error = sync_recordings(w.admin, [rec.id])
    assert error is None
    assert results == [{'recording_id': rec.id, 'ok': False, 'code': 'delivery_sync_failed'}]
    assert 'ValueError' in caplog.text
    assert 'SECRET-WRITE-TEXT' not in caplog.text
    assert 'SECRET-WRITE-TEXT' not in json.dumps(results)
    assert BUCKET not in caplog.text
