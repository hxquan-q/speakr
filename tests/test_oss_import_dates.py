"""OSS inbox import: the meeting date of an imported recording (AC-4 update).

Order to implement (user decision 2026-12-25):
  filename date (when the owner enabled filename date parsing) ->
  creation_time embedded in the file -> OSS object LastModified ->
  current time.

The pipeline already reads the file's creation_time; LastModified is not
passed yet, so the MP3 case below is expected to fail until the implementer
passes the object's LastModified (form file_last_modified in ms) after a
failed metadata probe.
"""

import os
import subprocess
from datetime import datetime, timedelta, timezone

import pytest

from src.app import db
from src.models import Recording
from src.services import oss_import
from tests.oss_import_support import fake_s3, make_env, oss_world  # noqa: F401


def _media(w, name, args):
    out = w.tmp_path / name
    subprocess.run(['ffmpeg', '-v', 'error', '-y', *args, str(out)], check=True)
    return out.read_bytes()


AAC = ['-f', 'lavfi', '-i', 'sine=frequency=440:duration=1', '-c:a', 'aac', '-b:a', '64k']
MP3 = ['-f', 'lavfi', '-i', 'sine=frequency=440:duration=1', '-c:a', 'libmp3lame', '-b:a', '64k']


def test_creation_time_in_file_beats_oss_last_modified(oss_world):
    w = oss_world
    body = _media(w, 'dated.m4a', AAC + ['-metadata', 'creation_time=2024-03-15T09:30:00Z'])
    w.object('recording/dated.m4a', body, age_seconds=600)
    res, _ = oss_import.import_keys(['recording/dated.m4a'])
    assert res[0]['status'] == 'imported', res
    rec = db.session.get(Recording, res[0]['recording_id'])
    assert rec.meeting_date is not None
    assert rec.meeting_date == datetime(2024, 3, 15, 9, 30, 0), rec.meeting_date
    # Not the OSS LastModified (~now - 600 s) nor now.
    assert abs((datetime.utcnow() - rec.meeting_date).total_seconds()) > 3600


def test_mp3_without_creation_time_uses_oss_last_modified(oss_world):
    w = oss_world
    body = _media(w, 'plain.mp3', MP3)
    w.object('recording/plain.mp3', body, age_seconds=3600)      # modified 1 hour ago
    last_modified = w.fake.store.objects['recording/plain.mp3']['last_modified']
    expected = last_modified.astimezone(timezone.utc).replace(tzinfo=None)

    res, _ = oss_import.import_keys(['recording/plain.mp3'])
    assert res[0]['status'] == 'imported', res
    rec = db.session.get(Recording, res[0]['recording_id'])
    assert rec.meeting_date is not None
    assert abs((rec.meeting_date - expected).total_seconds()) < 5, (
        rec.meeting_date, expected)


def test_filename_date_takes_priority_when_enabled(oss_world):
    w = oss_world
    w.admin.parse_filename_dates = True
    w.admin.filename_date_pattern = 'auto'
    db.session.commit()
    body = _media(w, 'recording-2024-03-15T09-30-00.m4a',
                  AAC + ['-metadata', 'creation_time=2023-01-02T03:04:05Z'])
    w.object('recording/recording-2024-03-15T09-30-00.m4a', body, age_seconds=3600)
    res, _ = oss_import.import_keys(['recording/recording-2024-03-15T09-30-00.m4a'])
    assert res[0]['status'] == 'imported', res
    rec = db.session.get(Recording, res[0]['recording_id'])
    assert rec.meeting_date is not None
    assert rec.meeting_date.date() == datetime(2024, 3, 15).date(), rec.meeting_date
