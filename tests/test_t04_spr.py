"""T04 acceptance: SPR-11 (lock order and wake moment) and SPR-12
(prompt_variables kept by the summary reprocess), 2026-12-30.

SPR-12: queue_summary_reprocess given prompt_variables persists them; a
refused reprocess (recording_already_processing) leaves them alone.
SPR-11: the manual transaction takes the enqueue lock before the database
lock, as the automatic enqueue does; workers are woken after the commit.

Shared fixture/helpers: tests/t04_fixes_support.py.
"""

import threading
from datetime import datetime
from unittest.mock import patch

import pytest
from sqlalchemy import text

from src.app import app, db
from src.models import ProcessingJob, Recording, User
from src.services import llm_config, reprocessing, summary_job_slot
from src.services.job_queue import job_queue
from tests.t04_fixes_support import (  # noqa: F401 (fixture re-export)
    COMPLETED_AT, _fresh, _jobs, _rec, world,
)


# --- SPR-12: prompt_variables given to the summary reprocess --------------------

def test_spr12_prompt_variables_are_persisted_by_the_summary_reprocess(world):
    with app.app_context():
        rec = _rec(world, summary='Old summary', prompt_variables={'keep': 'old'})
        with patch.object(llm_config, 'is_configured', return_value=True):
            jid = reprocessing.queue_summary_reprocess(
                _fresh(Recording, rec.id), db.session.get(User, world['admin']),
                custom_prompt='Mine for {{client}}', prompt_variables={'client': 'Acme'})
        out = _fresh(Recording, rec.id)
        assert out.prompt_variables == {'client': 'Acme'}, out.prompt_variables
        job = _fresh(ProcessingJob, jid)
        assert job is not None
        # a new connection reads the same stored value
        with db.engine.connect() as conn:
            row = conn.execute(text('select prompt_variables from recording where id=:i'),
                               {'i': rec.id}).first()
        assert 'Acme' in (row[0] or '') and 'keep' not in (row[0] or ''), row


def test_spr12_a_refused_summary_reprocess_leaves_the_prompt_variables_alone(world):
    with app.app_context():
        rec = _rec(world, summary='Old summary', prompt_variables={'keep': 'old'})
        db.session.add(ProcessingJob(user_id=world['admin'], recording_id=rec.id,
                                     job_type='summarize', status='queued', params='{}'))
        db.session.commit()
        with patch.object(llm_config, 'is_configured', return_value=True):
            with pytest.raises(reprocessing.ReprocessError) as info:
                reprocessing.queue_summary_reprocess(
                    _fresh(Recording, rec.id), db.session.get(User, world['admin']),
                    prompt_variables={'client': 'Acme'})
        assert info.value.code == 'recording_already_processing'
        out = _fresh(Recording, rec.id)
        assert out.prompt_variables == {'keep': 'old'}, out.prompt_variables
        assert out.summary == 'Old summary'


# --- SPR-11: lock order and the wake moment -------------------------------------

def test_spr11_the_manual_transaction_takes_the_enqueue_lock_before_the_db_lock(world):
    """The manual write transaction and the automatic enqueue must take the
    locks in the same order: the in-process enqueue lock first, then the
    database write. A process holding both this way cannot deadlock against
    another one."""
    with app.app_context():
        job_queue.init_app(app)
        rec = _rec(world, summary='Old summary')
        events = []
        real_lock = summary_job_slot.lock_recording

        class SpyLock:
            def __enter__(self):
                events.append('enqueue_lock')

            def __exit__(self, *exc):
                return False

        def spy_lock(recording_id):
            events.append('db_lock')
            return real_lock(recording_id)

        with patch.object(job_queue, '_enqueue_lock', SpyLock()), \
                patch.object(summary_job_slot, 'lock_recording', side_effect=spy_lock), \
                patch.object(llm_config, 'is_configured', return_value=True):
            reprocessing.queue_summary_reprocess(
                _fresh(Recording, rec.id), db.session.get(User, world['admin']))
        assert events, 'no lock was taken'
        assert events.index('enqueue_lock') < events.index('db_lock'), events


def test_spr11_workers_are_woken_after_the_job_is_committed(world):
    """wake_workers / start run after the commit, so a worker that claims the
    job at once sees the committed row."""
    with app.app_context():
        job_queue.init_app(app)
        rec = _rec(world, status='QUEUED', summary=None, transcription=None)
        seen = []
        real_wake = job_queue.wake_workers
        real_commit = summary_job_slot.commit_job

        def spy_wake():
            seen.append('wake')
            return real_wake()

        def spy_commit(job):
            real_commit(job)
            db.session.expire_all()
            row = db.session.get(ProcessingJob, job.id)
            seen.append('committed' if row is not None else 'not_committed')
            return None

        with patch.object(job_queue, 'wake_workers', side_effect=spy_wake), \
                patch.object(summary_job_slot, 'commit_job', side_effect=spy_commit), \
                patch.object(job_queue, '_running', True), \
                patch.object(job_queue, 'start'):
            job_id = job_queue.enqueue(world['admin'], rec.id, 'summarize', params={'after_transcription': True})
        assert 'wake' in seen and 'committed' in seen, seen
        assert seen.index('committed') < seen.index('wake'), seen
        assert _fresh(ProcessingJob, job_id) is not None


def test_spr11_the_manual_transaction_wakes_workers_only_after_its_commit(world):
    """SPR-11: inside the manual write transaction the job is only flushed
    (not committed) when enqueue returns; the workers must not be woken
    before the transaction commits."""
    with app.app_context():
        job_queue.init_app(app)
        rec = _rec(world, summary='Old summary')
        events = []
        real_wake = job_queue.wake_workers
        real_commit = db.session.commit

        def spy_wake():
            events.append('wake')
            return real_wake()

        def spy_commit():
            events.append('commit')
            return real_commit()

        with patch.object(job_queue, 'wake_workers', side_effect=spy_wake), \
                patch.object(db.session, 'commit', side_effect=spy_commit), \
                patch.object(job_queue, 'start'), \
                patch.object(llm_config, 'is_configured', return_value=True):
            reprocessing.queue_summary_reprocess(
                _fresh(Recording, rec.id), db.session.get(User, world['admin']))
        assert 'wake' in events and 'commit' in events, events
        assert events.index('commit') < events.index('wake'), events
