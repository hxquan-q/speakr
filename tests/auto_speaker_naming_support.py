"""Shared fixtures and helpers for the auto speaker naming tests
(T03: tests/test_auto_speaker_naming.py and tests/test_auto_speaker_naming_flow.py).

Not a test module (no test_ functions). Provides the ``world`` fixture
(administrator + plain user, ``OSS_AUTO_IMPORT_SCHEDULED=true``, a baseline,
with cleanup) and the recording/answer helpers both test files use.
"""

import json
import uuid
from datetime import datetime, timedelta
from unittest.mock import patch

import pytest

from src.app import app, db
from src.models import ProcessingJob, Recording, Speaker, SpeakerSnippet, SpeakerVoiceSample, SystemSetting, User
from src.services import auto_speaker_naming as naming
from src.services import scheduled_oss_autosummary as scheduled
from src.services import speaker_identification as ident

SINCE = '2026-01-01T00:00:00.000000Z'
SINCE_DT = datetime(2026, 1, 1)
SEGMENTS = [
    {'speaker': 'SPEAKER_00', 'sentence': '大家好，我叫Tom，今天开会', 'start_time': 0.0, 'end_time': 2.0},
    {'speaker': 'SPEAKER_01', 'sentence': '请Tom来说一下，我是李四', 'start_time': 2.0, 'end_time': 4.0},
    {'speaker': 'SPEAKER_00', 'sentence': '明天见', 'start_time': 4.0, 'end_time': 6.0},
]


@pytest.fixture
def world(monkeypatch):
    """An administrator, the scheduled switch on, a baseline; made rows removed.

    The baseline setting is snapshotted first and put back afterwards (a
    pre-existing row is restored, a row this fixture created is deleted).
    """
    monkeypatch.setenv('OSS_AUTO_IMPORT_SCHEDULED', 'true')
    made = {'users': [], 'recordings': []}
    with app.app_context():
        admin = User(username=f'asn_a_{uuid.uuid4().hex[:6]}', email=f'asn_a_{uuid.uuid4().hex[:6]}@local.test',
                     password='x', is_admin=True, ui_language='zh', output_language='zh')
        plain = User(username=f'asn_u_{uuid.uuid4().hex[:6]}', email=f'asn_u_{uuid.uuid4().hex[:6]}@local.test',
                     password='x', is_admin=False, ui_language='zh', output_language='zh')
        db.session.add_all([admin, plain])
        db.session.commit()
        made['users'].extend([admin.id, plain.id])
        made['admin'] = admin.id
        made['plain'] = plain.id
        previous = SystemSetting.query.filter_by(key=scheduled.SINCE_KEY).first()
        if previous is None:
            snapshot = None
        else:
            snapshot = (previous.value, previous.description, previous.setting_type)
        SystemSetting.set_setting(scheduled.SINCE_KEY, SINCE)
        w = {'admin': admin.id, 'plain': plain.id, 'made': made}
        yield w
    with app.app_context():
        db.session.rollback()
        ids = made['recordings']
        if ids:
            ProcessingJob.query.filter(ProcessingJob.recording_id.in_(ids)).delete(synchronize_session=False)
            SpeakerSnippet.query.filter(SpeakerSnippet.recording_id.in_(ids)).delete(synchronize_session=False)
            Recording.query.filter(Recording.id.in_(ids)).delete(synchronize_session=False)
        SpeakerVoiceSample.query.filter(SpeakerVoiceSample.user_id.in_(made['users'])).delete(synchronize_session=False)
        Speaker.query.filter(Speaker.user_id.in_(made['users'])).delete(synchronize_session=False)
        row = SystemSetting.query.filter_by(key=scheduled.SINCE_KEY).first()
        if snapshot is None:
            if row is not None:
                db.session.delete(row)
        elif row is None:
            value, description, setting_type = snapshot
            db.session.add(SystemSetting(key=scheduled.SINCE_KEY, value=value,
                                         description=description, setting_type=setting_type))
        else:
            row.value, row.description, row.setting_type = snapshot
        User.query.filter(User.id.in_(made['users'])).delete(synchronize_session=False)
        db.session.commit()


def _rec(world, *, segments=SEGMENTS, owner='admin', created_at=None, transcription=None, **extra):
    """A segmented recording created after the baseline (by default)."""
    with app.app_context():
        rec = Recording(
            user_id=world[owner], title='Auto name', status='COMPLETED', original_filename='a.mp3',
            audio_path='local://a.mp3',
            transcription=transcription if transcription is not None else json.dumps(segments, ensure_ascii=False),
            created_at=created_at or datetime.utcnow() + timedelta(seconds=1),
            **extra)
        db.session.add(rec)
        db.session.commit()
        world['made']['recordings'].append(rec.id)
        return rec.id


def _get(rec_id):
    db.session.expire_all()
    return db.session.get(Recording, rec_id)


def _speakers(rec_id):
    return [s['speaker'] for s in json.loads(_get(rec_id).transcription)]


def _answer(mapping):
    """A fake identify_speakers_from_transcript returning the given map.

    ``None`` is returned as ``None`` (a missing answer), not passed to
    ``dict()``.
    """
    calls = []

    def fake(data, user_id, candidate_names=None):
        calls.append((data, user_id, candidate_names))
        return None if mapping is None else dict(mapping)

    return fake, calls


def _affect(rec_id, fake):
    with app.app_context(), patch.object(ident, 'identify_speakers_from_transcript', fake):
        return naming.auto_name_speakers(_get(rec_id))
