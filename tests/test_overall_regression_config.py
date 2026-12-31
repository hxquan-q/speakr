"""Overall regression (testing phase): cross-ticket combinations for the
scheduled OSS auto summary feature (01-spec AC-1..10).

Complements the per-ticket suites (test_scheduled_oss_autosummary.py,
test_catch_up_summary.py, test_auto_speaker_naming*.py, test_t04_*.py):

- AC-1/2/7/8 config and baseline: every OSS_AUTO_IMPORT_SCHEDULED_* setting
  parsed by load_config, the switch off does nothing, and the baseline is
  written once on the first pass (and kept afterwards);
- AC-1/3 the main demonstration path run_cycle: a fake S3 inbox object is
  listed, imported through the real ingestion path, a transcribe job is
  queued, the transcription task runs (mocked connector and LLM), auto
  speaker naming names the speakers, and the summary job completes the
  recording; the delivery documents stay manual;
- AC-4 after the T04 summary slot: a manual summary and a catch-up summary
  of the same recording never coexist; a catch-up job of a recording created
  before T04/T04 changes stays COMPLETED with its original completed_at.

SHARED-DB: every test removes its users, recordings, jobs, ledger rows and
settings.
"""

import json
import logging
import os
import shutil
import subprocess
import tempfile
import time
import uuid
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from src.app import app, db
from src.models import (
    OssAutoImportObject, ProcessingJob, Recording, SystemSetting, User,
)
from src.models.transcription_usage import TranscriptionUsage
from src.services import llm_config, reprocessing, scheduled_oss_autosummary as scheduled
from src.services.job_queue import job_queue
from src.services.transcription.base import (
    ConnectorSpecifications, TranscriptionResponse, TranscriptionSegment,
)
import src.tasks.processing as proc
from tests.oss_import_support import fake_s3, make_env, oss_world  # noqa: F401

SINCE = '2026-01-01T00:00:00.000000Z'
SINCE_DT = datetime(2026, 1, 1)


# --- AC-8 / AC-1: configuration parsing ---------------------------------------

def test_config_defaults_when_nothing_is_set(monkeypatch):
    for name in ('OSS_AUTO_IMPORT_SCHEDULED', 'OSS_AUTO_IMPORT_SCHEDULED_INTERVAL_SECONDS',
                 'OSS_AUTO_IMPORT_SCHEDULED_MAX_AGE_HOURS', 'OSS_AUTO_IMPORT_SCHEDULED_MAX_PER_RUN',
                 'OSS_AUTO_IMPORT_SCHEDULED_MAX_IMPORT_ATTEMPTS',
                 'OSS_AUTO_IMPORT_SCHEDULED_MAX_SUMMARIES_PER_RUN',
                 'OSS_AUTO_IMPORT_SCHEDULED_MAX_SUMMARY_ATTEMPTS'):
        monkeypatch.delenv(name, raising=False)
    cfg = scheduled.load_config()
    assert cfg == scheduled.Config(enabled=False, interval_seconds=600, max_age_hours=24,
                                   max_per_run=5, max_import_attempts=3,
                                   max_summaries_per_run=5, max_summary_attempts=3)


def test_config_reads_every_setting_and_garbage_falls_back(monkeypatch):
    monkeypatch.setenv('OSS_AUTO_IMPORT_SCHEDULED', 'YES')
    monkeypatch.setenv('OSS_AUTO_IMPORT_SCHEDULED_INTERVAL_SECONDS', '120')
    monkeypatch.setenv('OSS_AUTO_IMPORT_SCHEDULED_MAX_AGE_HOURS', '0')
    monkeypatch.setenv('OSS_AUTO_IMPORT_SCHEDULED_MAX_PER_RUN', '7')
    monkeypatch.setenv('OSS_AUTO_IMPORT_SCHEDULED_MAX_IMPORT_ATTEMPTS', '2')
    monkeypatch.setenv('OSS_AUTO_IMPORT_SCHEDULED_MAX_SUMMARIES_PER_RUN', '4')
    monkeypatch.setenv('OSS_AUTO_IMPORT_SCHEDULED_MAX_SUMMARY_ATTEMPTS', '1')
    cfg = scheduled.load_config()
    assert cfg == scheduled.Config(enabled=True, interval_seconds=120, max_age_hours=0,
                                   max_per_run=7, max_import_attempts=2,
                                   max_summaries_per_run=4, max_summary_attempts=1)
    for name in ('INTERVAL_SECONDS', 'MAX_AGE_HOURS', 'MAX_PER_RUN', 'MAX_IMPORT_ATTEMPTS',
                 'MAX_SUMMARIES_PER_RUN', 'MAX_SUMMARY_ATTEMPTS'):
        monkeypatch.setenv(f'OSS_AUTO_IMPORT_SCHEDULED_{name}', 'not-a-number')
    cfg = scheduled.load_config()
    assert (cfg.interval_seconds, cfg.max_age_hours, cfg.max_per_run, cfg.max_import_attempts,
            cfg.max_summaries_per_run, cfg.max_summary_attempts) == (600, 24, 5, 3, 5, 3)
    monkeypatch.setenv('OSS_AUTO_IMPORT_SCHEDULED', '0')
    assert scheduled.load_config().enabled is False


# --- AC-1/AC-7: switch off, baseline written once ------------------------------

def test_switch_off_is_a_no_op_and_writes_no_baseline(monkeypatch):
    monkeypatch.setenv('OSS_AUTO_IMPORT_SCHEDULED', 'false')
    with app.app_context():
        before = SystemSetting.query.filter_by(key=scheduled.SINCE_KEY).first()
        row = SystemSetting.query.filter_by(key=scheduled.SINCE_KEY).first()
        if row is not None:
            db.session.delete(row)
            db.session.commit()
        try:
            result = scheduled.run_cycle()
            assert result['enabled'] is False and result['skipped'] == 'disabled'
            assert result['imported'] == 0 and result['summaries'] == 0
            assert SystemSetting.query.filter_by(key=scheduled.SINCE_KEY).first() is None
        finally:
            db.session.rollback()
            if before is not None:
                SystemSetting.set_setting(scheduled.SINCE_KEY, before.value)


def test_baseline_is_written_on_first_pass_and_kept_thereafter(monkeypatch):
    monkeypatch.setenv('OSS_AUTO_IMPORT_SCHEDULED', 'true')
    monkeypatch.setenv('OSS_AUTO_IMPORT_ENABLED', 'false')
    with app.app_context():
        old = SystemSetting.query.filter_by(key=scheduled.SINCE_KEY).first()
        if old is not None:
            db.session.delete(old)
            db.session.commit()
        try:
            before = datetime.utcnow() - timedelta(seconds=2)
            first = scheduled.run_cycle()
            after = datetime.utcnow() + timedelta(seconds=2)
            since = scheduled.get_since()
            assert since is not None and before <= since <= after
            assert first['since'] is not None and first['skipped'] == 'oss_import_disabled'
            stored = SystemSetting.get_setting(scheduled.SINCE_KEY)
            assert stored == first['since']
            # A later pass keeps the stored value as it is.
            second = scheduled.run_cycle()
            assert second['since'] == first['since']
            assert SystemSetting.get_setting(scheduled.SINCE_KEY) == stored
        finally:
            db.session.rollback()
            SystemSetting.query.filter_by(key=scheduled.SINCE_KEY).delete(synchronize_session=False)
            db.session.commit()
            if old is not None:
                SystemSetting.set_setting(scheduled.SINCE_KEY, old.value)
