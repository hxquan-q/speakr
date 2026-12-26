/**
 * Send recordings to the delivery platform (templates/components/delivery-sync-modal.html).
 *
 * The dialog first lists the recordings and what will be sent, then sends
 * them one at a time (POST /admin/delivery-sync/send with
 * {recording_ids: [id]}) so every row shows its own progress and result.
 * A failed recording never stops the ones after it; failed rows can be
 * retried on their own. Closing the dialog stops the rows not sent yet (the
 * request in flight finishes but the loop stops); the results already
 * collected stay until the next open.
 *
 * The rules of the server are in src/services/delivery_sync.py; the errors
 * carry stable codes whose words live under server.apiError.*.
 */

const t = (key, params) => (window.i18n ? window.i18n.t(key, params) : key);

export function useDeliverySync({ csrfToken }) {
    const { ref, computed, nextTick } = Vue;

    const showDeliverySyncModal = ref(false);
    const deliverySyncPhase = ref('confirm'); // confirm | running | done
    const deliverySyncBusy = ref(false);
    // { id, title, status: 'pending'|'sending'|'success'|'duplicate'|'failed', code, message, failedKinds }
    const deliverySyncItems = ref([]);

    // Bumped when a run starts and when the dialog opens again, so a request
    // that finishes later never writes into another run's rows.
    let activeRun = 0;

    const readJson = async (response) => {
        try { return await response.json(); } catch (_) { return {}; }
    };

    // The code's words come from server.apiError.<code>; the fallback is only
    // used when the catalogue has no entry for an unknown code.
    const errorText = (code, fallback) => {
        if (!code) return fallback || t('deliverySync.failed');
        const key = 'server.apiError.' + code;
        const text = t(key);
        return !text || text === key ? (fallback || t('deliverySync.failed')) : text;
    };

    const focusModal = () => {
        if (typeof document === 'undefined') return;
        document.querySelector('[data-delivery-sync-modal]')?.focus();
    };

    // ---- rows ---------------------------------------------------------------

    const deliverySyncStatusLabel = (status) => {
        if (status === 'pending') return t('deliverySync.status.pending');
        if (status === 'sending') return t('deliverySync.status.sending');
        if (status === 'success') return t('deliverySync.status.success');
        if (status === 'duplicate') return t('deliverySync.status.duplicate');
        if (status === 'failed') return t('deliverySync.status.failed');
        return '';
    };

    const deliverySyncStatusClass = (status) => {
        if (status === 'sending') return 'pill-status--processing';
        if (status === 'success') return 'pill-status--success';
        if (status === 'duplicate') return 'pill-status--processing';
        if (status === 'failed') return 'pill-status--danger';
        return 'pill-status--pending';
    };

    const kindLabel = (kind) => {
        if (kind === 'transcript') return t('deliverySync.kind.transcript');
        if (kind === 'summary') return t('deliverySync.kind.summary');
        return '';
    };

    const deliverySyncItemMessage = (item) => {
        if (!item || item.status !== 'failed') return '';
        let message = item.message || t('deliverySync.failed');
        const kinds = (item.failedKinds || []).map(kindLabel).filter(Boolean);
        if (kinds.length > 0) {
            message += ' ' + t('deliverySync.failedDocs', { kinds: kinds.join(', ') });
        }
        return message;
    };

    const failedKindsOf = (result) => {
        if (!result || result.code !== 'delivery_sync_document_failed'
            || !Array.isArray(result.documents)) return [];
        return result.documents
            .filter(doc => doc && doc.status === 'failed'
                && (doc.kind === 'transcript' || doc.kind === 'summary'))
            .map(doc => doc.kind);
    };

    const toItem = (recording) => {
        const id = Number(recording && recording.id);
        const title = String((recording && recording.title) || '').trim() || `Recording ${id}`;
        return { id, title, status: 'pending', code: '', message: '', failedKinds: [] };
    };

    const deliverySyncSelectedCount = computed(() => deliverySyncItems.value.length);
    const deliverySyncSuccessCount = computed(() =>
        deliverySyncItems.value.filter(item => item.status === 'success').length);
    const deliverySyncFailedCount = computed(() =>
        deliverySyncItems.value.filter(item => item.status === 'failed').length);
    const deliverySyncDuplicateCount = computed(() =>
        deliverySyncItems.value.filter(item => item.status === 'duplicate').length);
    const deliverySyncHasFailed = computed(() => deliverySyncFailedCount.value > 0);
    const deliverySyncConfirmEnabled = computed(() =>
        !deliverySyncBusy.value && deliverySyncPhase.value === 'confirm'
        && deliverySyncItems.value.length > 0);

    // ---- sending ------------------------------------------------------------

    const allDocumentsUnchanged = (result) =>
        Array.isArray(result.documents) && result.documents.length > 0
        && result.documents.every(doc => doc && doc.status === 'unchanged');

    const applyResult = (item, result) => {
        if (result && result.ok) {
            item.status = allDocumentsUnchanged(result) ? 'duplicate' : 'success';
            item.code = '';
            item.message = '';
            item.failedKinds = [];
            return;
        }
        const code = (result && result.code) || 'delivery_sync_failed';
        item.status = 'failed';
        item.code = code;
        item.message = (result && result.error) || errorText(code);
        item.failedKinds = failedKindsOf(result);
    };

    const sendOne = async (item, run) => {
        item.status = 'sending';
        item.code = '';
        item.message = '';
        item.failedKinds = [];
        try {
            const response = await fetch('/admin/delivery-sync/send', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken.value },
                body: JSON.stringify({ recording_ids: [item.id] }),
            });
            const data = await readJson(response);
            if (run !== activeRun) return;
            if (!response.ok) {
                item.status = 'failed';
                item.code = data.code || '';
                item.message = data.error || errorText(data.code);
                return;
            }
            const result = Array.isArray(data.results) ? data.results[0] : null;
            applyResult(item, result);
        } catch (_) {
            if (run !== activeRun) return;
            item.status = 'failed';
            item.code = 'network';
            item.message = t('deliverySync.networkError');
            item.failedKinds = [];
        }
    };

    const runQueue = async (run, items) => {
        if (deliverySyncBusy.value || items.length === 0) return;
        deliverySyncBusy.value = true;
        deliverySyncPhase.value = 'running';
        try {
            for (const item of items) {
                if (run !== activeRun || !showDeliverySyncModal.value) break;
                await sendOne(item, run);
            }
        } finally {
            if (run === activeRun) {
                deliverySyncBusy.value = false;
                deliverySyncPhase.value = 'done';
            }
        }
    };

    const confirmDeliverySync = async () => {
        if (!deliverySyncConfirmEnabled.value) return;
        const run = ++activeRun;
        await runQueue(run, deliverySyncItems.value.slice());
    };

    const retryFailedDeliverySync = async () => {
        if (deliverySyncBusy.value) return;
        const failed = deliverySyncItems.value.filter(item => item.status === 'failed');
        if (failed.length === 0) return;
        for (const item of failed) {
            item.status = 'pending';
            item.code = '';
            item.message = '';
            item.failedKinds = [];
        }
        const run = ++activeRun;
        await runQueue(run, failed);
    };

    // ---- open / close -------------------------------------------------------

    const openDeliverySyncModal = (recordings) => {
        activeRun += 1;
        deliverySyncItems.value = (Array.isArray(recordings) ? recordings : [])
            .map(toItem)
            .filter(item => Number.isFinite(item.id) && item.id > 0);
        deliverySyncPhase.value = 'confirm';
        deliverySyncBusy.value = false;
        showDeliverySyncModal.value = true;
        nextTick(focusModal);
    };

    const closeDeliverySyncModal = () => {
        showDeliverySyncModal.value = false;
        deliverySyncBusy.value = false;
    };

    return {
        showDeliverySyncModal,
        deliverySyncPhase,
        deliverySyncBusy,
        deliverySyncItems,
        deliverySyncSelectedCount,
        deliverySyncSuccessCount,
        deliverySyncFailedCount,
        deliverySyncDuplicateCount,
        deliverySyncHasFailed,
        deliverySyncConfirmEnabled,
        deliverySyncStatusLabel,
        deliverySyncStatusClass,
        deliverySyncItemMessage,
        openDeliverySyncModal,
        confirmDeliverySync,
        retryFailedDeliverySync,
        closeDeliverySyncModal,
    };
}
