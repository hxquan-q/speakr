"""F2: delivery sync log suppression is scoped to ``send_documents``.

During a send the platform base URL/host, the sync path and the API key must
not appear in the log, even with root/httpx/httpcore logs at DEBUG.  Outside
the send (after importing this client and after a send), other httpx INFO
request logs must keep working: the module must not change the global
httpx/httpcore logger levels.
"""

import logging

import httpx
import pytest

from src.services.delivery_platform_client import SyncConfig, send_documents
from tests.delivery_sync_support import (
    API_KEY, SYNC_PATH, fake_platform, payload_for, saved_body,
)

SECRET = 'platform-body-secret-f2-log'

# httpx logs at INFO; httpcore uses these child loggers for HTTP/1.1 and
# HTTP/2 connections.  Setting them to DEBUG makes their full records
# observable so that a missing per-logger filter would leak the URL/path.
_HTTPX_LOGGERS = (
    'httpx', 'httpcore', 'httpcore.connection', 'httpcore.http11',
    'httpcore.http2', 'httpcore.proxy', 'httpcore.socks',
)


def _config(platform):
    return SyncConfig(enabled=True, base_url=platform.base_url,
                      api_key=API_KEY, timeout_seconds=30)


def _enable_debug_capture(caplog):
    caplog.set_level(logging.DEBUG)
    for name in _HTTPX_LOGGERS:
        caplog.set_level(logging.DEBUG, logger=name)


@pytest.mark.parametrize('outcome', ['success', 'failure'])
def test_send_documents_debug_logs_never_expose_platform_or_key(
        fake_platform, caplog, outcome):
    platform = fake_platform
    _enable_debug_capture(caplog)
    if outcome == 'success':
        platform.reply(200, saved_body(['transcript', 'summary']))
    else:
        platform.reply(500, {'success': False, 'error': SECRET,
                             'echo': API_KEY})
    ok, data, code = send_documents(_config(platform), payload_for())
    if outcome == 'success':
        assert (ok, code) == (True, None)
    else:
        assert (ok, code) == (False, 'delivery_sync_platform_error')

    text = caplog.text
    assert platform.base_url not in text
    assert '127.0.0.1' not in text
    assert f':{platform.port}' not in text
    assert SYNC_PATH not in text
    assert '/api/v1/recordings/files/sync' not in text
    assert API_KEY not in text
    assert 'Bearer' not in text
    assert SECRET not in text
    # The client's own failure log is still present with status and code.
    if outcome == 'failure':
        assert '500' in text
        assert 'delivery_sync_platform_error' in text


def test_other_httpx_info_logs_still_emitted_after_import_and_send(
        fake_platform, caplog):
    # Only the root level is raised: the httpx logger's own level is left as
    # the application/import left it.  A process-wide setLevel(WARNING) on
    # httpx therefore keeps its INFO request record out of this capture.
    caplog.set_level(logging.DEBUG)
    ok, data, code = send_documents(_config(fake_platform), payload_for())
    assert (ok, code) == (True, None)

    caplog.clear()
    transport = httpx.MockTransport(
        lambda request: httpx.Response(200, json={'status': 'ok'}))
    with httpx.Client(transport=transport) as client:
        response = client.get('http://other-service.example.test/health')
    assert response.status_code == 200

    messages = [record.getMessage() for record in caplog.records
                if record.name == 'httpx']
    assert any('http://other-service.example.test/health' in message
               for message in messages), (
        'an unrelated httpx INFO request log must still be emitted after '
        f'importing the client and sending; captured httpx records: {messages}')
