"""Admin API for sending recordings to the delivery platform.

``POST /admin/delivery-sync/send`` takes ``{"recording_ids": [...]}`` and
processes up to 50 recordings in order.  The service checks the feature
switch and configuration first (503 when off or unusable), then each
recording's VIEW access and content are handled independently, so a failed
recording does not stop the others.
"""

from flask import Blueprint, current_app, jsonify, request
from flask_login import current_user, login_required

from src.services import delivery_sync
from src.utils.localization import api_error
from src.utils.request_body import is_int_list, json_object_body

delivery_sync_bp = Blueprint('delivery_sync', __name__)


@delivery_sync_bp.route('/admin/delivery-sync/send', methods=['POST'])
@login_required
def send_recordings():
    """Send the selected recordings to the delivery platform (admin only)."""
    if not current_user.is_admin:
        return jsonify(api_error('admin_required')), 403
    data, body_error = json_object_body()
    if body_error:
        return jsonify(api_error('delivery_sync_invalid_ids')), 400
    recording_ids = data.get('recording_ids')
    if (not isinstance(recording_ids, list) or not recording_ids
            or not is_int_list(recording_ids)
            or any(item <= 0 for item in recording_ids)):
        return jsonify(api_error('delivery_sync_invalid_ids')), 400
    if len(recording_ids) > delivery_sync.MAX_RECORDINGS_PER_REQUEST:
        return jsonify(api_error('delivery_sync_too_many_ids',
                                 max=delivery_sync.MAX_RECORDINGS_PER_REQUEST)), 400
    try:
        results, error_code = delivery_sync.sync_recordings(current_user, recording_ids)
    except Exception as exc:
        return _logged_failure(exc)
    if error_code:
        return jsonify(api_error(error_code)), 503
    return jsonify({'results': [_translated(result) for result in results]})


# The service returns stable codes; each maps to an api_error message here so
# the localisation scanner and the client both know every code.
_MESSAGES = {
    'delivery_sync_disabled': lambda r: api_error('delivery_sync_disabled'),
    'delivery_sync_not_configured': lambda r: api_error('delivery_sync_not_configured'),
    'delivery_sync_invalid_ids': lambda r: api_error('delivery_sync_invalid_ids'),
    'delivery_sync_too_many_ids': lambda r: api_error(
        'delivery_sync_too_many_ids', max=r.get('max')),
    'delivery_sync_recording_not_found': lambda r: api_error('delivery_sync_recording_not_found'),
    'delivery_sync_no_content': lambda r: api_error('delivery_sync_no_content'),
    'delivery_sync_document_too_large': lambda r: api_error('delivery_sync_document_too_large'),
    'delivery_sync_timeout': lambda r: api_error('delivery_sync_timeout'),
    'delivery_sync_connection_failed': lambda r: api_error('delivery_sync_connection_failed'),
    'delivery_sync_auth_failed': lambda r: api_error('delivery_sync_auth_failed'),
    'delivery_sync_platform_rejected': lambda r: api_error('delivery_sync_platform_rejected'),
    'delivery_sync_platform_error': lambda r: api_error('delivery_sync_platform_error'),
    'delivery_sync_document_failed': lambda r: api_error('delivery_sync_document_failed'),
    'delivery_sync_failed': lambda r: api_error('delivery_sync_failed'),
}


def _translated(result):
    code = result.get('code')
    if not code:
        return result
    build = _MESSAGES.get(code, lambda _r: api_error('delivery_sync_failed'))
    body = build(result)
    return {**result, 'error': body['error']}


def _logged_failure(exc):
    """Log an unexpected failure by class and reference only; never its text."""
    from src.database import db
    from src.utils.route_errors import error_reference
    db.session.rollback()
    ref = error_reference()
    current_app.logger.error("Unexpected error %s in %s %s: %s",
                             ref, request.method, request.path, type(exc).__name__)
    body = api_error('unexpected_error_ref', ref=ref)
    body['error_id'] = ref
    return jsonify(body), 500
