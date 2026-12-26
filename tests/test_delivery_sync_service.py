"""delivery_sync.sync_recordings: VIEW permission per recording, ordering,
failure isolation, switch/config gating, audit events and exception fallback
(AC-1..AC-5)."""

import json
import logging
import re

import pytest

from src.services import audit as audit_service
from src.services import delivery_sync
from src.services.delivery_sync import sync_recordings
from tests.audit_log_support import max_id, reset_audit_settings, rows_after
from tests.delivery_sync_support import (
    API_KEY, BASE_URL, SYNC_PATH, ds_world, fake_platform, saved_body,
    set_platform_env,
)

UID_RE = re.compile(r'^r\d+-[0-9]{8}T[0-9]{12}Z$')
SENSITIVE_TITLE = '秘密会议标题-不应进审计'
SENSITIVE_PARTICIPANTS = '张三秘密,李四'


@pytest.fixture
def platform_env(fake_platform, monkeypatch, ds_world):
    reset_audit_settings()
    # Drain audit rows queued by earlier tests so this test's max_id() is a
    # clean boundary.
    assert audit_service.flush(timeout=15)
    set_platform_env(monkeypatch, fake_platform)
    return fake_platform


def _saved_for_request(req):
    kinds = [doc['kind'] for doc in req['json']['documents']]
    return 200, {}, saved_body(kinds)


# ---------------------------------------------------------------------------
# Permissions: owner, shared, admin has no extra view right
# ---------------------------------------------------------------------------

def test_view_access_owner_shared_and_admin_no_extra_right(platform_env, ds_world):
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
    assert results[0]['documents'] == [
        {'kind': 'transcript', 'status': 'saved'}, {'kind': 'summary', 'status': 'saved'}]
    assert results[1]['code'] == 'delivery_sync_recording_not_found'
    assert results[2]['documents'] == [
        {'kind': 'transcript', 'status': 'saved'}, {'kind': 'summary', 'status': 'saved'}]
    assert results[3]['code'] == 'delivery_sync_recording_not_found'
    # The inaccessible recording is treated as missing: not leaked in the result
    # and never sent to the platform.
    assert SENSITIVE_TITLE not in json.dumps(results, ensure_ascii=False)
    requests = platform_env.received()
    assert [req['json']['recording_id'] for req in requests] == [own.id, shared.id]
    # The payload the platform receives is the full document payload.
    first = requests[0]['json']
    assert first['source'] == 'speakr' and UID_RE.match(first['recording_uid'])
    assert [doc['kind'] for doc in first['documents']] == ['transcript', 'summary']
    assert first['documents'][0]['filename'].endswith('_原文.md')


def test_admin_has_no_extra_view_right_over_another_users_recording(platform_env, ds_world):
    w = ds_world
    other = w.recording(owner=w.other_admin)
    results, error = sync_recordings(w.admin, [other.id])
    assert error is None
    assert results == [{'recording_id': other.id, 'ok': False,
                        'code': 'delivery_sync_recording_not_found'}]
    assert platform_env.received() == []


def test_non_admin_owner_can_sync_own_recording_but_not_others(platform_env, ds_world):
    w = ds_world
    own = w.recording(owner=w.normal)
    other = w.recording(owner=w.admin)
    results, error = sync_recordings(w.normal, [own.id, other.id])
    assert error is None
    assert [r['ok'] for r in results] == [True, False]
    assert results[1]['code'] == 'delivery_sync_recording_not_found'
    assert [req['json']['recording_id'] for req in platform_env.received()] == [own.id]


def test_nonexistent_recording_does_not_call_the_platform(platform_env, ds_world):
    w = ds_world
    missing_id = max(w.recording_ids or [0]) + 100000
    results, error = sync_recordings(w.admin, [missing_id])
    assert error is None
    assert results == [{'recording_id': missing_id, 'ok': False,
                        'code': 'delivery_sync_recording_not_found'}]
    assert platform_env.received() == []


# ---------------------------------------------------------------------------
# Ordering and failure isolation
# ---------------------------------------------------------------------------

def test_results_and_platform_calls_keep_request_order(platform_env, ds_world):
    w = ds_world
    recs = [w.recording(title=f'会议{i}') for i in range(3)]
    platform_env.reply_with(_saved_for_request)
    order = [recs[2].id, recs[0].id, recs[1].id]
    results, error = sync_recordings(w.admin, order)
    assert error is None
    assert [r['recording_id'] for r in results] == order
    assert all(r['ok'] for r in results)
    assert [req['json']['recording_id'] for req in platform_env.received()] == order
    assert [req['json']['title'] for req in platform_env.received()] == ['会议2', '会议0', '会议1']


def test_one_failure_does_not_stop_the_rest(platform_env, ds_world):
    w = ds_world
    r1 = w.recording(title='第一场')
    r2 = w.recording(title='第二场')
    r3 = w.recording(title='第三场')

    def responder(req):
        if req['json']['recording_id'] == r2.id:
            return 500, {}, {'error': 'platform failure'}
        return _saved_for_request(req)

    platform_env.reply_with(responder)
    results, error = sync_recordings(w.admin, [r1.id, r2.id, r3.id])
    assert error is None
    assert [r['recording_id'] for r in results] == [r1.id, r2.id, r3.id]
    assert [r['ok'] for r in results] == [True, False, True]
    assert results[1]['code'] == 'delivery_sync_platform_error'
    assert 'documents' not in results[1]
    assert len(platform_env.received()) == 3


def test_document_failed_result_keeps_documents(platform_env, ds_world):
    w = ds_world
    rec = w.recording()

    def responder(req):
        return 200, {}, {'success': True, 'data': {'documents': [
            {'kind': 'transcript', 'key': 'k1', 'status': 'saved', 'error_code': None},
            {'kind': 'summary', 'key': 'k2', 'status': 'failed', 'error_code': 'WRITE_FAILED'},
        ]}}

    platform_env.reply_with(responder)
    results, error = sync_recordings(w.admin, [rec.id])
    assert error is None
    result = results[0]
    assert result['ok'] is False
    assert result['code'] == 'delivery_sync_document_failed'
    assert result['documents'] == [
        {'kind': 'transcript', 'status': 'saved'},
        {'kind': 'summary', 'status': 'failed'}]


def test_no_content_recording_fails_without_platform_call(platform_env, ds_world):
    w = ds_world
    rec = w.recording(transcription=None, summary=None)
    ok = w.recording()
    results, error = sync_recordings(w.admin, [rec.id, ok.id])
    assert error is None
    assert results[0] == {'recording_id': rec.id, 'ok': False,
                          'code': 'delivery_sync_no_content'}
    assert results[1]['ok'] is True
    assert [req['json']['recording_id'] for req in platform_env.received()] == [ok.id]


# ---------------------------------------------------------------------------
# Feature switch and configuration gating
# ---------------------------------------------------------------------------

def test_disabled_returns_top_level_code(platform_env, ds_world, monkeypatch):
    w = ds_world
    rec = w.recording()
    set_platform_env(monkeypatch, platform_env, enabled=False)
    assert sync_recordings(w.admin, [rec.id]) == (None, 'delivery_sync_disabled')
    assert platform_env.received() == []


@pytest.mark.parametrize('base_url,api_key', [
    ('', API_KEY), ('http://127.0.0.1:1', ''), ('ftp://bad.example.test', API_KEY),
    ('http://user:pass@127.0.0.1:1', API_KEY),
])
def test_not_configured_returns_top_level_code(platform_env, ds_world, monkeypatch,
                                               base_url, api_key):
    w = ds_world
    rec = w.recording()
    set_platform_env(monkeypatch, platform_env, base_url=base_url, api_key=api_key)
    results, error = sync_recordings(w.admin, [rec.id])
    assert results is None
    assert error == 'delivery_sync_not_configured'
    assert (not api_key or api_key not in error)
    assert (not base_url or base_url not in error)
    assert platform_env.received() == []


# ---------------------------------------------------------------------------
# Audit events
# ---------------------------------------------------------------------------

def test_each_attempt_writes_audit_with_only_count_and_code(platform_env, ds_world):
    w = ds_world
    rec_ok = w.recording(title=SENSITIVE_TITLE, participants=SENSITIVE_PARTICIPANTS,
                         transcription='秘密正文-不可进审计', summary='秘密摘要-不可进审计')
    w.ledger(rec_ok, 'recordings/dev/2026-12-24/secret-name.wav')
    rec_empty = w.recording(transcription=None, summary=None)
    rec_fail = w.recording(title=SENSITIVE_TITLE)

    def responder(req):
        if req['json']['recording_id'] == rec_fail.id:
            return 500, {}, {'error': 'boom'}
        return _saved_for_request(req)

    platform_env.reply_with(responder)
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
    assert rows[3].details == {'count': 2, 'code': 'delivery_sync_platform_error'}
    for row in rows:
        assert set((row.details or {}).keys()) <= {'count', 'code'}
    dump = json.dumps([row.to_dict() for row in rows], ensure_ascii=False)
    for secret in (SENSITIVE_TITLE, SENSITIVE_PARTICIPANTS, '秘密正文-不可进审计',
                   '秘密摘要-不可进审计', 'secret-name.wav', BASE_URL, API_KEY):
        assert secret not in dump, secret
    # This sync only emits its own event; existing events are untouched.
    all_rows = rows_after(start)
    assert {row.event for row in all_rows} == {'recording.delivery_synced'}


# ---------------------------------------------------------------------------
# Exception fallback
# ---------------------------------------------------------------------------

def test_unexpected_exception_is_contained_and_logged_safely(
        platform_env, ds_world, monkeypatch, caplog):
    w = ds_world
    bad = w.recording(title='坏录音')
    good = w.recording(title='好录音')
    original = delivery_sync.delivery_sync_documents.build_payload
    boom_text = 'SECRET-EXCEPTION-TEXT http://127.0.0.1:9999'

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
    assert API_KEY not in caplog.text
    # The containing code never lets the exception text reach the response.
    assert boom_text not in json.dumps(results)


def test_exception_from_client_is_also_contained(platform_env, ds_world, monkeypatch, caplog):
    w = ds_world
    rec = w.recording()
    def boom(config, payload):
        raise ValueError('SECRET-CLIENT-TEXT')
    monkeypatch.setattr(delivery_sync.delivery_platform_client, 'send_documents', boom)
    caplog.set_level(logging.DEBUG)
    results, error = sync_recordings(w.admin, [rec.id])
    assert error is None
    assert results == [{'recording_id': rec.id, 'ok': False, 'code': 'delivery_sync_failed'}]
    assert 'SECRET-CLIENT-TEXT' not in caplog.text
    assert 'SECRET-CLIENT-TEXT' not in json.dumps(results)
    assert SYNC_PATH not in caplog.text
