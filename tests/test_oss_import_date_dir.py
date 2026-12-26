"""OSS date directory: `date_dir_of_key` and the list route's `date_dir`
field (AC-7).

The extractor takes the last calendar-valid `YYYY-MM-DD` path segment before
the file name; the route adds `date_dir` to every file entry without
changing the existing fields, order or S3 access.
"""

import pytest

from src.models import OssAutoImportObject
from src.services.oss_key_dates import date_dir_of_key
from tests.oss_import_support import client_for, fake_s3, oss_world

FILES = '/admin/oss-import/files'


@pytest.mark.parametrize('key,expected', [
    # Two-level directory: recordings/<device>/<YYYY-MM-DD>/<file>
    ('recordings/dev1/2026-12-24/meeting.wav', '2026-12-24'),
    # Deeper directory, date segment still before the file name.
    ('recordings/dev1/2026-12-24/sub/meeting.wav', '2026-12-24'),
    # No date segment.
    ('recordings/dev1/meeting.wav', None),
    # A date in the file name alone is not a directory.
    ('recordings/dev1/meeting-2026-12-24.wav', None),
    ('recordings/dev1/2026-12-24.wav', None),
    # An unqualified month/day (not zero padded) is not a date segment.
    ('recordings/dev1/2026-1-1/meeting.wav', None),
    # Calendar-invalid dates are skipped.
    ('recordings/dev1/2026-13-01/meeting.wav', None),
    ('recordings/dev1/2026-02-30/meeting.wav', None),
    ('recordings/dev1/2025-02-29/meeting.wav', None),
    ('recordings/dev1/2026-00-10/meeting.wav', None),
    ('recordings/dev1/2026-12-00/meeting.wav', None),
    # A real leap day is valid.
    ('recordings/dev1/2024-02-29/meeting.wav', '2024-02-29'),
    # Multi-date paths: the last valid date before the file wins.
    ('recordings/2026-01-02/2026-03-04/meeting.wav', '2026-03-04'),
    ('recordings/2026-12-24/2026-01-01/meeting.wav', '2026-01-01'),
    # An invalid date later in the path does not hide an earlier valid one.
    ('recordings/2026-05-06/2026-99-99/meeting.wav', '2026-05-06'),
    # Root-level directory and root-level file.
    ('2026-12-24/meeting.wav', '2026-12-24'),
    ('meeting.wav', None),
    # The date must be a directory before the file name, not the last segment.
    ('recordings/2026-12-24', None),
    # A trailing slash leaves an empty file-name segment; the date before it
    # still counts as a directory segment.
    ('recordings/dev1/2026-12-24/', '2026-12-24'),
    ('recordings/dev1/2026-12-24/meeting.wav/', '2026-12-24'),
    # Empty path segments are skipped.
    ('recordings//2026-12-24//meeting.wav', '2026-12-24'),
    # Empty / missing / non-string values.
    ('', None),
    (None, None),
    (12345, None),
    (['2026-12-24'], None),
])
def test_date_dir_of_key(key, expected):
    assert date_dir_of_key(key) == expected


def _import_keys(w):
    keys = [
        'recording/dev1/2026-12-24/a.wav',
        'recording/dev1/2026-12-25/b.wav',
        'recording/dev1/no-date.wav',
        'recording/dev1/2026-02-30/bad.wav',
        'recording/dev1/2026-01-01/2026-03-04/multi.wav',
        'recording/root-date.wav',
    ]
    for index, key in enumerate(keys):
        w.object(key, b'RIFF' + b'\x00' * 64, age_seconds=100 + index)
    # A non-audio file is still filtered out by the existing extension rule.
    w.object('recording/dev1/2026-12-24/readme.txt', b'x', age_seconds=50)
    return keys


def test_files_route_adds_date_dir_without_changing_existing_fields(oss_world):
    w = oss_world
    keys = _import_keys(w)
    # One object already imported: it must stay excluded as before.
    imported_key = 'recording/dev1/2026-12-25/c.wav'
    w.object(imported_key, b'RIFF' + b'\x00' * 32, age_seconds=10)
    etag = w.fake.store.objects[imported_key]['etag']
    from src.app import db
    db.session.add(OssAutoImportObject(
        bucket=w.bucket, key=imported_key, etag=etag, status='imported',
        recording_id=None))
    db.session.commit()

    c = client_for(w.admin)
    r = c.get(FILES)
    assert r.status_code == 200, r.get_data(as_text=True)[:300]
    body = r.get_json()
    assert body['enabled'] is True
    files = body['files']
    by_key = {item['key']: item for item in files}
    assert set(by_key) == set(keys), 'unexpected file set (imported/non-audio must stay excluded)'
    expected_dates = {
        'recording/dev1/2026-12-24/a.wav': '2026-12-24',
        'recording/dev1/2026-12-25/b.wav': '2026-12-25',
        'recording/dev1/no-date.wav': None,
        'recording/dev1/2026-02-30/bad.wav': None,
        'recording/dev1/2026-01-01/2026-03-04/multi.wav': '2026-03-04',
        'recording/root-date.wav': None,
    }
    for key, expected in expected_dates.items():
        item = by_key[key]
        assert item['date_dir'] == expected, key
        # Existing fields unchanged.
        for field in ('key', 'filename', 'size', 'last_modified', 'status',
                      'modified_recently', 'etag', 'error', 'attempts'):
            assert field in item, (key, field)
        assert item['filename'] == key.rsplit('/', 1)[-1]
        assert item['status'] == 'new'
    assert body['total'] == len(keys)


def test_files_route_order_and_paging_unchanged(oss_world):
    w = oss_world
    keys = _import_keys(w)
    c = client_for(w.admin)
    body = c.get(f'{FILES}?limit=2&offset=0').get_json()
    assert body['total'] == len(keys)
    assert body['has_more'] is True
    assert len(body['files']) == 2
    # Still newest first: lower age_seconds means newer.
    assert [item['key'] for item in body['files']] == [
        'recording/dev1/2026-12-24/a.wav', 'recording/dev1/2026-12-25/b.wav']
    second = c.get(f'{FILES}?limit=2&offset=2').get_json()
    assert len(second['files']) == 2 and second['has_more'] is True
    assert all('date_dir' in item for item in second['files'])


def test_files_route_does_not_extra_access_s3(oss_world):
    w = oss_world
    _import_keys(w)
    with w.fake.store.lock:
        w.fake.store.calls.clear()
    r = client_for(w.admin).get(FILES)
    assert r.status_code == 200
    with w.fake.store.lock:
        calls = list(w.fake.store.calls)
    assert calls, 'the list must still read the bucket'
    # Only ListObjectsV2 GETs on the bucket root; no HEAD/GetObject per file.
    for method, key, path in calls:
        assert method == 'GET', (method, path)
        assert key is None, (key, path)
        assert 'list-type=2' in path, path


def test_files_route_hides_storage_details_with_date_dir(oss_world):
    w = oss_world
    w.object('recording/dev1/2026-12-24/a.wav', b'RIFF' + b'\x00' * 64, age_seconds=100)
    raw = client_for(w.admin).get(FILES).get_data(as_text=True)
    assert '"date_dir":"2026-12-24"' in raw
    for secret in ('fake-secret-key', 'fake-access-key', '127.0.0.1', w.bucket):
        assert secret not in raw, secret
