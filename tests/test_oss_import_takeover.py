"""OSS inbox import: a placeholder taken over through another connection
(AC-6; CP3 F9).

``tests/test_oss_import_concurrency.py`` simulates the takeover inside the
request's own transaction (so the ingest's rollback undoes the takeover too).
Here a second engine/connection commits the takeover for real (attempts + 1,
still importing) after this request's last renewal and before its recording
transaction; the prepare callback then finds the claim gone and the ingest
rolls back. The takeover is a committed write of the other connection and
stays.
"""

import subprocess
from datetime import datetime

from sqlalchemy import create_engine, update
from sqlalchemy.pool import NullPool

from src.app import db
from src.models import OssAutoImportObject, RecordingExternalRef
from src.services import oss_import, oss_import_ledger as ledger
from tests.oss_import_support import fake_s3, make_env, oss_world  # noqa: F401


def _make_media(w, name):
    out = w.tmp_path / name
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i',
                    'sine=frequency=440:duration=1', '-c:a', 'aac', '-b:a', '64k',
                    str(out)], check=True)
    return out.read_bytes()


def _ledger(key):
    return (OssAutoImportObject.query.filter_by(bucket='speakr-test-bucket', key=key)
            .order_by(OssAutoImportObject.id.desc()).first())


def _staging_files(w):
    if not w.staging.exists():
        return set()
    return {p.name for p in w.staging.iterdir()}


def _take_over_on_its_own_connection(row_id, expected_attempts):
    """The claim_row() takeover of another request, committed for real through
    a connection of its own (a separate engine, no shared session). Returns
    the number of rows taken over (1 when this connection won)."""
    table = OssAutoImportObject.__table__
    side = create_engine(db.engine.url, poolclass=NullPool)
    try:
        with side.begin() as conn:
            result = conn.execute(
                update(table)
                .where(table.c.id == row_id,
                       table.c.status == 'importing',
                       table.c.attempts == expected_attempts)
                .values(attempts=expected_attempts + 1, updated_at=datetime.utcnow()))
            return result.rowcount
    finally:
        side.dispose()


def test_placeholder_taken_over_by_separate_connection_in_prepare_rolls_back(oss_world, monkeypatch):
    w = oss_world
    w.object('recording/race2.m4a', _make_media(w, 'race2.m4a'), age_seconds=300)
    before = w.temp_dirs()
    staging_before = _staging_files(w)
    real_renew = ledger.Placeholder.renew
    renewals = []
    takeovers = []

    def renew_then_take_over(self):
        held = real_renew(self)
        renewals.append(held)
        if len(renewals) == 2:
            # The last renewal before the ingest transaction has committed
            # (the session holds no write lock any more): another request
            # takes the expired placeholder over through its own connection
            # and commits the takeover for real.
            takeovers.append(_take_over_on_its_own_connection(self.id, self.attempts))
        return held

    monkeypatch.setattr(ledger.Placeholder, 'renew', renew_then_take_over)
    count = w.recording_count(w.admin_id)

    res, error = oss_import.import_keys(['recording/race2.m4a'])

    assert error is None
    assert takeovers == [1], takeovers
    assert res[0]['status'] == 'failed'
    assert res[0]['error_code'] == 'oss_import_in_progress', res
    assert res[0]['recording_id'] is None
    db.session.expire_all()
    assert w.recording_count(w.admin_id) == count
    assert w.temp_dirs() == before
    assert _staging_files(w) - staging_before == set()
    assert RecordingExternalRef.query.filter_by(
        user_id=w.admin_id, system='oss-import').count() == 0
    row = _ledger('recording/race2.m4a')
    # The other connection's takeover was committed: the ingest's rollback
    # did not undo it. attempts stays 2 and the row is still the other
    # request's fresh placeholder.
    assert row.status == 'importing'
    assert row.attempts == 2
    assert row.recording_id is None

    # The new holder's fresh placeholder refuses a second request.
    again, error = oss_import.import_keys(['recording/race2.m4a'])
    assert error is None and again[0]['error_code'] == 'oss_import_in_progress', again
    row = _ledger('recording/race2.m4a')
    assert row.status == 'importing' and row.attempts == 2
    assert w.recording_count(w.admin_id) == count
