"""OSS inbox import: the JSON routes, their permissions, CSRF and the
home-page button gating (01-spec AC-1, AC-2, AC-3, AC-9, AC-10).

Routes: GET /admin/oss-import/files and POST /admin/oss-import/import.
Every request is made outside a test app context with a fresh login per call
(LoginClient pops g._login_user), because flask-login caches the user on g
inside an open app context and two test clients would otherwise share it.

AC-1 button gating (current code; user decision pending -- the spec has been
updated by the captain to keep the button for a misconfigured prefix; this
file asserts the rule as decided: button = signed in + admin + feature on,
independent of the prefix's validity):
- admin on / with feature on and a valid prefix -> button rendered;
- admin on / with feature on and a misconfigured prefix (inside the storage
  prefix) -> button rendered (the dialog then shows the server's error);
- feature off -> no button;
- non-admin on / -> no button;
- the shared header-controls partial on /account and /admin -> no button;
- a non-admin / shared page -> no button.
"""

import re

import pytest

from src.app import app
from src.models import Recording, User
from tests.oss_import_support import (
    PREFIX, client_for, fake_s3, make_env, oss_world,
)
from src.services import oss_import

app.config['WTF_CSRF_ENABLED'] = False

FILES = '/admin/oss-import/files'
IMPORT = '/admin/oss-import/import'


# ---------------------------------------------------------------------------
# Permission and auth (AC-2, AC-3)
# ---------------------------------------------------------------------------

def test_anonymous_is_bounced_from_both_routes(fake_s3):
    c = app.test_client()
    for method, path, body in (('GET', FILES, None), ('POST', IMPORT, {'keys': ['recording/a.mp3']})):
        r = c.open(path, method=method, json=body)
        assert r.status_code in (301, 302, 401), (method, path, r.status_code)


def test_non_admin_gets_403_from_both_routes(oss_world):
    w = oss_world
    c = client_for(w.normal)
    r = c.get(FILES)
    assert r.status_code == 403, r.get_data(as_text=True)[:300]
    assert r.get_json()['code'] == 'admin_required'
    r = c.post(IMPORT, json={'keys': ['recording/a.mp3']})
    assert r.status_code == 403
    assert r.get_json()['code'] == 'admin_required'


def test_admin_gets_200_from_both_routes(oss_world):
    w = oss_world
    c = client_for(w.admin)
    r = c.get(FILES)
    assert r.status_code == 200, r.get_data(as_text=True)[:300]
    body = r.get_json()
    assert body['enabled'] is True and body['files'] == []
    r = c.post(IMPORT, json={'keys': []})
    assert r.status_code == 400


# ---------------------------------------------------------------------------
# GET list: query validation and disabled configuration (AC-2, AC-9)
# ---------------------------------------------------------------------------

def test_get_files_paging_arguments(oss_world):
    w = oss_world
    for i in range(3):
        w.object(f'recording/f{i}.m4a', b'x' * 10, age_seconds=100 + i)
    c = client_for(w.admin)
    r = c.get(f'{FILES}?limit=2&offset=0')
    assert r.status_code == 200
    body = r.get_json()
    assert body['enabled'] is True and len(body['files']) == 2
    assert body['total'] == 3 and body['has_more'] is True
    r = c.get(f'{FILES}?limit=2&offset=2')
    assert r.get_json()['has_more'] is False and len(r.get_json()['files']) == 1


@pytest.mark.parametrize('query,code', [
    ('limit=0', 'oss_import_invalid_paging'),
    ('limit=-1', 'oss_import_invalid_paging'),
    ('limit=501', 'oss_import_invalid_paging'),
    ('limit=abc', 'invalid_integer_value'),
    ('offset=-1', 'oss_import_invalid_paging'),
    ('offset=abc', 'invalid_integer_value'),
    ('offset=999999999999', 'oss_import_invalid_paging'),
])
def test_get_files_rejects_bad_paging(oss_world, query, code):
    w = oss_world
    c = client_for(w.admin)
    r = c.get(f'{FILES}?{query}')
    assert r.status_code == 400, (query, r.status_code)
    assert r.get_json()['code'] == code


def test_get_files_disabled_and_misconfigured(oss_world, monkeypatch):
    w = oss_world
    c = client_for(w.admin)
    make_env(monkeypatch, enabled=False)
    r = c.get(FILES)
    assert r.status_code == 200
    body = r.get_json()
    assert body['enabled'] is False
    assert body.get('config_error') in (None, '')
    # The request carried no token: GET needs none under CSRF protection.
    make_env(monkeypatch, prefix='recordings/sub')
    r = c.get(FILES)
    assert r.status_code == 200
    body = r.get_json()
    assert body['enabled'] is False
    assert body['config_error'] == 'oss_import_prefix_invalid'


def test_get_files_does_not_leak_storage_details(oss_world):
    w = oss_world
    w.object('recording/a.m4a', b'x' * 10, age_seconds=300)
    c = client_for(w.admin)
    raw = c.get(FILES).get_data(as_text=True)
    for secret in ('fake-secret-key', 'fake-access-key', '127.0.0.1', 'demo-bucket'):
        assert secret not in raw, secret


# ---------------------------------------------------------------------------
# POST import: body validation (AC-3)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('payload,code', [
    ([], 'body_must_be_object'),
    ('notadict', 'body_must_be_object'),
    ({}, 'oss_import_invalid_keys'),
    ({'keys': None}, 'oss_import_invalid_keys'),
    ({'keys': 'recording/a.mp3'}, 'oss_import_invalid_keys'),
    ({'keys': []}, 'oss_import_invalid_keys'),
    ({'keys': ['recording/a.mp3', 7]}, 'oss_import_invalid_keys'),
    ({'keys': [None]}, 'oss_import_invalid_keys'),
])
def test_post_import_rejects_bad_body(oss_world, payload, code):
    w = oss_world
    w.object('recording/a.mp3', b'x' * 10, age_seconds=300)
    c = client_for(w.admin)
    r = c.post(IMPORT, json=payload)
    assert r.status_code == 400, (payload, r.status_code, r.get_data(as_text=True)[:200])
    assert r.get_json()['code'] == code


def test_post_import_without_body_is_400(oss_world):
    w = oss_world
    c = client_for(w.admin)
    r = c.post(IMPORT, data='', content_type='application/json')
    assert r.status_code == 400
    assert r.get_json()['code'] == 'no_data_provided'


def test_post_import_too_many_keys_is_400(oss_world, monkeypatch):
    w = oss_world
    make_env(monkeypatch, max_import='2')
    c = client_for(w.admin)
    r = c.post(IMPORT, json={'keys': ['recording/a.mp3', 'recording/b.mp3', 'recording/c.mp3']})
    assert r.status_code == 400
    body = r.get_json()
    assert body['code'] == 'oss_import_too_many_keys' and '2' in body['error']


def test_post_import_when_disabled_or_misconfigured_is_400(oss_world, monkeypatch):
    w = oss_world
    w.object('recording/a.mp3', b'x' * 10, age_seconds=300)
    c = client_for(w.admin)
    make_env(monkeypatch, enabled=False)
    r = c.post(IMPORT, json={'keys': ['recording/a.mp3']})
    assert r.status_code == 400 and r.get_json()['code'] == 'oss_import_not_configured'
    make_env(monkeypatch, prefix='recordings')
    r = c.post(IMPORT, json={'keys': ['recording/a.mp3']})
    assert r.status_code == 400 and r.get_json()['code'] == 'oss_import_not_configured'


def test_post_import_per_item_results_and_error_messages(oss_world):
    w = oss_world
    w.object('recording/a.mp4', _aac(w, 'a.mp4'), age_seconds=300)
    c = client_for(w.admin)
    r = c.post(IMPORT, json={'keys': ['recording/a.mp4', 'other/x.mp4', 'recording/nope.mp4']})
    assert r.status_code == 200, r.get_data(as_text=True)[:300]
    results = r.get_json()['results']
    assert [x['key'] for x in results] == [
        'recording/a.mp4', 'other/x.mp4', 'recording/nope.mp4']
    ok = results[0]
    assert ok['status'] == 'imported' and ok['recording_id'] and ok['error_code'] is None
    bad = results[1]
    assert bad['status'] == 'failed' and bad['code'] == 'oss_import_invalid_key'
    assert isinstance(bad['error'], str) and bad['error']
    missing = results[2]
    assert missing['code'] == 'oss_import_not_found'
    assert isinstance(missing['error'], str) and missing['error']
    # No credentials/endpoint in the response text.
    raw = r.get_data(as_text=True)
    for secret in ('fake-secret-key', 'fake-access-key', '127.0.0.1'):
        assert secret not in raw


def test_unexpected_exception_becomes_500_without_exception_text(oss_world, monkeypatch):
    w = oss_world
    c = client_for(w.admin)

    def boom(*a, **k):
        raise RuntimeError('secret-endpoint http://127.0.0.1:9')

    monkeypatch.setattr(oss_import, 'list_pending_files', boom)
    r = c.get(FILES)
    assert r.status_code == 500
    body = r.get_json()
    assert body['code'] == 'unexpected_error_ref' and body.get('error_id')
    assert 'secret-endpoint' not in r.get_data(as_text=True)
    monkeypatch.undo()
    monkeypatch.setattr(oss_import, 'import_keys', boom)
    r = c.post(IMPORT, json={'keys': ['recording/a.mp3']})
    assert r.status_code == 500
    assert 'secret-endpoint' not in r.get_data(as_text=True)


# ---------------------------------------------------------------------------
# CSRF (AC-3)
# ---------------------------------------------------------------------------

def test_csrf_enabled_post_without_token_is_rejected_and_with_token_succeeds(oss_world):
    w = oss_world
    w.object('recording/a.mp4', _aac(w, 'a.mp4'), age_seconds=300)
    previous = app.config.get('WTF_CSRF_ENABLED')
    app.config['WTF_CSRF_ENABLED'] = True
    try:
        c = client_for(w.admin)
        # The token comes from the standard endpoint the frontend uses.
        token = c.get('/api/csrf-token').get_json()['csrf_token']
        r = c.post(IMPORT, json={'keys': ['recording/a.mp4']})
        assert r.status_code == 400
        assert 'csrf' in r.get_data(as_text=True).lower()
        assert w.recording_count(w.admin_id) == 0
        r = c.post(IMPORT, json={'keys': ['recording/a.mp4']}, headers={'X-CSRFToken': token})
        assert r.status_code == 200, r.get_data(as_text=True)[:300]
        assert r.get_json()['results'][0]['status'] == 'imported'
        # GET needs no token.
        r = c.get(FILES)
        assert r.status_code == 200
    finally:
        app.config['WTF_CSRF_ENABLED'] = previous


# ---------------------------------------------------------------------------
# AC-1: the home-page button and the shared header gate
# ---------------------------------------------------------------------------

BUTTON = 'data-oss-import-open'


def _has_button(c, path):
    r = c.get(path)
    assert r.status_code == 200, (path, r.status_code)
    return BUTTON in r.get_data(as_text=True)


def test_home_button_shown_for_admin_with_feature_on_and_valid_prefix(oss_world):
    w = oss_world
    assert _has_button(client_for(w.admin), '/') is True


def test_home_button_shown_for_admin_when_prefix_is_misconfigured(oss_world, monkeypatch):
    """User decision (2026-12-25): a misconfigured prefix keeps the button;
    the dialog explains the server's error (still to be implemented)."""
    w = oss_world
    make_env(monkeypatch, prefix='recordings/sub')
    assert _has_button(client_for(w.admin), '/') is True


def test_home_button_hidden_when_feature_is_off(oss_world, monkeypatch):
    w = oss_world
    make_env(monkeypatch, enabled=False)
    assert _has_button(client_for(w.admin), '/') is False


def test_home_button_hidden_for_non_admin(oss_world):
    w = oss_world
    assert _has_button(client_for(w.normal), '/') is False


def test_shared_header_pages_never_show_the_button(oss_world):
    w = oss_world
    c = client_for(w.admin)
    for path in ('/account', '/admin'):
        assert _has_button(c, path) is False, path
    assert _has_button(client_for(w.normal), '/account') is False


def test_home_button_has_accessible_label_and_icon(oss_world):
    w = oss_world
    html = client_for(w.admin).get('/').get_data(as_text=True)
    # The button is in the header controls with aria-label bound to the i18n
    # key, and collapses its text below sm (icon + aria-label remain).
    m = re.search(r'<button[^>]*data-oss-import-open[^>]*>', html)
    assert m, 'no OSS import button in the home page'
    tag = m.group(0)
    assert 'aria-label' in tag and "nav.ossImport" in tag
    assert 'fa-cloud-download-alt' in html


def test_home_button_absent_for_anonymous_home(fake_s3):
    c = app.test_client()
    r = c.get('/')
    assert r.status_code in (200, 302)
    if r.status_code == 200:
        assert BUTTON not in r.get_data(as_text=True)


# ---------------------------------------------------------------------------
# AC-1 (user decision 2026-12-25 20:35, supersedes CP3 F4): the button is
# shown on the three index() routes -- /, /recordings/<id> and /label/<name>
# (all rendered through index(); the SPA rewrites the URL to the latter two
# when a recording is opened or a label is applied). Still admin-only.
# ---------------------------------------------------------------------------

def test_button_shown_on_the_index_routes_for_admin_only(oss_world):
    w = oss_world
    c = client_for(w.admin)
    for path in ('/', '/recordings/1', '/label/anything'):
        assert _has_button(c, path) is True, path
    normal = client_for(w.normal)
    for path in ('/', '/recordings/1', '/label/anything'):
        assert _has_button(normal, path) is False, path


# ---------------------------------------------------------------------------
# AC-1 (CP3 F7 / observation B1): the phone layout's menu carries the entry
# for an admin while the feature is on (templates/components/phone/
# list-sheets.html); the admin, the feature switch and the entry are gated.
# ---------------------------------------------------------------------------

PHONE_ENTRY = 'data-phone-oss-import'


def _phone_menu_html(page_html):
    """The rendered phone menu sheet (the sheet that opens from the phone
    list top bar). The sheets are siblings in the page, menu first."""
    start = page_html.find('data-phone-sheet="menu"')
    assert start != -1, 'phone menu sheet missing from the page'
    end = page_html.find('data-phone-sheet="list-folder"', start)
    return page_html[start:end if end != -1 else len(page_html)]


def _phone_menu_entry(html):
    """The phone menu's OSS import entry, or None."""
    m = re.search(r'<button[^>]*data-phone-oss-import[^>]*>', html)
    return m.group(0) if m else None


def test_phone_menu_shows_oss_import_for_admin_when_enabled(oss_world):
    w = oss_world
    html = client_for(w.admin).get('/').get_data(as_text=True)
    menu = _phone_menu_html(html)
    tag = _phone_menu_entry(menu)
    assert tag is not None, 'no phone menu OSS import entry for an admin with the feature on'
    assert 'closePhoneSheet()' in tag and 'openOssImport' in tag
    assert 'nav.ossImport' in tag


def test_phone_menu_hides_oss_import_when_feature_is_off(oss_world, monkeypatch):
    w = oss_world
    make_env(monkeypatch, enabled=False)
    html = client_for(w.admin).get('/').get_data(as_text=True)
    assert PHONE_ENTRY not in _phone_menu_html(html)


def test_phone_menu_hides_oss_import_for_non_admin(oss_world):
    w = oss_world
    html = client_for(w.normal).get('/').get_data(as_text=True)
    assert PHONE_ENTRY not in _phone_menu_html(html)


def test_phone_menu_shows_oss_import_on_the_index_routes_for_admin_only(oss_world):
    """The phone menu carries the entry on all three index() routes for an
    admin (same flag as the button); not for a non-admin."""
    w = oss_world
    admin = client_for(w.admin)
    normal = client_for(w.normal)
    for path in ('/', '/recordings/1', '/label/anything'):
        assert PHONE_ENTRY in _phone_menu_html(admin.get(path).get_data(as_text=True)), path
        assert PHONE_ENTRY not in _phone_menu_html(normal.get(path).get_data(as_text=True)), path


def _aac(w, name):
    import subprocess
    out = w.tmp_path / name
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i',
                    'sine=frequency=440:duration=1', '-c:a', 'aac', '-b:a', '64k', str(out)],
                   check=True)
    return out.read_bytes()
