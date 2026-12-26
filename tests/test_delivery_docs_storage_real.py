"""Real boto3/botocore HEAD and PUT requests for Chinese document file names.

Only the network layer is intercepted: the real ``S3StorageBackend`` builds a
real ``boto3`` S3 client against an OSS-style fake ``https://oss-test.aliyuncs.com``
endpoint and ``URLLib3Session.send`` captures the prepared requests instead of
opening a socket.  That endpoint takes the same ``_is_aliyun_oss_endpoint``
branch as production OSS (``request_checksum_calculation='when_required'`` and
virtual-host addressing, so the bucket is in the host and the key is the
path).  Every document is checked with ``head_object`` before writing.

* When HEAD misses (404), the PUT request's URL path, ``Content-Type``, raw
  UTF-8 body and the absence of ``aws-chunked`` framing are asserted.
* When HEAD reports the stored object's exact ``Content-Length`` and MD5
  ``ETag``, no PUT is sent at all.
"""

import hashlib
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
    def __init__(self, body=b''):
        self._body = body

    def stream(self, **kwargs):
        return iter([self._body])


def _raw_body(request):
    body = request.body
    if hasattr(body, 'read'):
        body = body.read()
    if body is None:
        return b''
    if not isinstance(body, (bytes, bytearray)):
        body = b''.join(body)
    return bytes(body)


def _lower_headers(request):
    headers = {}
    for name, value in request.headers.items():
        if isinstance(value, bytes):
            value = value.decode('latin-1')
        headers[name.lower()] = value
    return headers


def _aws_response(url, status_code, headers=None, body=b''):
    return AWSResponse(url=url, status_code=status_code,
                       headers=HeadersDict(headers or {}),
                       raw=_RawResponse(body))


def _backend():
    return S3StorageBackend(
        bucket=BUCKET, region='us-east-1', endpoint_url=ENDPOINT_URL,
        access_key_id='fake-access-key', secret_access_key='fake-secret-key',
        use_path_style=False, verify_ssl=False)


def _block_network(monkeypatch):
    def no_real_network(*args, **kwargs):
        raise AssertionError('real network/DNS must not be attempted')

    monkeypatch.setattr(socket, 'getaddrinfo', no_real_network)
    monkeypatch.setattr(socket, 'create_connection', no_real_network)


def _key_for(payload, document):
    return (f'{DOCS_ROOT}{payload["date_dir"]}/'
            f'{payload["recording_uid"]}/{document["filename"]}')


def test_real_boto3_head_miss_then_put_path_content_type_utf8_body_and_no_aws_chunked(
        monkeypatch):
    captured = []

    def fake_send(session, request):
        captured.append({'method': request.method, 'url': request.url,
                         'headers': _lower_headers(request),
                         'body': _raw_body(request)})
        if request.method == 'HEAD':
            return _aws_response(request.url, 404, {'Content-Length': '0'})
        return _aws_response(request.url, 200,
                             {'ETag': '"fake-etag"', 'Content-Length': '0'})

    monkeypatch.setattr(URLLib3Session, 'send', fake_send)
    _block_network(monkeypatch)

    # Same branch as the production OSS endpoint (aliyuncs.com).
    assert _is_aliyun_oss_endpoint(ENDPOINT_URL)
    payload = payload_for()
    documents, code = write_documents(payload, _backend())

    assert code is None
    assert [doc['status'] for doc in documents] == ['saved', 'saved']
    assert [r['method'] for r in captured] == ['HEAD', 'PUT', 'HEAD', 'PUT']
    heads = [r for r in captured if r['method'] == 'HEAD']
    puts = [r for r in captured if r['method'] == 'PUT']
    assert len(heads) == 2 and len(puts) == 2

    virtual_host = f'{BUCKET}.oss-test.aliyuncs.com'
    for head, request, document in zip(heads, puts, payload['documents']):
        key = _key_for(payload, document)
        expected_path = '/' + quote(key, safe='/')
        for item in (head, request):
            parts = urlsplit(item['url'])
            assert parts.scheme == 'https'
            # Virtual-host addressing: the bucket is in the host, not the path.
            assert parts.hostname == virtual_host
            assert parts.path == expected_path
            assert unquote(parts.path) == '/' + key
        assert request['url'] == f'https://{virtual_host}{expected_path}'
        # Chinese is percent-encoded in the request path.
        assert quote('测试会议', safe='') in urlsplit(request['url']).path
        assert '测试会议' not in urlsplit(request['url']).path

        headers = request['headers']
        assert headers.get('content-type') == 'text/markdown; charset=utf-8'
        assert 'x-amz-acl' not in headers
        # No chunked/streaming upload framing.
        assert 'aws-chunked' not in headers.get('content-encoding', '').lower()
        assert 'aws-chunked' not in urlsplit(request['url']).path.lower()
        assert 'STREAMING-' not in headers.get('x-amz-content-sha256', '').upper()
        assert headers.get('transfer-encoding', '').lower() != 'chunked'
        assert 'x-amz-trailer' not in headers
        expected_body = document['content_md'].encode('utf-8')
        assert request['body'] == expected_body
        # The raw UTF-8 body is not a chunk frame (e.g. b'2a\r\n...').
        assert re.match(rb'^[0-9a-fA-F]+\r\n', request['body']) is None


def test_real_boto3_head_hit_with_same_content_sends_no_put(monkeypatch):
    payload = payload_for()
    stored = {}
    for document in payload['documents']:
        expected_path = '/' + quote(_key_for(payload, document), safe='/')
        stored[expected_path] = document['content_md'].encode('utf-8')
    captured = []
    puts = []

    def fake_send(session, request):
        body = _raw_body(request)
        captured.append({'method': request.method, 'url': request.url, 'body': body})
        if request.method == 'HEAD':
            existing = stored.get(urlsplit(request.url).path)
            if existing is None:
                return _aws_response(request.url, 404, {'Content-Length': '0'})
            digest = hashlib.md5(existing).hexdigest()
            return _aws_response(request.url, 200, {
                'Content-Length': str(len(existing)),
                'ETag': f'"{digest}"',
            })
        puts.append(body)
        return _aws_response(request.url, 200,
                             {'ETag': '"fake-etag"', 'Content-Length': '0'})

    monkeypatch.setattr(URLLib3Session, 'send', fake_send)
    _block_network(monkeypatch)

    documents, code = write_documents(payload, _backend())

    assert code is None
    assert [doc['status'] for doc in documents] == ['unchanged', 'unchanged']
    assert puts == []
    assert [r['method'] for r in captured] == ['HEAD', 'HEAD']
    assert all(r['body'] == b'' for r in captured)
