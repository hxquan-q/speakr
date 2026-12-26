"""HTTP client for the delivery platform's recording document sync endpoint.

Configuration is read from the environment on every call.  Every failure is
a stable code: the platform response body, exception text, request headers,
API key and base URL never enter a log line, an error message or a response.
"""

import contextvars
import json
import logging
import os
from dataclasses import dataclass

import httpx

from src.utils.secret_env import secret_from_env

logger = logging.getLogger(__name__)

# httpx logs every request URL at INFO and httpcore logs connection details
# at DEBUG.  The base URL, sync path and request headers must not reach the
# log while a sync request runs, so a send-scoped filter drops those records
# instead of lowering the logger levels process-wide.
_SUPPRESS_HTTP_LOGS = contextvars.ContextVar('delivery_sync_suppress_http_logs', default=False)
_HTTP_LOGGERS = (
    'httpx', 'httpcore', 'httpcore.connection', 'httpcore.http11',
    'httpcore.http2', 'httpcore.proxy', 'httpcore.socks',
)


class _SuppressDuringSend(logging.Filter):
    """Drop httpx/httpcore records emitted by the current sync send."""

    marker = 'delivery_sync_suppress'

    def filter(self, record):
        return not _SUPPRESS_HTTP_LOGS.get()


def _install_log_filters():
    """Attach the send-scoped filter once to every logger that can emit."""
    for name in _HTTP_LOGGERS:
        target = logging.getLogger(name)
        already = any(getattr(item, 'marker', None) == _SuppressDuringSend.marker
                      for item in target.filters)
        if not already:
            target.addFilter(_SuppressDuringSend())


_install_log_filters()

SYNC_PATH = '/api/v1/recordings/files/sync'
DEFAULT_TIMEOUT_SECONDS = 30
MIN_TIMEOUT_SECONDS = 1
MAX_TIMEOUT_SECONDS = 120
_ENABLED_TRUE = frozenset({'1', 'true', 'yes', 'on'})
_KINDS = frozenset({'transcript', 'summary'})
_STATUSES = frozenset({'saved', 'failed'})


@dataclass(frozen=True)
class SyncConfig:
    enabled: bool
    base_url: str
    api_key: str
    timeout_seconds: int
    config_error: str = None


def _parse_enabled():
    raw = os.environ.get('DELIVERY_PLATFORM_ENABLED', 'false')
    return raw.strip().lower() in _ENABLED_TRUE


def _parse_timeout():
    raw = os.environ.get('DELIVERY_PLATFORM_TIMEOUT_SECONDS', '').strip()
    try:
        value = int(raw) if raw else DEFAULT_TIMEOUT_SECONDS
    except ValueError:
        value = DEFAULT_TIMEOUT_SECONDS
    return max(MIN_TIMEOUT_SECONDS, min(MAX_TIMEOUT_SECONDS, value))


def _normalized_base_url(raw):
    """The base URL without a trailing slash, or '' when it is not usable."""
    value = (raw or '').strip()
    if not value or any(
            ch.isspace() or ord(ch) <= 0x20 or ord(ch) == 0x7f for ch in value):
        return ''
    try:
        url = httpx.URL(value)
        port = url.port
    except (httpx.InvalidURL, ValueError):
        return ''
    if url.scheme not in ('http', 'https'):
        return ''
    if not url.host or url.userinfo:
        return ''
    if port is not None and not 1 <= port <= 65535:
        return ''
    if url.query or url.fragment or '?' in value or '#' in value:
        return ''
    if url.path not in ('', '/'):
        return ''
    return str(url).rstrip('/')


def load_config():
    """Read the DELIVERY_PLATFORM_* environment variables."""
    enabled = _parse_enabled()
    base_url = _normalized_base_url(os.environ.get('DELIVERY_PLATFORM_BASE_URL', ''))
    api_key = (secret_from_env('DELIVERY_PLATFORM_API_KEY', '') or '').strip()
    config_error = None
    if enabled and (not base_url or not api_key):
        config_error = 'delivery_sync_not_configured'
    return SyncConfig(enabled=enabled, base_url=base_url, api_key=api_key,
                      timeout_seconds=_parse_timeout(), config_error=config_error)


def _post(url, headers, content, timeout_seconds):
    with httpx.Client(timeout=httpx.Timeout(timeout_seconds),
                      follow_redirects=False, trust_env=False) as client:
        return client.post(url, headers=headers, content=content)


def send_documents(config, payload):
    """POST one recording's payload to the platform.

    Returns ``(ok, data, error_code)``.  On success ``data`` holds the
    normalized ``{'documents': [{'kind', 'status'}]}``; with a failed
    document it holds the same documents alongside the error code.
    """
    url = config.base_url + SYNC_PATH
    headers = {
        'Authorization': f'Bearer {config.api_key}',
        'Content-Type': 'application/json; charset=utf-8',
    }
    content = json.dumps(payload, ensure_ascii=False).encode('utf-8')
    token = _SUPPRESS_HTTP_LOGS.set(True)
    try:
        try:
            response = _post(url, headers, content, config.timeout_seconds)
        except httpx.TimeoutException as exc:
            logger.warning('Delivery sync timed out: %s', type(exc).__name__)
            return False, None, 'delivery_sync_timeout'
        except httpx.HTTPError as exc:
            logger.warning('Delivery sync connection failed: %s', type(exc).__name__)
            return False, None, 'delivery_sync_connection_failed'
    finally:
        _SUPPRESS_HTTP_LOGS.reset(token)
    return _interpret_response(response, payload)


def _interpret_response(response, payload):
    status = response.status_code
    if status in (401, 403):
        logger.warning('Delivery sync failed: HTTP %s, delivery_sync_auth_failed', status)
        return False, None, 'delivery_sync_auth_failed'
    if 400 <= status < 500:
        logger.warning('Delivery sync failed: HTTP %s, delivery_sync_platform_rejected', status)
        return False, None, 'delivery_sync_platform_rejected'
    if not 200 <= status < 300:
        logger.warning('Delivery sync failed: HTTP %s, delivery_sync_platform_error', status)
        return False, None, 'delivery_sync_platform_error'
    try:
        body = response.json()
    except ValueError:
        logger.warning('Delivery sync failed: HTTP %s, delivery_sync_platform_error', status)
        return False, None, 'delivery_sync_platform_error'
    documents = _validated_documents(body, payload)
    if documents is None:
        logger.warning('Delivery sync failed: HTTP %s, delivery_sync_platform_error', status)
        return False, None, 'delivery_sync_platform_error'
    normalized = [{'kind': item['kind'], 'status': item['status']} for item in documents]
    if any(item['status'] == 'failed' for item in normalized):
        logger.warning('Delivery sync failed: HTTP %s, delivery_sync_document_failed', status)
        return False, {'documents': normalized}, 'delivery_sync_document_failed'
    return True, {'documents': normalized}, None


def _expected_kinds(payload):
    documents = payload.get('documents') if isinstance(payload, dict) else None
    if not isinstance(documents, list) or not documents:
        return None
    kinds = []
    for item in documents:
        if not isinstance(item, dict):
            return None
        kind = item.get('kind')
        if not isinstance(kind, str) or kind not in _KINDS:
            return None
        kinds.append(kind)
    return kinds


def _validated_documents(body, payload):
    """The response documents when the platform contract holds, else None."""
    if not isinstance(body, dict) or body.get('success') is not True:
        return None
    data = body.get('data')
    if not isinstance(data, dict):
        return None
    documents = data.get('documents')
    if not isinstance(documents, list):
        return None
    expected = _expected_kinds(payload)
    if expected is None:
        return None
    kinds = []
    for item in documents:
        if not isinstance(item, dict):
            return None
        kind = item.get('kind')
        status = item.get('status')
        if not isinstance(kind, str) or not isinstance(status, str):
            return None
        if kind not in _KINDS or status not in _STATUSES:
            return None
        kinds.append(kind)
    if len(kinds) != len(expected) or set(kinds) != set(expected):
        return None
    return documents
