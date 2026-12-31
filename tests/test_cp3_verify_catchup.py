"""CP3 R1 final verification (cp3_verify), CATCH-UP/SLOT part: L2 (the row is
still wanted under the lock), L3 (worker re-check), L4 (a raise takes the
increment back), L5 (retry across the summary types), L6/M21 (deferred
follow-up after a summary job ends).

Fixture/helpers: tests/cp3_verify_support.py.
"""

import logging
import re
import threading
import time
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from src.app import app, db
from src.models import OssAutoImportObject, ProcessingJob, Recording, SystemSetting, User
from src.services import (auto_speaker_naming as naming, job_actions, job_cancel, job_queue,
                          llm_config, oss_import, oss_import_ledger as ledger, reprocessing,
                          scheduled_oss_autosummary as scheduled, s3_log_quiet)
from src.services import speaker_identification as ident
from src.services import summary_job_slot
from src.services.job_queue import job_queue as queue
import src.tasks.processing as proc
from src.utils import json_parser
from tests.oss_import_support import fake_s3, make_env, oss_world  # noqa: F401
from tests.cp3_verify_support import (  # noqa: F401 (fixture re-exports)
    COMPLETED_AT, MARK_CODE, MARK_NAME, MARK_TRANS, SINCE, SINCE_DT, TRANS, _CodeError,
    _all_text, _auto_rec, _claim, _fresh, _jobs, _rec, _reply, w,
)

# --- L2 (#1): catch-up still wanted check under the lock -------------------

def test_l2_usable_summary_arriving_before_catch_up_enqueue_means_no_job(w, monkeypatch):
    """L2: a usable summary written between the candidate query and the
    enqueue: enqueue returns None, no job, the count stays 0, and the usable
    summary is not touched. A missing/failed summary is still queued."""
    with app.app_context():
        w['setting'](scheduled.SINCE_KEY, SINCE)
        w['setting']('disable_auto_summarization', 'false', setting_type='boolean')
        rec = _rec(w, summary='[Summary generation failed: old]', created_at=datetime(2026, 6, 2))
        seen = {}
        real_candidates = scheduled._catch_up_candidates

        def stale_candidates(since, cfg):
            fresh = _fresh(Recording, rec.id)
            fresh.summary = 'A usable manual summary arrived.'
            db.session.commit()
            seen['hid'] = reprocessing.queue_catch_up_summary(fresh, db.session.get(User, w['admin']))
            return []

        with patch.object(llm_config, 'is_configured', return_value=True), \
                patch.object(scheduled, '_catch_up_candidates', side_effect=stale_candidates):
            queued = scheduled._run_catch_up_summary_cycle(scheduled.load_config(), SINCE_DT)
        assert queued == 0 and seen.get('hid') is None, seen
        out = _fresh(Recording, rec.id)
        assert out.summary == 'A usable manual summary arrived.'
        assert out.auto_summary_attempts == 0
        assert ProcessingJob.query.filter_by(recording_id=rec.id).count() == 0
        # a missing summary in the same state is still a candidate
        rec2 = _rec(w, summary=None, created_at=datetime(2026, 6, 3))
        with patch.object(llm_config, 'is_configured', return_value=True):
            queued2 = real_candidates and scheduled._run_catch_up_summary_cycle(scheduled.load_config(), SINCE_DT)
        assert queued2 == 1
        assert len(_jobs(rec2.id)) == 1 and _fresh(Recording, rec2.id).auto_summary_attempts == 1


def test_l2_placeholder_summary_is_still_queued_and_counted(w):
    """L2 negative: a failure placeholder is still a candidate (excluded only
    an active summary job, opt-out, pre-baseline)."""
    with app.app_context():
        w['setting'](scheduled.SINCE_KEY, SINCE)
        w['setting']('disable_auto_summarization', 'false', setting_type='boolean')
        rec = _rec(w, summary='[Summary generation failed: old]')
        with patch.object(llm_config, 'is_configured', return_value=True):
            jid = reprocessing.queue_catch_up_summary(_fresh(Recording, rec.id), db.session.get(User, w['admin']))
        assert jid is not None
        assert _fresh(Recording, rec.id).auto_summary_attempts == 1
        assert len(_jobs(rec.id)) == 1


# --- L3 (#2): worker re-check before any write -----------------------------

def test_l3_worker_skips_catch_up_when_a_usable_summary_arrived(w, monkeypatch):
    """L3 (R2): the catch-up job is queued on a failure placeholder; before the
    worker runs, a usable summary is saved. The worker returns at once and the
    recording is restored COMPLETED (not stuck SUMMARIZING): the summary, error
    message and prompt stay, completed_at keeps its value, no export/Inquire,
    no events/shares/notices, no LLM call."""
    with app.app_context():
        w['setting'](scheduled.SINCE_KEY, SINCE)
        w['setting']('disable_auto_summarization', 'false', setting_type='boolean')
        rec = _rec(w, summary='[Summary generation failed: old]')
        with patch.object(llm_config, 'is_configured', return_value=True):
            jid = reprocessing.queue_catch_up_summary(_fresh(Recording, rec.id), db.session.get(User, w['admin']))
        assert jid is not None
        row = _fresh(Recording, rec.id)
        row.summary = 'A usable summary arrived.'
        row.error_message = 'keep me'
        db.session.commit()
        job = _claim(jid)
        seen = {'export': [], 'inquire': [], 'llm': [], 'events': [], 'shares': [], 'notices': []}
        with patch.object(llm_config, 'is_configured', return_value=True), \
                patch.object(proc, 'call_llm_completion', side_effect=lambda *a, **k: seen['llm'].append(1) or _reply('x')), \
                patch.object(proc, 'export_recording', side_effect=lambda *a: seen['export'].append(a)), \
                patch.object(proc, 'queue_inquire_chunks', side_effect=lambda *a: seen['inquire'].append(a)), \
                patch.object(proc, 'extract_events_from_transcript', side_effect=lambda *a: seen['events'].append(a)), \
                patch.object(proc, 'apply_team_tag_auto_shares', side_effect=lambda *a: seen['shares'].append(a)), \
                patch.object(proc, 'ENABLE_AUTO_EXPORT', True), \
                patch.object(proc, 'ENABLE_INQUIRE_MODE', True), \
                patch.object(queue, '_emit_completion_webhook', side_effect=lambda *a: seen['notices'].append(a)), \
                patch.object(queue, '_emit_completion_email', side_effect=lambda *a: seen['notices'].append(a)), \
                patch.object(queue, '_emit_failure_webhook', side_effect=lambda *a: seen['notices'].append(a)), \
                patch.object(queue, '_emit_failure_email', side_effect=lambda *a: seen['notices'].append(a)), \
                patch('src.services.webhook_dispatch.emit_summary_result', side_effect=lambda *a, **k: seen['notices'].append(a)), \
                patch('src.services.webhook_dispatch.emit_webhook_event', side_effect=lambda *a, **k: seen['notices'].append(a)):
            queue._process_job(job)
        out = _fresh(Recording, rec.id)
        assert out.status == 'COMPLETED', out.status
        assert out.summary == 'A usable summary arrived.'
        assert out.error_message == 'keep me'
        assert out.completed_at == COMPLETED_AT
        assert out.summary_prompt_used is None
        assert seen == {'export': [], 'inquire': [], 'llm': [], 'events': [], 'shares': [], 'notices': []}, seen
        assert _fresh(ProcessingJob, jid).status == 'completed'


def test_l3_early_exit_keeps_a_null_completed_at_and_all_side_effects_off(w):
    """L3 (R2): the early exit keeps completed_at NULL when it was NULL and runs
    no export, Inquire, event, share, notice or LLM step."""
    with app.app_context():
        w['setting'](scheduled.SINCE_KEY, SINCE)
        w['setting']('disable_auto_summarization', 'false', setting_type='boolean')
        rec = _rec(w, summary='[Summary generation failed: old]', completed_at=None)
        with patch.object(llm_config, 'is_configured', return_value=True):
            jid = reprocessing.queue_catch_up_summary(_fresh(Recording, rec.id), db.session.get(User, w['admin']))
        row = _fresh(Recording, rec.id)
        row.summary = 'A usable summary arrived.'
        db.session.commit()
        job = _claim(jid)
        seen = {'export': [], 'inquire': [], 'llm': [], 'notices': []}
        with patch.object(llm_config, 'is_configured', return_value=True), \
                patch.object(proc, 'call_llm_completion', side_effect=lambda *a, **k: seen['llm'].append(1)), \
                patch.object(proc, 'export_recording', side_effect=lambda *a: seen['export'].append(a)), \
                patch.object(proc, 'queue_inquire_chunks', side_effect=lambda *a: seen['inquire'].append(a)), \
                patch.object(proc, 'ENABLE_AUTO_EXPORT', True), \
                patch.object(proc, 'ENABLE_INQUIRE_MODE', True), \
                patch.object(queue, '_emit_completion_webhook', side_effect=lambda *a: seen['notices'].append(a)), \
                patch.object(queue, '_emit_completion_email', side_effect=lambda *a: seen['notices'].append(a)), \
                patch.object(queue, '_emit_failure_webhook', side_effect=lambda *a: seen['notices'].append(a)), \
                patch.object(queue, '_emit_failure_email', side_effect=lambda *a: seen['notices'].append(a)), \
                patch('src.services.webhook_dispatch.emit_summary_result', side_effect=lambda *a, **k: seen['notices'].append(a)):
            queue._process_job(job)
        out = _fresh(Recording, rec.id)
        assert out.status == 'COMPLETED'
        assert out.completed_at is None
        assert out.summary == 'A usable summary arrived.'
        assert seen == {'export': [], 'inquire': [], 'llm': [], 'notices': []}, seen


# --- L4 (#3): a raise takes this request's count back ----------------------

def test_l4_enqueue_raise_takes_the_increment_back_and_keeps_the_earlier_count(w):
    """L4: first candidate counted (1), second raises: its count is read back
    from the database as 0; the first stays 1; a reused job adds no count."""
    with app.app_context():
        w['setting'](scheduled.SINCE_KEY, SINCE)
        w['setting']('disable_auto_summarization', 'false', setting_type='boolean')
        first = _rec(w, summary=None, created_at=datetime(2026, 6, 2))
        second = _rec(w, summary=None, created_at=datetime(2026, 6, 3))
        real = queue.enqueue
        calls = []

        def flaky(*a, **k):
            calls.append(k.get('recording_id'))
            if len(calls) == 2:
                raise RuntimeError('database is locked')
            return real(*a, **k)

        with patch.object(llm_config, 'is_configured', return_value=True), \
                patch.object(queue, 'enqueue', side_effect=flaky):
            queued = scheduled._run_catch_up_summary_cycle(scheduled.load_config(), SINCE_DT)
        assert queued == 1 and len(calls) == 2
        db.session.expire_all()
        assert db.session.get(Recording, first.id).auto_summary_attempts == 1
        assert db.session.get(Recording, second.id).auto_summary_attempts == 0
        assert ProcessingJob.query.filter_by(recording_id=first.id).count() == 1
        assert ProcessingJob.query.filter_by(recording_id=second.id).count() == 0
        # reusing an existing job does not add a count either
        rec3 = _rec(w, summary='[Summary generation failed: old]')
        db.session.add(ProcessingJob(user_id=w['admin'], recording_id=rec3.id, job_type='reprocess_summary',
                                     status='processing', params='{}'))
        db.session.commit()
        out = reprocessing.queue_catch_up_summary(_fresh(Recording, rec3.id), db.session.get(User, w['admin']))
        assert out is None
        assert _fresh(Recording, rec3.id).auto_summary_attempts == 0
        assert len(_jobs(rec3.id)) == 1


# --- L5 (#4): retry of a summary job is blocked across both summary types --

@pytest.mark.parametrize('failed_type,active_type', [('summarize', 'reprocess_summary'),
                                                     ('reprocess_summary', 'summarize')])
def test_l5_retry_of_a_summary_job_is_blocked_by_an_active_job_of_the_other_summary_type(w, failed_type, active_type):
    with app.app_context():
        rec = _rec(w)
        failed = ProcessingJob(user_id=w['admin'], recording_id=rec.id, job_type=failed_type,
                               status='failed', error_message='boom', retry_count=3)
        active = ProcessingJob(user_id=w['admin'], recording_id=rec.id, job_type=active_type,
                               status='queued', params='{}')
        db.session.add_all([failed, active])
        db.session.commit()
        out = job_actions.retry(failed.id, db.session.get(User, w['admin']))
        assert out.status == 409 and out.error == 'recording_already_processing', out
        assert _fresh(ProcessingJob, failed.id).status == 'failed'
        # the other (non summary) job type is not blocked by an active summary job
        failed_t = ProcessingJob(user_id=w['admin'], recording_id=rec.id, job_type='transcribe',
                                 status='failed', error_message='boom', retry_count=1)
        db.session.add(failed_t)
        db.session.commit()
        out_t = job_actions.retry(failed_t.id, db.session.get(User, w['admin']))
        assert _fresh(ProcessingJob, failed_t.id).status == 'queued', out_t


# --- L6 (#5) + M21 (#27): deferred follow-up after a summary job ends -------

def _defer(rid, user_id):
    rec = _fresh(Recording, rid)
    rec.follow_up_summary_user_id = user_id
    db.session.commit()


def test_l6_deferred_follow_up_is_queued_after_a_summarize_job_ends(w):
    """L6/M21: an edit defers a summary while the summarize job is running
    (finish_processing cannot queue it: the job still holds the slot). After
    the job's terminal commit the deferred summary is queued."""
    with app.app_context():
        rec = _rec(w, status='COMPLETED', summary=None)
        jid = queue.enqueue(w['admin'], rec.id, 'summarize', params={'after_transcription': True})
        job = _claim(jid)

        def llm(*a, **k):
            _defer(rec.id, w['admin'])
            return _reply('## Summary\nFresh.')

        with patch.object(llm_config, 'is_configured', return_value=True), \
                patch.object(proc, 'call_llm_completion', side_effect=llm), \
                patch.object(proc, 'ENABLE_AUTO_EXPORT', False), \
                patch.object(proc, 'ENABLE_INQUIRE_MODE', False), \
                patch('src.services.webhook_dispatch.emit_summary_result'), \
                patch('src.services.webhook_dispatch.emit_webhook_event'), \
                patch.object(queue, '_emit_completion_webhook'), \
                patch.object(queue, '_emit_completion_email'), \
                patch.object(queue, '_emit_failure_webhook'), \
                patch.object(queue, '_emit_failure_email'):
            queue._process_job(job)
        assert _fresh(ProcessingJob, jid).status == 'completed'
        assert _fresh(Recording, rec.id).follow_up_summary_user_id is None
        jobs = _jobs(rec.id)
        assert len(jobs) == 2 and jobs[1].job_type == 'summarize' and jobs[1].status == 'queued'
        assert jobs[1].id != jid


def test_l6_m21_deferred_follow_up_is_queued_after_a_catch_up_job_ends(w):
    """L6/M21 (catch-up): a catch-up job ends COMPLETED, then the deferred
    summary of an edit is queued once."""
    with app.app_context():
        w['setting'](scheduled.SINCE_KEY, SINCE)
        w['setting']('disable_auto_summarization', 'false', setting_type='boolean')
        rec = _rec(w, summary='[Summary generation failed: old]')
        with patch.object(llm_config, 'is_configured', return_value=True):
            jid = reprocessing.queue_catch_up_summary(_fresh(Recording, rec.id), db.session.get(User, w['admin']))
        job = _claim(jid)

        def llm(*a, **k):
            _defer(rec.id, w['admin'])
            return _reply('## Summary\nFresh.')

        with patch.object(llm_config, 'is_configured', return_value=True), \
                patch.object(proc, 'call_llm_completion', side_effect=llm), \
                patch('src.services.webhook_dispatch.emit_summary_result'), \
                patch('src.services.webhook_dispatch.emit_webhook_event'), \
                patch.object(queue, '_emit_completion_webhook'), \
                patch.object(queue, '_emit_completion_email'), \
                patch.object(queue, '_emit_failure_webhook'), \
                patch.object(queue, '_emit_failure_email'):
            queue._process_job(job)
        assert _fresh(ProcessingJob, jid).status == 'completed'
        assert _fresh(Recording, rec.id).follow_up_summary_user_id is None
        jobs = _jobs(rec.id)
        assert len(jobs) == 2 and jobs[1].job_type == 'summarize' and jobs[1].status == 'queued'
        # a second terminal dispatch finds nothing deferred: no third job
        summary_job_slot.dispatch_deferred_follow_up('summarize', rec.id)
        assert len(_jobs(rec.id)) == 2


# --- M16 (#16): takeover of a stale placeholder requires an expired updated_at ---

def test_m16_takeover_of_a_stale_importing_row_needs_an_expired_timestamp(w):
    with app.app_context():
        now = datetime.utcnow()
        row = OssAutoImportObject(bucket='verify-bucket', key='k.mp3', etag='e', status='importing',
                                  attempts=1, updated_at=now - timedelta(seconds=1000))
        db.session.add(row)
        db.session.commit()
        # Had the row appeared expired, a heartbeat renewed it just before:
        # the conditional UPDATE must not take it over.
        fresh = db.session.get(OssAutoImportObject, row.id)
        fresh.updated_at = now - timedelta(seconds=1)
        db.session.commit()
        p, code = ledger.claim_row('verify-bucket', 'k.mp3', 'e', 600, now, max_attempts=3)
        assert p is None and code == 'oss_import_in_progress', (p, code)
        # truly expired: takeover works and attempts move on
        fresh = db.session.get(OssAutoImportObject, row.id)
        fresh.updated_at = now - timedelta(seconds=1000)
        db.session.commit()
        p2, code2 = ledger.claim_row('verify-bucket', 'k.mp3', 'e', 600, now, max_attempts=3)
        assert p2 is not None and code2 is None
        assert _fresh(OssAutoImportObject, row.id).attempts == 2
        OssAutoImportObject.query.filter_by(id=row.id).delete()
        db.session.commit()


# --- M17 (#17): invalid keys are skipped by the scheduler -------------------

@pytest.mark.parametrize('key,skipped', [
    ('recording/a\\b.mp3', True), ('recording/../evil.mp3', True), ('recording/..\\x.mp3', True),
    ('recording/' + 'x' * 1100 + '.mp3', True), ('recording/notes.txt', True),
    ('recording/ok.mp3', False), ('other/ok.mp3', True),
])
def test_m17_scheduler_skips_invalid_keys(w, key, skipped):
    config = oss_import.load_config()
    assert config.prefix == 'recording/'
    result = scheduled._import_skip({'Key': key, 'ETag': 'e',
                                     'LastModified': datetime.utcnow() - timedelta(minutes=10)},
                                    config, {}, datetime.utcnow(), scheduled.load_config())
    assert result is skipped


# --- M18 (#18): already_imported is skipped, not failed ---------------------

def test_m18_already_imported_counts_as_skipped():
    results = [
        {'status': 'imported'},
        {'status': 'imported', 'already_imported': True},
        {'status': 'failed', 'error_code': 'oss_import_download_failed'},
        {'status': 'failed', 'error_code': 'oss_import_max_attempts'},
    ]
    assert scheduled._count_import_results(results) == (1, 1, 2)


