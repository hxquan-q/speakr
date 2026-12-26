"""Delivery platform HTTP client: config, request shape, response mapping,
type-defensive validation and secret-free logs (AC-2, AC-5, C1).

A real ThreadingHTTPServer on 127.0.0.1 answers the requests; nothing leaves
this host.
"""

import logging

import pytest

from src.services.delivery_platform_client import (
    SyncConfig, _normalized_base_url, load_config, send_documents,
)
from tests.delivery_sync_support import (
    API_KEY, SYNC_PATH, fake_platform, payload_for, saved_body,
)

SECRET = 'platform-body-secret-7781'


def _config(platform, *, timeout=30, api_key=API_KEY, base_url=None):
    return SyncConfig(enabled=True, base_url=base_url or platform.base_url,
                      api_key=api_key, timeout_seconds=timeout)


# ---------------------------------------------------------------------------
# load_config
# ---------------------------------------------------------------------------

def _clear_env(monkeypatch):
    for name in ('DELIVERY_PLATFORM_ENABLED', 'DELIVERY_PLATFORM_BASE_URL',
                 'DELIVERY_PLATFORM_API_KEY', 'DELIVERY_PLATFORM_API_KEY_FILE',
                 'DELIVERY_PLATFORM_TIMEOUT_SECONDS'):
        monkeypatch.delenv(name, raising=False)


def test_load_config_defaults(monkeypatch):
    _clear_env(monkeypatch)
    config = load_config()
    assert config.enabled is False
    assert config.base_url == ''
    assert config.api_key == ''
    assert config.timeout_seconds == 30
    assert config.config_error is None


@pytest.mark.parametrize('raw,expected', [
    ('true', True), ('1', True), ('yes', True), ('on', True), (' TRUE ', True),
    ('false', False), ('0', False), ('', False), ('no', False), ('off', False),
])
def test_enabled_flag_parsing(monkeypatch, raw, expected):
    _clear_env(monkeypatch)
    monkeypatch.setenv('DELIVERY_PLATFORM_ENABLED', raw)
    assert load_config().enabled is expected


@pytest.mark.parametrize('raw,expected', [
    ('1', 1), ('0', 1), ('-9', 1), ('120', 120), ('121', 120), ('99999', 120),
    ('45', 45), ('', 30), ('abc', 30), ('12.5', 30),
])
def test_timeout_is_clamped(monkeypatch, raw, expected):
    _clear_env(monkeypatch)
    monkeypatch.setenv('DELIVERY_PLATFORM_TIMEOUT_SECONDS', raw)
    assert load_config().timeout_seconds == expected


def test_config_valid_with_trailing_slash_and_configured_error_absent(monkeypatch):
    _clear_env(monkeypatch)
    monkeypatch.setenv('DELIVERY_PLATFORM_ENABLED', 'true')
    monkeypatch.setenv('DELIVERY_PLATFORM_BASE_URL', 'http://127.0.0.1:18080/')
    monkeypatch.setenv('DELIVERY_PLATFORM_API_KEY', API_KEY)
    config = load_config()
    assert config.enabled is True
    assert config.base_url == 'http://127.0.0.1:18080'
    assert config.api_key == API_KEY
    assert config.config_error is None


@pytest.mark.parametrize('missing', ['base', 'key', 'both'])
def test_enabled_but_incomplete_is_not_configured(monkeypatch, missing):
    _clear_env(monkeypatch)
    monkeypatch.setenv('DELIVERY_PLATFORM_ENABLED', 'true')
    if missing in ('base', 'both'):
        monkeypatch.setenv('DELIVERY_PLATFORM_BASE_URL', '')
    else:
        monkeypatch.setenv('DELIVERY_PLATFORM_BASE_URL', 'http://127.0.0.1:18080')
    if missing in ('key', 'both'):
        monkeypatch.setenv('DELIVERY_PLATFORM_API_KEY', '')
    else:
        monkeypatch.setenv('DELIVERY_PLATFORM_API_KEY', API_KEY)
    config = load_config()
    assert config.enabled is True
    assert config.config_error == 'delivery_sync_not_configured'
    # The error code never embeds the configured value.
    assert API_KEY not in (config.config_error or '')


@pytest.mark.parametrize('base', [
    'ftp://platform.example.test',
    'platform.example.test',
    'http://user:pass@platform.example.test',
    'http://user@platform.example.test',
    'http://platform.example.test/some/path',
    'http://platform.example.test?x=1',
    'http://platform.example.test#frag',
    'http://',
    'http:///nohost',
    'http://platform.example.test/\tx',
    '',
])
def test_invalid_base_url_is_not_configured(monkeypatch, base):
    _clear_env(monkeypatch)
    monkeypatch.setenv('DELIVERY_PLATFORM_ENABLED', 'true')
    monkeypatch.setenv('DELIVERY_PLATFORM_BASE_URL', base)
    monkeypatch.setenv('DELIVERY_PLATFORM_API_KEY', API_KEY)
    config = load_config()
    assert config.config_error == 'delivery_sync_not_configured', base


@pytest.mark.parametrize(
    'base',
    ['http://[::1]bad', 'http://exa\u00a0mple.test'],
    ids=['ipv6-devnet-with-garbage', 'host-with-nbsp'],
)
def test_malformed_host_base_url_is_not_configured(monkeypatch, base):
    """F5: malformed IPv6 authority and host containing NBSP are rejected."""
    _clear_env(monkeypatch)
    monkeypatch.setenv('DELIVERY_PLATFORM_ENABLED', 'true')
    monkeypatch.setenv('DELIVERY_PLATFORM_BASE_URL', base)
    monkeypatch.setenv('DELIVERY_PLATFORM_API_KEY', API_KEY)
    assert _normalized_base_url(base) == ''
    config = load_config()
    assert config.config_error == 'delivery_sync_not_configured'


def test_api_key_file_is_supported_and_env_wins(monkeypatch, tmp_path):
    _clear_env(monkeypatch)
    secret_file = tmp_path / 'delivery-key'
    secret_file.write_text('key-from-file\n', encoding='utf-8')
    monkeypatch.setenv('DELIVERY_PLATFORM_ENABLED', 'true')
    monkeypatch.setenv('DELIVERY_PLATFORM_BASE_URL', 'http://127.0.0.1:18080')
    monkeypatch.setenv('DELIVERY_PLATFORM_API_KEY_FILE', str(secret_file))
    assert load_config().api_key == 'key-from-file'
    monkeypatch.setenv('DELIVERY_PLATFORM_API_KEY', 'key-from-env')
    assert load_config().api_key == 'key-from-env'


def test_config_is_read_on_every_call(monkeypatch):
    _clear_env(monkeypatch)
    assert load_config().enabled is False
    monkeypatch.setenv('DELIVERY_PLATFORM_ENABLED', 'true')
    monkeypatch.setenv('DELIVERY_PLATFORM_BASE_URL', 'http://127.0.0.1:18080')
    monkeypatch.setenv('DELIVERY_PLATFORM_API_KEY', API_KEY)
    assert load_config().enabled is True


# ---------------------------------------------------------------------------
# Request shape and success
# ---------------------------------------------------------------------------

def test_request_shape_bearer_utf8_and_parsed_saved_documents(fake_platform):
    platform = fake_platform
    payload = payload_for(kinds=('transcript', 'summary'), title='会议标题-中文')
    ok, data, code = send_documents(_config(platform), payload)
    assert (ok, code) == (True, None)
    assert data == {'documents': [
        {'kind': 'transcript', 'status': 'saved'},
        {'kind': 'summary', 'status': 'saved'}]}
    requests = platform.received()
    assert len(requests) == 1
    req = requests[0]
    assert req['method'] == 'POST'
    assert req['path'] == SYNC_PATH
    assert req['path'] == '/api/v1/recordings/files/sync'
    assert req['headers'].get('Authorization') == f'Bearer {API_KEY}'
    assert req['headers'].get('Content-Type') == 'application/json; charset=utf-8'
    # UTF-8 JSON with ensure_ascii=False: the Chinese text is in the raw bytes.
    assert '会议标题-中文'.encode('utf-8') in req['raw']
    assert b'\\u4f1a' not in req['raw']
    assert req['json'] == payload
    assert payload['source'] == 'speakr'
    # The normalized result drops platform keys/error_code.
    assert data['documents'] == [{'kind': 'transcript', 'status': 'saved'},
                                 {'kind': 'summary', 'status': 'saved'}]


def test_single_document_payload(fake_platform):
    platform = fake_platform
    payload = payload_for(kinds=('transcript',))
    ok, data, code = send_documents(_config(platform), payload)
    assert (ok, code) == (True, None)
    assert data['documents'] == [{'kind': 'transcript', 'status': 'saved'}]
    assert platform.received()[0]['json']['documents'] == payload['documents']


def test_one_document_failed_keeps_normalized_documents(fake_platform):
    platform = fake_platform
    platform.reply(200, {'success': True, 'data': {'documents': [
        {'kind': 'transcript', 'key': 'docs/a.md', 'status': 'saved', 'error_code': None},
        {'kind': 'summary', 'key': 'docs/b.md', 'status': 'failed',
         'error_code': 'OSS_WRITE_FAILED', 'message': SECRET},
    ]}})
    payload = payload_for(kinds=('transcript', 'summary'))
    ok, data, code = send_documents(_config(platform), payload)
    assert (ok, code) == (False, 'delivery_sync_document_failed')
    assert data == {'documents': [
        {'kind': 'transcript', 'status': 'saved'},
        {'kind': 'summary', 'status': 'failed'}]}
    assert SECRET not in repr(data)


def test_no_automatic_retry_on_failure(fake_platform):
    platform = fake_platform
    platform.reply(500, {'error': 'boom'})
    ok, data, code = send_documents(_config(platform), payload_for())
    assert (ok, data, code) == (False, None, 'delivery_sync_platform_error')
    assert len(platform.received()) == 1, 'a failed request must not be retried'


# ---------------------------------------------------------------------------
# HTTP status and transport mapping
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('status,expected', [
    (401, 'delivery_sync_auth_failed'),
    (403, 'delivery_sync_auth_failed'),
    (400, 'delivery_sync_platform_rejected'),
    (413, 'delivery_sync_platform_rejected'),
    (422, 'delivery_sync_platform_rejected'),
    (429, 'delivery_sync_platform_rejected'),
    (500, 'delivery_sync_platform_error'),
    (502, 'delivery_sync_platform_error'),
    (503, 'delivery_sync_platform_error'),
])
def test_status_mapping(fake_platform, status, expected):
    platform = fake_platform
    platform.reply(status, {'error': SECRET, 'detail': 'should not leak'})
    ok, data, code = send_documents(_config(platform), payload_for())
    assert (ok, data, code) == (False, None, expected)
    assert SECRET not in repr((ok, data, code))


@pytest.mark.parametrize('status', [301, 302, 303, 307, 308])
def test_redirects_are_not_followed(fake_platform, status):
    platform = fake_platform
    platform.reply(status, b'', headers={
        'Location': f'http://127.0.0.1:{platform.port}/somewhere-else'})
    ok, data, code = send_documents(_config(platform), payload_for())
    assert (ok, data, code) == (False, None, 'delivery_sync_platform_error')
    requests = platform.received()
    assert len(requests) == 1
    assert requests[0]['path'] == SYNC_PATH, 'the redirect target must not be requested'


def test_non_json_2xx_is_platform_error(fake_platform):
    platform = fake_platform
    platform.reply(200, b'<html>login page</html>',
                   headers={'Content-Type': 'text/html; charset=utf-8'})
    ok, data, code = send_documents(_config(platform), payload_for())
    assert (ok, data, code) == (False, None, 'delivery_sync_platform_error')


def test_timeout_maps_to_timeout_code(fake_platform):
    platform = fake_platform
    platform.reply(200, saved_body(['transcript']), delay=2.0)
    ok, data, code = send_documents(_config(platform, timeout=1),
                                    payload_for(kinds=('transcript',)))
    assert (ok, data, code) == (False, None, 'delivery_sync_timeout')


def test_connection_failure_maps_to_connection_failed(fake_platform):
    platform = fake_platform
    platform.drop_connections()
    ok, data, code = send_documents(_config(platform, timeout=5), payload_for())
    assert (ok, data, code) == (False, None, 'delivery_sync_connection_failed')


# ---------------------------------------------------------------------------
# Response contract and type anomalies
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('body', [
    b'null',
    [],
    'ok',
    42,
    {},
    {'success': False, 'data': {'documents': [
        {'kind': 'transcript', 'status': 'saved'}]}},
    {'success': 'true', 'data': {'documents': [
        {'kind': 'transcript', 'status': 'saved'}]}},
    {'success': 1, 'data': {'documents': [{'kind': 'transcript', 'status': 'saved'}]}},
    {'success': True},
    {'success': True, 'data': []},
    {'success': True, 'data': {'documents': None}},
    {'success': True, 'data': {'documents': {}}},
    {'success': True, 'data': {'documents': 'yes'}},
    {'success': True, 'data': {'documents': []}},
    {'success': True, 'data': {'documents': [{'kind': 'transcript', 'status': 'saved'}]}},
    {'success': True, 'data': {'documents': [
        {'kind': 'transcript', 'status': 'saved'},
        {'kind': 'summary', 'status': 'saved'},
        {'kind': 'summary', 'status': 'saved'}]}},
    {'success': True, 'data': {'documents': [
        {'kind': 'transcript', 'status': 'saved'},
        {'kind': 'summary', 'status': 'unknown'}]}},
    {'success': True, 'data': {'documents': [
        {'kind': 'notes', 'status': 'saved'},
        {'kind': 'summary', 'status': 'saved'}]}},
    {'success': True, 'data': {'documents': [
        {'kind': 'transcript', 'status': 'saved'},
        {'kind': 'transcript', 'status': 'saved'}]}},
], ids=lambda b: repr(b)[:60])
def test_invalid_response_contract_is_platform_error(fake_platform, body):
    platform = fake_platform
    platform.reply(200, body)
    ok, data, code = send_documents(_config(platform),
                                    payload_for(kinds=('transcript', 'summary')))
    assert (ok, data, code) == (False, None, 'delivery_sync_platform_error')


def test_reordered_response_documents_are_accepted():
    """The contract matches documents by kind; response order is not material."""
    from tests.delivery_sync_support import FakePlatform
    platform = FakePlatform()
    try:
        platform.reply(200, {'success': True, 'data': {'documents': [
            {'kind': 'summary', 'status': 'saved'},
            {'kind': 'transcript', 'status': 'saved'}]}})
        ok, data, code = send_documents(_config(platform),
                                        payload_for(kinds=('transcript', 'summary')))
        assert (ok, code) == (True, None)
        assert {doc['kind'] for doc in data['documents']} == {'transcript', 'summary'}
        assert all(doc['status'] == 'saved' for doc in data['documents'])
    finally:
        platform.close()


@pytest.mark.parametrize('documents', [
    ['not-a-dict'],
    [None],
    [5],
    [[{'kind': 'transcript', 'status': 'saved'}]],
    [{'kind': ['transcript'], 'status': 'saved'}, {'kind': 'summary', 'status': 'saved'}],
    [{'kind': {'k': 'transcript'}, 'status': 'saved'}, {'kind': 'summary', 'status': 'saved'}],
    [{'kind': 1, 'status': 'saved'}, {'kind': 'summary', 'status': 'saved'}],
    [{'kind': 'transcript', 'status': ['saved']}, {'kind': 'summary', 'status': 'saved'}],
    [{'kind': 'transcript', 'status': {'s': 'saved'}}, {'kind': 'summary', 'status': 'saved'}],
    [{'kind': 'transcript', 'status': 1}, {'kind': 'summary', 'status': 'saved'}],
    [{'kind': 'transcript', 'status': None}, {'kind': 'summary', 'status': 'saved'}],
], ids=lambda d: repr(d)[:60])
def test_anomalous_document_types_are_platform_error_not_exception(fake_platform, documents):
    platform = fake_platform
    platform.reply(200, {'success': True, 'data': {'documents': documents}})
    ok, data, code = send_documents(_config(platform),
                                    payload_for(kinds=('transcript', 'summary')))
    assert (ok, data, code) == (False, None, 'delivery_sync_platform_error')


@pytest.mark.parametrize('documents', [
    ['not-a-dict', {'kind': 'summary', 'filename': 's.md', 'content_md': 'x'}],
    [{'kind': ['transcript'], 'filename': 't.md', 'content_md': 'x'},
     {'kind': 'summary', 'filename': 's.md', 'content_md': 'x'}],
    [{'kind': {'a': 1}, 'filename': 't.md', 'content_md': 'x'},
     {'kind': 'summary', 'filename': 's.md', 'content_md': 'x'}],
    [{'kind': 7, 'filename': 't.md', 'content_md': 'x'},
     {'kind': 'summary', 'filename': 's.md', 'content_md': 'x'}],
])
def test_anomalous_payload_kinds_are_platform_error_not_exception(fake_platform, documents):
    platform = fake_platform
    payload = payload_for()
    payload['documents'] = documents
    platform.reply(200, saved_body(['transcript', 'summary']))
    ok, data, code = send_documents(_config(platform), payload)
    assert (ok, data, code) == (False, None, 'delivery_sync_platform_error')


# ---------------------------------------------------------------------------
# Logs and C1: secrets, URL, bodies never reach the logs
# ---------------------------------------------------------------------------

def test_logs_never_contain_key_url_or_bodies(fake_platform, caplog):
    platform = fake_platform
    caplog.set_level(logging.DEBUG)
    platform.reply(500, {'error': f'platform said {SECRET}', 'echo': API_KEY})
    ok, data, code = send_documents(_config(platform), payload_for(title='秘密标题XYZ'))
    assert (ok, code) == (False, 'delivery_sync_platform_error')
    text = caplog.text
    assert API_KEY not in text
    assert 'Bearer' not in text
    assert '127.0.0.1' not in text
    assert '/api/v1/recordings/files/sync' not in text
    assert '秘密标题XYZ' not in text
    assert SECRET not in text
    # The log still names the status and the stable code.
    assert '500' in text and 'delivery_sync_platform_error' in text


def test_auth_failure_log_does_not_leak_key(fake_platform, caplog):
    platform = fake_platform
    caplog.set_level(logging.DEBUG)
    platform.reply(401, {'error': f'auth failed for {API_KEY}'})
    ok, data, code = send_documents(_config(platform), payload_for())
    assert (ok, code) == (False, 'delivery_sync_auth_failed')
    assert API_KEY not in caplog.text
    assert '127.0.0.1' not in caplog.text
    assert '401' in caplog.text


def test_timeout_log_does_not_leak_url_or_key(fake_platform, caplog):
    platform = fake_platform
    caplog.set_level(logging.DEBUG)
    platform.reply(200, saved_body(['transcript']), delay=2.0)
    ok, data, code = send_documents(_config(platform, timeout=1),
                                    payload_for(kinds=('transcript',)))
    assert (ok, code) == (False, 'delivery_sync_timeout')
    assert API_KEY not in caplog.text
    assert '127.0.0.1' not in caplog.text
    assert 'ReadTimeout' in caplog.text or 'Timeout' in caplog.text


def test_connection_failure_log_does_not_leak_url_or_key(fake_platform, caplog):
    platform = fake_platform
    caplog.set_level(logging.DEBUG)
    platform.drop_connections()
    ok, data, code = send_documents(_config(platform, timeout=5), payload_for())
    assert (ok, code) == (False, 'delivery_sync_connection_failed')
    assert API_KEY not in caplog.text
    assert '127.0.0.1' not in caplog.text
    assert caplog.text.strip(), 'the failure must still be logged with its class name'
