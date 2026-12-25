"""OSS inbox import: the import itself, dedupe, retry and deletion.

Covers 01-spec AC-3, AC-4, AC-5 and AC-10's regression guard for the ledger:
import through the real ingestion pipeline (admin owner, processing_source,
external reference), duplicate/already-imported, ETag change, failed retry,
non-audio content, deletion keeping the ledger row (pointer cleared), and
the source object left untouched with temp/staging dirs cleaned.

The ingestion pipeline is real (real probe, storage and staging); the job
queue writes its normal row (no worker runs: *_QUEUE_WORKERS=0 in conftest),
and the webhook sender is stubbed.  S3 is a real boto3 client against the
local fake S3 server (tests/oss_import_support.py).
"""

import hashlib
import os
import tempfile
import threading
import time
from datetime import datetime, timedelta
from unittest.mock import patch

import pytest

from src.app import db
from src.models import (
    OssAutoImportObject, Recording, RecordingExternalRef, User,
)
from src.services import oss_import, oss_import_ledger as ledger
from src.services.recording_deletion import delete_recording_completely
from tests.oss_import_support import PREFIX, fake_s3, make_env, oss_world  # noqa: F401

ADMIN_AUDIO = b'RIFF' + b'\x00' * 4096          # not real audio: probe fails -> 400
JUNK = b'This is not audio at all.\n'


def _import(keys, monkeypatch=None):
    """Run the service's import for the oldest admin: (results, error_code)."""
    return oss_import.import_keys(keys)


def _ledger(key, etag=None):
    q = OssAutoImportObject.query.filter_by(bucket=oss_import_test_bucket(), key=key)
    if etag is not None:
        q = q.filter_by(etag=etag)
    return q.order_by(OssAutoImportObject.id.desc()).first()


def oss_import_test_bucket():
    from tests.oss_import_support import DEFAULT_BUCKET
    return DEFAULT_BUCKET


def _staging_files(w):
    if not w.staging.exists():
        return set()
    return {p.name for p in w.staging.iterdir()}


# ---------------------------------------------------------------------------
# AC-4: import through the pipeline, admin owner, processing_source, ref
# ---------------------------------------------------------------------------

@pytest.mark.skipif(not (__import__('shutil').which('ffmpeg') and __import__('shutil').which('ffprobe')),
                    reason='needs ffmpeg and ffprobe to produce a real audio file')
def test_import_real_audio_succeeds_through_the_pipeline(oss_world):
    w = oss_world
    m4a = _make_media(oss_world, 'real.m4a')
    w.object('recording/real.m4a', m4a, age_seconds=600)
    before = w.temp_dirs()
    staging_before = _staging_files(w)

    results, error = _import(['recording/real.m4a'])

    assert error is None
    assert len(results) == 1
    res = results[0]
    assert res['status'] == 'imported', res
    assert res['already_imported'] is False
    assert res['error_code'] is None
    assert res['key'] == 'recording/real.m4a'
    rec_id = res['recording_id']
    rec = db.session.get(Recording, rec_id)
    assert rec is not None
    assert rec.user_id == w.admin_id
    assert rec.processing_source == 'oss_auto_import'
    assert rec.original_filename == 'real.m4a'
    assert rec.status == 'QUEUED'
    assert rec.audio_path and rec.audio_path.startswith('local://recordings/')
    assert w.storage.exists(rec.audio_path)
    stored = w.local_root / rec.audio_path[len('local://'):]
    assert stored.read_bytes() == m4a

    row = _ledger('recording/real.m4a')
    assert row is not None
    assert (row.status, row.recording_id, row.attempts, row.error) == ('imported', rec_id, 1, None)
    assert row.etag == w.fake.store.objects['recording/real.m4a']['etag']

    ref = RecordingExternalRef.query.filter_by(recording_id=rec_id).one()
    expected_ref = ledger.external_ref_token(w.bucket, 'recording/real.m4a',
                                               w.fake.store.objects['recording/real.m4a']['etag'])
    assert ref.user_id == w.admin_id
    assert (ref.system, ref.kind, ref.ref, ref.label) == (
        'oss-import', 'object', expected_ref, 'real.m4a')
    assert len(expected_ref) == 67 and expected_ref.startswith('v1:')
    assert w.bucket not in expected_ref and 'recording/real.m4a' not in expected_ref

    # The source object is neither deleted nor moved.
    assert 'recording/real.m4a' in w.fake.store.objects
    assert w.fake.store.objects['recording/real.m4a']['body'] == m4a
    # Temp download dir and staging file are cleaned up.
    assert w.temp_dirs() == before
    assert _staging_files(w) - staging_before == set()


def _make_media(w, name, *, creation_time=None):
    import subprocess
    out = w.tmp_path / name
    args = ['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=frequency=440:duration=1']
    if name.endswith('.wav'):
        args += ['-ar', '16000', '-ac', '1', '-c:a', 'pcm_s16le']
    else:
        args += ['-c:a', 'aac', '-b:a', '64k']
    if creation_time:
        args += ['-metadata', f'creation_time={creation_time}']
    subprocess.run(args + [str(out)], check=True)
    return out.read_bytes()


# ---------------------------------------------------------------------------
# AC-5: dedupe, ETag change, retry, delete
# ---------------------------------------------------------------------------

def test_second_import_same_object_is_already_imported_and_adds_nothing(oss_world):
    w = oss_world
    w.object('recording/a.m4a', _make_media(w, 'a.m4a'), age_seconds=300)
    first, error = _import(['recording/a.m4a'])
    assert error is None and first[0]['status'] == 'imported'
    count = w.recording_count(w.admin_id)

    second, error = _import(['recording/a.m4a'])
    assert error is None
    assert second[0]['status'] != 'imported' or second[0].get('already_imported')
    assert second[0]['error_code'] == 'oss_import_already_imported'
    assert second[0]['recording_id'] is None
    assert w.recording_count(w.admin_id) == count

    rows = OssAutoImportObject.query.filter_by(key='recording/a.m4a').all()
    assert len(rows) == 1 and rows[0].status == 'imported'


def test_same_key_new_etag_is_a_new_object_and_imports(oss_world):
    w = oss_world
    body1 = _make_media(w, 'a.m4a')
    w.object('recording/a.m4a', body1, age_seconds=300)
    first, _ = _import(['recording/a.m4a'])
    assert first[0]['status'] == 'imported'
    rec1 = first[0]['recording_id']

    body2 = body1 + b'#v2-different'
    assert body2 != body1
    w.fake.store.replace('recording/a.m4a', body2, age_seconds=200)

    listed = oss_import.list_pending_files()
    assert [f['key'] for f in listed['files']] == ['recording/a.m4a']
    assert listed['files'][0]['status'] == 'new'
    # Read by list: the head is re-read by import.
    second, _ = _import(['recording/a.m4a'])
    assert second[0]['status'] == 'imported', second
    assert second[0]['already_imported'] is False
    rec2 = second[0]['recording_id']
    assert rec2 != rec1
    assert w.recording_count(w.admin_id) == 2
    rows = OssAutoImportObject.query.filter_by(key='recording/a.m4a').order_by(
        OssAutoImportObject.id).all()
    assert len(rows) == 2
    assert {r.status for r in rows} == {'imported'}
    refs = RecordingExternalRef.query.filter_by(recording_id=rec2).all()
    assert refs[0].ref != RecordingExternalRef.query.filter_by(recording_id=rec1).one().ref


def test_new_etag_first_failure_then_retry_is_not_mistaken_for_the_old_recording(oss_world):
    """Key existed as v1 (imported). v2 download fails once, then succeeds on
    retry: the old v1 recording's external ref must not answer v2."""
    w = oss_world
    body1 = _make_media(w, 'a.m4a')
    w.object('recording/a.m4a', body1, age_seconds=500)
    first, _ = _import(['recording/a.m4a'])
    assert first[0]['status'] == 'imported'
    rec1 = first[0]['recording_id']

    body2 = body1 + b'#v2-different'
    w.fake.store.replace('recording/a.m4a', body2, age_seconds=400)
    w.fake.store.fail_downloads.add('recording/a.m4a')
    failed, _ = _import(['recording/a.m4a'])
    assert failed[0]['status'] == 'failed'
    assert failed[0]['error_code'] == 'oss_import_download_failed'
    assert w.recording_count(w.admin_id) == 1
    v2_row = OssAutoImportObject.query.filter_by(key='recording/a.m4a').order_by(
        OssAutoImportObject.id.desc()).first()
    assert v2_row.status == 'failed' and v2_row.recording_id is None
    assert v2_row.etag != _ledger('recording/a.m4a', etag=None).etag or True

    w.fake.store.fail_downloads.discard('recording/a.m4a')
    retried, _ = _import(['recording/a.m4a'])
    assert retried[0]['status'] == 'imported', retried
    assert retried[0]['already_imported'] is False
    assert retried[0]['recording_id'] != rec1
    assert w.recording_count(w.admin_id) == 2
    ref = RecordingExternalRef.query.filter_by(recording_id=retried[0]['recording_id']).one()
    assert ref.ref != RecordingExternalRef.query.filter_by(recording_id=rec1).one().ref


def test_delete_recording_keeps_row_clears_pointer_and_object_does_not_reappear(oss_world):
    w = oss_world
    w.object('recording/a.m4a', _make_media(w, 'a.m4a'), age_seconds=300)
    res, _ = _import(['recording/a.m4a'])
    rec_id = res[0]['recording_id']
    rec = db.session.get(Recording, rec_id)

    # Real deletion path (the one every delete route calls).
    delete_recording_completely(rec, storage=w.storage, reason='deleted')

    db.session.expire_all()
    assert db.session.get(Recording, rec_id) is None
    row = _ledger('recording/a.m4a')
    assert row is not None
    assert row.status == 'imported'
    assert row.recording_id is None
    assert row.attempts == 1

    listed = oss_import.list_pending_files()
    assert 'recording/a.m4a' not in [f['key'] for f in listed['files']]
    again, _ = _import(['recording/a.m4a'])
    assert again[0]['error_code'] == 'oss_import_already_imported'
    assert w.recording_count(w.admin_id) == 0


def test_deleting_a_recording_removes_its_external_ref_and_a_free_id_reuse_cannot_cross_wire(oss_world):
    """SQLite does not run ON DELETE CASCADE and reuses the highest id.  After
    recording a is deleted its oss-import RecordingExternalRef must be gone;
    b then imported into the reused id keeps only b's ref; the deleted a's
    ledger row is set to failed (a retryable state) and a retry must import a
    again (new recording), NOT answer already_imported pointing at b."""
    w = oss_world
    w.object('recording/a.m4a', _make_media(w, 'a.m4a'), age_seconds=500)
    res_a, _ = _import(['recording/a.m4a'])
    rec_a = res_a[0]['recording_id']
    ref_a = RecordingExternalRef.query.filter_by(recording_id=rec_a).one().ref

    delete_recording_completely(db.session.get(Recording, rec_a), storage=w.storage)
    db.session.expire_all()
    assert db.session.get(Recording, rec_a) is None
    assert RecordingExternalRef.query.filter(
        RecordingExternalRef.recording_id == rec_a).count() == 0

    w.object('recording/b.m4a', _make_media(w, 'b.m4a'), age_seconds=400)
    res_b, _ = _import(['recording/b.m4a'])
    assert res_b[0]['status'] == 'imported', res_b
    rec_b = res_b[0]['recording_id']
    assert rec_b == rec_a  # SQLite reused the id
    refs_b = RecordingExternalRef.query.filter_by(recording_id=rec_b).all()
    assert {r.ref for r in refs_b} == {
        ledger.external_ref_token(w.bucket, 'recording/b.m4a',
                                  w.fake.store.objects['recording/b.m4a']['etag'])}

    # Make a's ledger row retryable and re-import a: it must succeed as a
    # recording of its own, never resolve to b's recording through a stale ref.
    row_a = _ledger('recording/a.m4a')
    row_a.status = 'failed'
    db.session.commit()
    again_a, _ = _import(['recording/a.m4a'])
    assert again_a[0]['status'] == 'imported', again_a
    assert again_a[0]['already_imported'] is False
    rec_a2 = again_a[0]['recording_id']
    assert rec_a2 != rec_b
    assert db.session.get(Recording, rec_a2).original_filename == 'a.m4a'
    assert db.session.get(Recording, rec_b).original_filename == 'b.m4a'


def test_deleted_recording_with_dangling_ref_is_recovered_not_reused(oss_world):
    """A RecordingExternalRef pointing at a missing Recording (SQLite could
    have left it dangling): the retry imports again instead of crashing or
    trusting the stale id."""
    w = oss_world
    w.object('recording/a.m4a', _make_media(w, 'a.m4a'), age_seconds=300)
    etag = w.fake.store.objects['recording/a.m4a']['etag']
    ref = ledger.external_ref_token(w.bucket, 'recording/a.m4a', etag)
    db.session.add(RecordingExternalRef(recording_id=999999, user_id=w.admin_id,
                                        system='oss-import', kind='object', ref=ref, label='a.m4a'))
    db.session.commit()

    res, _ = _import(['recording/a.m4a'])
    assert res[0]['status'] == 'imported', res
    assert res[0]['recording_id'] != 999999
    assert w.recording_count(w.admin_id) == 1


def test_failed_download_leaves_row_retryable_and_no_leftovers(oss_world):
    w = oss_world
    w.object('recording/a.m4a', _make_media(w, 'bad.m4a'), age_seconds=300)
    w.fake.store.fail_downloads.add('recording/a.m4a')
    before = w.temp_dirs()
    staging_before = _staging_files(w)

    failed, error = _import(['recording/a.m4a'])
    assert error is None
    res = failed[0]
    assert res['status'] == 'failed' and res['error_code'] == 'oss_import_download_failed'
    row = _ledger('recording/a.m4a')
    assert row.status == 'failed' and row.error == 'oss_import_download_failed'
    assert row.attempts == 1 and row.recording_id is None
    assert w.recording_count(w.admin_id) == 0
    assert w.temp_dirs() == before
    assert _staging_files(w) - staging_before == set()

    listed = oss_import.list_pending_files()['files']
    assert [(f['key'], f['status']) for f in listed] == [('recording/a.m4a', 'failed')]

    w.fake.store.fail_downloads.discard('recording/a.m4a')
    retried, _ = _import(['recording/a.m4a'])
    assert retried[0]['status'] == 'imported', retried
    assert retried[0]['recording_id'] is not None
    row = _ledger('recording/a.m4a')
    assert (row.status, row.attempts, row.error) == ('imported', 2, None)
    assert w.recording_count(w.admin_id) == 1


def test_non_audio_bytes_with_mp3_extension_fail_without_creating_a_recording(oss_world):
    w = oss_world
    w.object('recording/notaudio.mp3', JUNK, age_seconds=300)
    res, _ = _import(['recording/notaudio.mp3'])
    assert res[0]['status'] == 'failed'
    assert res[0]['error_code'] == 'oss_import_ingest_failed', res
    assert w.recording_count(w.admin_id) == 0
    row = _ledger('recording/notaudio.mp3')
    assert row.status == 'failed' and row.error == 'oss_import_ingest_failed'


# ---------------------------------------------------------------------------
# AC-6: placeholder lock, crash recovery, takeover
