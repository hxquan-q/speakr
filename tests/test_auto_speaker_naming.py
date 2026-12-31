"""Automatic speaker naming for new recordings (T03; 01-spec AC-5/6/7/9/10).

Exercises ``src/services/auto_speaker_naming.auto_name_speakers`` against the
real database (no request context, as in worker jobs):

- LLM answer semantics: a real name passes the anti-guess gate, an empty
  string gets a placeholder, a missing key keeps SPEAKER_xx, an empty dict /
  an exception / non-JSON renames nobody; the marker is written in every
  examined case;
- the anti-guess gate: name must appear in the transcript, one person per
  name, no clash with an existing real name, a generic name is not a name,
  both speakers given one name -> both placeholders;
- placeholders: locale template (zh 发言人 N / en Speaker N), numbered by
  first appearance of the generic labels, unique, never in participants,
  real names are in participants; only the transcript speaker field is
  written; voice profiles / saved speakers / snippets / usage are untouched;
  speaker_label_map follows the rename;
- once: a second call does nothing (no new LLM call, no new write);
- identity protection: a record deleted or reused during the LLM call is not
  written to (rename branch, empty-answer branch, marker-only branch);
- failure isolation: a failing write never raises out of the call;
- manual update_speakers still renames a placeholder recording.

Conditions, the boundary rule table, DEBUG-log checks and the known AC-9
catch-up prompt gap live in tests/test_auto_speaker_naming_flow.py.
Fixtures and helpers are in tests/auto_speaker_naming_support.py.

SHARED-DB: every test removes its users, recordings, jobs, speakers and
settings.
"""

from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from src.app import app, db
from src.models import ProcessingJob, Recording, Speaker, SpeakerSnippet, SpeakerVoiceSample, User
from src.services import auto_speaker_naming as naming
from src.services import speaker_identification as ident
from tests.auto_speaker_naming_support import (  # noqa: F401 (fixture re-export)
    SEGMENTS, SINCE, SINCE_DT, _affect, _answer, _get, _rec, _speakers, world,
)


# --- LLM answer semantics ----------------------------------------------------

def test_real_name_is_written_to_transcript_and_participants_without_side_effects(world):
    rid = _rec(world)
    fake, calls = _answer({'SPEAKER_00': 'Tom', 'SPEAKER_01': '李四'})
    with patch('src.services.speaker.update_speaker_usage') as usage, \
            patch('src.services.speaker_assignment.apply_speaker_names') as apply, \
            patch('src.services.speaker.update_voice_profiles') as train, \
            patch('src.services.speaker_snippets.create_speaker_snippets') as snip:
        assert _affect(rid, fake) is True
    out = _get(rid)
    assert _speakers(rid) == ['Tom', '李四', 'Tom']
    assert out.participants == 'Tom, 李四'
    assert out.auto_speaker_named_at is not None
    assert len(calls) == 1 and calls[0][2] is None  # no candidate list
    assert calls[0][1] == world['admin']
    usage.assert_not_called()
    apply.assert_not_called()
    train.assert_not_called()
    snip.assert_not_called()
    assert Speaker.query.filter_by(user_id=world['admin']).count() == 0
    assert SpeakerVoiceSample.query.filter_by(user_id=world['admin']).count() == 0
    assert SpeakerSnippet.query.filter_by(recording_id=rid).count() == 0
    assert ProcessingJob.query.filter_by(recording_id=rid).count() == 0


def test_the_label_map_follows_the_rename(world):
    emb = {'SPEAKER_00': [0.1] * 8, 'SPEAKER_01': [0.2] * 8}
    rid = _rec(world, speaker_embeddings=emb)
    fake, _ = _answer({'SPEAKER_00': 'Tom', 'SPEAKER_01': ''})
    assert _affect(rid, fake) is True
    assert _get(rid).speaker_label_map == {'SPEAKER_00': 'Tom', 'SPEAKER_01': '发言人 2'}


def test_empty_string_gets_a_placeholder_but_a_missing_key_keeps_the_label(world):
    rid = _rec(world)
    fake, _ = _answer({'SPEAKER_00': ''})  # SPEAKER_01 missing
    assert _affect(rid, fake) is True
    assert _speakers(rid) == ['发言人 1', 'SPEAKER_01', '发言人 1']
    assert _get(rid).participants is None  # placeholders are not participants


@pytest.mark.parametrize('answer', [{}, None])
def test_empty_answer_renames_nobody_and_writes_the_marker(world, answer):
    rid = _rec(world)
    fake, _ = _answer(answer)
    assert _affect(rid, fake) is False
    out = _get(rid)
    assert out.auto_speaker_named_at is not None
    assert _speakers(rid) == ['SPEAKER_00', 'SPEAKER_01', 'SPEAKER_00']
    assert out.participants is None


def test_non_json_llm_output_is_an_empty_answer(world):
    rid = _rec(world)
    reply = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='I think the speakers are Tom and Li.'))])
    with app.app_context(), \
            patch('src.services.llm.call_llm_completion', return_value=reply), \
            patch.object(ident, 'identify_speakers_from_transcript', ident.identify_speakers_from_transcript):
        assert naming.auto_name_speakers(_get(rid)) is False
    out = _get(rid)
    assert out.auto_speaker_named_at is not None
    assert _speakers(rid) == ['SPEAKER_00', 'SPEAKER_01', 'SPEAKER_00']


def test_llm_exception_and_not_configured_keep_labels_and_write_the_marker(world):
    rid = _rec(world)
    boom = MagicMock(side_effect=RuntimeError('provider down'))
    with app.app_context(), patch('src.services.llm.call_llm_completion', boom):
        assert naming.auto_name_speakers(_get(rid)) is False
    assert _get(rid).auto_speaker_named_at is not None
    assert _speakers(rid) == ['SPEAKER_00', 'SPEAKER_01', 'SPEAKER_00']

    rid2 = _rec(world)
    from src.services.llm import LLMNotConfiguredError

    def not_configured(*a, **k):
        raise LLMNotConfiguredError('no text model')

    with app.app_context(), patch('src.services.llm.call_llm_completion', not_configured):
        assert naming.auto_name_speakers(_get(rid2)) is False
    assert _get(rid2).auto_speaker_named_at is not None
    assert _speakers(rid2) == ['SPEAKER_00', 'SPEAKER_01', 'SPEAKER_00']


# --- the anti-guess gate -----------------------------------------------------

def test_gate_failures_become_placeholders(world):
    rid = _rec(world)
    # SPEAKER_00's name never appears; SPEAKER_01 gets the same name as 00
    # (one person per name) and SPEAKER_00 also gets a generic label.
    fake, _ = _answer({'SPEAKER_00': 'Tom', 'SPEAKER_01': 'Tom'})
    assert _affect(rid, fake) is True
    assert _speakers(rid) == ['发言人 1', '发言人 2', '发言人 1']

    rid2 = _rec(world, segments=[
        {'speaker': 'SPEAKER_00', 'sentence': 'Bob arrived late.'},
        {'speaker': 'SPEAKER_01', 'sentence': 'Tom arrived on time.'},
    ])
    fake2, _ = _answer({'SPEAKER_00': 'Alice', 'SPEAKER_01': 'Speaker 1'})
    assert _affect(rid2, fake2) is True
    assert _speakers(rid2) == ['发言人 1', '发言人 2']
    assert _get(rid2).participants is None


def test_existing_real_name_is_not_overwritten_nor_reused(world):
    segs = [
        {'speaker': 'Dana', 'sentence': 'Dana will present.'},
        {'speaker': 'SPEAKER_01', 'sentence': 'Dana, thanks. Tom here too.'},
    ]
    rid = _rec(world, segments=segs)
    fake, _ = _answer({'SPEAKER_01': 'Dana'})  # clashes with existing real name
    assert _affect(rid, fake) is True
    assert _speakers(rid) == ['Dana', '发言人 1']
    # Only the placeholder was renamed -> no real name written by this call,
    # so participants is not rewritten (Dana's existing name stays untouched).
    assert _get(rid).participants is None

    rid2 = _rec(world, segments=segs)
    fake2, _ = _answer({'SPEAKER_01': 'Tom'})  # existing Dana untouched, Tom accepted
    assert _affect(rid2, fake2) is True
    assert _speakers(rid2) == ['Dana', 'Tom']
    assert _get(rid2).participants == 'Dana, Tom'

    segs3 = [
        {'speaker': 'Dana', 'sentence': 'Dana will present.'},
        {'speaker': 'SPEAKER_01', 'sentence': 'Dana, thanks. Tom here.'},
    ]
    rid3 = _rec(world, segments=segs3)
    fake3, _ = _answer({'SPEAKER_01': '  dana '})  # case/space ignored
    assert _affect(rid3, fake3) is True
    assert _speakers(rid3) == ['Dana', '发言人 1']


# --- placeholders ------------------------------------------------------------

def test_placeholders_follow_the_owner_language_and_first_appearance(world):
    segs = [
        {'speaker': 'SPEAKER_00', 'sentence': 'One.'},
        {'speaker': 'SPEAKER_01', 'sentence': 'Two.'},
        {'speaker': 'SPEAKER_02', 'sentence': 'Three.'},
    ]
    rid = _rec(world, segments=segs)
    fake, _ = _answer({'SPEAKER_00': 'Tom', 'SPEAKER_01': '', 'SPEAKER_02': 'Nobody'})
    assert _affect(rid, fake) is True
    # 00 fails (Tom not in text) -> 发言人 1 (index 1); 01 empty -> 发言人 2;
    # 02 'Nobody' fails -> 发言人 3. Numbers are index+1 per first appearance.
    assert _speakers(rid) == ['发言人 1', '发言人 2', '发言人 3']

    with app.app_context():
        admin = db.session.get(User, world['admin'])
        admin.ui_language = 'en'
        admin.output_language = None
        db.session.commit()
    rid2 = _rec(world, segments=segs)
    fake2, _ = _answer({'SPEAKER_00': '', 'SPEAKER_01': '', 'SPEAKER_02': ''})
    assert _affect(rid2, fake2) is True
    assert _speakers(rid2) == ['Speaker 1', 'Speaker 2', 'Speaker 3']


def test_placeholders_never_clash_with_existing_names(world):
    segs = [
        {'speaker': '发言人 1', 'sentence': 'I am already named.'},
        {'speaker': 'SPEAKER_00', 'sentence': 'No name here.'},
    ]
    rid = _rec(world, segments=segs)
    fake, _ = _answer({'SPEAKER_00': ''})
    assert _affect(rid, fake) is True
    # The second generic label's index+1 would be Speaker 1 in Chinese template
    # 发言人 2; but check no duplicate name is produced.
    names = _speakers(rid)
    assert len(set(names)) == 2
    assert names[0] == '发言人 1'
    assert names[1].startswith('发言人 ')


def test_real_name_only_goes_to_participants_and_delivery_names(world):
    from src.services import delivery_sync_documents as dsd
    rid = _rec(world)
    fake, _ = _answer({'SPEAKER_00': 'Tom', 'SPEAKER_01': ''})
    assert _affect(rid, fake) is True
    out = _get(rid)
    assert out.participants == 'Tom'
    assert '发言人' not in out.participants
    fake2, _ = _answer({'SPEAKER_00': '', 'SPEAKER_01': ''})
    rid2 = _rec(world)
    assert _affect(rid2, fake2) is True
    out2 = _get(rid2)
    assert out2.participants is None
    with app.app_context():
        payload, err = dsd.build_payload(_get(rid2))
    assert err is None
    names = [d['filename'] for d in payload['documents']]
    assert all('发言人' not in n for n in names)


# --- once ----------------------------------------------------------------

def test_named_once_and_never_again(world):
    rid = _rec(world)
    fake, calls = _answer({'SPEAKER_00': 'Tom', 'SPEAKER_01': '李四'})
    assert _affect(rid, fake) is True
    first = _speakers(rid)
    fake2, calls2 = _answer({'SPEAKER_00': 'Other'})
    assert _affect(rid, fake2) is False
    assert calls2 == []
    assert _speakers(rid) == first


# --- identity protection -----------------------------------------------------

def _delete_and_reuse(rid, user_id):
    with db.engine.begin() as conn:
        conn.execute(Recording.__table__.delete().where(Recording.__table__.c.id == rid))
        conn.execute(Recording.__table__.insert().values(
            id=rid, user_id=user_id, title='New upload', status='QUEUED',
            transcription='new upload', original_filename='new.mp3',
            created_at=datetime.utcnow() + timedelta(seconds=5)))


@pytest.mark.parametrize('branch', ['rename', 'mark_only', 'empty_answer'])
def test_a_deleted_or_reused_recording_is_not_written_to(world, branch):
    rid = _rec(world)
    if branch == 'mark_only':
        rid = _rec(world, segments=[{'speaker': 'Dana', 'sentence': 'Dana here.'}])
        rec = _get(rid)
        _delete_and_reuse(rid, world['admin'])  # gone before the marker check
        with app.app_context():
            assert naming.auto_name_speakers(rec) is False
        with app.app_context():
            assert db.session.get(Recording, rid).transcription == 'new upload'
            assert db.session.get(Recording, rid).auto_speaker_named_at is None
        return
    answer = {'SPEAKER_00': 'Tom', 'SPEAKER_01': '李四'} if branch == 'rename' else {}

    def fake(data, user_id, candidate_names=None):
        _delete_and_reuse(rid, world['admin'])
        return dict(answer)

    with app.app_context(), patch.object(ident, 'identify_speakers_from_transcript', fake):
        assert naming.auto_name_speakers(_get(rid)) is False
    with app.app_context():
        row = db.session.get(Recording, rid)
        assert row.transcription == 'new upload'
        assert row.auto_speaker_named_at is None


# --- isolation and manual rename -------------------------------------------

def test_auto_naming_never_raises_when_the_write_fails(world):
    rid = _rec(world)
    from src.services.speaker_assignment import apply_speaker_names as _real  # noqa: F401
    fake, _ = _answer({'SPEAKER_00': 'Tom', 'SPEAKER_01': '李四'})
    with app.app_context(), \
            patch.object(ident, 'identify_speakers_from_transcript', fake), \
            patch('src.services.voice_profiles.record_label_names', side_effect=RuntimeError('disk full')):
        assert naming.auto_name_speakers(_get(rid)) is False
    out = _get(rid)
    assert out.auto_speaker_named_at is None
    assert _speakers(rid) == ['SPEAKER_00', 'SPEAKER_01', 'SPEAKER_00']


def test_manual_update_speakers_still_renames_a_placeholder_recording(world):
    from tests.support import login_client
    rid = _rec(world)
    fake, _ = _answer({'SPEAKER_00': 'Tom', 'SPEAKER_01': ''})
    assert _affect(rid, fake) is True
    assert _speakers(rid) == ['Tom', '发言人 2', 'Tom']
    prev = app.config.get('WTF_CSRF_ENABLED')
    app.config['WTF_CSRF_ENABLED'] = False
    try:
        with app.app_context():
            admin = db.session.get(User, world['admin'])
            client = login_client(app, admin)
            with patch('src.api.recordings.reindex_recording_chunks_async'), \
                    patch('src.file_exporter.ENABLE_AUTO_EXPORT', False), \
                    patch('src.services.speaker.update_voice_profiles', return_value=(0, 0)):
                resp = client.post(f'/recording/{rid}/update_speakers', json={
                    'speaker_map': {'发言人 2': {'name': '王五', 'isMe': False}},
                    'regenerate_summary': False})
            assert resp.status_code == 200, resp.get_data(as_text=True)
    finally:
        app.config['WTF_CSRF_ENABLED'] = prev
    assert _speakers(rid) == ['Tom', '王五', 'Tom']
    assert _get(rid).participants == 'Tom, 王五'

