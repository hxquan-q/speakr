"""Shared fixture and helpers for the CP3 R1 final verification tests
(tests/test_cp3_verify_logs.py, tests/test_cp3_verify_logic.py,
tests/test_cp3_verify_catchup.py).

Not a test module (no test_ functions). The ``w`` fixture makes one admin
owner, snapshots every global SystemSetting it changes and restores it after,
and removes the rows the test made (recordings, jobs, events, audit rows,
the user).
"""

import json
import uuid
from datetime import datetime, timedelta

import pytest

from src.app import app, db
from src.models import AuditEvent, Event, ProcessingJob, Recording, SystemSetting, User
from src.services import scheduled_oss_autosummary as scheduled

SINCE = '2026-01-01T00:00:00.000000Z'
SINCE_DT = datetime(2026, 1, 1)
TRANS = 'We agreed to move the launch to next quarter. ' * 4
COMPLETED_AT = datetime(2026, 6, 1, 9, 30, 0)
MARK_TRANS = 'SECRET-VERIFY-TRANSCRIPT-MARKER'
MARK_NAME = 'SECRET-VERIFY-NAME-MARKER'
MARK_CODE = 'SECRET-VERIFY-CODE-MARKER'


@pytest.fixture
def w(monkeypatch):
    """One admin owner, settings snapshotted/restored, rows removed after."""
    monkeypatch.setenv('OSS_AUTO_IMPORT_SCHEDULED', 'true')
    made = {'users': [], 'recordings': [], 'settings_before': {}, 'settings': []}

    def remember(key):
        if key not in made['settings_before']:
            row = SystemSetting.query.filter_by(key=key).first()
            made['settings_before'][key] = None if row is None else (
                row.value, row.description, row.setting_type)
            made['settings'].append(key)

    def setting(key, value, setting_type='string'):
        remember(key)
        SystemSetting.set_setting(key, value, setting_type=setting_type)

    with app.app_context():
        s = uuid.uuid4().hex[:6]
        admin = User(username=f'cv_a_{s}', email=f'cv_a_{s}@local.test', password='x',
                     is_admin=True, ui_language='zh', output_language='zh')
        db.session.add(admin)
        db.session.commit()
        made['users'].append(admin.id)
        yield {'admin': admin.id, 'made': made, 'setting': setting}
    with app.app_context():
        db.session.rollback()
        for rid in made['recordings']:
            ProcessingJob.query.filter_by(recording_id=rid).delete()
            Event.query.filter_by(recording_id=rid).delete()
            AuditEvent.query.filter_by(recording_id=rid).delete()
            Recording.query.filter_by(id=rid).delete()
        for key in made['settings']:
            row = SystemSetting.query.filter_by(key=key).first()
            snap = made['settings_before'][key]
            if snap is None:
                if row is not None:
                    db.session.delete(row)
            elif row is None:
                db.session.add(SystemSetting(key=key, value=snap[0], description=snap[1],
                                             setting_type=snap[2]))
            else:
                row.value, row.description, row.setting_type = snap
        User.query.filter(User.id.in_(made['users'])).delete(synchronize_session=False)
        db.session.commit()


def _rec(w, *, transcription=TRANS, summary='[Summary generation failed: old]', status='COMPLETED',
         attempts=0, completed_at=COMPLETED_AT, created_at=None, **extra):
    extra.setdefault('title', 'Verify')
    rec = Recording(user_id=w['admin'], status=status, original_filename='v.mp3',
                    audio_path='local://v.mp3', transcription=transcription, summary=summary,
                    error_message='old error', completed_at=completed_at,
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


def _claim(jid):
    job = _fresh(ProcessingJob, jid)
    job.status = 'processing'
    job.started_at = datetime.utcnow()
    db.session.commit()
    return job


def _reply(text):
    from types import SimpleNamespace
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=text, reasoning=None),
                                                    finish_reason='stop')], usage=None)


def _all_text(caplog):
    parts = [r.getMessage() for r in caplog.records]
    parts += [str(r.exc_info[1]) for r in caplog.records
              if r.exc_info and len(r.exc_info) > 1 and r.exc_info[1] is not None]
    return '\n'.join(parts)


def _auto_rec(w):
    """An admin recording created after the baseline, with generic labels."""
    w['setting'](scheduled.SINCE_KEY, SINCE)
    segs = [{'speaker': 'SPEAKER_00', 'sentence': f'{MARK_TRANS} 我叫Tom'},
            {'speaker': 'SPEAKER_01', 'sentence': f'请Tom来说一下 {MARK_TRANS}'}]
    return _rec(w, transcription=json.dumps(segs, ensure_ascii=False))


class _CodeError(Exception):
    code = MARK_CODE
