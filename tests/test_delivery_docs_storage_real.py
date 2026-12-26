"""Real boto3/botocore put_object request for a Chinese document file name.

Only the network layer is intercepted: the real ``S3StorageBackend`` builds a
real ``boto3`` S3 client against an OSS-style fake ``https://oss-test.aliyuncs.com``
endpoint and ``URLLib3Session.send`` captures the prepared request instead of
opening a socket.  That endpoint takes the same ``_is_aliyun_oss_endpoint``
branch as production OSS (``request_checksum_calculation='when_required'`` and
virtual-host addressing, so the bucket is in the host and the key is the
path).  The URL path, ``Content-Type``, raw UTF-8 body and the absence of
``aws-chunked`` framing are asserted.
"""

import re
import socket
from urllib.parse import quote, unquote, urlsplit

from botocore.awsrequest import AWSResponse, HeadersDict
from botocore.httpsession import URLLib3Session

from src.services.delivery_docs_storage import DOCS_ROOT, write_documents
from src.services.storage.s3 import S3StorageBackend, _is_aliyun_oss_endpoint
from tests.delivery_sync_support import BUCKET, payload_for

ENDPOINT_URL = 'https://oss-test.aliyuncs.com'


class _RawResponse:
    def stream(self, **kwargs):
        return iter([b''])


def test_real_boto3_put_request_path_content_type_utf8_body_and_no_aws_chunked(monkeypatch):
    captured = []

    def fake_send(session, request):
        body = request.body
        if hasattr(body, 'read'):
            body = body.read()
        if not isinstance(body, (bytes, bytearray)):
            body = b''.join(body)
        headers = {}
        for name, value in request.headers.items():
            if isinstance(value, bytes):
                value = value.decode('latin-1')
            headers[name.lower()] = value
        captured.append({'method': request.method, 'url': request.url,
                         'headers': headers, 'body': bytes(body)})
        return AWSResponse(url=request.url, status_code=200,
                           headers=HeadersDict({'ETag': '"fake-etag"',
                                                'Content-Length': '0'}),
                           raw=_RawResponse())

    def no_real_network(*args, **kwargs):
        raise AssertionError('real network/DNS must not be attempted')

    monkeypatch.setattr(URLLib3Session, 'send', fake_send)
    monkeypatch.setattr(socket, 'getaddrinfo', no_real_network)
    monkeypatch.setattr(socket, 'create_connection', no_real_network)

    # Same branch as the production OSS endpoint (aliyuncs.com).
    assert _is_aliyun_oss_endpoint(ENDPOINT_URL)
    backend = S3StorageBackend(
        bucket=BUCKET, region='us-east-1', endpoint_url=ENDPOINT_URL,
        access_key_id='fake-access-key', secret_access_key='fake-secret-key',
        use_path_style=False, verify_ssl=False)
    payload = payload_for()
    documents, code = write_documents(payload, backend)

    assert code is None
    assert [doc['status'] for doc in documents] == ['saved', 'saved']
    assert len(captured) == 2
    virtual_host = f'{BUCKET}.oss-test.aliyuncs.com'
    for request, document in zip(captured, payload['documents']):
        key = (f'{DOCS_ROOT}{payload["date_dir"]}/'
               f'{payload["recording_uid"]}/{document["filename"]}')
        assert request['method'] == 'PUT'
        parts = urlsplit(request['url'])
        assert parts.scheme == 'https'
        # Virtual-host addressing: the bucket is in the host, not the path.
        assert parts.hostname == virtual_host
        expected_path = '/' + quote(key, safe='/')
        assert parts.path == expected_path
        assert unquote(parts.path) == '/' + key
        assert request['url'] == f'https://{virtual_host}{expected_path}'
        assert quote('测试会议', safe='') in parts.path  # Chinese is percent-encoded
        assert '测试会议' not in parts.path

        headers = request['headers']
        assert headers.get('content-type') == 'text/markdown; charset=utf-8'
        assert 'x-amz-acl' not in headers
        # No chunked/streaming upload framing.
        assert 'aws-chunked' not in headers.get('content-encoding', '').lower()
        assert 'aws-chunked' not in parts.path.lower()
        assert 'STREAMING-' not in headers.get('x-amz-content-sha256', '').upper()
        assert headers.get('transfer-encoding', '').lower() != 'chunked'
        assert 'x-amz-trailer' not in headers
        expected_body = document['content_md'].encode('utf-8')
        assert request['body'] == expected_body
        # The raw UTF-8 body is not a chunk frame (e.g. b'2a\r\n...').
        assert re.match(rb'^[0-9a-fA-F]+\r\n', request['body']) is None
