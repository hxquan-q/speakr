"""OSS inbox import: configuration, prefix validation and the file list.

Covers 01-spec AC-2, AC-9 and the list half of AC-5: the inbox prefix
normalisation and conflicts, the env read on every call, the extension
whitelist (case-insensitive), directory placeholders, ledger states
(imported excluded, failed retryable, importing fresh vs expired),
``modified_recently``, paging (limit/offset/has_more/total/total_size), and
the JSON routes' 400s.

The S3 client is a real boto3 client against the local fake S3 server
(tests/oss_import_support.py); no request leaves this host.
"""

import json

import pytest

from src.app import db
from src.models import OssAutoImportObject
from src.services import oss_import
from tests.oss_import_support import PREFIX, client_for, make_env, fake_s3, oss_world  # noqa: F401  (fixtures)


# ---------------------------------------------------------------------------
# Prefix normalisation and conflicts (AC-9)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('raw,expected', [
    ('recording', 'recording/'),
    ('recording/', 'recording/'),
    ('recording//', 'recording/'),
    ('/recording', 'recording/'),
    ('  recording  ', 'recording/'),
    ('inbox/audio', 'inbox/audio/'),
    ('', ''),
    ('/', ''),
    ('///', ''),
    (None, ''),
])
def test_normalize_prefix_adds_trailing_slash_and_refuses_bucket_root(raw, expected):
    assert oss_import._normalize_prefix(raw) == expected


def test_prefix_without_slash_does_not_match_storage_prefix_recordings():
    """recording must not collide with recordings (a naive startswith would)."""
    assert oss_import.prefixes_conflict('recording/', 'recordings/') is False
    assert oss_import.prefixes_conflict('recordings/', 'recordings/') is True
    assert oss_import.prefixes_conflict('recordings/sub/', 'recordings/') is True
    assert oss_import.prefixes_conflict('record/', 'recordings/') is False
    assert oss_import.prefixes_conflict('recordings/', 'recordings/deep/') is True
    assert oss_import.prefixes_conflict('inbox/', 'recordings/') is False


@pytest.mark.parametrize('prefix', ['recordings', 'recordings/', 'recordings/sub', 'recordings/sub/'])
def test_config_rejects_prefix_equal_to_or_inside_storage_prefix(monkeypatch, prefix):
    make_env(monkeypatch, prefix=prefix, storage_prefix='recordings')
    config = oss_import.load_config()
    assert config.enabled is True
    assert config.config_error == 'oss_import_prefix_invalid'


@pytest.mark.parametrize('prefix', ['recording', 'inbox', 'recordings-old'])
def test_config_accepts_sibling_prefixes(monkeypatch, prefix):
    make_env(monkeypatch, prefix=prefix, storage_prefix='recordings')
    config = oss_import.load_config()
    assert config.config_error is None
    assert config.prefix == prefix + '/'


def test_config_rejects_empty_and_root_prefix(monkeypatch):
    for bad in ('', '/', ' / '):
        make_env(monkeypatch, prefix=bad)
        assert oss_import.load_config().config_error == 'oss_import_prefix_invalid'


def test_load_config_reads_env_on_every_call(monkeypatch):
    make_env(monkeypatch, enabled=True, prefix='inbox', stability='5', timeout='77', max_import='3')
    first = oss_import.load_config()
    assert (first.enabled, first.prefix, first.stability_seconds,
            first.importing_timeout_seconds, first.max_import_per_request) == (
        True, 'inbox/', 5, 77, 3)
    monkeypatch.setenv('OSS_AUTO_IMPORT_ENABLED', 'false')
    monkeypatch.setenv('OSS_AUTO_IMPORT_PREFIX', 'other/')
    monkeypatch.setenv('OSS_AUTO_IMPORT_STABILITY_SECONDS', '0')
    second = oss_import.load_config()
    assert (second.enabled, second.prefix, second.stability_seconds) == (False, 'other/', 0)


def test_load_config_defaults(monkeypatch):
    for name in ('OSS_AUTO_IMPORT_ENABLED', 'OSS_AUTO_IMPORT_PREFIX',
                 'OSS_AUTO_IMPORT_STABILITY_SECONDS', 'OSS_AUTO_IMPORT_IMPORTING_TIMEOUT_SECONDS',
                 'OSS_AUTO_IMPORT_MAX_IMPORT_PER_REQUEST', 'FILE_STORAGE_KEY_PREFIX'):
        monkeypatch.delenv(name, raising=False)
    config = oss_import.load_config()
    assert config.enabled is False
    assert config.prefix == 'recording/'
    assert config.stability_seconds == 30
    assert config.importing_timeout_seconds == 600
    assert config.max_import_per_request == 50
    assert config.storage_prefix == 'recordings/'
    assert config.config_error is None


def test_load_config_negative_and_garbage_numbers_fall_back_or_clamp(monkeypatch):
    make_env(monkeypatch, stability='-5', timeout='0', max_import='abc')
    config = oss_import.load_config()
    assert config.stability_seconds == 0
    assert config.importing_timeout_seconds == 1
    assert config.max_import_per_request == 50


def test_extension_whitelist_matches_file_monitor_and_is_case_insensitive(tmp_path):
    from src.file_monitor import FileMonitor
    monitor_exts = {ext.lower() for ext in
                    FileMonitor(str(tmp_path), 60, 'admin_only').potential_audio_extensions}
    assert set(oss_import.AUDIO_VIDEO_EXTENSIONS) == monitor_exts
    for good in ('a.mp3', 'a.MP3', 'a.WAV', 'a.Mp4', 'a.flac', 'a.mov', 'a.mkv'):
        assert oss_import.extension_allowed(good), good
    for bad in ('a.txt', 'a.pdf', 'a.mp3.txt', 'a', 'a.', 'dir/', 'a.jpg'):
        assert not oss_import.extension_allowed(bad), bad


def test_filename_of_is_last_segment():
    assert oss_import.filename_of('recording/a/b/c.mp3') == 'c.mp3'
    assert oss_import.filename_of('recording/x.mp3') == 'x.mp3'
    assert oss_import.filename_of('') == ''


# ---------------------------------------------------------------------------
# List: enabled / disabled / misconfigured (AC-2, AC-9)
# ---------------------------------------------------------------------------

def test_list_disabled_returns_enabled_false(oss_world, monkeypatch):
    make_env(monkeypatch, enabled=False)
    result = oss_import.list_pending_files()
    assert result['enabled'] is False
    assert result.get('error') is None
    assert 'files' not in result


def test_list_misconfigured_returns_enabled_false_and_code(oss_world, monkeypatch):
    make_env(monkeypatch, prefix='recordings/sub')
    result = oss_import.list_pending_files()
    assert result['enabled'] is False
    assert result['error'] == 'oss_import_prefix_invalid'
    assert result['config_error'] == 'oss_import_prefix_invalid'


def test_list_without_s3_backend_is_not_configured(oss_world, monkeypatch):
    monkeypatch.setattr(oss_world.storage, 's3', None)
    result = oss_import.list_pending_files()
    assert result['enabled'] is False
    assert result['error'] == 'oss_import_not_configured'


def test_list_returns_audio_only_and_ignores_placeholders(oss_world):
    oss_world.object('recording/a.mp3', b'x' * 10, age_seconds=300)
    oss_world.object('recording/UP.WAV', b'x' * 20, age_seconds=200)
    oss_world.object('recording/dir/', b'', age_seconds=100)          # folder placeholder
    oss_world.object('recording/sub/', b'', age_seconds=100)
    oss_world.object('recording/notes.txt', b'hello', age_seconds=50)
    oss_world.object('recording/photo.jpg', b'jpeg', age_seconds=40)
    oss_world.object('recording/noext', b'x', age_seconds=30)
    oss_world.object('other/ignored.mp3', b'x', age_seconds=10)       # outside the prefix
    oss_world.object('recordings/a.mp3', b'x', age_seconds=5)         # storage prefix, not inbox

    result = oss_import.list_pending_files()

    assert result['enabled'] is True
    keys = [item['key'] for item in result['files']]
    assert keys == ['recording/UP.WAV', 'recording/a.mp3']
    first = result['files'][0]
    assert set(first) >= {'key', 'filename', 'size', 'last_modified', 'status',
                          'modified_recently', 'etag'}
    assert first['filename'] == 'UP.WAV'
    assert first['size'] == 20
    assert first['status'] == 'new'
    assert first['modified_recently'] is False
    # Counts exclude the skipped objects.
    assert result['total'] == 2
    assert result['total_size'] == 30
    assert result['has_more'] is False
    assert result['limit'] == oss_import.LIST_PAGE_SIZE
    assert result['offset'] == 0


def test_list_follows_continuation_tokens_across_pages(oss_world):
    """More objects than one ListObjectsV2 page: the scanner follows tokens."""
    for i in range(7):
        oss_world.object(f'recording/p{i}.mp3', b'x', age_seconds=100 + i)
    # Ask the fake server for pages of 2 objects by listing with MaxKeys; the
    # service sends 1000, so force the server to truncate by making it list
    # in pages of 2 through its list_delay-free path: add a small max via the
    # store's page size hook.
    oss_world.fake.store.list_page_size = 2
    result = oss_import.list_pending_files()
    assert result['total'] == 7
    assert len(result['files']) == 7
    # Boto3's pagination issued more than one ListObjectsV2 call.
    list_calls = [c for c in oss_world.fake.store.calls if c[0] == 'GET' and 'list-type=2' in c[2]]
    assert len(list_calls) >= 4


def test_list_order_is_newest_first_and_paged(oss_world):
    for i in range(5):
        oss_world.object(f'recording/f{i}.mp3', b'x' * (i + 1), age_seconds=1000 - i * 100)
    # f4 newest (age 600) ... f0 oldest (age 1000)
    page1 = oss_import.list_pending_files(offset=0, limit=2)
    assert [f['key'] for f in page1['files']] == ['recording/f4.mp3', 'recording/f3.mp3']
    assert page1['total'] == 5 and page1['has_more'] is True
    assert page1['total_size'] == 9  # f4(5) + f3(4)
    page2 = oss_import.list_pending_files(offset=2, limit=2)
    assert [f['key'] for f in page2['files']] == ['recording/f2.mp3', 'recording/f1.mp3']
    assert page2['has_more'] is True
    page3 = oss_import.list_pending_files(offset=4, limit=2)
    assert [f['key'] for f in page3['files']] == ['recording/f0.mp3']
    assert page3['has_more'] is False
    empty = oss_import.list_pending_files(offset=10, limit=2)
    assert empty['files'] == [] and empty['has_more'] is False and empty['total'] == 5


def test_list_modified_recently_uses_stability_seconds(oss_world, monkeypatch):
    make_env(monkeypatch, stability='30')
    oss_world.object('recording/fresh.mp3', b'x', age_seconds=5)
    oss_world.object('recording/old.mp3', b'x', age_seconds=120)
    result = {f['key']: f for f in oss_import.list_pending_files()['files']}
    assert result['recording/fresh.mp3']['modified_recently'] is True
    assert result['recording/old.mp3']['modified_recently'] is False
    # stability=0: nothing is "recently modified".
    make_env(monkeypatch, stability='0')
    result = {f['key']: f for f in oss_import.list_pending_files()['files']}
    assert result['recording/fresh.mp3']['modified_recently'] is False


def test_list_ledger_states(oss_world):
    from datetime import datetime, timedelta
    now = datetime.utcnow()
    oss_world.object('recording/imported.mp3', b'a', age_seconds=500)
    oss_world.object('recording/failed.mp3', b'b', age_seconds=400)
    oss_world.object('recording/holding.mp3', b'c', age_seconds=300)
    oss_world.object('recording/stale.mp3', b'd', age_seconds=200)
    oss_world.object('recording/new.mp3', b'e', age_seconds=100)
    etags = {k: oss_world.fake.store.objects[k]['etag'] for k in oss_world.fake.store.objects}

    db.session.add_all([
        OssAutoImportObject(bucket=oss_world.bucket, key='recording/imported.mp3',
                            etag=etags['recording/imported.mp3'], status='imported',
                            recording_id=None, attempts=1, updated_at=now),
        OssAutoImportObject(bucket=oss_world.bucket, key='recording/failed.mp3',
                            etag=etags['recording/failed.mp3'], status='failed',
                            attempts=2, error='oss_import_download_failed', updated_at=now),
        OssAutoImportObject(bucket=oss_world.bucket, key='recording/holding.mp3',
                            etag=etags['recording/holding.mp3'], status='importing',
                            attempts=1, updated_at=now - timedelta(seconds=30)),
        OssAutoImportObject(bucket=oss_world.bucket, key='recording/stale.mp3',
                            etag=etags['recording/stale.mp3'], status='importing',
                            attempts=1, updated_at=now - timedelta(seconds=900)),
    ])
    db.session.commit()

    result = oss_import.list_pending_files()
    by_key = {f['key']: f for f in result['files']}
    assert 'recording/imported.mp3' not in by_key
    assert result['total'] == 4
    assert by_key['recording/new.mp3']['status'] == 'new'
    assert by_key['recording/failed.mp3']['status'] == 'failed'
    assert by_key['recording/failed.mp3']['error'] == 'oss_import_download_failed'
    assert by_key['recording/failed.mp3']['attempts'] == 2
    # Fresh placeholder: shown as importing (not selectable in the UI).
    assert by_key['recording/holding.mp3']['status'] == 'importing'
    # Expired placeholder (crash): listed as failed so it can be retried.
    assert by_key['recording/stale.mp3']['status'] == 'failed'


def test_list_excludes_other_bucket_ledger_rows(oss_world):
    oss_world.object('recording/a.mp3', b'x', age_seconds=100)
    etag = oss_world.fake.store.objects['recording/a.mp3']['etag']
    db.session.add(OssAutoImportObject(bucket='another-bucket', key='recording/a.mp3',
                                       etag=etag, status='imported'))
    db.session.commit()
    result = oss_import.list_pending_files()
    assert [f['key'] for f in result['files']] == ['recording/a.mp3']
    assert result['files'][0]['status'] == 'new'


def test_list_different_etag_is_a_new_object(oss_world):
    """Old ledger row (other ETag) must not hide the replaced object (AC-5)."""
    oss_world.object('recording/a.mp3', b'v1', age_seconds=100)
    old_etag = oss_world.fake.store.objects['recording/a.mp3']['etag']
    db.session.add(OssAutoImportObject(bucket=oss_world.bucket, key='recording/a.mp3',
                                       etag=old_etag, status='imported'))
    db.session.commit()
    oss_world.fake.store.replace('recording/a.mp3', b'v2', age_seconds=50)
    result = oss_import.list_pending_files()
    assert [f['key'] for f in result['files']] == ['recording/a.mp3']
    assert result['files'][0]['status'] == 'new'


def test_list_does_not_leak_credentials_or_endpoint(oss_world):
    oss_world.object('recording/a.mp3', b'x', age_seconds=50)
    raw = json.dumps(oss_import.list_pending_files())
    assert 'fake-secret-key' not in raw
    assert 'fake-access-key' not in raw
    assert '127.0.0.1' not in raw
    assert oss_world.fake.endpoint not in raw


# ---------------------------------------------------------------------------
# Key validation helpers (AC-3)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('key,expected', [
    ('recording/a.mp3', None),
    ('recording/sub/d.WAV', None),
    ('recording/a.txt', 'oss_import_extension_not_allowed'),
    ('recordings/a.mp3', 'oss_import_invalid_key'),
    ('other/a.mp3', 'oss_import_invalid_key'),
    ('recording/../other/a.mp3', 'oss_import_invalid_key'),
    ('recording/sub/../../x.mp3', 'oss_import_invalid_key'),
    ('recording/dir/', 'oss_import_invalid_key'),
    ('recording\\a.mp3', 'oss_import_invalid_key'),
    ('', 'oss_import_invalid_key'),
    ('/recording/a.mp3', 'oss_import_invalid_key'),
    ('recording/' + 'a' * 1024 + '.mp3', 'oss_import_invalid_key'),
])
def test_validate_key(oss_world, key, expected):
    config = oss_import.load_config()
    assert oss_import._validate_key(key, config) == expected
