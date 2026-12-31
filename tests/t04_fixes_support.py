"""Shared fixture and helpers for the T04 acceptance tests
(tests/test_t04_fixes.py and tests/test_t04_fixes_log.py).

Not a test module (no test_ functions). The ``world`` fixture creates one
administrator and removes every row the test made: recordings, jobs, events,
audit rows, ledger rows it inserted and the user. Global SystemSetting rows
are snapshotted before a test changes them and put back afterwards.
"""

import uuid
from datetime import datetime, timedelta

import pytest
from sqlalchemy import update

from src.app import app, db
from src.models import AuditEvent, Event, OssAutoImportObject, ProcessingJob, Recording, SystemSetting, User

TRANSCRIPT = "We agreed to move the launch to next quarter. " * 4
SUMMARY = "The launch moves to next quarter."
COMPLETED_AT = datetime(2026, 6, 1, 9, 30, 0)


def _setting(world, key, value, *, setting_type='string'):
    """Set one global setting, snapshotting its pre-test value first."""
    made = world['made']
    if key not in made['settings_before']:
        row = SystemSetting.query.filter_by(key=key).first()
        made['settings_before'][key] = None if row is None else (
            row.value, row.description, row.setting_type)
    if key not in made['settings']:
        made['settings'].append(key)
    SystemSetting.set_setting(key, value, setting_type=setting_type)


def _restore_setting(key, snapshot):
    row = SystemSetting.query.filter_by(key=key).first()
    if snapshot is None:
        if row is not None:
            db.session.delete(row)
        return
    value, description, setting_type = snapshot
    if row is None:
        db.session.add(SystemSetting(key=key, value=value, description=description,
                                     setting_type=setting_type))
    else:
        row.value, row.description, row.setting_type = snapshot


@pytest.fixture
def world(monkeypatch):
    """One admin owner plus the rows the test makes; all removed afterwards.

    Settings set through ``_setting`` are snapshotted first and restored on
    teardown; ledger rows are removed only when this test inserted them
    (ids not present before the test).
    """
    monkeypatch.setenv('OSS_AUTO_IMPORT_SCHEDULED', 'true')
    made = {'users': [], 'recordings': [], 'jobs': [], 'settings': [],
            'settings_before': {}, 'ledger_before': set()}
    with app.app_context():
        s = uuid.uuid4().hex[:6]
        admin = User(username=f't4a_{s}', email=f't4a_{s}@local.test', password='x',
                     is_admin=True, extract_events=True, ui_language='zh')
        db.session.add(admin)
        db.session.commit()
        made['users'].append(admin.id)
        made['ledger_before'] = {r.id for r in OssAutoImportObject.query.with_entities(
            OssAutoImportObject.id).all()}
        yield {'admin': admin.id, 'made': made, 'suffix': s}
    with app.app_context():
        db.session.rollback()
        for rid in made['recordings']:
            ProcessingJob.query.filter_by(recording_id=rid).delete()
            Event.query.filter_by(recording_id=rid).delete()
            AuditEvent.query.filter_by(recording_id=rid).delete()
            Recording.query.filter_by(id=rid).delete()
        inserted = [r.id for r in OssAutoImportObject.query.with_entities(
            OssAutoImportObject.id).all() if r.id not in made['ledger_before']]
        if inserted:
            OssAutoImportObject.query.filter(OssAutoImportObject.id.in_(inserted)).delete(
                synchronize_session=False)
        for key in made['settings']:
            _restore_setting(key, made['settings_before'].get(key))
        User.query.filter(User.id.in_(made['users'])).delete(synchronize_session=False)
        db.session.commit()


def _rec(w, *, status='COMPLETED', transcription=TRANSCRIPT, summary='[Summary generation failed: old]',
         attempts=0, created_at=None, **extra):
    extra.setdefault('title', 'T04')
    rec = Recording(
        user_id=w['admin'], status=status, original_filename='t.mp4',
        audio_path='local://t.mp4', transcription=transcription, summary=summary,
        error_message='old error', completed_at=COMPLETED_AT,
        created_at=created_at or COMPLETED_AT - timedelta(hours=1),
        auto_summary_attempts=attempts, **extra)
    db.session.add(rec)
    db.session.commit()
    w['made']['recordings'].append(rec.id)
    return rec


def _fresh(model, pk):
    db.session.expire_all()
    return db.session.get(model, pk)


def _jobs(rid):
    db.session.expire_all()
    return ProcessingJob.query.filter_by(recording_id=rid).order_by(ProcessingJob.id).all()


def _claim(job_id):
    db.session.execute(update(ProcessingJob).where(
        ProcessingJob.id == job_id, ProcessingJob.status == 'queued').values(
        status='processing', started_at=datetime.utcnow()))
    db.session.commit()
    job = db.session.get(ProcessingJob, job_id)
    db.session.refresh(job)
    return job
