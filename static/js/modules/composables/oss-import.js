/**
 * Import from OSS dialog (templates/components/oss-import-modal.html).
 *
 * Lists the audio/video objects under the server's OSS inbox prefix
 * (GET /admin/oss-import/files, paged with offset/limit) and imports the
 * ticked ones one key at a time (POST /admin/oss-import/import with
 * {keys: [key]}), so every row shows its own result as soon as it
 * arrives. Closing the page stops the keys not sent yet.
 *
 * Results the ledger already knows (already imported, being imported by
 * someone else) are shown as states, never as retryable failures. After a
 * run the list is reloaded from the top: imported rows are gone and the
 * old offset would skip files.
 *
 * The rules of the server are in src/services/oss_import.py; the errors
 * carry stable codes whose words live under server.apiError.*.
 */

const t = (key, params) => (window.i18n ? window.i18n.t(key, params) : key);

const LIST_LIMIT = 100;

// Status badge wording keys and colours (the server's list states plus the
// local result states).
const BADGE_CLASSES = {
    new: 'pill-status--info',
    failed: 'pill-status--danger',
    importing: 'pill-status--processing',
    in_progress: 'pill-status--processing',
    imported: 'pill-status--success',
    uploading: 'pill-status--warn',
};

export function useOssImport({ csrfToken, onImported }) {
    const { ref, reactive, computed, nextTick } = Vue;

    const showOssImportModal = ref(false);
    const ossImportLoading = ref(false);
    const ossImportError = ref('');
    const ossImportDisabled = ref(false);
    const ossImportDisabledCode = ref('');
    const ossImportFiles = ref([]);
    const ossImportTotal = ref(0);
    const ossImportHasMore = ref(false);
    const ossImportOffset = ref(0);
    const ossImportBusy = ref(false);
    // key -> { state: 'importing'|'imported'|'in_progress'|'failed', code, message? }
    const ossImportResults = reactive({});
    const ossImportSelected = ref(new Set());
    const ossImportLimit = LIST_LIMIT;

    const headers = () => ({ 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken.value });

    const readJson = async (response) => {
        try { return await response.json(); } catch (_) { return {}; }
    };

    // The code's words come from server.apiError.<code>; the fallback is only
    // used when the catalogue has no entry for an unknown code.
    const errorText = (code, fallback) => {
        if (!code) return fallback || t('ossImport.failed');
        const key = 'server.apiError.' + code;
        const text = t(key);
        return !text || text === key ? (fallback || t('ossImport.failed')) : text;
    };

    // ---- row state ---------------------------------------------------------

    const resultOf = (key) => ossImportResults[key] || null;

    // The row's status: the local result first, then the server's list state.
    const ossImportRowStatus = (file) => {
        const result = resultOf(file.key);
        if (result && result.state !== 'failed') return result.state;
        if (result) return 'failed';
        if (file.modified_recently) return 'uploading';
        return file.status || 'new';
    };

    const ossImportRowStatusLabel = (file) => t('ossImport.status.' + ossImportRowStatus(file));

    const ossImportRowBadgeClass = (file) => BADGE_CLASSES[ossImportRowStatus(file)] || 'pill-status--info';

    const ossImportRowMessage = (file) => {
        const result = resultOf(file.key);
        if (result && result.state === 'failed') return result.message || errorText(result.code);
        if (result && result.state === 'imported' && result.code === 'oss_import_already_imported') {
            return t('server.apiError.oss_import_already_imported');
        }
        if (result && result.state === 'in_progress') return errorText('oss_import_in_progress');
        if (!result && file.status === 'failed' && file.error) return errorText(file.error);
        return '';
    };

    // A row can be ticked while it is new or failed and not freshly uploaded.
    const ossImportCanSelect = (file) => {
        const status = ossImportRowStatus(file);
        return (status === 'new' || status === 'failed') && !file.modified_recently;
    };

    const ossImportIsSelected = (key) => ossImportSelected.value.has(key);

    const selectableKeys = computed(() =>
        ossImportFiles.value.filter(ossImportCanSelect).map(file => file.key));
    const ossImportAllSelected = computed(() => {
        const keys = selectableKeys.value;
        return keys.length > 0 && keys.every(key => ossImportSelected.value.has(key));
    });
    const ossImportSelectedCount = computed(() => ossImportSelected.value.size);
    const ossImportSelectedBytes = computed(() => {
        let total = 0;
        for (const file of ossImportFiles.value) {
            if (ossImportSelected.value.has(file.key)) total += Number(file.size) || 0;
        }
        return total;
    });
    const ossImportHasFailed = computed(() =>
        ossImportFiles.value.some(file => ossImportRowStatus(file) === 'failed'));
    const ossImportDisabledMessage = computed(() => errorText(
        ossImportDisabledCode.value, t('ossImport.disabled')));

    const formatSize = (bytes) => (window.i18n?.formatFileSize
        ? window.i18n.formatFileSize(bytes)
        : `${Number(bytes) || 0} B`);

    const formatTime = (value) => {
        if (!value) return '';
        const date = new Date(value);
        if (Number.isNaN(date.getTime())) return String(value);
        return window.i18n?.formatDate
            ? window.i18n.formatDate(date, { year: 'numeric', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })
            : date.toLocaleString(window.i18n?.getIntlLocale?.());
    };

    const ossImportSelectedSummary = computed(() => {
        const count = ossImportSelectedCount.value;
        if (count === 0) return t('ossImport.nothingSelected');
        return t('ossImport.selectedSummary', { count, size: formatSize(ossImportSelectedBytes.value) });
    });

    // ---- selection ---------------------------------------------------------

    const dropSelected = (key) => {
        if (!ossImportSelected.value.has(key)) return;
        const next = new Set(ossImportSelected.value);
        next.delete(key);
        ossImportSelected.value = next;
    };

    const toggleOssImportKey = (key) => {
        if (ossImportBusy.value) return;
        const file = ossImportFiles.value.find(item => item.key === key);
        if (!file || !ossImportCanSelect(file)) return;
        const next = new Set(ossImportSelected.value);
        if (next.has(key)) next.delete(key); else next.add(key);
        ossImportSelected.value = next;
    };

    const toggleAllOssImport = () => {
        if (ossImportBusy.value) return;
        const keys = selectableKeys.value;
        ossImportSelected.value = new Set(ossImportAllSelected.value ? [] : keys);
    };

    // ---- the list ----------------------------------------------------------

    // Tick/result state only survives for keys still in the reloaded list.
    const prune = (files) => {
        const present = new Set(files.map(file => file.key));
        ossImportSelected.value = new Set([...ossImportSelected.value].filter(key => present.has(key)));
        for (const key of Object.keys(ossImportResults)) {
            if (!present.has(key)) delete ossImportResults[key];
        }
    };

    const applyPage = (data, append, offset) => {
        const incoming = Array.isArray(data.files) ? data.files : [];
        const files = append ? [...ossImportFiles.value] : [];
        const seen = new Set(files.map(file => file.key));
        for (const file of incoming) {
            if (seen.has(file.key)) continue;
            seen.add(file.key);
            files.push(file);
        }
        ossImportFiles.value = files;
        ossImportTotal.value = Number(data.total) || files.length;
        ossImportHasMore.value = !!data.has_more;
        ossImportOffset.value = offset + incoming.length;
        prune(files);
    };

    const loadOssImportFiles = async (append = false) => {
        if (ossImportLoading.value) return;
        ossImportLoading.value = true;
        ossImportError.value = '';
        const offset = append ? ossImportOffset.value : 0;
        let response;
        let data;
        try {
            response = await fetch(`/admin/oss-import/files?limit=${ossImportLimit}&offset=${offset}`, {
                headers: headers(),
            });
            data = await readJson(response);
        } catch (_) {
            ossImportError.value = t('ossImport.networkError');
            ossImportLoading.value = false;
            return;
        }
        try {
            if (!response.ok) {
                ossImportError.value = data.error || t('ossImport.loadFailed');
                return;
            }
            if (!data.enabled) {
                ossImportDisabled.value = true;
                ossImportDisabledCode.value = data.config_error || data.error || '';
                ossImportFiles.value = [];
                ossImportTotal.value = 0;
                ossImportHasMore.value = false;
                prune([]);
                return;
            }
            ossImportDisabled.value = false;
            ossImportDisabledCode.value = '';
            applyPage(data, append, offset);
        } finally {
            ossImportLoading.value = false;
        }
    };

    const loadMoreOssImport = async () => {
        if (!ossImportHasMore.value) return;
        await loadOssImportFiles(true);
    };

    // ---- importing ---------------------------------------------------------

    const recordResult = (key, result) => {
        const code = result.error_code || result.code || '';
        if (result.status === 'imported') {
            ossImportResults[key] = { state: 'imported', recording_id: result.recording_id };
            dropSelected(key);
            return;
        }
        if (code === 'oss_import_already_imported') {
            ossImportResults[key] = { state: 'imported', code };
            dropSelected(key);
            return;
        }
        if (code === 'oss_import_in_progress') {
            ossImportResults[key] = { state: 'in_progress', code };
            dropSelected(key);
            return;
        }
        ossImportResults[key] = {
            state: 'failed', code: code || 'oss_import_failed',
            message: result.error || errorText(code),
        };
    };

    const importOne = async (key) => {
        ossImportResults[key] = { state: 'importing' };
        try {
            const response = await fetch('/admin/oss-import/import', {
                method: 'POST', headers: headers(), body: JSON.stringify({ keys: [key] }),
            });
            const data = await readJson(response);
            if (!response.ok) {
                ossImportResults[key] = { state: 'failed', code: data.code, message: data.error || errorText(data.code) };
                return;
            }
            const result = Array.isArray(data.results) ? data.results[0] : null;
            if (!result) {
                ossImportResults[key] = { state: 'failed', code: 'oss_import_failed', message: errorText('oss_import_failed') };
                return;
            }
            recordResult(key, result);
        } catch (_) {
            ossImportResults[key] = { state: 'failed', code: 'network', message: t('ossImport.networkError') };
        }
    };

    // One key at a time; a failure never stops the keys after it.
    const runImport = async (keys) => {
        if (ossImportBusy.value) return;
        const present = new Set(ossImportFiles.value.map(file => file.key));
        const queue = keys.filter(key => present.has(key));
        if (queue.length === 0) return;
        ossImportBusy.value = true;
        try {
            for (const key of queue) await importOne(key);
        } finally {
            ossImportBusy.value = false;
        }
        const imported = queue.some(key => resultOf(key)?.state === 'imported');
        await loadOssImportFiles(false);
        // The reload disables the clicked controls, so the focus falls to
        // <body> and Esc no longer reaches the dialog; put it back on the
        // overlay while the dialog is still open.
        if (showOssImportModal.value) {
            nextTick(() => document.querySelector('[data-oss-import-modal]')?.focus());
        }
        if (imported) await onImported();
    };

    const importSelectedOss = async () => {
        const keys = [...ossImportSelected.value];
        await runImport(keys);
    };

    const retryOssImportKey = async (key) => {
        await runImport([key]);
    };

    const retryFailedOssImport = async () => {
        const keys = ossImportFiles.value
            .filter(file => ossImportRowStatus(file) === 'failed')
            .map(file => file.key);
        await runImport(keys);
    };

    // ---- open / close ------------------------------------------------------

    const openOssImport = async () => {
        showOssImportModal.value = true;
        // The overlay takes the focus so Esc closes the dialog even before
        // the user clicks inside it.
        nextTick(() => document.querySelector('[data-oss-import-modal]')?.focus());
        ossImportError.value = '';
        ossImportDisabled.value = false;
        ossImportDisabledCode.value = '';
        ossImportFiles.value = [];
        ossImportTotal.value = 0;
        ossImportHasMore.value = false;
        ossImportOffset.value = 0;
        ossImportSelected.value = new Set();
        for (const key of Object.keys(ossImportResults)) delete ossImportResults[key];
        await loadOssImportFiles(false);
    };

    const closeOssImport = () => {
        showOssImportModal.value = false;
    };

    return {
        showOssImportModal,
        ossImportLoading,
        ossImportError,
        ossImportDisabled,
        ossImportDisabledMessage,
        ossImportFiles,
        ossImportTotal,
        ossImportHasMore,
        ossImportLimit,
        ossImportBusy,
        ossImportSelected,
        ossImportResults,
        ossImportSelectedCount,
        ossImportSelectedBytes,
        ossImportSelectedSummary,
        ossImportAllSelected,
        ossImportHasFailed,
        openOssImport,
        closeOssImport,
        loadOssImportFiles,
        loadMoreOssImport,
        toggleOssImportKey,
        toggleAllOssImport,
        importSelectedOss,
        retryOssImportKey,
        retryFailedOssImport,
        ossImportCanSelect,
        ossImportIsSelected,
        ossImportRowStatus,
        ossImportRowStatusLabel,
        ossImportRowBadgeClass,
        ossImportRowMessage,
        ossImportFormatSize: formatSize,
        ossImportFormatTime: formatTime,
    };
}
