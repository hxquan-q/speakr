"""T04 acceptance: cancel path (A), age window (B), summary slot (C) and the
SPR-11/SPR-12 regressions; the quiet DEBUG log checks are in
tests/test_t04_fixes_log.py. Shared fixture/helpers: tests/t04_fixes_support.py.

A: a canceled catch-up summary keeps the recording COMPLETED with its original
completed_at and runs no finishing steps (queued, running, the fallback of the
running cancel and the after_transcription control).
B: an object without a usable LastModified is skipped with a finite window and
kept last without a limit.
C: one active summary slot per recording across job types and connections;
no attempt count when no job is created; enqueue errors keep the committed
count; the manual clearing and job share one write transaction.
The SPR-11/SPR-12 regressions are in tests/test_t04_spr.py.

SHARED-DB: the world fixture in tests/t04_fixes_support.py removes its rows.
"""

import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine, update
from sqlalchemy.orm import sessionmaker

from src.app import app, db
from src.models import Event, ProcessingJob, Recording, SystemSetting, User
from src.services import job_cancel, llm_config, reprocessing, scheduled_oss_autosummary as scheduled
from src.services import summary_job_slot
from src.services.job_queue import job_queue
import src.tasks.processing as proc
from tests.t04_fixes_support import (  # noqa: F401 (fixture re-export)
    COMPLETED_AT, _claim, _fresh, _jobs, _rec, _setting, world,
)


@contextmanager
def _no_finishing():
    """Record any finishing side effect a cancel must not run."""
    seen = {'export': [], 'inquire': [], 'shares': [], 'events': [], 'notices': []}
    with patch.object(proc, 'export_recording', side_effect=lambda *a: seen['export'].append(a)), \
            patch.object(proc, 'queue_inquire_chunks', side_effect=lambda *a: seen['inquire'].append(a)), \
            patch.object(proc, 'apply_team_tag_auto_shares', side_effect=lambda *a: seen['shares'].append(a)), \
            patch.object(proc, 'extract_events_from_transcript', side_effect=lambda *a: seen['events'].append(a)), \
            patch.object(job_queue, '_emit_completion_webhook', side_effect=lambda *a: seen['notices'].append('done_hook')), \
            patch.object(job_queue, '_emit_completion_email', side_effect=lambda *a: seen['notices'].append('done_mail')), \
            patch.object(job_queue, '_emit_failure_webhook', side_effect=lambda *a: seen['notices'].append('fail_hook')), \
            patch.object(job_queue, '_emit_failure_email', side_effect=lambda *a: seen['notices'].append('fail_mail')):
        yield seen


# --- A: the canonical cancel paths of a catch-up summary ----------------------

def test_a1_queued_catch_up_cancel_keeps_completed_at_and_runs_no_finishing(world):
    with app.app_context():
        rec = _rec(world)
        jid = reprocessing.queue_catch_up_summary(rec, db.session.get(User, world['admin']))
        # queue set SUMMARIZING; a cancel must put it back with the old time
        assert _fresh(Recording, rec.id).status == 'SUMMARIZING'
        with _no_finishing() as seen, patch.object(proc, 'finish_processing') as fin:
            assert job_cancel.cancel_job(jid) == 'removed'
        out = _fresh(Recording, rec.id)
        assert out.status == 'COMPLETED' and out.completed_at == COMPLETED_AT
        assert not fin.called
        assert all(v == [] for v in seen.values()), seen
        assert _jobs(rec.id) == []


def test_a2_running_catch_up_cancel_and_fallback_keep_completed_at(world):
    with app.app_context():
        rec = _rec(world)
        jid = reprocessing.queue_catch_up_summary(rec, db.session.get(User, world['admin']))
        job = _claim(jid)
        with _no_finishing() as seen, patch.object(proc, 'finish_processing') as fin, \
                patch.object(job_cancel, 'settle_recording', side_effect=RuntimeError('boom')):
            job_cancel.finish_canceled_job(job.id, rec.id, None, job_created_at=job.created_at)
        out = _fresh(Recording, rec.id)
        assert out.status == 'COMPLETED' and out.completed_at == COMPLETED_AT
        assert not fin.called and all(v == [] for v in seen.values()), seen
        assert _fresh(ProcessingJob, jid) is None


def test_a3_direct_settle_running_catch_up_keeps_completed_at(world):
    with app.app_context():
        rec = _rec(world)
        jid = reprocessing.queue_catch_up_summary(rec, db.session.get(User, world['admin']))
        job = _claim(jid)
        view = SimpleNamespace(id=job.id, job_type=job.job_type, recording_id=job.recording_id,
                               user_id=job.user_id, restore_state=job.restore_state,
                               provider_task=job.provider_task, params=job.params)
        settled = _fresh(Recording, rec.id)
        with patch.object(proc, 'finish_processing') as fin:
            outcome = job_cancel.settle_recording(settled, view, ran=True)
            db.session.commit()
        out = _fresh(Recording, rec.id)
        assert outcome == 'kept' and out.status == 'COMPLETED'
        assert out.completed_at == COMPLETED_AT and not fin.called


def test_a4_control_after_transcription_cancel_still_runs_finish_processing(world):
    with app.app_context():
        rec = _rec(world, status='SUMMARIZING', summary=None)
        jid = job_queue.enqueue(world['admin'], rec.id, 'summarize',
                                params={'after_transcription': True})
        job = _claim(jid)
        view = SimpleNamespace(id=job.id, job_type=job.job_type, recording_id=job.recording_id,
                               user_id=job.user_id, restore_state=job.restore_state,
                               provider_task=job.provider_task, params=job.params)
        with patch.object(proc, 'finish_processing') as fin:
            outcome = job_cancel.settle_recording(_fresh(Recording, rec.id), view, ran=True)
        assert outcome == 'kept' and fin.called


# --- B: the LastModified window ----------------------------------------------

def _b_config():
    from src.services.oss_import import OssImportConfig
    return OssImportConfig(enabled=True, prefix='recording/', stability_seconds=30,
                           importing_timeout_seconds=600, max_import_per_request=50,
                           storage_prefix='recordings/')


def _b_cfg(max_age_hours):
    return scheduled.Config(enabled=True, interval_seconds=600, max_age_hours=max_age_hours,
                            max_per_run=5, max_import_attempts=3, max_summaries_per_run=5,
                            max_summary_attempts=3)


def test_b_missing_and_unparseable_last_modified_are_skipped_only_with_a_finite_window(world, monkeypatch):
    now = datetime.utcnow()
    good = now - timedelta(hours=1)
    objects = [
        {'Key': 'recording/ok.mp3', 'ETag': '"1"', 'LastModified': good},
        {'Key': 'recording/none.mp3', 'ETag': '"2"'},
        {'Key': 'recording/str.mp3', 'ETag': '"3"', 'LastModified': 'not-a-date'},
        {'Key': 'recording/int.mp3', 'ETag': '"4"', 'LastModified': 12345},
        {'Key': 'recording/old.mp3', 'ETag': '"5"', 'LastModified': now - timedelta(hours=48)},
    ]
    cfg = _b_config()
    with app.app_context():
        cands, skipped = scheduled._import_candidates(objects, cfg, 'b', now, _b_cfg(24))
        assert [k for _, k in cands] == ['recording/ok.mp3'], cands
        assert skipped == 4, skipped

        cands2, skipped2 = scheduled._import_candidates(objects, cfg, 'b', now, _b_cfg(0))
        assert [k for _, k in cands2] == [
            'recording/old.mp3', 'recording/ok.mp3',
            'recording/int.mp3', 'recording/none.mp3', 'recording/str.mp3'], cands2
        assert skipped2 == 0
        assert all(m is None for m, _ in cands2[2:])
        assert all(m is None for m, _ in cands2[2:])

        # _import_skip itself never raises for those shapes
        for obj in objects:
            scheduled._import_skip(obj, cfg, {}, now, _b_cfg(24))
            scheduled._import_skip(obj, cfg, {}, now, _b_cfg(0))


def test_b_normal_last_modified_behaviour_is_unchanged(world):
    now = datetime.utcnow()
    objects = [
        {'Key': 'recording/fresh.mp3', 'ETag': '"a"', 'LastModified': now - timedelta(seconds=5)},
        {'Key': 'recording/new.mp3', 'ETag': '"b"', 'LastModified': now - timedelta(hours=1)},
        {'Key': 'recording/older.mp3', 'ETag': '"c"', 'LastModified': now - timedelta(hours=10)},
        {'Key': 'recording/too_old.mp3', 'ETag': '"d"', 'LastModified': now - timedelta(hours=30)},
    ]
    with app.app_context():
        cands, skipped = scheduled._import_candidates(objects, _b_config(), 'b', now, _b_cfg(24))
        assert [k for _, k in cands] == ['recording/older.mp3', 'recording/new.mp3'], cands
        assert skipped == 2


# --- C: the one active summary slot -------------------------------------------

def test_c1_active_reprocess_summary_blocks_catch_up_without_counting(world):
    with app.app_context():
        rec = _rec(world, attempts=1)
        db.session.add(ProcessingJob(user_id=world['admin'], recording_id=rec.id,
                                     job_type='reprocess_summary', status='queued', params='{}'))
        db.session.commit()
        before_id = _jobs(rec.id)[0].id
        res = reprocessing.queue_catch_up_summary(_fresh(Recording, rec.id), db.session.get(User, world['admin']))
        assert res is None
        out = _fresh(Recording, rec.id)
        assert out.auto_summary_attempts == 1
        jobs = _jobs(rec.id)
        assert [(j.id, j.job_type) for j in jobs] == [(before_id, 'reprocess_summary')]


@pytest.mark.parametrize('active_type,params', [
    ('summarize', '{"after_transcription": true}'),
    ('summarize', '{"after_transcription": true, "catch_up": true}'),
    ('summarize', '{}'),
])
def test_c2_active_summarize_blocks_catch_up_without_counting_or_touching_it(world, active_type, params):
    with app.app_context():
        rec = _rec(world, attempts=2)
        db.session.add(ProcessingJob(user_id=world['admin'], recording_id=rec.id,
                                     job_type=active_type, status='processing', params=params))
        db.session.commit()
        existing = _jobs(rec.id)[0]
        res = reprocessing.queue_catch_up_summary(_fresh(Recording, rec.id), db.session.get(User, world['admin']))
        assert res is None
        out = _fresh(Recording, rec.id)
        assert out.auto_summary_attempts == 2
        jobs = _jobs(rec.id)
        assert len(jobs) == 1 and jobs[0].id == existing.id and jobs[0].params == params


def test_c3_manual_first_refuses_auto_and_leaves_the_manual_job_alone(world, monkeypatch):
    with app.app_context():
        rec = _rec(world, summary='[Summary generation failed: old]')
        _setting(world, scheduled.SINCE_KEY, '2026-01-01T00:00:00.000000Z')
        _setting(world, 'disable_auto_summarization', 'false', setting_type='boolean')
        with patch.object(llm_config, 'is_configured', return_value=True):
            manual_id = reprocessing.queue_summary_reprocess(
                _fresh(Recording, rec.id), db.session.get(User, world['admin']))
        manual = _fresh(ProcessingJob, manual_id)
        manual_row = (manual.id, manual.job_type, manual.status, manual.params, manual.restore_state)
        # put the recording back in the shape the scheduler takes (a cleared summary place)
        rec = _fresh(Recording, rec.id)
        rec.summary = '[Summary generation failed: old]'
        db.session.commit()
        with patch.object(llm_config, 'is_configured', return_value=True):
            queued = scheduled._run_catch_up_summary_cycle(scheduled.load_config(), datetime(2026, 1, 1))
        assert queued == 0
        out = _fresh(Recording, rec.id)
        assert out.auto_summary_attempts in (None, 0)
        manual_after = _fresh(ProcessingJob, manual_id)
        assert (manual_after.id, manual_after.job_type, manual_after.status, manual_after.params,
                manual_after.restore_state) == manual_row
        assert [(j.id, j.job_type) for j in _jobs(rec.id)] == [(manual_id, 'reprocess_summary')]


def test_c4_auto_first_refuses_manual_and_clears_nothing(world):
    # T7 (L2 fixture): a catch-up candidate carries a failure placeholder, not a
    # usable summary, so the automatic catch-up is still wanted and creates the
    # job that then blocks the manual reprocess.
    with app.app_context():
        rec = _rec(world, summary='[Summary generation failed: Original summary]')
        db.session.add(Event(recording_id=rec.id, title='Keep me', start_datetime=COMPLETED_AT))
        db.session.commit()
        jid = reprocessing.queue_catch_up_summary(_fresh(Recording, rec.id), db.session.get(User, world['admin']))
        assert jid is not None
        with patch.object(llm_config, 'is_configured', return_value=True):
            with pytest.raises(reprocessing.ReprocessError) as info:
                reprocessing.queue_summary_reprocess(_fresh(Recording, rec.id), db.session.get(User, world['admin']))
        assert info.value.code == 'recording_already_processing'
        out = _fresh(Recording, rec.id)
        assert out.summary == '[Summary generation failed: Original summary]'
        assert Event.query.filter_by(recording_id=rec.id).count() == 1
        assert [(j.id, j.job_type) for j in _jobs(rec.id)] == [(jid, 'summarize')]


def test_c5_auto_committing_between_manual_precheck_and_clearing_refuses_manual_and_keeps_the_summary(world):
    """SPR-10: inject the automatic catch-up right before the manual write
    transaction takes its lock; the manual is refused and the summary/events
    stay. T8 (L2 fixture): the recording holds a failure placeholder so the
    injected catch-up is still wanted and commits its job."""
    with app.app_context():
        rec = _rec(world, summary='[Summary generation failed: Original summary]')
        db.session.add(Event(recording_id=rec.id, title='Keep me', start_datetime=COMPLETED_AT))
        db.session.commit()
        rid = rec.id
        original_lock = summary_job_slot.lock_recording
        injected = {}
        injector_threads = set()

        def inject_auto(recording_id):
            if not injected and threading.current_thread() not in injector_threads:
                def submit():
                    with app.app_context():
                        injected['auto'] = reprocessing.queue_catch_up_summary(
                            db.session.get(Recording, rid), db.session.get(User, world['admin']))
                t = threading.Thread(target=submit, daemon=True)
                injector_threads.add(t)
                injected['started'] = True
                t.start()
                t.join(30)
            return original_lock(recording_id)

        with patch.object(summary_job_slot, 'lock_recording', side_effect=inject_auto), \
                patch.object(llm_config, 'is_configured', return_value=True):
            with pytest.raises(reprocessing.ReprocessError) as info:
                reprocessing.queue_summary_reprocess(
                    db.session.get(Recording, rid), db.session.get(User, world['admin']))
        assert info.value.code == 'recording_already_processing'
        assert injected.get('auto') is not None
        db.session.expire_all()
        out = db.session.get(Recording, rid)
        assert out.summary == '[Summary generation failed: Original summary]'
        assert Event.query.filter_by(recording_id=rid).count() == 1
        jobs = _jobs(rid)
        assert len(jobs) == 1 and jobs[0].job_type == 'summarize'


def test_c6_same_and_cross_type_enqueue_returns_the_existing_job_and_creates_none(world):
    with app.app_context():
        rec = _rec(world, summary=None)
        job_queue.init_app(app)
        first = job_queue.enqueue(world['admin'], rec.id, 'summarize', params={'after_transcription': True})
        second = job_queue.enqueue(world['admin'], rec.id, 'reprocess_summary', params={'user_id': world['admin']})
        third = job_queue.enqueue(world['admin'], rec.id, 'summarize', params={'after_transcription': True})
        assert first == second == third
        jobs = _jobs(rec.id)
        assert len(jobs) == 1 and jobs[0].job_type == 'summarize'
        # other job types still coexist (no regression of same-type dedupe scope)
        rec2 = _rec(world, summary=None)
        t_id = job_queue.enqueue(world['admin'], rec2.id, 'transcribe')
        s_id = job_queue.enqueue(world['admin'], rec2.id, 'summarize', params={'after_transcription': True})
        assert t_id != s_id
        assert sorted(j.job_type for j in _jobs(rec2.id)) == ['summarize', 'transcribe']


def test_c6b_created_job_id_tells_a_new_job_from_a_reused_one(world):
    with app.app_context():
        job_queue.init_app(app)
        rec = _rec(world, summary=None)
        summary_job_slot.begin()
        jid = job_queue.enqueue(world['admin'], rec.id, 'summarize', params={'after_transcription': True})
        assert summary_job_slot.created_job_id() == jid
        summary_job_slot.begin()
        reused = job_queue.enqueue(world['admin'], rec.id, 'reprocess_summary', params={'user_id': world['admin']})
        assert reused == jid and summary_job_slot.created_job_id() is None


def test_c7_enqueue_error_keeps_the_count_and_the_earlier_count_is_not_rolled_back(world):
    """L4: the second candidate's enqueue raises; the first candidate's
    committed count stays 1 and the second candidate's increment is taken back
    (0)."""
    with app.app_context():
        first = _rec(world, summary=None, created_at=datetime(2026, 6, 2))
        second = _rec(world, summary=None, created_at=datetime(2026, 6, 3))
        _setting(world, scheduled.SINCE_KEY, '2026-01-01T00:00:00.000000Z')
        _setting(world, 'disable_auto_summarization', 'false', setting_type='boolean')
        real_enqueue = job_queue.enqueue
        calls = []

        def flaky(*args, **kwargs):
            calls.append(kwargs.get('recording_id'))
            if len(calls) == 2:
                raise RuntimeError('database is locked')
            return real_enqueue(*args, **kwargs)

        with patch.object(llm_config, 'is_configured', return_value=True), \
                patch.object(job_queue, 'enqueue', side_effect=flaky):
            queued = scheduled._run_catch_up_summary_cycle(scheduled.load_config(), datetime(2026, 1, 1))
        assert queued == 1 and len(calls) == 2
        db.session.expire_all()
        assert db.session.get(Recording, first.id).auto_summary_attempts == 1
        assert ProcessingJob.query.filter_by(recording_id=first.id, job_type='summarize').count() == 1
        assert db.session.get(Recording, second.id).auto_summary_attempts == 0
        assert ProcessingJob.query.filter_by(recording_id=second.id).count() == 0


def test_c8_two_connections_cannot_both_queue_a_summary_job(world):
    """SPR-08: two independent SQLAlchemy engines against the same database."""
    with app.app_context():
        rec = _rec(world, summary='[Summary generation failed: old]')
        rid, uid = rec.id, world['admin']
        uri = app.config['SQLALCHEMY_DATABASE_URI']
        eng_a = create_engine(uri, connect_args={'timeout': 30, 'check_same_thread': False})
        eng_b = create_engine(uri, connect_args={'timeout': 30, 'check_same_thread': False})
        try:
            sa, sb = sessionmaker(bind=eng_a), sessionmaker(bind=eng_b)
            s_a, s_b = sa(), sb()
            # Connection A holds the recording-row write lock (what enqueue does
            # inside its transaction); connection B's write waits for it.
            s_a.execute(update(Recording).where(Recording.id == rid).values(updated_at=Recording.updated_at))
            s_a.add(ProcessingJob(user_id=uid, recording_id=rid, job_type='summarize', status='queued',
                                  params='{"after_transcription": true, "catch_up": true}'))
            s_a.flush()
            done = {}

            def other():
                t0 = time.time()
                s_b.execute(update(Recording).where(Recording.id == rid).values(updated_at=Recording.updated_at))
                s_b.flush()
                done['blocked'] = round(time.time() - t0, 2)
                existing = s_b.query(ProcessingJob).filter(
                    ProcessingJob.recording_id == rid, ProcessingJob.status.in_(('queued', 'processing')),
                    ProcessingJob.job_type.in_(summary_job_slot.SUMMARY_JOB_TYPES)).first()
                done['existing'] = existing.id if existing else None
                s_b.commit()

            t = threading.Thread(target=other, daemon=True)
            t.start()
            time.sleep(0.4)
            assert t.is_alive(), 'the second writer must wait on the recording row write'
            s_a.commit()
            t.join(30)
            assert done.get('blocked') is not None and done.get('existing') is not None, done
            assert len(_jobs(rid)) == 1
        finally:
            eng_a.dispose()
            eng_b.dispose()


def test_c9_manual_reprocess_keeps_its_job_parameters_and_the_job_id(world):
    """The manual clearing and enqueue in one write transaction keep the
    restore state, params and job id the callers read."""
    with app.app_context():
        job_queue.init_app(app)
        rec = _rec(world, summary='Original summary')
        db.session.add(Event(recording_id=rec.id, title='Old', start_datetime=COMPLETED_AT))
        db.session.commit()
        with patch.object(llm_config, 'is_configured', return_value=True):
            jid = reprocessing.queue_summary_reprocess(
                _fresh(Recording, rec.id), db.session.get(User, world['admin']),
                custom_prompt='Focus on dates', prompt_mode='replace')
        job = _fresh(ProcessingJob, jid)
        assert job.job_type == 'reprocess_summary'
        params = __import__('json').loads(job.params)
        assert params['custom_prompt'] == 'Focus on dates' and params['user_id'] == world['admin']
        restore = __import__('json').loads(job.restore_state)
        assert restore['kind'] == 'summary' and restore['summary'] == 'Original summary'
        out = _fresh(Recording, rec.id)
        assert out.summary is None and out.status == 'SUMMARIZING'
        assert Event.query.filter_by(recording_id=rec.id).count() == 0
        # raw SQL from a new connection sees the same committed state
        with db.engine.connect() as conn:
            row = conn.execute(
                __import__('sqlalchemy').text(
                    'select summary, status from recording where id=:i'), {'i': rec.id}).first()
            assert row[0] is None and row[1] == 'SUMMARIZING'


def test_c9b_catch_up_restores_the_count_when_enqueue_reuses_an_existing_job(world):
    with app.app_context():
        rec = _rec(world, attempts=2)
        db.session.add(ProcessingJob(user_id=world['admin'], recording_id=rec.id,
                                     job_type='reprocess_summary', status='queued', params='{}'))
        db.session.commit()
        with patch.object(job_queue, 'enqueue', wraps=job_queue.enqueue) as spy:
            res = reprocessing.queue_catch_up_summary(
                _fresh(Recording, rec.id), db.session.get(User, world['admin']))
        assert res is None and spy.call_count == 1
        assert _fresh(Recording, rec.id).auto_summary_attempts == 2
        assert len(_jobs(rec.id)) == 1
