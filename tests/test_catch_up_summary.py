"""Catch-up summary job (T02): the four exits of a real catch-up job and the cap.

Starts from the real queue: ``reprocessing.queue_catch_up_summary`` (the
function the scheduled pass calls) creates the job, the job row is claimed
and driven through the real ``FairJobQueue._process_job`` (the real
``generate_summary_only_task`` with a mocked LLM). Every exit must leave the
recording COMPLETED with its original ``completed_at``:

- success: new summary, clears an old error_message, rewrites the auto-export
  and the Inquire chunks only (no event extraction, no auto-share, no
  completion/failure notices, no emit_summary_result);
- LLM not configured: skipped text stored, COMPLETED, original completed_at;
- short transcript: skipped text stored, COMPLETED, original completed_at;
- failure: summary error text kept in error_message and summary, COMPLETED,
  original completed_at, job failed without a queue-internal retry, no
  notices and no finishing steps.

With the LLM failing every time, five scheduled passes queue and process the
recording at most three times (the attempt cap), never four.

SHARED-DB: every test removes the users, recordings, jobs and settings it made.
"""

import uuid
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

import pytest

from src.app import app, db
from src.models import ProcessingJob, Recording, SystemSetting, User
from src.services import llm_config, reprocessing, scheduled_oss_autosummary as scheduled
from src.services.job_queue import job_queue
import src.tasks.processing as proc

TRANSCRIPT = "We agreed to move the launch to next quarter. " * 4
COMPLETED_AT = datetime(2026, 6, 1, 9, 30, 0)


@pytest.fixture
def made():
    w = {'users': [], 'recordings': [], 'settings': []}
    with app.app_context():
        w['users'].append(_user(is_admin=True).id)
    yield w
    with app.app_context():
        db.session.rollback()
        if w['recordings']:
            ProcessingJob.query.filter(
                ProcessingJob.recording_id.in_(w['recordings'])).delete(synchronize_session=False)
            Recording.query.filter(Recording.id.in_(w['recordings'])).delete(synchronize_session=False)
        for uid in w['users']:
            User.query.filter_by(id=uid).delete()
        for key in w['settings']:
            row = SystemSetting.query.filter_by(key=key).first()
            if row is not None:
                db.session.delete(row)
        db.session.commit()


def _user(is_admin=False):
    s = uuid.uuid4().hex[:8]
    user = User(username=f"cu_{s}", email=f"cu_{s}@local.test", password="x", is_admin=is_admin,
                extract_events=True)
    db.session.add(user)
    db.session.commit()
    return user


def _recording(w, *, status='COMPLETED', summary='[Summary generation failed: old]',
               error_message='old error', transcription=TRANSCRIPT, attempts=0, created_at=None):
    rec = Recording(
        user_id=w['users'][0], title='Catch-up', status=status, original_filename='c.mp3',
        audio_path='local://c.mp3', transcription=transcription, summary=summary,
        error_message=error_message, completed_at=COMPLETED_AT,
        created_at=created_at or COMPLETED_AT - timedelta(hours=1),
        auto_summary_attempts=attempts)
    db.session.add(rec)
    db.session.commit()
    w['recordings'].append(rec.id)
    return rec


def _claim(job_id):
    """Claim the job as the summary worker does: queued -> processing."""
    from sqlalchemy import update
    db.session.execute(update(ProcessingJob).where(
        ProcessingJob.id == job_id, ProcessingJob.status == 'queued').values(
        status='processing', started_at=datetime.utcnow()))
    db.session.commit()
    job = db.session.get(ProcessingJob, job_id)
    db.session.refresh(job)
    return job


def _fresh(model, pk):
    with app.app_context():
        db.session.expire_all()
        return db.session.get(model, pk)


def _completion(text):
    """A chat completion shaped like the real one: choice.finish_reason is a
    string and message.content the summary text (a MagicMock would make
    every other attribute another Mock, hidden inside clean_llm_response)."""
    message = MagicMock()
    message.content = text
    choice = MagicMock()
    choice.message = message
    choice.finish_reason = 'stop'
    usage = MagicMock()
    usage.completion_tokens = 12
    completion = MagicMock()
    completion.choices = [choice]
    completion.usage = usage
    return completion


def _llm_side_effect(llm):
    """A MagicMock completion is callable too: treat it as the returned
    value, not as a function; a real function or exception is the side effect."""
    if isinstance(llm, MagicMock):
        return lambda *a, **k: llm
    return llm


def _run_job(recording_id, *, llm=None, configured=True):
    """Queue a catch-up job and drive it through the real queue.

    Returns what the finishing steps and notices saw: export/inquire/shares/
    events call lists and notice call counts, plus the job id.
    """
    rec = db.session.get(Recording, recording_id)
    owner = db.session.get(User, rec.user_id)
    job_id = reprocessing.queue_catch_up_summary(rec, owner)
    job = _claim(job_id)
    rec_id = recording_id
    seen = {'export': [], 'inquire': [], 'shares': [], 'events': [], 'job_id': job_id}
    with patch.object(proc, 'extract_events_from_transcript',
                      side_effect=lambda *a, **k: seen['events'].append(a)) as _ev, \
            patch.object(proc, 'apply_team_tag_auto_shares',
                         side_effect=lambda *a, **k: seen['shares'].append(a)) as _sh, \
            patch.object(proc, 'export_recording',
                         side_effect=lambda *a, **k: seen['export'].append(a)) as _ex, \
            patch.object(proc, 'queue_inquire_chunks',
                         side_effect=lambda *a, **k: seen['inquire'].append(a)) as _in, \
            patch.object(proc, 'ENABLE_AUTO_EXPORT', True), \
            patch.object(proc, 'ENABLE_INQUIRE_MODE', True), \
            patch.object(proc.llm_config, 'is_configured', return_value=configured), \
            patch.object(proc, 'call_llm_completion',
                         side_effect=_llm_side_effect(llm)), \
            patch.object(job_queue, '_emit_completion_webhook') as done_hook, \
            patch.object(job_queue, '_emit_completion_email') as mail, \
            patch.object(job_queue, '_emit_failure_webhook') as fail_hook, \
            patch.object(job_queue, '_emit_failure_email') as fail_mail, \
            patch('src.services.webhook_dispatch.emit_summary_result') as summary_result, \
            patch('src.services.webhook_dispatch.emit_webhook_event') as any_event:
        job_queue._process_job(job)
        seen.update(done_hook=done_hook.call_count, mail=mail.call_count,
                    fail_hook=fail_hook.call_count, fail_mail=fail_mail.call_count,
                    summary_result=summary_result.call_count, any_event=any_event.call_count)
    return seen


def _no_notices(seen):
    return (seen['done_hook'] == 0 and seen['mail'] == 0 and seen['fail_hook'] == 0
            and seen['fail_mail'] == 0 and seen['summary_result'] == 0 and seen['any_event'] == 0)


# ---------------------------------------------------------------------------
# The four exits
# ---------------------------------------------------------------------------

def test_catch_up_success_rewrites_exports_only_and_clears_the_old_error(made):
    with app.app_context():
        rec_id = _recording(made).id
        seen = _run_job(rec_id, llm=_completion('## Summary\nFresh.'))
    out = _fresh(Recording, rec_id)
    assert out.status == 'COMPLETED'
    assert out.completed_at == COMPLETED_AT
    assert out.summary.startswith('## Summary') and 'Fresh.' in out.summary
    assert out.error_message is None
    # Only the export and the Inquire chunks are rewritten.
    assert seen['export'] == [(rec_id,)] and seen['inquire'] == [(rec_id,)]
    assert seen['events'] == [] and seen['shares'] == []
    assert _no_notices(seen)
    job = _fresh(ProcessingJob, seen['job_id'])
    assert job.status == 'completed'


def test_catch_up_without_text_model_restores_completed_and_skips_notices(made):
    with app.app_context():
        rec_id = _recording(made).id
        seen = _run_job(rec_id, configured=False)
    out = _fresh(Recording, rec_id)
    assert out.status == 'COMPLETED'
    assert out.completed_at == COMPLETED_AT
    assert out.summary == '[Summary skipped: OpenRouter client not configured]'
    assert out.error_message is None
    assert seen['export'] == [(rec_id,)] and seen['inquire'] == [(rec_id,)]
    assert seen['events'] == [] and seen['shares'] == []
    assert _no_notices(seen)
    assert _fresh(ProcessingJob, seen['job_id']).status == 'completed'


def test_catch_up_short_transcript_restores_completed_and_skips_notices(made):
    with app.app_context():
        rec_id = _recording(made, transcription='hi').id
        seen = _run_job(rec_id, llm=_completion('## Summary\nNope.'))
    out = _fresh(Recording, rec_id)
    assert out.status == 'COMPLETED'
    assert out.completed_at == COMPLETED_AT
    assert out.summary == '[Summary skipped due to short transcription]'
    assert out.error_message is None
    assert seen['export'] == [(rec_id,)] and seen['inquire'] == [(rec_id,)]
    assert seen['events'] == [] and seen['shares'] == []
    assert _no_notices(seen)
    assert _fresh(ProcessingJob, seen['job_id']).status == 'completed'


def test_catch_up_failure_keeps_completed_and_the_error_skips_finishing_and_retry(made):
    def boom(*args, **kwargs):
        raise Exception('Error code: 500 - server error')

    with app.app_context():
        rec_id = _recording(made).id
        seen = _run_job(rec_id, llm=boom)
    out = _fresh(Recording, rec_id)
    assert out.status == 'COMPLETED'
    # Captain's monitoring requirement: every exit keeps the original completed_at.
    assert out.completed_at == COMPLETED_AT
    assert out.summary.startswith('[Summary generation failed:')
    assert out.error_message and 'Error code: 500' in out.error_message
    # A failed catch-up runs none of the finishing steps and sends no notices.
    assert seen['export'] == [] and seen['inquire'] == []
    assert seen['events'] == [] and seen['shares'] == []
    assert _no_notices(seen)
    job = _fresh(ProcessingJob, seen['job_id'])
    # No queue-internal retry: the job ends failed at once (one attempt).
    assert job.status == 'failed' and job.retry_count == 1
    with app.app_context():
        assert ProcessingJob.query.filter_by(
            recording_id=rec_id, job_type='summarize', status='queued').count() == 0


def _drive_queued(rec_id):
    """Run the recording's queued summarize jobs as a worker would."""
    queued = ProcessingJob.query.filter_by(
        recording_id=rec_id, job_type='summarize', status='queued').all()
    for job in queued:
        job_queue._process_job(_claim(job.id))


def test_failing_llm_five_passes_queue_and_process_at_most_three_jobs(made, monkeypatch):
    """LLM fails every time: five scheduled passes queue/process 3 jobs only."""
    def boom(*args, **kwargs):
        raise Exception('Error code: 500 - server error')

    for name, value in {
            'OSS_AUTO_IMPORT_SCHEDULED': 'true',
            'OSS_AUTO_IMPORT_ENABLED': 'true',
            'OSS_AUTO_IMPORT_PREFIX': 'recording/',
            'OSS_AUTO_IMPORT_STABILITY_SECONDS': '30',
            'OSS_AUTO_IMPORT_IMPORTING_TIMEOUT_SECONDS': '600',
            'OSS_AUTO_IMPORT_MAX_IMPORT_PER_REQUEST': '50',
    }.items():
        monkeypatch.setenv(name, value)
    with app.app_context():
        rec = _recording(made, summary=None, error_message=None,
                         created_at=datetime(2026, 6, 2, 9, 0, 0))
        SystemSetting.set_setting(scheduled.SINCE_KEY, '2026-01-01T00:00:00.000000Z')
        SystemSetting.set_setting('disable_auto_summarization', 'false', setting_type='boolean')
        made['settings'].extend([scheduled.SINCE_KEY, 'disable_auto_summarization'])
        processed = []
        with patch.object(scheduled, '_skip_reason', return_value=None), \
                patch.object(scheduled, '_run_oss_import_cycle', return_value=0), \
                patch.object(llm_config, 'is_configured', return_value=True), \
                patch.object(proc, 'call_llm_completion', side_effect=boom), \
                patch.object(job_queue, '_emit_completion_webhook'), \
                patch.object(job_queue, '_emit_completion_email'), \
                patch.object(job_queue, '_emit_failure_webhook'), \
                patch.object(job_queue, '_emit_failure_email'), \
                patch('src.services.webhook_dispatch.emit_summary_result'), \
                patch.object(proc, 'ENABLE_AUTO_EXPORT', False), \
                patch.object(proc, 'ENABLE_INQUIRE_MODE', False):
            for _ in range(5):
                summary = scheduled.run_cycle()
                processed.append(summary['summaries'])
                _drive_queued(rec.id)
    assert processed == [1, 1, 1, 0, 0], processed
    with app.app_context():
        out = db.session.get(Recording, rec.id)
        assert out.auto_summary_attempts == 3
        assert out.status == 'COMPLETED'
        jobs = ProcessingJob.query.filter_by(recording_id=rec.id, job_type='summarize').all()
        assert len(jobs) == 3 and all(j.status == 'failed' for j in jobs), [
            (j.id, j.status, j.retry_count) for j in jobs]


# ---------------------------------------------------------------------------
# The count is taken back when the enqueue raises (L4); the earlier candidate
# keeps its committed count
# ---------------------------------------------------------------------------

def test_a_failed_second_enqueue_keeps_the_first_committed_attempt_count(made):
    """Two candidates in one pass; the second enqueue raises. L4: the first
    candidate's committed attempt stays 1; the second candidate's increment is
    taken back (0) because the raise stored no job."""
    with app.app_context():
        first = _recording(made, summary=None, created_at=datetime(2026, 6, 2))
        second = _recording(made, summary=None, created_at=datetime(2026, 6, 3))
        SystemSetting.set_setting(scheduled.SINCE_KEY, '2026-01-01T00:00:00.000000Z')
        SystemSetting.set_setting('disable_auto_summarization', 'false', setting_type='boolean')
        made['settings'].extend([scheduled.SINCE_KEY, 'disable_auto_summarization'])

        real_enqueue = job_queue.enqueue
        calls = []

        def flaky(*args, **kwargs):
            calls.append(kwargs.get('recording_id'))
            if len(calls) == 2:
                raise RuntimeError('database is locked')
            return real_enqueue(*args, **kwargs)

        with patch.object(llm_config, 'is_configured', return_value=True), \
                patch.object(job_queue, 'enqueue', side_effect=flaky):
            queued = scheduled._run_catch_up_summary_cycle(
                scheduled.load_config(), datetime(2026, 1, 1))

        assert queued == 1 and len(calls) == 2, calls
        db.session.expire_all()
        # The first candidate: attempt counted and the job exists.
        assert db.session.get(Recording, first.id).auto_summary_attempts == 1
        assert ProcessingJob.query.filter_by(recording_id=first.id, job_type='summarize').count() == 1
        # The second candidate: enqueue raised, so this request's increment is
        # taken back (L4: a raise is not a counted attempt); no job exists.
        assert db.session.get(Recording, second.id).auto_summary_attempts == 0
        assert ProcessingJob.query.filter_by(recording_id=second.id, job_type='summarize').count() == 0


def test_a_record_with_a_good_summary_is_not_queued(made):
    """The candidate query only takes records whose summary is missing or a
    failure/skip placeholder: a completed recording is left alone."""
    with app.app_context():
        rec_id = _recording(made, summary='A complete, fine summary.', error_message=None).id
        SystemSetting.set_setting(scheduled.SINCE_KEY, '2026-01-01T00:00:00.000000Z')
        SystemSetting.set_setting('disable_auto_summarization', 'false', setting_type='boolean')
        made['settings'].extend([scheduled.SINCE_KEY, 'disable_auto_summarization'])
        with patch.object(llm_config, 'is_configured', return_value=True):
            queued = scheduled._run_catch_up_summary_cycle(
                scheduled.load_config(), datetime(2026, 1, 1))
        assert queued == 0
        with app.app_context():
            assert ProcessingJob.query.filter_by(recording_id=rec_id).count() == 0


def test_enqueue_raises_for_the_first_candidate_and_its_count_is_kept(made):
    """L4: when the enqueue itself raises, the raising request's increment is
    taken back (a raise is not a counted attempt, 0); later passes still see
    the recording as a candidate and can retry."""
    with app.app_context():
        rec_id = _recording(made, summary=None, created_at=datetime(2026, 6, 2)).id
        SystemSetting.set_setting(scheduled.SINCE_KEY, '2026-01-01T00:00:00.000000Z')
        SystemSetting.set_setting('disable_auto_summarization', 'false', setting_type='boolean')
        made['settings'].extend([scheduled.SINCE_KEY, 'disable_auto_summarization'])
        with patch.object(llm_config, 'is_configured', return_value=True), \
                patch.object(job_queue, 'enqueue', side_effect=RuntimeError('database is locked')):
            queued = scheduled._run_catch_up_summary_cycle(
                scheduled.load_config(), datetime(2026, 1, 1))
        assert queued == 0
        with app.app_context():
            out = db.session.get(Recording, rec_id)
            assert out.auto_summary_attempts == 0
            assert ProcessingJob.query.filter_by(recording_id=rec_id).count() == 0


def test_queue_catch_up_summary_refuses_a_recording_still_processing(made):
    """02-plan: queue_catch_up_summary refuses a recording that is processing
    or waiting, BEFORE the attempt count is incremented (STATE history item ②)."""
    with app.app_context():
        rec = _recording(made, status='PROCESSING', summary=None, error_message=None,
                         attempts=0)
        rec_id = rec.id
        owner = db.session.get(User, made['users'][0])
        with pytest.raises(reprocessing.ReprocessError) as info:
            reprocessing.queue_catch_up_summary(rec, owner)
        assert info.value.code == 'recording_already_processing'
        db.session.expire_all()
        assert db.session.get(Recording, rec_id).auto_summary_attempts == 0
        assert ProcessingJob.query.filter_by(recording_id=rec_id).count() == 0
