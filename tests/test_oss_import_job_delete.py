"""OSS inbox import: deleting a failed job of an imported recording (CP3 F1).

An OSS import queues its transcription job as a new upload
(``is_new_upload=True``). A failed job of a new upload is deleted together
with its recording by ``src/services/job_actions.py``. That path used to
delete the Recording directly, bypassing the cleanup that
``recording_deletion.delete_recording_completely`` does for the OSS ledger
pointer and the recording's RecordingExternalRef rows. On SQLite (no FK
cascade, id reuse) the stale ref then attaches to the next recording that
reuses the id, and ``oss_import_ledger.find_existing_recording`` trusts it.

Expected before the fix: FAIL (the ref stays and points at the next
recording reusing the id).
"""

import subprocess
from datetime import datetime

from src.app import db
from src.models import (
    OssAutoImportObject, ProcessingJob, Recording, RecordingExternalRef,
)
from src.services import job_actions, oss_import, oss_import_ledger as ledger
from tests.oss_import_support import DEFAULT_BUCKET, fake_s3, make_env, oss_world  # noqa: F401


def _make_media(w, name):
    out = w.tmp_path / name
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i',
                    'sine=frequency=440:duration=1', '-c:a', 'aac', '-b:a', '64k',
                    str(out)], check=True)
    return out.read_bytes()


def _ledger(key):
    return (OssAutoImportObject.query.filter_by(bucket=DEFAULT_BUCKET, key=key)
            .order_by(OssAutoImportObject.id.desc()).first())


def test_deleting_a_failed_job_of_an_oss_recording_clears_refs_and_pointer(oss_world):
    w = oss_world
    w.object('recording/a.m4a', _make_media(w, 'a.m4a'), age_seconds=500)
    res_a, error = oss_import.import_keys(['recording/a.m4a'])
    assert error is None and res_a[0]['status'] == 'imported', res_a
    rec_a = res_a[0]['recording_id']
    etag_a = w.fake.store.objects['recording/a.m4a']['etag']

    job = ProcessingJob.query.filter_by(recording_id=rec_a, job_type='transcribe').one()
    assert job.is_new_upload is True
    job_id = job.id
    job.status = 'failed'
    job.error_message = 'transcription failed'
    job.completed_at = datetime.utcnow()
    db.session.commit()

    # The queue's delete for a failed new upload (the path every owner/admin
    # job route calls).
    outcome = job_actions.delete(job_id, w.admin)
    assert outcome.ok, outcome
    assert outcome.result == 'deleted' and outcome.recording_deleted is True

    db.session.expire_all()
    assert db.session.get(Recording, rec_a) is None
    assert db.session.get(ProcessingJob, job_id) is None
    assert RecordingExternalRef.query.filter(
        RecordingExternalRef.recording_id == rec_a,
        RecordingExternalRef.system == 'oss-import').count() == 0
    row_a = _ledger('recording/a.m4a')
    assert row_a is not None, 'the ledger row must be kept'
    assert row_a.status == 'imported'
    assert row_a.recording_id is None

    # A later recording reuses the free id; a's external ref must not attach
    # to it, and find_existing_recording for a must not answer b.
    w.object('recording/b.m4a', _make_media(w, 'b.m4a'), age_seconds=400)
    res_b, error = oss_import.import_keys(['recording/b.m4a'])
    assert error is None and res_b[0]['status'] == 'imported', res_b
    rec_b = res_b[0]['recording_id']
    assert rec_b == rec_a  # SQLite reused the id
    refs_b = RecordingExternalRef.query.filter_by(recording_id=rec_b).all()
    assert {r.ref for r in refs_b} == {
        ledger.external_ref_token(w.bucket, 'recording/b.m4a',
                                  w.fake.store.objects['recording/b.m4a']['etag'])}
    assert ledger.find_existing_recording(w.bucket, 'recording/a.m4a', etag_a, w.admin) is None
    found_b = ledger.find_existing_recording(
        w.bucket, 'recording/b.m4a', w.fake.store.objects['recording/b.m4a']['etag'], w.admin)
    assert found_b is not None and found_b.id == rec_b

    # a's object is still imported (its ledger row is kept) and is never
    # imported into b's recording.
    again_a, error = oss_import.import_keys(['recording/a.m4a'])
    assert error is None and again_a[0]['error_code'] == 'oss_import_already_imported', again_a
    assert again_a[0]['recording_id'] is None
    assert w.recording_count(w.admin_id) == 1
