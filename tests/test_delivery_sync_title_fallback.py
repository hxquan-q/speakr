"""F1: file-name title fallback for empty / cleaned-empty recording titles.

The meeting-name segment of a document file name uses ``Recording <id>`` when
the title is empty/blank or becomes empty after cleaning (AC-3).  This file
adds both documents and several cleaned-empty inputs without growing the
already 500-line ``test_delivery_sync_documents.py``.
"""

import pytest

from src.services.delivery_sync_documents import build_payload
from tests.delivery_sync_support import ds_world


@pytest.fixture
def app_base_url(monkeypatch):
    monkeypatch.setenv('APP_BASE_URL', 'https://speakr.example.test')


EMPTY_TITLES = ['', '   ', None]
ILLEGAL_ONLY_TITLES = ['///***', '\\/:*?"<>|', ' ... ']


@pytest.mark.parametrize('raw_title', EMPTY_TITLES)
def test_empty_title_falls_back_to_recording_title_in_both_filenames(
        ds_world, app_base_url, raw_title):
    rec = ds_world.recording(title=raw_title)
    payload, error = build_payload(rec)
    assert error is None
    expected = f'Recording {rec.id}'
    assert payload['title'] == expected
    assert [doc['filename'] for doc in payload['documents']] == [
        f'{expected}_2026-12-24_张三、李四_原文.md',
        f'{expected}_2026-12-24_张三、李四_摘要.md',
    ]
    for doc in payload['documents']:
        assert doc['content_md'].startswith(f'# {expected}\n\n')


@pytest.mark.parametrize('raw_title', ILLEGAL_ONLY_TITLES)
def test_illegal_only_title_falls_back_to_recording_title_in_both_filenames(
        ds_world, app_base_url, raw_title):
    rec = ds_world.recording(title=raw_title)
    payload, error = build_payload(rec)
    assert error is None
    expected = f'Recording {rec.id}'
    assert [doc['filename'] for doc in payload['documents']] == [
        f'{expected}_2026-12-24_张三、李四_原文.md',
        f'{expected}_2026-12-24_张三、李四_摘要.md',
    ]
    # The heading is always the payload title (which the payload rules may
    # keep as the raw title or also resolve to Recording <id>).
    for doc in payload['documents']:
        assert doc['content_md'].startswith(f"# {payload['title']}\n\n")
