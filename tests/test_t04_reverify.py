"""T04 re-verification: SPR-16 (two manual summary transactions crossing the
hand-over window), SPR-15 (D564: no connection borrowed while the enqueue lock
is held), the F3 additions (editor merge, SummarySlotBusy keeps the old
values) and the concurrent catch-up / manual semantics.

F3/F4/F5 themselves live in tests/test_t04_spr.py; shared fixture/helpers:
tests/t04_fixes_support.py.

SHARED-DB: the world fixture removes every row the test made.
"""

import json
import threading
import uuid
from unittest.mock import patch

import pytest

from src.app import app, db
from src.models import Event, InternalShare, ProcessingJob, Recording, User
from src.services import llm_config, reprocessing, summary_job_slot
from src.services.job_queue import job_queue
from tests.t04_fixes_support import (  # noqa: F401 (fixture re-export)
    COMPLETED_AT, _fresh, _jobs, _rec, world,
)


def _manual(admin_id, rid, out, key):
    """One thread: its own app context/session runs the manual reprocess."""
    with app.app_context(), patch.object(llm_config, 'is_configured', return_value=True):
        try:
            out[key] = reprocessing.queue_summary_reprocess(
                db.session.get(Recording, rid), db.session.get(User, admin_id))
        except BaseException as exc:  # noqa: BLE001 - reported by the test
            out[key] = (type(exc).__name__, getattr(exc, 'code', None))


def _both(barrier, fn):
    def run():
        barrier.wait(15)
        fn()
    return threading.Thread(target=run, daemon=True)


def _check_manual_outcome(rid, out):
    """Route the race outcome of one round to its expected assertions."""
    jobs = _jobs(rid)
    active = [j for j in jobs if j.status in ('queued', 'processing')]
    assert len(active) == 1, (out, [(j.id, j.job_type, j.status) for j in jobs])
    rec = _fresh(Recording, rid)
    auto, manual_out = out.get('auto'), out.get('manual')
    if isinstance(auto, int):
        # catch-up created the job: manual refused, nothing cleared
        assert isinstance(manual_out, tuple) and manual_out[1] == 'recording_already_processing', out
        assert rec.summary == 'Original summary', rec.summary
        assert rec.prompt_variables == {'keep': 'old'}
        assert rec.auto_summary_attempts == 1
        assert Event.query.filter_by(recording_id=rid).count() == 1
        return
    # manual created the job: catch-up returns None or is refused before
    # counting; the count ends at 0
    assert isinstance(manual_out, int), out
    if auto is not None:
        assert auto == ('ReprocessError', 'recording_already_processing'), out
    assert rec.auto_summary_attempts == 0, rec.auto_summary_attempts
    assert rec.summary is None and rec.status == 'SUMMARIZING'


def _clear_jobs(rid):
    for job in ProcessingJob.query.filter_by(recording_id=rid).all():
        db.session.delete(job)
    db.session.commit()


def _reset_round(rid):
    """Drop the round's job and put the recording back to its idle state."""
    db.session.expire_all()
    _clear_jobs(rid)
    rec = db.session.get(Recording, rid)
    rec.summary, rec.status = 'Old summary', 'COMPLETED'
    db.session.commit()


def test_spr16_two_manual_transactions_crossing_the_handover_window_do_not_deadlock(world):
    """SPR-16: two threads each run a manual summary transaction on a
    different recording at the same time, so one thread takes the enqueue
    lock right after the other releases it (the window where a stale lock
    owner made the second thread hang on its own non-reentrant lock).
    Real threads, barrier start, 8 rounds, join timeout 15 s."""
    with app.app_context():
        job_queue.init_app(app)
        recs = [_rec(world, summary='Old summary').id for _ in range(2)]
    for round_no in range(8):
        barrier = threading.Barrier(2)
        out = {}
        threads = [_both(barrier, lambda k=k, rid=rid: _manual(world['admin'], rid, out, k))
                   for k, rid in enumerate(recs)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(15)
        assert not any(t.is_alive() for t in threads), f'round {round_no}: deadlock alive={out}'
        for k, rid in enumerate(recs):
            assert isinstance(out.get(k), int), (round_no, k, out)
            with app.app_context():
                jobs = _jobs(rid)
                assert [(j.id, j.job_type) for j in jobs] == [(out[k], 'reprocess_summary')], out
                assert db.session.get(Recording, rid).status == 'SUMMARIZING'
                _reset_round(rid)


def test_spr15_the_manual_transaction_holds_its_connection_before_the_enqueue_lock(world):
    """SPR-15 / D564: when summary_write_transaction enters _enqueue_lock the
    session already holds its connection (in_transaction() is True), and no
    further pool connection is borrowed while the lock is held."""
    with app.app_context():
        job_queue.init_app(app)
        rec = _rec(world, summary='Old summary')
        seen = {}
        real_db_lock = summary_job_slot.lock_recording

        class SpyLock:
            def __enter__(self):
                seen['held_on_entry'] = db.session().in_transaction()
                seen['checkedout_at_lock'] = db.engine.pool.checkedout()

            def __exit__(self, *exc):
                return False

        def spy_db_lock(rid):
            seen['checkedout_at_db_lock'] = db.engine.pool.checkedout()
            return real_db_lock(rid)

        with patch.object(job_queue, '_enqueue_lock', SpyLock()), \
                patch.object(summary_job_slot, 'lock_recording', side_effect=spy_db_lock), \
                patch.object(llm_config, 'is_configured', return_value=True):
            jid = reprocessing.queue_summary_reprocess(
                _fresh(Recording, rec.id), db.session.get(User, world['admin']))
        assert seen.get('held_on_entry') is True, seen
        assert seen['checkedout_at_lock'] >= 1, seen
        assert seen['checkedout_at_db_lock'] == seen['checkedout_at_lock'], seen
        assert isinstance(jid, int) and _jobs(rec.id)[0].id == jid


def test_f3_an_editors_reprocess_merges_and_persists_the_prompt_variables(world):
    """F3 addition: a non-owner editor keeps the owner's variables and adds
    their own; the merge is persisted with the job in the same transaction."""
    with app.app_context():
        owner = db.session.get(User, world['admin'])
        rec = _rec(world, summary='Old summary', prompt_variables={'agenda': 'owner', 'place': 'owner'})
        s = uuid.uuid4().hex[:6]
        editor = User(username=f't4e_{s}', email=f't4e_{s}@local.test', password='x', is_admin=False)
        db.session.add(editor)
        db.session.flush()
        db.session.add(InternalShare(recording_id=rec.id, owner_id=owner.id,
                                     shared_with_user_id=editor.id, can_edit=True))
        db.session.commit()
        world['made']['users'].append(editor.id)
        try:
            with patch('src.services.recording_access.sharing_enabled', return_value=True), \
                    patch.object(llm_config, 'is_configured', return_value=True):
                jid = reprocessing.queue_summary_reprocess(
                    _fresh(Recording, rec.id), _fresh(User, editor.id),
                    prompt_variables={'agenda': 'editor', 'sprint': 'w3'})
            assert isinstance(jid, int)
            out = _fresh(Recording, rec.id)
            assert out.prompt_variables == {'agenda': 'editor', 'place': 'owner', 'sprint': 'w3'}, \
                out.prompt_variables
            assert json.loads(_fresh(ProcessingJob, jid).params)['user_id'] == editor.id
        finally:
            with app.app_context():
                InternalShare.query.filter_by(recording_id=rec.id,
                                              shared_with_user_id=editor.id).delete()
                db.session.commit()


def test_f3_a_refused_reprocess_leaves_merged_variables_and_summary_untouched(world):
    """F3 addition: when SummarySlotBusy refuses the manual transaction, the
    prompt_variables assignment inside it never happens: old values and
    summary stay."""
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
        assert out.summary == 'Old summary' and len(_jobs(rec.id)) == 1


def test_catch_up_bypassing_the_enqueue_lock_keeps_one_active_summary_job(world):
    """T04 fix R2: catch-up enqueues without _enqueue_lock (its slot check
    runs under the recording row write lock). Racing it with a manual
    reprocess on the same recording (real threads, barrier, 6 rounds) leaves
    exactly one active summary job; the loser refuses or reports None
    without clearing the winner's data or losing the count."""
    with app.app_context():
        job_queue.init_app(app)
    for round_no in range(6):
        with app.app_context():
            rec = _rec(world, summary='Original summary', prompt_variables={'keep': 'old'})
            rid = rec.id
            db.session.add(Event(recording_id=rid, title='Keep me', start_datetime=COMPLETED_AT))
            db.session.commit()
        barrier = threading.Barrier(2)
        out = {}

        def manual():
            with app.app_context(), patch.object(llm_config, 'is_configured', return_value=True):
                try:
                    out['manual'] = reprocessing.queue_summary_reprocess(
                        db.session.get(Recording, rid), db.session.get(User, world['admin']),
                        prompt_variables={'client': 'New'})
                except BaseException as exc:  # noqa: BLE001
                    out['manual'] = (type(exc).__name__, getattr(exc, 'code', None))

        def catch_up():
            with app.app_context(), patch.object(llm_config, 'is_configured', return_value=True):
                try:
                    out['auto'] = reprocessing.queue_catch_up_summary(
                        db.session.get(Recording, rid), db.session.get(User, world['admin']))
                except BaseException as exc:  # noqa: BLE001
                    out['auto'] = (type(exc).__name__, getattr(exc, 'code', None))

        threads = [_both(barrier, manual), _both(barrier, catch_up)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(15)
        assert not any(t.is_alive() for t in threads), (round_no, out)
        with app.app_context():
            _check_manual_outcome(rid, out)
            _clear_jobs(rid)
