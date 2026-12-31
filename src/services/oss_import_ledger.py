"""The import ledger of the OSS inbox (OssAutoImportObject) and its placeholders.

One row per OSS object version (bucket, key, etag).  A request claims the
row with ``status='importing'`` and an ``attempts`` token before it
downloads anything; a second request for the same object is refused while
that claim is fresh.  Every write that follows is conditional on still
holding the same claim (``status='importing' AND attempts=<token>``), so a
request whose claim was taken over (its placeholder expired while it was
still busy) never overwrites the new holder's row or commits a duplicate
recording.

The placeholder is renewed at each stage.  A long download renews it from
the S3 progress callback through its own database connection, so the
request's open session does not hold the write while the bytes arrive.

The external reference written on the recording (system='oss-import',
kind='object', ref='v1:' + sha256(bucket\\nkey\\netag)) is committed in the
recording's own transaction; a retry that finds it can recover an import
that committed a recording but lost the ledger write (crash).
"""

import hashlib
import logging
import threading
import time
from datetime import datetime, timedelta

from sqlalchemy import update
from sqlalchemy.exc import IntegrityError, OperationalError

from src.database import db
from src.models import OssAutoImportObject, RecordingExternalRef

EXTERNAL_REF_SYSTEM = 'oss-import'
EXTERNAL_REF_KIND = 'object'
# Refusal code of claim_row when the automatic path's attempt cap is reached.
MAX_ATTEMPTS_ERROR = 'oss_import_max_attempts'
# A long download renews the placeholder at most this often (seconds).
HEARTBEAT_EVERY_SECONDS = 30

logger = logging.getLogger(__name__)


def external_ref_token(bucket, key, etag):
    """67 characters, bucket-free, and different per etag: fits the string
    columns for any OSS key length and tells replaced content apart."""
    material = f'{bucket}\n{key}\n{etag}'.encode('utf-8')
    return 'v1:' + hashlib.sha256(material).hexdigest()


def _now():
    return datetime.utcnow()


class LostPlaceholder(Exception):
    """The claim was taken over while this request was still working."""


class Placeholder:
    """This request's claim on a ledger row: id, attempts token, and the
    conditional writes that only succeed while it still holds the claim."""

    def __init__(self, row):
        self.id = row.id
        self.attempts = row.attempts
        self.lost = False
        self._renewed = time.monotonic()
        self._lock = threading.Lock()
        self._app = None

    def bind_app(self, app):
        """The Flask app for the download callback: the S3 transfer runs on
        its own thread, where current_app is not available."""
        self._app = app

    def _touch(self, *, commit=True, independent=False):
        if self.lost:
            return False
        now = _now()
        if independent:
            # A busy database at this moment (a test's open transaction, a
            # request mid-write) skips this renewal only: the renewals before
            # staging and inside the transaction still decide ownership.
            # The download callback: its own connection and commit, so the
            # request's session is not written to from under its transaction.
            try:
                with db.engine.begin() as conn:
                    result = conn.execute(update(OssAutoImportObject)
                                          .where(OssAutoImportObject.id == self.id,
                                                 OssAutoImportObject.status == 'importing',
                                                 OssAutoImportObject.attempts == self.attempts)
                                          .values(updated_at=now))
                held = result.rowcount == 1
            except OperationalError:
                return True
        else:
            held = OssAutoImportObject.query.filter_by(
                id=self.id, status='importing', attempts=self.attempts).update(
                {'updated_at': now}, synchronize_session=False) == 1
            if commit:
                db.session.commit()
        if not held:
            with self._lock:
                self.lost = True
        return held

    def renew(self):
        """Renew the placeholder and return whether it is still held."""
        return self._touch()

    def renew_in_session(self):
        """Renew inside the caller's open transaction; raise when lost, so
        the transaction that is about to commit the recording rolls back."""
        if not self._touch(commit=False):
            raise LostPlaceholder()

    def renew_from_download(self, bytes_amount=0):
        """The S3 transfer callback: boto3 calls it with bytes_amount (the
        progress count).  Renews the placeholder through an independent
        connection at most once per HEARTBEAT_EVERY_SECONDS, inside the
        app's context (the transfer runs on its own thread).  A renewal
        error never stops the download: the renewals before staging and
        inside the transaction decide."""
        with self._lock:
            now = time.monotonic()
            if self.lost or now - self._renewed < HEARTBEAT_EVERY_SECONDS:
                return
            self._renewed = now
            app = self._app
        if app is None:
            return
        try:
            with app.app_context():
                self._touch(independent=True)
        except Exception as exc:
            logger.warning("OSS import placeholder renewal during download failed: %s",
                           type(exc).__name__)

    def still_held(self):
        db.session.expire_all()
        row = db.session.get(OssAutoImportObject, self.id)
        with self._lock:
            lost = self.lost
        return (not lost and row is not None
                and row.status == 'importing' and row.attempts == self.attempts)


def _reached_cap(bucket, key, etag, max_attempts):
    """Whether the row now holds the attempt cap (after a lost update race)."""
    row = OssAutoImportObject.query.filter_by(bucket=bucket, key=key, etag=etag).first()
    return (row is not None and row.status != 'imported'
            and (row.attempts or 0) >= max_attempts)


def claim_row(bucket, key, etag, timeout_seconds, now, max_attempts=None):
    """(Placeholder, None) or (None, error_code).

    Inserts the importing row (the unique constraint lets one win), or takes
    over a failed row or an importing row whose placeholder expired.  An
    error code means the object is imported or held by a fresh placeholder.

    max_attempts: the automatic path passes its per-object attempt cap. A row
    that already reached it is refused with oss_import_max_attempts and the
    conditional update never takes it past the cap (the check is repeated in
    the UPDATE so a manual import raising the count in between still stops
    the automatic claim). None (manual imports): no cap, as before.
    """
    row = OssAutoImportObject.query.filter_by(bucket=bucket, key=key, etag=etag).first()
    if row is None:
        if max_attempts is not None and max_attempts < 1:
            return None, MAX_ATTEMPTS_ERROR
        row = OssAutoImportObject(bucket=bucket, key=key, etag=etag, status='importing', attempts=1)
        db.session.add(row)
        try:
            db.session.commit()
            return Placeholder(row), None
        except IntegrityError:
            db.session.rollback()
            row = OssAutoImportObject.query.filter_by(bucket=bucket, key=key, etag=etag).first()
            if row is None:
                return None, 'oss_import_in_progress'
    if row.status == 'imported':
        return None, 'oss_import_already_imported'
    if row.status == 'importing' and row.updated_at is not None:
        if row.updated_at >= now - timedelta(seconds=timeout_seconds):
            return None, 'oss_import_in_progress'
    if max_attempts is not None and row.attempts >= max_attempts:
        return None, MAX_ATTEMPTS_ERROR
    # Take over a failed row or an expired placeholder: the conditional
    # update lets exactly one caller win, and its attempts token is the
    # proof of ownership for every later write.
    claim = (OssAutoImportObject.query
             .filter(OssAutoImportObject.id == row.id,
                     OssAutoImportObject.status == row.status,
                     OssAutoImportObject.attempts == row.attempts))
    if row.status == 'importing' and row.updated_at is not None:
        # A heartbeat renewal of the holder only moved updated_at: the
        # takeover must not drop a placeholder that was just renewed.
        claim = claim.filter(OssAutoImportObject.updated_at <= now - timedelta(seconds=timeout_seconds))
    if max_attempts is not None:
        claim = claim.filter(OssAutoImportObject.attempts < max_attempts)
    updated = claim.update({'status': 'importing', 'attempts': row.attempts + 1, 'updated_at': now},
                           synchronize_session=False)
    db.session.commit()
    if not updated:
        if max_attempts is not None and _reached_cap(bucket, key, etag, max_attempts):
            return None, MAX_ATTEMPTS_ERROR
        return None, 'oss_import_in_progress'
    db.session.refresh(row)
    return Placeholder(row), None


def find_existing_recording(bucket, key, etag, admin):
    """The recording an earlier (interrupted) import committed, or None.

    The external reference commits with the recording; the recording row
    must still exist and belong to the admin (a deleted recording must not
    be mistaken for an imported one).
    """
    from src.models import Recording
    ref = (RecordingExternalRef.query
           .filter_by(user_id=admin.id, system=EXTERNAL_REF_SYSTEM,
                      kind=EXTERNAL_REF_KIND, ref=external_ref_token(bucket, key, etag))
           .order_by(RecordingExternalRef.id).first())
    if ref is None:
        return None
    recording = db.session.get(Recording, ref.recording_id)
    if recording is None or recording.user_id != admin.id:
        return None
    return recording


def _write_outcome(placeholder, values):
    """Conditional write of a final ledger state; True when still held."""
    if placeholder.lost:
        return False
    written = OssAutoImportObject.query.filter_by(
        id=placeholder.id, status='importing', attempts=placeholder.attempts).update(
        values, synchronize_session=False) == 1
    db.session.commit()
    if not written:
        with placeholder._lock:
            placeholder.lost = True
    return written


def mark_imported(placeholder, recording_id):
    return _write_outcome(placeholder, {'status': 'imported', 'recording_id': recording_id,
                                        'error': None, 'updated_at': _now()})


def mark_failed(placeholder, code):
    return _write_outcome(placeholder, {'status': 'failed',
                                        'error': (code or 'oss_import_failed')[:255],
                                        'updated_at': _now()})


def status_of_row(row, timeout_seconds, now):
    """The list status of a ledger row: 'imported', 'importing' or 'failed'."""
    if row.status == 'importing':
        if row.updated_at is not None and (now - row.updated_at).total_seconds() < timeout_seconds:
            return 'importing'
        return 'failed'
    return row.status
