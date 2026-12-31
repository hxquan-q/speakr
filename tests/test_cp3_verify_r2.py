"""CP3 R2 (cp3_test_double_fix) verification: L3 early-exit identity check
(deleted / reused recording is not written), M9 catch-up failure exit keeps
completed_at (NULL stays NULL), L6 failure terminal state dispatches the
deferred follow-up once (after_transcription and catch-up).

Fixture/helpers: tests/cp3_verify_support.py.
"""

from datetime import datetime
from unittest.mock import patch

import pytest

from src.app import app, db
from src.models import ProcessingJob, Recording, User
from src.services import llm_config, reprocessing, scheduled_oss_autosummary as scheduled
from src.services.job_queue import job_queue as queue
import src.tasks.processing as proc
from tests.oss_import_support import fake_s3, make_env, oss_world  # noqa: F401
from tests.cp3_verify_support import (  # noqa: F401 (fixture re-exports)
    COMPLETED_AT, MARK_CODE, MARK_NAME, MARK_TRANS, SINCE, SINCE_DT, TRANS, _CodeError,
    _all_text, _auto_rec, _claim, _fresh, _jobs, _rec, _reply, w,
)


class _PermanentError(Exception):
    permanent = True


def _quiet_patches():
    return (patch.object(queue, '_emit_failure_webhook'),
            patch.object(queue, '_emit_failure_email'),
            patch.object(queue, '_emit_completion_webhook'),
            patch.object(queue, '_emit_completion_email'),
            patch.object(proc, 'ENABLE_AUTO_EXPORT', False),
            patch.object(proc, 'ENABLE_INQUIRE_MODE', False),
            patch('src.services.webhook_dispatch.emit_summary_result'),
            patch('src.services.webhook_dispatch.emit_webhook_event'))


def _claim_catch_up(w, rec):
    with patch.object(llm_config, 'is_configured', return_value=True):
        jid = reprocessing.queue_catch_up_summary(_fresh(Recording, rec.id), db.session.get(User, w['admin']))
    assert jid is not None
    return _claim(jid)


def _llm_fails_on_first_call(rid, w, message='Error code: 403 - forbidden'):
    """call_llm_completion side effect: an edit defers the follow-up while the
    summary job runs, then the LLM fails with a permanent error."""
    seen = {'llm': 0}

    def llm(*a, **k):
        seen['llm'] += 1
        row = _fresh(Recording, rid)
        row.follow_up_summary_user_id = w['admin']
        db.session.commit()
        raise _PermanentError(message)

    return llm, seen


def _run_with(llm, jid, before):
    patches = _quiet_patches()
    for p in patches:
        p.start()
    try:
        with patch.object(llm_config, 'is_configured', return_value=True), \
                patch.object(proc, 'call_llm_completion', side_effect=llm), before:
            queue._process_job(_fresh(ProcessingJob, jid))
    finally:
        for p in patches:
            p.stop()


def _assert_one_active_successor(rec_id, jid, w):
    db.session.expire_all()
    jobs = _jobs(rec_id)
    failed = [j for j in jobs if j.id == jid]
    assert len(failed) == 1 and failed[0].status == 'failed'
    active = [j for j in jobs if j.status in ('queued', 'processing')]
    assert len(active) == 1, [(j.id, j.job_type, j.status) for j in jobs]
    assert active[0].job_type == 'summarize' and active[0].status == 'queued'
    assert active[0].id != jid and active[0].user_id == w['admin']
    assert len(jobs) == 2


# --- L3 (R2): the early exit does not write onto a deleted / reused row -----

@pytest.mark.parametrize('mutate', ['deleted', 'reused'])
def test_l3_early_exit_writes_nothing_when_the_recording_is_deleted_or_reused(w, mutate):
    """SPR-29(2)/R2-L3: the early exit commits through
    _check_recording_before_commit. Right before that check another connection
    deletes the row (or deletes it and a new upload takes the id, #597):
    nothing is written back, the queue's existing RecordingDeletedDuringJob
    branch drops the job (no retry, no failure report), and no LLM call was
    made (so the early branch, not the failure branch, was hit)."""
    with app.app_context():
        w['setting'](scheduled.SINCE_KEY, SINCE)
        w['setting']('disable_auto_summarization', 'false', setting_type='boolean')
        rec = _rec(w, summary='[Summary generation failed: old]', created_at=datetime(2026, 6, 2))
        job = _claim_catch_up(w, rec)
        row = _fresh(Recording, rec.id)
        row.summary = 'A usable summary arrived.'
        db.session.commit()
        calls = {'llm': [], 'configured': []}
        real_check = proc._check_recording_before_commit
        injected = {'done': False}

        def other_conn_row(conn):
            conn.execute(Recording.__table__.delete().where(Recording.__table__.c.id == rec.id))
            if mutate == 'reused':
                conn.execute(Recording.__table__.insert().values(
                    id=rec.id, user_id=w['admin'], title='New upload', status='QUEUED',
                    transcription='new upload', summary=None, error_message=None,
                    original_filename='new.mp3', created_at=datetime(2026, 6, 3)))

        def check_with_concurrent_delete(recording_id, created_at):
            if not injected['done']:
                injected['done'] = True
                with db.engine.begin() as conn:
                    other_conn_row(conn)
            return real_check(recording_id, created_at)

        def is_configured(*a, **k):
            calls['configured'].append(1)
            return True

        patches = _quiet_patches()
        for p in patches:
            p.start()
        try:
            with patch.object(llm_config, 'is_configured', side_effect=is_configured), \
                    patch.object(proc, 'call_llm_completion', side_effect=lambda *a, **k: calls['llm'].append(1)), \
                    patch.object(proc, '_check_recording_before_commit', side_effect=check_with_concurrent_delete):
                queue._process_job(job)
        finally:
            for p in patches:
                p.stop()

    with app.app_context():
        assert injected['done'] is True
        assert calls['llm'] == [], 'the early branch must return before any LLM call'
        assert calls['configured'] == [], 'the early branch returns before llm_config'
        if mutate == 'deleted':
            assert _fresh(Recording, rec.id) is None
        else:
            rec_after = _fresh(Recording, rec.id)
            assert rec_after is not None
            assert rec_after.title == 'New upload' and rec_after.status == 'QUEUED'
            assert rec_after.transcription == 'new upload'
            assert rec_after.summary is None and rec_after.error_message is None
            assert rec_after.completed_at is None
            assert rec_after.created_at == datetime(2026, 6, 3)
        assert ProcessingJob.query.filter_by(recording_id=rec.id).count() == 0, 'the stale job is dropped'


# --- M9 (R2): catch-up failure keeps completed_at (NULL stays NULL) ---------

@pytest.mark.parametrize('completed_at', [COMPLETED_AT, None], ids=['original', 'null'])
def test_m9_catch_up_failure_keeps_completed_at_null_or_original(w, completed_at):
    """R2-M9: a catch-up job whose LLM step fails ends COMPLETED with
    completed_at exactly as it was: NULL stays NULL, a value stays the value."""
    with app.app_context():
        w['setting'](scheduled.SINCE_KEY, SINCE)
        w['setting']('disable_auto_summarization', 'false', setting_type='boolean')
        rec = _rec(w, summary='[Summary generation failed: old]', completed_at=completed_at)
        job = _claim_catch_up(w, rec)

        def boom(*a, **k):
            raise RuntimeError('Error code: 500 - server error')

        patches = _quiet_patches()
        for p in patches:
            p.start()
        try:
            with patch.object(llm_config, 'is_configured', return_value=True), \
                    patch.object(proc, 'call_llm_completion', side_effect=boom):
                queue._process_job(job)
        finally:
            for p in patches:
                p.stop()
        out = _fresh(Recording, rec.id)
        assert out.status == 'COMPLETED', out.status
        assert out.completed_at == completed_at, (out.completed_at, completed_at)
        assert out.summary.startswith('[Summary generation failed:'), out.summary
        assert 'Error code: 500' in out.summary
        assert _fresh(ProcessingJob, job.id).status == 'failed'
        assert _jobs(rec.id)[0].job_type == 'summarize' and len(_jobs(rec.id)) == 1


# --- L6 (R2): failure terminal state dispatches the deferred summary once ----

def test_l6_after_transcription_failure_queues_the_deferred_summary_once(w):
    """R2-L6 + SPR-29(1): an after_transcription summary fails permanently
    while an edit deferred a summary. The failure is stored and the old job is
    finished (old job failed; the recording COMPLETED then SUMMARIZING because
    the successor was queued after the finishing); exactly one successor
    summarize job is active; the deferred is cleared; a second dispatch adds
    nothing."""
    with app.app_context():
        rec = _rec(w, status='SUMMARIZING', summary='[Summary generation failed: old]')
        jid = queue.enqueue(w['admin'], rec.id, 'summarize', params={'after_transcription': True})
        _claim(jid)
        llm, seen = _llm_fails_on_first_call(rec.id, w)
        _run_with(llm, jid, patch.object(proc, 'finish_processing', wraps=proc.finish_processing))
        assert seen['llm'] == 1
        _assert_one_active_successor(rec.id, jid, w)
        out = _fresh(Recording, rec.id)
        assert out.status == 'SUMMARIZING', out.status
        assert out.follow_up_summary_user_id is None
        assert out.summary.startswith('[Summary generation failed:'), out.summary
        # R2-M9 only keeps the catch-up's completed_at; the failed auto-summary
        # finishes COMPLETED with the current time as before (#583).
        assert out.completed_at is not None
        from src.services import summary_job_slot
        summary_job_slot.dispatch_deferred_follow_up('summarize', rec.id)
        assert len(_jobs(rec.id)) == 2


def test_l6_catch_up_failure_queues_the_deferred_summary_once(w):
    """R2-L6: a catch-up job fails while an edit deferred a summary: exactly one
    successor summarize job is queued, the deferred is cleared, completed_at
    keeps its value, a second dispatch adds nothing."""
    with app.app_context():
        w['setting'](scheduled.SINCE_KEY, SINCE)
        w['setting']('disable_auto_summarization', 'false', setting_type='boolean')
        rec = _rec(w, summary='[Summary generation failed: old]', completed_at=COMPLETED_AT)
        with patch.object(llm_config, 'is_configured', return_value=True):
            jid = reprocessing.queue_catch_up_summary(_fresh(Recording, rec.id), db.session.get(User, w['admin']))
        _claim(jid)
        llm, seen = _llm_fails_on_first_call(rec.id, w)
        _run_with(llm, jid, patch.object(proc, 'finish_processing', wraps=proc.finish_processing))
        assert seen['llm'] == 1
        _assert_one_active_successor(rec.id, jid, w)
        out = _fresh(Recording, rec.id)
        assert out.status == 'SUMMARIZING', out.status
        assert out.follow_up_summary_user_id is None
        assert out.completed_at == COMPLETED_AT
        assert out.summary.startswith('[Summary generation failed:'), out.summary
        from src.services import summary_job_slot
        summary_job_slot.dispatch_deferred_follow_up('summarize', rec.id)
        assert len(_jobs(rec.id)) == 2
