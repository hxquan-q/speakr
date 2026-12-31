"""
Covers the T02 part of 01-spec:

- AC-1 automatic import: every page listed, filtered (folder, non audio/video,
  imported, fresh importing placeholder, attempts at the cap,
  modified_recently, older than the age window), oldest first, at most
  max_per_run per pass, through oss_import.import_keys(max_attempts); a failed
  object is retried automatically until the cap while manual imports stay
  uncapped; no administrator / invalid prefix / no S3 skip; a placeholder held
  by a concurrent import is skipped, not duplicated.
- AC-4 catch-up summaries: candidates follow needs_summary_condition,
  created_at >= baseline, administrator owner whose auto_summarization is not
  False, attempts < cap, and no active summarize job; admin switch on or no
  text model skips the step; per-pass cap; order by attempts then created_at.

S3 is the local fake server of tests/oss_import_support.py (real boto3
client); no request leaves this host. SHARED-DB: every test removes the
users, recordings, ledger rows, jobs and settings it made.
"""

import hashlib
import logging
import os
import shutil
import subprocess
import tempfile
from datetime import datetime, timedelta

import pytest

from src.app import app, db
from src.models import (
    OssAutoImportObject, ProcessingJob, Recording, SystemSetting, User,
)
from src.services import llm_config, oss_import, oss_import_ledger as ledger
from src.services import reprocessing, scheduled_oss_autosummary as scheduled
from tests.oss_import_support import fake_s3, make_env, oss_world  # noqa: F401

PREFIX = 'recording/'
SINCE = '2026-01-01T00:00:00.000000Z'
_MEDIA = {}


def _media():
    """A short real mp3 (ffmpeg), made once per process: the pipeline probes
    and decodes the object, so arbitrary bytes would not import."""
    if 'mp3' not in _MEDIA:
        if not (shutil.which('ffmpeg') and shutil.which('ffprobe')):
            pytest.skip('needs ffmpeg and ffprobe to produce a real audio file')
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, 'clip.mp3')
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i',
                            'sine=frequency=440:duration=0.3', '-c:a', 'libmp3lame',
                            '-b:a', '64k', out], check=True)
            _MEDIA['mp3'] = open(out, 'rb').read()
    return _MEDIA['mp3']


def _set_scheduled(monkeypatch, **overrides):
    """Turn the scheduled task on (and override the given settings)."""
    monkeypatch.setenv('OSS_AUTO_IMPORT_SCHEDULED', 'true')
    for name, value in overrides.items():
        monkeypatch.setenv(f'OSS_AUTO_IMPORT_SCHEDULED_{name}', str(value))


def _put(w, key, *, age_seconds=600, body=None, etag=None):
    """Put one object modified age_seconds ago with a per-key ETag (the ledger
    row is looked up by key and ETag; real uploads differ per key too)."""
    raw = body if body is not None else _media()
    et = etag or hashlib.md5(key.encode() + raw).hexdigest()
    w.fake.store.put(key, raw, etag=et, age_seconds=age_seconds)
    return w.fake.store.objects[key]


def _row(w, key, etag=None):
    etag = etag if etag is not None else w.fake.store.objects[key]['etag']
    return OssAutoImportObject.query.filter_by(bucket=w.bucket, key=key, etag=etag).first()


def _count(w):
    return Recording.query.filter(Recording.user_id == w.admin_id).count()


def _jobs(rec_id):
    db.session.expire_all()
    return ProcessingJob.query.filter_by(recording_id=rec_id).order_by(ProcessingJob.id).all()


def _cleanup(w, *setting_keys):
    db.session.rollback()
    rec_ids = [r.id for r in Recording.query.filter(
        Recording.user_id.in_([w.admin_id, w.other_admin_id, w.normal_id])).all()]
    if rec_ids:
        ProcessingJob.query.filter(ProcessingJob.recording_id.in_(rec_ids)).delete(
            synchronize_session=False)
    for key in setting_keys:
        row = SystemSetting.query.filter_by(key=key).first()
        if row is not None:
            db.session.delete(row)
    db.session.commit()


def _world_fixture(summary):
    @pytest.fixture
    def _make(oss_world):
        w = oss_world
        _set_scheduled(w.monkeypatch)
        keys = ()
        if summary:
            w.monkeypatch.setattr(llm_config, 'is_configured', lambda role: True)
            with app.app_context():
                SystemSetting.set_setting(scheduled.SINCE_KEY, SINCE)
                SystemSetting.set_setting('disable_auto_summarization', 'false', setting_type='boolean')
            keys = (scheduled.SINCE_KEY, 'disable_auto_summarization')
        try:
            yield w
        finally:
            with app.app_context():
                _cleanup(w, *keys)
    return _make


world = _world_fixture(False)
summary_world = _world_fixture(True)


def test_import_lists_every_page_filters_and_imports_oldest_first(world):
    """All pages listed, skips filtered, oldest first, at most max_per_run."""
    w = world
    _set_scheduled(w.monkeypatch, MAX_PER_RUN=2)
    # Page size 2 forces the continuation-token loop over several pages.
    w.fake.store.list_page_size = 2
    # Ages are minutes apart and the fake server's Last-Modified header has 1 s
    # resolution: the order is decided by the age, not by the key.
    _put(w, 'recording/m_old.mp3', age_seconds=20 * 3600)
    _put(w, 'recording/k_old.mp3', age_seconds=19 * 3600)
    # Newer objects, still inside the 24h window and past the stability window.
    for i in range(4):
        _put(w, f'recording/n_new_{i}.mp3', age_seconds=1800 - i * 120)
    # Skips (inside the 24h window unless noted, so only their own rule excludes):
    _put(w, 'recording/dir/', age_seconds=5000, body=b'')             # folder
    _put(w, 'recording/notes.txt', age_seconds=5000, body=b't')       # extension
    _put(w, 'recording/imported.mp3', age_seconds=5000)               # imported
    _put(w, 'recording/holding.mp3', age_seconds=5000)                # fresh placeholder
    _put(w, 'recording/capped.mp3', age_seconds=5000)                 # attempts 3
    _put(w, 'recording/fresh.mp3', age_seconds=5)                     # modified_recently
    _put(w, 'recording/too_old.mp3', age_seconds=25 * 3600)           # outside 24h
    _put(w, 'other/outside.mp3', age_seconds=5000)                    # other prefix
    now = datetime.utcnow()
    for name, status, attempts, age in (
            ('imported', 'imported', 1, 10),
            ('holding', 'importing', 1, 10),
            ('capped', 'failed', 3, 100)):
        key = PREFIX + name + '.mp3'
        db.session.add(OssAutoImportObject(
            bucket=w.bucket, key=key, etag=w.fake.store.objects[key]['etag'], status=status,
            attempts=attempts, updated_at=now - timedelta(seconds=age)))
    db.session.commit()

    called = []
    real_import = oss_import.import_keys

    def spy(keys, max_attempts=None):
        called.append((list(keys), max_attempts))
        return real_import(keys, max_attempts=max_attempts)

    w.monkeypatch.setattr(oss_import, 'import_keys', spy)
    with app.app_context():
        first = scheduled.run_cycle()
        second = scheduled.run_cycle()

    assert first['skipped'] is None and first['error'] is None
    assert first['imported'] == 2 and second['imported'] == 2
    # Oldest first by LastModified: m_old (20h) before k_old (19h) even though
    # k sorts first by key; n_new_0 (30m) before n_new_1 (28m) ...
    assert called[0] == (['recording/m_old.mp3', 'recording/k_old.mp3'], 3), called
    assert called[1][0] == ['recording/n_new_0.mp3', 'recording/n_new_1.mp3'], called
    with app.app_context():
        assert _count(w) == 4
        # Pre-seeded rows were never touched:
        assert (_row(w, 'recording/imported.mp3').status,
                _row(w, 'recording/imported.mp3').attempts,
                _row(w, 'recording/imported.mp3').recording_id) == ('imported', 1, None)
        holding = _row(w, 'recording/holding.mp3')
        assert (holding.status, holding.attempts) == ('importing', 1)
        assert _row(w, 'recording/capped.mp3').attempts == 3
        assert _row(w, 'recording/fresh.mp3') is None
        rows = {r.key for r in OssAutoImportObject.query.filter_by(bucket=w.bucket).all()}
        for key in ('recording/too_old.mp3', 'recording/notes.txt', 'other/outside.mp3',
                    'recording/dir/'):
            assert key not in rows, key
        # Third pass takes the remaining two eligible objects.
        third = scheduled.run_cycle()
        assert third['imported'] == 2 and _count(w) == 6
        assert called[2][0] == ['recording/n_new_2.mp3', 'recording/n_new_3.mp3'], called


def test_modified_recently_is_imported_on_a_later_pass(world):
    w = world
    _put(w, 'recording/fresh.mp3', age_seconds=5)
    with app.app_context():
        first = scheduled.run_cycle()
        assert first['imported'] == 0 and _count(w) == 0
        # Once older than the stability window, the next pass takes it.
        w.fake.store.objects['recording/fresh.mp3']['last_modified'] -= timedelta(seconds=60)
        second = scheduled.run_cycle()
        assert second['imported'] == 1 and _count(w) == 1
        assert _row(w, 'recording/fresh.mp3').status == 'imported'


def test_failing_object_is_retried_until_the_attempt_cap_then_left_for_manual(world):
    w = world
    _put(w, 'recording/fail.mp3', age_seconds=600)
    w.fake.store.fail_downloads.add('recording/fail.mp3')
    with app.app_context():
        for attempt in (1, 2, 3):
            scheduled.run_cycle()
            db.session.expire_all()
            row = _row(w, 'recording/fail.mp3')
            assert (row.status, row.attempts) == ('failed', attempt), (attempt, row.status, row.attempts)
            assert _count(w) == 0
        # Pass 4: capped; the object is never even imported again.
        called = []
        real_one = oss_import.import_one
        w.monkeypatch.setattr(oss_import, 'import_one',
                              lambda *a, **k: called.append(1) or real_one(*a, **k))
        fourth = scheduled.run_cycle()
        assert fourth['imported'] == 0 and called == []
        db.session.expire_all()
        assert _row(w, 'recording/fail.mp3').attempts == 3

        # Manual import is not capped and succeeds now.
        w.fake.store.fail_downloads.discard('recording/fail.mp3')
        results, error = oss_import.import_keys(['recording/fail.mp3'])
        assert error is None and results[0]['status'] == 'imported', results
        row = _row(w, 'recording/fail.mp3')
        assert (row.status, row.attempts) == ('imported', 4)
        assert _count(w) == 1


def test_claim_row_refuses_the_automatic_claim_at_the_cap_but_manual_still_wins(world):
    w = world
    key = 'recording/race.mp3'
    obj = _put(w, key, age_seconds=600)
    now = datetime.utcnow()
    db.session.add(OssAutoImportObject(
        bucket=w.bucket, key=key, etag=obj['etag'], status='failed', attempts=3,
        updated_at=now - timedelta(seconds=100)))
    db.session.commit()
    with app.app_context():
        placeholder, code = ledger.claim_row(w.bucket, key, obj['etag'], 600, now, max_attempts=3)
        assert placeholder is None and code == 'oss_import_max_attempts', (placeholder, code)
        db.session.expire_all()
        assert _row(w, key).attempts == 3
        # Manual (no max_attempts) still claims it.
        placeholder, code = ledger.claim_row(w.bucket, key, obj['etag'], 600, now + timedelta(seconds=1))
        assert placeholder is not None and code is None
        db.session.expire_all()
        assert _row(w, key).attempts == 4
        # max_attempts=0 refuses even a new row.
        key2 = 'recording/zero.mp3'
        obj2 = _put(w, key2, age_seconds=600)
        placeholder, code = ledger.claim_row(w.bucket, key2, obj2['etag'], 600, now, max_attempts=0)
        assert placeholder is None and code == 'oss_import_max_attempts'
        db.session.expire_all()
        assert _row(w, key2) is None


def test_a_fresh_placeholder_from_a_concurrent_import_is_skipped_not_duplicated(world):
    w = world
    key = 'recording/busy.mp3'
    obj = _put(w, key, age_seconds=600)
    with app.app_context():
        # Another caller (the manual route) holds a fresh placeholder.
        placeholder, code = ledger.claim_row(w.bucket, key, obj['etag'], 600, datetime.utcnow())
        assert placeholder is not None and code is None
        summary = scheduled.run_cycle()
        assert summary['imported'] == 0
        db.session.expire_all()
        row = _row(w, key)
        assert (row.status, row.attempts) == ('importing', 1)
        assert _count(w) == 0
        # The placeholder expired (crashed import): the next pass takes over.
        row.updated_at = datetime.utcnow() - timedelta(seconds=900)
        db.session.commit()
        summary = scheduled.run_cycle()
        assert summary['imported'] == 1
        db.session.expire_all()
        assert _count(w) == 1
        assert _row(w, key).attempts == 2


def test_only_one_recording_when_a_manual_claim_raises_the_count_mid_pass(world):
    """Selection saw attempts=2; a manual import takes the row to 3 before the
    automatic claim. The max_attempts condition refuses the automatic claim."""
    w = world
    key = 'recording/late.mp3'
    obj = _put(w, key, age_seconds=600)
    db.session.add(OssAutoImportObject(
        bucket=w.bucket, key=key, etag=obj['etag'], status='failed', attempts=2,
        updated_at=datetime.utcnow() - timedelta(seconds=100)))
    db.session.commit()
    real_claim = ledger.claim_row

    def manual_first(bucket, k, etag, timeout, now, max_attempts=None):
        if max_attempts is not None:
            # A manual import claims (attempts -> 3, importing), fails, and
            # leaves a failed row at the cap.
            p, c = real_claim(bucket, k, etag, timeout, now)
            assert p is not None and c is None
            row = OssAutoImportObject.query.filter_by(bucket=bucket, key=k, etag=etag).one()
            row.status = 'failed'
            db.session.commit()
        return real_claim(bucket, k, etag, timeout, now, max_attempts=max_attempts)

    w.monkeypatch.setattr(ledger, 'claim_row', manual_first)
    with app.app_context():
        summary = scheduled.run_cycle()
        assert summary['imported'] == 0
        db.session.expire_all()
        row = _row(w, key)
        assert (row.status, row.attempts) == ('failed', 3), (row.status, row.attempts)
        assert _count(w) == 0


def test_missing_admin_invalid_prefix_and_no_s3_skip_import(world):
    w = world
    _put(w, 'recording/a.mp3', age_seconds=600)
    real_admin = oss_import._admin_user
    w.monkeypatch.setattr(oss_import, '_admin_user', lambda: None)
    with app.app_context():
        summary = scheduled.run_cycle()
        assert summary['skipped'] == 'no_admin'
        assert summary['imported'] == 0 and summary['summaries'] == 0 and _count(w) == 0
    w.monkeypatch.setattr(oss_import, '_admin_user', real_admin)
    make_env(w.monkeypatch, prefix='recordings/sub')
    with app.app_context():
        assert scheduled.run_cycle()['skipped'] == 'oss_import_prefix_invalid'
    make_env(w.monkeypatch)
    w.monkeypatch.setattr(w.storage, 's3', None)
    with app.app_context():
        summary = scheduled.run_cycle()
        assert summary['skipped'] == 'oss_import_not_configured' and summary['imported'] == 0
        assert _count(w) == 0


def test_zero_max_per_run_imports_nothing_and_zero_age_means_no_limit(world):
    w = world
    _set_scheduled(w.monkeypatch, MAX_PER_RUN=0)
    _put(w, 'recording/a.mp3', age_seconds=600)
    with app.app_context():
        assert scheduled.run_cycle()['imported'] == 0 and _count(w) == 0
    _set_scheduled(w.monkeypatch, MAX_PER_RUN=5, MAX_AGE_HOURS=0)
    _put(w, 'recording/ancient.mp3', age_seconds=30 * 24 * 3600)
    with app.app_context():
        summary = scheduled.run_cycle()
        # Both objects are eligible now: a.mp3 was skipped only by MAX_PER_RUN=0.
        assert summary['imported'] == 2 and _count(w) == 2


def test_log_lines_carry_counts_only_no_key_bucket_or_credentials(world, caplog):
    w = world
    _set_scheduled(w.monkeypatch, MAX_PER_RUN=2)
    keys = ['recording/secret-name-0.mp3', 'recording/secret-name-1.mp3',
            'recording/secret-name-2.mp3']
    for i, key in enumerate(keys):
        _put(w, key, age_seconds=600 + i)
    with caplog.at_level(logging.INFO):
        with app.app_context():
            scheduled.run_cycle()
    text = caplog.text
    assert 'Scheduled OSS import: candidates=3 imported=2 failed=0 skipped=0' in text
    for key in keys:
        assert key not in text
    assert w.bucket not in text
    assert 'fake-secret-key' not in text and 'fake-access-key' not in text
    assert '127.0.0.1' not in text and w.fake.endpoint not in text


WHEN = datetime(2026, 6, 1, 12, 0, 0)
SINCE_AT = datetime(2026, 1, 1, 0, 0, 0)


def _rec(w, owner_id, *, title='Catch-up', status='COMPLETED', transcription='word ' * 30,
         summary=None, created_at=WHEN, attempts=0, **extra):
    rec = Recording(user_id=owner_id, title=title, status=status, original_filename='c.mp3',
                    audio_path='local://c.mp3', transcription=transcription, summary=summary,
                    auto_summary_attempts=attempts, created_at=created_at, **extra)
    db.session.add(rec)
    db.session.commit()
    return rec


def test_catch_up_candidates_follow_every_rule(summary_world):
    w = summary_world
    with app.app_context():
        empty = _rec(w, w.admin_id, title='empty', created_at=SINCE_AT + timedelta(days=1))
        failed = _rec(w, w.admin_id, title='failed', created_at=SINCE_AT + timedelta(days=2),
                      summary='[Summary generation failed: Error code: 500]')
        # Excluded:
        _rec(w, w.admin_id, title='before', created_at=SINCE_AT - timedelta(seconds=1))
        _rec(w, w.normal_id, title='normal')
        _rec(w, w.other_admin_id, title='optout')
        db.session.get(User, w.other_admin_id).auto_summarization = False
        db.session.commit()
        _rec(w, w.admin_id, title='capped', attempts=3)
        active = _rec(w, w.admin_id, title='active')
        db.session.add(ProcessingJob(user_id=w.admin_id, recording_id=active.id,
                                     job_type='summarize', status='queued', params='{}'))
        _rec(w, w.admin_id, title='failed-transcript', transcription='ERROR_JSON: transcription failed',
             created_at=SINCE_AT + timedelta(days=3))
        _rec(w, w.admin_id, title='processing-summary', status='SUMMARIZING',
             created_at=SINCE_AT + timedelta(days=4))
        _rec(w, w.admin_id, title='has-summary', summary='A fine summary.',
             created_at=SINCE_AT + timedelta(days=5))
        db.session.commit()

        candidates = scheduled._catch_up_candidates(SINCE_AT, scheduled.load_config())
        assert [r.id for r in candidates] == [empty.id, failed.id]
        queued = scheduled._run_catch_up_summary_cycle(scheduled.load_config(), SINCE_AT)
        assert queued == 2
        for rec in (empty, failed):
            jobs = _jobs(rec.id)
            assert len(jobs) == 1 and jobs[0].job_type == 'summarize', jobs
            assert jobs[0].params == '{"after_transcription": true, "catch_up": true}'
        assert len(_jobs(active.id)) == 1


def test_catch_up_skips_when_no_baseline_admin_disabled_or_no_text_model(summary_world):
    w = summary_world
    with app.app_context():
        rec = _rec(w, w.admin_id)
        called = []
        w.monkeypatch.setattr(reprocessing, 'queue_catch_up_summary',
                              lambda recording, user: called.append(recording.id))
        # No baseline -> nothing.
        assert scheduled._run_catch_up_summary_cycle(scheduled.load_config(), None) == 0
        # Admin switch on -> whole step skipped.
        SystemSetting.set_setting('disable_auto_summarization', 'true', setting_type='boolean')
        assert scheduled._run_catch_up_summary_cycle(scheduled.load_config(), SINCE_AT) == 0
        # Text model not configured -> whole step skipped.
        SystemSetting.set_setting('disable_auto_summarization', 'false', setting_type='boolean')
        w.monkeypatch.setattr(llm_config, 'is_configured', lambda role: False)
        assert scheduled._run_catch_up_summary_cycle(scheduled.load_config(), SINCE_AT) == 0
        assert called == []
        assert _jobs(rec.id) == []


def test_catch_up_per_pass_cap_and_order_by_attempts_then_created_at(summary_world):
    w = summary_world
    with app.app_context():
        _set_scheduled(w.monkeypatch, MAX_SUMMARIES_PER_RUN=2)
        r_a2 = _rec(w, w.admin_id, title='a2', attempts=2, created_at=SINCE_AT + timedelta(days=1))
        r_a0_new = _rec(w, w.admin_id, title='a0-new', created_at=SINCE_AT + timedelta(days=4))
        r_a1 = _rec(w, w.admin_id, title='a1', attempts=1, created_at=SINCE_AT + timedelta(days=2))
        r_a0_old = _rec(w, w.admin_id, title='a0-old', created_at=SINCE_AT + timedelta(days=3))
        db.session.commit()

        assert scheduled._run_catch_up_summary_cycle(scheduled.load_config(), SINCE_AT) == 2
        remaining = scheduled._catch_up_candidates(SINCE_AT, scheduled.load_config())
        assert [r.id for r in remaining] == [r_a1.id, r_a2.id]
        assert len(_jobs(r_a0_old.id)) == 1 and len(_jobs(r_a0_new.id)) == 1
        assert _jobs(r_a1.id) == [] and _jobs(r_a2.id) == []


def test_zero_max_summaries_per_run_queues_nothing(summary_world):
    w = summary_world
    with app.app_context():
        _set_scheduled(w.monkeypatch, MAX_SUMMARIES_PER_RUN=0)
        rec = _rec(w, w.admin_id)
        assert scheduled._run_catch_up_summary_cycle(scheduled.load_config(), SINCE_AT) == 0
        assert _jobs(rec.id) == []


def test_an_active_job_blocks_a_second_queue_and_the_attempt_is_counted_once(summary_world):
    w = summary_world
    with app.app_context():
        rec = _rec(w, w.admin_id)
        for _ in range(2):
            scheduled._run_catch_up_summary_cycle(scheduled.load_config(), SINCE_AT)
        jobs = _jobs(rec.id)
        assert len(jobs) == 1, jobs
        db.session.expire_all()
        assert db.session.get(Recording, rec.id).auto_summary_attempts == 1


def test_default_cap_imports_five_oldest_per_pass(world):
    """AC-1 default: at most OSS_AUTO_IMPORT_SCHEDULED_MAX_PER_RUN (5) per pass."""
    w = world
    for i in range(7):
        _put(w, f'recording/obj_{i}.mp3', age_seconds=3600 - i * 180)
    with app.app_context():
        assert scheduled.run_cycle()['imported'] == 5
        db.session.expire_all()
        assert _count(w) == 5
        names = {r.original_filename for r in Recording.query.filter_by(user_id=w.admin_id).all()}
        # obj_0 oldest ... obj_4; obj_5 and obj_6 stay for the next pass.
        assert names == {f'obj_{i}.mp3' for i in range(5)}, names
        assert scheduled.run_cycle()['imported'] == 2
        assert _count(w) == 7
