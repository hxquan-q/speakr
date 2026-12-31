"""CP3 R1 final verification (cp3_verify), LOGS part: L1 (auto speaker naming
quiet logs vs manual keep), M7 (json_parser ERROR under quiet) and L7
(scheduled OSS import DEBUG quiet, across the download transfer thread; plain
boto3 restored after the scope; manual import keeps its DEBUG).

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

# --- L1 (#6/#25): auto naming path holds content out of the DEBUG log ---------


def test_l1_auto_naming_provider_error_logs_hold_no_transcript_name_or_code(w, caplog):
    """L1: provider exception in the auto naming path: log_failure metadata has
    no transcript, no name and no provider code; DEBUG has no full text."""
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.DEBUG, logger=app.logger.name)
    caplog.set_level(logging.DEBUG, logger=naming.logger.name)
    rid = _auto_rec(w).id

    def boom(*a, **k):
        raise _CodeError(f'provider error quoting {MARK_TRANS} {MARK_NAME}')

    with app.app_context(), patch('src.services.llm.call_llm_completion', side_effect=boom):
        assert naming.auto_name_speakers(_fresh(Recording, rid)) is False
    text = _all_text(caplog)
    for marker in (MARK_TRANS, MARK_NAME, MARK_CODE):
        assert marker not in text, marker
    assert 'full error text' not in text
    # the warning line (auto-speaker-naming) is present as the class only; the
    # provider error itself was also logged as a failure by the llm layer
    msgs = [r.getMessage() for r in caplog.records]
    assert any('Auto-Speaker-Naming' in m or 'API call failed' in m for m in msgs), msgs[:5]
    # the marker is written so the model is not asked again
    assert _fresh(Recording, rid).auto_speaker_named_at is not None


def test_l1_auto_naming_schema_fallback_failure_is_quiet(w, caplog, monkeypatch):
    """L1: schema mode fails with a provider error quoting the transcript and
    falls back; the fallback call returns an answer that names Tom."""
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.DEBUG, logger=app.logger.name)
    monkeypatch.setenv('AUTO_IDENTIFY_RESPONSE_SCHEMA', 'true')
    rid = _auto_rec(w).id
    calls = []

    def llm(*a, **k):
        calls.append(k)
        if len(calls) == 1:
            raise _CodeError(f'schema failed quoting {MARK_TRANS}')
        return _reply('{"SPEAKER_00": "Tom", "SPEAKER_01": ""}')

    with app.app_context(), patch('src.services.llm.call_llm_completion', side_effect=llm):
        assert naming.auto_name_speakers(_fresh(Recording, rid)) is True
    text = _all_text(caplog)
    assert len(calls) == 2
    for marker in (MARK_TRANS, MARK_NAME, MARK_CODE, '"SPEAKER_00": "Tom"'):
        assert marker not in text, marker
    assert 'full error text' not in text


def test_l1_auto_naming_empty_answer_refusal_is_dropped_but_manual_keeps_it(w, caplog):
    """L1: empty reply diagnostics (refusal / tool calls) are dropped while
    auto naming runs; the same call for the manual identify path keeps them."""
    caplog.set_level(logging.DEBUG)
    rid = _auto_rec(w).id
    refusal = 'SECRET-VERIFY-REFUSAL-MARKER cannot comply'
    message = SimpleNamespace(content=None, refusal=refusal, tool_calls=None)
    response = SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason='stop')], usage=None)
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **k: response)))
    settings = {'model_name': 'm', 'base_url': 'http://llm.test/v1', 'gpt5_force': False,
                'gpt5_reasoning_effort': None, 'gpt5_verbosity': None, 'extra_body': {},
                'extra_body_error': None, 'extra_body_variable': None}
    import src.services.llm as llm
    with app.app_context(), patch.object(llm, '_cfg', lambda role: client if role == 'client' else None), \
            patch.object(llm, '_text_model_settings', return_value=settings):
        naming.auto_name_speakers(_fresh(Recording, rid))
    auto_text = _all_text(caplog)
    assert refusal not in auto_text and MARK_TRANS not in auto_text
    caplog.clear()
    segs = [{'speaker': 'SPEAKER_00', 'sentence': f'{MARK_TRANS} hello'}]
    with app.app_context(), patch.object(llm, '_cfg', lambda role: client if role == 'client' else None), \
            patch.object(llm, '_text_model_settings', return_value=settings), \
            patch.object(SystemSetting, 'get_setting',
                         side_effect=lambda key, default=None: 30000 if key == 'transcript_length_limit' else default):
        ident.identify_speakers_from_transcript(segs, user_id=w['admin'])
    manual_text = _all_text(caplog)
    assert refusal in manual_text and MARK_TRANS in manual_text


# --- M7 (#7): json_parser ERROR under quiet --------------------------------

def test_m7_json_parser_error_holds_length_only_in_quiet_and_keeps_text_manually(caplog):
    caplog.set_level(logging.ERROR, logger=json_parser.logger.name)
    from src.services.summary_log_quiet import quiet_summary_logs
    bad = 'SECRET-VERIFY-BAD-JSON {{' + 'x' * 40
    with quiet_summary_logs():
        json_parser.safe_json_loads(bad, {})
    quiet_text = '\n'.join(r.getMessage() for r in caplog.records if r.name == json_parser.logger.name)
    assert 'SECRET-VERIFY-BAD-JSON' not in quiet_text
    assert f'({len(bad)} chars)' in quiet_text
    caplog.clear()
    json_parser.safe_json_loads(bad, {})
    manual_text = '\n'.join(r.getMessage() for r in caplog.records if r.name == json_parser.logger.name)
    assert 'SECRET-VERIFY-BAD-JSON' in manual_text


# --- L7 (#22): scheduled OSS import DEBUG logs quiet, across the transfer thread ---

L7_SECRETS = ('SECRET-VERIFY-KEY', 'verify-secret-bucket', 'Authorization', 'AWS4-HMAC',
              'Signature', 'fake-verify-access', 'fake-verify-secret')


def _l7_leaks(records, endpoint):
    bad = []
    for r in records:
        if r.levelno != logging.DEBUG:
            continue
        try:
            text = r.getMessage()
            if r.args:
                text = text % r.args
        except Exception:
            text = str(r.msg)
        if r.args:
            text += ' ' + ' '.join(str(a) for a in r.args)
        if any(s in text for s in L7_SECRETS) or endpoint in text:
            bad.append((r.name, text[:160]))
    return bad


def _l7_media(w):
    import subprocess
    out = w.tmp_path / 'verify-clip.mp3'
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i',
                    'sine=frequency=440:duration=0.3', '-c:a', 'libmp3lame', '-b:a', '64k', str(out)], check=True)
    return out.read_bytes()


def _l7_world(oss_world, monkeypatch):
    """Pin the importer to the world's admin and seed a synthetic bucket key."""
    import src.services.storage as storage_mod
    import src.api.recordings as api_rec
    w = oss_world
    monkeypatch.setattr(storage_mod, 'get_storage_service', lambda: w.storage)
    monkeypatch.setattr(api_rec, 'get_storage_service', lambda: w.storage)
    return w


def test_l7_scheduled_import_debug_is_quiet_including_the_transfer_thread_and_restores(oss_world, monkeypatch):
    """L7 (AC-9/C1): from a brand-new thread with no botocore context, the real
    scheduled run_cycle lists, HEADs and downloads a real object over real
    boto3 clients: DEBUG records carry no key, bucket, prefix, endpoint,
    Authorization/Signature/credential. Then, on the same thread after the
    scope exited, a plain boto3 list/head logs its DEBUG detail again (not
    silent), and the manual import keeps its DEBUG."""
    root = logging.getLogger()
    old_level = root.level
    records = []

    class Capture(logging.Handler):
        def emit(self, record):
            records.append(record)

    cap = Capture()
    root.addHandler(cap)
    root.setLevel(logging.DEBUG)
    try:
        w = _l7_world(oss_world, monkeypatch)
        monkeypatch.setenv('OSS_AUTO_IMPORT_SCHEDULED', 'true')
        monkeypatch.setenv('OSS_AUTO_IMPORT_PREFIX', 'recording/')
        key = 'recording/SECRET-VERIFY-KEY.mp3'
        w.fake.store.put(key, _l7_media(w), age_seconds=600)
        bucket = w.bucket
        assert bucket != 'verify-secret-bucket'
        with app.app_context():
            SystemSetting.set_setting(scheduled.SINCE_KEY, SINCE)
            admin = db.session.get(User, w.admin_id)
            admin.ui_language = 'zh'
            db.session.commit()
            monkeypatch.setattr(oss_import, '_admin_user', lambda: db.session.get(User, w.admin_id))
            monkeypatch.setattr(llm_config, 'is_configured', lambda role: False)
            endpoint = w.fake.endpoint
            secrets = L7_SECRETS + (bucket,)
            out = {}

            def sched_thread():
                from botocore.context import get_context
                out['had_ctx'] = get_context() is not None
                with app.app_context():
                    out['result'] = scheduled.run_cycle()
                out['ctx_after'] = get_context() is not None

            t = threading.Thread(target=sched_thread, name='cv-l7-sched')
            t.start()
            t.join(120)
            out['leaks'] = _l7_leaks(records, endpoint)
            # add the bucket name to the check
            out['bucket_leaks'] = [r.getMessage()[:120] for r in records
                                   if r.levelno == logging.DEBUG and bucket in r.getMessage()]
            assert out.get('had_ctx') is False, out
            assert out.get('result', {}).get('imported') == 1, out
            assert out['leaks'] == [], out['leaks'][:3]
            assert out['bucket_leaks'] == [], out['bucket_leaks'][:3]
            assert 'recording/' not in '\n'.join(
                (r.getMessage() if r.levelno == logging.DEBUG else '') for r in records
                if r.name.startswith(('botocore', 'boto3', 's3transfer', 'urllib3', 'httpx')))

            # same thread, scope over: plain boto3 list/head DEBUG back (not silent)
            records.clear()
            plain = {}

            def plain_thread():
                from botocore.context import get_context
                plain['has_ctx'] = get_context() is not None
                c = oss_import._s3_backend()._get_client()
                c.list_objects_v2(Bucket=bucket, Prefix='recording/')
                c.head_object(Bucket=bucket, Key=key)

            t2 = threading.Thread(target=plain_thread, name='cv-l7-plain')
            t2.start()
            t2.join(60)
            plain_leaks = _l7_leaks(records, endpoint)
            assert plain.get('has_ctx') is False
            assert len(plain_leaks) > 0, 'plain boto3 DEBUG must be restored after the scope'
            assert any(s in '\n'.join(x[1] for x in plain_leaks) for s in (key, bucket, 'Authorization'))
            # threads started inside: scope exit restores the contextvar/thread-local on the owner thread
            assert s3_log_quiet.is_quiet() is False

            # manual import keeps its DEBUG detail
            records.clear()
            w.fake.store.put('recording/SECRET-VERIFY-KEY2.mp3', _l7_media(w), age_seconds=600)
            res, err = oss_import.import_keys(['recording/SECRET-VERIFY-KEY2.mp3'])
            assert err is None, err
            manual_leaks = _l7_leaks(records, endpoint)
            assert len(manual_leaks) > 0, 'manual import must keep its DEBUG detail'
            assert any('botocore' in name or 's3transfer' in name for name, _ in manual_leaks)
    finally:
        root.removeHandler(cap)
        root.setLevel(old_level)


# --- L7b (R2): staging paths (ffprobe/ffmpeg_utils/app DEBUG) are withheld too ------

_STAGING_LEAK_RE = re.compile(r'[A-Za-z]:[\\/]')


def _l7b_staging_leaks(records):
    bad = []
    for r in records:
        if r.levelno != logging.DEBUG:
            continue
        try:
            text = r.getMessage()
            if r.args:
                text = text % r.args
        except Exception:
            text = str(r.msg)
        if 'speakr_oss_import_' in text or _STAGING_LEAK_RE.search(text) or 'OBJKEY-R2B' in text:
            bad.append((r.name, text[:160]))
    return bad


def _l7b_withheld(records):
    return [r for r in records if r.levelno == logging.DEBUG
            and 'withheld while the scheduled import runs' in r.getMessage()]


def test_l7b_scheduled_import_debug_withholds_staging_paths_and_manual_keeps_them(oss_world, monkeypatch):
    """R2-L7b (C1): from a new thread with no botocore context the real scheduled
    run_cycle imports an object; every DEBUG record (including ffprobe, app and
    audio_conversion staging-path lines) is withheld: no speakr_oss_import_ dir,
    no drive-letter path, no object key. A manual import_keys of another object
    afterwards keeps its staging-path DEBUG (not quiet)."""
    root = logging.getLogger()
    old_level = root.level
    records = []

    class Capture(logging.Handler):
        def emit(self, record):
            records.append(record)

    cap = Capture()
    root.addHandler(cap)
    root.setLevel(logging.DEBUG)
    try:
        w = _l7_world(oss_world, monkeypatch)
        monkeypatch.setenv('OSS_AUTO_IMPORT_SCHEDULED', 'true')
        monkeypatch.setenv('OSS_AUTO_IMPORT_PREFIX', 'recording/')
        key = 'recording/OBJKEY-R2B.mp3'
        w.fake.store.put(key, _l7_media(w), age_seconds=600)
        with app.app_context():
            SystemSetting.set_setting(scheduled.SINCE_KEY, SINCE)
            admin = db.session.get(User, w.admin_id)
            admin.ui_language = 'zh'
            db.session.commit()
            monkeypatch.setattr(oss_import, '_admin_user', lambda: db.session.get(User, w.admin_id))
            monkeypatch.setattr(llm_config, 'is_configured', lambda role: False)
            out = {}

            def sched_thread():
                from botocore.context import get_context
                out['had_ctx'] = get_context() is not None
                with app.app_context():
                    out['result'] = scheduled.run_cycle()
                out['quiet_after'] = s3_log_quiet.is_quiet()

            t = threading.Thread(target=sched_thread, name='cv-l7b-sched')
            t.start()
            t.join(120)
            dbg = [r for r in records if r.levelno == logging.DEBUG]
            out['leaks'] = _l7b_staging_leaks(dbg)
            out['withheld'] = _l7b_withheld(dbg)
            out['withheld_names'] = sorted({r.name for r in out['withheld']})
            assert out.get('had_ctx') is False, out
            assert out.get('result', {}).get('imported') == 1, out
            assert out['leaks'] == [], out['leaks'][:3]
            assert len(out['withheld']) > 0, [r.name for r in dbg][:20]
            assert any(n.startswith(('src.app', 'src.utils.ffprobe', 'src.utils.ffmpeg_utils',
                                     'src.utils.audio_conversion'))
                       for n in out['withheld_names']), out['withheld_names']
            assert out.get('quiet_after') is False

            # manual import keeps its staging-path DEBUG detail
            records.clear()
            w.fake.store.put('recording/MANUAL-R2B.mp3', _l7_media(w), age_seconds=600)
            res, err = oss_import.import_keys(['recording/MANUAL-R2B.mp3'])
            assert err is None, err
            manual = [r for r in records if r.levelno == logging.DEBUG
                      and ('speakr_oss_import_' in r.getMessage() or _STAGING_LEAK_RE.search(r.getMessage()))]
            assert len(manual) > 0, 'manual import must keep its staging-path DEBUG'
    finally:
        root.removeHandler(cap)
        root.setLevel(old_level)
