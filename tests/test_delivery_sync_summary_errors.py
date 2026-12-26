"""Summary ERROR_JSON exclusion (T01 supplement, AC-3).

When summarization fails, ``job_queue`` stores ``format_error_for_storage(...)``
in ``recording.summary``.  That ``ERROR_JSON:`` text must never be sent as the
summary document: a normal transcript is still sent, and when both documents
are error text the recording fails with ``delivery_sync_no_content`` without
calling the platform.
"""

from src.services.delivery_sync import sync_recordings
from src.services.delivery_sync_documents import build_payload
from src.utils.error_formatting import format_error_for_storage
from tests.delivery_sync_support import (
    ds_world, fake_platform, set_platform_env, stub_recording,
)


def _summary_error_text():
    stored = format_error_for_storage('upstream model quota exceeded')
    assert stored.startswith('ERROR_JSON:')
    return stored


def test_summary_error_json_excluded_while_transcript_is_sent(ds_world, monkeypatch):
    monkeypatch.setenv('APP_BASE_URL', 'https://speakr.example.test')
    for summary in (_summary_error_text(), 'ERROR_JSON:{"error": "boom"}'):
        payload, error = build_payload(stub_recording(
            transcription='今天开会讨论了三件事。', summary=summary))
        assert error is None
        assert [doc['kind'] for doc in payload['documents']] == ['transcript']
        content = payload['documents'][0]['content_md']
        assert '今天开会讨论了三件事。' in content
        assert 'ERROR_JSON' not in content
        assert payload['documents'][0]['filename'].endswith('_原文.md')


def test_both_error_json_returns_no_content_without_platform_call(
        ds_world, fake_platform, monkeypatch):
    w = ds_world
    tx = 'ERROR_JSON:{"error": "transcription failed"}'
    summary = '  ' + _summary_error_text() + '  '
    # build_payload contract: no valid document -> no_content.
    assert build_payload(stub_recording(transcription=tx, summary=summary)) == (
        None, 'delivery_sync_no_content')
    # End to end through sync_recordings: no HTTP call to the platform.
    rec = w.recording(transcription=tx, summary=summary)
    set_platform_env(monkeypatch, fake_platform)
    results, error = sync_recordings(w.admin, [rec.id])
    assert error is None
    assert results == [{'recording_id': rec.id, 'ok': False,
                        'code': 'delivery_sync_no_content'}]
    assert fake_platform.received() == []
