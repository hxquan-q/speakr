"""Payload construction: metadata, recording_uid, oss_key/date_dir, document
contents and file names, size limit and error/placeholder exclusion
(AC-3, AC-4, AC-5)."""

import re
from datetime import datetime, timedelta, timezone

import pytest

from src.app import app, db
from src.models import TranscriptTemplate
from src.services import delivery_sync_documents as docs
from src.services.delivery_sync_documents import build_payload, recording_uid
from tests.delivery_sync_support import (
    MEETING, SEGMENT, ds_world, make_user, stub_recording,
)

UID_RE = re.compile(r'^r\d+-[0-9]{8}T[0-9]{12}Z$')
BASE = 'https://speakr.example.test'


@pytest.fixture
def docs_env(monkeypatch):
    monkeypatch.setenv('APP_BASE_URL', BASE)
    for name in ('DELIVERY_PLATFORM_ENABLED', 'DELIVERY_PLATFORM_BASE_URL',
                 'DELIVERY_PLATFORM_API_KEY', 'DELIVERY_PLATFORM_TIMEOUT_SECONDS'):
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def _content_by_kind(payload):
    return {doc['kind']: doc['content_md'] for doc in payload['documents']}


def _filename_by_kind(payload):
    return {doc['kind']: doc['filename'] for doc in payload['documents']}


# ---- Full payload, identity and its stability ----

def test_payload_full_fields_and_documents(ds_world, docs_env):
    w = ds_world
    rec = w.recording(transcription='大家好，今天讨论项目进度。',
                      summary='## 摘要\n\n- 讨论了 ([录音](/recordings/1))\n',
                      transcription_translation='TRANSLATED TEXT MUST NOT BE SENT')
    w.ledger(rec, 'recordings/dev1/2026-12-20/meeting.wav')
    payload, error = build_payload(rec)
    assert error is None
    assert set(payload) == {'source', 'recording_id', 'recording_uid', 'oss_key',
                            'title', 'meeting_date', 'date_dir', 'participants', 'documents'}
    assert payload['source'] == 'speakr'
    assert payload['recording_id'] == rec.id
    assert UID_RE.match(payload['recording_uid'])
    assert payload['recording_uid'] == f'r{rec.id}-20261224T060222123456Z'
    assert payload['oss_key'] == 'recordings/dev1/2026-12-20/meeting.wav'
    assert payload['title'] == '项目会议'
    assert payload['meeting_date'] == '2026-12-24T06:02:22Z'
    # oss_key's date directory wins over the owner-local date.
    assert payload['date_dir'] == '2026-12-20'
    assert payload['participants'] == '张三,李四'
    assert [doc['kind'] for doc in payload['documents']] == ['transcript', 'summary']
    assert _filename_by_kind(payload) == {
        'transcript': '项目会议_2026-12-24_张三、李四_原文.md',
        'summary': '项目会议_2026-12-24_张三、李四_摘要.md',
    }
    contents = _content_by_kind(payload)
    header = (f'# 项目会议\n\n- 录音日期: 2026-12-24\n- 参会人: 张三,李四\n'
              f'- 录音 ID: {rec.id}\n\n')
    assert contents['transcript'].startswith(header)
    assert contents['transcript'].endswith('大家好，今天讨论项目进度。\n')
    assert contents['summary'].startswith(header)
    assert '([录音](' + BASE + '/recordings/1))' in contents['summary']
    for kind in ('transcript', 'summary'):
        assert 'TRANSLATED TEXT MUST NOT BE SENT' not in contents[kind]
    assert 'translation' not in _content_by_kind(payload)


def test_recording_uid_is_stable_across_edits(ds_world, docs_env):
    rec = ds_world.recording()
    first, _ = build_payload(rec)
    assert UID_RE.match(first['recording_uid'])
    rec.title = '改过的标题'
    rec.summary = '改过的摘要'
    rec.participants = '王五'
    rec.meeting_date = datetime(2026, 12, 30, 1, 2, 3)
    db.session.commit()
    second, _ = build_payload(rec)
    assert second['recording_uid'] == first['recording_uid']
    assert second['title'] == '改过的标题'
    assert second['meeting_date'] == '2026-12-30T01:02:03Z'


def test_recording_uid_differs_when_deleted_id_is_reused(ds_world, docs_env):
    w = ds_world
    old = w.recording(created_at=datetime(2026, 12, 24, 6, 2, 22, 123456))
    old_id, old_uid = old.id, recording_uid(old)
    db.session.delete(old)
    db.session.commit()
    w.recording_ids.remove(old_id)
    new = w.recording(created_at=datetime(2026, 12, 25, 7, 3, 23, 654321))
    # SQLite reuses the largest primary key after a delete.
    assert new.id == old_id
    new_uid = recording_uid(new)
    assert new_uid != old_uid
    assert new_uid.startswith(f'r{new.id}-')
    assert old_uid.startswith(f'r{old_id}-')


def test_created_at_missing_uses_fixed_epoch_not_updated_at():
    rec = stub_recording(id=77, created_at=None,
                updated_at=datetime(2026, 12, 25, 9, 30, 0))
    assert recording_uid(rec) == 'r77-19700101T000000000000Z'


# ---- oss_key, date_dir, owner-local date ----

def test_oss_key_comes_from_imported_ledger_row_only(ds_world, docs_env):
    w = ds_world
    rec = w.recording()
    w.ledger(rec, 'recordings/dev/2026-12-01/failed.wav', status='failed', etag='e1')
    w.ledger(rec, 'recordings/dev/2026-12-02/importing.wav', status='importing', etag='e2')
    w.ledger(rec, 'recordings/dev/2026-12-03/imported.wav', status='imported', etag='e3')
    payload, _ = build_payload(rec)
    assert payload['oss_key'] == 'recordings/dev/2026-12-03/imported.wav'
    # A newer imported row wins.
    w.ledger(rec, 'recordings/dev/2026-12-04/newer.wav', status='imported', etag='e4')
    assert build_payload(rec)[0]['oss_key'] == 'recordings/dev/2026-12-04/newer.wav'
    # No imported row -> null.
    other = w.recording()
    w.ledger(other, 'recordings/dev/2026-12-05/failed.wav', status='failed', etag='e5')
    assert build_payload(other)[0]['oss_key'] is None
    plain = w.recording()
    assert build_payload(plain)[0]['oss_key'] is None


def test_oss_key_only_matches_the_recording_own_ledger(ds_world, docs_env):
    w = ds_world
    owner_a = w.recording()
    owner_b = w.recording()
    w.ledger(owner_a, 'recordings/dev/2026-12-01/a.wav', etag='ea')
    assert build_payload(owner_b)[0]['oss_key'] is None


def test_date_dir_prefers_key_date_then_owner_local(ds_world, docs_env):
    w = ds_world
    # Key has a valid date directory: it wins over the owner-local date.
    with_key = w.recording(meeting_date=datetime(2026, 12, 24, 6, 2, 22))
    w.ledger(with_key, 'recordings/dev/2026-12-20/a.wav')
    assert build_payload(with_key)[0]['date_dir'] == '2026-12-20'
    # Key without a valid date directory -> owner-local date.
    undated_key = w.recording(meeting_date=datetime(2026, 12, 24, 6, 2, 22))
    w.ledger(undated_key, 'recordings/dev/no-date/a.wav')
    payload, _ = build_payload(undated_key)
    assert payload['oss_key'] == 'recordings/dev/no-date/a.wav'
    assert payload['date_dir'] == '2026-12-24'
    # No key -> owner-local date from meeting_date, else created_at.
    no_key_meeting = w.recording(meeting_date=datetime(2026, 11, 30, 23, 0, 0))
    assert build_payload(no_key_meeting)[0]['date_dir'] == '2026-11-30'
    no_key_created = w.recording(meeting_date=None, created_at=datetime(2026, 11, 29, 8, 0, 0))
    assert build_payload(no_key_created)[0]['date_dir'] == '2026-11-29'


def test_owner_timezone_local_date_versus_key_date_dir(ds_world, docs_env):
    w = ds_world
    shanghai = make_user('sh', timezone='Asia/Shanghai')
    w.user_ids.append(shanghai.id)
    # 20:00 UTC on 12-24 is 04:00 on 12-25 in Shanghai.
    local_day = w.recording(owner=shanghai, meeting_date=datetime(2026, 12, 24, 20, 0, 0))
    payload, _ = build_payload(local_day)
    assert payload['date_dir'] == '2026-12-25'
    assert _filename_by_kind(payload)['transcript'] == '项目会议_2026-12-25_张三、李四_原文.md'
    assert '- 录音日期: 2026-12-25' in payload['documents'][0]['content_md']
    # A key date directory still wins for date_dir, while file names/metadata
    # use the owner-local date.
    mixed = w.recording(owner=shanghai, meeting_date=datetime(2026, 12, 24, 20, 0, 0))
    w.ledger(mixed, 'recordings/dev/2026-12-24/m.wav')
    mixed_payload, _ = build_payload(mixed)
    assert mixed_payload['date_dir'] == '2026-12-24'
    assert _filename_by_kind(mixed_payload)['transcript'] == '项目会议_2026-12-25_张三、李四_原文.md'
    # meeting_date absent: created_at in the owner's zone.
    from_created = w.recording(owner=shanghai, meeting_date=None,
                               created_at=datetime(2026, 12, 24, 23, 0, 0))
    assert build_payload(from_created)[0]['date_dir'] == '2026-12-25'


def test_date_dir_falls_back_to_utc_today(ds_world, docs_env):
    before = datetime.utcnow().strftime('%Y-%m-%d')
    payload, error = build_payload(stub_recording(meeting_date=None, created_at=None))
    after = datetime.utcnow().strftime('%Y-%m-%d')
    assert error is None
    assert payload['date_dir'] in (before, after)


# ---- title, participants, meeting_date ----

@pytest.mark.parametrize('raw_participants', [None, '', '   '])
def test_blank_participants_are_null_and_omitted(ds_world, docs_env, raw_participants):
    rec = ds_world.recording(participants=raw_participants)
    payload, _ = build_payload(rec)
    assert payload['participants'] is None
    assert _filename_by_kind(payload)['transcript'] == f'项目会议_2026-12-24_原文.md'
    content = payload['documents'][0]['content_md']
    assert '- 参会人:' not in content
    assert '- 录音日期: 2026-12-24' in content
    assert f'- 录音 ID: {rec.id}' in content


def test_participants_kept_in_payload_and_normalized_in_filename(ds_world, docs_env):
    rec = ds_world.recording(participants=' 张三, 李四；王五 ')
    payload, _ = build_payload(rec)
    assert payload['participants'] == '张三, 李四；王五'
    assert _filename_by_kind(payload)['summary'] == '项目会议_2026-12-24_张三、李四、王五_摘要.md'


@pytest.mark.parametrize('raw_title', ['', '   ', None])
def test_empty_title_fallback(ds_world, docs_env, raw_title):
    rec = ds_world.recording(title=raw_title)
    payload, _ = build_payload(rec)
    assert payload['title'] == f'Recording {rec.id}'
    assert _filename_by_kind(payload)['transcript'] == f'Recording {rec.id}_2026-12-24_张三、李四_原文.md'
    assert payload['documents'][0]['content_md'].startswith(f'# Recording {rec.id}\n\n')


def test_meeting_date_formatting():
    assert docs._meeting_date(stub_recording(meeting_date=MEETING)) == '2026-12-24T06:02:22Z'
    assert docs._meeting_date(stub_recording(meeting_date=None)) is None
    aware = datetime(2026, 12, 24, 14, 2, 22, tzinfo=timezone(timedelta(hours=8)))
    assert docs._meeting_date(stub_recording(meeting_date=aware)) == '2026-12-24T06:02:22Z'
    aware_utc = datetime(2026, 12, 24, 6, 2, 22, tzinfo=timezone.utc)
    assert docs._meeting_date(stub_recording(meeting_date=aware_utc)) == '2026-12-24T06:02:22Z'


# ---- Transcript and summary content ----


def test_transcript_plain_text_is_kept_as_is(ds_world, docs_env):
    rec = ds_world.recording(transcription='  第一行\n第二行  ', summary='摘要')
    payload, _ = build_payload(rec)
    content = _content_by_kind(payload)['transcript']
    assert content.endswith('  第一行\n第二行  \n') or '第一行\n第二行' in content
    assert '第一行' in content and '第二行' in content


def test_transcript_segments_use_basic_format_without_template(ds_world, docs_env):
    rec = ds_world.recording(transcription=SEGMENT, summary=None)
    payload, _ = build_payload(rec)
    content = _content_by_kind(payload)['transcript']
    assert '[SPEAKER_00]: Hello there.\n[SPEAKER_01]: Hi.\n' in content
    assert [doc['kind'] for doc in payload['documents']] == ['transcript']


def test_transcript_segments_use_owner_default_template(ds_world, docs_env):
    w = ds_world
    template = TranscriptTemplate(user_id=w.admin.id, name='delivery-test',
                                  template='{{speaker}} | {{text}}', header='# 自定义标题',
                                  is_default=True)
    db.session.add(template)
    db.session.commit()
    try:
        rec = w.recording(transcription=SEGMENT, summary=None)
        payload, _ = build_payload(rec)
        body = _content_by_kind(payload)['transcript']
        assert '# 自定义标题\n\nSPEAKER_00 | Hello there.\nSPEAKER_01 | Hi.\n' in body
    finally:
        db.session.delete(template)
        db.session.commit()


def test_transcript_segments_without_owner_use_basic_format(ds_world, docs_env):
    payload, error = build_payload(stub_recording(transcription=SEGMENT, summary=None, owner=None))
    assert error is None
    assert '[SPEAKER_00]: Hello there.\n[SPEAKER_01]: Hi.\n' in _content_by_kind(payload)['transcript']


def test_summary_root_relative_links_are_absolutized(ds_world, docs_env):
    summary = ('- [相对](/recordings/7?t=12)\n'
               '- [绝对](https://other.example.test/x)\n'
               '- [相对路径](recordings/7)\n'
               '- [危险](javascript:alert(1))\n')
    payload, _ = build_payload(stub_recording(summary=summary, transcription=None, owner=None))
    body = _content_by_kind(payload)['summary']
    assert f'[相对]({BASE}/recordings/7?t=12)' in body
    assert '[绝对](https://other.example.test/x)' in body
    assert '[相对路径](recordings/7)' in body
    assert '[危险](javascript:alert(1))' in body


def test_summary_links_use_request_root_when_app_base_url_unset(ds_world, docs_env):
    docs_env.delenv('APP_BASE_URL', raising=False)
    with app.test_request_context('/', base_url='http://request-root.example.test'):
        payload, error = build_payload(stub_recording(
            summary='- [录音](/recordings/3)\n', transcription=None, owner=None))
    assert error is None
    assert '[录音](http://request-root.example.test/recordings/3)' in \
        _content_by_kind(payload)['summary']


def test_both_documents_share_metadata_block(ds_world, docs_env):
    rec = ds_world.recording()
    payload, _ = build_payload(rec)
    contents = _content_by_kind(payload)
    expected_header = (f'# 项目会议\n\n- 录音日期: 2026-12-24\n'
                       f'- 参会人: 张三,李四\n- 录音 ID: {rec.id}\n\n')
    for kind in ('transcript', 'summary'):
        assert contents[kind].startswith(expected_header), kind
        assert contents[kind].endswith('\n')


# ---- File names ----

def test_filename_cleans_illegal_chars_and_whitespace(ds_world, docs_env):
    rec = ds_world.recording(title='A/B\\C:D*E?F"G<H>I|J\t K.', participants='张三,/李四')
    payload, _ = build_payload(rec)
    assert _filename_by_kind(payload)['transcript'] == 'ABCDEFGHIJ K_2026-12-24_张三、李四_原文.md'


def test_filename_illegal_only_title_falls_back_to_recording_title(ds_world, docs_env):
    rec = ds_world.recording(title='///***')
    payload, _ = build_payload(rec)
    name = _filename_by_kind(payload)['transcript']
    # Cleaned-empty meeting segment falls back to Recording <id> (F1).
    assert name == f'Recording {rec.id}_2026-12-24_张三、李四_原文.md'
    assert payload['documents'][0]['content_md'].startswith(f"# {payload['title']}\n\n")


def test_filename_people_truncated_first_with_etc(ds_world, docs_env):
    names = [f'人物{i:02d}' for i in range(40)]
    rec = ds_world.recording(title='会议', participants=','.join(names))
    payload, _ = build_payload(rec)
    transcript = _filename_by_kind(payload)['transcript']
    summary = _filename_by_kind(payload)['summary']
    for name in (transcript, summary):
        assert len(name) <= docs.MAX_FILENAME_CHARS
        assert name.startswith('会议_2026-12-24_')
        assert name.endswith('_原文.md') or name.endswith('_摘要.md')
    body = transcript[len('会议_2026-12-24_'):-len('_原文.md')]
    assert body.endswith('等')
    kept = body[:-1].split('、')
    assert kept == names[:len(kept)], 'names stay whole, in order'
    assert 1 < len(kept) < len(names)
    # Stable output for the same input.
    assert build_payload(rec)[0]['documents'][0]['filename'] == transcript


def test_filename_very_long_title_drops_people_and_truncates_title(ds_world, docs_env):
    rec = ds_world.recording(title='甲' * 200, participants='张三,李四')
    payload, _ = build_payload(rec)
    name = _filename_by_kind(payload)['transcript']
    assert len(name) == docs.MAX_FILENAME_CHARS
    assert name.endswith('_2026-12-24_原文.md') or name.endswith('_原文.md')
    assert name.startswith('甲' * 10)
    assert '张三' not in name
    assert name.endswith('甲' * 20 + '_2026-12-24_原文.md')


def test_filename_long_title_compresses_people_before_title(ds_world, docs_env):
    names = [f'人物{i:02d}' for i in range(20)]
    rec = ds_world.recording(title='乙' * 120, participants=','.join(names))
    payload, _ = build_payload(rec)
    name = _filename_by_kind(payload)['transcript']
    assert len(name) <= docs.MAX_FILENAME_CHARS
    assert name.startswith('乙' * 120 + '_2026-12-24_')
    assert name.endswith('_原文.md')
    assert '等' in name


def test_filename_empty_people_has_no_extra_underscore(ds_world, docs_env):
    rec = ds_world.recording(participants=None)
    payload, _ = build_payload(rec)
    assert _filename_by_kind(payload)['transcript'] == '项目会议_2026-12-24_原文.md'
    assert _filename_by_kind(payload)['summary'] == '项目会议_2026-12-24_摘要.md'


# ---- Nothing to send, single document, size limit ----

@pytest.mark.parametrize('values', [
    dict(transcription=None, summary=None),
    dict(transcription='', summary='   '),
    dict(transcription=' \n\t ', summary=None),
    dict(transcription=None, summary=None, transcription_translation='只翻译稿不应发送'),
])
def test_no_content_returns_code(ds_world, docs_env, values):
    payload, error = build_payload(stub_recording(**values))
    assert payload is None
    assert error == 'delivery_sync_no_content'


def test_single_document_when_only_one_exists(ds_world, docs_env):
    only_transcript = stub_recording(summary=None)
    payload, error = build_payload(only_transcript)
    assert error is None
    assert [doc['kind'] for doc in payload['documents']] == ['transcript']
    assert _filename_by_kind(payload) == {
        'transcript': '测试会议_2026-12-24_张三、李四_原文.md'}
    only_summary = stub_recording(transcription='   ', summary='只有摘要')
    payload, error = build_payload(only_summary)
    assert error is None
    assert [doc['kind'] for doc in payload['documents']] == ['summary']
    assert _filename_by_kind(payload) == {
        'summary': '测试会议_2026-12-24_张三、李四_摘要.md'}
    assert '只有摘要' in payload['documents'][0]['content_md']


def test_document_over_one_mib_counts_utf8_bytes(ds_world, docs_env):
    # 350,000 CJK characters are ~1,050,000 UTF-8 bytes (over 1 MiB) although
    # the character count is under 1,048,576.
    big = stub_recording(transcription='中' * 350000, summary=None)
    payload, error = build_payload(big)
    assert payload is None
    assert error == 'delivery_sync_document_too_large'
    # A document just over the real byte limit.
    ascii_big = stub_recording(transcription='x' * (docs.MAX_DOCUMENT_BYTES + 100), summary=None)
    assert build_payload(ascii_big) == (None, 'delivery_sync_document_too_large')
    # Only the summary exceeding fails the whole recording.
    small_tx = stub_recording(summary='中' * 350000)
    assert build_payload(small_tx) == (None, 'delivery_sync_document_too_large')


def test_size_limit_boundary_with_small_limit(ds_world, docs_env, monkeypatch):
    sample, _ = build_payload(stub_recording(transcription='abc', summary=None))
    size = len(sample['documents'][0]['content_md'].encode('utf-8'))
    monkeypatch.setattr(docs, 'MAX_DOCUMENT_BYTES', size)
    ok_payload, error = build_payload(stub_recording(transcription='abc', summary=None))
    assert error is None and ok_payload is not None
    monkeypatch.setattr(docs, 'MAX_DOCUMENT_BYTES', size - 1)
    too_payload, error = build_payload(stub_recording(transcription='abc', summary=None))
    assert too_payload is None and error == 'delivery_sync_document_too_large'


# ---- Error / placeholder text is never sent as content (T01 supplement) ----

TRANSCRIPT_ERRORS = [
    'ERROR_JSON:{"error": "boom"}',
    'Transcription failed: upstream timeout',
    'Processing failed: ffmpeg error',
    'ASR processing failed: invalid key',
    'Audio extraction failed: corrupt file',
    'Upload/Processing failed: quota',
]


@pytest.mark.parametrize('text', TRANSCRIPT_ERRORS)
@pytest.mark.parametrize('wrap', [lambda t: t, lambda t: f'  \n{t}\n  '])
def test_transcription_error_text_is_not_sent(ds_world, docs_env, text, wrap):
    payload, error = build_payload(stub_recording(transcription=wrap(text), summary='正常摘要'))
    assert error is None
    assert [doc['kind'] for doc in payload['documents']] == ['summary']
    assert text not in payload['documents'][0]['content_md']
    assert '正常摘要' in payload['documents'][0]['content_md']


SUMMARY_PLACEHOLDERS = [
    '[Summary generation failed: quota exceeded]',
    '[Summary generation failed]',
    '[Summary skipped due to short transcription]',
    '[Summary skipped: disabled]',
    '[Summary not generated]',
    '[Summary not generated] (no model)',
]


@pytest.mark.parametrize('text', SUMMARY_PLACEHOLDERS)
@pytest.mark.parametrize('wrap', [lambda t: t, lambda t: f'  \n{t}\n  '])
def test_summary_placeholder_is_not_sent(ds_world, docs_env, text, wrap):
    payload, error = build_payload(stub_recording(transcription='正常原文', summary=wrap(text)))
    assert error is None
    assert [doc['kind'] for doc in payload['documents']] == ['transcript']
    assert 'Summary' not in payload['documents'][0]['content_md']
    assert '正常原文' in payload['documents'][0]['content_md']


def test_normal_transcript_and_failed_summary_sends_only_transcript(ds_world, docs_env):
    payload, error = build_payload(stub_recording(
        transcription='今天开会讨论了三件事。',
        summary='[Summary generation failed: model unavailable]'))
    assert error is None
    assert [doc['kind'] for doc in payload['documents']] == ['transcript']
    assert 'Summary generation failed' not in payload['documents'][0]['content_md']


def test_summary_mentioning_a_placeholder_in_the_middle_is_still_sent(ds_world, docs_env):
    summary = '正文提到 [Summary skipped] 作为示例，并不是占位。'
    payload, error = build_payload(stub_recording(transcription=None, summary=summary))
    assert error is None
    assert [doc['kind'] for doc in payload['documents']] == ['summary']
    assert summary in payload['documents'][0]['content_md']


@pytest.mark.parametrize('tx,summary', [
    ('ERROR_JSON:{"error": "x"}', '[Summary generation failed: x]'),
    ('Transcription failed: x', '[Summary skipped due to short transcription]'),
    ('Processing failed: x', '[Summary not generated]'),
    ('ASR processing failed: x', '[Summary generation failed]'),
    ('Audio extraction failed: x', '[Summary skipped]'),
    ('Upload/Processing failed: x', '[Summary not generated] (no model)'),
])
def test_both_error_or_placeholder_returns_no_content(ds_world, docs_env, tx, summary):
    payload, error = build_payload(stub_recording(transcription=tx, summary=summary))
    assert payload is None
    assert error == 'delivery_sync_no_content'
