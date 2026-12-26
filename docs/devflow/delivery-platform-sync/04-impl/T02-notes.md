# T02 前端实现 notes

工作区：隔离 worktree `<worktree>`（分支 `feat/delivery-platform-sync`，基线 `6b7213c` + T01 未提交改动）。未改任何测试/`conftest.py`，未 commit/push。

## 改动文件

新增（物理行数 ≤500，控制流嵌套 ≤3）：
- `templates/components/delivery-sync-modal.html`（109 行）：确认/运行-完成两态弹窗；overlay `data-delivery-sync-modal`、`role="dialog"`、`aria-modal="true"`、`tabindex="-1"`、`@click.self`/`@keydown.esc.stop`；确认态数量与标题列表、说明；逐行 `data-delivery-sync-item` + `:data-delivery-sync-status`、状态 pill、失败原因（含失败文档类型）；页脚汇总成功/失败数、`data-delivery-sync-confirm`、`data-delivery-sync-retry`、`data-delivery-sync-close`（头部 X，始终唯一且可用）、`data-delivery-sync-close-footer`；无内联 style。
- `static/js/modules/composables/delivery-sync.js`（227 行）：`useDeliverySync({ csrfToken })`；状态 `showDeliverySyncModal`/`deliverySyncPhase`/`deliverySyncBusy`/`deliverySyncItems`（`{id,title,status,code,message,failedKinds}`）；计算 `deliverySyncSelectedCount`/`deliverySyncSuccessCount`/`deliverySyncFailedCount`/`deliverySyncHasFailed`/`deliverySyncConfirmEnabled`；`openDeliverySyncModal`（Number(id)、标题回退 `Recording <id>`、重置并 nextTick 聚焦）、`confirmDeliverySync`（逐条串行 `POST /admin/delivery-sync/send`，body `{recording_ids:[id]}`，JSON + `X-CSRFToken`；单条失败不中断；busy 防重）、`retryFailedDeliverySync`（仅 failed 重置 pending 重跑）、`closeDeliverySyncModal`（停止后续未发项，当前请求完成后停，已出结果保留至下次打开重置）；错误文本优先服务端 `error`，否则 `server.apiError.<code>`，再回退 `deliverySync.failed`；`delivery_sync_document_failed` 从 `result.documents` 取 `status==='failed'` 的 `kind` 映射 `deliverySync.kind.*` 附在失败原因后；fetch 异常 `code:'network'` + `deliverySync.networkError`。

修改：
- `templates/components/detail/desktop-right-panel.html`（+11，146 行）：`.tabs-bar__actions` 内新增 `[data-delivery-sync-open]`，Jinja `show_delivery_sync_button` 守卫（`current_user.is_authenticated and show_delivery_sync_button is defined and show_delivery_sync_button`），`v-if="!selectedRecording.incognito"`，icon + `title/aria-label`=`deliverySync.action`，`@click="openDeliverySyncModal([selectedRecording])"`；不依赖 summary 存在。
- `templates/components/sidebar.html`（+8，294 行）：`data-bulk-bar` 内、删除按钮分隔之前新增 `[data-delivery-sync-bulk]`，同一 Jinja 守卫（随批量栏在 `selectedCount > 0` 时显示），`@click="openDeliverySyncModal(selectedRecordings)"`，icon + `title/aria-label`。
- `templates/components/oss-import-modal.html`（+7，148 行）：行元信息区 `v-if="file.date_dir"` 显示 `[data-oss-import-date]` 原样日期（不换算时区），`title`/`aria-label`=`t('ossImport.dateDir', { date: file.date_dir })`；为空不渲染。
- `templates/index.html`（+1，266 行）：include `components/delivery-sync-modal.html`。
- `static/js/app.modular.js`（+6，5714 行；已批准豁免）：import `useDeliverySync`、`const deliverySyncComposable = useDeliverySync({ csrfToken })`、return 展开 `...deliverySyncComposable`。
- `static/locales/{en,de,es,fr,lv,pt-BR,ru,zh}.json`：新增顶层 `deliverySync.*`（action/title/hint/confirmHint/selectedCount/send/sending/cancel/close/retryFailed/successCount/failedCount/failedDocs/networkError/failed/status.*/kind.*）与 `ossImport.dateDir`；未重复添加 `server.apiError.delivery_sync_*`（T01 已加）。

未改：T01 后端模块、`src/`、测试、`conftest.py`、`oss-import.js`。

## 验证证据（真实执行）

Windows 下 pytest 需先注入 POSIX shim（仓库外 stdin 脚本，无文件残留：`fcntl.flock`、`os.geteuid`、`os.O_NOFOLLOW` 后 `pytest.main`）；下述 pytest 均用 `<venv-python>` 在 `<worktree>` 执行。

1. 语法检查：
   - `node --version` → `v24.21.0`
   - `node --check static/js/modules/composables/delivery-sync.js` → exit 0
   - `node --check static/js/app.modular.js` → exit 0

2. `pytest -q tests/test_localization.py tests/test_audit_log_coverage.py` → `1 failed, 103 passed`。
   唯一失败 `tests/test_localization.py::test_no_local_file_size_formatter`（`src/api/api_v1.py:100`），为 T01 notes 已记录的既有基线失败，本票未触碰该文件；`tests/test_localization.py` 单跑 `1 failed, 93 passed`。

3. `pytest -q tests/test_admin_template_nesting.py tests/test_ui_theme_slots.py tests/test_page_assets.py` → `3 failed, 152 passed, 1 skipped`。
   - `test_admin_template_nesting.py` 全部通过。
   - 3 个失败均与本次改动无关的 Windows 路径分隔符测试问题：
     - `test_ui_theme_slots.py::test_every_slot_is_placed_once_and_only_registered_slots_are_used`：`transcript-turn` 同时出现在 `share.html` 与 `desktop-transcription-panel.html`，`SECOND_PLACES` 用 `/` 而 Windows `relpath` 用 `\` 未过滤。
     - `test_page_assets.py::test_format_detection_is_declared_once_in_the_include_of_every_page`：`declared` 返回 `includes\theme_account.html`，断言用 `/`。
     - `test_page_assets.py::test_one_apply_theme_definition_is_shared_by_every_page`：同上路径分隔符。
   - 跳过 `test_page_assets.py::test_compiled_stylesheet_has_the_template_classes`：`static/css/tailwind.css` 未构建（`run scripts/build_css.sh`）。
   - `test_page_assets.py` 其余渲染页测试（含 `/` 首页渲染、i18n bootstrap）全部通过。

4. `pytest -q tests/test_env_config_contract.py` → `10 passed`。

5. 翻译键与 locale 一致性（inline Python）：8 个 locale 相对 `en.json` 缺失 0 / 多余 0；新增模板与 JS 引用的 `deliverySync.*`（21 个静态键）、`ossImport.dateDir`、`server.apiError.*` 均存在；不可见动态拼接已改为显式分支（`deliverySyncStatusLabel`/`kindLabel`），`server.apiError.<code>` 回退按 oss-import 模式处理。

6. Composable 行为冒烟（inline `node --input-type=module`，stub `Vue`/`window.i18n`/`fetch`，无文件残留）→ `COMPOSABLE_SMOKE_OK`。覆盖：串行请求顺序与 body `{"recording_ids":[1]}`/`[2]`、`X-CSRFToken` 与 `Content-Type`、成功/失败计数与 `data-delivery-sync-document_failed` 失败 kind 文案、重试仅重发 failed、运行中关闭后仅当前请求完成且结果保留/未发项仍 pending、重开重置、HTTP 非 2xx 的 `error`/`code` 回退、fetch 异常网络文案、`results` 缺失回退 `delivery_sync_failed`。

7. 未运行项：`static/vendor/js/vue.global.js` 与 `static/css/tailwind.css` 在本 worktree 不存在（构建产物），未安装依赖，故未做 Node 端 Vue 模板编译与真实浏览器核对；按票由 ③ testing / 真实浏览器（PC 1280 + 375）补齐。

## Open questions

无。
