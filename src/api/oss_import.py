"""Admin API for importing recordings from the OSS inbox.

Two routes, both for a signed-in administrator:

* ``GET /admin/oss-import/files`` lists the audio/video objects under the
  inbox prefix (newest first, paged with offset/limit) and their state in
  the import ledger.  With the feature off or the prefix misconfigured it
  answers 200 with ``enabled: false`` (and the error code), so the modal
  can explain the configuration problem.
* ``POST /admin/oss-import/import`` takes ``{"keys": [...]}`` and imports
  each key in turn (bounded per request), returning one result per key.

The keys sent by the browser are never trusted: each is checked against the
inbox prefix and extension, re-read from the bucket, and refused when it
changed recently or is already imported or being imported.  Implemented in
``src/services/oss_import.py``.
"""

from flask import Blueprint, current_app, jsonify, request
from flask_login import current_user, login_required

from src.services import oss_import
from src.utils.localization import api_error
from src.utils.request_body import json_object_body

oss_import_bp = Blueprint('oss_import', __name__)
# Bounds on the list's query arguments.
LIMIT_MAX = 500
OFFSET_MAX = 10 ** 9


@oss_import_bp.route('/admin/oss-import/files', methods=['GET'])
@login_required
def list_files():
    """The importable objects under the inbox prefix (admin only)."""
    if not current_user.is_admin:
        return jsonify(api_error('admin_required')), 403
    limit, error = _int_arg('limit', oss_import.LIST_PAGE_SIZE)
    if error:
        return error
    offset, error = _int_arg('offset', 0)
    if error:
        return error
    try:
        return jsonify(oss_import.list_pending_files(offset=offset, limit=limit))
    except Exception as exc:
        return _logged_failure(exc)


def _int_arg(name, default):
    """(value, None) for an optional whole-number query argument, else
    (None, 400 response) - the counts decide list offsets and sizes."""
    raw = request.args.get(name)
    if raw is None or raw == '':
        return default, None
    try:
        value = int(raw)
    except ValueError:
        return None, (jsonify(api_error('invalid_integer_value')), 400)
    low, high = (1, LIMIT_MAX) if name == 'limit' else (0, OFFSET_MAX)
    if not low <= value <= high:
        return None, (jsonify(api_error('oss_import_invalid_paging')), 400)
    return value, None


@oss_import_bp.route('/admin/oss-import/import', methods=['POST'])
@login_required
def import_files():
    """Import the selected keys (admin only, CSRF protected by the app)."""
    if not current_user.is_admin:
        return jsonify(api_error('admin_required')), 403
    data, body_error = json_object_body()
    if body_error:
        return body_error
    keys = data.get('keys')
    if not isinstance(keys, list) or not keys:
        return jsonify(api_error('oss_import_invalid_keys')), 400
    if any(not isinstance(key, str) for key in keys):
        return jsonify(api_error('oss_import_invalid_keys')), 400
    config = oss_import.load_config()
    if len(keys) > config.max_import_per_request:
        return jsonify(api_error('oss_import_too_many_keys',
                                 max=config.max_import_per_request)), 400
    try:
        results, error_code = oss_import.import_keys(keys)
    except Exception as exc:
        return _logged_failure(exc)
    if error_code:
        return jsonify(api_error(error_code)), 400
    return jsonify({'results': [_translated(result) for result in results]})


# The service returns stable codes; each maps to an api_error message here so
# the localisation scanner and the client both know every code.
_MESSAGES = {
    'oss_import_invalid_key': lambda r: api_error('oss_import_invalid_key'),
    'oss_import_extension_not_allowed': lambda r: api_error('oss_import_extension_not_allowed'),
    'oss_import_not_found': lambda r: api_error('oss_import_not_found'),
    'oss_import_recently_modified': lambda r: api_error('oss_import_recently_modified'),
    'oss_import_already_imported': lambda r: api_error('oss_import_already_imported'),
    'oss_import_in_progress': lambda r: api_error('oss_import_in_progress'),
    'oss_import_etag_changed': lambda r: api_error('oss_import_etag_changed'),
    'oss_import_download_failed': lambda r: api_error('oss_import_download_failed'),
    'oss_import_ingest_failed': lambda r: api_error('oss_import_ingest_failed'),
    'oss_import_not_configured': lambda r: api_error('oss_import_not_configured'),
    'oss_import_invalid_keys': lambda r: api_error('oss_import_invalid_keys'),
    'oss_import_too_many_keys': lambda r: api_error('oss_import_too_many_keys', max=r.get('max')),
    'oss_import_failed': lambda r: api_error('oss_import_failed'),
    'oss_import_invalid_paging': lambda r: api_error('oss_import_invalid_paging'),
}


def _translated(result):
    code = result.get('error_code')
    if not code:
        return result
    body = _MESSAGES.get(code, lambda _r: api_error('oss_import_failed'))(result)
    return {**result, 'error': body['error'], 'code': code}


def _logged_failure(exc):
    """Log the unexpected failure by its class only (its text may name
    endpoints or credentials) and answer with a fixed message and reference
    that is also in the log line, so an admin can find the cause."""
    from src.database import db
    from src.utils.route_errors import error_reference
    db.session.rollback()
    ref = error_reference()
    current_app.logger.error("Unexpected error %s in %s %s: %s",
                             ref, request.method, request.path, type(exc).__name__)
    body = api_error('unexpected_error_ref', ref=ref)
    body['error_id'] = ref
    return jsonify(body), 500
