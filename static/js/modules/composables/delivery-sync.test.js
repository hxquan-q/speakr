/**
 * useDeliverySync: confirmation, one-at-a-time sending, per-row results,
 * retry of failed rows only, closing during a run, busy guard, error text
 * and failed-document kinds (AC-6).
 */

import { beforeAll, describe, expect, it, vi } from 'vitest';

const ref = (value) => ({ value });
const nextTick = (fn) => { if (fn) fn(); };

const TRANSLATIONS = {
    'deliverySync.failed': 'Sending failed.',
    'deliverySync.networkError': 'Network error. Try again.',
    'deliverySync.failedDocs': 'Failed documents: {{kinds}}',
    'deliverySync.kind.transcript': 'Transcript',
    'deliverySync.kind.summary': 'Summary',
    'deliverySync.status.pending': 'Waiting',
    'deliverySync.status.sending': 'Sending',
    'deliverySync.status.success': 'Sent',
    'deliverySync.status.failed': 'Failed',
    'deliverySync.status.duplicate': 'Do not upload again',
    'deliverySync.duplicateHint': 'The same content already exists; it was not uploaded again.',
    'deliverySync.duplicateCount': 'Already exists: {{count}}',
    'deliverySync.selectedCount': '{{count}} recording(s) to send:',
    'deliverySync.successCount': 'Sent: {{count}}',
    'deliverySync.failedCount': 'Failed: {{count}}',
    'deliverySync.retryFailed': 'Retry failed',
    'server.apiError.delivery_sync_recording_not_found': 'Recording not found message',
    'server.apiError.delivery_sync_document_failed': 'Document failed message',
    'server.apiError.delivery_sync_disabled': 'Disabled message',
    'server.apiError.delivery_sync_no_content': 'No content message',
    'server.apiError.delivery_sync_failed': 'Delivery sync fallback message',
};

const t = (key, params = {}) => {
    if (!(key in TRANSLATIONS)) return key;
    return TRANSLATIONS[key].replace(
        /{{(\w+)}}/g, (_, name) => (name in params ? String(params[name]) : `{{${name}}}`));
};

let useDeliverySync;

beforeAll(async () => {
    globalThis.Vue = {
        ref,
        computed: (fn) => ({ get value() { return fn(); } }),
        nextTick,
    };
    globalThis.window = { i18n: { t } };
    globalThis.document = { querySelector: () => ({ focus: () => {} }) };
    ({ useDeliverySync } = await import('./delivery-sync.js'));
});

const csrfToken = () => ref('csrf-token-1');
const makeSync = () => useDeliverySync({ csrfToken: csrfToken() });
const flush = () => new Promise(resolve => setTimeout(resolve, 0));

const reply = (status, body) => ({
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
});
const savedBody = (recordingId, kinds = ['transcript', 'summary']) => ({
    results: [{ recording_id: recordingId, ok: true,
        documents: kinds.map(kind => ({ kind, status: 'saved' })) }],
});
const unchangedBody = (recordingId, kinds = ['transcript', 'summary']) => ({
    results: [{ recording_id: recordingId, ok: true,
        documents: kinds.map(kind => ({ kind, status: 'unchanged' })) }],
});
const mixedBody = (recordingId, statuses) => ({
    results: [{ recording_id: recordingId, ok: true,
        documents: statuses.map((status, index) => ({
            kind: index === 0 ? 'transcript' : 'summary', status })) }],
});
const failedBody = (recordingId, code, extra = {}) => ({
    results: [{ recording_id: recordingId, ok: false, code, ...extra }],
});

function mockFetch(handler) {
    const calls = [];
    globalThis.fetch = vi.fn(async (url, options) => {
        const body = JSON.parse(options.body);
        const call = { url, options, body };
        calls.push(call);
        return handler(call, calls.length);
    });
    return calls;
}

const defaultOK = (call) => reply(200, savedBody(call.body.recording_ids[0]));

describe('useDeliverySync', () => {
    it('opens in confirm phase with valid recordings and resets on reopen', () => {
        const sync = makeSync();
        sync.openDeliverySyncModal([
            { id: 1, title: '会议一' }, { id: '2', title: '' },
            { id: 'bad', title: 'x' }, { id: 0, title: 'zero' },
        ]);
        expect(sync.showDeliverySyncModal.value).toBe(true);
        expect(sync.deliverySyncPhase.value).toBe('confirm');
        expect(sync.deliverySyncItems.value.map(item => ({
            id: item.id, title: item.title, status: item.status }))).toEqual([
            { id: 1, title: '会议一', status: 'pending' },
            { id: 2, title: 'Recording 2', status: 'pending' },
        ]);
        expect(sync.deliverySyncSelectedCount.value).toBe(2);
        expect(sync.deliverySyncConfirmEnabled.value).toBe(true);
        sync.closeDeliverySyncModal();
        expect(sync.showDeliverySyncModal.value).toBe(false);
        sync.openDeliverySyncModal([]);
        expect(sync.deliverySyncItems.value).toEqual([]);
        expect(sync.deliverySyncConfirmEnabled.value).toBe(false);
        sync.openDeliverySyncModal(null);
        expect(sync.deliverySyncItems.value).toEqual([]);
    });

    it('sends recordings one at a time in order with the CSRF header', async () => {
        const sync = makeSync();
        const deferred = [];
        const calls = [];
        globalThis.fetch = vi.fn((url, options) => {
            const body = JSON.parse(options.body);
            calls.push({ url, options, body });
            return new Promise(resolve => deferred.push(
                () => resolve(reply(200, savedBody(body.recording_ids[0])))));
        });
        sync.openDeliverySyncModal([
            { id: 10, title: 'A' }, { id: 20, title: 'B' }, { id: 30, title: 'C' }]);
        const running = sync.confirmDeliverySync();
        await flush();
        expect(calls.length).toBe(1);
        expect(sync.deliverySyncBusy.value).toBe(true);
        expect(sync.deliverySyncPhase.value).toBe('running');
        expect(sync.deliverySyncConfirmEnabled.value).toBe(false);
        expect(sync.deliverySyncItems.value.map(i => i.status))
            .toEqual(['sending', 'pending', 'pending']);
        expect(calls[0].url).toBe('/admin/delivery-sync/send');
        expect(calls[0].options.method).toBe('POST');
        expect(calls[0].options.headers).toEqual({
            'Content-Type': 'application/json', 'X-CSRFToken': 'csrf-token-1' });
        expect(calls[0].body).toEqual({ recording_ids: [10] });
        // Nothing else is sent while the first request is in flight.
        deferred.shift()();
        await flush();
        expect(calls.length).toBe(2);
        expect(calls[1].body).toEqual({ recording_ids: [20] });
        expect(sync.deliverySyncItems.value.map(i => i.status))
            .toEqual(['success', 'sending', 'pending']);
        deferred.shift()();
        await flush();
        expect(calls.length).toBe(3);
        expect(calls[2].body).toEqual({ recording_ids: [30] });
        deferred.shift()();
        await running;
        expect(sync.deliverySyncItems.value.map(i => i.status))
            .toEqual(['success', 'success', 'success']);
        expect(sync.deliverySyncSuccessCount.value).toBe(3);
        expect(sync.deliverySyncFailedCount.value).toBe(0);
        expect(sync.deliverySyncHasFailed.value).toBe(false);
        expect(sync.deliverySyncBusy.value).toBe(false);
        expect(sync.deliverySyncPhase.value).toBe('done');
        expect(sync.showDeliverySyncModal.value).toBe(true);
    });

    it('keeps going after a failed row and shows the server or catalogue error', async () => {
        const sync = makeSync();
        mockFetch((call) => {
            const id = call.body.recording_ids[0];
            if (id === 1) {
                return reply(200, failedBody(1, 'delivery_sync_no_content',
                    { error: '服务端自定义错误' }));
            }
            if (id === 2) return reply(200, savedBody(2));
            return reply(200, failedBody(3, 'delivery_sync_recording_not_found'));
        });
        sync.openDeliverySyncModal([{ id: 1 }, { id: 2 }, { id: 3 }]);
        await sync.confirmDeliverySync();
        expect(sync.deliverySyncItems.value.map(i => i.status))
            .toEqual(['failed', 'success', 'failed']);
        expect(sync.deliverySyncItems.value.map(i => i.message))
            .toEqual(['服务端自定义错误', '', 'Recording not found message']);
        expect(sync.deliverySyncItems.value.map(i => i.code))
            .toEqual(['delivery_sync_no_content', '', 'delivery_sync_recording_not_found']);
        expect(sync.deliverySyncSuccessCount.value).toBe(1);
        expect(sync.deliverySyncFailedCount.value).toBe(2);
        expect(sync.deliverySyncHasFailed.value).toBe(true);
        expect(globalThis.fetch).toHaveBeenCalledTimes(3);
    });

    it('shows the failed document kinds only for delivery_sync_document_failed', async () => {
        const sync = makeSync();
        mockFetch((call) => {
            const id = call.body.recording_ids[0];
            if (id === 1) {
                return reply(200, failedBody(1, 'delivery_sync_document_failed', {
                    error: '文档失败', documents: [
                        { kind: 'transcript', status: 'saved' },
                        { kind: 'summary', status: 'failed' }],
                }));
            }
            if (id === 2) {
                return reply(200, failedBody(2, 'delivery_sync_document_failed', {
                    documents: [
                        { kind: 'transcript', status: 'failed' },
                        { kind: 'summary', status: 'failed' }],
                }));
            }
            return reply(200, failedBody(3, 'delivery_sync_no_content', {
                documents: [{ kind: 'summary', status: 'failed' }] }));
        });
        sync.openDeliverySyncModal([{ id: 1 }, { id: 2 }, { id: 3 }]);
        await sync.confirmDeliverySync();
        const [first, second, third] = sync.deliverySyncItems.value;
        expect(first.failedKinds).toEqual(['summary']);
        expect(sync.deliverySyncItemMessage(first))
            .toBe('文档失败 Failed documents: Summary');
        expect(second.failedKinds).toEqual(['transcript', 'summary']);
        expect(second.message).toBe('Document failed message');
        expect(sync.deliverySyncItemMessage(second))
            .toBe('Document failed message Failed documents: Transcript, Summary');
        expect(third.failedKinds).toEqual([]);
        expect(sync.deliverySyncItemMessage(third)).toBe('No content message');
        expect(sync.deliverySyncItemMessage({ status: 'success' })).toBe('');
    });

    it('falls back for unknown codes, HTTP errors and missing results', async () => {
        const sync = makeSync();
        mockFetch((call) => {
            const id = call.body.recording_ids[0];
            if (id === 1) return reply(200, failedBody(1, 'unknown_code'));
            if (id === 2) return reply(503, { code: 'delivery_sync_disabled', error: '服务未开启' });
            if (id === 3) return reply(503, { code: 'delivery_sync_disabled' });
            if (id === 4) return reply(500, {});
            return reply(200, {});
        });
        sync.openDeliverySyncModal([{ id: 1 }, { id: 2 }, { id: 3 }, { id: 4 }, { id: 5 }]);
        await sync.confirmDeliverySync();
        const items = sync.deliverySyncItems.value;
        expect(items.map(i => i.status)).toEqual(['failed', 'failed', 'failed', 'failed', 'failed']);
        expect(items.map(i => i.message)).toEqual([
            'Sending failed.',
            '服务未开启',
            'Disabled message',
            'Sending failed.',
            'Delivery sync fallback message',
        ]);
        expect(items[4].code).toBe('delivery_sync_failed');
        expect(items[3].code).toBe('');
    });

    it('treats a fetch exception as a network error and lets it be retried', async () => {
        const sync = makeSync();
        let shouldFail = true;
        mockFetch((call) => {
            if (shouldFail) throw new Error('offline');
            return reply(200, savedBody(call.body.recording_ids[0]));
        });
        sync.openDeliverySyncModal([{ id: 7, title: '离线测试' }]);
        await sync.confirmDeliverySync();
        expect(sync.deliverySyncItems.value[0].status).toBe('failed');
        expect(sync.deliverySyncItems.value[0].code).toBe('network');
        expect(sync.deliverySyncItems.value[0].message).toBe('Network error. Try again.');
        expect(sync.deliverySyncSelectedCount.value).toBe(1);
        shouldFail = false;
        await sync.retryFailedDeliverySync();
        expect(sync.deliverySyncItems.value[0].status).toBe('success');
        expect(sync.deliverySyncItems.value[0].code).toBe('');
        expect(sync.deliverySyncItemMessage(sync.deliverySyncItems.value[0])).toBe('');
        expect(sync.deliverySyncSuccessCount.value).toBe(1);
        expect(globalThis.fetch).toHaveBeenCalledTimes(2);
    });

    it('retries only the failed rows, in their original order', async () => {
        const sync = makeSync();
        const calls = mockFetch((call) => {
            const id = call.body.recording_ids[0];
            if (id === 2 && calls.length <= 3) {
                return reply(200, failedBody(2, 'delivery_sync_document_failed'));
            }
            if (id === 3 && calls.length <= 3) {
                return reply(200, failedBody(3, 'delivery_sync_no_content'));
            }
            return reply(200, savedBody(id));
        });
        sync.openDeliverySyncModal([{ id: 1 }, { id: 2 }, { id: 3 }]);
        await sync.confirmDeliverySync();
        expect(sync.deliverySyncItems.value.map(i => i.status))
            .toEqual(['success', 'failed', 'failed']);
        expect(calls.length).toBe(3);
        await sync.retryFailedDeliverySync();
        expect(calls.length).toBe(5);
        expect(calls.slice(3).map(c => c.body.recording_ids[0])).toEqual([2, 3]);
        expect(sync.deliverySyncItems.value.map(i => i.status))
            .toEqual(['success', 'success', 'success']);
        expect(sync.deliverySyncSuccessCount.value).toBe(3);
        expect(sync.deliverySyncFailedCount.value).toBe(0);
        expect(sync.deliverySyncPhase.value).toBe('done');
        // Retrying with no failures left is a no-op.
        await sync.retryFailedDeliverySync();
        expect(calls.length).toBe(5);
    });

    it('closing during a run stops the unsent rows and keeps the finished ones', async () => {
        const sync = makeSync();
        const deferred = [];
        const calls = [];
        globalThis.fetch = vi.fn((url, options) => {
            const body = JSON.parse(options.body);
            calls.push(body);
            return new Promise(resolve => deferred.push(
                () => resolve(reply(200, savedBody(body.recording_ids[0])))));
        });
        sync.openDeliverySyncModal([{ id: 1 }, { id: 2 }, { id: 3 }]);
        const running = sync.confirmDeliverySync();
        await flush();
        expect(calls.length).toBe(1);
        sync.closeDeliverySyncModal();
        expect(sync.showDeliverySyncModal.value).toBe(false);
        expect(sync.deliverySyncBusy.value).toBe(false);
        deferred.shift()();
        await running;
        expect(calls.length).toBe(1, 'rows after the closed dialog must not be sent');
        expect(sync.deliverySyncItems.value.map(i => i.status))
            .toEqual(['success', 'pending', 'pending']);
        // Reopening starts a fresh confirmation run.
        sync.openDeliverySyncModal([{ id: 9, title: '新一轮' }]);
        expect(sync.deliverySyncPhase.value).toBe('confirm');
        expect(sync.deliverySyncItems.value).toEqual([{
            id: 9, title: '新一轮', status: 'pending', code: '', message: '', failedKinds: [] }]);
    });

    it('a late response from a closed run never lands in a reopened dialog', async () => {
        const sync = makeSync();
        let resolveFirst;
        const calls = [];
        globalThis.fetch = vi.fn((url, options) => {
            const body = JSON.parse(options.body);
            calls.push(body);
            return new Promise(resolve => { resolveFirst = resolve; });
        });
        sync.openDeliverySyncModal([{ id: 1, title: 'old' }]);
        const running = sync.confirmDeliverySync();
        await flush();
        sync.closeDeliverySyncModal();
        sync.openDeliverySyncModal([{ id: 2, title: 'new' }]);
        resolveFirst(reply(200, savedBody(1)));
        await running;
        await flush();
        expect(calls.length).toBe(1);
        expect(sync.deliverySyncItems.value).toEqual([{
            id: 2, title: 'new', status: 'pending', code: '', message: '', failedKinds: [] }]);
        expect(sync.deliverySyncPhase.value).toBe('confirm');
        expect(sync.deliverySyncSuccessCount.value).toBe(0);
    });

    it('ignores a second confirm while a run is in flight', async () => {
        const sync = makeSync();
        const deferred = [];
        const calls = [];
        globalThis.fetch = vi.fn((url, options) => {
            const body = JSON.parse(options.body);
            calls.push(body);
            return new Promise(resolve => deferred.push(
                () => resolve(reply(200, savedBody(body.recording_ids[0])))));
        });
        sync.openDeliverySyncModal([{ id: 1 }]);
        const first = sync.confirmDeliverySync();
        await flush();
        await sync.confirmDeliverySync();
        expect(calls.length).toBe(1);
        deferred.shift()();
        await first;
        expect(calls.length).toBe(1);
        expect(sync.deliverySyncSuccessCount.value).toBe(1);
    });

    it('shows duplicate status and counts when every document is unchanged', async () => {
        const sync = makeSync();
        const calls = mockFetch((call) =>
            reply(200, unchangedBody(call.body.recording_ids[0])));
        sync.openDeliverySyncModal([{ id: 1, title: '重复会议' }]);
        expect(sync.deliverySyncDuplicateCount.value).toBe(0);
        await sync.confirmDeliverySync();
        const [item] = sync.deliverySyncItems.value;
        expect(item.status).toBe('duplicate');
        expect(item.code).toBe('');
        expect(item.message).toBe('');
        expect(item.failedKinds).toEqual([]);
        expect(sync.deliverySyncDuplicateCount.value).toBe(1);
        expect(sync.deliverySyncSuccessCount.value).toBe(0);
        expect(sync.deliverySyncFailedCount.value).toBe(0);
        expect(sync.deliverySyncHasFailed.value).toBe(false);
        expect(sync.deliverySyncStatusLabel(item.status)).toBe('Do not upload again');
        expect(sync.deliverySyncStatusClass(item.status)).toBe('pill-status--processing');
        expect(sync.deliverySyncItemMessage(item)).toBe('');
        expect(calls.length).toBe(1);
    });

    it('treats a mix of unchanged and saved documents as a success', async () => {
        const sync = makeSync();
        mockFetch((call) =>
            reply(200, mixedBody(call.body.recording_ids[0], ['unchanged', 'saved'])));
        sync.openDeliverySyncModal([{ id: 1 }]);
        await sync.confirmDeliverySync();
        expect(sync.deliverySyncItems.value[0].status).toBe('success');
        expect(sync.deliverySyncSuccessCount.value).toBe(1);
        expect(sync.deliverySyncDuplicateCount.value).toBe(0);
    });

    it('keeps ok responses without documents as success, not duplicate', async () => {
        const sync = makeSync();
        mockFetch((call) => {
            const id = call.body.recording_ids[0];
            if (id === 1) {
                return reply(200, { results: [{ recording_id: 1, ok: true, documents: [] }] });
            }
            if (id === 2) return reply(200, { results: [{ recording_id: 2, ok: true }] });
            return reply(200, { results: [{ recording_id: 3, ok: true, documents: null }] });
        });
        sync.openDeliverySyncModal([{ id: 1 }, { id: 2 }, { id: 3 }]);
        await sync.confirmDeliverySync();
        expect(sync.deliverySyncItems.value.map(i => i.status))
            .toEqual(['success', 'success', 'success']);
        expect(sync.deliverySyncDuplicateCount.value).toBe(0);
    });

    it('counts duplicate rows and never retries them', async () => {
        const sync = makeSync();
        let failOnce = true;
        const calls = mockFetch((call) => {
            const id = call.body.recording_ids[0];
            if (id === 1) return reply(200, unchangedBody(1));
            if (id === 2 && failOnce) {
                failOnce = false;
                return reply(200, failedBody(2, 'delivery_sync_no_content'));
            }
            return reply(200, savedBody(id));
        });
        sync.openDeliverySyncModal([{ id: 1 }, { id: 2 }, { id: 3 }]);
        await sync.confirmDeliverySync();
        expect(sync.deliverySyncItems.value.map(i => i.status))
            .toEqual(['duplicate', 'failed', 'success']);
        expect(sync.deliverySyncDuplicateCount.value).toBe(1);
        expect(sync.deliverySyncSuccessCount.value).toBe(1);
        expect(sync.deliverySyncFailedCount.value).toBe(1);
        expect(sync.deliverySyncHasFailed.value).toBe(true);
        expect(calls.length).toBe(3);

        await sync.retryFailedDeliverySync();
        expect(calls.length).toBe(4);
        expect(calls[3].body.recording_ids).toEqual([2]);
        expect(sync.deliverySyncItems.value.map(i => i.status))
            .toEqual(['duplicate', 'success', 'success']);
        expect(sync.deliverySyncDuplicateCount.value).toBe(1);
        expect(sync.deliverySyncSuccessCount.value).toBe(2);
        expect(sync.deliverySyncFailedCount.value).toBe(0);
    });

    it('labels statuses and failed kinds in the user language', () => {
        const sync = makeSync();
        expect(['pending', 'sending', 'success', 'duplicate', 'failed', 'other']
            .map(sync.deliverySyncStatusLabel))
            .toEqual(['Waiting', 'Sending', 'Sent', 'Do not upload again', 'Failed', '']);
        expect(sync.deliverySyncStatusClass('sending')).toBe('pill-status--processing');
        expect(sync.deliverySyncStatusClass('success')).toBe('pill-status--success');
        expect(sync.deliverySyncStatusClass('duplicate')).toBe('pill-status--processing');
        expect(sync.deliverySyncStatusClass('failed')).toBe('pill-status--danger');
        expect(sync.deliverySyncStatusClass('pending')).toBe('pill-status--pending');
        expect(sync.deliverySyncItemMessage(null)).toBe('');
    });
});
