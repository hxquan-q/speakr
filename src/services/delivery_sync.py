"""Write recordings' Markdown documents to object storage for the delivery platform.

The work is driven by an administrator's request: each recording is checked
for VIEW access, built into payload documents and written to the S3/OSS bucket
under ``recordings-docs/`` one recording at a time.  No local sync state is
kept; writing the same object key again overwrites it.
Every attempt writes a ``recording.delivery_synced`` audit event whose
details hold only the document count and a stable code.
"""

import logging

from src.database import db
from src.models import Recording
from src.services import (
    audit,
    delivery_docs_storage,
    delivery_sync_documents,
    recording_access,
)

logger = logging.getLogger(__name__)

MAX_RECORDINGS_PER_REQUEST = 50


def sync_recordings(user, recording_ids):
    """(results, None), or (None, error_code) when the feature cannot run.

    Each result is ``{'recording_id', 'ok', ...}`` in the order requested.
    One recording failing never stops the others.
    """
    config = delivery_docs_storage.load_config()
    if not config.enabled:
        return None, 'delivery_sync_disabled'
    backend = delivery_docs_storage.storage_backend()
    if backend is None:
        return None, 'delivery_sync_not_configured'
    results = [_sync_one(backend, user, recording_id) for recording_id in recording_ids]
    return results, None


def _accessible_recording(user, recording_id):
    recording = db.session.get(Recording, recording_id)
    if recording is None or not recording_access.has_recording_access(recording, user):
        return None
    return recording


def _finish(recording, recording_id, count, ok, code, documents=None):
    result = {'recording_id': recording_id, 'ok': ok}
    if ok:
        result['documents'] = documents or []
        outcome = 'success'
        details = {'count': len(documents or [])}
    else:
        result['code'] = code
        if documents is not None:
            result['documents'] = documents
        outcome = 'failed'
        details = {'count': count, 'code': code}
    audit.record('recording.delivery_synced', recording=recording,
                 recording_id=recording_id, outcome=outcome, details=details)
    return result


def _sync_one(backend, user, recording_id):
    recording = None
    count = 0
    try:
        recording = _accessible_recording(user, recording_id)
        if recording is None:
            return _finish(None, recording_id, 0, False, 'delivery_sync_recording_not_found')
        payload, error_code = delivery_sync_documents.build_payload(recording)
        if error_code:
            return _finish(recording, recording_id, 0, False, error_code)
        count = len(payload['documents'])
        documents, code = delivery_docs_storage.write_documents(payload, backend)
        return _finish(recording, recording_id, count, code is None, code,
                       documents=documents)
    except Exception as exc:
        db.session.rollback()
        logger.error('Delivery sync failed for recording %s: %s',
                     recording_id, type(exc).__name__)
        return _finish(recording, recording_id, count, False, 'delivery_sync_failed')
