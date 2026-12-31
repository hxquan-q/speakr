"""Quiet DEBUG logging for scheduled (automatic) summaries (AC-9).

While a summary runs in the scheduled flow -- the catch-up summary and the
summary that follows a transcription -- DEBUG lines must not carry transcript
text, user profile, notes, speaker names, the prompt, the raw model reply or
the text and traceback of provider errors. They keep lengths, counts and the
metadata of ``describe_error``.

The flag lives in a ContextVar, so it covers one thread and one task only: a
manual summary, and every request that runs beside the worker, keep their
full DEBUG detail.
"""

import contextvars
import json
import logging
from contextlib import contextmanager, nullcontext

_QUIET = contextvars.ContextVar('summary_log_quiet', default=False)


def is_quiet():
    """True while the scheduled flow's summary DEBUG detail is held back."""
    return _QUIET.get()


class _DropLlmDetails(logging.Filter):
    """Drop the empty-reply refusal/tool-call DEBUG lines (model output)
    while the scheduled flow holds content back."""

    def filter(self, record):
        if not _QUIET.get() or record.name != 'src.services.llm' or record.levelno != logging.DEBUG:
            return True
        return not str(record.msg).startswith(('Refusal:', 'Tool calls:'))


def _install_filter():
    llm_logger = logging.getLogger('src.services.llm')
    if not any(isinstance(f, _DropLlmDetails) for f in llm_logger.filters):
        llm_logger.addFilter(_DropLlmDetails())


@contextmanager
def quiet_summary_logs():
    """Make the scheduled summary DEBUG lines carry lengths only."""
    _install_filter()
    token = _QUIET.set(True)
    try:
        yield
    finally:
        _QUIET.reset(token)


def quiet_scope_for(quiet):
    """The quiet scope when ``quiet`` is true, else no scope."""
    return quiet_summary_logs() if quiet else nullcontext()


def job_quiet(job):
    """Quiet scope for a scheduled summary job; other jobs no scope."""
    if job.job_type != 'summarize':
        return nullcontext()
    try:
        params = json.loads(job.params) if job.params else {}
    except (TypeError, ValueError):
        params = {}
    quiet = isinstance(params, dict) and bool(params.get('catch_up') or params.get('after_transcription'))
    return quiet_scope_for(quiet)


def debug_text(logger, full, quiet_text=None):
    """At DEBUG: lengths only while quiet (nothing without quiet_text), the
    full text otherwise."""
    if not is_quiet():
        logger.debug(full)
    elif quiet_text is not None:
        logger.debug(quiet_text)
