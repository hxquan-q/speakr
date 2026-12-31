"""T04 acceptance: quiet DEBUG logs for the scheduled summaries (D,
SPR-20261230-04 / -09 / -10). Shared fixture/helpers: tests/t04_fixes_support.py.

- catch_up and after_transcription direct calls log lengths only (no
  transcript, notes, profile names, title, participants or raw reply);
- the manual summary keeps its full DEBUG prompt and reply;
- provider errors (the full error text and traceback of log_failure) and the
  empty-reply refusal diagnostics are held back in the scheduled flow only;
- the queue's outer failure log is covered too.
"""

import logging
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from src.app import app, db
from src.models import ProcessingJob, Recording, User
from src.services import llm_config, reprocessing
from src.services.job_queue import job_queue
import src.services.llm as llm
import src.tasks.processing as proc
from tests.t04_fixes_support import (  # noqa: F401 (fixture re-export)
    COMPLETED_AT, SUMMARY, TRANSCRIPT, _claim, _fresh, _jobs, _rec, world,
)


# --- D: DEBUG log content -----------------------------------------------------

TRANS_MARK = 'SECRET-TRANSCRIPT-MARKER the launch moved to next quarter for sure'
NOTE_MARK = 'SECRET-NOTE-MARKER-123'
NAME_MARK = 'SECRET-NAME-MARKER-Zed'
TITLE_MARK = 'SECRET-TITLE-MARKER'
CO_MARK = 'SECRET-CO-MARKER'
PART_MARK = 'SECRET-PART-MARKER'
FORBIDDEN = (TRANS_MARK, NOTE_MARK, NAME_MARK, TITLE_MARK, CO_MARK, PART_MARK)


@pytest.fixture
def quiet_world(world):
    """A recording carrying every marker in its transcript, notes, profile and
    participant list; a reply and a provider error that quote them."""
    with app.app_context():
        admin = db.session.get(User, world['admin'])
        admin.name = NAME_MARK
        admin.job_title = TITLE_MARK
        admin.company = CO_MARK
        admin.summary_include_notes = True
        db.session.commit()
        rec = _rec(world, status='COMPLETED', transcription=TRANS_MARK, summary=None,
                   title=TITLE_MARK, notes=NOTE_MARK, participants=PART_MARK)
        w = dict(world)
        w['rec'] = rec.id
        yield w


def _reply(text):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=text, reasoning=None), finish_reason='stop')],
        usage=None)


def _run_summary(rec_id, *, raise_error=None, reply_text='## Summary\nDone.', **kwargs):
    with app.app_context(), \
            patch.object(llm_config, 'is_configured', return_value=True), \
            patch.object(proc, 'call_llm_completion', side_effect=raise_error,
                         return_value=_reply(reply_text)), \
            patch.object(proc, 'ENABLE_INQUIRE_MODE', False), \
            patch.object(proc, 'ENABLE_AUTO_EXPORT', False), \
            patch('src.services.webhook_dispatch.emit_summary_result'), \
            patch('src.services.webhook_dispatch.emit_webhook_event'):
        try:
            proc.generate_summary_only_task(app.app_context(), rec_id, **kwargs)
        except Exception:
            pass


def _captured(caplog):
    return '\n'.join(r.getMessage() for r in caplog.records) + '\n' + '\n'.join(
        str(r.exc_info[1]) for r in caplog.records if r.exc_info and len(r.exc_info) > 1 and r.exc_info[1] is not None)


@pytest.mark.parametrize('kwargs', [{'catch_up': True}, {'after_transcription': True}])
def test_d1_d2_scheduled_summary_debug_holds_no_content(quiet_world, caplog, kwargs):
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.DEBUG, logger=app.logger.name)
    _run_summary(quiet_world['rec'], **kwargs)
    text = _captured(caplog)
    for marker in FORBIDDEN:
        assert marker not in text, (marker, kwargs)
    assert "Raw LLM response for recording" in text and "'## Summary" not in text


def test_d3_manual_summary_debug_keeps_the_full_prompt_and_reply(quiet_world, caplog):
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.DEBUG, logger=app.logger.name)
    _run_summary(quiet_world['rec'], reply_text='## Manual reply marker\nDone.')
    text = _captured(caplog)
    for marker in (TRANS_MARK, NOTE_MARK, NAME_MARK):
        assert marker in text, marker
    assert '## Manual reply marker' in text


def test_d4_provider_error_text_and_traceback_are_quiet_in_the_scheduled_flow(quiet_world, caplog):
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.DEBUG, logger=app.logger.name)
    err = RuntimeError(f'provider error quoting {TRANS_MARK} and {NOTE_MARK}')

    def boom(*a, **k):
        raise err

    _run_summary(quiet_world['rec'], raise_error=boom, catch_up=True)
    text = _captured(caplog)
    for marker in FORBIDDEN:
        assert marker not in text, marker
    assert 'full error text' not in text


def test_d4b_provider_error_text_and_traceback_stay_at_debug_for_a_manual_summary(quiet_world, caplog):
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.DEBUG, logger=app.logger.name)
    err = RuntimeError(f'provider error quoting {TRANS_MARK}')

    def boom(*a, **k):
        raise err

    _run_summary(quiet_world['rec'], raise_error=boom)
    text = _captured(caplog)
    assert TRANS_MARK in text and 'full error text' in text


def _refusal_response():
    message = SimpleNamespace(content=None, refusal=f'SECRET-REFUSAL-MARKER cannot comply: {TRANS_MARK}',
                              tool_calls=None)
    return SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason='stop')], usage=None)


class _FakeClient:
    def __init__(self, response):
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=lambda **kw: response))


def test_d4c_empty_reply_refusal_is_dropped_for_the_scheduled_flow_only(quiet_world, caplog):
    caplog.set_level(logging.DEBUG)
    llm_logger = logging.getLogger('src.services.llm')
    llm_logger.setLevel(logging.DEBUG)
    settings = {'model_name': 'm', 'base_url': 'http://llm.test/v1', 'gpt5_force': False,
                'gpt5_reasoning_effort': None, 'gpt5_verbosity': None, 'extra_body': {},
                'extra_body_error': None, 'extra_body_variable': None}
    from src.services.summary_log_quiet import quiet_summary_logs
    with quiet_summary_logs():
        llm._run_completion(_FakeClient(_refusal_response()), settings, [{'role': 'user', 'content': 'hi'}],
                            temperature=0.5, response_format=None, stream=False, max_tokens=10,
                            user_id=None, operation_type=None, log_label='LLM', gpt5_label='model',
                            log_empty_details=True)
    quiet_text = '\n'.join(r.getMessage() for r in caplog.records)
    assert 'SECRET-REFUSAL-MARKER' not in quiet_text and TRANS_MARK not in quiet_text
    assert 'Refusal present' in quiet_text  # the count line stays
    caplog.clear()
    llm._run_completion(_FakeClient(_refusal_response()), settings, [{'role': 'user', 'content': 'hi'}],
                        temperature=0.5, response_format=None, stream=False, max_tokens=10,
                        user_id=None, operation_type=None, log_label='LLM', gpt5_label='model',
                        log_empty_details=True)
    manual_text = '\n'.join(r.getMessage() for r in caplog.records)
    assert 'SECRET-REFUSAL-MARKER' in manual_text


def test_d5_queue_outer_failure_log_does_not_leak_the_provider_error(quiet_world, caplog):
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.DEBUG, logger=app.logger.name)
    caplog.set_level(logging.DEBUG, logger='src.services.job_queue')
    with app.app_context():
        job_queue.init_app(app)
        rec = _fresh(Recording, quiet_world['rec'])
        jid = reprocessing.queue_catch_up_summary(rec, db.session.get(User, quiet_world['admin']))
        job = _claim(jid)
        err = RuntimeError(f'provider error quoting {TRANS_MARK} and {NOTE_MARK}')

        def boom(*a, **k):
            raise err

        with patch.object(llm_config, 'is_configured', return_value=True), \
                patch.object(proc, 'call_llm_completion', side_effect=boom), \
                patch.object(proc, 'ENABLE_INQUIRE_MODE', False), \
                patch.object(proc, 'ENABLE_AUTO_EXPORT', False), \
                patch.object(job_queue, '_emit_failure_webhook'), \
                patch.object(job_queue, '_emit_failure_email'), \
                patch.object(job_queue, '_emit_completion_webhook'), \
                patch.object(job_queue, '_emit_completion_email'), \
                patch('src.services.webhook_dispatch.emit_summary_result'), \
                patch('src.services.webhook_dispatch.emit_webhook_event'):
            job_queue._process_job(job)
    text = _captured(caplog)
    for marker in FORBIDDEN:
        assert marker not in text, marker
    assert 'full error text' not in text
    assert _fresh(ProcessingJob, jid).status == 'failed'
