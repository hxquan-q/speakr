"""Overall regression: main demonstration path and cross-ticket combinations
(01-spec AC-1/AC-3/AC-4/AC-7/AC-9).

- AC-1/3 main path run_cycle: fake S3 object listed, imported, transcribe job
  runs (mocked connector/LLM), auto speaker naming names speakers, summary
  job completes the recording (delivery stays manual);
- AC-4 after T04: a manual and a catch-up summary never coexist; AC-9: the
  whole flow's DEBUG logs hold no transcript, notes, names or replies;
  data shapes: non-admin / pre-baseline / opt-out owners are left alone.

Config and baseline: tests/test_overall_regression_config.py.
SHARED-DB: every test removes its users, recordings, jobs and settings.
"""

import json
import logging
import os  # noqa: F811
import shutil
import subprocess
import tempfile
import uuid
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from src.app import app, db
from src.models import ProcessingJob, Recording, SystemSetting, User
from src.models.transcription_usage import TranscriptionUsage
from src.services import llm_config, reprocessing, scheduled_oss_autosummary as scheduled
from src.services.job_queue import job_queue
from src.services.storage.interfaces import MaterializedFile
from src.services.transcription.base import (
    ConnectorSpecifications, TranscriptionResponse, TranscriptionSegment,
)
import src.tasks.processing as proc
from tests.oss_import_support import fake_s3, make_env, oss_world  # noqa: F401
SINCE = '2026-01-01T00:00:00.000000Z'
SINCE_DT = datetime(2026, 1, 1)


# --- AC-1/3: the main demonstration path through run_cycle --------------------

_MEDIA = {}


def _media():
    """A short real mp3 (ffmpeg) so the ingestion and probe steps run for real."""
    if 'mp3' not in _MEDIA:
        if not (shutil.which('ffmpeg') and shutil.which('ffprobe')):
            pytest.skip('needs ffmpeg and ffprobe to produce a real audio file')
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, 'clip.mp3')
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i',
                            'sine=frequency=440:duration=0.3', '-c:a', 'libmp3lame',
                            '-b:a', '64k', out], check=True)
            _MEDIA['mp3'] = open(out, 'rb').read()
    return _MEDIA['mp3']


def _cleanup_users(world, user_ids, setting_keys):
    db.session.rollback()
    rec_ids = [r.id for r in Recording.query.filter(Recording.user_id.in_(user_ids)).all()]
    if rec_ids:
        ProcessingJob.query.filter(ProcessingJob.recording_id.in_(rec_ids)).delete(
            synchronize_session=False)
        Recording.query.filter(Recording.id.in_(rec_ids)).delete(synchronize_session=False)
    TranscriptionUsage.query.filter(TranscriptionUsage.user_id.in_(user_ids)).delete(
        synchronize_session=False)
    for key in setting_keys:
        row = SystemSetting.query.filter_by(key=key).first()
        if row is not None:
            db.session.delete(row)
    User.query.filter(User.id.in_(user_ids)).delete(synchronize_session=False)
    db.session.commit()


def _restore_settings(values, commit=False):
    """Put the saved setting values back (deleting keys that did not exist)."""
    for key, value in values.items():
        row = SystemSetting.query.filter_by(key=key).first()
        if value is None:
            if row is not None:
                db.session.delete(row)
                db.session.commit()
        else:
            SystemSetting.set_setting(key, value)
    if commit:
        db.session.commit()


def test_main_path_import_transcribe_name_and_summarize_in_one_cycle(oss_world, monkeypatch):
    """run_cycle imports a fake S3 object, the transcription task names the
    speakers and hands the summary to its job, and the summary job finishes
    the recording COMPLETED. Nothing is sent to the delivery platform."""
    w = oss_world
    monkeypatch.setenv('OSS_AUTO_IMPORT_SCHEDULED', 'true')
    admin = User(username=f'mp_a_{uuid.uuid4().hex[:6]}',
                 email=f'mp_a_{uuid.uuid4().hex[:6]}@local.test', password='x', is_admin=True,
                 ui_language='zh', output_language='zh', extract_events=True)
    db.session.add(admin)
    db.session.commit()
    made_users = [admin.id]
    keys = [scheduled.SINCE_KEY, 'disable_auto_summarization']
    settings_before = {k: (SystemSetting.query.filter_by(key=k).first().value
                           if SystemSetting.query.filter_by(key=k).first() else None)
                       for k in keys}
    try:
        SystemSetting.set_setting(scheduled.SINCE_KEY, SINCE)
        SystemSetting.set_setting('disable_auto_summarization', 'false', setting_type='boolean')
        key = 'recording/main-path.mp3'
        w.fake.store.put(key, _media(), age_seconds=600)
        with app.app_context():
            # The admin owned by the OSS import is the first admin by id; this
            # world's admin may have a higher id, so pin the importer to it.
            monkeypatch.setattr(oss_import_module(), '_admin_user', lambda: admin)
            monkeypatch.setattr(llm_config, 'is_configured', lambda role: True)
            monkeypatch.setattr(proc, 'ENABLE_INQUIRE_MODE', False)
            monkeypatch.setattr(proc, 'ENABLE_AUTO_EXPORT', False)
            result = scheduled.run_cycle()
            assert result['skipped'] is None and result['error'] is None
            assert result['imported'] == 1, result
            recs = Recording.query.filter_by(user_id=admin.id).all()
            assert len(recs) == 1
            rec = recs[0]
            assert rec.original_filename == 'main-path.mp3'
            t_jobs = ProcessingJob.query.filter_by(recording_id=rec.id).all()
            assert [j.job_type for j in t_jobs] == ['transcribe'], t_jobs
        rid = rec.id
        # The transcription task runs with a mocked connector and LLM: the
        # diarized segments name Tom, and the LLM names SPEAKER_00 Tom and
        # leaves SPEAKER_01 as a placeholder.
        response = TranscriptionResponse(
            text='[SPEAKER_00]: 大家好，我叫Tom，今天开会\n[SPEAKER_01]: 请大家安静',
            segments=[TranscriptionSegment('大家好，我叫Tom，今天开会', 'SPEAKER_00', 0.0, 1.0),
                      TranscriptionSegment('请大家安静', 'SPEAKER_01', 1.0, 2.0)],
            speakers=['SPEAKER_00', 'SPEAKER_01'], provider='test-connector', model='test-model')
        connector = MagicMock(PROVIDER_NAME='test-connector', model='test-model',
                              supports_diarization=True, default_diarize=True,
                              SUPPORTS_TASK_RESUME=False)
        connector.specifications = ConnectorSpecifications()
        connector.transcribe.return_value = response
        chunking = MagicMock()
        chunking.needs_chunking.return_value = False
        chunking.get_audio_duration.return_value = 2.0
        replies = {
            'speaker_identification': '{"SPEAKER_00": "Tom", "SPEAKER_01": ""}',
            'title_generation': 'A short title',
            'summarization': '## Summary\nTom introduced himself.',
            'event_extraction': '[]',
        }
        seen_ops = []

        def completion(*args, **kwargs):
            op = kwargs.get('operation_type', '')
            seen_ops.append(op)
            content = replies.get(op, '')
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(
                content=content, reasoning=None), finish_reason='stop')], usage=None)

        # The world's storage facade has no materialize(); give it one that
        # reads local:// locators from the world's upload root (the stored
        # file is a real mp3 on disk).
        from contextlib import contextmanager
        from src.services.storage.interfaces import MaterializedFile

        @contextmanager
        def _materialize(locator):
            rel = locator[len('local://'):] if locator.startswith('local://') else locator
            yield MaterializedFile(local_path=os.path.join(w.storage._local_root, rel),
                                   cleanup_required=False)

        with patch.object(w.storage, 'materialize', _materialize, create=True), \
                patch('src.services.transcription.get_connector', return_value=connector), \
                patch('src.services.asr_config.default_profile_id', return_value=None), \
                patch.object(proc, 'convert_if_needed', return_value=MagicMock(was_converted=False)), \
                patch.object(proc, 'chunking_service', chunking), \
                patch.object(proc, 'ENABLE_AUTO_EXPORT', False), \
                patch.object(proc, 'ENABLE_INQUIRE_MODE', False), \
                patch('src.services.llm.call_llm_completion', side_effect=completion), \
                patch.object(proc, 'call_llm_completion', side_effect=completion), \
                patch('src.services.webhook_dispatch.emit_recording_created', lambda recording: None), \
                patch('src.services.webhook_dispatch.emit_summary_result'), \
                patch('src.services.webhook_dispatch.emit_webhook_event'):
            with app.app_context():
                # The transcribe job is claimed and processed by the real queue.
                job = job_queue._claim_next_job(['transcribe'], 'transcription')
                assert job is not None and job.recording_id == rid
                job_queue._process_job(job)
                db.session.expire_all()
                rec = db.session.get(Recording, rid)
                assert rec.status == 'SUMMARIZING', rec.status
                segments = json.loads(rec.transcription)
                # Placeholder numbers follow first appearance (index+1): the
                # second speaker label (SPEAKER_01) is 发言人 2.
                assert [s['speaker'] for s in segments] == ['Tom', '发言人 2'], segments
                assert rec.participants == 'Tom'
                assert rec.auto_speaker_named_at is not None
                summary_jobs = ProcessingJob.query.filter_by(recording_id=rid, job_type='summarize').all()
                assert len(summary_jobs) == 1
                assert json.loads(summary_jobs[0].params) == {'after_transcription': True}
                # The summary job then finishes the recording.
                s_job = job_queue._claim_next_job(['summarize'], 'summary')
                assert s_job is not None and s_job.id == summary_jobs[0].id
                job_queue._process_job(s_job)
                db.session.expire_all()
                rec = db.session.get(Recording, rid)
                assert rec.status == 'COMPLETED', rec.status
                assert rec.summary and 'Tom introduced himself' in rec.summary, rec.summary
                assert rec.error_message is None
                # The delivery documents are not written by the scheduled path.
                delivery_jobs = [j for j in ProcessingJob.query.filter_by(recording_id=rid).all()
                                 if j.job_type not in ('transcribe', 'summarize', 'index_chunks')]
                assert delivery_jobs == []
    finally:
        with app.app_context():
            _cleanup_users(w, made_users, keys)
            _restore_settings(settings_before)


def oss_import_module():
    from src.services import oss_import
    return oss_import


# --- AC-4 after T04: the summary slot and the whole-flow DEBUG log -------------

def _overall_world():
    """One admin with the feature on and the baseline set; returns records to clean."""
    suffix = uuid.uuid4().hex[:6]
    admin = User(username=f'ov_a_{suffix}', email=f'ov_a_{suffix}@local.test', password='x',
                 is_admin=True, ui_language='zh', output_language='zh', extract_events=True)
    plain = User(username=f'ov_u_{suffix}', email=f'ov_u_{suffix}@local.test', password='x',
                 is_admin=False, ui_language='zh', output_language='zh')
    db.session.add_all([admin, plain])
    db.session.commit()
    return admin, plain, [admin.id, plain.id]


def _cleanup_overall(rec_ids, user_ids, setting_keys):
    db.session.rollback()
    if rec_ids:
        ProcessingJob.query.filter(ProcessingJob.recording_id.in_(rec_ids)).delete(
            synchronize_session=False)
        Recording.query.filter(Recording.id.in_(rec_ids)).delete(synchronize_session=False)
    TranscriptionUsage.query.filter(TranscriptionUsage.user_id.in_(user_ids)).delete(
        synchronize_session=False)
    for key in setting_keys:
        row = SystemSetting.query.filter_by(key=key).first()
        if row is not None:
            db.session.delete(row)
    User.query.filter(User.id.in_(user_ids)).delete(synchronize_session=False)
    db.session.commit()


def _overall_rec(owner_id, *, summary='[Summary generation failed: old]',
                 created_at=None, **extra):
    extra.setdefault('title', 'Overall')
    rec = Recording(user_id=owner_id, status='COMPLETED', original_filename='o.mp3',
                    audio_path='local://o.mp3', transcription='word ' * 30,
                    summary=summary, completed_at=SINCE_DT,
                    created_at=created_at or SINCE_DT + timedelta(days=1), **extra)
    db.session.add(rec)
    db.session.commit()
    return rec


def _manual_reprocess_error_code(owner_id, rid):
    """The ReprocessError code of a manual summary reprocess, or None."""
    from src.services.reprocessing import ReprocessError
    try:
        reprocessing.queue_summary_reprocess(
            db.session.get(Recording, rid), db.session.get(User, owner_id),
            custom_prompt='Mine')
    except ReprocessError as exc:
        return exc.code
    return None


def test_t04_slot_keeps_one_active_summary_job_across_manual_and_catch_up(monkeypatch):
    """After T04, a manual summary and a catch-up summary of one recording never
    coexist; the catch-up after a manual job leaves the count at zero; the
    catch-up first blocks the manual reprocess and clears nothing."""
    monkeypatch.setenv('OSS_AUTO_IMPORT_SCHEDULED', 'true')
    rec_ids, keys = [], [scheduled.SINCE_KEY, 'disable_auto_summarization']
    with app.app_context():
        saved = {k: (SystemSetting.query.filter_by(key=k).first().value
                     if SystemSetting.query.filter_by(key=k).first() else None) for k in keys}
        admin, plain, users = _overall_world()
        try:
            SystemSetting.set_setting(scheduled.SINCE_KEY, SINCE)
            SystemSetting.set_setting('disable_auto_summarization', 'false', setting_type='boolean')
            monkeypatch.setattr(llm_config, 'is_configured', lambda role: True)
            # manual first -> catch-up is skipped and the count stays 0
            rec = _overall_rec(admin.id, summary='[Summary generation failed: old]')
            rec_ids.append(rec.id)
            jid = reprocessing.queue_summary_reprocess(
                db.session.get(Recording, rec.id), db.session.get(User, admin.id),
                custom_prompt='Mine')
            assert scheduled._run_catch_up_summary_cycle(
                scheduled.load_config(), SINCE_DT) == 0
            db.session.expire_all()
            assert db.session.get(Recording, rec.id).auto_summary_attempts in (0, None)
            assert len(ProcessingJob.query.filter_by(recording_id=rec.id).all()) == 1
            assert db.session.get(ProcessingJob, jid).job_type == 'reprocess_summary'
            # auto first -> the manual reprocess is refused and clears nothing
            # (the summary failure prefix makes rec2 a catch-up candidate)
            rec2 = _overall_rec(admin.id, summary='[Summary generation failed: Original summary]')
            rec_ids.append(rec2.id)
            assert scheduled._run_catch_up_summary_cycle(
                scheduled.load_config(), SINCE_DT) == 1
            code = _manual_reprocess_error_code(admin.id, rec2.id)
            assert code == 'recording_already_processing'
            db.session.expire_all()
            assert db.session.get(Recording, rec2.id).summary == '[Summary generation failed: Original summary]'
            assert len(ProcessingJob.query.filter_by(recording_id=rec2.id).all()) == 1
        finally:
            _cleanup_overall(rec_ids, users, keys)
            _restore_settings(saved, commit=True)


def test_whole_scheduled_flow_debug_logs_hold_no_content(oss_world, monkeypatch, caplog):
    """AC-9 across the whole flow: import -> transcribe + auto naming ->
    after_transcription summary -> catch-up failure. Synthetic SECRET markers in
    the transcript, notes and profile names never reach a DEBUG log line; the
    manual summary keeps them."""
    from src.services import oss_import as oss_mod
    w = oss_world
    monkeypatch.setenv('OSS_AUTO_IMPORT_SCHEDULED', 'true')
    admin = User(username=f'ovd_a_{uuid.uuid4().hex[:6]}',
                 email=f'ovd_a_{uuid.uuid4().hex[:6]}@local.test', password='x', is_admin=True,
                 ui_language='zh', output_language='zh', name='SECRET-NAME-MARKER-Zed',
                 job_title='SECRET-CO-MARKER', summary_include_notes=True)
    db.session.add(admin)
    db.session.commit()
    users = [admin.id]
    keys = [scheduled.SINCE_KEY, 'disable_auto_summarization']
    saved = {k: (SystemSetting.query.filter_by(key=k).first().value
                 if SystemSetting.query.filter_by(key=k).first() else None) for k in keys}
    rec_ids = []
    try:
        SystemSetting.set_setting(scheduled.SINCE_KEY, SINCE)
        SystemSetting.set_setting('disable_auto_summarization', 'false', setting_type='boolean')
        key = 'recording/quiet-flow.mp3'
        w.fake.store.put(key, _media(), age_seconds=600)
        transcript = 'SECRET-TRANSCRIPT-MARKER 大家好，我叫Tom，今天开会'
        with app.app_context():
            monkeypatch.setattr(oss_mod, '_admin_user', lambda: admin)
            monkeypatch.setattr(llm_config, 'is_configured', lambda role: True)
            result = scheduled.run_cycle()
            assert result['imported'] == 1
            rec = Recording.query.filter_by(user_id=admin.id).one()
            rec_ids.append(rec.id)
            rid = rec.id
        response = TranscriptionResponse(
            text=transcript,
            segments=[TranscriptionSegment(transcript, 'SPEAKER_00', 0.0, 1.0)],
            speakers=['SPEAKER_00'], provider='test-connector', model='test-model')
        connector = MagicMock(PROVIDER_NAME='test-connector', model='test-model',
                              supports_diarization=True, default_diarize=True,
                              SUPPORTS_TASK_RESUME=False)
        connector.specifications = ConnectorSpecifications()
        connector.transcribe.return_value = response
        chunking = MagicMock()
        chunking.needs_chunking.return_value = False
        chunking.get_audio_duration.return_value = 2.0
        reply_map = {
            'speaker_identification': '{"SPEAKER_00": "Tom"}',
            'title_generation': 'SECRET-TITLE-MARKER',
            'summarization': '## Summary\nSECRET-REPLY-MARKER',
        }
        raise_summary = {'on': False}

        def completion(*args, **kwargs):
            op = kwargs.get('operation_type', '')
            if op == 'summarization' and raise_summary['on']:
                raise RuntimeError(f'provider echo {transcript}')
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(
                content=reply_map.get(op, '[]'), reasoning=None), finish_reason='stop')], usage=None)

        from contextlib import contextmanager
        from src.services.storage.interfaces import MaterializedFile

        @contextmanager
        def _materialize(locator):
            rel = locator[len('local://'):] if locator.startswith('local://') else locator
            yield MaterializedFile(local_path=os.path.join(w.storage._local_root, rel),
                                   cleanup_required=False)

        caplog.set_level(logging.DEBUG)
        caplog.set_level(logging.DEBUG, logger=app.logger.name)
        with patch.object(w.storage, 'materialize', _materialize, create=True), \
                patch('src.services.transcription.get_connector', return_value=connector), \
                patch('src.services.asr_config.default_profile_id', return_value=None), \
                patch.object(proc, 'convert_if_needed', return_value=MagicMock(was_converted=False)), \
                patch.object(proc, 'chunking_service', chunking), \
                patch.object(proc, 'ENABLE_AUTO_EXPORT', False), \
                patch.object(proc, 'ENABLE_INQUIRE_MODE', False), \
                patch('src.services.llm.call_llm_completion', side_effect=completion), \
                patch.object(proc, 'call_llm_completion', side_effect=completion), \
                patch('src.services.webhook_dispatch.emit_recording_created', lambda recording: None), \
                patch('src.services.webhook_dispatch.emit_summary_result'), \
                patch('src.services.webhook_dispatch.emit_webhook_event'):
            with app.app_context():
                job = job_queue._claim_next_job(['transcribe'], 'transcription')
                job_queue._process_job(job)
                s_job = job_queue._claim_next_job(['summarize'], 'summary')
                job_queue._process_job(s_job)
                # A catch-up of a failed summary (failed LLM path).
                raise_summary['on'] = True
                db.session.expire_all()
                rec = db.session.get(Recording, rid)
                rec.notes = 'SECRET-NOTE-MARKER-123'
                rec.summary = '[Summary generation failed: old]'
                rec.status = 'COMPLETED'
                rec.auto_summary_attempts = 0
                db.session.commit()
                assert scheduled._run_catch_up_summary_cycle(
                    scheduled.load_config(), SINCE_DT) == 1
                c_job = job_queue._claim_next_job(['summarize'], 'summary')
                job_queue._process_job(c_job)
                db.session.expire_all()
                rec = db.session.get(Recording, rid)
                assert rec.status == 'COMPLETED'
        text = '\n'.join(r.getMessage() for r in caplog.records if r.name.startswith('src.') or r.name == app.logger.name)
        for forbidden in ('SECRET-TRANSCRIPT-MARKER', 'SECRET-NAME-MARKER-Zed',
                          'SECRET-CO-MARKER', 'SECRET-NOTE-MARKER-123',
                          'SECRET-REPLY-MARKER'):
            assert forbidden not in text, forbidden
        # The manual summary keeps its full DEBUG prompt.
        raise_summary['on'] = False
        caplog.clear()
        with patch.object(llm_config, 'is_configured', return_value=True), \
                patch.object(proc, 'ENABLE_AUTO_EXPORT', False), \
                patch.object(proc, 'ENABLE_INQUIRE_MODE', False), \
                patch.object(proc, 'call_llm_completion', side_effect=completion):
            with app.app_context():
                rec = db.session.get(Recording, rid)
                rec.status = 'COMPLETED'
                rec.summary = None
                db.session.commit()
                proc.generate_summary_only_task(app.app_context(), rid)
        manual = '\n'.join(r.getMessage() for r in caplog.records)
        assert 'SECRET-NOTE-MARKER-123' in manual
    finally:
        with app.app_context():
            _cleanup_overall(rec_ids, users, keys)
            _restore_settings(saved, commit=True)


# --- AC-1/AC-4 data shapes: other users, skipped objects, soft-deleted rows ---

def test_other_user_and_shopkeeper_data_are_left_alone(monkeypatch):
    """Non-admin recordings stay out of catch-up; a recording created before the
    baseline is untouched; a recording of another admin with auto_summarization
    off is skipped."""
    monkeypatch.setenv('OSS_AUTO_IMPORT_SCHEDULED', 'true')
    rec_ids, keys = [], [scheduled.SINCE_KEY, 'disable_auto_summarization']
    with app.app_context():
        saved = {k: (SystemSetting.query.filter_by(key=k).first().value
                     if SystemSetting.query.filter_by(key=k).first() else None) for k in keys}
        admin, plain, users = _overall_world()
        try:
            SystemSetting.set_setting(scheduled.SINCE_KEY, SINCE)
            SystemSetting.set_setting('disable_auto_summarization', 'false', setting_type='boolean')
            monkeypatch.setattr(llm_config, 'is_configured', lambda role: True)
            other_admin = User(username=f'ov_b_{uuid.uuid4().hex[:6]}',
                               email=f'ov_b_{uuid.uuid4().hex[:6]}@local.test', password='x',
                               is_admin=True, ui_language='zh', output_language='zh')
            db.session.add(other_admin)
            db.session.commit()
            users.append(other_admin.id)
            own = _overall_rec(admin.id)
            other = _overall_rec(other_admin.id)
            # A recording owned by a second admin who switched auto summarization off.
            optout_admin = User(username=f'ov_c_{uuid.uuid4().hex[:6]}',
                                email=f'ov_c_{uuid.uuid4().hex[:6]}@local.test', password='x',
                                is_admin=True, ui_language='zh', output_language='zh',
                                auto_summarization=False)
            db.session.add(optout_admin)
            db.session.commit()
            users.append(optout_admin.id)
            optout = _overall_rec(optout_admin.id)
            normal = _overall_rec(plain.id)
            before = _overall_rec(admin.id, created_at=SINCE_DT - timedelta(seconds=1))
            rec_ids.extend([own.id, other.id, optout.id, normal.id, before.id])
            queued = scheduled._run_catch_up_summary_cycle(scheduled.load_config(), SINCE_DT)
            assert queued == 2  # own and other (both admin owners with auto summary on)
            for rec in (normal, before, optout):
                assert ProcessingJob.query.filter_by(recording_id=rec.id).count() == 0
            assert ProcessingJob.query.filter_by(recording_id=own.id).count() == 1
            assert ProcessingJob.query.filter_by(recording_id=other.id).count() == 1
        finally:
            _cleanup_overall(rec_ids, users, keys)
            _restore_settings(saved, commit=True)
