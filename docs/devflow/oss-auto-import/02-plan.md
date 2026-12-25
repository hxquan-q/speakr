# 02 技术方案（oss-auto-import，手动 OSS 导入）

基线：`origin/master` = 77a018d，分支 `feat/oss-auto-import`。档位 standard。

## 1. 总体结构

```
┌─ 前端（仅首页，管理员且配置合法时显示）────────────────────────┐
│ header-controls.html 按钮 [data-oss-import-open]（v-if 首页标志）  │
│ oss-import-modal.html 弹窗 + composables/oss-import.js（新文件）    │
└───────────────┬──────────────────────────────────────────────────┘
                │ GET  /admin/oss-import/files   （列表，分页）
                │ POST /admin/oss-import/import  （导入选中 keys，CSRF）
┌───────────────▼──────────────────────────────────────────────────┐
│ src/api/oss_import.py（新 blueprint，管理员校验，注册进 app.py）    │
└───────────────┬──────────────────────────────────────────────────┘
                │
┌───────────────▼──────────────────────────────────────────────────┐
│ src/services/oss_import.py（新服务模块，全部核心逻辑）              │
│  - config: 读 OSS_AUTO_IMPORT_* env，前缀规范化/校验（补 '/'）     │
│  - list_pending(): list_objects_v2 分页扫描收件箱前缀 → 过滤扩展名 │
│      → 关联台账（排除 imported/importing-未超时，标 failed）        │
│      → 标 modified_recently → 分页返回                              │
│  - import_keys(actor, keys): 逐 key 校验前缀/扩展名/台账占位(唯一约束)│
│      → HEAD 取当前 ETag/Size → 台账 importing → 下载到临时文件       │
│      → ObjectStorageSource + ingest_uploaded_recording(...)        │
│      → 台账 imported + recording_id（prepare 里写 RecordingExternalRef）│
│      → 异常：台账 failed（错误摘要脱敏）+ 清理临时文件                │
│  - 崩溃恢复：importing 超 timeout 视为失效；list 时标 failed 可重试   │
└───────────────┬──────────────────────────────────────────────────┘
                │ 复用
   ObjectStorageSource（recording_source.py 新适配器：对象下载→本地临时文件，
       实现 filename/seek/tell/save/save_and_hash；下载在 save 时从 S3 落盘）
   ingest_uploaded_recording（processing_source='oss_auto_import',
       enforce_upload_limits=False, replay_duplicates=False, prepare=写入外部引用）
   既有 S3StorageBackend._get_client()（list_objects_v2 paginator / head_object /
       download_file），storage_service.s3
   既有 models/recording_create.SOURCES（加 'oss_auto_import'）
```

## 2. 模块划分与体量预估

| 文件 | 类型 | 职责 | 预计体量 | 嵌套 | 备注 |
|---|---|---|---|---|---|
| `src/models/oss_import.py` | 新 | `OssAutoImportObject` 模型（唯一约束 bucket+key+etag；状态/尝试次数/错误/recording_id ON DELETE SET NULL） | ~60 行 | ≤2 | 在 `src/models/__init__.py` 导入/导出（小改） |
| `src/services/oss_import.py` | 新 | 配置读取与校验、列表、导入、台账状态机、错误脱敏、临时文件清理、分页 | ~380 行 | ≤3 | 不新建后台线程 |
| `src/services/recording_source.py` | 改 | 新增 `ObjectStorageSource` 适配器（懒下载至本地临时文件，`close()` 清理） | +~70 行（现 ~200） | ≤2 | `coerce_source` 白名单并入；保留既有两个适配器 |
| `src/api/oss_import.py` | 新 | 新 blueprint：`GET /admin/oss-import/files`、`POST /admin/oss-import/import`；`login_required` + `is_admin` 403；POST 走全局 CSRF；错误 JSON 不泄露内部文本；`api_error` 码 | ~120 行 | ≤2 | 注册进 `src/app.py`（+2 行） |
| `src/api/recordings.py` | 改 | `index()` 传 `show_oss_import_button`（仅首页）+ `oss_import_enabled` 标志 | +~6 行 | 不增 | **超 500 行（4233）→ 申请豁免（见§3）** |
| `src/app.py` | 改 | 注册 `oss_import_bp` | +2 行 | 不增 | 超 500 行（1356）→ 申请豁免 |
| `src/services/recording_create.py` | 改 | `SOURCES` 加 `'oss_auto_import'` | +1 行 | 不增 | 139 行 ok |
| `src/models/__init__.py` | 改 | 导入/导出新模型 | +2 行 | 不增 | |
| `templates/components/header-controls.html` | 改 | 「从 OSS 导入」按钮：`v-if="showOssImportButton"` 受首页传入的 Jinja 变量控制（未传为假，其他页不显示）+ `@click="openOssImport"`；`aria-label`；手机图标+文字折叠 | +~8 行 | — | 共用模板，靠变量门控 |
| `templates/components/oss-import-modal.html` | 新 | 弹窗（loading/空/错误、列表勾选/全选含数量总大小提示、modified_recently 禁用、busy、逐项结果、失败重试、Esc/遮罩关闭、移动端底栏） | ~160 行 | — | 在 `templates/index.html` include（+1 行） |
| `static/js/modules/composables/oss-import.js` | 新 | 弹窗状态与 API 调用（GET/POST 带 `X-CSRFToken`；busy 锁；错误文案 i18n） | ~220 行 | ≤2 | 可在 `static/js/app.modular.js` 引入并暴露（+~8 行，**5698 行→豁免**） |
| `static/js/modules/composables/oss-import.test.js` | 新增测试 | 前端纯逻辑（选择统计/总大小/禁用规则） | ~80 行 | — | 可选，Vitest |
| `config/env.example` | 改 | 新增 4–5 个 OSS_AUTO_IMPORT_* 说明（Default 行格式满足契约测试） | +~25 行 | — | 不写进 `env.transcription.example`（启用默认 false；若契约要求活跃项一致，仅注释说明，不改活跃项） |
| `static/locales/*.json`（8 个） | 改 | 新 key（`nav.ossImport`、`ossImport.*`） | 每个 +~30 行 | — | 语言包属排除清单（i18n） |
| 测试（③/②新增） | 新/改 | 见票及 05-tests | — | — | 新测试文件独立，不改超 500 行旧测试文件（如必须改则豁免） |

无新增后台线程、无调度器：手动触发，故不涉及 `start_single_instance`。不修改 `file_monitor.py`、`recording_ingestion.py`、`storage/s3.py`、`alibaba_funasr.py`。

## 3. 代码约束豁免申请（需 CP2 用户确认）

全局约束：本轮新建或修改后的代码文件 ≤500 行；控制流嵌套 ≤3 层。以下两个既有文件远超 500 行，只做极小改动（注册蓝图 / 传模板变量 / 暴露 composable），为完成功能必须触碰：

| 文件 | 现体量 | 本轮增量 | 豁免理由 |
|---|---|---|---|
| `src/app.py` | ~1356 行 | +2 行（`register_blueprint`） | 所有 blueprint 在此注册，无处可避；只加一行注册。 |
| `src/services/recording_deletion.py` | 174 行 | +~3 行（把台账 recording_id 置空） | 不必豁免（<500）；SQLite 不执行 ON DELETE SET NULL，照 SpeakerVoiceSample 先例手动置空。 |
| `src/api/recordings.py` | ~4233 行 | +~6 行（`index()` 传 `show_oss_import_button`） | 首页由 `index()` 渲染；只传一个布尔模板变量（或可改为在 `app.py` 的 context processor 读取 request.path，但那也要改 app.py；优先选最小改动）。 |
| `static/js/app.modular.js` | ~5698 行 | +~8 行（import/注册 composable + 暴露) | 首页 SPA 唯一 Vue 根实例；新弹窗封装在独立 `oss-import.js`，此处只接线。 |

可选替代：若用户不接受改 `recordings.py`/`app.modular.js`，可改为独立 `<script>` 小页面脚本与 context processor（仍要改 `app.py`），但集成方式更绕、维护差。建议按上表批准豁免。

新文件均 ≤500 行、嵌套 ≤3。

## 4. 关键设计与取舍

1. **前缀校验**：`normalize_prefix(p)` → `strip('/') + '/'`（空串/桶根非法）。合法性：非空、不等于存储前缀（`file_storage_prefix + '/'`）、两前缀互不为前缀（`p.startswith(store)` 或 `store.startswith(p)` 均拒绝）。`OSS_AUTO_IMPORT_PREFIX` 默认 `recording/`。配置非法 → `GET files` 返回 `{enabled:false, error:{code:'oss_import_prefix_invalid'}}` 200 或 400？选择：**200 带 `enabled:false, config_error:<code>`**（UI 显示配置错误），按钮仍显示（管理员可见）但弹窗显示错误；`POST import` 直接 400 `oss_import_not_configured`。`OSS_AUTO_IMPORT_ENABLED=false` 时按钮不显示、API 返回 `enabled:false`、POST 403/400。
2. **secret/env 读取**：`src/services/oss_import.py` 每次调用读 env（便于测试 monkeypatch）；契约测试要求 `os.environ.get('OSS_AUTO_IMPORT_...')` 字面量。默认值：ENABLED=false、PREFIX=`recording/`、STABILITY_SECONDS=30、IMPORTING_TIMEOUT_SECONDS=600、MAX_IMPORT_PER_REQUEST=50、LIST_LIMIT=100（分页游标用 S3 continuation token 或 `start_after`/LastModified 游标；本前缀下对象量级有限，采用 `list_objects_v2` 全量 light 分页 + 在服务层按 `start_after`/offset 分页；简单可靠）。
3. **列表去重/状态**：查台账一次取该前缀所有行（按 bucket+prefix 过滤）建 `(key,etag)→row` 映射。对象状态：台账 imported → 不返回；importing 且 `now - updated < timeout` → 不返回（或返回 status=importing 但不可选——规格写「不返回或标」，实现取**标出 `importing` 不可选**更透明）；importing 超时 → 视为可重试（列表显示 `failed`? 实现：服务层惰性改状态为 failed 并允许重试）；failed → 返回并显示可重试；无行 → `new`。若同 key 有旧行（旧 ETag）且新 ETag 无行 → `new`。
4. **导入幂等/并发**：`import_keys` 对每个 key：
   a. 重新 `list`/`head_object` 取当前 ETag（HEAD）与大小；校验 key 前缀与扩展名、`if_modified_since`/`modified_recently`（<stability）拒绝（`oss_import_recently_modified`）。
   b. 在事务里尝试插入 `OssAutoImportObject(bucket,key,etag,status='importing')`；`IntegrityError` → 读已有行：`imported` → 返回 `already_imported` 附 recording_id；`importing` 未超时 → `in_progress`；超时 → `UPDATE ... SET status='importing', attempts=attempts+1 WHERE id=? AND status='importing' AND updated_at<now-timeout`（乐观条件更新，只有一方成功）；`failed` → 条件 UPDATE 抢占为 importing。commit 占位（**先占位后下载**，唯一约束即锁）。SQLite/Postgres 均可（SQLAlchemy）。
   c. 下载：`ObjectStorageSource(key, s3_backend)` 在 `ingest` 调 `save()`/`seek`/`tell` 时下载到 `tempfile` 临时目录；`close()`/`finally` 删除临时文件（成功/失败/异常都删；ingest 的 400/500 错误响应也会走我们 finally）。
   d. `ingest_uploaded_recording(owner=admin, source=obj_source, form={}, original_filename=filename, processing_source='oss_auto_import', enforce_upload_limits=False, replay_duplicates=False, prepare=_record_ref)`，`_record_ref(recording)` 里 `db.session.flush()` 后写 `RecordingExternalRef(system='oss-import', kind='object', ref=ref_token)`（`ref_token = 'v1:' + sha256(f'{bucket}\n{key}\n{etag}')`，固定 67 字符、区分 ETag、不含 bucket 明文；`label=filename` 安全截断 ≤200 字符——`ref` 列上限 500、`label` 上限 200，而 OSS key 最长 1024 字节，不能直接写 key）用于崩溃窗口对账。响应 2xx 取 `payload['id']` → 更新台账 `status='imported', recording_id=id（recording 真删除时 FK SET NULL）, error=None` commit；响应 4xx/5xx/异常 → 台账 `status='failed', attempts+=1, error=<脱敏摘要≤200字>` commit；返回该 key 的结果（`{key, status:'imported'|'failed', recording_id, error_code}`）。
   e. 崩溃窗口：「占位提交」与「入库+台账更新」不在同一事务（入库自身有事务并 commit）。若进程在入库 commit 后、台账 update 前崩溃：台账行仍 `importing`；下次列表超时后显示 failed 可重试；重试导入前先按 `RecordingExternalRef(system='oss-import', kind='object', ref=ref_token)` 且同 user 查是否已有录音（**并确认 Recording 行仍存在**，SQLite 下 FK SET NULL 不生效可能出现悬空）→ 有 ⇒ 直接置台账 `imported, recording_id=<existing id>` 返回 `already_imported`，不重复入库。同一 key 覆盖新内容（新 ETag）时 ref_token 不同，不会误匹配旧录音。若在占位后下载前崩溃：无外部引用、无录音 → 超时后可正常重试，无副作用。
   f. **同 key ETag 变化**：新 ETag 无台账行 → 新对象可导；旧行保留（历史）。下载用 `IfMatch=etag`（或在下载后重新 HEAD 核对 ETag）；若下载前对象已被覆盖（ETag 变化）→ 该次失败（`oss_import_etag_changed`），下次列表按新 ETag 显示为 new。
   g. **占位持有令牌与超时**：占位成功记录本次 `attempts` 作为令牌；处理期间（下载/入库）定期刷新 `updated_at`（如 ≤60s 一次），写回结果时用 `WHERE id=? AND status='importing' AND attempts=?` 确认仍持有占位；若已被他人抢占则不覆盖结果、返回 `oss_import_in_progress`。避免大文件处理超过 `IMPORTING_TIMEOUT_SECONDS` 被抢占导致重复入库。
   h. **删除录音后台账置空（SQLite 无 ON DELETE SET NULL）**：照 `SpeakerVoiceSample` 现有做法，在 `src/services/recording_deletion.py::delete_recording_completely` 中增加 `OssAutoImportObject.query.filter_by(recording_id=recording_id).update({'recording_id': None})`（台账行保留、状态 imported），避免 recording_id 悬空/被复用导致台账指向无关录音；删除后的对象不再出现在列表且不可再导（AC-5）。
5. **临时文件**：`ObjectStorageSource` 用 `tempfile.mkdtemp(prefix='speakr_oss_import_')`，下载到该目录，`close()`/`__del__` 兜底删除；API 层 `try/finally` 调 `close()`。下载使用 `s3_backend._get_client().download_file(bucket, key, path, Config=...?)` 并设 botocore read timeout（如 600s，与 gunicorn timeout 一致或略小）。限制单文件大小？不设新上限（enforce_upload_limits=False 语义）。
6. **错误与安全**：`POST` 请求体 JSON 非 dict/keys 非 list/空/超 MAX → 400；每 key 结果用稳定 code（`oss_import_invalid_key`、`oss_import_extension_not_allowed`、`oss_import_not_found`、`oss_import_recently_modified`、`oss_import_already_imported`、`oss_import_in_progress`、`oss_import_failed`、`oss_import_not_configured`）。错误消息不拼接 boto 异常原文（只记 logger + code）；响应不含 endpoint/凭据/bucket 内网地址。API 路由需出现在 `tests/test_cov_admin.py::_ADMIN_ENDPOINTS`（非管理员 403）——①该测试文件 ~800 行（>500）需加两行（豁免同 tests 口径：测试文件按既有先例行数不拆；或新增独立测试文件覆盖 403 而不改旧文件——**选择不改旧文件**，在新测试文件里覆盖）。审计覆盖测试 `test_audit_log_coverage.py::ADMIN_NOT_AUDITED`：新路由若不引用 Recording 数据模型则不会被扫描要求；`POST import` 会调 ingest 但不直接写 `Recording` 变量；实现时若被扫到，按既有先例在 `ADMIN_NOT_AUDITED` 增加条目（该测试文件 ~450 行 <500，可改，需说明 reason）。
7. **前端**：
   - `index()` 传 `show_oss_import_button = current_user.is_admin and OSS_AUTO_IMPORT_ENABLED`（前缀是否合法由弹窗里展示错误，不隐藏按钮以免管理员无感知）；模板 `header-controls.html`：`{% if current_user.is_authenticated and show_oss_import_button is defined and show_oss_import_button %}` 按钮（`btn btn--sm header-action`，图标 `fa-cloud-download-alt`，文字 `nav.ossImport`，`aria-label`，`@click="openOssImport"`）。未在 index 传时（其他页）不渲染。
   - `useOssImport()` composable：state `showOssImportModal, ossImportLoading, ossImportError, ossImportFiles(数组), ossImportSelected(Set/对象), ossImportBusy, ossImportResults, ossImportPage`；方法 `openOssImport()/{loadOssImportFiles(), toggleOssImportKey(), toggleAllOssImport(), importSelectedOss(), retryOssKey(), closeOssImport()}`；fetch 带 `X-CSRFToken`（从 `<meta name="csrf-token">`，同现有 `getUploadCsrfToken`）。全选统计 computed（数量、总大小格式化）。勾选规则：`status==='failed'||status==='new'` 且 `!modified_recently` 且 `!importing` 可选。全部失败项/选中项在 busy 时禁用提交。
   - `oss-import-modal.html`：结构参照 `upload-view.html` 的 `.modal-overlay/.modal-panel` 与 `modal--bottom-sheet` 模式；列表行 checkbox + 文件名 + 大小 + 时间 + 状态徽标；顶部显示总数/待导入数与总大小；结果区逐项徽标；空/错误态；i18n 前缀 `ossImport.*`。
8. **文案**：8 个 locale 各加 `nav.ossImport` 与 `ossImport` 对象（key 集合与 en.json 完全一致；`test_localization.py` 校验）。en 与 zh 自写准确译文；其余语言（de/es/fr/lv/pt-BR/ru）给准确译文（非占位）。
9. **数据模型**：

```python
class OssAutoImportObject(db.Model):
    __tablename__ = 'oss_auto_import_object'
    id = Integer PK
    bucket = String(255) not null
    key = String(1024) not null
    etag = String(128) not null
    status = String(20) not null default 'importing'   # importing | imported | failed
    recording_id = Integer FK recording.id ondelete='SET NULL' nullable index
    attempts = Integer not null default 0
    error = String(255) nullable
    created_at, updated_at (utcnow, onupdate)
    UniqueConstraint(bucket, key, etag, name='uq_oss_auto_import_object')
    Index(bucket, key)
```
新表由 `db.create_all()` 建；旧库升级即启动 `initialize_database` 的 create_all 会建（确认 [init_db.py:374] `db.create_all()` 每次启动调用）。需在 `tests` 中验证旧库（缺表）启动后创建（用新表存在断言，或直接 create_all 行为已由框架保证；`Base.metadata.create_all` 在 `init_db` 调用）。若无迁移段额外必要，则不写 ALTER。

10. **测试策略**（③ testing 阶段）：新测试文件 `tests/test_oss_import.py`（服务层，mock boto3 client，用 fake S3 对象，SQLite/内存 app ctx）：前缀校验、扩展名过滤、列表排除/失败/importing/超时、modified_recently、ETag 变化、占位唯一冲突、崩溃恢复（模拟 importing 超时 + 外部引用存在 → already_imported）、删除录音后不重现（FK SET NULL）、导入成功写台账+recording+external ref（mock ingest 或走真实 ingest 小文件）、错误脱敏、临时文件清理、API 权限 403/匿名 401/CSRF/非法 body。新测试 `tests/test_oss_import_routes.py`（`admin_client`/`normal_client` fixtures）覆盖 403/200、CSRF（`WTF_CSRF_ENABLED` 默认测试配置下的 enforc）。前端 `oss-import.test.js` Vitest（选中统计/禁用规则）。`tests/test_startup_single_instance.py`、`test_recording_create_owner.py`、`test_env_config_contract.py`、`test_localization.py`、`test_admin_template_nesting.py` 必须保持通过；真实浏览器核对（③）：桌面+窄宽度、按钮仅首页管理员可见、弹窗加载/勾选/全选费用提示/导入 busy/结果/失败重试/空态、控制台无错。测试用 OSS 对象用 mock（不访问真实阿里云）。公共仓库：测试数据用假 bucket/key，不写真实环境值。

## 5. 票划分

- **T01 后端**（模型+服务+适配器+API+env+SOURCES+注册）：`src/models/oss_import.py`、`models/__init__.py`、`src/services/oss_import.py`、`src/services/recording_source.py`、`src/api/oss_import.py`、`src/app.py`、`src/services/recording_create.py`、`config/env.example`。AC-2/3/4/5/6/7/9 后端部分 + AC-10。依赖：无。
- **T02 前端**（首页按钮+弹窗+composable+locale+i18n）：`templates/components/header-controls.html`、`templates/components/oss-import-modal.html`、`templates/index.html`、`static/js/modules/composables/oss-import.js`、`static/js/app.modular.js`、`static/locales/*.json`、`src/api/recordings.py`（传标志）。AC-1 + AC-8 + AC-9 前端可见部分。依赖：T01（接口）。T02 的 UI 在 T01 后可联调（先 mock 也可）。
- 测试由 ③ 在 testing 阶段统一补/验（standard 档，非 TDD 默认）；每票实现者不碰测试文件。

## 6. 门禁
CP2：等用户确认本方案、票划分、以及 §3 代码约束豁免申请。确认后进 implementation（派② T01→T02），再 testing/review。

## 7. 2026-12-25 用户裁定后的修订（AC-1/AC-4）
- **AC-1**：`src/api/recordings.py` 的 `index()` 中 `show_oss_import_button` 去掉 `not _oss_config.config_error` 条件（= 认证 + 管理员 + `OSS_AUTO_IMPORT_ENABLED`）；前缀非法时首页按钮仍显示，弹窗显示后端返回的 config_error。**20:35 用户裁定「1 修了吧」放宽到首页外壳三路由（/、/recordings/<id>、/label/<name>），当前代码已符合、不再收紧；account/admin/group-admin/inquire/分享页仍不显示**（F4 改为只补测试、不改代码）。
- **AC-4 录音日期**：`src/services/oss_import.py::_ingest` 改为：在 `form` 中，下载后先用 `src/utils/ffprobe.py::get_creation_date(staged_or_temp_path, use_file_mtime=False)` 探测文件内录制时间；探测到则**不传** `file_last_modified`（让 ingest 的「文件自带录制时间」分支生效——注意 `file_last_modified` 在 ingest 中优先级高于文件内时间，不能无条件传）；探测不到时传 `form={"file_last_modified": str(last_modified_ms)}`（HEAD 的 LastModified 转毫秒）作为 OSS 时间。未改 `recording_ingestion.py`。
- 新增测试用例由 ③ 编写（见 05-tests.md）。
