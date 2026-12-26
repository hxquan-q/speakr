"""Storage write logs never leak file names, keys, bodies or bucket details.

The write path may log only the recording id, document kind, exception class
name and (for boto3 ``ClientError``) the OSS error code plus HTTP status code.
Success logs carry nothing sensitive; validation and exception logs omit the
file name, object key, document text, bucket, message and request id.
"""

import logging

import pytest
from botocore.exceptions import ClientError

from src.services.delivery_docs_storage import write_documents
from src.services.delivery_sync import sync_recordings
from tests.delivery_sync_support import (
    BUCKET, docs_backend, ds_world, payload_for, set_delivery_env,
)

SECRET_CONTENT = 'SECRET-DOCUMENT-BODY-not-in-logs'
SECRET_FILENAME = '秘密文件名_2026-12-24_张三、李四_原文.md'
SECRET_EXCEPTION = 'SECRET-EXCEPTION-TEXT-not-in-logs'


def test_write_logs_never_expose_filename_key_content_bucket_or_exception_text(
        docs_backend, caplog):
    caplog.set_level(logging.DEBUG)
    payload = payload_for()
    payload['documents'][0]['filename'] = SECRET_FILENAME
    payload['documents'][0]['content_md'] = SECRET_CONTENT
    key = (f'recordings-docs/{payload["date_dir"]}/'
           f'{payload["recording_uid"]}/{SECRET_FILENAME}')

    assert write_documents(payload, docs_backend)[1] is None
    # Make HEAD unavailable so the same content is written again (the fallback
    # path) and the put failure is logged.
    docs_backend.client.head_enabled = False
    docs_backend.client.fail = lambda **kwargs: RuntimeError(SECRET_EXCEPTION)
    assert write_documents(payload, docs_backend)[1] == 'delivery_sync_document_failed'
    # A validation failure (invalid file name) is logged without echoing it.
    bad = payload_for()
    bad['documents'][0]['filename'] = '秘密/坏文件名.md'
    assert write_documents(bad, docs_backend)[1] == 'delivery_sync_document_failed'

    text = caplog.text
    assert 'RuntimeError' in text
    for secret in (SECRET_FILENAME, key, SECRET_CONTENT, SECRET_EXCEPTION, BUCKET,
                   'recordings-docs/', '秘密/坏文件名.md', '坏文件名'):
        assert secret not in text, secret


def test_sync_logs_never_expose_title_participants_content_or_keys(
        docs_backend, ds_world, caplog):
    caplog.set_level(logging.DEBUG)
    w = ds_world
    secret_title = '秘密标题-不回日志'
    secret_people = '张三秘密,李四'
    secret_text = '秘密正文-不回日志'
    rec_ok = w.recording(title=secret_title, participants=secret_people,
                         transcription=secret_text, summary='秘密摘要-不回日志')
    rec_fail = w.recording(title=secret_title)
    docs_backend.client.fail = (
        lambda **kwargs: RuntimeError(SECRET_EXCEPTION)
        if f'r{rec_fail.id}-' in kwargs['Key'] else None)

    results, error = sync_recordings(w.admin, [rec_ok.id, rec_fail.id])
    assert error is None
    assert [result['ok'] for result in results] == [True, False]
    text = caplog.text
    assert 'RuntimeError' in text
    for secret in (secret_title, secret_people, secret_text, '秘密摘要-不回日志',
                   SECRET_EXCEPTION, BUCKET, 'recordings-docs/', '2026-12-24'):
        assert secret not in text, secret


def test_client_error_log_has_only_oss_code_and_http_status(docs_backend, caplog):
    error = ClientError({
        'Error': {'Code': 'AccessDenied', 'Message': 'secret-denied-message'},
        'ResponseMetadata': {
            'HTTPStatusCode': 403,
            'RequestId': 'secret-request-id',
            'HostId': 'secret-host-id',
            'HTTPHeaders': {'x-amz-request-id': 'secret-request-id'},
        },
    }, 'PutObject')
    payload = payload_for()
    docs_backend.client.fail = lambda **kwargs: error
    caplog.set_level(logging.DEBUG)

    documents, code = write_documents(payload, docs_backend)
    assert code == 'delivery_sync_document_failed'
    assert [doc['status'] for doc in documents] == ['failed', 'failed']
    text = caplog.text
    assert 'AccessDenied' in text, 'the OSS error code must be logged'
    assert '403' in text, 'the HTTP status code must be logged'
    for secret in (BUCKET, 'secret-denied-message', 'secret-request-id',
                   'secret-host-id', 'recordings-docs/', '2026-12-24',
                   payload['documents'][0]['filename'], '正文 transcript',
                   'https://', 'http://'):
        assert secret not in text, secret


@pytest.mark.parametrize('bad_code', [
    'AccessDenied\nINJECTED-LOG-LINE',
    'A' * 65,
    'Access Denied',
])
def test_client_error_with_invalid_code_never_echoes_it(docs_backend, caplog, bad_code):
    """Only an Error.Code matching [A-Za-z0-9._-]{1,64} may be logged."""
    error = ClientError({
        'Error': {'Code': bad_code, 'Message': 'secret-denied-message'},
        'ResponseMetadata': {
            'HTTPStatusCode': 403,
            'RequestId': 'secret-request-id',
        },
    }, 'PutObject')
    payload = payload_for(kinds=('transcript',))
    docs_backend.client.fail = lambda **kwargs: error
    caplog.set_level(logging.DEBUG)

    documents, code = write_documents(payload, docs_backend)
    assert code == 'delivery_sync_document_failed'
    assert [doc['status'] for doc in documents] == ['failed']
    text = caplog.text
    assert bad_code not in text
    assert 'INJECTED-LOG-LINE' not in text
    failure_records = [r.getMessage() for r in caplog.records
                       if r.name == 'src.services.delivery_docs_storage']
    assert failure_records == [
        'Delivery document write failed: recording 1, kind transcript, '
        'ClientError, http_status=403']
    for secret in (BUCKET, 'recordings-docs/', 'secret-denied-message', 'secret-request-id',
                   payload['documents'][0]['filename'], '正文 transcript',
                   'https://', 'http://'):
        assert secret not in text, secret


@pytest.mark.parametrize('response, expected_suffix', [
    ({'Error': {'Code': 'AccessDenied', 'Message': 'secret-denied-message'}},
     ', ClientError, error_code=AccessDenied'),
    ({'Error': {'Code': {'bad': 'shape'}, 'Message': 'secret-denied-message'}},
     ', ClientError'),
    ({}, ', ClientError'),
])
def test_client_error_without_response_metadata_logs_only_safe_fields(
        docs_backend, caplog, response, expected_suffix):
    """A missing ResponseMetadata must not raise; only safe fields are logged."""
    error = ClientError(response, 'PutObject')
    payload = payload_for(kinds=('transcript',))
    docs_backend.client.fail = lambda **kwargs: error
    caplog.set_level(logging.DEBUG)

    documents, code = write_documents(payload, docs_backend)
    assert code == 'delivery_sync_document_failed'
    assert [doc['status'] for doc in documents] == ['failed']
    failure_records = [r.getMessage() for r in caplog.records
                       if r.name == 'src.services.delivery_docs_storage']
    assert failure_records == [
        'Delivery document write failed: recording 1, kind transcript'
        + expected_suffix]
    text = caplog.text
    assert 'http_status' not in text
    for secret in (BUCKET, 'recordings-docs/', 'secret-denied-message',
                   payload['documents'][0]['filename'], '正文 transcript',
                   'https://', 'http://'):
        assert secret not in text, secret


def test_successful_write_emits_no_sensitive_log_records(docs_backend, caplog):
    caplog.set_level(logging.DEBUG)
    payload = payload_for()
    payload['documents'][0]['filename'] = SECRET_FILENAME
    payload['documents'][0]['content_md'] = SECRET_CONTENT
    assert write_documents(payload, docs_backend)[1] is None
    assert SECRET_FILENAME not in caplog.text
    assert SECRET_CONTENT not in caplog.text
    assert BUCKET not in caplog.text
