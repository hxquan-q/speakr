"""Manually import recordings from the OSS (S3) inbox into Speakr.

The admin sees the audio/video objects under the configured inbox prefix
(``OSS_AUTO_IMPORT_PREFIX``, default ``recording/``) and imports the chosen
ones.  Every imported object goes through the same ingestion pipeline as an
upload: downloaded to a temporary file, staged, stored under Speakr's own
storage prefix, and a transcription job is queued.  The source object is
never moved or deleted.

Configuration is read from the environment on every call, so tests (and a
settings change without a restart) see it at once.

The ledger and its placeholders live in ``oss_import_ledger``.  Every error
returned to the client is a stable code; the exception text of the storage
client (which can name endpoints, bucket or credentials) is only logged.
"""

import os
from dataclasses import dataclass
from datetime import datetime, timezone

from src.database import db
from src.models import OssAutoImportObject
from src.services import oss_import_ledger as ledger
from src.services.oss_import_ledger import external_ref_token
from src.services.oss_key_dates import date_dir_of_key

# The same extension list the watch folder accepts (src/file_monitor.py).
AUDIO_VIDEO_EXTENSIONS = frozenset({
    '.wav', '.mp3', '.flac', '.amr', '.3gp', '.3gpp',
    '.m4a', '.aac', '.ogg', '.oga', '.wma', '.webm', '.weba', '.mp4', '.mov',
    '.opus', '.caf', '.aiff', '.ts', '.mts', '.mkv', '.avi',
    '.m4v', '.wmv', '.flv', '.mpeg', '.mpg', '.ogv', '.vob', '.asf',
})
LIST_PAGE_SIZE = 100
DEFAULT_MAX_IMPORT = 50


@dataclass
class OssImportConfig:
    enabled: bool
    prefix: str                   # normalized, ends with '/'; '' when unusable
    stability_seconds: int
    importing_timeout_seconds: int
    max_import_per_request: int
    storage_prefix: str           # normalized, ends with '/'
    config_error: str = None      # 'oss_import_prefix_invalid' when prefix is bad


def _env_int(name, default):
    raw = os.environ.get(name, '').strip()
    try:
        return int(raw) if raw else default
    except ValueError:
        return default


def _normalize_prefix(raw):
    """'<pieces>/' (no leading slash), or '' when it names the bucket root
    (empty, blank or slashes only)."""
    value = (raw or '').strip().replace('\\', '/').strip('/')
    return value + '/' if value else ''


def prefixes_conflict(prefix, storage_prefix):
    """True when two normalized prefixes are equal or one contains the other."""
    return (prefix == storage_prefix or prefix.startswith(storage_prefix)
            or storage_prefix.startswith(prefix))


def load_config():
    """Read OSS_AUTO_IMPORT_* and FILE_STORAGE_KEY_PREFIX from the env."""
    enabled = os.environ.get('OSS_AUTO_IMPORT_ENABLED', 'false').strip().lower() in (
        '1', 'true', 'yes', 'on')
    prefix = _normalize_prefix(os.environ.get('OSS_AUTO_IMPORT_PREFIX', 'recording/'))
    storage_prefix = _normalize_prefix(os.environ.get('FILE_STORAGE_KEY_PREFIX', 'recordings')) or 'recordings/'
    config = OssImportConfig(
        enabled=enabled,
        prefix=prefix,
        stability_seconds=max(0, _env_int('OSS_AUTO_IMPORT_STABILITY_SECONDS', 30)),
        importing_timeout_seconds=max(1, _env_int('OSS_AUTO_IMPORT_IMPORTING_TIMEOUT_SECONDS', 600)),
        max_import_per_request=max(1, _env_int('OSS_AUTO_IMPORT_MAX_IMPORT_PER_REQUEST', DEFAULT_MAX_IMPORT)),
        storage_prefix=storage_prefix,
    )
    if not prefix or prefixes_conflict(prefix, storage_prefix):
        config.config_error = 'oss_import_prefix_invalid'
    return config


def filename_of(key):
    """The last path segment of an object key (what the user sees)."""
    return (key or '').rstrip('/').rsplit('/', 1)[-1]


def extension_allowed(key):
    return os.path.splitext(key or '')[1].lower() in AUDIO_VIDEO_EXTENSIONS


def _validate_key(key, config):
    """The stable code for a key the import must refuse, or None."""
    if not isinstance(key, str) or not key or key.endswith('/') or '\\' in key:
        return 'oss_import_invalid_key'
    if not config.prefix or not key.startswith(config.prefix) or '..' in key.split('/'):
        return 'oss_import_invalid_key'
    if len(key) > OssAutoImportObject.key.type.length:
        return 'oss_import_invalid_key'
    if not extension_allowed(key):
        return 'oss_import_extension_not_allowed'
    return None


def _s3_backend():
    """The S3 backend storage is configured with, or None."""
    from src.services.storage import get_storage_service
    backend = getattr(get_storage_service(), 's3', None)
    return backend if backend is not None and getattr(backend, 'bucket', None) else None


def _admin_user():
    from src.models import User
    return User.query.filter_by(is_admin=True).order_by(User.id).first()


def _now():
    return datetime.utcnow()


def _parse_s3_time(value):
    """A boto3 LastModified (aware datetime) as naive UTC, or None."""
    if value is None:
        return None
    if getattr(value, 'tzinfo', None) is not None:
        value = value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def _logger():
    from flask import current_app
    return current_app.logger


def _object_summary(obj, config, ledger_rows, now):
    """One entry of the files list, or None when it must not be shown."""
    key = obj.get('Key') or ''
    if not key or key.endswith('/') or not extension_allowed(key):
        return None
    etag = (obj.get('ETag') or '').strip('"')
    last_modified = _parse_s3_time(obj.get('LastModified'))
    row = ledger_rows.get((key, etag))
    if row is not None and row.status == 'imported':
        return None
    status = ledger.status_of_row(row, config.importing_timeout_seconds, now) if row else 'new'
    modified_recently = bool(
        last_modified is not None and (now - last_modified).total_seconds() < config.stability_seconds)
    return {
        'key': key,
        'filename': filename_of(key),
        'size': obj.get('Size'),
        'last_modified': last_modified.isoformat() + 'Z' if last_modified else None,
        'status': status,
        'modified_recently': modified_recently,
        'etag': etag,
        'error': row.error if status == 'failed' and row else None,
        'attempts': row.attempts if row else 0,
        'date_dir': date_dir_of_key(key),
    }


def _list_objects(client, bucket, prefix):
    """Every object under prefix, following ListObjectsV2 continuation tokens."""
    found = []
    kwargs = {'Bucket': bucket, 'Prefix': prefix, 'MaxKeys': 1000}
    while True:
        page = client.list_objects_v2(**kwargs)
        found.extend(page.get('Contents') or [])
        token = page.get('NextContinuationToken')
        if not page.get('IsTruncated') or not token:
            return found
        kwargs['ContinuationToken'] = token


def list_pending_files(offset=0, limit=LIST_PAGE_SIZE):
    """Scan the inbox prefix and return the importable objects, newest first.

    ``enabled`` is False when the feature is off, the prefix is invalid
    (``config_error`` names the code) or no S3 backend is configured.
    ``total``, ``has_more`` and ``total_size`` (of the page) let the caller
    page through the rest with offset.
    """
    config = load_config()
    if not config.enabled:
        return {'enabled': False, 'error': None, 'config_error': None}
    if config.config_error:
        return {'enabled': False, 'error': config.config_error, 'config_error': config.config_error}
    backend = _s3_backend()
    if backend is None:
        return {'enabled': False, 'error': 'oss_import_not_configured',
                'config_error': 'oss_import_not_configured'}
    rows = (OssAutoImportObject.query
            .filter(OssAutoImportObject.bucket == backend.bucket,
                    OssAutoImportObject.key.like(config.prefix + '%'))
            .all())
    ledger_rows = {(row.key, row.etag): row for row in rows}
    now = _now()
    items = []
    for obj in _list_objects(backend._get_client(), backend.bucket, config.prefix):
        summary = _object_summary(obj, config, ledger_rows, now)
        if summary is not None:
            items.append(summary)
    items.sort(key=lambda item: item['last_modified'] or '', reverse=True)
    page = items[offset:offset + limit]
    return {
        'enabled': True,
        'error': None,
        'config_error': None,
        'files': page,
        'total': len(items),
        'offset': offset,
        'limit': limit,
        'total_size': sum(item['size'] or 0 for item in page),
        'has_more': offset + limit < len(items),
    }


# --- The import itself --------------------------------------------------------

def _failure(key, code):
    return {'key': key, 'status': 'failed', 'recording_id': None, 'error_code': code}


def _renew_or_lost(placeholder):
    """True when the placeholder is still held after a renewal, else False."""
    return placeholder.renew()


def _read_head(backend, bucket, key):
    """The HEAD answer for the object, or None when it cannot be read."""
    try:
        return backend._get_client().head_object(Bucket=bucket, Key=key)
    except Exception as exc:
        # The exception text can carry the endpoint, bucket or credentials.
        _logger().warning("OSS import HEAD failed: %s", type(exc).__name__)
        return None


def _verify_etag(backend, bucket, key, etag):
    """None when the object still has the etag HEAD saw, else an error code."""
    head = _read_head(backend, bucket, key)
    if head is None:
        return 'oss_import_not_found'
    return None if (head.get('ETag') or '').strip('"') == etag else 'oss_import_etag_changed'


def _ingest_form(source, last_modified):
    """The ingestion form carrying the OSS object's last-modified time.

    The meeting date order (AC-4, user decision 2026-12-25) is: filename
    date, the file's own creation_time, the OSS object's LastModified, then
    now. The pipeline puts file_last_modified ahead of the file's own
    creation_time, so it is passed only when the file has no embedded date.
    """
    from src.utils.ffprobe import get_creation_date
    if get_creation_date(source.local_path(), use_file_mtime=False) is not None:
        return {}
    if last_modified is None:
        return {}
    # last_modified is naive UTC (as _parse_s3_time returns it); the
    # pipeline reads the value as JS milliseconds since the epoch.
    timestamp_ms = int(last_modified.replace(tzinfo=timezone.utc).timestamp() * 1000)
    return {'file_last_modified': str(timestamp_ms)}


def _ingest(admin, source, placeholder, bucket, key, etag, form):
    """(error_code, recording_id): run the source through ingestion, writing
    the external reference (and renewing the placeholder) in the recording's
    own transaction.  When the placeholder was taken over mid-way the
    prepare callback raises LostPlaceholder; ingest() catches it, rolls the
    recording back, discards the staging copy and answers 500, which the
    caller sees through still_held() as oss_import_in_progress.
    """
    from src.api.recordings import ingest_uploaded_recording
    token = external_ref_token(bucket, key, etag)

    def _record_ref(recording):
        from src.models import RecordingExternalRef
        placeholder.renew_in_session()
        db.session.add(RecordingExternalRef(
            recording_id=recording.id, user_id=admin.id,
            system=ledger.EXTERNAL_REF_SYSTEM, kind=ledger.EXTERNAL_REF_KIND,
            ref=token, label=filename_of(key)[:200]))

    try:
        result = ingest_uploaded_recording(
            owner=admin, source=source, form=form, original_filename=filename_of(key),
            processing_source='oss_auto_import', enforce_upload_limits=False,
            replay_duplicates=False, prepare=_record_ref,
        )
    except Exception as exc:
        db.session.rollback()
        _logger().error("OSS import ingestion failed: %s", type(exc).__name__)
        return 'oss_import_ingest_failed', None
    response, status = result
    payload = response.get_json(silent=True) or {}
    if not (200 <= int(status) < 300) or not payload.get('id'):
        _logger().warning("OSS import ingestion refused the object: status %s, code %r",
                          status, payload.get('code') or 'none')
        return 'oss_import_ingest_failed', None
    return None, payload.get('id')


def _run_import(admin, key, etag, backend, bucket, placeholder, config, last_modified):
    from src.services.recording_source import ObjectStorageSource
    from flask import current_app
    # The transfer callback runs on the S3 client's own thread, where there
    # is no current_app: hand the app over before the download starts.
    placeholder.bind_app(current_app._get_current_object())
    source = ObjectStorageSource(backend._get_client(), bucket, key,
                                 progress_callback=placeholder.renew_from_download)
    code, recording_id = None, None
    try:
        try:
            source.stage()
        except Exception as exc:
            _logger().error("OSS import download failed: %s", type(exc).__name__)
            code = 'oss_import_download_failed'
        if code is None and not _renew_or_lost(placeholder):
            code = 'oss_import_in_progress'
        if code is None:
            code = _verify_etag(backend, bucket, key, etag)
        if code is None and not _renew_or_lost(placeholder):
            code = 'oss_import_in_progress'
        if code is None:
            form = _ingest_form(source, last_modified)
            code, recording_id = _ingest(admin, source, placeholder, bucket, key, etag, form)
    finally:
        source.close()
    if not placeholder.still_held():
        # Another request took over the placeholder while this one worked:
        # leave its row alone (a recording committed here is found by its
        # external reference on the takeover's next attempt). An ingest that
        # lost the claim in its prepare callback answers 500 after rolling
        # back, and shows up here as oss_import_in_progress too.
        return _failure(key, 'oss_import_in_progress')
    if code is not None:
        if not ledger.mark_failed(placeholder, code):
            code = 'oss_import_in_progress'
        return _failure(key, code)
    if not ledger.mark_imported(placeholder, recording_id):
        return _failure(key, 'oss_import_in_progress')
    return {'key': key, 'status': 'imported', 'already_imported': False,
            'recording_id': recording_id, 'error_code': None}


def import_one(admin, key, config, max_attempts=None):
    """Import one object key; always returns a result dict for the key.

    An unexpected database error is contained to this key so the other keys
    of the same request still run. max_attempts: the caller's per-object
    attempt cap (the scheduled import passes its setting; manual imports
    pass None, no cap).
    """
    try:
        return _import_one(admin, key, config, max_attempts=max_attempts)
    except Exception as exc:
        db.session.rollback()
        _logger().error("OSS import failed for one key: %s", type(exc).__name__)
        return _failure(key, 'oss_import_failed')


def _import_one(admin, key, config, max_attempts=None):
    backend = _s3_backend()
    if backend is None:
        return _failure(key, 'oss_import_not_configured')
    bucket = backend.bucket
    invalid = _validate_key(key, config)
    if invalid:
        return _failure(key, invalid)
    head = _read_head(backend, bucket, key)
    if head is None:
        return _failure(key, 'oss_import_not_found')
    etag = (head.get('ETag') or '').strip('"')
    if not etag:
        return _failure(key, 'oss_import_not_found')
    now = _now()
    last_modified = _parse_s3_time(head.get('LastModified'))
    if last_modified is not None and (now - last_modified).total_seconds() < config.stability_seconds:
        return _failure(key, 'oss_import_recently_modified')
    placeholder, code = ledger.claim_row(bucket, key, etag, config.importing_timeout_seconds, now,
                                         max_attempts=max_attempts)
    if code:
        return _failure(key, code)
    existing = ledger.find_existing_recording(bucket, key, etag, admin)
    if existing is not None:
        if not ledger.mark_imported(placeholder, existing.id):
            return _failure(key, 'oss_import_in_progress')
        return {'key': key, 'status': 'imported', 'already_imported': True,
                'recording_id': existing.id, 'error_code': None}
    return _run_import(admin, key, etag, backend, bucket, placeholder, config,
                       last_modified)


def import_keys(keys, max_attempts=None):
    """Import each key for the first admin user.

    Returns (results, None), or (None, error_code) when the feature is off,
    the configuration is invalid, there is no S3 backend or no
    administrator to own the recordings.  One key failing never stops the
    others. max_attempts (optional): the per-object attempt cap passed to
    claim_row; the manual call passes none, so manual imports stay uncapped.
    """
    config = load_config()
    if not config.enabled or config.config_error:
        return None, 'oss_import_not_configured'
    if _s3_backend() is None:
        return None, 'oss_import_not_configured'
    admin = _admin_user()
    if admin is None:
        return None, 'oss_import_failed'
    return [import_one(admin, key, config, max_attempts=max_attempts) for key in keys], None
