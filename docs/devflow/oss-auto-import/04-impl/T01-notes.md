# T01 实现者 notes（oss-auto-import，后端）

## 改动摘要

按 `01-spec.md`（AC-2/3/4/5/6/7/9/10 后端部分）、`02-plan.md` §2/§4 与 `03-tickets/T01.md`（含队长 4 次补充：崩溃对账 ref 哈希与 ETag、SQLite 无 FK SET NULL、占位持有令牌/心跳、下载 Callback 线程与签名、本地化文案、删除不可达 `except LostPlaceholder`）完成 T01 生产代码，未改任何测试文件。

### 新建文件
- `src/models/oss_import.py`（38 行）：`OssAutoImportObject`（表 `oss_auto_import_object`；唯一约束 `uq_oss_auto_import_object(bucket,key,etag)`；索引 `(bucket,key)`；`status` importing|imported|failed；`recording_id` FK `recording.id` `ON DELETE SET NULL`（nullable, index）；`attempts`；`error` String(255)；`created_at`/`updated_at` utcnow；`IMPORT_STATUSES` 常量）。
- `src/services/oss_import_ledger.py`（237 行）：台账占位与所有条件写：
  - `external_ref_token(bucket,key,etag)` = `'v1:' + sha256(f'{bucket}\n{key}\n{etag}')`（固定 67 字符、不含 bucket 明文、按 ETag 区分版本）。
  - `Placeholder`（id + attempts 持有令牌）：`_touch` 条件 UPDATE (`WHERE id=? AND status='importing' AND attempts=?`)；`renew()` 返回是否仍持有，失败置 `lost`；`renew_in_session()` 在同一事务内续期，失去占位时 `raise LostPlaceholder`（让 ingest 回滚整个录音事务）；`renew_from_download(bytes_amount=0)` 供 boto3 回调（boto3 以 `bytes_amount` 位置参数传入；队长最后小改已删掉无用的关键字参数 `bytes_transferred` 并修正 docstring 断行），按模块常量 `HEARTBEAT_EVERY_SECONDS=30` 节流、`threading.Lock` 保护 `lost/_renewed/_app`，在传入的 `app.app_context()` 内用独立连接 `db.engine.begin()` 条件 UPDATE 更新 `updated_at`，任何 DB 异常只记日志不中断下载；`bind_app(app)` 由请求线程提前注入（回调在 s3transfer 工作线程，无 `current_app`）。
  - `claim_row(bucket,key,etag,timeout,now)`：先插入 `importing` 行（唯一约束占位，`IntegrityError` 回滚后重读）；`imported` → `oss_import_already_imported`；`importing` 且 `updated_at` 未过期 → `oss_import_in_progress`；否则条件 UPDATE 抢占（`status=旧状态 AND attempts=旧值`，`SET status='importing', attempts=attempts+1, updated_at=now`），rowcount=0 视为被抢先。
  - `find_existing_recording`：按 `system='oss-import', kind='object', ref=哈希, user_id=admin.id` 查 `RecordingExternalRef`，并确认 `Recording` 行仍存在且属于 admin。
  - `mark_imported` / `mark_failed`：条件 UPDATE（持有令牌），失败置 `lost`；`status_of_row` 供列表将超时 importing 标为 failed。

- `src/services/oss_import.py`（392 行）：
  - 每次调用读 env：`OSS_AUTO_IMPORT_ENABLED`(false)、`OSS_AUTO_IMPORT_PREFIX`(`recording/`)、`OSS_AUTO_IMPORT_STABILITY_SECONDS`(30)、`OSS_AUTO_IMPORT_IMPORTING_TIMEOUT_SECONDS`(600)、`OSS_AUTO_IMPORT_MAX_IMPORT_PER_REQUEST`(50)、`FILE_STORAGE_KEY_PREFIX`(recordings)；`normalize_prefix` 补结尾 `/`（空/桶根 → 非法）；`prefixes_conflict`：等于/包含/被包含均非法 → `config_error='oss_import_prefix_invalid'`。
  - `AUDIO_VIDEO_EXTENSIONS` 与 `src/file_monitor.py` 的 `potential_audio_extensions` 完全一致（大小写不敏感）。
  - `list_pending_files(offset,limit)`：`list_objects_v2` 分页（ContinuationToken）；只留收件箱前缀下音频/视频，忽略 `/` 目录占位；台账 imported 不返回；importing 未超时标 `importing`、超时标 `failed`；failed 标 `failed` 带 `error`；标 `modified_recently`（`last_modified` 距今 < stability 秒）；按 `last_modified` 倒序；返回 `files/total/offset/limit/total_size/has_more/error/config_error`；未启用 → `enabled:false`；未配置 S3 → `enabled:false, error/config_error='oss_import_not_configured'`。
  - `import_one(admin,key,config)`（每项异常兜底 → `db.session.rollback()` + `oss_import_failed`，不丢同请求其它结果）：校验 key（前缀、`..`、反斜杠、扩展名、长度）、HEAD 取 `ETag`/`LastModified`、`modified_recently` 拒绝、`claim_row` 占位、`find_existing_recording` 崩溃对账（已有录音 → 置 imported 返回 `already_imported`）、`_run_import`：
    - `placeholder.bind_app(current_app._get_current_object())`；`ObjectStorageSource(..., progress_callback=placeholder.renew_from_download)` 下载到临时目录；
    - 下载后 `renew()`（失去占位 → `oss_import_in_progress`），HEAD 复验 ETag（不一致 → `oss_import_etag_changed`），再 `renew()`；
    - `_ingest`：`ingest_uploaded_recording(owner=admin, source=..., form={}, original_filename=filename, processing_source='oss_auto_import', enforce_upload_limits=False, replay_duplicates=False, prepare=_record_ref)`；`_record_ref` 先在原事务内 `placeholder.renew_in_session()`（失去占位抛 `LostPlaceholder` → ingest 的 `except Exception` 回滚 + 清理 staging + 返回 500，不再入库），再写 `RecordingExternalRef(system='oss-import', kind='object', ref=哈希, label=filename[:200])`；
    - 结束：`still_held()`（失去占位不写回，返回 `oss_import_in_progress`）→ `mark_failed`/`mark_imported`（条件写，rowcount=0 → `oss_import_in_progress`）；`finally: source.close()` 清理临时目录。
    - 已删除不可达的 `except LostPlaceholder`（prepare 的异常被 `recording_ingestion.py` 的 `except Exception` 先捕获：rollback + `_discard_staging` + 500，本模块经 `still_held()` 判为 `oss_import_in_progress`）。
  - `import_keys(keys)`：未启用/配置非法/无 S3 → `(None,'oss_import_not_configured')`；无管理员 → `oss_import_failed`；否则返回每项结果。
  - 日志只用 `type(exc).__name__` 与脱敏占位（不写 key 文件名、不写异常原文/endpoint/bucket/凭据），不把异常文本返回客户端。

- `src/api/oss_import.py`（125 行）：`oss_import_bp`（无 url_prefix，注册进 `app.py`）；
  - `GET /admin/oss-import/files`：`@login_required`；非管理员 `403 api_error('admin_required')`；`limit`(1..500 默认 100)、`offset`(0..1e9 默认 0) 非整数 `400 invalid_integer_value`、越界 `400 oss_import_invalid_paging`；未启用/配置非法 200 `{enabled:false,error,config_error}`。
  - `POST /admin/oss-import/import`：`@login_required`、非管理员 403；`json_object_body()`；`keys` 非 list/空/含非字符串 → `400 oss_import_invalid_keys`；超过 `max_import_per_request` → `400 oss_import_too_many_keys(max=)`；未启用/配置非法/无 S3 → `400 oss_import_not_configured`；每项结果经 `_MESSAGES` 映射 `error`（`api_error(...)`，稳定 `error_code`/`code`，不含内部文本）；未预期异常 `internal_error`（记日志 + 随机 reference，500 不含异常文本）。走全局 CSRF（未豁免）。
- `static/locales/{de,en,es,fr,lv,pt-BR,ru,zh}.json`：`server.apiError` 新增 15 个 `oss_import_*` 键（already_imported / download_failed / etag_changed / extension_not_allowed / failed / in_progress / ingest_failed / invalid_key / invalid_keys / invalid_paging / not_configured / not_found / prefix_invalid / recently_modified / too_many_keys），各语言真实译文、非空、键集合与 en.json 一致；未加 T02 的 `nav.ossImport`/`ossImport.*`。

### 修改文件
- `src/models/__init__.py`（+2）：导入/导出 `OssAutoImportObject`。
- `src/services/recording_create.py`（+1）：`SOURCES` 加 `'oss_auto_import'`。
- `src/services/recording_source.py`（+101，现 293 行）：新增 `ObjectStorageSource(client, bucket, key, progress_callback=None)`：`stage()` 懒下载到 `tempfile.mkdtemp(prefix='speakr_oss_import_')/object.bin`（`download_file`，有回调时传 `Callback=`）；实现 `filename/seek/tell/save/save_and_hash`（`seek/tell/save` 先按需 `stage()`，`save_and_hash` 分块 SHA-256）；`close()` 删目录可重入，`__del__` 兜底；`coerce_source` 的 isinstance 白名单并入 `ObjectStorageSource`；既有 `FileStorageSource`/`PathSource` 行为不变。
- `src/app.py`（+2，已批豁免）：`from src.api.oss_import import oss_import_bp`、`app.register_blueprint(oss_import_bp)`。
- `src/services/recording_deletion.py`（+6，180 行）：`delete_recording_completely` 在 `SpeakerVoiceSample ... recording_id=None` 旁照同一做法加 `OssAutoImportObject.query.filter_by(recording_id=recording_id).update({'recording_id': None})`（SQLite 无 FK SET NULL；台账行保留、状态 imported，删除后不再列出/导入）。
- `config/env.example`（+20）：S3 段落末尾新增 5 个 `OSS_AUTO_IMPORT_*` 注释变量（各带 `# Default: ...` 行；非活跃赋值，`_active(env.example)==_active(env.transcription.example)` 保持成立；未出现 `CHECK_INTERVAL`/`MAX_PER_SCAN` 旧名；未改 `env.transcription.example`）。

### `git diff --stat` 原文
```
 config/env.example                   |  20 +++++++
 docs/devflow/bailian-funasr/STATE.md |   1 +
 src/app.py                           |   2 +
 src/models/__init__.py               |   2 +
 src/services/recording_create.py     |   1 +
 src/services/recording_deletion.py   |   6 +++
 src/services/recording_source.py     | 101 ++++++++++++++++++++++++++++++++++-
 static/locales/de.json               |  15 ++++++
 static/locales/en.json               |  15 ++++++
 static/locales/es.json               |  15 ++++++
 static/locales/fr.json               |  15 ++++++
 static/locales/lv.json               |  15 ++++++
 static/locales/pt-BR.json            |  15 ++++++
 static/locales/ru.json               |  15 ++++++
 static/locales/zh.json               |  15 ++++++
 15 files changed, 252 insertions(+), 1 deletion(-)
```
（`docs/devflow/bailian-funasr/STATE.md` 为工作区开始前既有变更，非本轮改动；新建未跟踪文件：`src/models/oss_import.py`、`src/services/oss_import.py`、`src/services/oss_import_ledger.py`、`src/api/oss_import.py`。）

行数：`oss_import.py` 392、`oss_import_ledger.py` 237、`recording_source.py` 293、`api/oss_import.py` 125、`models/oss_import.py` 38，均 ≤500；控制流嵌套 ≤3（claim/run_import/import_one 均卫语句+小函数）。`config.env.example` 与 8 个 locale 属配置/i18n 排除项。

## 逐条对应 AC

- **AC-2 列出待导入文件**：`GET /admin/oss-import/files` 管理员 200 / 非管理员 403 / 匿名 302（`@login_required`）；配置非法 200 `{enabled:false, error:'oss_import_prefix_invalid', config_error:...}`；仅前缀内音频/视频（与 file_monitor 白名单一致、忽略 `/` 目录占位、大小写不敏感）；排除 imported，标 `failed`/`importing`（超时视为 failed）/`modified_recently`；字段 `key/filename/size/last_modified/status/modified_recently/etag/error/attempts` + `total/offset/limit/total_size/has_more`；倒序分页（默认 limit 100，limit 1..500、offset 用 `has_more` 取完）；不返回凭据/端点。已满足。
- **AC-3 导入命令**：`POST /admin/oss-import/import` 管理员 + 全局 CSRF（未豁免）；`keys` 校验（非 dict/非 list/空/非字符串/超 `MAX_IMPORT_PER_REQUEST` → 400）；逐 key 重新校验前缀/扩展名/长度、HEAD 取当前 ETag/LastModified、`modified_recently` 拒绝（`oss_import_recently_modified`）；每 key 独立结果，单项异常不影响其余；failed 台账行由 `claim_row` 抢占可重试；错误码稳定且响应不含 boto 异常文本；`strings`/端点/凭据不入响应与日志。已满足。
- **AC-4 复用管线/保留源对象/归属管理员**：调用 `ingest_uploaded_recording(owner=admin(首个 is_admin), source=ObjectStorageSource, form={}, original_filename=..., processing_source='oss_auto_import', enforce_upload_limits=False, replay_duplicates=False, prepare=_record_ref)`；源对象只 `head_object`/`download_file` 读，不删除不移动；临时目录在 `finally: source.close()` 与下载异常时清理；`build_recording_key` 与队列由既有管线完成。已满足。
- **AC-5 去重/删除后不复现/失败可重试**：唯一约束 `(bucket,key,etag)` 占位；第二次返回 `oss_import_already_imported`；删除录音时 `recording_deletion.py` 将 `recording_id` 置 NULL 且行保留（SQLite 无 FK SET NULL 的显式兜底），对象不再列出/不可再导；ETag 变化 = 新行（可导）；失败记 `failed`+`attempts`+脱敏 `error`(≤255，存稳定 code)。已满足。
- **AC-6 并发/崩溃恢复**：`claim_row` 过期 importing 条件 UPDATE 抢占并 +1 attempts 作为令牌；处理期间 `renew`/`renew_from_download`（独立连接、30s 节流、`THREADING.Lock`）刷新 `updated_at`；写回 `mark_imported`/`mark_failed` 均条件 `WHERE status='importing' AND attempts=?`，rowcount=0 不覆盖他人返回 `oss_import_in_progress`；prepare 失去占位抛 `LostPlaceholder` 让 ingest 回滚 + 清 staging + 500，本模块 `still_held()` 判 `oss_import_in_progress`；崩溃窗口按 `ref='v1:'+sha256(bucket\nkey\netag)` 查 `RecordingExternalRef` 且确认 `Recording` 存在 → 置 imported 返回 `already_imported` 不重复入库；下载后 HEAD 复验 ETag 不一致 → `oss_import_etag_changed`。已满足。
- **AC-7 大文件/超时**：同步逐 key 导入，每 key 下载走 `download_file`（s3transfer 分块回调续期）；临时文件清理；转写交既有队列。已满足。
- **AC-9 配置与文档**：5 个 env 每次调用读取；前缀规范化/冲突校验函数可测（`load_config`/`prefixes_conflict`/`_normalize_prefix`）；`config/env.example` 含 Default 行；不新增凭据 env；未出现废弃 `CHECK_INTERVAL`/`MAX_PER_SCAN`。已满足（`test_env_config_contract.py` 通过）。
- **AC-10 不回归与安全**：未改 `file_monitor.py`、`alibaba_funasr.py`、`s3.py`、既有上传/转写流程；`SOURCES` 含 `oss_auto_import`；无新后台线程（`start_single_instance` 未动）；日志/错误不含凭据/端点/bucket；新表由 `db.create_all()` 建（`init_db.py:374` 每次启动调用），旧库升级自动建表；未改前端、未改旧表。已满足。

## 验证证据（实际执行，Windows + 内存 shim；未改任何测试文件）

shim 脚本（临时，不入库）：`<temp>/run_tests_shim.py`（注入 `fcntl.flock`、`os.geteuid`、`os.O_NOFOLLOW` 后调用 `pytest.main`）。

1. 语法编译（全部本轮文件）：
```
$ .venv/Scripts/python.exe -m py_compile src/models/oss_import.py src/models/__init__.py src/services/oss_import.py src/services/oss_import_ledger.py src/services/recording_source.py src/services/recording_create.py src/services/recording_deletion.py src/api/oss_import.py src/app.py && echo COMPILE_OK
COMPILE_OK
```

2. 既有相关测试（env 契约 / recording_source / recording_create_owner）：
```
$ PYTHONUTF8=1 PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe run_tests_shim.py tests/test_env_config_contract.py tests/test_recording_source.py tests/test_recording_create_owner.py -q --tb=short -p no:warnings
...........................                                              [100%]
27 passed in 38.88s
PYTEST_RC= 0
```

3. 本地化测试：
```
$ ... run_tests_shim.py tests/test_localization.py -q --tb=short -p no:warnings
1 failed, 93 passed in 46.60s  （失败为既有基线：test_no_local_file_size_formatter 指向 src/api/api_v1.py:100，HEAD 已存在，与本轮无关）
$ ... run_tests_shim.py tests/test_localization.py -q -k "not test_no_local_file_size_formatter"
93 passed, 1 deselected in 25.84s
PYTEST_RC= 0
```
本轮新增 15 个 `oss_import_*` apiError 键通过 `test_every_api_error_code_has_a_message`、各语言键集合一致、非空、占位符规则。

4. 日志隐私测试：
```
$ ... run_tests_shim.py tests/test_log_file_names.py tests/test_log_content.py -q --tb=line -p no:warnings
25 passed in 14.98s
PYTEST_RC= 0
```

5. 启动单实例测试：`tests/test_startup_single_instance.py` 在本地 Windows 无法起子进程（子进程缺 `fcntl`，`ModuleNotFoundError`，环境限制非本轮改动；本轮未新增线程/调度器，`startup.py` 未改）。3 个多进程用例失败，6 个单进程用例通过。

6. 服务/台账/真实 boto3 自检（临时脚本，不入库）：
- 前缀/列表/分页/扩展名/目录占位/配置校验：`SMOKE_OK`（`list: 2 ['recording/a.mp3', 'recording/sub/d.wav']`、`prefix='recording/'` 时 `prefixes_conflict('recording/','recordings/') is False`、`recordings/sub` → `config_error='oss_import_prefix_invalid'`）。
- 台账占位/重复/超时抢占/旧持有者写失败/新持有者写成功：`LEDGER_RECHECK_OK`（`claim2 -> oss_import_in_progress`；`claim3 attempts==2`；旧 `renew() is False`、`mark_imported(旧) is False`；`mark_imported(新, 42) is True`）。
- 真实 `boto3` 客户端 + 本地 HTTP 假 S3 endpoint（不使用 fake client）：
```
real boto3 callback calls: 1 first amount: 17000
REAL_BOTO3_CALLBACK_OK lost: False
```
（s3transfer 以 `callback(bytes_transferred=...)` → boto3 `on_progress` → `Callback(bytes_amount)` 位置参数；`renew_from_download(self, bytes_amount=0)` 接收该参数，符合实测。）
- 真实 boto3 端到端 `import_one`（mock 掉 `src.api.recordings.ingest_uploaded_recording` 以避免 ffprobe/转写）：
```
result: {'key': 'recording/z.mp3', 'status': 'imported', 'already_imported': False, 'recording_id': 1, 'error_code': None}
ledger: imported 1 1 None
ref: oss-import object v1:6d8 67 z.mp3
ingest args: oss_auto_import False False {}
second: {'key': 'recording/z.mp3', 'status': 'failed', 'recording_id': None, 'error_code': 'oss_import_already_imported'}
E2E_OK
```
- 崩溃恢复（importing 超时 + 外部引用 + Recording 存在）→ `already_imported: True` 且录音数仍为 1；删除录音后台账 `recording_id` 置 NULL、再导 `already_imported`（`CRASH_RECOVERY_OK`）。
- 路由（在 app context 外 / 按测试同款方法；app context 内连用两 client 会因 `g._login_user` 缓存互相沿用，为自测脚本问题，非缺陷）：管理员 GET 200 / 配置关闭返回 `enabled:false`；非管理员 GET/POST 403（`admin_required`）；匿名 302/401；`limit=0` → 400 `oss_import_invalid_paging`；`limit=abc` → 400 `invalid_integer_value`；POST 非 dict/空 keys/非 list → 400；CSRF 开启无 token POST → 400（Flask-WTF）。

## open questions

1. `tests/test_cov_admin.py::_ADMIN_ENDPOINTS` 与 `tests/test_audit_log_coverage.py` 的新路由登记由 ③ 处理（②未改测试文件）。`src/api/oss_import.py` 不含 `Recording` 等被扫字段，预计不会被审计覆盖扫描命中；如命中请在 `ADMIN_NOT_AUDITED` 加 `oss_import.list_files` / `oss_import.import_files`。
2. 仓库既有基线：`tests/test_localization.py::test_no_local_file_size_formatter` 在 HEAD 即失败（`src/api/api_v1.py:100`，`API_SIZE_FORMATTERS` 过滤逻辑与错误位置差异），非本轮引入。
3. 本机 Windows 跑 `tests/test_startup_single_instance.py` 多进程用例受 `fcntl` 缺失限制失败（环境问题），Linux/CI 应可跑；本轮未新增线程/调度器。
4. `recording_source.py` `ObjectStorageSource.save_and_hash` 为按需 `stage()` 的完整实现，未对 `PathSource`/`FileStorageSource` 改变行为。

## Round 1 修复（2026-12-25，05-tests 3 条预期 FAIL + 用户裁定）

只做派单 3 项（F1/F2/F3），未碰任何测试文件；未新增测试兜底，无仅测试可达分支。

### 改动摘要与文件

- **F1 `src/services/recording_deletion.py`（180→184 行）**：在 `OssAutoImportObject... recording_id=None` 旁新增
  `RecordingExternalRef.query.filter_by(recording_id=recording_id).delete(synchronize_session=False)`
  （`from src.models import OssAutoImportObject, RecordingExternalRef` 同一 import 语句）。
  执行位置：在 `db.session.delete(recording)` 之前、与置空台账同处，同一事务提交。
  删除**全部 system** 的引用（模型声明 ON DELETE CASCADE，SQLite 不执行；残留会在 id 复用时挂到新录音上，且崩溃对账 `find_existing_recording` 可能误信旧引用）。已核对其他调用方：webhook 的 `external_refs` 仅用于 `recording.updated` 等非删除事件（`webhook_dispatch.py:727-730` 排除 `recording.deleted`），删除后无调用方依赖这些引用保留；`RecordingExternalRef` 随录音删与模型声明一致。
- **F2 `src/api/recordings.py::index()`（~4243 行，已批豁免，只改 1 行条件 + 同步注释）**：`show_oss_import_button = current_user.is_authenticated and current_user.is_admin and _oss_config.enabled`（去掉 `and not _oss_config.config_error`）。注释同步为 AC-1 2026-12-25 用户裁定：前缀非法时按钮仍显示，弹窗显示 API 返回的配置错误（`GET /admin/oss-import/files` 已返回 `enabled:false + config_error`）。
- **F3 `src/services/oss_import.py`（392→413 行）与 `src/services/recording_source.py`（293→297 行）**：
  - `recording_source.py`：`ObjectStorageSource` 新增只读方法 `local_path()`，返回已 stage 的本地临时路径（首次调用时 `stage()` 下载）；不暴露 bucket/key/凭据。
  - `oss_import.py`：新增 `_ingest_form(source, last_modified)`：先 `src.utils.ffprobe.get_creation_date(source.local_path(), use_file_mtime=False)`，返回非 None → `{}`（不传 `file_last_modified`，让 ingest 走文件自带 creation_time 分支；`ffprobe` 内部已对 probe 失败 catch 并返回 None，读失败不阻断导入）；为 None 且 `last_modified` 有值 → `{'file_last_modified': str(int(last_modified.replace(tzinfo=timezone.utc).timestamp()*1000))}`（naive UTC 按 UTC 换算毫秒）；为 None 且无 `last_modified` → `{}`（ingest 走当前时间）。
  - `_ingest(..., form)` 接收 `form` 参数；`_run_import(..., last_modified)` 在下载、续期、ETag 复验通过后计算 `form = _ingest_form(source, last_modified)` 再调 `_ingest`；`_import_one` 把已解析的 `last_modified` 传给 `_run_import`。
  - 优先级链（未改 `recording_ingestion.py`）：文件名日期（用户开启）→ 文件内 creation_time（`_ingest_form` 读到则 form 无 `file_last_modified`）→ OSS LastModified → 当前时间。
  - 嵌套：`_ingest_form` 仅 2 个卫语句；`_run_import` 仍为线性卫语句链，无新增深层嵌套；行数 `oss_import.py` 413、`recording_source.py` 297、`recording_deletion.py` 184，均 ≤500。

### 验证证据（实际执行原文）

环境：`.venv/Scripts/python.exe`（Python 3.12.8，Windows）；pytest shim：`<temp>/shim.py`（注入 `fcntl.flock`/`os.geteuid`/`os.O_NOFOLLOW` 后 `pytest.main`，临时文件在仓库外，不入库）。`PYTHONUTF8=1 PYTHONIOENCODING=utf-8`。

1. 语法编译 + 行数：
```
$ wc -l src/services/oss_import.py src/services/recording_source.py src/services/recording_deletion.py
  413 src/services/oss_import.py
  297 src/services/recording_source.py
  184 src/services/recording_deletion.py
$ .venv/Scripts/python.exe -m py_compile src/services/recording_deletion.py src/api/recordings.py src/services/oss_import.py src/services/recording_source.py && echo COMPILE_OK
COMPILE_OK
```

2. 三条原 FAIL 用例逐条验证：
```
$ ... .venv/Scripts/python.exe <temp>/shim.py \
    tests/test_oss_import_ledger.py::test_deleting_a_recording_removes_its_external_ref_and_a_free_id_reuse_cannot_cross_wire \
    tests/test_oss_import_routes.py::test_home_button_shown_for_admin_when_prefix_is_misconfigured \
    tests/test_oss_import_dates.py::test_mp3_without_creation_time_uses_oss_last_modified \
    -v --tb=short -p no:warnings
tests/test_oss_import_ledger.py::test_deleting_a_recording_removes_its_external_ref_and_a_free_id_reuse_cannot_cross_wire PASSED [ 33%]
tests/test_oss_import_routes.py::test_home_button_shown_for_admin_when_prefix_is_misconfigured PASSED [ 66%]
tests/test_oss_import_dates.py::test_mp3_without_creation_time_uses_oss_last_modified PASSED [100%]
3 passed in 9.59s
PYTEST_RC= 0
```

3. 5 个 OSS 新测试文件全量（确认 3 条由 fail→pass，且其余 108 条无回归）：
```
$ ... <temp>/shim.py tests/test_oss_import_ledger.py tests/test_oss_import_routes.py \
    tests/test_oss_import_dates.py tests/test_oss_import_service.py tests/test_oss_import_concurrency.py \
    -q --tb=short -p no:warnings -x
........................................................................ [ 64%]
.......................................                                  [100%]
111 passed in 56.36s
PYTEST_RC= 0
```
（05-tests 基线为 `3 failed, 108 passed`；本轮 `111 passed`。）

4. 涉及文件既有回归：
```
$ ... <temp>/shim.py tests/test_recording_deletion.py tests/test_recording_source.py tests/test_recording_ingestion.py \
    -q --tb=short -p no:warnings -m "not slow"
........................................................................ [ 43%]
........................................................................ [ 86%]
.......................                                                  [100%]
167 passed in 11.44s
PYTEST_RC= 0
```

### 确认 PASS 的用例（fail→pass）

- `tests/test_oss_import_ledger.py::test_deleting_a_recording_removes_its_external_ref_and_a_free_id_reuse_cannot_cross_wire`（F1，FAIL→PASS）
- `tests/test_oss_import_routes.py::test_home_button_shown_for_admin_when_prefix_is_misconfigured`（F2，FAIL→PASS）
- `tests/test_oss_import_dates.py::test_mp3_without_creation_time_uses_oss_last_modified`（F3，FAIL→PASS）
- 另：`tests/test_oss_import_dates.py` 的 creation_time 优先、文件名日期优先两条及全部 5 文件 111 条保持 PASS；`test_recording_deletion.py`/`test_recording_source.py`/`test_recording_ingestion.py` 167 条回归 PASS。

### Round 1 open questions

无（F1 删除全部 system 的 `RecordingExternalRef` 与模型 ON DELETE CASCADE 声明一致，已核对无调用方依赖删除后残留引用）。

## CP3 Round 2 修复（2026-12-25，06-review-fixes.md F1/F2/F5/F7/F8；F4 不改代码）

只改生产代码（`src/`、`templates/`、`static/js/`），未改任何测试文件、conftest/pytest.ini；未用 git stash/checkout/reset/clean；未 commit/push。

### 改动摘要与文件（本轮修改文件）

- **F1 `src/services/recording_deletion.py`（184→196 行）**：新增 `clear_recording_links(recording_id)`：`OssAutoImportObject.query.filter_by(recording_id=...).update({'recording_id': None})` + `RecordingExternalRef.query.filter_by(recording_id=...).delete(synchronize_session=False)`（原在 `delete_recording_completely` 中的两段原样抽出，语义不变）；`delete_recording_completely` 在原位置改为调用 `clear_recording_links(recording_id)`。未改 speaker/voice sample 等既有逻辑。
- **F1 `src/services/job_actions.py`（480→482 行，≤500）**：`delete()` 的 `if deletes_recording(job)` 分支，在 `db.session.delete(recording)` 之前、与 `forget_recording_sessions`/`delete_attachment_files` 同处调用 `clear_recording_links(recording.id)`（import 合并进同一 `from src.services.recording_deletion import (...)` 语句，+2 行）。同一 session 事务，沿用该函数末尾现有 `db.session.commit()` 与审计顺序，未改其他逻辑。
- **F2 `src/services/oss_import.py`（413 行）**：`_ingest` 中 `response, status = result if isinstance(result, tuple) else (result, getattr(result, 'status_code', 200))` → `response, status = result`（`ingest()` 所有返回均为 `(jsonify(...), status)` 元组，`src/services/recording_ingestion.py` 各 return 点已核对；无测试 mock 单对象返回）。
- **F5 `src/services/oss_import.py`**：`_ingest` 的 `except Exception` 与 `import_one` 的兜底 `except Exception` 两处 `_logger().error(..., exc_info=True)` 去掉 `exc_info=True`，只保留 `type(exc).__name__` 脱敏消息（与同文件 `_read_head`/download failed 日志一致）。核对 `oss_import_ledger.py` 仅 `type(exc).__name__`（无 exc_info）；`src/api/oss_import.py` 的 `_logged_failure` 原走 `route_errors.internal_error` → `log_unexpected`（会以 `%r` + traceback 记原始异常文本，botocore 异常可含 endpoint/bucket），按 AC-10「只记类型/脱敏」改为 `db.session.rollback()` + `error_reference()` + `current_app.logger.error("Unexpected error %s in %s %s: %s", ref, method, path, type(exc).__name__)` + `api_error('unexpected_error_ref', ref=ref)` + `error_id` + 500（响应体/状态码与之前一致，`tests/test_oss_import_routes.py::test_unexpected_exception_becomes_500_without_exception_text` 通过；未改共享 `route_errors.py`，不影响 `test_route_errors.py`）。`src/api/oss_import.py` 125→133 行。
- **F7 `templates/components/phone/list-sheets.html`（160→169 行）**：手机菜单 `phone_sheet('menu')` 的 `{% if current_user.is_authenticated %}` 区域内、admin/group 入口之后加 Jinja 门控 `{% if current_user.is_authenticated and show_oss_import_button is defined and show_oss_import_button %}` 的按钮：`class="ph-row" data-phone-menu-item="oss-import" data-phone-oss-import @click="closePhoneSheet(); openOssImport()"`，`aria-label`/`title` 与 `v-text` 用已有 `nav.ossImport`，图标 `fa-cloud-download-alt`。`list-sheets.html` 仅由 `components/sidebar.html` 在 `isMobile` 时 include，`sidebar.html` 仅 `index.html` include；三路由（`/`、`/recordings/<id>`、`/label/<name>`）经 `index()` 传 `show_oss_import_button`，其他页不渲染该模板/不传变量为 falsy。未改 `app.modular.js`（`openOssImport` 已展开进根实例，`closePhoneSheet` 已在根实例暴露）。
- **F8 `static/js/modules/composables/oss-import.js`（375→381 行，≤500）**：`runImport` 中 `await loadOssImportFiles(false)` 之后，若 `showOssImportModal.value` 仍为真则 `nextTick(() => document.querySelector('[data-oss-import-modal]')?.focus())`（重载后焦点回 overlay，Esc 恢复生效）；保留 `openOssImport` 原聚焦逻辑。控制流嵌套未增（`runImport` 内 `if` 深度 1）。
- **F4**：按队长转达用户 20:35 裁定，不改 `recordings.py`。

行数：`job_actions.py` 482、`recording_deletion.py` 196、`oss_import.py` 413、`api/oss_import.py` 133、`oss-import.js` 381、`list-sheets.html` 169，均 ≤500。

### 验证证据（实际执行原文）

环境：`.venv/Scripts/python.exe`（Python 3.12.8，Windows）；shim `<temp>/shim.py`（注入 `fcntl.flock`/`os.geteuid`/`os.O_NOFOLLOW` 后 `pytest.main`，仓库外）；`PYTHONUTF8=1 PYTHONIOENCODING=utf-8`。

1. 语法/行数检查：
```
$ wc -l src/services/job_actions.py src/services/recording_deletion.py src/services/oss_import.py static/js/modules/composables/oss-import.js templates/components/phone/list-sheets.html
  482 src/services/job_actions.py
  196 src/services/recording_deletion.py
  413 src/services/oss_import.py
  381 static/js/modules/composables/oss-import.js
  169 templates/components/phone/list-sheets.html
$ .venv/Scripts/python.exe -m py_compile src/services/recording_deletion.py src/services/job_actions.py src/services/oss_import.py && echo COMPILE_OK
COMPILE_OK
$ node --input-type=module --check < static/js/modules/composables/oss-import.js && echo NODE_CHECK_OK
NODE_CHECK_OK
$ .venv/Scripts/python.exe -m py_compile src/api/oss_import.py src/services/oss_import.py && echo COMPILE_OK
COMPILE_OK
```

2. 修复前基线（F1/F7 预期 FAIL 已复现）：
```
$ ... <temp>/shim.py tests/test_oss_import_job_delete.py tests/test_oss_import_routes.py -q --tb=line -p no:warnings -k "job or phone or index_routes"
FAILED tests/test_oss_import_job_delete.py::test_deleting_a_failed_job_of_an_oss_recording_clears_refs_and_pointer
FAILED tests/test_oss_import_routes.py::test_phone_menu_shows_oss_import_for_admin_when_enabled
FAILED tests/test_oss_import_routes.py::test_phone_menu_shows_oss_import_on_the_index_routes_for_admin_only
3 failed, 3 passed, 34 deselected in 9.85s
PYTEST_RC= 1
```

3. 修复后 F1/F7 逐条（verbose）：
```
$ ... <temp>/shim.py tests/test_oss_import_job_delete.py tests/test_oss_import_routes.py::test_phone_menu_shows_oss_import_for_admin_when_enabled tests/test_oss_import_routes.py::test_phone_menu_shows_oss_import_on_the_index_routes_for_admin_only tests/test_oss_import_routes.py::test_phone_menu_hides_oss_import_when_feature_is_off tests/test_oss_import_routes.py::test_phone_menu_hides_oss_import_for_non_admin -v --tb=short -p no:warnings
tests/test_oss_import_job_delete.py::test_deleting_a_failed_job_of_an_oss_recording_clears_refs_and_pointer PASSED [ 20%]
tests/test_oss_import_routes.py::test_phone_menu_shows_oss_import_for_admin_when_enabled PASSED [ 40%]
tests/test_oss_import_routes.py::test_phone_menu_shows_oss_import_on_the_index_routes_for_admin_only PASSED [ 60%]
tests/test_oss_import_routes.py::test_phone_menu_hides_oss_import_when_feature_is_off PASSED [ 80%]
tests/test_oss_import_routes.py::test_phone_menu_hides_oss_import_for_non_admin PASSED [100%]
5 passed in 10.00s
PYTEST_RC= 0
```

4. 全部 OSS 新测试 7 文件（含 F4 反转、F9 独立连接、F1、F7）：
```
$ ... <temp>/shim.py tests/test_oss_import_service.py tests/test_oss_import_ledger.py tests/test_oss_import_concurrency.py tests/test_oss_import_routes.py tests/test_oss_import_dates.py tests/test_oss_import_job_delete.py tests/test_oss_import_takeover.py -q --tb=short -p no:warnings
........................................................................ [ 61%]
..............................................                           [100%]
118 passed in 62.50s (0:01:02)
PYTEST_RC= 0
```

5. F1 相关既有回归（③ 要求的三组 + 本轮追加）：
```
$ ... <temp>/shim.py tests/test_recording_deletion.py tests/test_api_v1_external_refs.py tests/test_webhooks_include_shared.py -q --tb=short -p no:warnings
43 passed in 11.53s
PYTEST_RC= 0
$ ... <temp>/shim.py tests/test_recording_deletion.py tests/test_api_v1_external_refs.py tests/test_webhooks_include_shared.py tests/test_job_actions_owner.py tests/test_job_actions_paths.py tests/test_route_errors.py tests/test_phone_layout_markup.py -q --tb=short -p no:warnings
96 passed in 20.98s
PYTEST_RC= 0
```
（另：`test_job_actions_owner.py tests/test_job_actions_paths.py tests/test_phone_layout_markup.py tests/test_untrusted_text.py tests/test_route_errors.py tests/test_request_body_validation.py` 395 passed in 33.10s；`test_phone_layout_markup.py test_untrusted_text.py test_unified_header.py test_page_assets.py` 144 passed, 2 failed（`test_page_assets.py` 两个 Windows 路径分隔符用例，属 05-tests 已登记已知环境失败），1 skipped。）

6. F5 日志脱敏探针（临时脚本，仓库外，已删）：
```
HAS_ENDPOINT False HAS_SECRET False HAS_TRACEBACK False
LOG: OSS import failed for one key: Boom
OSS import HEAD failed: Boom
```
```
STATUS 500 CODE unexpected_error_ref REF d5f88185
BODY_HAS_SECRET False
LOG_HAS_SECRET False LOG_HAS_TRACEBACK False
LOG: Unexpected error d5f88185 in GET /admin/oss-import/files: RuntimeError
```

### 确认 PASS 的用例（fail→pass）

- `tests/test_oss_import_job_delete.py::test_deleting_a_failed_job_of_an_oss_recording_clears_refs_and_pointer`（F1，FAIL→PASS）
- `tests/test_oss_import_routes.py::test_phone_menu_shows_oss_import_for_admin_when_enabled`（F7，FAIL→PASS）
- `tests/test_oss_import_routes.py::test_phone_menu_shows_oss_import_on_the_index_routes_for_admin_only`（F7，FAIL→PASS）
- 保持 PASS：`test_oss_import_routes.py::test_phone_menu_hides_oss_import_when_feature_is_off`、`test_phone_menu_hides_oss_import_for_non_admin`、`test_button_shown_on_the_index_routes_for_admin_only`（F4）、`test_oss_import_takeover.py::test_placeholder_taken_over_by_separate_connection_in_prepare_rolls_back`（F9）、`test_oss_import_ledger.py` F1 用例及全部 7 文件 118 条；`test_recording_deletion.py`/`test_api_v1_external_refs.py`/`test_webhooks_include_shared.py` 43 条回归 PASS。

### CP3 Round 2 open questions

无。F5 附带将 `src/api/oss_import.py::_logged_failure` 改为只记异常类名（未改共享 `route_errors.py`）；`test_oss_import_routes.py::test_unexpected_exception_becomes_500_without_exception_text` 仍 PASS。F8 浏览器 375/PC 复验待 ③ `cp3_verify`。
