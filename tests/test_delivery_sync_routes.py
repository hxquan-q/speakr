"""POST /admin/delivery-sync/send and the home-shell entry buttons
(AC-1, AC-2, AC-5, AC-6; storage-write version of the 2026-12-26 change).

Every request is made through a fresh LoginClient (which drops flask-login's
per-context cached user) and a fake S3 backend.  CSRF is off for the module
except in the dedicated CSRF test, which restores the setting.
"""

import json
import logging
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.api import delivery_sync as delivery_sync_api  # noqa: F401
from src.app import app
from src.services import delivery_sync as delivery_sync_service
from src.utils.localization import api_error
from tests.delivery_sync_support import (
    BUCKET, FakeDocsBackend, docs_backend, ds_world, point_storage_at,
    set_delivery_env,
)
from tests.oss_import_support import client_for, make_env

SEND = '/admin/delivery-sync/send'
ROOT = Path(__file__).resolve().parent.parent
ZH = json.loads((ROOT / 'static' / 'locales' / 'zh.json').read_text(encoding='utf-8'))
app.config['WTF_CSRF_ENABLED'] = False


@pytest.fixture
def api_env(docs_backend, ds_world):
    from src.services import audit as audit_service
    from tests.audit_log_support import reset_audit_settings
    reset_audit_settings()
    assert audit_service.flush(timeout=15)
    return docs_backend


def _puts(api_env):
    return [call['Key'] for call in api_env.client.calls]


# ---------------------------------------------------------------------------
# Authentication, permission, CSRF
# ---------------------------------------------------------------------------

def test_anonymous_is_rejected(ds_world):
    r = app.test_client().post(SEND, json={'recording_ids': [1]})
    assert r.status_code in (301, 302, 401), r.status_code


def test_non_admin_gets_403_admin_required(ds_world):
    w = ds_world
    r = client_for(w.normal).post(SEND, json={'recording_ids': [1]})
    assert r.status_code == 403
    assert r.get_json()['code'] == 'admin_required'


def test_csrf_enabled_post_without_token_rejected_and_with_token_succeeds(
        api_env, ds_world):
    w = ds_world
    rec = w.recording()
    previous = app.config.get('WTF_CSRF_ENABLED')
    app.config['WTF_CSRF_ENABLED'] = True
    try:
        c = client_for(w.admin)
        r = c.post(SEND, json={'recording_ids': [rec.id]})
        assert r.status_code == 400
        assert 'csrf' in r.get_data(as_text=True).lower()
        assert api_env.client.calls == []
        token = c.get('/api/csrf-token').get_json()['csrf_token']
        r = c.post(SEND, json={'recording_ids': [rec.id]},
                   headers={'X-CSRFToken': token})
        assert r.status_code == 200, r.get_data(as_text=True)[:300]
        assert r.get_json()['results'][0]['ok'] is True
        assert len(api_env.client.calls) == 2
    finally:
        app.config['WTF_CSRF_ENABLED'] = previous


# ---------------------------------------------------------------------------
# Body validation
# ---------------------------------------------------------------------------

BAD_BODIES = [
    pytest.param({'data': '', 'content_type': 'application/json'}, id='no-body'),
    pytest.param({'data': '{}', 'content_type': 'text/plain'}, id='non-json-type'),
    pytest.param({'data': '{bad', 'content_type': 'application/json'}, id='bad-json'),
    pytest.param({'json': [1, 2]}, id='list-body'),
    pytest.param({'json': 'recording'}, id='string-body'),
    pytest.param({'json': 5}, id='number-body'),
    pytest.param({'json': None}, id='null-body'),
    pytest.param({'json': {}}, id='missing-field'),
    pytest.param({'json': {'recording_ids': None}}, id='null-ids'),
    pytest.param({'json': {'recording_ids': '1'}}, id='string-ids'),
    pytest.param({'json': {'recording_ids': {}}}, id='dict-ids'),
    pytest.param({'json': {'recording_ids': []}}, id='empty-ids'),
    pytest.param({'json': {'recording_ids': [1, '2']}}, id='string-item'),
    pytest.param({'json': {'recording_ids': [1, 0]}}, id='zero-item'),
    pytest.param({'json': {'recording_ids': [1, -5]}}, id='negative-item'),
    pytest.param({'json': {'recording_ids': [1, 2.0]}}, id='float-item'),
    pytest.param({'json': {'recording_ids': [True]}}, id='bool-item'),
    pytest.param({'json': {'recording_ids': [None]}}, id='null-item'),
    pytest.param({'json': {'recording_ids': [[1]]}}, id='nested-item'),
    pytest.param({'json': {'recording_ids': [2 ** 31]}}, id='too-big-id'),
]


@pytest.mark.parametrize('kwargs', BAD_BODIES)
def test_invalid_body_is_400_invalid_ids(api_env, ds_world, kwargs):
    w = ds_world
    r = client_for(w.admin).post(SEND, **kwargs)
    assert r.status_code == 400, (kwargs, r.get_data(as_text=True)[:200])
    body = r.get_json()
    assert body['code'] == 'delivery_sync_invalid_ids'
    assert isinstance(body['error'], str) and body['error']
    assert api_env.client.calls == []


def test_more_than_50_ids_is_400_too_many_with_max(api_env, ds_world):
    w = ds_world
    r = client_for(w.admin).post(SEND, json={'recording_ids': list(range(1, 52))})
    assert r.status_code == 400
    body = r.get_json()
    assert body['code'] == 'delivery_sync_too_many_ids'
    assert '50' in body['error']
    assert api_env.client.calls == []


def test_exactly_50_ids_is_allowed(api_env, ds_world):
    w = ds_world
    ids = list(range(10000000, 10000050))
    r = client_for(w.admin).post(SEND, json={'recording_ids': ids})
    assert r.status_code == 200, r.get_data(as_text=True)[:300]
    results = r.get_json()['results']
    assert len(results) == 50
    assert [x['recording_id'] for x in results] == ids
    assert all(x['code'] == 'delivery_sync_recording_not_found' for x in results)
    assert api_env.client.calls == []


# ---------------------------------------------------------------------------
# Feature switch / storage backend (HTTP 503)
# ---------------------------------------------------------------------------

def test_disabled_returns_503_and_leaks_nothing(api_env, ds_world, monkeypatch):
    w = ds_world
    rec = w.recording()
    set_delivery_env(monkeypatch, enabled=False)
    monkeypatch.setenv('DELIVERY_PLATFORM_API_KEY', 'old-key-not-real')
    r = client_for(w.admin).post(SEND, json={'recording_ids': [rec.id]})
    assert r.status_code == 503
    body = r.get_json()
    assert body['code'] == 'delivery_sync_disabled' and body['error']
    raw = r.get_data(as_text=True)
    assert 'old-key-not-real' not in raw and BUCKET not in raw
    assert api_env.client.calls == []


@pytest.mark.parametrize('s3', [
    None, SimpleNamespace(bucket=''), SimpleNamespace(), object(),
], ids=['none', 'empty-bucket', 'no-bucket-attr', 'plain-object'])
def test_not_configured_returns_503_and_leaks_nothing(api_env, ds_world, monkeypatch, s3):
    w = ds_world
    rec = w.recording()
    point_storage_at(monkeypatch, s3)
    monkeypatch.setenv('DELIVERY_PLATFORM_API_KEY', 'old-key-not-real')
    r = client_for(w.admin).post(SEND, json={'recording_ids': [rec.id]})
    assert r.status_code == 503
    body = r.get_json()
    assert body['code'] == 'delivery_sync_not_configured' and body['error']
    raw = r.get_data(as_text=True)
    assert 'old-key-not-real' not in raw and BUCKET not in raw
    assert api_env.client.calls == []


# ---------------------------------------------------------------------------
# 200 results shape, ordering, localization and no leaks
# ---------------------------------------------------------------------------

def test_results_shape_ordering_localized_errors_and_no_leaks(api_env, ds_world):
    w = ds_world
    ok = w.recording(title='秘密标题-不应出现在响应', participants='张三秘密',
                     transcription='秘密原文-不应出现在响应', summary='秘密摘要-不应出现在响应')
    w.ledger(ok, 'recordings/dev/2026-12-24/secret-key.wav')
    doc_failed = w.recording(title='文档失败')
    empty = w.recording(transcription=None, summary=None)
    other = w.recording(owner=w.other_admin, title='别人的录音')
    write_failed = w.recording(title='写入失败')

    def fail(**kwargs):
        key = kwargs['Key']
        if f'r{doc_failed.id}-' in key and key.endswith('_摘要.md'):
            return OSError('storage explosion secret body')
        if f'r{write_failed.id}-' in key:
            return OSError('storage explosion secret body')
        return None

    api_env.client.fail = fail
    ids = [ok.id, doc_failed.id, empty.id, other.id, write_failed.id]
    r = client_for(w.admin).post(SEND, json={'recording_ids': ids})
    assert r.status_code == 200, r.get_data(as_text=True)[:400]
    results = r.get_json()['results']
    assert [x['recording_id'] for x in results] == ids
    assert [x['ok'] for x in results] == [True, False, False, False, False]

    first = results[0]
    assert first['documents'] == [
        {'kind': 'transcript', 'status': 'saved'}, {'kind': 'summary', 'status': 'saved'}]
    assert 'code' not in first and 'error' not in first

    failed_codes = [x['code'] for x in results[1:]]
    assert failed_codes == ['delivery_sync_document_failed', 'delivery_sync_no_content',
                            'delivery_sync_recording_not_found', 'delivery_sync_document_failed']
    for result, code in zip(results[1:], failed_codes):
        assert result['error'] == api_error(code)['error']
        assert result['error'] != code
    assert results[1]['documents'] == [
        {'kind': 'transcript', 'status': 'saved'}, {'kind': 'summary', 'status': 'failed'}]
    assert results[4]['documents'] == [
        {'kind': 'transcript', 'status': 'failed'}, {'kind': 'summary', 'status': 'failed'}]

    raw = r.get_data(as_text=True)
    for secret in ('秘密标题-不应出现在响应', '张三秘密', '秘密原文-不应出现在响应',
                   '秘密摘要-不应出现在响应', 'secret-key.wav', BUCKET,
                   'storage explosion secret body', 'recordings-docs/'):
        assert secret not in raw, secret
    assert len(api_env.client.calls) == 6  # ok 2 + doc_failed 2 attempted + write_failed 2 attempted


def test_repeated_send_returns_ok_true_with_unchanged_documents(api_env, ds_world):
    w = ds_world
    rec = w.recording()
    first = client_for(w.admin).post(SEND, json={'recording_ids': [rec.id]})
    assert first.status_code == 200, first.get_data(as_text=True)[:300]
    first_result = first.get_json()['results'][0]
    assert first_result['ok'] is True
    assert first_result['documents'] == [
        {'kind': 'transcript', 'status': 'saved'},
        {'kind': 'summary', 'status': 'saved'},
    ]
    assert len(api_env.client.calls) == 2

    second = client_for(w.admin).post(SEND, json={'recording_ids': [rec.id]})
    assert second.status_code == 200, second.get_data(as_text=True)[:300]
    second_result = second.get_json()['results'][0]
    assert second_result['ok'] is True
    assert second_result['documents'] == [
        {'kind': 'transcript', 'status': 'unchanged'},
        {'kind': 'summary', 'status': 'unchanged'},
    ]
    assert 'code' not in second_result and 'error' not in second_result
    assert len(api_env.client.calls) == 2
    raw = second.get_data(as_text=True)
    assert 'recordings-docs/' not in raw and BUCKET not in raw


def test_item_errors_are_localized_in_the_users_language(api_env, ds_world):
    w = ds_world
    w.admin.ui_language = 'zh'
    from src.database import db
    db.session.commit()
    rec = w.recording()
    api_env.client.fail = lambda **kwargs: OSError('boom')
    r = client_for(w.admin).post(SEND, json={'recording_ids': [rec.id]})
    assert r.status_code == 200
    result = r.get_json()['results'][0]
    assert result['code'] == 'delivery_sync_document_failed'
    assert result['error'] == ZH['server']['apiError']['delivery_sync_document_failed']
    # Top-level errors are localized too ({{max}} placeholder rendered).
    r = client_for(w.admin).post(SEND, json={'recording_ids': list(range(1, 52))})
    assert r.status_code == 400
    expected = ZH['server']['apiError']['delivery_sync_too_many_ids'].replace('{{max}}', '50')
    assert r.get_json()['error'] == expected


@pytest.mark.parametrize('code', [
    'delivery_sync_disabled', 'delivery_sync_not_configured', 'delivery_sync_invalid_ids',
    'delivery_sync_too_many_ids', 'delivery_sync_recording_not_found',
    'delivery_sync_no_content', 'delivery_sync_document_failed', 'delivery_sync_failed',
])
def test_every_stable_code_is_mapped_to_a_localized_message(api_env, ds_world, monkeypatch, code):
    w = ds_world
    extra = {'max': 50} if code == 'delivery_sync_too_many_ids' else {}
    monkeypatch.setattr(delivery_sync_service, 'sync_recordings',
                        lambda user, ids: ([{'recording_id': ids[0], 'ok': False,
                                             'code': code, **extra}], None))
    r = client_for(w.admin).post(SEND, json={'recording_ids': [1]})
    assert r.status_code == 200
    result = r.get_json()['results'][0]
    assert result['code'] == code
    expected = (api_error(code, max=50)['error']
                if code == 'delivery_sync_too_many_ids' else api_error(code)['error'])
    assert result['error'] == expected


def test_unexpected_exception_is_500_ref_without_exception_text(api_env, ds_world, monkeypatch, caplog):
    w = ds_world
    boom = 'SECRET-ROUTE-EXCEPTION do-not-log-body'

    def explode(user, ids):
        raise RuntimeError(boom)

    monkeypatch.setattr(delivery_sync_service, 'sync_recordings', explode)
    caplog.set_level(logging.DEBUG)
    r = client_for(w.admin).post(SEND, json={'recording_ids': [1]})
    assert r.status_code == 500
    body = r.get_json()
    assert body['code'] == 'unexpected_error_ref' and body.get('error_id')
    raw = r.get_data(as_text=True)
    assert boom not in raw and 'RuntimeError' not in raw
    assert boom not in caplog.text
    assert 'RuntimeError' in caplog.text


# ---------------------------------------------------------------------------
# Entry button visibility (AC-1)
# ---------------------------------------------------------------------------

OPEN = 'data-delivery-sync-open'
BULK = 'data-delivery-sync-bulk'
INDEX_ROUTES = ('/', '/recordings/1', '/label/anything')


def _buttons(html, attr):
    return re.findall(r'<button[^>]*' + re.escape(attr) + r'[^>]*>', html)


def _enable_both(monkeypatch, *, delivery_enabled=True, storage_available=True):
    make_env(monkeypatch)
    set_delivery_env(monkeypatch, enabled=delivery_enabled)
    point_storage_at(monkeypatch, FakeDocsBackend() if storage_available else None)


@pytest.mark.parametrize('path', INDEX_ROUTES)
def test_buttons_shown_for_admin_on_index_routes(ds_world, monkeypatch, path):
    _enable_both(monkeypatch)
    r = client_for(ds_world.admin).get(path)
    assert r.status_code == 200, (path, r.status_code)
    html = r.get_data(as_text=True)
    open_tags = _buttons(html, OPEN)
    bulk_tags = _buttons(html, BULK)
    assert len(open_tags) == 1, path
    assert len(bulk_tags) == 1, path
    assert 'openDeliverySyncModal([selectedRecording])' in open_tags[0]
    assert 'selectedRecording.incognito' in open_tags[0]
    assert 'openDeliverySyncModal(selectedRecordings)' in bulk_tags[0]
    for tag in (open_tags[0], bulk_tags[0]):
        assert 'deliverySync.action' in tag
        assert 'aria-label' in tag and 'title' in tag
    assert 'fa-paper-plane' in html
    assert 'data-delivery-sync-modal' in html, 'the modal must be included on the index'


@pytest.mark.parametrize('path', INDEX_ROUTES)
def test_buttons_hidden_for_non_admin(ds_world, monkeypatch, path):
    _enable_both(monkeypatch)
    r = client_for(ds_world.normal).get(path)
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert OPEN not in html and BULK not in html, path


@pytest.mark.parametrize('path', INDEX_ROUTES)
def test_buttons_hidden_when_feature_disabled(ds_world, monkeypatch, path):
    _enable_both(monkeypatch, delivery_enabled=False)
    html = client_for(ds_world.admin).get(path).get_data(as_text=True)
    assert OPEN not in html and BULK not in html, path


@pytest.mark.parametrize('path', ('/', '/recordings/1'))
def test_buttons_still_shown_when_enabled_but_not_configured(ds_world, monkeypatch, path):
    _enable_both(monkeypatch, storage_available=False)
    r = client_for(ds_world.admin).get(path)
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert OPEN in html and BULK in html, path


def test_index_includes_duplicate_result_markers(ds_world, monkeypatch):
    _enable_both(monkeypatch)
    html = client_for(ds_world.admin).get('/').get_data(as_text=True)
    for marker in ('data-delivery-sync-duplicate-hint',
                   'data-delivery-sync-duplicate-count',
                   'deliverySync.duplicateHint',
                   'deliverySync.duplicateCount'):
        assert marker in html, marker


def test_shared_pages_never_render_the_buttons(ds_world, monkeypatch):
    _enable_both(monkeypatch)
    admin = client_for(ds_world.admin)
    for path in ('/account', '/admin'):
        r = admin.get(path)
        assert r.status_code == 200, (path, r.status_code)
        html = r.get_data(as_text=True)
        assert OPEN not in html and BULK not in html, path
    normal = client_for(ds_world.normal)
    html = normal.get('/account').get_data(as_text=True)
    assert OPEN not in html and BULK not in html


def test_anonymous_home_has_no_buttons(ds_world, monkeypatch):
    _enable_both(monkeypatch)
    r = app.test_client().get('/')
    assert r.status_code in (200, 302)
    if r.status_code == 200:
        html = r.get_data(as_text=True)
        assert OPEN not in html and BULK not in html


def test_existing_oss_import_buttons_are_not_broken(ds_world, monkeypatch):
    _enable_both(monkeypatch)
    html = client_for(ds_world.admin).get('/').get_data(as_text=True)
    assert 'data-oss-import-open' in html, 'the existing OSS import entry must remain'
    assert 'data-oss-import-modal' in html
    assert OPEN in html and BULK in html
    assert 'data-delivery-sync-modal' in html
