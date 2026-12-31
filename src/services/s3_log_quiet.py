"""Quiet DEBUG logging for the scheduled OSS import (AC-9 / C1, L7).

While the scheduled pass lists the inbox, reads the HEAD of an object or
downloads it (the download runs on the S3 client's own transfer threads),
botocore, boto3, s3transfer, urllib3 and httpx log DEBUG lines that carry
the request URL, the bucket and object key, and the signed Authorization
header. The ingestion that follows also logs its local staging path
(ffprobe, ffmpeg_utils, audio_conversion, audio_chunking and the app
logger). The quiet scope below replaces such a DEBUG record with a short
metadata-only line before any handler or filter sees it (the same record
factory technique as src/utils/incognito_logging.py); every logger keeps
its level, the manual import keeps its logs, and INFO and higher records
pass unchanged.

s3transfer runs its tasks on worker threads, but it hands each task the
botocore client context (``botocore.context.get_context``) and sets it on
the worker thread. A quiet scope marks that client context, so the transfer
threads see it; when the scope starts without a client context, it first
creates one for the thread (``start_as_current_context``), so the context
boto3 creates or copies for the SDK call carries the mark into the workers.
A call without a botocore context uses the thread-local flag instead.
"""

import contextvars
import logging
import threading
from contextlib import contextmanager

_QUIET = contextvars.ContextVar('s3_log_quiet', default=False)
_LOCAL = threading.local()
_NOISY = ('botocore', 'boto3', 's3transfer', 'urllib3', 'httpx')
_LOCAL_DEBUG = ('src.app', 'src.utils.ffprobe', 'src.utils.ffmpeg_utils',
                'src.utils.audio_conversion', 'src.audio_chunking')
_MARK = '_speakr_s3_log_quiet'
_MISSING = object()
_WITHHELD = '[DEBUG detail withheld while the scheduled import runs]'


def _context_api():
    try:
        from botocore.context import get_context, start_as_current_context
    except Exception:
        return None, None
    return get_context, start_as_current_context


def is_quiet():
    """True while the scheduled import's DEBUG detail is held back."""
    if _QUIET.get() or getattr(_LOCAL, 'quiet', False):
        return True
    get_context, _ = _context_api()
    if get_context is None:
        return False
    ctx = get_context()
    return bool(ctx is not None and getattr(ctx, _MARK, False))


def _quiet_logger(name):
    """True for the loggers whose DEBUG detail is held back while quiet."""
    if name in _LOCAL_DEBUG:
        return True
    return any(name == prefix or name.startswith(prefix + '.') for prefix in _NOISY)


def install():
    """Wrap the log record factory so quiet DEBUG records carry no content.

    Safe to call again, and from any code: when another wrapper is already
    in place the new factory calls it (it keeps its own behaviour), and a
    later wrapper a caller installs on top of this one keeps ours too.
    """
    current = logging.getLogRecordFactory()
    if getattr(current, '_speakr_s3_quiet_factory', False):
        return
    previous = current

    def factory(name, level, fn, lno, msg, args, exc_info, func=None, sinfo=None, **kwargs):
        if level == logging.DEBUG and is_quiet() and _quiet_logger(name):
            return previous(name, level, fn, lno, _WITHHELD, None, None, func, None, **kwargs)
        return previous(name, level, fn, lno, msg, args, exc_info, func, sinfo, **kwargs)

    factory._speakr_s3_quiet_factory = True
    logging.setLogRecordFactory(factory)


def _restore_mark(ctx, old):
    """Put the client context mark back as it was before the quiet scope."""
    try:
        if old is _MISSING:
            delattr(ctx, _MARK)
        else:
            setattr(ctx, _MARK, old)
    except Exception:
        pass


@contextmanager
def quiet_s3_logs():
    """Hold the S3 and ingestion DEBUG detail back for the enclosed block."""
    install()
    token = _QUIET.set(True)
    previous_local = getattr(_LOCAL, 'quiet', False)
    _LOCAL.quiet = True
    get_context, start_context = _context_api()
    entered = None
    if get_context is not None and get_context() is None:
        entered = start_context()
        entered.__enter__()
    ctx = get_context() if get_context is not None else None
    old = getattr(ctx, _MARK, _MISSING) if ctx is not None else _MISSING
    if ctx is not None:
        setattr(ctx, _MARK, True)
    try:
        yield
    finally:
        if ctx is not None:
            _restore_mark(ctx, old)
        if entered is not None:
            entered.__exit__(None, None, None)
        _LOCAL.quiet = previous_local
        _QUIET.reset(token)
