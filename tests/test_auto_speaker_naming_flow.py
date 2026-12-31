"""Automatic speaker naming: conditions, boundary rule and DEBUG logs for T03
(01-spec AC-5/6/7/9/10).

Companion of tests/test_auto_speaker_naming.py (which holds the write-back,
placeholders, anti-guess gate, once-only and identity-protection cases). The
shared fixtures and helpers are in tests/auto_speaker_naming_support.py.

- eligibility: switch, baseline, administrator owner, once-only marker,
  segmented JSON only; no generic label -> marker only, no LLM call;
- the boundary rule table (CJK substring, Latin/other between non-letters,
  accents like Renée);
- AC-9: DEBUG logs during the auto-naming call hold neither transcript text,
  the raw LLM response nor the names; the non-quiet path still logs them;
  the catch-up summary prompt DEBUG log holds no transcript or notes
  (T04/SPR-20261230-04).

Manual update_speakers regression lives in tests/test_auto_speaker_naming.py.

SHARED-DB: every test removes its users, recordings, jobs, speakers and
settings.
"""

import logging
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from src.app import app, db
from src.models import SystemSetting, User
from src.services import auto_speaker_naming as naming
from src.services import scheduled_oss_autosummary as scheduled
from src.services import speaker_identification as ident
from tests.auto_speaker_naming_support import (  # noqa: F401 (fixture re-export)
    SEGMENTS, SINCE, SINCE_DT, _affect, _answer, _get, _rec, _speakers, world,
)


# --- eligibility -------------------------------------------------------------

def test_switch_off_or_baseline_after_or_non_admin_or_marked_is_skipped(world, monkeypatch):
    fake, calls = _answer({'SPEAKER_00': 'Tom', 'SPEAKER_01': ''})
    off_id = _rec(world)
    monkeypatch.setenv('OSS_AUTO_IMPORT_SCHEDULED', 'false')
    assert _affect(off_id, fake) is False
    assert calls == [] and _get(off_id).auto_speaker_named_at is None
    monkeypatch.setenv('OSS_AUTO_IMPORT_SCHEDULED', 'true')

    old_id = _rec(world, created_at=SINCE_DT - timedelta(hours=1))
    plain_id = _rec(world, owner='plain')
    marked_id = _rec(world, auto_speaker_named_at=datetime.utcnow() - timedelta(days=1))
    for rid in (old_id, plain_id, marked_id):
        assert _affect(rid, fake) is False
    assert calls == []
    for rid in (old_id, plain_id):
        assert _get(rid).auto_speaker_named_at is None
        assert _speakers(rid) == ['SPEAKER_00', 'SPEAKER_01', 'SPEAKER_00']
    assert _get(marked_id).auto_speaker_named_at is not None


def test_no_baseline_skips(world):
    with app.app_context():
        row = SystemSetting.query.filter_by(key=scheduled.SINCE_KEY).first()
        db.session.delete(row)
        db.session.commit()
    rid = _rec(world)
    fake, calls = _answer({'SPEAKER_00': 'Tom'})
    assert _affect(rid, fake) is False
    assert calls == [] and _get(rid).auto_speaker_named_at is None


@pytest.mark.parametrize('transcription', [
    'plain text transcript without segments',
    '{"speaker": "SPEAKER_00"}',
    '[]',
    '[{"speaker":"SPEAKER_00"',  # broken JSON
])
def test_non_segmented_transcript_is_left_alone_without_marker(world, transcription):
    rid = _rec(world, transcription=transcription)
    fake, calls = _answer({'SPEAKER_00': 'Tom'})
    assert _affect(rid, fake) is False
    assert calls == []
    out = _get(rid)
    assert out.auto_speaker_named_at is None
    assert out.transcription == transcription


def test_no_generic_label_only_writes_the_marker_and_never_calls_the_llm(world):
    segs = [{'speaker': 'Dana', 'sentence': 'Hello Dana.'}, {'speaker': 'SPEAKER_00', 'sentence': 'x'}]
    segs[1]['speaker'] = 'Kim'
    rid = _rec(world, segments=segs)
    fake, calls = _answer({'SPEAKER_00': 'Tom'})
    assert _affect(rid, fake) is False
    assert calls == []
    assert _get(rid).auto_speaker_named_at is not None
    assert _speakers(rid) == ['Dana', 'Kim']


# --- the boundary rule table ------------------------------------------------

@pytest.mark.parametrize('sentence, name, expected', [
    ('大家好，我叫Tom，今天开会', 'Tom', True),
    ('请Tom来说一下', 'Tom', True),
    ('我是 Tom 你好', 'Tom', True),
    ('tomorrow we go', 'Tom', False),
    ('Renée 到了', 'Renée', True),
    ('我们请renée发言', 'Renée', True),
    ('Renees came', 'Renée', False),
    ('张三来了', '张三', True),
    ('小张三丰', '张三', True),
    ('张四来了', '张三', False),
])
def test_the_name_boundary_rule(sentence, name, expected):
    assert naming._appears_in(name, sentence) is expected


# --- the AC-9 gap in the catch-up summary prompt log -------------------------

def test_catch_up_summary_debug_prompt_holds_no_transcript_or_notes(world, caplog):
    """AC-9 in the scheduled flow (T04/SPR-20261230-04): the catch-up summary
    DEBUG log holds lengths only, no transcript or notes."""
    from src.services import llm_config
    import src.tasks.processing as proc
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.DEBUG, logger=app.logger.name)
    rid = _rec(world)
    with app.app_context():
        rec = _get(rid)
        rec.notes = 'SECRET-NOTE-MARKER-123'
        db.session.commit()
        db.session.get(User, world['admin']).summary_include_notes = True
        db.session.commit()
    reply = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='## Summary\nDone.',
                                                                                  reasoning=None))],
                            usage=None)
    with patch.object(llm_config, 'is_configured', return_value=True), \
            patch.object(proc, 'call_llm_completion', return_value=reply), \
            patch.object(proc, 'ENABLE_INQUIRE_MODE', False), \
            patch.object(proc, 'ENABLE_AUTO_EXPORT', False):
        with app.app_context():
            proc.generate_summary_only_task(app.app_context(), rid, catch_up=True)
    messages = '\n'.join(r.getMessage() for r in caplog.records)
    for forbidden in ('大家好，我叫Tom', 'SECRET-NOTE-MARKER-123'):
        assert forbidden not in messages


# --- AC-9 DEBUG logs ------------------------------------------------------

def test_debug_logs_during_auto_naming_hold_no_transcript_raw_reply_or_names(world, caplog):
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.DEBUG, logger=app.logger.name)
    rid = _rec(world)
    reply = '{"SPEAKER_00": "Tom", "SPEAKER_01": "李四"}'
    completion = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=reply,
                                                                                  reasoning=None))])
    with app.app_context(), \
            patch('src.services.llm.call_llm_completion', return_value=completion):
        assert naming.auto_name_speakers(_get(rid)) is True
    messages = '\n'.join(r.getMessage() for r in caplog.records if r.name.startswith('src.') or r.name == app.logger.name)
    for forbidden in ('大家好，我叫Tom', '请Tom来说一下', '明天见', reply, '李四'):
        assert forbidden not in messages
    # Info still records the recording id and counts only.
    assert any('[Auto-Speaker-Naming]' in r.getMessage() for r in caplog.records)


def test_non_quiet_identification_still_logs_the_raw_response(caplog):
    """The manual path keeps its DEBUG detail (the quiet context is per call)."""
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.DEBUG, logger=app.logger.name)
    reply = '{"SPEAKER_00": "Tom"}'
    completion = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=reply,
                                                                                  reasoning=None))])
    segs = [{'speaker': 'SPEAKER_00', 'sentence': 'Tom here.'}]
    with app.app_context(), \
            patch('src.services.llm.call_llm_completion', return_value=completion), \
            patch.object(SystemSetting, 'get_setting', side_effect=lambda key, default=None:
                         30000 if key == 'transcript_length_limit' else default):
        ident.identify_speakers_from_transcript(segs, user_id=1)
    text = '\n'.join(r.getMessage() for r in caplog.records)
    assert reply in text and 'Tom here.' in text
