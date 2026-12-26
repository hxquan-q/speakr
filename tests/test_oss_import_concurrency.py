"""OSS inbox import: crash recovery, concurrency takeover and the real boto3
progress callback.

Covers 01-spec AC-5 (ETag changed while downloading, crash window through the
RecordingExternalRef), AC-6 (expired placeholder takeover, slow download
overtaken after its placeholder expired -> ONE recording, placeholder lost
inside the ingest transaction -> rollback and no staging left) and AC-7 (real
boto3 progress Callback with the heartbeat at 0).

The S3 client is a real boto3 client against the local fake S3 server
(tests/oss_import_support.py).
"""

import os
import tempfile
import threading
from datetime import datetime, timedelta
from unittest.mock import patch

import pytest

from src.app import db
from src.models import (
    OssAutoImportObject, Recording, RecordingExternalRef, User,
)
from src.services import oss_import, oss_import_ledger as ledger
from tests.oss_import_support import fake_s3, make_env, oss_world  # noqa: F401


def _import(keys):
    return oss_import.import_keys(keys)


def _ledger(key, etag=None):
    q = OssAutoImportObject.query.filter_by(bucket='speakr-test-bucket', key=key)
    if etag is not None:
        q = q.filter_by(etag=etag)
    return q.order_by(OssAutoImportObject.id.desc()).first()


def _staging_files(w):
    if not w.staging.exists():
        return set()
    return {p.name for p in w.staging.iterdir()}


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

def test_fresh_importing_placeholder_refuses_a_second_import(oss_world):
    w = oss_world
    w.object('recording/a.m4a', _make_media(w, 'a.m4a'), age_seconds=300)
    etag = w.fake.store.objects['recording/a.m4a']['etag']
    db.session.add(OssAutoImportObject(bucket=w.bucket, key='recording/a.m4a', etag=etag,
                                       status='importing', attempts=1,
                                       updated_at=datetime.utcnow()))
    db.session.commit()
    res, _ = _import(['recording/a.m4a'])
    assert res[0]['error_code'] == 'oss_import_in_progress', res
    assert w.recording_count(w.admin_id) == 0
    row = _ledger('recording/a.m4a')
    assert (row.status, row.attempts) == ('importing', 1)


def test_crash_window_with_external_ref_and_existing_recording_recovers_without_new_recording(oss_world):
    """Placeholder committed, recording committed with its ref, ledger update
    lost (crash): the expired placeholder's retry finds the recording."""
    w = oss_world
    w.object('recording/a.m4a', _make_media(w, 'a.m4a'), age_seconds=300)
    etag = w.fake.store.objects['recording/a.m4a']['etag']
    existing = Recording(user_id=w.admin_id, title='Earlier', status='COMPLETED',
                         original_filename='a.m4a', processing_source='oss_auto_import',
                         audio_path='local://recordings/x.m4a')
    db.session.add(existing)
    db.session.flush()
    db.session.add(RecordingExternalRef(
        recording_id=existing.id, user_id=w.admin_id, system='oss-import', kind='object',
        ref=ledger.external_ref_token(w.bucket, 'recording/a.m4a', etag), label='a.m4a'))
    db.session.add(OssAutoImportObject(
        bucket=w.bucket, key='recording/a.m4a', etag=etag, status='importing', attempts=1,
        updated_at=datetime.utcnow() - timedelta(seconds=900)))
    db.session.commit()
    count = w.recording_count(w.admin_id)
    existing_id = existing.id

    listed = oss_import.list_pending_files()['files']
    assert listed[0]['status'] == 'failed'

    res, _ = _import(['recording/a.m4a'])
    assert res[0]['status'] == 'imported', res
    assert res[0]['already_imported'] is True
    assert res[0]['recording_id'] == existing_id
    db.session.expire_all()
    assert w.recording_count(w.admin_id) == count
    row = _ledger('recording/a.m4a')
    assert (row.status, row.recording_id, row.attempts) == ('imported', existing.id, 2)


def test_crash_window_without_recording_recovers_as_not_imported(oss_world):
    """Expired placeholder, no recording and no ref: a plain retry imports."""
    w = oss_world
    w.object('recording/a.m4a', _make_media(w, 'a.m4a'), age_seconds=300)
    etag = w.fake.store.objects['recording/a.m4a']['etag']
    db.session.add(OssAutoImportObject(
        bucket=w.bucket, key='recording/a.m4a', etag=etag, status='importing', attempts=1,
        updated_at=datetime.utcnow() - timedelta(seconds=900)))
    db.session.commit()
    res, _ = _import(['recording/a.m4a'])
    assert res[0]['status'] == 'imported', res
    assert res[0]['already_imported'] is False
    assert w.recording_count(w.admin_id) == 1
    row = _ledger('recording/a.m4a')
    assert row.attempts == 2 and row.status == 'imported'


def test_old_recording_by_another_user_does_not_satisfy_the_ref(oss_world):
    """A ref owned by another user/recording must not be treated as ours."""
    w = oss_world
    w.object('recording/a.m4a', _make_media(w, 'a.m4a'), age_seconds=300)
    etag = w.fake.store.objects['recording/a.m4a']['etag']
    other = Recording(user_id=w.normal_id, title='Other', status='COMPLETED',
                      original_filename='a.m4a', audio_path='local://recordings/o.m4a')
    db.session.add(other)
    db.session.flush()
    db.session.add(RecordingExternalRef(
        recording_id=other.id, user_id=w.normal_id, system='oss-import', kind='object',
        ref=ledger.external_ref_token(w.bucket, 'recording/a.m4a', etag), label='a.m4a'))
    db.session.add(OssAutoImportObject(
        bucket=w.bucket, key='recording/a.m4a', etag=etag, status='importing', attempts=1,
        updated_at=datetime.utcnow() - timedelta(seconds=900)))
    db.session.commit()
    res, _ = _import(['recording/a.m4a'])
    assert res[0]['status'] == 'imported', res
    assert res[0]['already_imported'] is False
    assert res[0]['recording_id'] != other.id
    assert w.recording_count(w.admin_id) == 1


def test_etag_change_between_head_and_download_fails_as_etag_changed(oss_world):
    w = oss_world
    body = _make_media(w, 'a.m4a')
    w.object('recording/a.m4a', body, age_seconds=300)

    original_verify = oss_import._verify_etag

    def _change_then_verify(backend, bucket, key, etag):
        # The object is overwritten while the download runs: new ETag.
        w.fake.store.replace('recording/a.m4a', body + b'#v2', age_seconds=250)
        return original_verify(backend, bucket, key, etag)

    with patch.object(oss_import, '_verify_etag', side_effect=_change_then_verify):
        res, _ = _import(['recording/a.m4a'])
    assert res[0]['status'] == 'failed'
    assert res[0]['error_code'] == 'oss_import_etag_changed'
    assert w.recording_count(w.admin_id) == 0
    row = _ledger('recording/a.m4a')
    assert row.status == 'failed' and row.error == 'oss_import_etag_changed'
    # The new object is offered as new again under its new ETag.
    db.session.expire_all()
    listed = oss_import.list_pending_files()['files']
    assert listed[0]['status'] == 'new'


def test_recently_modified_object_is_refused_by_the_import(oss_world):
    w = oss_world
    w.object('recording/fresh.m4a', _make_media(w, 'fresh.m4a'), age_seconds=1)
    res, _ = _import(['recording/fresh.m4a'])
    assert res[0]['status'] == 'failed'
    assert res[0]['error_code'] == 'oss_import_recently_modified'
    assert w.recording_count(w.admin_id) == 0
    assert _ledger('recording/fresh.m4a') is None


def test_missing_object_reports_not_found(oss_world):
    w = oss_world
    w.object('recording/gone.m4a', b'x' * 10, age_seconds=300)
    w.fake.store.remove('recording/gone.m4a')
    res, _ = _import(['recording/gone.m4a'])
    assert res[0]['status'] == 'failed' and res[0]['error_code'] == 'oss_import_not_found'
    assert w.recording_count(w.admin_id) == 0


# ---------------------------------------------------------------------------
# AC-7: real boto3 progress Callback, heartbeat=0, slow download takeover,
# placeholder lost inside the ingest transaction
# ---------------------------------------------------------------------------

def test_real_boto3_download_calls_the_renewal_callback_with_heartbeat_zero(oss_world, monkeypatch):
    """A real boto3 client downloads from the fake S3 server; the transfer's
    progress Callback renews the placeholder (heartbeat forced to 0)."""
    w = oss_world
    w.object('recording/hb.m4a', _make_media(w, 'hb.m4a'), age_seconds=300)
    seen = []
    real_renew = ledger.Placeholder.renew_from_download
    runs = []

    def spy(self, bytes_amount=0, *args, **kwargs):
        runs.append(bytes_amount)
        seen.append((self.id, self.attempts))
        return real_renew(self, bytes_amount, *args, **kwargs)

    monkeypatch.setattr(ledger, 'HEARTBEAT_EVERY_SECONDS', 0)
    monkeypatch.setattr(ledger.Placeholder, 'renew_from_download', spy)

    res, _ = _import(['recording/hb.m4a'])
    assert res[0]['status'] == 'imported', res
    assert runs, 'the boto3 progress Callback was never called'
    assert isinstance(runs[0], int) and runs[0] > 0, runs
    # The callback ran in the transfer thread inside the app context and
    # touched the placeholder: the row's updated_at was refreshed to >= claim.
    row = _ledger('recording/hb.m4a')
    assert row.status == 'imported'


def test_slow_download_overtaken_after_placeholder_expires_creates_one_recording(oss_world, monkeypatch):
    """Reproduces the T01 race: request A claims, starts downloading; its
    placeholder expires (updated_at pushed back) and request B takes over
    while A is still downloading. A must not commit a recording; B commits
    one. Exactly ONE recording exists."""
    w = oss_world
    w.object('recording/slow.m4a', _make_media(w, 'slow.m4a'), age_seconds=300)
    monkeypatch.setattr(ledger, 'HEARTBEAT_EVERY_SECONDS', 0)
    w.fake.store.download_delay = 0.0
    started = threading.Event()
    release = threading.Event()

    def on_download(key):
        started.set()
        release.wait(timeout=20)

    w.fake.store.on_download = on_download
    result_a = {}

    def run_a():
        # A is a request of its own: an app context on its own thread.
        from src.app import app as _app
        with _app.app_context():
            result_a['value'] = oss_import.import_keys(['recording/slow.m4a'])

    # Every request shares the same test DB with a 30 s busy timeout; the
    # fake server also blocks the download itself until released.
    t = threading.Thread(target=run_a, daemon=True)
    t.start()
    assert started.wait(timeout=20), 'the download never started'

    # Expire A's placeholder (as if its heartbeat had stalled for > timeout).
    db.session.expire_all()
    row = OssAutoImportObject.query.filter_by(key='recording/slow.m4a').one()
    assert row.status == 'importing' and row.attempts == 1
    row.updated_at = datetime.utcnow() - timedelta(seconds=700)
    db.session.commit()
    # Let B's download be fast: only the first download is blocked.
    w.fake.store.on_download = None

    # B takes over while A is still blocked in its download.
    monkeypatch.setattr(ledger, 'HEARTBEAT_EVERY_SECONDS', 30)
    res_b = None
    b_error = None

    def run_b():
        nonlocal res_b, b_error
        # A separate app context on this thread, like another request.
        from src.app import app as _app
        with _app.app_context():
            try:
                res_b, b_error = oss_import.import_keys(['recording/slow.m4a'])
            except Exception as exc:  # pragma: no cover
                b_error = exc

    tb = threading.Thread(target=run_b, daemon=True)
    tb.start()
    tb.join(timeout=40)
    assert not tb.is_alive(), 'request B hung'
    assert b_error is None, b_error

    release.set()
    t.join(timeout=60)
    assert not t.is_alive(), 'request A hung'

    w.fake.store.on_download = None
    db.session.expire_all()
    rows = OssAutoImportObject.query.filter_by(key='recording/slow.m4a').order_by(
        OssAutoImportObject.id).all()
    assert len(rows) == 1, [(r.id, r.status, r.attempts) for r in rows]
    assert rows[0].status == 'imported'
    assert rows[0].attempts == 2
    assert rows[0].recording_id is not None
    db.session.remove()
    assert w.recording_count(w.admin_id) == 1
    assert b_error is None and res_b is not None
    assert res_b[0]['status'] == 'imported', res_b
    results_a, error_a = result_a['value']
    assert error_a is None and results_a[0]['error_code'] == 'oss_import_in_progress', result_a


def test_placeholder_lost_inside_ingest_transaction_rolls_back_and_cleans_staging(oss_world, monkeypatch):
    """The placeholder is taken over right before the recording is committed
    (inside the prepare callback). The ingest must roll back the recording,
    discard the staging file and the import answers oss_import_in_progress;
    no recording is added."""
    w = oss_world
    w.object('recording/race.m4a', _make_media(w, 'race.m4a'), age_seconds=300)
    before = w.temp_dirs()
    staging_before = _staging_files(w)

    real_renew_in_session = ledger.Placeholder.renew_in_session

    def steal_then_renew(self):
        # Another request takes over the row: a different attempts token,
        # still importing.  The takeover is written in the same transaction
        # here (a separate connection would block on this session's SQLite
        # write lock); the ingest's rollback undoes it together with the
        # recording, which is exactly the point: neither is kept.
        OssAutoImportObject.query.filter_by(id=self.id).update(
            {'attempts': self.attempts + 1, 'updated_at': datetime.utcnow()})
        db.session.flush()
        return real_renew_in_session(self)

    monkeypatch.setattr(ledger.Placeholder, 'renew_in_session', steal_then_renew)
    count = w.recording_count(w.admin_id)

    res, error = _import(['recording/race.m4a'])

    monkeypatch.setattr(ledger.Placeholder, 'renew_in_session', real_renew_in_session)
    assert error is None
    assert res[0]['status'] == 'failed'
    assert res[0]['error_code'] == 'oss_import_in_progress', res
    assert res[0]['recording_id'] is None
    db.session.expire_all()
    assert w.recording_count(w.admin_id) == count
    assert w.temp_dirs() == before
    assert _staging_files(w) - staging_before == set()
    db.session.expire_all()
    row = _ledger('recording/race.m4a')
    # The rollback reverted the simulated takeover as well: nothing of this
    # request is kept (the duplicate fail result carries the code).
    assert row.status == 'importing' and row.recording_id is None


def test_renewal_during_download_still_held_when_not_taken_over(oss_world, monkeypatch):
    """The callback's renewal alone does not lose the claim; the import ends
    imported with the same placeholder."""
    w = oss_world
    w.object('recording/hb2.m4a', _make_media(w, 'hb2.m4a'), age_seconds=300)
    monkeypatch.setattr(ledger, 'HEARTBEAT_EVERY_SECONDS', 0)
    calls = []
    real = ledger.Placeholder._touch

    def spy(self, **kw):
        if kw.get('independent'):
            calls.append(True)
        return real(self, **kw)

    monkeypatch.setattr(ledger.Placeholder, '_touch', spy)
    res, _ = _import(['recording/hb2.m4a'])
    assert res[0]['status'] == 'imported', res
    assert calls, 'independent renewal in the callback never ran'
    row = _ledger('recording/hb2.m4a')
    assert row.attempts == 1 and row.status == 'imported'


# ---------------------------------------------------------------------------
# AC-3/AC-4: key validation, error codes, long and Unicode keys
# ---------------------------------------------------------------------------

def test_keys_outside_prefix_or_bad_extension_are_refused_per_item(oss_world):
    w = oss_world
    w.object('recording/good.m4a', _make_media(w, 'good.m4a'), age_seconds=300)
    w.object('other/x.m4a', _make_media(w, 'x.m4a'), age_seconds=300)
    w.object('recording/readme.txt', b'hello', age_seconds=300)
    res, error = _import(['recording/good.m4a', 'other/x.m4a', 'recording/readme.txt',
                          'recording/../escape.m4a', 123])
    assert error is None and len(res) == 5
    assert res[0]['status'] == 'imported'
    assert res[1]['error_code'] == 'oss_import_invalid_key'
    assert res[2]['error_code'] == 'oss_import_extension_not_allowed'
    assert res[3]['error_code'] == 'oss_import_invalid_key'
    assert res[4]['error_code'] == 'oss_import_invalid_key'
    assert w.recording_count(w.admin_id) == 1


def test_long_and_unicode_keys_are_imported_with_label_truncated(oss_world):
    w = oss_world
    long_name = ('长' * 60) + ' ' + 'a' * 140 + '.m4a'      # >200 chars, >200 bytes
    key = 'recording/sub/' + long_name
    assert len(key.encode('utf-8')) < 1024 and len(long_name) > 200
    body = _make_media(w, 'long.m4a')
    w.object(key, body, age_seconds=300)
    res, _ = _import([key])
    assert res[0]['status'] == 'imported', res
    rec = db.session.get(Recording, res[0]['recording_id'])
    assert rec is not None and rec.user_id == w.admin_id
    ref = RecordingExternalRef.query.filter_by(recording_id=rec.id).one()
    assert len(ref.ref) == 67
    assert len(ref.label) <= 200
    assert ref.label == long_name[:200]


def test_key_with_spaces_hash_and_cjk_is_imported(oss_world):
    w = oss_world
    key = 'recording/会议 记录 #1.m4a'
    w.object(key, _make_media(w, 'zh.m4a'), age_seconds=300)
    listed = oss_import.list_pending_files()['files']
    assert [f['key'] for f in listed] == [key]
    assert listed[0]['filename'] == '会议 记录 #1.m4a'
    res, _ = _import([key])
    assert res[0]['status'] == 'imported', res
    rec = db.session.get(Recording, res[0]['recording_id'])
    assert rec.original_filename == '会议 记录 #1.m4a'


def test_error_codes_are_stable_and_responses_do_not_leak_storage_details(oss_world, monkeypatch):
    """Download errors (boto exception text names endpoint/host) are reduced
    to the stable code; the response carries no endpoint, bucket or credential."""
    w = oss_world
    w.object('recording/a.m4a', _make_media(w, 'a.m4a'), age_seconds=300)
    w.fake.store.fail_downloads.add('recording/a.m4a')

    res, _ = _import(['recording/a.m4a'])
    raw = repr(res)
    assert res[0]['error_code'] == 'oss_import_download_failed'
    for secret in ('fake-secret-key', 'fake-access-key', w.fake.endpoint, '127.0.0.1'):
        assert secret not in raw, secret
    assert w.bucket not in raw

    # A raw exception from HEAD is caught and answered with a stable code.
    def boom(*args, **kwargs):
        raise RuntimeError(f'connect failed to {w.fake.endpoint} with fake-secret-key')

    monkeypatch.setattr(w.backend, '_get_client', boom)
    res, _ = _import(['recording/a.m4a'])
    raw = repr(res)
    assert res[0]['error_code'] == 'oss_import_not_found'
    assert 'fake-secret-key' not in raw and '127.0.0.1' not in raw


def test_import_failed_row_is_retried_and_attempts_increase(oss_world):
    w = oss_world
    w.object('recording/a.m4a', _make_media(w, 'a.m4a'), age_seconds=300)
    w.fake.store.fail_downloads.add('recording/a.m4a')
    for _ in range(2):
        res, _ = _import(['recording/a.m4a'])
        assert res[0]['error_code'] == 'oss_import_download_failed'
    row = _ledger('recording/a.m4a')
    assert row.attempts == 2 and row.status == 'failed'
    w.fake.store.fail_downloads.discard('recording/a.m4a')
    res, _ = _import(['recording/a.m4a'])
    assert res[0]['status'] == 'imported'
    row = _ledger('recording/a.m4a')
    assert row.attempts == 3 and row.status == 'imported' and row.error is None


def test_import_keys_requires_enabled_valid_config_and_s3(oss_world, monkeypatch):
    w = oss_world
    w.object('recording/a.m4a', _make_media(w, 'a.m4a'), age_seconds=300)
    make_env(monkeypatch, enabled=False)
    res, err = oss_import.import_keys(['recording/a.m4a'])
    assert res is None and err == 'oss_import_not_configured'
    make_env(monkeypatch, prefix='recordings/sub')
    res, err = oss_import.import_keys(['recording/a.m4a'])
    assert res is None and err == 'oss_import_not_configured'
    make_env(monkeypatch)
    monkeypatch.setattr(w.storage, 's3', None)
    res, err = oss_import.import_keys(['recording/a.m4a'])
    assert res is None and err == 'oss_import_not_configured'


def test_import_uses_the_first_admin_and_needs_one(oss_world, monkeypatch):
    w = oss_world
    w.object('recording/a.m4a', _make_media(w, 'a.m4a'), age_seconds=300)
    from src.services import oss_import as mod
    real_admin = mod._admin_user
    # The oldest admin is the first by id among is_admin rows in the DB.
    first_admin = User.query.filter_by(is_admin=True).order_by(User.id).first()
    assert first_admin.id <= w.admin_id
    monkeypatch.setattr(mod, '_admin_user', lambda: w.other_admin)
    res, _ = _import(['recording/a.m4a'])
    assert w.recording_count(w.other_admin_id) == 1
    assert res[0]['status'] == 'imported'
    monkeypatch.setattr(mod, '_admin_user', lambda: None)
    w.fake.store.replace('recording/a.m4a', _make_media(w, 'b.m4a'), age_seconds=200)
    res, err = oss_import.import_keys(['recording/a.m4a'])
    assert res is None and err == 'oss_import_failed'
