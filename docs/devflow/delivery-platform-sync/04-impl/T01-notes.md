# T01 后端实现 notes

工作区：隔离 worktree `<worktree>`（分支 `feat/delivery-platform-sync`，基线 `6b7213c`）。未改任何测试文件/`conftest.py`，未 commit/push。

## 改动/新增文件

新增（均 ≤500 物理行，控制流嵌套 ≤3）：
- `src/services/oss_key_dates.py`（26 行）：`date_dir_of_key(key)`，取文件名之前最后一个合法 `YYYY-MM-DD` 目录段（`date.fromisoformat` 校验）。
- `src/services/delivery_platform_client.py`（174 行）：`SyncConfig`、`load_config()`（每次现读 env；ENABLED 宽松布尔默认 false；BASE_URL http/https 绝对 URL、去尾斜杠、拒绝用户名/口令/路径/query/fragment；API_KEY 用 `secret_from_env('DELIVERY_PLATFORM_API_KEY')`；TIMEOUT 默认 30、clamp 1..120）；`send_documents(config, payload)` 返回 `(ok, data, error_code)`：httpx POST `{base}/api/v1/recordings/files/sync`、Bearer、UTF-8 JSON `ensure_ascii=False`、`httpx.Timeout(seconds)`、`follow_redirects=False`、`trust_env=False`、默认 TLS 校验、不自动重试；按状态码/响应契约映射错误、保留归一化 `documents:[{kind,status}]`；日志仅状态码/异常类名/稳定码，且把 `httpx`/`httpcore` logger 调到 WARNING 防请求 URL 进日志。
- `src/services/delivery_sync_documents.py`（206 行）：`build_payload(recording)` 返回 `(payload, error_code)`；`source/recording_id/recording_uid`（`r<id>-<created_at UTC YYYYMMDDTHHMMSSffffffZ>`，`created_at` 缺失用 `19700101T000000000000Z`，不用 `updated_at`）/`oss_key`（台账 `status='imported'` 最新行）/`title`/`meeting_date`/`date_dir`（key 日期目录优先，否则所有者本地日期，再兜底 UTC 当日）/`participants`；原文与摘要 Markdown、固定中文元数据行、文件名（`<标题>_<日期>_<人物>_原文.md`/`_摘要.md`，清洗/分隔符归一/≤180 字符先压人物加「等」再压标题，空标题 `recording_<id>`）；无内容/超 1,048,576 字节错误码。
- `src/services/delivery_sync.py`（83 行）：`MAX_RECORDINGS_PER_REQUEST = 50`；`sync_recordings(user, recording_ids)` 返回 `(results, error_code)`；逐条加载/`has_recording_access` 判 VIEW（管理员无额外查看权）/构建/调用/逐条异常兜底 `delivery_sync_failed`；每条写 `recording.delivery_synced` 审计（仅 `count`、`code`）。
- `src/api/delivery_sync.py`（86 行）：新 blueprint `delivery_sync_bp`，`POST /admin/delivery-sync/send`；`login_required`、非管理员 403 `admin_required`；`json_object_body()` + `is_int_list` 校验；400/503 码；结果 code→静态 `api_error('delivery_sync_*')` 本地化；`_logged_failure` 仅类名+ref。

修改：
- `src/api/recordings.py`（+10/-1）：`index()` 计算并传 `show_delivery_sync_button`（已登录管理员且 ENABLED，配置非法仍显示）。
- `src/services/oss_import.py`（+2）：`_object_summary` 增 `'date_dir': date_dir_of_key(key)`。
- `src/utils/secret_env.py`（+1）：`SECRET_NAMES` 加 `DELIVERY_PLATFORM_API_KEY`。
- `src/services/audit.py`（+1）：`EVENTS` 加 `'recording.delivery_synced': ('access', frozenset({'count', 'code'}))`。
- `docs/admin-guide/audit-log.md`（+1）：事件表补 `recording.delivery_synced` 行（详情 `count`、`code`；队长已批准）。
- `src/app.py`（+2）：import 并注册 `delivery_sync_bp`。
- `config/env.example`（+20）：4 个 env 说明（含 `DELIVERY_PLATFORM_API_KEY_FILE`；默认值注释 `# Default: unset.`/`false`/`30.`）。
- `static/locales/{en,de,es,fr,lv,pt-BR,ru,zh}.json`（各 +14）：`server.apiError.delivery_sync_*` 全部 14 键；`{{max}}` 仅 `too_many_ids`。

未改：`src/api/admin.py`、测试、`conftest.py`、模板/JS、既有下载/OSS 导入/S3/FunASR 逻辑。未新增 DB 表/列/线程。

## 验收条件对应

1. `date_dir_of_key` + `_object_summary` `date_dir`：已实现；排序/分页/状态未动，不访问 S3。
2. `load_config`：已实现（disabled→`delivery_sync_disabled`，enabled 不完整/非法→`delivery_sync_not_configured`）。
3. `send_documents`：已实现；映射 `timeout`/`connection_failed`/`auth_failed`/`platform_rejected`/`platform_error`/`document_failed`。
4. `build_payload`：已实现；原文默认模板/基础格式、摘要链接绝对化、元数据、文件名压缩、无内容/超限检查、不发翻译稿。
5. `sync_recordings`：已实现；逐条权限/错误/审计/顺序稳定；审计事件已注册并写入 `docs/admin-guide/audit-log.md`。
6. `POST /admin/delivery-sync/send`：已实现；非对象/缺字段/非 list/空/非正整数→400 `delivery_sync_invalid_ids`（json_object_body 的 body 错误统一映射为该码）；>50→400 `delivery_sync_too_many_ids`（`max=50`）；disabled/not_configured→503；意外异常 500 `unexpected_error_ref` 不回显异常文本。
7. `recordings.py::index()` 传 `show_delivery_sync_button`：已实现（仅首页三路由）。
8. `SECRET_NAMES` + env.example：已实现；`test_env_config_contract.py` 10 passed。
9. 8 个 locale 14 键：已实现；locale 键集合与 en 一致。
10. 新文件行数 26/174/206/83/86，嵌套 ≤3；豁免文件仅极小改动。

## 验证命令与输出摘要

环境：Windows Python 3.12.8（`<venv-python>`）；仓库外临时 shim（注入 `fcntl.flock`/`os.geteuid`/`os.O_NOFOLLOW` 后 `pytest.main`，未入仓库，跑完已删）。测试命令均 `PYTHONUTF8=1 PYTHONIOENCODING=utf-8`。

1. 编译：
   `python -m py_compile src/services/oss_key_dates.py src/services/delivery_platform_client.py src/services/delivery_sync_documents.py src/services/delivery_sync.py src/api/delivery_sync.py src/services/oss_import.py src/services/audit.py src/utils/secret_env.py src/api/recordings.py src/app.py`
   → `COMPILE_OK`。

2. `pytest -q tests/test_env_config_contract.py` → `10 passed`。

3. `pytest -q tests/test_localization.py tests/test_audit_log_coverage.py`（补 `docs/admin-guide/audit-log.md` 后复跑）
   → `1 failed, 103 passed`：
   - 唯一失败 `test_localization.py::test_no_local_file_size_formatter`：`src/api/api_v1.py:100`（既有基线问题，本票未触碰该文件；队长已确认不用处理）。
   - `tests/test_audit_log_coverage.py` 全通过（含 `test_every_event_is_documented`）；本票新增 locale 键与 `api_error('delivery_sync_*')` 扫描均通过。

4. `pytest -q tests/test_oss_import_service.py tests/test_oss_import_routes.py` → `86 passed`。

5. `pytest -q tests/test_secret_env.py` → `6 failed, 62 passed`：
   - `test_the_test_suite_clears_every_secret_file_variable`：预期失败，`conftest.py` 的 `SECRET_FILE_BASE_NAMES` 尚未含 `DELIVERY_PLATFORM_API_KEY`（由 ③ 更新，本票不碰测试）。
   - 其余 5 项为 Windows 临时 shim/子进程与 bash 条目环境限制（子进程无 `fcntl`、入口脚本子进程解码），非本票逻辑；`test_every_listed_secret_has_a_read_path_in_the_code` 通过。

6. 仓库外临时冒烟脚本（真实 Flask test client + 本机 127.0.0.1 假 HTTP 服务 + 临时 SQLite，未入仓库，跑完已删除）→ `SMOKE_ALL_PASSED`（EXIT=0），覆盖：
   - `date_dir_of_key` 正常/非法/多段/根级/空；`load_config` 校验与 clamp；
   - HTTP 请求方法/路径/Bearer/Content-Type/UTF-8 JSON、全部 saved、单文档 failed、401/403/400/413/500/302 不跟随、非 JSON/结构异常、ConnectError→`connection_failed`、ReadTimeout→`timeout`；
   - `build_payload` 的 `recording_uid` 正则与编辑稳定/`created_at` 缺失固定 epoch、`oss_key`/`date_dir` 优先级、原文/摘要内容与链接绝对化、空标题兜底、人物压缩与标题压缩 ≤180、无内容、单文档、1 MiB 超限、分段 JSON 基础格式；
   - 路由 200 结果顺序/成功 documents/他人录音 `recording_not_found` 不泄露、无 key/base URL/标题/正文泄漏、各类非法 body 400、>50 400、disabled/not_configured 503、非管理员 403、`index()` 的 `show_delivery_sync_button` 四种状态、逐条意外异常兜底 `delivery_sync_failed`、审计 details 仅 `count`/`code`。

## Open questions

- 无（`docs/admin-guide/audit-log.md` 补行已由队长批准并完成；`test_no_local_file_size_formatter` 为既有基线问题，队长已确认不用处理；`test_secret_env` 已知待 ③ 更新 `conftest.py` / 环境限制）。

## 补充修复（2026-12-26，监工发现；T02 收口后）

仅改两个后端模块，未碰测试/`conftest.py`/前端/其它 docs，未 commit/push。

### 改动
- `src/services/delivery_sync_documents.py`（206→216 行）：
  - 引入 `src.utils.error_formatting.is_transcription_error`；`_transcript_body` 先 `(recording.transcription or '').strip()`，空或 `is_transcription_error(stripped)` 为真则视为无原文，返回 None（不生成 transcript 文档）。
  - 新增 `_SUMMARY_PLACEHOLDER_PREFIXES = ('[Summary generation failed', '[Summary skipped', '[Summary not generated]')`（不带冒号，覆盖 `[Summary skipped due to short transcription]`；不复用带冒号的 `recording_filters.SUMMARY_NEEDS_PREFIXES`）；`_summary_body` strip 后若以此开头则视为无摘要，返回 None。
  - 原文/摘要过滤沿用既有 `build_payload` 流程：原文正常+摘要失效→只生成 transcript 文档；两份都失效→返回 `(None, 'delivery_sync_no_content')`（不调用平台）；错误/占位文字不会进入 `content_md`；文件名/元数据/大小检查逻辑未改。
- `src/services/delivery_platform_client.py`（174→180 行）：
  - `_expected_kinds`：item 先判 `isinstance(dict)`，`kind` 先判 `isinstance(str)` 再查 `_KINDS`（避免 unhashable 触发 TypeError）。
  - `_validated_documents`：逐项先判 item 为 dict、`kind`/`status` 均为 str，再判断是否属于允许集合与集合/计数比较；平台返回数组/对象/数字等异常类型时返回 None → `delivery_sync_platform_error`，不抛异常变成 `delivery_sync_failed`。

### 验证命令与输出原文
1. 编译：
   `<venv-python> -m py_compile src/services/delivery_sync_documents.py src/services/delivery_platform_client.py` → `COMPILE_OK`。
2. 仓库外一次性 Python（stdin heredoc，非仓库内文件；Windows 注入 `fcntl`/`os.geteuid`/`os.O_NOFOLLOW` 兼容 shim；`PYTHONPATH=.`，从 `<worktree>` 运行）：
   - 原文 6 个 `TRANSCRIPTION_ERROR_PREFIXES` 各测原样/带首尾空白 → 仅生成 summary 文档，错误文字不进 `content_md`；
   - 摘要 4 种占位（含 `[Summary skipped due to short transcription]`）各测原样/带首尾空白 → 仅生成 transcript 文档；
   - 原文正常+摘要失败→只发原文；原文失败+摘要正常→只发摘要；两份都错误/占位/空白/None→`delivery_sync_no_content`；两份正常→两个文档；
   - `_interpret_response` 16 组异常响应/schema（顶层/`data`/`documents` 为 list/str/int，item 为 list/int/None/str，`kind`/`status` 为 list/dict/int）→ 全部 `(False, None, 'delivery_sync_platform_error')` 且无异常；`expected` payload 的 `kind` 为 list/dict/int → 同样 `platform_error` 无异常；正常全部 saved→成功、单文档 failed→`delivery_sync_document_failed` 且 `documents` 归一化。
   输出关键行：
   ```
   ERROR_PREFIXES_EXCLUDED: 6 prefixes x2 (plain/stripped) -> only summary doc
   SUMMARY_PLACEHOLDERS_EXCLUDED: 4 placeholders x2 (plain/stripped) -> only transcript doc
   TRANSCRIPT_ONLY_WHEN_SUMMARY_FAILED: OK
   SUMMARY_ONLY_WHEN_TRANSCRIPT_FAILED: OK
   BOTH_INVALID_NO_CONTENT: OK
   BOTH_VALID_TWO_DOCS: OK
   BAD_RESPONSE_TYPES_PLATFORM_ERROR: 16 cases, no exception
   BAD_EXPECTED_KINDS_SAFE: OK
   VALID_SAVED_AND_FAILED_STILL_WORK: OK
   ALL_CHECKS_PASSED
   ```

### Open questions
- 无。

## 摘要 ERROR_JSON 补充（2026-12-26）

testing 阶段监工补充项：`job_queue.py:995` 失败时会把 `recording.summary` 写成 `ERROR_JSON:{...}`，原 `_summary_body` 未排除，会当摘要正文发送。仅改一个后端模块，未碰测试/`conftest.py`/前端/其它 docs，未 commit/push。

### 改动
- `src/services/delivery_sync_documents.py`（216 行，行数未变）：`_summary_body` 先 `raw = (recording.summary or '').strip()`；若 `raw` 为空、或 `is_transcription_error(raw)` 为真（`src.utils.error_formatting`，原文已在用并已导入）、或以 `_SUMMARY_PLACEHOLDER_PREFIXES`（`[Summary generation failed` / `[Summary skipped` / `[Summary not generated]`）开头，返回 `None`（不生成摘要文档）。其它逻辑未改：原文正常+摘要失效→只发原文；两份都无效（含两份都是 `ERROR_JSON:`）→`delivery_sync_no_content`，不调用平台。

### 验证命令与输出原文
1. 编译与行数：
   `<venv-python> -m py_compile src/services/delivery_sync_documents.py` → `COMPILE_OK`；`wc -l` → `216`。
2. 仓库外一次性 Python（stdin heredoc，非仓库内文件；Windows 注入 `fcntl`/`os.geteuid`/`os.O_NOFOLLOW` 兼容 shim；`PYTHONPATH=.`，从 `<worktree>` 运行；仅验证 `build_payload` 过滤逻辑，stub 台账查询与链接基址）：
   ```
   SUMMARY_ERROR_JSON_ONLY_TRANSCRIPT: OK
   SUMMARY_ALL_ERROR_PREFIXES_EXCLUDED: OK (6 prefixes x2)
   BOTH_ERROR_JSON_NO_CONTENT: OK
   BOTH_ALL_ERROR_PREFIXES_NO_CONTENT: OK
   ORIGINAL_PLACEHOLDERS_EXCLUDED: OK (4 variants x2)
   NORMAL_AND_EMPTY_REGRESSION: OK
   ALL_CHECKS_PASSED
   ```
   覆盖：摘要 `ERROR_JSON:{...}` + 原文正常 → 仅 transcript 文档且内容不含 `ERROR_JSON`；摘要 6 个 `TRANSCRIPTION_ERROR_PREFIXES` 各测原样/带首尾空白 → 仅 transcript；原文与摘要均 `ERROR_JSON:`（及其余错误前缀）→ `delivery_sync_no_content`；原 3 类占位前缀（含 `[Summary skipped due to short transcription]`）原样/带首尾空白 → 仅 transcript；原文+摘要正常 → 两文档；空/`None` → `delivery_sync_no_content`。
3. 既有文档测试：`pytest -q tests/test_delivery_sync_documents.py` → `69 passed`（另含 DeprecationWarning，无失败）。

### Open questions
- 无。
