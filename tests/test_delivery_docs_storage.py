"""Direct-to-storage delivery documents: switch, backend, key rules and writes.

The feature writes each recording's Markdown documents to the S3/OSS bucket
under ``recordings-docs/<date_dir>/<recording_uid>/<filename>``.  These tests
drive ``delivery_docs_storage`` with a fake boto3 client/backend: configuration
is only the enable switch, the backend is the same one OSS import uses, the key
is generated and validated by one function, writes call ``put_object`` with the
exact arguments, per-document failures stay isolated, oversized documents fail
without truncation and repeated sync overwrites while never deleting.
"""

import hashlib
import logging
from dataclasses import fields

import pytest
from botocore.exceptions import ClientError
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
    assert [(call['Bucket'], call['Key']) for call in docs_backend.client.head_calls] == [
        (call['Bucket'], call['Key']) for call in docs_backend.client.calls]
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


def test_repeated_identical_sync_is_unchanged_without_put(docs_backend):
    payload = payload_for()
    assert write_documents(payload, docs_backend) == (
        [{'kind': 'transcript', 'status': 'saved'},
         {'kind': 'summary', 'status': 'saved'}], None)
    keys = set(docs_backend.client.keys())
    assert len(docs_backend.client.calls) == 2
    assert len(docs_backend.client.head_calls) == 2

    documents, code = write_documents(payload, docs_backend)
    assert code is None
    assert documents == [
        {'kind': 'transcript', 'status': 'unchanged'},
        {'kind': 'summary', 'status': 'unchanged'},
    ]
    # Only HEAD was sent for each document; the stored objects are untouched.
    assert len(docs_backend.client.calls) == 2
    assert len(docs_backend.client.head_calls) == 4
    assert set(docs_backend.client.keys()) == keys
    assert docs_backend.client.delete_calls == []


def test_repeated_sync_overwrites_the_changed_document_and_skips_the_rest(docs_backend):
    payload = payload_for()
    assert write_documents(payload, docs_backend)[1] is None
    keys = docs_backend.client.keys()
    transcript_key = next(key for key in keys if key.endswith('_原文.md'))
    summary_key = next(key for key in keys if key.endswith('_摘要.md'))
    summary_before = docs_backend.client.objects[summary_key]

    updated = '# 测试会议\n\n更新后的正文\n'
    payload['documents'][0]['content_md'] = updated
    documents, code = write_documents(payload, docs_backend)
    assert code is None
    assert documents == [
        {'kind': 'transcript', 'status': 'saved'},
        {'kind': 'summary', 'status': 'unchanged'},
    ]
    assert len(docs_backend.client.calls) == 3
    assert docs_backend.client.calls[2]['Key'] == transcript_key
    assert docs_backend.client.objects[transcript_key] == updated.encode('utf-8')
    assert docs_backend.client.objects[summary_key] == summary_before
    assert set(docs_backend.client.keys()) == set(keys)
    assert docs_backend.client.delete_calls == []


def test_same_size_different_etag_is_saved_and_overwritten(docs_backend):
    payload = payload_for(kinds=('transcript',))
    assert write_documents(payload, docs_backend)[1] is None
    key = docs_backend.client.calls[0]['Key']
    original = payload['documents'][0]['content_md']
    updated = original.replace('正文', '修改')
    assert updated != original
    assert len(updated.encode('utf-8')) == len(original.encode('utf-8'))
    payload['documents'][0]['content_md'] = updated

    documents, code = write_documents(payload, docs_backend)
    assert code is None
    assert documents == [{'kind': 'transcript', 'status': 'saved'}]
    assert len(docs_backend.client.calls) == 2
    assert docs_backend.client.objects[key] == updated.encode('utf-8')


def test_different_size_content_is_saved_and_overwritten(docs_backend):
    payload = payload_for(kinds=('transcript',))
    assert write_documents(payload, docs_backend)[1] is None
    key = docs_backend.client.calls[0]['Key']
    original = payload['documents'][0]['content_md']
    updated = original + '追加一段更长的正文\n'
    payload['documents'][0]['content_md'] = updated

    documents, code = write_documents(payload, docs_backend)
    assert code is None
    assert documents == [{'kind': 'transcript', 'status': 'saved'}]
    assert len(docs_backend.client.calls) == 2
    assert docs_backend.client.objects[key] == updated.encode('utf-8')


def test_missing_key_head_404_falls_back_to_put(docs_backend):
    payload = payload_for(kinds=('transcript',))
    documents, code = write_documents(payload, docs_backend)
    assert code is None
    assert documents == [{'kind': 'transcript', 'status': 'saved'}]
    assert len(docs_backend.client.head_calls) == 1
    assert len(docs_backend.client.calls) == 1


def test_missing_or_non_callable_head_falls_back_to_put(docs_backend):
    payload = payload_for(kinds=('transcript',))
    docs_backend.client.head_object = None
    documents, code = write_documents(payload, docs_backend)
    assert code is None
    assert documents == [{'kind': 'transcript', 'status': 'saved'}]
    assert len(docs_backend.client.calls) == 1

    calls = []

    def put_object(**kwargs):
        calls.append(kwargs)
        return {'ETag': '"fake-etag"'}

    client = SimpleNamespace(put_object=put_object)
    backend = FakeDocsBackend(client=client)
    payload = payload_for(kinds=('transcript',))
    documents, code = write_documents(payload, backend)
    assert code is None
    assert documents == [{'kind': 'transcript', 'status': 'saved'}]
    assert len(calls) == 1


@pytest.mark.parametrize('head_error', [
    pytest.param(ClientError(
        {'Error': {'Code': '404', 'Message': 'Not Found'},
         'ResponseMetadata': {'HTTPStatusCode': 404}}, 'HeadObject'), id='404-client-error'),
    pytest.param(ClientError(
        {'Error': {'Code': 'AccessDenied', 'Message': 'secret-head-denied'},
         'ResponseMetadata': {'HTTPStatusCode': 403}}, 'HeadObject'), id='403-access-denied'),
    pytest.param(RuntimeError('secret-head-error'), id='runtime-error'),
    pytest.param(TimeoutError('secret-head-timeout'), id='timeout'),
], ids=['404-client-error', '403-access-denied', 'runtime-error', 'timeout'])
def test_head_exception_falls_back_to_put_and_is_not_logged(docs_backend, caplog, head_error):
    caplog.set_level(logging.DEBUG)
    docs_backend.client.head_error = head_error
    payload = payload_for(kinds=('transcript',))
    documents, code = write_documents(payload, docs_backend)
    assert code is None
    assert documents == [{'kind': 'transcript', 'status': 'saved'}]
    assert len(docs_backend.client.calls) == 1
    records = [r.getMessage() for r in caplog.records
               if r.name == 'src.services.delivery_docs_storage']
    assert records == []
    assert 'secret-head' not in caplog.text


@pytest.mark.parametrize('response', [
    pytest.param(None, id='none'),
    pytest.param([], id='list'),
    pytest.param('nope', id='str'),
    pytest.param(42, id='int'),
])
def test_non_dict_head_response_falls_back_to_put(docs_backend, response):
    docs_backend.client.head_response = response
    payload = payload_for(kinds=('transcript',))
    documents, code = write_documents(payload, docs_backend)
    assert code is None
    assert documents == [{'kind': 'transcript', 'status': 'saved'}]
    assert len(docs_backend.client.calls) == 1


def _wrong_head_meta(kind, body):
    digest = hashlib.md5(body).hexdigest()
    return {
        'length-smaller': {'ContentLength': len(body) - 1, 'ETag': f'"{digest}"'},
        'length-bigger': {'ContentLength': len(body) + 1, 'ETag': f'"{digest}"'},
        'etag-mismatch': {
            'ContentLength': len(body),
            'ETag': f'"{hashlib.md5(b"other").hexdigest()}"'},
        'length-bool': {'ContentLength': True, 'ETag': f'"{digest}"'},
        'length-str': {'ContentLength': str(len(body)), 'ETag': f'"{digest}"'},
        'etag-none': {'ContentLength': len(body), 'ETag': None},
        'etag-int': {'ContentLength': len(body), 'ETag': 123},
        'length-missing': {'ETag': f'"{digest}"'},
        'empty': {},
    }[kind]


@pytest.mark.parametrize('kind', [
    'length-smaller', 'length-bigger', 'etag-mismatch', 'length-bool',
    'length-str', 'etag-none', 'etag-int', 'length-missing', 'empty',
])
def test_head_metadata_mismatch_or_malformed_falls_back_to_put(docs_backend, kind):
    payload = payload_for(kinds=('transcript',))
    body = payload['documents'][0]['content_md'].encode('utf-8')
    docs_backend.client.head_response = _wrong_head_meta(kind, body)
    documents, code = write_documents(payload, docs_backend)
    assert code is None
    assert documents == [{'kind': 'transcript', 'status': 'saved'}]
    assert len(docs_backend.client.calls) == 1
    assert docs_backend.client.objects[docs_backend.client.calls[0]['Key']] == body


@pytest.mark.parametrize('etag_format', [
    'quoted', 'quoted-upper', 'unquoted', 'unquoted-upper',
])
def test_etag_quotes_and_case_are_ignored(docs_backend, etag_format):
    payload = payload_for(kinds=('transcript',))
    assert write_documents(payload, docs_backend)[1] is None
    body = payload['documents'][0]['content_md'].encode('utf-8')
    digest = hashlib.md5(body).hexdigest()
    etag = {
        'quoted': f'"{digest}"',
        'quoted-upper': f'"{digest.upper()}"',
        'unquoted': digest,
        'unquoted-upper': digest.upper(),
    }[etag_format]
    docs_backend.client.head_response = {'ContentLength': len(body), 'ETag': etag}

    documents, code = write_documents(payload, docs_backend)
    assert code is None
    assert documents == [{'kind': 'transcript', 'status': 'unchanged'}]
    assert len(docs_backend.client.calls) == 1


def test_failed_write_with_unchanged_other_still_returns_document_failed(docs_backend):
    payload = payload_for()
    assert write_documents(payload, docs_backend)[1] is None
    payload['documents'][1]['content_md'] = '# 测试会议\n\n改过的摘要\n'
    docs_backend.client.fail = (
        lambda **kwargs: OSError('storage boom')
        if kwargs['Key'].endswith('_摘要.md') else None)
    documents, code = write_documents(payload, docs_backend)
    assert documents == [
        {'kind': 'transcript', 'status': 'unchanged'},
        {'kind': 'summary', 'status': 'failed'},
    ]
    assert code == 'delivery_sync_document_failed'
    assert len(docs_backend.client.calls) == 3
    assert docs_backend.client.calls[-1]['Key'].endswith('_摘要.md')


def test_duplicate_filenames_fail_even_when_head_would_match(docs_backend):
    payload = payload_for()
    assert write_documents(payload, docs_backend)[1] is None
    head_calls = len(docs_backend.client.head_calls)
    puts = len(docs_backend.client.calls)
    payload['documents'][1]['filename'] = payload['documents'][0]['filename']
    payload['documents'][1]['content_md'] = payload['documents'][0]['content_md']
    documents, code = write_documents(payload, docs_backend)
    assert documents == [
        {'kind': 'transcript', 'status': 'failed'},
        {'kind': 'summary', 'status': 'failed'},
    ]
    assert code == 'delivery_sync_document_failed'
    assert len(docs_backend.client.head_calls) == head_calls
    assert len(docs_backend.client.calls) == puts


def test_oversized_document_fails_even_when_head_would_match(docs_backend):
    payload = payload_for(kinds=('summary',))
    big = 'x' * (storage.MAX_DOCUMENT_BYTES + 1)
    payload['documents'][0]['content_md'] = big
    key = document_key(payload['date_dir'], payload['recording_uid'],
                       payload['documents'][0]['filename'])
    docs_backend.client.objects[key] = big.encode('utf-8')
    documents, code = write_documents(payload, docs_backend)
    assert documents == [{'kind': 'summary', 'status': 'failed'}]
    assert code == 'delivery_sync_document_failed'
    assert docs_backend.client.head_calls == []
    assert docs_backend.client.calls == []


@pytest.mark.parametrize('mutation', [
    pytest.param({'filename': 'bad/name.md'}, id='bad-filename'),
    pytest.param({'date_dir': '2026-02-30'}, id='bad-date-dir'),
    pytest.param({'content_md': '   '}, id='blank-content'),
    pytest.param({'kind': 'translation'}, id='bad-kind'),
])
def test_validation_failures_never_reach_head(docs_backend, mutation):
    payload = payload_for(kinds=('transcript',))
    if 'date_dir' in mutation:
        payload.update(mutation)
    else:
        payload['documents'][0].update(mutation)
    documents, code = write_documents(payload, docs_backend)
    assert [doc['status'] for doc in documents] == ['failed']
    assert code == 'delivery_sync_document_failed'
    assert docs_backend.client.head_calls == []
    assert docs_backend.client.calls == []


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
    assert docs_backend.client.head_calls == []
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
