# 02 技术方案（delivery-platform-sync）

基线：上一票 `oss-auto-import` 本地提交 `6b7213c`（在 `feat/oss-auto-import`，基于 77a018d），本 feature 分支 `feat/delivery-platform-sync` 已 ff-only 快进到该提交并在隔离 worktree 开发（见 §6）；档位 standard。契约以 `01-spec.md` 与 `research/platform-api-draft.md`（含平台侧回执与 recording_uid 更正）为准。

## 1. 总体结构

```
前端（admin + DELIVERY_PLATFORM_ENABLED，index() 传 show_delivery_sync_button）
  desktop-right-panel.html 详情按钮 [data-delivery-sync-open] ─┐
  sidebar.html 批量栏按钮 [data-delivery-sync-bulk] ────────┤→ delivery-sync-modal.html
  oss-import-modal.html 行内日期 [data-oss-import-date]       │   composables/delivery-sync.js
                                                              │   POST /admin/delivery-sync/send
                                                              ▼
src/api/delivery_sync.py（新 blueprint，login_required + is_admin + CSRF，参数校验，错误码翻译）
  └→ src/services/delivery_sync.py（编排：配置门禁、逐条权限/载荷/调用/审计/结果）
        ├→ src/services/delivery_sync_documents.py（原文/摘要 md、元数据、文件名、大小、oss_key/date_dir）
        ├→ src/services/delivery_platform_client.py（env 配置、httpx Bearer POST、错误映射、安全日志）
        ├→ src/services/oss_key_dates.py（date_dir_of_key，与 oss_import 共用）
        └→ src/services/audit.py（EVENTS 新增 recording.delivery_synced）
src/services/oss_import.py（_object_summary 增 'date_dir'）
```

不新增数据库表/列，不新增后台线程，不修改 `src/api/admin.py`、`src/api/oss_import.py`、S3/FunASR/下载路由。

## 2. 模块划分与体量预估

| 文件 | 类型 | 职责 | 预计体量 | 嵌套 | 约束 |
|---|---|---|---|---|---|
| `src/services/oss_key_dates.py` | 新 | `date_dir_of_key(key)`：取文件名之前最后一个合法 `YYYY-MM-DD` 段（`date.fromisoformat` 校验） | ~35 行 | ≤2 | ok |
| `src/services/delivery_platform_client.py` | 新 | `SyncConfig`/`load_config()`（ENABLED/BASE_URL/API_KEY(secret_from_env)/TIMEOUT，每次现读、URL 校验、去尾斜杠）；`send_documents(config, payload)`：httpx POST Bearer、`httpx.Timeout(seconds)`（连接/读/写/池各自计时，非总墙钟）、`follow_redirects=False`、`trust_env=False`、TLS 校验默认开、不自动重试；响应解析与错误分类；日志只记状态码/异常类名 | ~160 行 | ≤3 | ok |
| `src/services/delivery_sync_documents.py` | 新 | `build_payload(recording)`：生成 `recording_uid`（`r<id>-<created_at UTC YYYYMMDDTHHMMSSffffffZ>`，created_at 缺失用固定值 `19700101T000000000000Z`，不用 updated_at）、查询台账取 `oss_key`、本地日期/`date_dir`、元数据行、原文/摘要正文（复用 `format_transcription_with_template`/`absolutize_markdown_links`/`link_base_url`）、文件名清洗/限长（<标题>_<日期>_<人物>_原文/摘要.md）、1 MiB 检查；返回 `(payload, error_code)` | ~235 行 | ≤3 | ok |
| `src/services/delivery_sync.py` | 新 | `MAX_RECORDINGS_PER_REQUEST=50`；`sync_recordings(user, ids)`：功能/配置门禁 → 逐条加载 Recording、按 `recording_access` 查 VIEW 权限、构载荷、调用 client、写审计 `recording.delivery_synced`、返回结果列表；异常按条兜住为 `delivery_sync_failed`，日志脱敏 | ~170 行 | ≤3 | ok |
| `src/api/delivery_sync.py` | 新 | Blueprint `delivery_sync_bp`：`POST /admin/delivery-sync/send`；`json_object_body()` + `is_int_list` 校验 `recording_ids`（1..50、正整数）；非管理员 403 `admin_required`；功能关/未配置 503；结果 code→`api_error` 本地化映射（仿 oss_import `_MESSAGES`）；`_logged_failure` 只记异常类名+ref | ~130 行 | ≤3 | ok |
| `src/services/oss_import.py` | 改 | 引入 `date_dir_of_key`，`_object_summary` 增 `'date_dir'` | +~4 行（413→~417） | 不增 | ok |
| `src/utils/secret_env.py` | 改 | `SECRET_NAMES` 加 `'DELIVERY_PLATFORM_API_KEY'` | +1 行（144→145） | — | ok |
| `src/services/audit.py` | 改 | `EVENTS` 加 `'recording.delivery_synced': ('access', frozenset({'count', 'code'}))` | +1 行 | — | **现 1131 行 >500 → 豁免** |
| `src/app.py` | 改 | import + `app.register_blueprint(delivery_sync_bp)` | +~3 行 | — | **现 1358 行 >500 → 豁免** |
| `src/api/recordings.py` | 改 | `index()` 计算并传 `show_delivery_sync_button`（管理员且 enabled；错误配置仍显示） | +~7 行 | — | **现 4243 行 >500 → 豁免** |
| `config/env.example` | 改 | 新增 4 个 env 说明（含 Default 行；key 默认空） | +~22 行 | — | 配置类（按住例列出） |
| `templates/components/delivery-sync-modal.html` | 新 | 发送弹窗：确认/进行/完成态、逐条状态与失败原因、重试失败项、关闭；Esc/遮罩/关闭按钮；`data-delivery-sync-*` 钩子；移除固定 inline `style` 以免触发主题槽位测试 | ~140 行 | — | ok |
| `static/js/modules/composables/delivery-sync.js` | 新 | `useDeliverySync({ csrfToken })`：弹窗/条目状态、`openDeliverySyncModal(recordings)`、确认后逐条串行 POST（每请求 `{recording_ids:[id]}`）、失败不中断、`retryFailedDeliverySync()`、关闭停止未发项、busy 防重、错误文案读 `server.apiError.<code>`、`delivery_sync_document_failed` 显示失败文档类型 | ~280 行 | ≤3 | ok |
| `templates/index.html` | 改 | include 新弹窗（+1 行） | +1 行（265→266） | — | ok |
| `templates/components/detail/desktop-right-panel.html` | 改 | `.tabs-bar__actions` 内加按钮 `data-delivery-sync-open`（Jinja `show_delivery_sync_button` + `v-if="!selectedRecording.incognito"`，`@click="openDeliverySyncModal([selectedRecording])"`，`aria-label`/title `deliverySync.action`）；tabs-fit 溢出自动收纳 | +~10 行（135→~145） | — | ok |
| `templates/components/sidebar.html` | 改 | `data-bulk-bar` 内加批量按钮 `data-delivery-sync-bulk`（Jinja `show_delivery_sync_button`，`@click="openDeliverySyncModal(selectedRecordings)"`，图标+tooltip/aria-label） | +~9 行（286→~295） | — | ok |
| `templates/components/oss-import-modal.html` | 改 | 行元信息区 `v-if="file.date_dir"` 显示日期（`data-oss-import-date`，`title`/aria 用 `ossImport.dateDir`） | +~5 行（141→~146） | — | ok |
| `static/js/app.modular.js` | 改 | import `useDeliverySync`；实例化 `useDeliverySync({ csrfToken })`；return 展开 | +~10 行 | — | **现 5708 行 >500 → 豁免** |
| `static/locales/*.json`（8 个） | 改 | `deliverySync.*`（~24 键）、`nav.deliverySync`?/`bulkActions` 入口用 `deliverySync.*` 即可、`server.apiError.delivery_sync_*`（14 个）、`ossImport.dateDir`；8 文件键集合与 en.json 一致 | 每个 +~55 行 | — | i18n 排除 |
| 测试（③ 在 testing 阶段） | 新/改 | 见 §5；`conftest.py` 的 `SECRET_FILE_BASE_NAMES` 同步加 `"DELIVERY_PLATFORM_API_KEY"`（测试基础设施，由 ③ 改，② 不碰） | — | — | — |

新文件均按职责拆分、≤500 行、嵌套 ≤3；如实施中发现某文件逼近 500 行，优先拆 helper 而非扩大豁免。`oss-import.js` 的 `applyPage` 直接 push 响应对象，新增 `date_dir` 无需改 JS。

## 3. 接口与数据设计

### 3.1 `POST /admin/delivery-sync/send`
- 鉴权：`login_required`；`current_user.is_admin` 否则 403 `{"code":"admin_required","error":...}`；全局 CSRF 生效（前端 `X-CSRFToken`）。
- 请求 JSON：`{"recording_ids": [1, 2]}`（1..50 项，正整数；`is_int_list` + `>0`）。
  - 非对象/缺字段/非数组/含非正整数/空 → 400 `delivery_sync_invalid_ids`
  - 超过 50 → 400 `delivery_sync_too_many_ids`（`max=50`）
- 顶层错误（整请求不逐条处理）：`DELIVERY_PLATFORM_ENABLED` 非真 → 503 `delivery_sync_disabled`；enabled 但 base URL/API key 缺失或非法 → 503 `delivery_sync_not_configured`。响应不含配置值。
- 成功/逐条：HTTP 200
  ```json
  {"results": [
    {"recording_id": 1, "ok": true,
     "documents": [{"kind": "transcript", "status": "saved"}, {"kind": "summary", "status": "saved"}]},
    {"recording_id": 2, "ok": false, "code": "delivery_sync_document_failed",
     "error": "<本地化消息>",
     "documents": [{"kind": "transcript", "status": "saved"}, {"kind": "summary", "status": "failed"}]}
  ]}
  ```
  顺序与请求一致；单条失败不影响其余；失败项 `code` 为稳定码、`error` 为 `api_error(code)` 文案。
- 稳定错误码（服务端返回 code，API 层 `_MESSAGES` 用 `api_error('delivery_sync_...')` 静态字面量保证本地化扫描可发现）：`disabled`、`not_configured`、`invalid_ids`、`too_many_ids`、`recording_not_found`、`no_content`、`document_too_large`、`timeout`、`connection_failed`、`auth_failed`、`platform_rejected`、`platform_error`、`document_failed`、`failed`。

### 3.2 平台请求载荷（`delivery_sync_documents.build_payload`）
- `source="speakr"`；`recording_id=recording.id`（信息字段）；`recording_uid=_recording_uid(recording)`：`f"r{recording.id}-{(recording.created_at or datetime(1970, 1, 1)).strftime('%Y%m%dT%H%M%S%fZ')}"`（naive UTC；`created_at` 缺失用固定 epoch，**不用 updated_at**；平台幂等身份与存储目录用，删除后 id 复用不碰撞）；`oss_key`：`OssAutoImportObject.query.filter_by(recording_id=recording.id, status='imported').order_by(id.desc()).first()` 的 `.key` 或 `None`。
- `title = (recording.title or '').strip() or f'Recording {recording.id}'`。
- `meeting_date`：`recording.meeting_date.strftime('%Y-%m-%dT%H:%M:%SZ')`（存储为 naive UTC；无则 `None`）。
- `date_dir`：`date_dir_of_key(oss_key) or owner_local_date`，其中 `owner_local_date = to_user_local(recording.meeting_date or recording.created_at, recording.owner).strftime('%Y-%m-%d')`；再兜底 UTC 当日。必有。
- `participants`：`recording.participants`（非空去首尾空白后原样；否则 `None`）。
- 文档：
  - `transcript`（`transcription` 去空白非空）：正文 `format_transcription_with_template(text, recording.owner)`（owner 存在时；owner 为 None 且分段 JSON 用 `parse_segments`+`render_segments(..., BASIC_TEMPLATE_FORMAT)`，普通文本原样）。
  - `summary`（`summary` 去空白非空）：`absolutize_markdown_links(stripped, link_base_url())`。
  - 两文档 `content_md = f"# {title}\n\n" + "\n".join(metadata) + "\n\n" + body + "\n"`；元数据行固定中文：`- 录音日期: YYYY-MM-DD`、`- 参会人: <participants>`（空省略）、`- 录音 ID: <id>`。
  - `filename`：`safe(标题)_safe(日期)_safe(人物)_原文.md` / `_摘要.md`；人物分隔符 `,`/`，`/`;`/`；` 归一为 `、`，空段省略；非法字符 `/ \ : * ? " < > | <控制符>` 去除、空白合并、首尾 `.`/空格去除；总长 ≤180 字符（含后缀），超长先截人物（按人名边界，截断加「等」），再截标题；标题为空或清洗后为空兜底 `Recording <id>`（与 payload title 一致）。
  - 大小：`len(content_md.encode('utf-8')) > 1_048_576` → 整条 `delivery_sync_document_too_large`（不调用平台）。
  - 无任何文档 → `delivery_sync_no_content`。

### 3.3 平台客户端响应映射（`delivery_platform_client.send_documents`）
- 请求：`POST {base_url}/api/v1/recordings/files/sync`，头 `Authorization: Bearer <key>` + `Content-Type: application/json; charset=utf-8`；体 `json.dumps(payload, ensure_ascii=False).encode('utf-8')`；`httpx.Client(timeout=httpx.Timeout(timeout), follow_redirects=False, trust_env=False)`（分项超时，非总墙钟）。
- 结果 `(ok, data, error_code)`：
  - `httpx.TimeoutException` → `delivery_sync_timeout`；其他 `httpx.HTTPError`（连接/TLS/协议）→ `delivery_sync_connection_failed`。
  - 401/403 → `delivery_sync_auth_failed`；其他 4xx → `delivery_sync_platform_rejected`；3xx/5xx → `delivery_sync_platform_error`。
  - 2xx：JSON 解析失败或非 dict、`success is not True`、`data` 非 dict、`data.documents` 非 list → `delivery_sync_platform_error`。逐项校验 `kind ∈ {'transcript','summary'}`、`status ∈ {'saved','failed'}` 且返回 kind 集合 == 发送 kind 集合，否则 `platform_error`。任一 `failed` → `delivery_sync_document_failed`（data 保留 `documents: [{kind, status}]`，不保留平台自由文本/error_code 原文）；全部 `saved` → 成功（`documents` 为 `[{kind,status}]`）。
  - 日志：`logger.warning/info` 只含 recording_id（由上层）、HTTP 状态码、稳定码/异常类名；不记 URL、Authorization、请求/响应体、异常 str。

### 3.4 审计
`src/services/audit.py` `EVENTS`：`'recording.delivery_synced': ('access', frozenset({'count', 'code'}))`。`delivery_sync.sync_recordings` 每条：`audit.record('recording.delivery_synced', recording=recording or None, recording_id=id, outcome='success'|'failed', details={'count': n, 'code': code})`（成功无 code；count 为实际发送文档数）。无标题/正文/参会人/URL/key。

### 3.5 OSS 日期目录
- `oss_key_dates.date_dir_of_key(key)`：`key.split('/')[:-1]` 从后向前找完整匹配 `^\d{4}-\d{2}-\d{2}$` 且 `date.fromisoformat` 成功的段；无则 `None`。
- `oss_import._object_summary` 加 `'date_dir': date_dir_of_key(key)`；列表排序/分页/状态不变。弹窗模板在行内显示 `file.date_dir`（原样，不换算时区）。

## 4. 前端设计
- 入口渲染由 Jinja `show_delivery_sync_button` 控制（`index()` 传入，仅首页三路由；account/admin 等其他页未定义→不渲染）。非管理员/disabled 不渲染。
- 详情按钮放在 `desktop-right-panel.html` 的 `.tabs-bar__actions`（跨主题共用、tabs-fit 可收纳；无 summary 也可见）；批量按钮放在 `sidebar.html` 的 `data-bulk-bar`。两个按钮都调用 `openDeliverySyncModal(...)`。
- `useDeliverySync({ csrfToken })`：`showDeliverySyncModal`, `deliverySyncItems`（`{id, title, status: 'pending'|'sending'|'success'|'failed', code, message, failedKinds}`）, `deliverySyncPhase` (`confirm|running|done`), 计算属性（selectedCount/成功数/失败数/busy/hasFailed）。流程：打开时重置并进入 confirm；确认后 `for` 循环逐条 `await sendOne(item)`，每轮检查弹窗是否已关闭；单条 `POST /admin/delivery-sync/send` body `{recording_ids:[item.id]}`，成功取 `results[0]`；`!response.ok`（顶层 503/400/403 等）取 `data.code`/`data.error`；网络异常标 `network` 用 `deliverySync.networkError`；`code === 'delivery_sync_document_failed'` 由 `result.documents` 取 failed kinds 显示。关闭弹窗：若 running 则停止后续未发项；已发结果保留在内存直至下次打开（不持久化）。`retryFailedDeliverySync` 将 failed 重置 pending 重跑。busy 时禁用确认/重试按钮，但允许关闭。
- 弹窗模板：`modal-overlay` + `modal-panel`（参照 oss-import-modal），`role="dialog"`、`aria-modal`、`tabindex="-1"` 聚焦以便 Esc 关闭（沿用 oss-import 的 `@keydown.esc.stop`/遮罩 `@click.self`）；逐条行带 status 文案；关闭后重新打开重置。窄宽度 375px 下按钮/长标题换行、无横向溢出。
- i18n：`deliverySync.*`（title/hint/action/send/sending/sendingNow/retryFailed/close/confirm/status.*/summary/successCount/failedCount/failedDocs/networkError/kind.transcript/kind.summary/empty 等）与 `server.apiError.delivery_sync_*`、`ossImport.dateDir`；8 语言 en/de/es/fr/lv/pt-BR/ru/zh 键集合完全一致，无空值，占位符用 `{{name}}`。

## 5. 测试与验证策略（③ 在 testing 阶段执行；② 不碰测试）
- 新测试文件（各 ≤500 行）：
  - `tests/test_oss_import_date_dir.py`：`date_dir_of_key` 各种 key（正常两层、无日期、非法日期、多段取最近、根级、尾斜杠）与 `GET /admin/oss-import/files` 返回 `date_dir`（复用 `tests/oss_import_support.py` 假 S3）。
  - `tests/test_delivery_platform_client.py`：本机 `ThreadingHTTPServer` 假平台记录方法/路径/头/体；期待请求；超时、连接失败、401/403、4xx、5xx、3xx（不跟随重定向）、非 JSON 2xx、`success:false`、documents 缺失、单文档 failed、全部 saved；断言 Authorization 头正确且不出现在日志（caplog）。
  - `tests/test_delivery_sync_documents.py`：payload 字段、`recording_uid`（标题/摘要修改不变；删除录音后新录音复用同一 id 但 created_at 不同 → uid 不同；created_at 为 None 用固定 epoch 而非 updated_at）、oss_key 从台账取、无台账为 null、date_dir 优先 key 日期目录否则所有者本地日期、文件名（标题/日期/人物、非法字符、超长压缩先人物后标题、空标题兜底）、元数据行、原文分段模板与纯文本、摘要链接绝对化、无内容、单文档、1 MiB 超限（`monkeypatch` 小上限或大文本）、translation 不发送；**错误/占位文字**：`ERROR_JSON:`/`Transcription failed:`/`Processing failed:`/`ASR processing failed:`/`Audio extraction failed:`/`Upload/Processing failed:` 等原文前缀，摘要 `ERROR_JSON:{...}`（`is_transcription_error`）与 `[Summary generation failed…`/`[Summary skipped…`/`[Summary not generated]` 各一条；原文正常+摘要失败（含摘要为 `ERROR_JSON:`）只发原文；两份都是错误/占位（含两份都是 `ERROR_JSON:`）→ `delivery_sync_no_content` 不调用平台。
  - `tests/test_delivery_platform_client.py` 另覆盖响应结构类型异常（item 非对象、`kind`/`status` 为数组/对象/数字）→ `delivery_sync_platform_error` 而非 `delivery_sync_failed`。
  - `tests/test_delivery_sync_service.py`：`sync_recordings` 权限（他人录音不可访问按 not_found，不泄露）、逐条结果顺序、失败不中断、disabled/not_configured 顶层码、审计事件写入（`recording.delivery_synced` 详情无敏感字段）、审计其余既有事件不变。
  - `tests/test_delivery_sync_routes.py`：匿名/普通用户 403、CSRF 开启时缺 token 拒绝、body 各类非法 → 400、超 50 → too_many、disabled/not configured → 503、200 results 形状与本地化 error、admin 成功路径（假平台）、错误不泄露 key/base URL；按钮可见性：管理员+enabled 在 `/`、`/recordings/1`、`/label/x` 有 `data-delivery-sync-open`/`data-delivery-sync-bulk`，非管理员/disabled/account/admin 页无；测试模板中 `show_delivery_sync_button` 未定义不报错。
  - `static/js/modules/composables/delivery-sync.test.js`（Vitest）：打开确认→逐条串行请求体 `{recording_ids:[id]}` 顺序、失败不中断、重试只重发失败、关闭停止未发、busy 防重、`server.apiError.*` 文案与 `delivery_sync_document_failed` 失败类型展示。
  - `conftest.py`（测试基础设施）：`SECRET_FILE_BASE_NAMES` 加 `"DELIVERY_PLATFORM_API_KEY"`（否则 `tests/test_secret_env.py` 失败）。
- 既有回归必须通过：`tests/test_env_config_contract.py`、`tests/test_localization.py`、`tests/test_secret_env.py`、`tests/test_audit_log_coverage.py`、`tests/test_oss_import_*.py`（7 文件）、`tests/test_admin_template_nesting.py`、`tests/test_page_assets.py`（按上一票已知环境失败清单标注）、已有下载/导出测试。
- 真实浏览器核对（③，PC 1280 + 窄 375，本地假平台 + 测试实例）：详情页按钮（刷新深链仍在）、批量栏按钮、确认→逐条成功、失败与重试（假平台让某条 500 或单文档 failed）、关闭中断、Esc/遮罩关闭、无横向溢出、控制台/网络无意外错误；OSS 导入弹窗日期目录可见（假 S3 key 带日期）。截图放 `docs/devflow/delivery-platform-sync/05-evidence/`（仅 PNG，harness 脚本放仓库外）。
- 前端属混合改动（含权限/请求载荷/竞态），Vitest 覆盖数据与并发行为 + 真实浏览器核对 UI，不写逐属性/逐类名 jsdom 测试。

## 6. 开发基线与豁免申请（2026-12-26 已确认并落地）
1. **基线（方案 A，已落地）**：上一票 `oss-auto-import` 先在 `feat/oss-auto-import` 本地提交为 `6b7213c`（提交前已脱敏 05-tests/notes/STATE/06-review-spec* 本机路径与私有 IP；不 push），隔离 worktree 的 `feat/delivery-platform-sync` 已 `git merge --ff-only` 快进到该提交并确认 `src/services/oss_import.py` 等文件就位；主工作区保持干净（除本 feature 的 docs）。用户 2026-12-26 00:03 经监工转达授权（「除了 e2e 和推远端 其他给你最高权限」）并在本会话直接回复「确认」认可裁定。
   - 备选方案 B（未用）：上一票 push/PR 合并后从新 master 切。
2. **代码约束豁免申请**（已在 CP2 确认；全局要求新建/修改代码文件 ≤500 行、嵌套 ≤3；以下既有大文件仅做极小必要改动）：

| 文件 | 现体量 | 本轮增量 | 豁免理由 |
|---|---|---|---|
| `src/app.py` | 1358 行 | +~3 行（import + 注册 blueprint） | 所有 blueprint 统一在此注册，无法避开 |
| `src/api/recordings.py` | 4243 行 | +~7 行（`index()` 计算并传 `show_delivery_sync_button`） | 首页外壳由 `index()` 渲染；与 oss-import 入口同模式，无法避开 |
| `static/js/app.modular.js` | 5708 行 | +~10 行（import/实例化/展开 composable） | 首页唯一 Vue 根实例；新逻辑都在独立 composable |
| `src/services/audit.py` | 1131 行 | +1 行（EVENTS 注册新事件） | 事件注册表唯一定义处，无法避开 |

   `config/env.example`（1930 行，+~22）与 `static/locales/*.json`（+~55/文件）属配置/i18n 排除清单，一并列出供确认。新文件预计最大 ~280 行、嵌套 ≤3，无需豁免；实施中若逼近 500 行按职责再拆。

## 7. 遗留事项（2026-12-26 已裁定）
- **改名旧文件清理**：已接受现状——暂不要求平台自动清理旧文件、保留旧文件（用户 2026-12-26 授权监工裁定 + 本会话直接确认）；AC-4 已写明。平台可按 `(recording_uid, kind)` 安全识别同场文档，后续若要清理只需平台侧改，Speakr 侧无影响。
- **鉴权 key 范围**：已裁定请平台为 Speakr 单独签发机器 key；平台侧回复暂仍用其现有 runner 共享密钥（建议已转达），若平台改判只换 `DELIVERY_PLATFORM_API_KEY` 的值，Speakr 代码不变。
- 平台侧 `documents[].error_code` 不转发原文到前端/日志；Speakr 只展示通用本地化提示 + 失败文档类型。
- 平台已确认 recording_uid 更正（校验正则与存储目录），契约定稿；开发基线方案 A 已落地（上一票本地 commit 6b7213c，worktree ff-only 快进）。

## 8. 票划分
- **T01 后端**（新 5 模块 + `app.py`/`recordings.py`/`audit.py`/`secret_env.py`/`oss_import.py`/`env.example` + locale 错误码）：AC-1（后端权限/入口变量）、AC-2、AC-3、AC-4、AC-5、AC-7（服务字段）、AC-8、AC-9。
- **T02 前端**（新弹窗模板/composable + 详情/批量入口 + OSS 日期显示 + `app.modular.js`/`index.html` 接线 + 8 locale 文案）：AC-1（前端入口）、AC-6、AC-7（弹窗显示）、AC-8（文案）。
- 依赖：T01 → T02（串行）。两票 `tdd: false`；测试由 ③ 在 testing 阶段补齐（见 §5）。

补充（2026-12-26 方案变更）：模块 `delivery_platform_client` 由 `delivery_docs_storage` 取代（直写对象存储 `recordings-docs/<date_dir>/<recording_uid>/<filename>`，平台只读）；配置只留 `DELIVERY_PLATFORM_ENABLED`，错误码保留 8 个。完整规则见 `01-spec.md`「方案变更（2026-12-26）」节与 `03-tickets/T03.md`。
