"""Scheduled OSS inbox import, catch-up summaries and speaker naming.

The switch ``OSS_AUTO_IMPORT_SCHEDULED`` (default false) turns on a background
thread that runs one cycle every
``OSS_AUTO_IMPORT_SCHEDULED_INTERVAL_SECONDS`` (default 600) seconds. A cycle
imports new objects from the OSS inbox prefix, queues summaries for new
recordings that have none, and names the speakers of new recordings. The
import only runs while the manual OSS import is configured as well
(``OSS_AUTO_IMPORT_ENABLED``, a valid prefix, an S3 backend and an
administrator account).

"New recording" is decided by one baseline stored in SystemSetting under
``scheduled_oss_autosummary_since``: it is written once, the first time the
switch is on, and recordings created before it are never handled (AC-7).
The baseline is written before the first check of the OSS settings too, so a
recording that arrives while those settings are still missing is after it.

Configuration is read from the environment on every call, as in oss_import.
Logs hold counts, stable codes and exception class names only: never an
object key, bucket, endpoint, credential, title or transcript text.
"""

import logging
import os
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from flask import current_app, has_app_context

from src.database import db
from src.models import (OssAutoImportObject, ProcessingJob, Recording, SystemSetting,
                        User)
from src.models.recording_status import ACTIVE_JOB_STATES
from src.services import oss_import, oss_import_ledger
from src.services.recording_changes import iso_z

logger = logging.getLogger(__name__)

SINCE_KEY = 'scheduled_oss_autosummary_since'

DEFAULT_INTERVAL_SECONDS = 600
DEFAULT_MAX_AGE_HOURS = 24
DEFAULT_MAX_PER_RUN = 5
DEFAULT_MAX_IMPORT_ATTEMPTS = 3
DEFAULT_MAX_SUMMARIES_PER_RUN = 5
DEFAULT_MAX_SUMMARY_ATTEMPTS = 3


@dataclass
class Config:
    enabled: bool
    interval_seconds: int
    max_age_hours: int
    max_per_run: int
    max_import_attempts: int
    max_summaries_per_run: int
    max_summary_attempts: int


def _env_int(name, default):
    raw = os.environ.get(name, '').strip()
    try:
        return int(raw) if raw else default
    except ValueError:
        return default


def load_config():
    """Read OSS_AUTO_IMPORT_SCHEDULED_* from the env on every call."""
    enabled = os.environ.get('OSS_AUTO_IMPORT_SCHEDULED', 'false').strip().lower() in (
        '1', 'true', 'yes', 'on')
    return Config(
        enabled=enabled,
        interval_seconds=_env_int('OSS_AUTO_IMPORT_SCHEDULED_INTERVAL_SECONDS', DEFAULT_INTERVAL_SECONDS),
        max_age_hours=_env_int('OSS_AUTO_IMPORT_SCHEDULED_MAX_AGE_HOURS', DEFAULT_MAX_AGE_HOURS),
        max_per_run=_env_int('OSS_AUTO_IMPORT_SCHEDULED_MAX_PER_RUN', DEFAULT_MAX_PER_RUN),
        max_import_attempts=_env_int('OSS_AUTO_IMPORT_SCHEDULED_MAX_IMPORT_ATTEMPTS', DEFAULT_MAX_IMPORT_ATTEMPTS),
        max_summaries_per_run=_env_int('OSS_AUTO_IMPORT_SCHEDULED_MAX_SUMMARIES_PER_RUN', DEFAULT_MAX_SUMMARIES_PER_RUN),
        max_summary_attempts=_env_int('OSS_AUTO_IMPORT_SCHEDULED_MAX_SUMMARY_ATTEMPTS', DEFAULT_MAX_SUMMARY_ATTEMPTS),
    )


# --- Baseline -----------------------------------------------------------------

def _now():
    return datetime.utcnow()


def _parse_since(value):
    """A stored baseline as naive UTC, or None when missing or unreadable."""
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith('Z'):
        text = text[:-1]
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


def get_since():
    """The baseline as naive UTC (comparable with Recording.created_at), or None."""
    return _parse_since(SystemSetting.get_setting(SINCE_KEY))


def ensure_since(app=None):
    """Return the baseline, writing the current UTC time when none is stored.

    Written once: an existing value is kept as it is. Returns the baseline as
    naive UTC, or None when the stored value cannot be read.
    """
    raw = SystemSetting.get_setting(SINCE_KEY)
    if isinstance(raw, str) and raw.strip():
        return _parse_since(raw)
    moment = _now()
    SystemSetting.set_setting(
        SINCE_KEY, iso_z(moment),
        'Scheduled OSS auto summary baseline: only recordings created at or after this time are auto-processed')
    _logger(app).info("Scheduled OSS auto summary baseline set to %s", iso_z(moment))
    return moment


# --- One cycle ----------------------------------------------------------------

# The last skip reason logged, so a standing condition writes one line rather
# than one per cycle. Cleared when a cycle can run again.
_last_skip_reason = None


def _logger(app=None):
    if app is not None:
        return app.logger
    if has_app_context():
        return current_app.logger
    return logger


def _skip_reason():
    """Why the import part cannot run, or None when the OSS import is usable."""
    config = oss_import.load_config()
    if not config.enabled:
        return 'oss_import_disabled'
    if config.config_error:
        return config.config_error
    if oss_import._s3_backend() is None:
        return 'oss_import_not_configured'
    if oss_import._admin_user() is None:
        return 'no_admin'
    return None


def _log_skip(log, reason):
    global _last_skip_reason
    if reason == _last_skip_reason:
        return
    _last_skip_reason = reason
    log.info("Scheduled OSS auto summary skipped: %s", reason)


def _log_resumed(log):
    global _last_skip_reason
    if _last_skip_reason is None:
        return
    previous, _last_skip_reason = _last_skip_reason, None
    log.info("Scheduled OSS auto summary resumed (was %s)", previous)


# --- Automatic OSS import (AC-1) ----------------------------------------------

# Import results that mean "nothing to do this round": counted as skipped, not
# as a failed import (oss_import_max_attempts: the automatic attempt cap).
_SKIPPED_CODES = frozenset({
    'oss_import_max_attempts',
    'oss_import_already_imported',
    'oss_import_in_progress',
    'oss_import_recently_modified',
})


def _s3_time(value):
    """A LastModified as naive UTC, or None when missing or not a datetime."""
    parsed = oss_import._parse_s3_time(value)
    return parsed if isinstance(parsed, datetime) else None


def _import_skip(obj, config, rows, now, cfg):
    """True when a listed object is not eligible for an automatic import."""
    key = obj.get('Key') or ''
    if oss_import._validate_key(key, config):
        return True
    etag = (obj.get('ETag') or '').strip('"')
    row = rows.get((key, etag))
    if row is not None:
        if row.status == 'imported':
            return True
        if oss_import_ledger.status_of_row(row, config.importing_timeout_seconds, now) == 'importing':
            return True
        # An expired importing placeholder or a failed row: retry until the
        # automatic attempt cap is reached (claim_row enforces it again).
        if (row.attempts or 0) >= cfg.max_import_attempts:
            return True
    modified = _s3_time(obj.get('LastModified'))
    if modified is None:
        # Without a time the age window cannot be checked: with a finite
        # window the object is skipped, with no limit it goes last.
        return cfg.max_age_hours > 0
    if (now - modified).total_seconds() < config.stability_seconds:
        return True
    return cfg.max_age_hours > 0 and modified < now - timedelta(hours=cfg.max_age_hours)


def _import_candidates(objects, config, bucket, now, cfg):
    """(candidates, skipped): eligible (LastModified, key) pairs, oldest first."""
    rows = {(row.key, row.etag): row for row in OssAutoImportObject.query.filter(
        OssAutoImportObject.bucket == bucket,
        OssAutoImportObject.key.like(config.prefix + '%')).all()}
    candidates, skipped = [], 0
    for obj in objects:
        if _import_skip(obj, config, rows, now, cfg):
            skipped += 1
            continue
        modified = _s3_time(obj.get('LastModified'))
        candidates.append((modified, obj.get('Key') or ''))
    # Oldest first: an old object is not pushed out of the age window by newer
    # ones (research/similar-projects.md). Objects without a time go last.
    candidates.sort(key=lambda item: (item[0] is None, item[0] or datetime.min, item[1]))
    return candidates, skipped


def _count_import_results(results):
    """(imported, failed, skipped) over the import_keys results."""
    imported = failed = skipped = 0
    for result in results:
        if result.get('status') == 'imported':
            if result.get('already_imported'):
                skipped += 1
            else:
                imported += 1
        elif result.get('error_code') in _SKIPPED_CODES:
            skipped += 1
        else:
            failed += 1
    return imported, failed, skipped


def _run_oss_import_cycle(cfg, since):
    """Import the oldest eligible objects from the OSS inbox (AC-1).

    Lists every object under the inbox prefix (all pages), filters, sorts
    oldest first and imports at most cfg.max_per_run through the manual
    import's own ledger/ingestion path. Returns the number imported. Logs
    counts and stable codes only.
    """
    log = _logger()
    config = oss_import.load_config()
    backend = oss_import._s3_backend()
    if not config.enabled or config.config_error or backend is None:
        log.info("Scheduled OSS import: skipped=not_configured")
        return 0
    from src.services.s3_log_quiet import quiet_s3_logs
    now = _now()
    with quiet_s3_logs():
        objects = oss_import._list_objects(backend._get_client(), backend.bucket, config.prefix)
        candidates, skipped = _import_candidates(objects, config, backend.bucket, now, cfg)
        limit = max(0, cfg.max_per_run)
        selected = [key for _, key in candidates[:limit]]
        imported = failed = 0
        if selected:
            results, error_code = oss_import.import_keys(selected, max_attempts=cfg.max_import_attempts)
            if error_code or results is None:
                log.info("Scheduled OSS import: candidates=%d imported=0 failed=0 skipped=%d code=%s",
                         len(candidates), skipped + len(selected), error_code or 'oss_import_failed')
                return 0
            imported, failed, new_skipped = _count_import_results(results)
            skipped += new_skipped
    log.info("Scheduled OSS import: candidates=%d imported=%d failed=%d skipped=%d",
             len(candidates), imported, failed, skipped)
    return imported


# --- Catch-up summaries (AC-4) -------------------------------------------------

def _admin_auto_summary_disabled():
    """True when the admin setting disable_auto_summarization is on."""
    raw = SystemSetting.get_setting('disable_auto_summarization', False)
    if isinstance(raw, bool):
        return raw
    return str(raw).lower() == 'true'


def _catch_up_candidates(since, cfg):
    """New idle admin-owned recordings of this owner's with no usable summary."""
    from src.services import recording_filters

    active_job = db.session.query(ProcessingJob.id).filter(
        ProcessingJob.recording_id == Recording.id,
        ProcessingJob.job_type.in_(('summarize', 'reprocess_summary')),
        ProcessingJob.status.in_(ACTIVE_JOB_STATES),
    ).exists()
    attempts = db.func.coalesce(Recording.auto_summary_attempts, 0)
    limit = max(0, cfg.max_summaries_per_run)
    if limit == 0:
        return []
    return (Recording.query
            .join(User, User.id == Recording.user_id)
            .filter(recording_filters.needs_summary_condition(),
                    Recording.created_at >= since,
                    User.is_admin == True,  # noqa: E712 - SQL boolean comparison
                    User.auto_summarization.isnot(False),
                    attempts < cfg.max_summary_attempts,
                    ~active_job)
            .order_by(attempts.asc(), Recording.created_at.asc())
            .limit(limit)
            .all())


def _run_catch_up_summary_cycle(cfg, since):
    """Queue catch-up summaries for new recordings that have none (AC-4).

    Skips the whole section when there is no baseline, the admin turned auto
    summarization off, or no text model is configured. One recording failing
    never stops the others. Returns the number queued; logs counts only.
    """
    log = _logger()
    if since is None:
        log.info("Scheduled catch-up summaries skipped: no_baseline")
        return 0
    if _admin_auto_summary_disabled():
        log.info("Scheduled catch-up summaries skipped: admin_disabled")
        return 0
    from src.services import llm_config, reprocessing
    if not llm_config.is_configured('text'):
        log.info("Scheduled catch-up summaries skipped: no_text_model")
        return 0
    candidates = _catch_up_candidates(since, cfg)
    queued = failed = skipped = 0
    for recording in candidates:
        try:
            owner = db.session.get(User, recording.user_id)
            outcome = reprocessing.queue_catch_up_summary(recording, owner)
            if outcome is None:
                skipped += 1
            else:
                queued += 1
        except reprocessing.ReprocessError as exc:
            db.session.rollback()
            skipped += 1
            log.warning("Scheduled catch-up summary skipped: %s", exc.code)
        except Exception as exc:
            db.session.rollback()
            failed += 1
            log.warning("Scheduled catch-up summary could not be queued: %s", type(exc).__name__)
    log.info("Scheduled catch-up summaries: candidates=%d queued=%d failed=%d skipped=%d",
             len(candidates), queued, failed, skipped)
    return queued


def run_cycle(app=None):
    """Run one scheduled pass and return a summary of counts. Never raises."""
    global _last_skip_reason
    config = load_config()
    summary = {'enabled': config.enabled, 'skipped': None, 'error': None,
               'since': None, 'imported': 0, 'summaries': 0}
    if not config.enabled:
        _last_skip_reason = None
        summary['skipped'] = 'disabled'
        return summary
    log = _logger(app)
    try:
        since = ensure_since(app)
        summary['since'] = iso_z(since) if since else None
        reason = _skip_reason()
        if reason is not None:
            _log_skip(log, reason)
            summary['skipped'] = reason
            return summary
        _log_resumed(log)
        summary['imported'] = _run_oss_import_cycle(config, since)
        summary['summaries'] = _run_catch_up_summary_cycle(config, since)
    except Exception as exc:
        db.session.rollback()
        summary['error'] = type(exc).__name__
        log.error("Scheduled OSS auto summary cycle failed: %s", type(exc).__name__)
    return summary


def start(app):
    """Start the scheduler thread; off when the switch is off or interval <= 0.

    The baseline is written before the first sleep (and before any OSS
    setting is checked), so a recording arriving before the first pass is
    after it (AC-7).
    """
    config = load_config()
    if not config.enabled:
        app.logger.info("Scheduled OSS auto summary disabled (OSS_AUTO_IMPORT_SCHEDULED=false)")
        return False
    if config.interval_seconds <= 0:
        app.logger.info("Scheduled OSS auto summary disabled (interval <= 0)")
        return False
    with app.app_context():
        try:
            ensure_since(app)
        except Exception as exc:
            # The thread still starts; run_cycle writes the baseline later.
            app.logger.warning("Scheduled OSS auto summary baseline write deferred: %s", type(exc).__name__)
    interval = config.interval_seconds

    def _loop():
        while True:
            time.sleep(interval)
            try:
                with app.app_context():
                    run_cycle(app)
            except Exception as e:
                app.logger.error(f"Scheduled OSS auto summary cycle failed: {type(e).__name__}")

    threading.Thread(target=_loop, daemon=True, name="ScheduledOssAutosummary").start()
    app.logger.info(f"Scheduled OSS auto summary scheduler started (interval={interval}s)")
    return True
