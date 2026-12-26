"""Direct-to-storage delivery documents: switch, backend, key rules and writes.

The feature writes each recording's Markdown documents to the S3/OSS bucket
under ``recordings-docs/<date_dir>/<recording_uid>/<filename>``.  These tests
drive ``delivery_docs_storage`` with a fake boto3 client/backend: configuration
is only the enable switch, the backend is the same one OSS import uses, the key
is generated and validated by one function, writes call ``put_object`` with the
exact arguments, per-document failures stay isolated, oversized documents fail
without truncation and repeated sync overwrites while never deleting.
"""

import logging
from dataclasses import fields

import pytest
from types import SimpleNamespace

from src.services import delivery_docs_storage as storage
from src.services import oss_import
from src.services.delivery_docs_storage import (
    DOCS_ROOT, DocumentKeyError, document_key, load_config, storage_backend,
    write_documents,
)
from src.services.delivery_sync_documents import build_payload
from tests.delivery_sync_support import (
    BUCKET, FakeDocsBackend, docs_backend, ds_world, payload_for,
    point_storage_at, set_delivery_env,
)

UID = 'r1-20261224T060222123456Z'
VALID_FILENAME = '项目会议_2026-12-24_张三、李四_原文.md'
OLD_HTTP_ENV = ('DELIVERY_PLATFORM_BASE_URL', 'DELIVERY_PLATFORM_API_KEY',
                'DELIVERY_PLATFORM_API_KEY_FILE', 'DELIVERY_PLATFORM_TIMEOUT_SECONDS')


def _clear_delivery_env(monkeypatch):
    for name in ('DELIVERY_PLATFORM_ENABLED',) + OLD_HTTP_ENV:
        monkeypatch.delenv(name, raising=False)


# ---------------------------------------------------------------------------
# load_config: only DELIVERY_PLATFORM_ENABLED
# ---------------------------------------------------------------------------

def test_load_config_defaults_and_only_has_the_switch(monkeypatch):
    _clear_delivery_env(monkeypatch)
    config = load_config()
    assert config.enabled is False
    assert [field.name for field in fields(config)] == ['enabled']
    for old in ('base_url', 'api_key', 'timeout_seconds', 'config_error'):
        assert not hasattr(config, old)


def test_old_http_env_vars_are_ignored(monkeypatch):
    _clear_delivery_env(monkeypatch)
    monkeypatch.setenv('DELIVERY_PLATFORM_ENABLED', 'true')
    monkeypatch.setenv('DELIVERY_PLATFORM_BASE_URL', 'https://old.invalid')
    monkeypatch.setenv('DELIVERY_PLATFORM_API_KEY', 'old-key-not-real')
    monkeypatch.setenv('DELIVERY_PLATFORM_TIMEOUT_SECONDS', '5')
    config = load_config()
    assert config.enabled is True
    assert [field.name for field in fields(config)] == ['enabled']
    assert 'old-key-not-real' not in repr(config)


@pytest.mark.parametrize('raw,expected', [
    ('true', True), ('1', True), ('yes', True), ('on', True), (' TRUE ', True),
    ('false', False), ('0', False), ('', False), ('no', False), ('off', False),
    ('enabled', False),
])
def test_enabled_flag_parsing(monkeypatch, raw, expected):
    _clear_delivery_env(monkeypatch)
    monkeypatch.setenv('DELIVERY_PLATFORM_ENABLED', raw)
    assert load_config().enabled is expected


# ---------------------------------------------------------------------------
# storage_backend: same s3 + bucket path as OSS import
# ---------------------------------------------------------------------------

def test_storage_backend_uses_s3_with_bucket(monkeypatch):
    backend = FakeDocsBackend()
    point_storage_at(monkeypatch, backend)
    assert storage_backend() is backend


def test_storage_backend_matches_the_oss_import_path(monkeypatch):
    backend = FakeDocsBackend()
    point_storage_at(monkeypatch, backend)
    assert storage_backend() is backend
    assert oss_import._s3_backend() is backend


@pytest.mark.parametrize('service', [
    SimpleNamespace(s3=None),
    SimpleNamespace(s3=SimpleNamespace(bucket='')),
    SimpleNamespace(s3=SimpleNamespace(bucket=None)),
    SimpleNamespace(s3=SimpleNamespace()),
    SimpleNamespace(),
], ids=['no-s3', 'empty-bucket', 'none-bucket', 'no-bucket-attr', 'no-s3-attr'])
def test_storage_backend_is_none_when_unavailable(monkeypatch, service):
    monkeypatch.setattr('src.services.storage.get_storage_service', lambda: service)
    assert storage_backend() is None


# ---------------------------------------------------------------------------
# document_key: prefix, date_dir, uid, filename and byte limit
# ---------------------------------------------------------------------------

def test_document_key_exact_chinese_key_and_fixed_top_level_prefix(monkeypatch):
    monkeypatch.setenv('FILE_STORAGE_KEY_PREFIX', 'custom-prefix')
    key = document_key('2026-12-24', UID, VALID_FILENAME)
    assert key == f'recordings-docs/2026-12-24/{UID}/{VALID_FILENAME}'
    assert key.startswith(DOCS_ROOT)
    assert not key.startswith('recordings/')
    assert 'custom-prefix' not in key


@pytest.mark.parametrize('date_dir', ['2026-12-24', '2024-02-29', '2026-01-01'])
def test_valid_date_dirs(date_dir):
    assert document_key(date_dir, UID, 'a.md').startswith(f'{DOCS_ROOT}{date_dir}/')


@pytest.mark.parametrize('date_dir', [
    '2026-02-29', '2025-02-29', '2026-02-30', '2026-13-01', '2026-00-10',
    '2026-12-00', '2026-1-1', '26-12-24', '20261224', '2026-12-24/',
    '2026-12-24 ', '2026-12-24\n', '2026-12-24x', 'abcd-ef-gh', '2026-12-24/extra',
    '', None, 20261224, ['2026-12-24'],
])
def test_invalid_date_dirs_raise(date_dir):
    with pytest.raises(DocumentKeyError):
        document_key(date_dir, UID, 'a.md')


@pytest.mark.parametrize('uid', [
    UID, 'r1234567890-19700101T000000000000Z',
])
def test_valid_recording_uids(uid):
    assert document_key('2026-12-24', uid, 'a.md').startswith(f'{DOCS_ROOT}2026-12-24/{uid}/')


@pytest.mark.parametrize('uid', [
    '', 'r-20261224T060222123456Z', '1-20261224T060222123456Z',
    'r1-20261224T06022212345Z', 'r1-20261224T0602221234567Z',
    'r1-20261224T060222123456', 'r1-20261224t060222123456Z',
    'r1-20261224T060222123456z', 'r1-2026122T060222123456Z',
    'r1-20261224T060222123456ZZ', f' {UID}', f'{UID} ', f'{UID}\n',
    'rX-20261224T060222123456Z', None, 1,
])
def test_invalid_recording_uids_raise(uid):
    with pytest.raises(DocumentKeyError):
        document_key('2026-12-24', uid, 'a.md')


@pytest.mark.parametrize('filename', [
    VALID_FILENAME, 'a.md', 'a' * 252 + '.md',
])
def test_valid_filenames(filename):
    assert document_key('2026-12-24', UID, filename).endswith(f'/{filename}')


@pytest.mark.parametrize('filename', [
    '', '.md', 'a', 'a.txt', 'a.MD', 'a.md.bak', '/a.md', 'a/b.md',
    'a\\b.md', '..\\a.md', 'a\x00.md', 'a\x1f.md', 'a\nb.md', 'a\tb.md',
    'a\x7f.md', 'a' * 253 + '.md', None, 123, ['a.md'],
])
def test_invalid_filenames_raise(filename):
    with pytest.raises(DocumentKeyError):
        document_key('2026-12-24', UID, filename)


def test_key_utf8_byte_limit_is_1023():
    prefix = f'{DOCS_ROOT}2026-12-24/{UID}/'
    budget = storage.MAX_KEY_BYTES - len(prefix)
    emoji = '😀'
    count = (budget - len('.md')) // len(emoji.encode('utf-8'))
    name = emoji * count + '.md'
    assert len(name) <= storage.MAX_FILENAME_CHARS
    key = document_key('2026-12-24', UID, name)
    assert len(key.encode('utf-8')) <= storage.MAX_KEY_BYTES
    too_long = emoji * (count + 1) + '.md'
    assert len(too_long) <= storage.MAX_FILENAME_CHARS
    with pytest.raises(DocumentKeyError):
        document_key('2026-12-24', UID, too_long)


def test_key_error_message_does_not_echo_inputs():
    bad_name = '秘密/文件名.md'
    with pytest.raises(DocumentKeyError) as excinfo:
        document_key('2026-12-24', UID, bad_name)
    assert '秘密' not in str(excinfo.value)
    assert bad_name not in str(excinfo.value)


def test_generated_transcript_and_summary_keys_are_distinct_and_valid(ds_world, monkeypatch):
    set_delivery_env(monkeypatch, enabled=True)
    recording = ds_world.recording()
    payload, error = build_payload(recording)
    assert error is None
    documents = payload['documents']
    assert len(documents) == 2
    assert documents[0]['kind'] == 'transcript' and documents[1]['kind'] == 'summary'
    assert documents[0]['filename'] != documents[1]['filename']
    keys = [document_key(payload['date_dir'], payload['recording_uid'], doc['filename'])
            for doc in documents]
    assert len(set(keys)) == 2
    for key in keys:
        assert key.startswith(f'{DOCS_ROOT}{payload["date_dir"]}/{payload["recording_uid"]}/')


# ---------------------------------------------------------------------------
# write_documents: put_object arguments, overwrite, isolation, size, failures
# ---------------------------------------------------------------------------

def test_put_object_arguments_utf8_body_and_result_shape(docs_backend):
    payload = payload_for()
    documents, code = write_documents(payload, docs_backend)
    assert code is None
    assert documents == [
        {'kind': 'transcript', 'status': 'saved'},
        {'kind': 'summary', 'status': 'saved'},
    ]
    assert len(docs_backend.client.calls) == 2
    for call, doc in zip(docs_backend.client.calls, payload['documents']):
        expected_key = (f'{DOCS_ROOT}{payload["date_dir"]}/'
                        f'{payload["recording_uid"]}/{doc["filename"]}')
        assert set(call) == {'Bucket', 'Key', 'Body', 'ContentType'}
        assert call['Bucket'] == BUCKET
        assert call['Key'] == expected_key
        assert call['Key'].startswith('recordings-docs/')
        assert not call['Key'].startswith('recordings/')
        assert call['ContentType'] == 'text/markdown; charset=utf-8'
        assert isinstance(call['Body'], bytes)
        assert call['Body'] == doc['content_md'].encode('utf-8')
        assert docs_backend.client.objects[expected_key] == call['Body']
        assert 'ACL' not in call and 'ContentEncoding' not in call
    assert docs_backend.client.delete_calls == []


def test_repeated_sync_overwrites_the_same_key(docs_backend):
    payload = payload_for()
    assert write_documents(payload, docs_backend)[1] is None
    keys = set(docs_backend.client.keys())
    assert len(keys) == 2
    updated = '# 测试会议\n\n更新后的正文\n'
    payload['documents'][0]['content_md'] = updated
    documents, code = write_documents(payload, docs_backend)
    assert code is None and all(doc['status'] == 'saved' for doc in documents)
    assert set(docs_backend.client.keys()) == keys
    assert len(docs_backend.client.calls) == 4
    transcript_key = docs_backend.client.calls[0]['Key']
    assert docs_backend.client.objects[transcript_key] == updated.encode('utf-8')
    assert docs_backend.client.delete_calls == []


def test_rename_keeps_old_objects_and_never_deletes(docs_backend):
    old = payload_for(title='旧标题')
    new = payload_for(title='新标题')
    assert write_documents(old, docs_backend)[1] is None
    old_keys = set(docs_backend.client.keys())
    assert write_documents(new, docs_backend)[1] is None
    all_keys = set(docs_backend.client.keys())
    assert old_keys < all_keys and len(all_keys) == 4
    assert all(key.startswith(DOCS_ROOT) for key in all_keys)
    assert not any(key.startswith('recordings/') for key in all_keys)
    assert docs_backend.client.delete_calls == []


@pytest.mark.parametrize('size,saved', [
    (1_048_576, True),
    (1_048_577, False),
])
def test_document_size_limit_boundary_per_document(docs_backend, size, saved):
    payload = payload_for(kinds=('summary',))
    payload['documents'][0]['content_md'] = 'x' * size
    documents, code = write_documents(payload, docs_backend)
    expected = 'saved' if saved else 'failed'
    assert documents == [{'kind': 'summary', 'status': expected}]
    assert (code is None) is saved
    if saved:
        assert len(docs_backend.client.calls) == 1
        assert len(docs_backend.client.objects[docs_backend.client.calls[0]['Key']]) == size
    else:
        assert docs_backend.client.calls == []


def test_oversized_document_is_not_truncated_and_other_is_still_saved(docs_backend):
    payload = payload_for()
    payload['documents'][1]['content_md'] = '中' * 349_526  # 1,048,578 UTF-8 bytes
    documents, code = write_documents(payload, docs_backend)
    assert documents == [
        {'kind': 'transcript', 'status': 'saved'},
        {'kind': 'summary', 'status': 'failed'},
    ]
    assert code == 'delivery_sync_document_failed'
    assert len(docs_backend.client.calls) == 1
    call = docs_backend.client.calls[0]
    assert call['Key'].endswith('_原文.md')
    assert call['Body'] == payload['documents'][0]['content_md'].encode('utf-8')
    assert not any(key.endswith('_摘要.md') for key in docs_backend.client.keys())


@pytest.mark.parametrize('fail_suffix,statuses', [
    ('_摘要.md', ['saved', 'failed']),
    ('_原文.md', ['failed', 'saved']),
])
def test_put_exception_only_affects_its_document(docs_backend, fail_suffix, statuses):
    payload = payload_for()
    docs_backend.client.fail = (
        lambda **kwargs: RuntimeError('secret-storage-error-text')
        if kwargs['Key'].endswith(fail_suffix) else None)
    documents, code = write_documents(payload, docs_backend)
    assert [doc['status'] for doc in documents] == statuses
    assert code == 'delivery_sync_document_failed'
    assert len(docs_backend.client.calls) == 2
    saved = list(docs_backend.client.keys())
    assert len(saved) == 1 and not saved[0].endswith(fail_suffix)


@pytest.mark.parametrize('change', [
    {'filename': 'bad/name.md'},
    {'filename': ''},
    {'content_md': ''},
    {'content_md': '   '},
    {'content_md': None},
    {'kind': 'translation'},
])
def test_invalid_document_fails_without_write_and_other_is_saved(docs_backend, change):
    payload = payload_for()
    payload['documents'][0].update(change)
    documents, code = write_documents(payload, docs_backend)
    assert documents[0]['status'] == 'failed'
    assert documents[1]['status'] == 'saved'
    assert code == 'delivery_sync_document_failed'
    assert len(docs_backend.client.calls) == 1
    assert docs_backend.client.calls[0]['Key'].endswith('_摘要.md')


@pytest.mark.parametrize('field,value', [
    ('date_dir', '2026-02-30'),
    ('recording_uid', 'bad-uid'),
])
def test_invalid_payload_identity_fails_every_document_without_writes(docs_backend, field, value):
    payload = payload_for()
    payload[field] = value
    documents, code = write_documents(payload, docs_backend)
    assert documents == [
        {'kind': 'transcript', 'status': 'failed'},
        {'kind': 'summary', 'status': 'failed'},
    ]
    assert code == 'delivery_sync_document_failed'
    assert docs_backend.client.calls == []


def test_duplicate_filenames_fail_both_documents_without_writes(docs_backend):
    payload = payload_for()
    payload['documents'][1]['filename'] = payload['documents'][0]['filename']
    documents, code = write_documents(payload, docs_backend)
    assert [doc['status'] for doc in documents] == ['failed', 'failed']
    assert code == 'delivery_sync_document_failed'
    assert docs_backend.client.calls == []


def test_key_over_byte_limit_fails_without_write(docs_backend):
    payload = payload_for(kinds=('transcript',))
    payload['documents'][0]['filename'] = '😀' * 242 + '.md'
    documents, code = write_documents(payload, docs_backend)
    assert documents == [{'kind': 'transcript', 'status': 'failed'}]
    assert code == 'delivery_sync_document_failed'
    assert docs_backend.client.calls == []


def test_malformed_payload_shapes(docs_backend):
    assert write_documents({'documents': 'nope'}, docs_backend) == (
        [], 'delivery_sync_document_failed')
    assert write_documents({'documents': []}, docs_backend) == ([], None)
    assert write_documents({'documents': [None]}, docs_backend) == (
        [{'kind': None, 'status': 'failed'}], 'delivery_sync_document_failed')
    assert docs_backend.client.calls == []


def test_client_creation_failure_fails_all_documents_without_leaking(caplog):
    backend = FakeDocsBackend(client_error=RuntimeError('secret-endpoint-text'))
    payload = payload_for()
    caplog.set_level(logging.DEBUG)
    documents, code = write_documents(payload, backend)
    assert documents == [
        {'kind': 'transcript', 'status': 'failed'},
        {'kind': 'summary', 'status': 'failed'},
    ]
    assert code == 'delivery_sync_document_failed'
    assert backend.get_client_calls == 1
    assert backend.client.calls == []
    assert 'RuntimeError' in caplog.text
    for secret in ('secret-endpoint-text', payload['documents'][0]['filename'],
                   'recordings-docs/', BUCKET):
        assert secret not in caplog.text
