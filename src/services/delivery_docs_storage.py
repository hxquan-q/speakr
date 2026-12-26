"""Write a recording's Markdown documents to object storage for the delivery platform.

Configuration is only the ``DELIVERY_PLATFORM_ENABLED`` switch, read on every
call.  Documents are written under ``recordings-docs/<YYYY-MM-DD>/<uid>/`` in
the S3-compatible bucket Speakr already uses; the delivery platform reads them
from there.  No file name, object key, document text, exception text or
credential ever enters a log line: failure logs carry only the recording id,
the document kind and the exception class name.
"""

import hashlib
import logging
import os
import re
from collections import Counter
from dataclasses import dataclass
from datetime import date

logger = logging.getLogger(__name__)

DOCS_ROOT = 'recordings-docs/'
MAX_DOCUMENT_BYTES = 1_048_576
MAX_KEY_BYTES = 1023
MAX_FILENAME_CHARS = 255
CONTENT_TYPE = 'text/markdown; charset=utf-8'
_ENABLED_TRUE = frozenset({'1', 'true', 'yes', 'on'})
_KINDS = frozenset({'transcript', 'summary'})
_DATE_DIR_RE = re.compile(r'[0-9]{4}-[0-9]{2}-[0-9]{2}')
_RECORDING_UID_RE = re.compile(r'r[0-9]+-[0-9]{8}T[0-9]{12}Z')
_ERROR_CODE_RE = re.compile(r'[A-Za-z0-9._-]{1,64}')


class DocumentKeyError(ValueError):
    """The date directory, recording uid or file name cannot form a key."""


@dataclass(frozen=True)
class DeliveryDocsConfig:
    enabled: bool


def _parse_enabled():
    raw = os.environ.get('DELIVERY_PLATFORM_ENABLED', 'false')
    return raw.strip().lower() in _ENABLED_TRUE


def load_config():
    """Read the DELIVERY_PLATFORM_ENABLED switch."""
    return DeliveryDocsConfig(enabled=_parse_enabled())


def storage_backend():
    """The S3 backend of the configured storage, or None when there is none."""
    from src.services.storage import get_storage_service
    backend = getattr(get_storage_service(), 's3', None)
    return backend if backend is not None and getattr(backend, 'bucket', None) else None


def _check_date_dir(date_dir):
    if not isinstance(date_dir, str) or not _DATE_DIR_RE.fullmatch(date_dir):
        raise DocumentKeyError('invalid date_dir')
    try:
        parsed = date.fromisoformat(date_dir)
    except ValueError:
        raise DocumentKeyError('invalid date_dir') from None
    if parsed.isoformat() != date_dir:
        raise DocumentKeyError('invalid date_dir')


def _check_recording_uid(recording_uid):
    if not isinstance(recording_uid, str) or not _RECORDING_UID_RE.fullmatch(recording_uid):
        raise DocumentKeyError('invalid recording_uid')


def _check_filename(filename):
    if not isinstance(filename, str) or not 1 <= len(filename) <= MAX_FILENAME_CHARS:
        raise DocumentKeyError('invalid filename')
    if filename == '.md' or not filename.endswith('.md'):
        raise DocumentKeyError('invalid filename')
    if any(ch in '/\\' or ord(ch) < 0x20 or ord(ch) == 0x7f for ch in filename):
        raise DocumentKeyError('invalid filename')


def document_key(date_dir, recording_uid, filename):
    """The object key under recordings-docs/, or DocumentKeyError."""
    _check_date_dir(date_dir)
    _check_recording_uid(recording_uid)
    _check_filename(filename)
    key = f'{DOCS_ROOT}{date_dir}/{recording_uid}/{filename}'
    try:
        key_bytes = len(key.encode('utf-8'))
    except UnicodeEncodeError:
        raise DocumentKeyError('invalid key') from None
    if not key.startswith(DOCS_ROOT) or key_bytes > MAX_KEY_BYTES:
        raise DocumentKeyError('invalid key')
    return key


def _document_kind(document):
    if not isinstance(document, dict):
        return None
    kind = document.get('kind')
    return kind if isinstance(kind, str) else None


def _log_validation_failure(recording_id, kind):
    logger.warning('Delivery document not written: recording %s, kind %s',
                   recording_id, kind)


def _client_error_details(exc):
    """(error code, HTTP status) of a botocore ClientError, else None.

    Only values matching the code pattern and an integer HTTP status are
    returned; the error message, request id and host id are never exposed.
    """
    from botocore.exceptions import ClientError
    if not isinstance(exc, ClientError):
        return None
    response = getattr(exc, 'response', None)
    if not isinstance(response, dict):
        return None
    error = response.get('Error')
    code = error.get('Code') if isinstance(error, dict) else None
    if not isinstance(code, str) or not _ERROR_CODE_RE.fullmatch(code):
        code = None
    metadata = response.get('ResponseMetadata')
    status = metadata.get('HTTPStatusCode') if isinstance(metadata, dict) else None
    if isinstance(status, bool) or not isinstance(status, int):
        status = None
    return code, status


def _log_exception(recording_id, kind, exc):
    details = _client_error_details(exc)
    if details is None:
        logger.warning('Delivery document write failed: recording %s, kind %s, %s',
                       recording_id, kind, type(exc).__name__)
        return
    code, status = details
    extra = ''
    if code is not None:
        extra += f', error_code={code}'
    if status is not None:
        extra += f', http_status={status}'
    logger.warning('Delivery document write failed: recording %s, kind %s, %s%s',
                   recording_id, kind, type(exc).__name__, extra)


def _head_object(client, backend, key):
    """The existing object's metadata, or None when it is missing or unknown."""
    head = getattr(client, 'head_object', None)
    if not callable(head):
        return None
    try:
        meta = head(Bucket=backend.bucket, Key=key)
    except Exception:
        return None
    return meta if isinstance(meta, dict) else None


def _is_unchanged(client, backend, key, body):
    """Whether key already holds exactly body (same size and MD5 ETag)."""
    meta = _head_object(client, backend, key)
    if meta is None:
        return False
    length = meta.get('ContentLength')
    etag = meta.get('ETag')
    if isinstance(length, bool) or not isinstance(length, int) or length != len(body):
        return False
    if not isinstance(etag, str) or etag.strip('"').lower() != hashlib.md5(body).hexdigest():
        return False
    return True


def _write_one(client, backend, payload, document, kind, duplicate_names):
    recording_id = payload.get('recording_id')
    if kind not in _KINDS:
        _log_validation_failure(recording_id, None)
        return False
    filename = document.get('filename')
    if isinstance(filename, str) and duplicate_names.get(filename, 0) > 1:
        _log_validation_failure(recording_id, kind)
        return False
    try:
        key = document_key(payload.get('date_dir'), payload.get('recording_uid'), filename)
    except DocumentKeyError as exc:
        _log_exception(recording_id, kind, exc)
        return False
    content = document.get('content_md')
    if not isinstance(content, str) or not content.strip():
        _log_validation_failure(recording_id, kind)
        return False
    try:
        body = content.encode('utf-8')
    except UnicodeEncodeError as exc:
        _log_exception(recording_id, kind, exc)
        return False
    if len(body) > MAX_DOCUMENT_BYTES:
        _log_validation_failure(recording_id, kind)
        return None
    if _is_unchanged(client, backend, key, body):
        return 'unchanged'
    try:
        client.put_object(Bucket=backend.bucket, Key=key, Body=body,
                          ContentType=CONTENT_TYPE)
    except Exception as exc:
        _log_exception(recording_id, kind, exc)
        return None
    return 'saved'


def write_documents(payload, backend):
    """Write each payload document and return ``(documents, error_code)``."""
    documents = payload.get('documents') if isinstance(payload, dict) else None
    if not isinstance(documents, list):
        return [], 'delivery_sync_document_failed'
    if not documents:
        return [], None
    kinds = [_document_kind(document) for document in documents]
    names = [document.get('filename') if isinstance(document, dict) else None
             for document in documents]
    duplicate_names = Counter(name for name in names if isinstance(name, str))
    recording_id = payload.get('recording_id')
    try:
        client = backend._get_client()
    except Exception as exc:
        _log_exception(recording_id, None, exc)
        failed = [{'kind': kind, 'status': 'failed'} for kind in kinds]
        return failed, 'delivery_sync_document_failed'
    results = []
    for document, kind in zip(documents, kinds):
        status = _write_one(client, backend, payload, document, kind, duplicate_names)
        results.append({'kind': kind, 'status': status or 'failed'})
    if any(item['status'] == 'failed' for item in results):
        return results, 'delivery_sync_document_failed'
    return results, None
