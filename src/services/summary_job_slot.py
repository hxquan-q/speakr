"""The one active summary slot of a recording (AC-4).

A summarize job (a manual summary, the summary after a transcript, a
catch-up summary) and a reprocess_summary job share one active slot per
recording: at most one queued or processing summary job exists at a time.

Cross-process safety: the check and the insert happen after a write to the
recording row in the same transaction (SQLite takes its write lock,
PostgreSQL the row lock), so two processes cannot both pass the check. The
in-process ``_enqueue_lock`` in job_queue is always taken before the
database lock on both paths (automatic enqueue and the manual summary
transaction), so the two paths cannot deadlock against each other.
"""

import contextvars
from contextlib import contextmanager, nullcontext

SUMMARY_JOB_TYPES = ('summarize', 'reprocess_summary')

_IN_TRANSACTION = contextvars.ContextVar('summary_enqueue_in_transaction', default=False)
_CREATED = contextvars.ContextVar('summary_enqueued_new_job', default=None)
_PENDING_WAKE = contextvars.ContextVar('summary_pending_wake', default=None)
_HOLDS_LOCK = contextvars.ContextVar('summary_enqueue_lock_held', default=False)


class SummarySlotBusy(Exception):
    """An active summary job already exists for the recording."""


def lock_recording(recording_id):
    """Write the recording row in the current transaction: SQLite's write
    lock, PostgreSQL's row lock."""
    from src.database import db
    from src.models import Recording
    db.session.execute(db.update(Recording).where(
        Recording.id == recording_id).values(updated_at=Recording.updated_at))


def summary_active_job_id(recording_id):
    """The id of an active summarize/reprocess_summary job of the recording, or None."""
    from src.models import ProcessingJob
    row = ProcessingJob.query.filter(
        ProcessingJob.recording_id == recording_id,
        ProcessingJob.job_type.in_(SUMMARY_JOB_TYPES),
        ProcessingJob.status.in_(('queued', 'processing')),
    ).first()
    return row.id if row is not None else None


def still_needs_summary(recording):
    """The Python form of needs_summary_condition (recording_filters)."""
    from src.services.recording_filters import needs_summary
    return needs_summary(recording)


def catch_up_still_wanted(job_type, recording_id, params):
    """True for any other job; for a catch-up summary, whether the row still
    needs one. Called under the recording row write lock, before the insert.

    L2: a usable summary that arrived meanwhile means no catch-up; a missing
    or failure/skip summary means the job is still wanted.
    """
    if job_type not in SUMMARY_JOB_TYPES or not (isinstance(params, dict) and params.get('catch_up')):
        return True
    from src.database import db
    from src.models import Recording
    fresh = db.session.get(Recording, recording_id, populate_existing=True)
    return still_needs_summary(fresh)


def retry_active_types(job):
    """The job types that block a retry of this job: the summary group is
    shared across both of its types, under the recording row write lock."""
    if job.job_type not in SUMMARY_JOB_TYPES:
        return (job.job_type,)
    lock_recording(job.recording_id)
    return SUMMARY_JOB_TYPES


def dispatch_deferred_follow_up(job_type, recording_id):
    """Queue the summary an edit deferred during a summary job, once that job
    is terminal and its slot is free (L6 / M21). Best-effort."""
    if job_type not in SUMMARY_JOB_TYPES:
        return
    import logging
    try:
        from src.services.reprocessing import run_deferred_follow_up_summary
        run_deferred_follow_up_summary(recording_id)
    except Exception as e:
        from src.utils.error_text import describe_error
        logging.getLogger('src.services.job_queue').warning(
            f"Could not queue the deferred summary of recording {recording_id}: {describe_error(e)}")


def begin():
    """Start tracking whether the next enqueue creates a job."""
    _CREATED.set(None)


def created_job_id():
    """The id of the job the last enqueue created, or None; clears the mark."""
    value = _CREATED.get()
    _CREATED.set(None)
    return value


def enqueue_scope(queue):
    """An open summary transaction keeps the caller's session and app context."""
    if _IN_TRANSACTION.get():
        return nullcontext()
    return queue._app_context()


def enqueue_lock(lock, params=None):
    """The enqueue lock; omitted when this call chain already holds it for the
    summary transaction (the ContextVar is reset before the lock is released,
    so another thread's transaction never sees a stale owner), and for a
    catch-up summary (its own slot check runs under the database write lock,
    so it cannot deadlock with the manual transaction that holds the enqueue
    lock while taking that lock)."""
    if _HOLDS_LOCK.get():
        return nullcontext()
    if isinstance(params, dict) and params.get('catch_up'):
        return nullcontext()
    return lock


def wake_or_defer(queue):
    """Wake the idle workers now, or after the open summary transaction commits."""
    if _IN_TRANSACTION.get():
        _PENDING_WAKE.set(queue)
        return
    queue.wake_workers()
    if not queue._running:
        queue.start()


def wake_after_commit():
    """Wake this process's workers once the summary transaction has committed."""
    queue = _PENDING_WAKE.get()
    _PENDING_WAKE.set(None)
    if queue is not None:
        queue.wake_workers()
        if not queue._running:
            queue.start()


def prepare_enqueue(job_type, recording_id):
    """Lock the recording row for a summary job; return the job types deduped."""
    if job_type not in SUMMARY_JOB_TYPES:
        return (job_type,)
    lock_recording(recording_id)
    return SUMMARY_JOB_TYPES


def commit_job(job):
    """Store a new job; inside a summary transaction just flush, the caller commits."""
    from src.database import db
    if _IN_TRANSACTION.get():
        db.session.flush()
    else:
        db.session.commit()
    _CREATED.set(job.id)


def reused_job():
    """Note that the enqueue found an active job: nothing was created."""
    _CREATED.set(None)


@contextmanager
def summary_write_transaction(recording_id):
    """One write transaction that clears a summary and queues its job.

    Order: end the earlier read transaction, take this session's connection,
    then the in-process enqueue lock (as enqueue does), then the database
    write lock on the recording row. The connection is taken before the lock
    (D564) so a pool that is full never starves the lock holder. Refuses
    when an active summary job exists (nothing cleared yet), commits the
    clearing and the job together, and wakes the workers after the commit.
    """
    from src.database import db
    from src.services.job_queue import job_queue
    db.session.rollback()  # end any earlier read transaction before the lock
    db.session.connection()
    token = _IN_TRANSACTION.set(True)
    try:
        with job_queue._enqueue_lock:
            held = _HOLDS_LOCK.set(True)
            try:
                _PENDING_WAKE.set(None)
                lock_recording(recording_id)
                if summary_active_job_id(recording_id) is not None:
                    db.session.rollback()
                    raise SummarySlotBusy()
                yield
                db.session.commit()
            finally:
                _HOLDS_LOCK.reset(held)
    except BaseException:
        db.session.rollback()
        raise
    finally:
        _IN_TRANSACTION.reset(token)
    wake_after_commit()
