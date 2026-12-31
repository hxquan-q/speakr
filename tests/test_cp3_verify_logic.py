"""CP3 R1 final verification (cp3_verify), LOGIC part: M8 (start survives a
baseline error), M9 (completed_at NULL kept), M10 (catch-up cancel), M11
(snapshot under the lock), M12-M15 (speaker naming), M16-M18 (OSS ledger and
scheduler), M19 (catch-up failure text), M20 (describe_error quiet), D1
(job_quiet), S1 (dead guide link).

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

# --- M8 (#8): start catches a baseline write error and starts the thread ----

def test_m8_start_survives_a_baseline_write_error(monkeypatch):
    started = []
    with app.app_context(), patch.object(scheduled, 'ensure_since', side_effect=RuntimeError('db down')):
        with patch.object(threading, 'Thread') as fake_thread:
            fake_thread.return_value.start.side_effect = lambda: started.append(1)
            monkeypatch.setenv('OSS_AUTO_IMPORT_SCHEDULED', 'true')
            monkeypatch.setenv('OSS_AUTO_IMPORT_SCHEDULED_INTERVAL_SECONDS', '600')
            assert scheduled.start(app) is True
    assert started == [1]


# --- M9 (#9): catch_up keeps completed_at NULL ------------------------------

def test_m9_catch_up_finish_keeps_null_and_existing_completed_at(w):
    with app.app_context():
        rec = _rec(w, completed_at=None, summary='s')
        proc.finish_processing(rec.id, catch_up=True)
        assert _fresh(Recording, rec.id).completed_at is None
        rec2 = _rec(w, summary='s')
        proc.finish_processing(rec2.id, catch_up=True)
        assert _fresh(Recording, rec2.id).completed_at == COMPLETED_AT
        # a normal finish still sets now
        rec3 = _rec(w, completed_at=None, summary='s')
        proc.finish_processing(rec3.id)
        assert _fresh(Recording, rec3.id).completed_at is not None


# --- M10 (#10): cancel of a catch-up keeps COMPLETED, never touches the transcript ---

@pytest.mark.parametrize('transcript', ['[]', '', None, 'word ' * 20])
def test_m10_cancel_of_a_catch_up_keeps_completed_and_the_transcript(w, transcript):
    with app.app_context():
        rec = _rec(w, transcription=transcript, status='QUEUED', summary=None)
        rec_row = _fresh(Recording, rec.id)
        rec_row.status = 'SUMMARIZING'
        rec_row.completed_at = COMPLETED_AT
        db.session.commit()
        view = SimpleNamespace(job_type='summarize', restore_state=None,
                               params='{"after_transcription": true, "catch_up": true}')
        seen = {'export': [], 'inquire': [], 'finish': []}
        with patch.object(proc, 'export_recording', side_effect=lambda *a: seen['export'].append(a)), \
                patch.object(proc, 'queue_inquire_chunks', side_effect=lambda *a: seen['inquire'].append(a)), \
                patch.object(proc, 'finish_processing', side_effect=lambda *a, **k: seen['finish'].append(k)):
            r = _fresh(Recording, rec.id)
            out = job_cancel.settle_recording(r, view, ran=True)
            db.session.commit()
        r = _fresh(Recording, rec.id)
        assert out == 'kept' and r.status == 'COMPLETED', (out, r.status)
        assert r.completed_at == COMPLETED_AT and r.transcription == transcript
        assert seen == {'export': [], 'inquire': [], 'finish': []}


# --- M11 (#11): snapshot taken inside the lock before clearing --------------

def test_m11_reprocess_snapshot_is_taken_under_the_lock_before_clearing(w):
    with app.app_context():
        rec = _rec(w, summary='Old summary')
        nested = []
        real_snap = job_cancel.snapshot_for_reprocess

        def spy_snap(recording, kind):
            nested.append(summary_job_slot._IN_TRANSACTION.get())
            return real_snap(recording, kind)

        with patch.object(job_cancel, 'snapshot_for_reprocess', side_effect=spy_snap), \
                patch.object(llm_config, 'is_configured', return_value=True):
            jid = reprocessing.queue_summary_reprocess(_fresh(Recording, rec.id), db.session.get(User, w['admin']))
        assert nested and all(nested), nested
        job = _fresh(ProcessingJob, jid)
        assert '"summary": "Old summary"' in job.restore_state, job.restore_state


# --- M12 (#12): non-Latin boundary -------------------------------------------

@pytest.mark.parametrize('name,sentence,expected', [
    ('Анна', 'АннаМария', False), ('Анна', 'привет Анна!', True),
    ('Tom', '我叫Tom，开会', True), ('Tom', 'tomorrow', False),
    ('Renée', '我们请renée发言', True), ('Анна', 'Анна', True),
])
def test_m12_non_latin_name_boundary(name, sentence, expected):
    assert naming._appears_in(name, sentence) is expected


# --- M13 (#13): non-str answers are ignored; only "" asks for a placeholder ---

def test_m13_non_string_answers_keep_speaker_labels_only_empty_gets_placeholder(w):
    with app.app_context():
        import json
        w['setting'](scheduled.SINCE_KEY, SINCE)
        segs = [{'speaker': 'SPEAKER_00', 'sentence': 'hi Tom'},
                {'speaker': 'SPEAKER_01', 'sentence': 'hello'},
                {'speaker': 'SPEAKER_02', 'sentence': 'bye'},
                {'speaker': 'SPEAKER_03', 'sentence': 'Tom here'}]
        rec = _rec(w, transcription=json.dumps(segs, ensure_ascii=False))
        from src.services import speaker_identification as sid
        # the sanitizer is exercised for real on the raw LLM-shaped map
        raw = {'SPEAKER_00': None, 'SPEAKER_01': 5, 'SPEAKER_02': '', 'SPEAKER_03': 'Tom'}
        with patch.object(sid, 'identify_speakers_from_transcript',
                          return_value=sid._sanitize_identified_map(raw, ['SPEAKER_00', 'SPEAKER_01',
                                                                         'SPEAKER_02', 'SPEAKER_03'])):
            assert naming.auto_name_speakers(_fresh(Recording, rec.id)) is True
        out = json.loads(_fresh(Recording, rec.id).transcription)
        speakers = [s['speaker'] for s in out]
        assert speakers[0] == 'SPEAKER_00', speakers  # None -> keep label
        assert speakers[1] == 'SPEAKER_01', speakers  # a number -> keep label
        assert speakers[2].startswith('发言人') and not speakers[2].startswith('SPEAKER_'), speakers
        assert speakers[3] == 'Tom', speakers


# --- M14 (#14): participants merge keeps what was there ----------------------

def test_m14_participants_merge_keeps_existing_names_and_dedupes(w):
    with app.app_context():
        import json
        w['setting'](scheduled.SINCE_KEY, SINCE)
        segs = [{'speaker': 'SPEAKER_00', 'sentence': 'hi Tom'}, {'speaker': 'SPEAKER_01', 'sentence': 'hi Dana'}]
        rec = _rec(w, transcription=json.dumps(segs, ensure_ascii=False), participants='Uploader, Dana')
        with patch.object(ident, 'identify_speakers_from_transcript',
                          return_value={'SPEAKER_00': 'Tom', 'SPEAKER_01': 'Dana'}):
            naming.auto_name_speakers(_fresh(Recording, rec.id))
        assert _fresh(Recording, rec.id).participants == 'Uploader, Dana, Tom'


# --- M15 (#15): the read transaction is ended before the LLM call -----------

def test_m15_read_transaction_is_ended_before_the_identification_call(w):
    """M15 (R2): _end_transaction_before_external_call runs just before the
    identify call and ends the earlier read transaction there. Since R2 the
    owner id is read before the transaction ends (auto_speaker_naming
    M15 fix), so the identify entry itself sees no open transaction."""
    with app.app_context():
        rid = _auto_rec(w).id
        seen = {}
        real_end = proc._end_transaction_before_external_call

        def spy_end(*a, **k):
            seen['before_end'] = db.session().in_transaction()
            r = real_end(*a, **k)
            seen['after_end'] = db.session().in_transaction()
            return r

        def fake(data, user_id, candidate_names=None):
            seen['call'] = True
            seen['entry_tx'] = db.session().in_transaction()
            return {'SPEAKER_00': 'Tom'}

        with patch.object(proc, '_end_transaction_before_external_call', side_effect=spy_end), \
                patch.object(ident, 'identify_speakers_from_transcript', side_effect=fake):
            naming.auto_name_speakers(_fresh(Recording, rid))
        assert seen.get('call') is True
        assert seen.get('before_end') is True and seen.get('after_end') is False, seen
        # R2 contract (M15 fixed): owner_id is read before the transaction ends,
        # so the identify entry opens no read transaction (entry_tx is False)
        assert seen.get('entry_tx') is False, seen


# --- M19 (#21): catch-up failure text is the retryable format ---------------

def test_m19_catch_up_failure_text_is_the_summary_generation_failed_format(w):
    with app.app_context():
        w['setting'](scheduled.SINCE_KEY, SINCE)
        w['setting']('disable_auto_summarization', 'false', setting_type='boolean')
        rec = _rec(w, summary='[Summary generation failed: old]')

        def boom(*a, **k):
            raise RuntimeError('Error code: 500 - server error')

        with patch.object(llm_config, 'is_configured', return_value=True), \
                patch.object(proc, 'call_llm_completion', side_effect=boom), \
                patch.object(proc, 'generate_summary_only_task', side_effect=boom), \
                patch.object(queue, '_emit_failure_webhook'), \
                patch.object(queue, '_emit_failure_email'), \
                patch.object(queue, '_emit_completion_webhook'), \
                patch.object(queue, '_emit_completion_email'), \
                patch('src.services.webhook_dispatch.emit_summary_result'), \
                patch('src.services.webhook_dispatch.emit_webhook_event'):
            jid = reprocessing.queue_catch_up_summary(_fresh(Recording, rec.id), db.session.get(User, w['admin']))
            job = _claim(jid)
            queue._process_job(job)
        out = _fresh(Recording, rec.id)
        assert out.summary.startswith('[Summary generation failed:'), out.summary
        assert 'Error code: 500' in out.summary
        assert out.completed_at == COMPLETED_AT
        assert _fresh(ProcessingJob, jid).status == 'failed'


# --- M20 (#24): describe_error quiet drops the free-form provider code ------

def test_m20_describe_error_quiet_omits_the_provider_code():

    class Err(Exception):
        provider = 'prov'
        status_code = 500
        code = MARK_CODE

    err = Err('secret text in the message')
    normal = proc_describe(err)
    quiet = proc_describe(err, quiet=True)
    assert 'provider=prov' in normal and 'status=500' in normal and MARK_CODE in normal
    assert 'status=500' in quiet and 'length=' in quiet
    assert MARK_CODE not in quiet and 'secret text' not in quiet


def proc_describe(error, quiet=False):
    from src.utils.error_text import describe_error
    return describe_error(error, quiet=quiet)


# --- D1: summary_log_quiet.job_quiet does not fall back via getattr ----------

def test_d1_job_quiet_reads_the_job_fields_directly():
    from src.services.summary_log_quiet import job_quiet
    with pytest.raises(AttributeError):
        with job_quiet(SimpleNamespace(params='{"catch_up": true}')):
            pass
    job = SimpleNamespace(job_type='summarize', params='{"catch_up": true}')
    with job_quiet(job):
        from src.services.summary_log_quiet import is_quiet
        assert is_quiet() is True
    job2 = SimpleNamespace(job_type='transcribe', params='{}')
    with job_quiet(job2):
        assert is_quiet() is False
    job3 = SimpleNamespace(job_type='summarize', params='not json')
    with job_quiet(job3):
        assert is_quiet() is False


# --- S1: the dead guide link is gone -----------------------------------------

def test_s1_the_dead_storage_guide_link_is_gone():
    from pathlib import Path
    doc = Path(__file__).resolve().parents[1] / 'docs' / 'admin-guide' / 'system-settings.md'
    text = doc.read_text(encoding='utf-8')
    assert 'The OSS import part is also described in [File Storage](storage.md)' not in text
    assert '](storage.md)' not in text
