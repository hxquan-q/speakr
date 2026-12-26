"""Delivery docs configuration and locale cleanup contract.

Only ``DELIVERY_PLATFORM_ENABLED`` remains: the old HTTP variables are gone
from ``config/env.example`` and the secret list.  Every locale carries exactly
the eight storage/delivery error codes and none of the six removed HTTP ones.
"""

import json
import re
from pathlib import Path

from src.utils.secret_env import SECRET_NAMES

ROOT = Path(__file__).resolve().parent.parent
EXISTING_CODES = {
    'delivery_sync_disabled', 'delivery_sync_not_configured',
    'delivery_sync_invalid_ids', 'delivery_sync_too_many_ids',
    'delivery_sync_recording_not_found', 'delivery_sync_no_content',
    'delivery_sync_document_failed', 'delivery_sync_failed',
}
REMOVED_CODES = {
    'delivery_sync_document_too_large', 'delivery_sync_timeout',
    'delivery_sync_connection_failed', 'delivery_sync_auth_failed',
    'delivery_sync_platform_rejected', 'delivery_sync_platform_error',
}
REMOVED_ENV = (
    'DELIVERY_PLATFORM_BASE_URL', 'DELIVERY_PLATFORM_API_KEY',
    'DELIVERY_PLATFORM_API_KEY_FILE', 'DELIVERY_PLATFORM_TIMEOUT_SECONDS',
)


def test_env_example_documents_only_the_delivery_switch():
    text = (ROOT / 'config' / 'env.example').read_text(encoding='utf-8')
    names = set(re.findall(r'^(?:# ?)?(DELIVERY_PLATFORM_[A-Z0-9_]+)=', text, re.M))
    assert names == {'DELIVERY_PLATFORM_ENABLED'}
    for old in REMOVED_ENV:
        assert old not in text, old
    assert 'DELIVERY_PLATFORM_ENABLED=false' in text
    assert 'DELIVERY_PLATFORM_API_KEY' not in SECRET_NAMES


def test_every_locale_has_exactly_the_eight_delivery_error_codes():
    locale_dir = ROOT / 'static' / 'locales'
    paths = sorted(locale_dir.glob('*.json'))
    assert len(paths) >= 8
    for path in paths:
        api_errors = json.loads(path.read_text(encoding='utf-8'))['server']['apiError']
        keys = {key for key in api_errors if key.startswith('delivery_sync_')}
        assert keys == EXISTING_CODES, path.name
        assert not (keys & REMOVED_CODES), path.name
        for code in EXISTING_CODES:
            assert str(api_errors[code]).strip(), (path.name, code)


def test_storage_context_text_for_not_configured_and_document_failed():
    locales = ROOT / 'static' / 'locales'
    en = json.loads((locales / 'en.json').read_text(encoding='utf-8'))['server']['apiError']
    zh = json.loads((locales / 'zh.json').read_text(encoding='utf-8'))['server']['apiError']
    assert 'storage' in en['delivery_sync_not_configured'].lower()
    assert 'storage' in en['delivery_sync_document_failed'].lower()
    assert '对象存储' in zh['delivery_sync_not_configured']
    assert '存储' in zh['delivery_sync_document_failed']


def _delivery_sync(locale_path):
    return json.loads(locale_path.read_text(encoding='utf-8'))['deliverySync']


def test_every_locale_has_duplicate_status_hint_and_count_placeholder():
    locale_dir = ROOT / 'static' / 'locales'
    paths = sorted(locale_dir.glob('*.json'))
    assert len(paths) >= 8
    en = _delivery_sync(locale_dir / 'en.json')
    for path in paths:
        delivery = _delivery_sync(path)
        assert set(delivery) == set(en), path.name
        assert set(delivery['status']) == set(en['status']), path.name
        values = {
            'status.duplicate': delivery['status'].get('duplicate'),
            'duplicateHint': delivery.get('duplicateHint'),
            'duplicateCount': delivery.get('duplicateCount'),
        }
        for key, value in values.items():
            assert isinstance(value, str) and value.strip(), (path.name, key)
        count = values['duplicateCount']
        assert count.count('{{count}}') == 1, path.name
        assert not re.search(r'(?<!\{)\{count\}(?!\})', count), path.name
    zh = _delivery_sync(locale_dir / 'zh.json')
    assert zh['status']['duplicate'] == '请勿重复上传'
    assert '已存在相同内容' in zh['duplicateHint']
    assert '{{count}}' in zh['duplicateCount']
    assert en['status']['duplicate'] == 'Do not upload again'
