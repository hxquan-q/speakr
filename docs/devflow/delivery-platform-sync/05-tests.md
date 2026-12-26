# 05 测试报告（delivery-platform-sync）

> 任务：testing 相位整体回归（T01 后端 + T02 前端 + 监工补充修复，改动在 worktree 未提交）。范围：AC-1..AC-9、CONSTRAINTS C1/C2、风险项。
> 环境占位：`<worktree>`=隔离 worktree（分支 `feat/delivery-platform-sync`，基线 `6b7213c`），`<venv-python>`=主工作区 `.venv` Python（含 Playwright），`<repo>`=主工作区，`<temp>`=仓库外临时目录。
> 结论：**通过**。新增测试 Python 269 + Vitest 11 全过；既有回归 837 passed / 9 failed（均为已知环境/基线问题，非本次引入）；真实浏览器 PC 1280 + 窄 375 共 62 项检查全过，无控制台异常、无意外网络错误。无 FAIL，无 BLOCKED。
> CP3 修复复验（cp3_verify，`fix_round=1`）：**通过**。F1–F5 全部实证；F6 waived 只登记不修；8 个本 feature 文件 + `test_log_content.py` + `test_shares_authz.py` 同进程 355 passed；Vitest 11 passed；真实浏览器 PC 1280/375 78 项检查全过（含 PC 1280 弹窗溢出度量）；无 FAIL/BLOCKED。详见「CP3 修复复验（cp3_verify，2026-12-26）」。

## 顶部覆盖摘要

| 项 | 已实证 | 未实证 | 证据指针 |
|---|---|---|---|
| AC-1 入口与权限 | 管理员+enabled 在 `/`、`/recordings/<id>`、`/label/x` 有详情/批量入口及弹窗；非管理员/disabled/`/account`、`/admin` 无入口；enabled 但配置缺失仍显示入口且发送显示 not_configured；匿名/非管理员 403；CSRF 缺 token 拒绝、带 token 成功；逐条 VIEW（含共享、管理员无额外查看权） | 真实 OIDC/外部登录差异（沿用既有登录）；除 `en` 外其他语言的实际 UI 文案（仅键一致性 + server zh 错误文案验证） | `test_delivery_sync_routes.py`（57）；`test_delivery_sync_service.py`（16）；`delivery-sync.test.js`（11）；浏览器检查 62（证据 01/04/07/08/09/10） |
| AC-2 发送 API 与平台调用 | 请求方法/路径/Bearer/头/UTF-8 JSON/字段；body 20 种非法→400、>50→400 max=50、=50 允许；结果顺序与形状；超时/连接失败/401/403/其他 4xx/3xx 不跟随/5xx/非 JSON/`success:false`/documents 缺失/类型异常→`platform_error` 无异常；单文档 failed；全 saved；不自动重试；日志不含 key/URL/body；非法 base URL（`http://[::1]bad`、host 含 NBSP）→`delivery_sync_not_configured`（F5） | 真实交付平台服务端（本仓库外）的在线联调与 30s 实际超时表现（用本机假 HTTP 服务按契约验证） | `test_delivery_platform_client.py`（100）；`test_delivery_sync_routes.py`；`test_delivery_sync_service.py`；浏览器真实请求断言 |
| AC-3 同步内容 | payload 全字段、`recording_uid` 正则/编辑不变/id 复用不同/created_at 缺失固定 epoch；`oss_key` 仅 imported 台账、无则为 null；`date_dir` key 优先否则所有者本地日期/UTC 兜底；标题兜底（空/空白/None 与清洗后为空 → 文件名段 `Recording <id>`，F1）；meeting_date；participants 空白→null；原文纯文本/基础格式/所有者模板；摘要链接绝对化（APP_BASE_URL 优先，否则请求根）；元数据行；文件名规则（非法字符、分隔符、超长先人物「等」再标题、空标题、≤180、稳定）；无内容/单文档/1 MiB（按字节含 CJK、边界）；6 类错误前缀与 4 类摘要占位不当正文、两份无效→no_content；不发翻译稿。F6（标题 ≥161 字符人物段被丢弃）已登记 waived 不修（AC-3 注明现状） | 真实交付平台对 filename/content_md 的二次处理（平台侧范围） | `test_delivery_sync_documents.py`（69，含补充修复项）；`test_delivery_sync_title_fallback.py`（6）；`test_delivery_sync_summary_errors.py`（2）；浏览器真实 payload 断言（ledger oss_key/date_dir/documents） |
| AC-4 幂等/重复发送/并发 | 同录音重复发送每次新平台调用（Speakr 无本地台账）；`recording_uid` 稳定；删除后 id 复用→新 uid；前端 busy 防重、逐条串行、单条失败不中断、重试只发失败项、运行中关闭停止未发项、迟到响应不写入新开弹窗；无新增表/列/迁移/后台线程 | 平台侧 `(source, recording_uid, kind)` 幂等 upsert 与旧文件保留（平台侧职责，按契约） | `test_delivery_sync_documents.py`；`delivery-sync.test.js`；浏览器批量/重试/关闭中断/重复发送流程 |
| AC-5 错误码/本地化/安全 | 14 个稳定码全部映射本地化文案与 `{{max}}`；非管理员 `admin_required`；API key 仅 Authorization 头、支持 `_FILE`、`SECRET_NAMES` 注册；服务端/客户端/路由/审计/日志均不泄露 key、base URL、标题、正文、参会人、平台原文；发送期 DEBUG 日志无 host/path/key、非发送期其他 httpx INFO 照常输出（F2）；审计 `recording.delivery_synced`（成功/失败、details 仅 count/code）且既有事件不变；意外异常 500 `unexpected_error_ref` 不含异常文本 | 非英文 locale 的浏览器端完整文案（键集合一致由既有测试保证） | `test_delivery_platform_client.py` caplog；`test_delivery_sync_logging.py`（3）；`test_log_content.py`（17）；`test_delivery_sync_service.py`；`test_delivery_sync_routes.py`；`test_localization.py`；`test_audit_log_coverage.py`；`test_secret_env.py`（注册项） |
| AC-6 用户可见 UI | 确认态/发送态/结果态、逐条状态、失败原因与失败文档类型、重试失败项、成功/失败计数、busy 禁用、Esc/遮罩/X/Cancel/关闭按钮、375 无横向溢出与按钮可点、PC 1280 弹窗/页面 `scrollWidth ≤ clientWidth`（见 cp3_verify 度量）、控制台/关键网络无异常；文案全 8 locale | 真实手机触摸设备；其他浏览器引擎（仅 Chromium 375 移动模拟）；人工视觉手感 | `delivery-sync.test.js`（11）；浏览器 62 项 + cp3_verify 78 项检查；截图 00–10 与 `05-evidence/cp3-verify/` 00–10 |
| AC-7 OSS 日期目录 | `date_dir_of_key` 正常两层/无日期/非法日期/多段取最近/根级/尾斜杠/空/非字符串；列表返回 `date_dir` 且既有字段/顺序/分页/状态/S3 访问不变；弹窗行可见日期、无日期不显示占位、本地化 title | 真实 OSS 桶（用假 S3 验证列表协议） | `test_oss_import_date_dir.py`（29）；浏览器 OSS 弹窗检查 + `00-oss-modal-pc.png` |
| AC-8 配置与文档 | 4 个 env 写入 `config/env.example`（key 默认空）、`# Default:` 说明；`env_config_contract` 10 passed；`DELIVERY_PLATFORM_API_KEY` 在 `SECRET_NAMES`、`_FILE` 读取与 conftest 清理一致 | — | `test_env_config_contract.py`；`test_secret_env.py`；`test_delivery_platform_client.py` 配置用例 |
| AC-9 不回归与范围 | OSS 导入 7 旧文件 + 新文件 147 passed；下载/导出相关 17 文件 361 passed；模板/本地化/配置/审计/密钥核心回归 329 passed + 9 已知失败；无新表/列/迁移/线程；未改 `src/api/admin.py` | 本机无法执行的 5 项 `test_secret_env` 子进程用例（Windows 环境限制） | 见「既有回归」与「已知环境/基线失败」 |
| 红线 C1 凭据/环境标识不泄露 | 测试仅用假值（`test-delivery-api-key-not-real`、`example.test`、`fake-*-key`）；caplog/路由/审计/日志不泄露断言（含 F2 发送期 DEBUG 无 host/path/key）；`env.example` 仅占位；扫描变更文件无本机路径/用户名/真实 key | 真实部署环境配置（不在仓库） | `test_delivery_platform_client.py` 日志组；`test_delivery_sync_logging.py`；`test_log_content.py`；`test_delivery_sync_service.py` 审计断言；`test_delivery_sync_routes.py` 响应断言；扫描命令 |
| 红线 C2 公开仓库文档脱敏 | 本报告与证据截图无本机绝对路径/用户名/地址栏/IP；feature 文档扫描仅命中通用的「本机假 HTTP 服务（回环地址）」说明 | — | 扫描命令；截图人工查看（00/05/09/10 等） |
| CP3 修复项 F1–F6（`fix_round=1`） | F1 空/清洗后空标题文件名兜底 `Recording <id>`；F2 发送期日志按压且非发送期其他 httpx INFO 照常；F3 `ds_world` 同进程不污染 `ENABLE_INTERNAL_SHARING`；F4 09/10 说明更正 + PC 1280 溢出度量（4 场景 scrollW≤clientW）；F5 非法 base URL → `delivery_sync_not_configured`；F6 waived 只登记不修 | — | 见「CP3 修复复验（cp3_verify，2026-12-26）」 |
| 风险：权限 | 匿名/普通用户/CSRF/逐条 VIEW/共享/管理员无额外权 | — | 路由与服务测试、浏览器普通用户检查 |
| 风险：并发 | 串行发送、busy 防重、关闭停止、迟到响应隔离、重复发送 | 多管理员同时请求的并发（无本地写入/锁，平台幂等负责；服务端无共享状态） | Vitest 11；服务无状态代码核查 |
| 风险：对外接口 | 客户端契约测试 + 本机假服务真实请求/响应；3xx 不跟随；无自动重试 | 平台侧最终实现是否与契约一致（平台侧另一会话负责） | 客户端测试；浏览器真实请求 |
| 风险：共享模块 | `app.py`/`recordings.index()`/`audit.py`/`secret_env.py`/`env.example`/模板/8 locale/`oss_import.py` 回归通过 | — | 既有回归 + 入口测试 + 浏览器 |
| 风险：用户可见 UI/文案 | Vitest + 浏览器 PC/375 + 8 locale 键一致性 + server 错误本地化 | 人工 E2E 见下 | 证据 00–10；`test_localization.py` |

**数据形态覆盖**：
- 他用户/他租户数据：**已实证** — 他人录音不可访问按 `recording_not_found` 且不调用平台（`test_view_access_owner_shared_and_admin_no_extra_right`、`test_admin_has_no_extra_view_right_over_another_users_recording`、`test_non_admin_owner_can_sync_own_recording_but_not_others`）；台账只取本录音 imported 行（`test_oss_key_only_matches_the_recording_own_ledger`）；OSS 列表排除其他桶/已导入/非音频（`test_files_route_adds_date_dir_without_changing_existing_fields` + 既有 oss_import 测试）。
- 被规则跳过的对象：**已实证** — 错误/占位文字、翻译稿、空内容、缺失文档、失败文档、已导入台账、非音频扩展名（见 AC-3/AC-7 用例）。
- 共享/复用记录：**已实证** — 内部分享可 VIEW 并同步；删除后 id 被新录音复用但 `recording_uid` 不同（`test_recording_uid_differs_when_deleted_id_is_reused`）。
- 重跑/幂等：**已实证** — 同一录音重复发送不拦截；重试只重发失败项；关闭中断不补发；客户端不自动重试；Speakr 不落本地同步状态/台账（代码核查 + 无迁移）。命中迁移/破坏性删除：**不适用**（不新增表/列/迁移，不删除本地或平台数据）。
- 软删行：**不适用**（本 feature 无软删/删除逻辑）。
- 缺表/缺列：**已实证** — 全新临时 SQLite（浏览器实例）与测试会话库均正常建表运行；不涉及迁移。
- 未实证：真实交付平台服务端幂等 upsert/旧文件保留（平台侧范围，按契约）；真实 OSS/S3 与真实手机设备。

**未覆盖项（单列）**：
1. 与真实交付平台服务端的端到端联调（平台侧另一仓库；本仓库用本机假 HTTP 服务按契约验证请求与响应映射）。
2. 真实 OSS 桶与真实 S3 后端（用假 S3 验证列表协议与原字段兼容）。
3. 平台侧按 `(recording_uid, kind)` 的幂等写入/改名旧文件保留行为（已裁定保留旧文件，Speakr 侧不依赖）。
4. 真实手机触摸设备与其他浏览器引擎（仅 Chromium 375 移动模拟）。
5. 除 `en` 外其他语言的实际浏览器界面文案（8 语言键集合一致与 server 中文错误文案已验证）。
6. 用户亲自走完整主演示路径（CP3 前人工验收，见「人工 E2E 清单」）。

## 本轮任务与范围

- `dispatch`: `active_role: tester`, `phase: testing`, `ticket: none`, `task: none`；T01/T02 与监工补充修复已收口 → 整体回归。
- 测试口径：**非**纯前端 UI 类（新增出站 HTTP 客户端、管理员 API、载荷构造 + 前端交互请求载荷/竞态）；前端以 Vitest 行为用例覆盖请求/状态/竞态，真实浏览器核对布局与交互，不写逐属性/类名 jsdom 断言。
- 新增测试/夹具：`tests/test_oss_import_date_dir.py`、`tests/test_delivery_platform_client.py`、`tests/test_delivery_sync_documents.py`、`tests/test_delivery_sync_service.py`、`tests/test_delivery_sync_routes.py`、`tests/delivery_sync_support.py`、`static/js/modules/composables/delivery-sync.test.js`；`conftest.py` 的 `SECRET_FILE_BASE_NAMES` 增加 `"DELIVERY_PLATFORM_API_KEY"`。
- 未改任何生产实现文件；未 commit/push；未使用 `git stash/checkout/reset/clean`。
- 为 `test_page_assets`/浏览器从 `<repo>` 复制了 gitignored 的 `static/vendor/` 与 `static/css/tailwind.css` 到 `<worktree>`（不入库）。

## 用例矩阵

| AC/红线/风险 | 用例（文件::用例） | 结果 |
|---|---|---|
| AC-1 入口 | `test_delivery_sync_routes.py::test_buttons_shown_for_admin_on_index_routes`（`/`、`/recordings/1`、`/label/anything`） | PASS |
| AC-1 入口 | 同文件 `test_buttons_hidden_for_non_admin`、`test_buttons_hidden_when_feature_disabled`、`test_buttons_still_shown_when_enabled_but_not_configured`、`test_shared_pages_never_render_the_buttons`、`test_anonymous_home_has_no_buttons`、`test_existing_oss_import_buttons_are_not_broken` | PASS |
| AC-1 权限 | 同文件 `test_anonymous_is_rejected`、`test_non_admin_gets_403_admin_required`、`test_csrf_enabled_post_without_token_rejected_and_with_token_succeeds` | PASS |
| AC-1/VIEW | `test_delivery_sync_service.py::test_view_access_owner_shared_and_admin_no_extra_right`、`test_admin_has_no_extra_view_right_over_another_users_recording`、`test_non_admin_owner_can_sync_own_recording_but_not_others`、`test_nonexistent_recording_does_not_call_the_platform` | PASS |
| AC-2 校验 | `test_delivery_sync_routes.py::test_invalid_body_is_400_invalid_ids`（20 种）、`test_more_than_50_ids_is_400_too_many_with_max`、`test_exactly_50_ids_is_allowed` | PASS |
| AC-2 网关 | `test_delivery_sync_routes.py::test_disabled_returns_503_and_leaks_nothing`、`test_not_configured_returns_503_and_leaks_nothing`（4 种） | PASS |
| AC-2 平台调用 | `test_delivery_platform_client.py::test_request_shape_bearer_utf8_and_parsed_saved_documents`、`test_single_document_payload`、`test_one_document_failed_keeps_normalized_documents`、`test_no_automatic_retry_on_failure` | PASS |
| AC-2 状态/传输 | 同文件 `test_status_mapping`（9 种）、`test_redirects_are_not_followed`（5 种 3xx）、`test_non_json_2xx_is_platform_error`、`test_timeout_maps_to_timeout_code`、`test_connection_failure_maps_to_connection_failed` | PASS |
| AC-2/补充 契约与类型 | 同文件 `test_invalid_response_contract_is_platform_error`（19 种）、`test_anomalous_document_types_are_platform_error_not_exception`（11 种）、`test_anomalous_payload_kinds_are_platform_error_not_exception`（4 种）、`test_reordered_response_documents_are_accepted` | PASS |
| AC-2 服务编排 | `test_delivery_sync_service.py::test_results_and_platform_calls_keep_request_order`、`test_one_failure_does_not_stop_the_rest`、`test_document_failed_result_keeps_documents`、`test_no_content_recording_fails_without_platform_call` | PASS |
| AC-3 字段/身份 | `test_delivery_sync_documents.py::test_payload_full_fields_and_documents`、`test_recording_uid_is_stable_across_edits`、`test_recording_uid_differs_when_deleted_id_is_reused`、`test_created_at_missing_uses_fixed_epoch_not_updated_at` | PASS |
| AC-3 台账/日期 | 同文件 `test_oss_key_comes_from_imported_ledger_row_only`、`test_oss_key_only_matches_the_recording_own_ledger`、`test_date_dir_prefers_key_date_then_owner_local`、`test_owner_timezone_local_date_versus_key_date_dir`、`test_date_dir_falls_back_to_utc_today` | PASS |
| AC-3 元数据 | 同文件 `test_blank_participants_are_null_and_omitted`（3 种）、`test_participants_kept_in_payload_and_normalized_in_filename`、`test_empty_title_fallback`（3 种）、`test_meeting_date_formatting`、`test_both_documents_share_metadata_block` | PASS |
| AC-3 正文 | 同文件 `test_transcript_plain_text_is_kept_as_is`、`test_transcript_segments_use_basic_format_without_template`、`test_transcript_segments_use_owner_default_template`、`test_transcript_segments_without_owner_use_basic_format`、`test_summary_root_relative_links_are_absolutized`、`test_summary_links_use_request_root_when_app_base_url_unset` | PASS |
| AC-3 文件名 | 同文件 `test_filename_cleans_illegal_chars_and_whitespace`、`test_filename_illegal_only_title_falls_back_to_recording_id`、`test_filename_people_truncated_first_with_etc`、`test_filename_very_long_title_drops_people_and_truncates_title`、`test_filename_long_title_compresses_people_before_title`、`test_filename_empty_people_has_no_extra_underscore` | PASS |
| AC-3 空/单/大小 | 同文件 `test_no_content_returns_code`（4 种）、`test_single_document_when_only_one_exists`、`test_document_over_one_mib_counts_utf8_bytes`、`test_size_limit_boundary_with_small_limit` | PASS |
| AC-3 补充 错误/占位 | 同文件 `test_transcription_error_text_is_not_sent`（6 前缀×空空白 2 种）、`test_summary_placeholder_is_not_sent`（6 占位×2 种）、`test_normal_transcript_and_failed_summary_sends_only_transcript`、`test_summary_mentioning_a_placeholder_in_the_middle_is_still_sent`、`test_both_error_or_placeholder_returns_no_content`（6 组合） | PASS |
| AC-4 幂等/并发 | `test_delivery_sync_service.py::test_results_and_platform_calls_keep_request_order`；`delivery-sync.test.js` 全部 11 项（串行/失败不中断/重试只失败/关闭停止/迟到响应/busy/错误文案/失败文档类型/状态标签） | PASS |
| AC-5 错误码/本地化 | `test_delivery_sync_routes.py::test_results_shape_ordering_localized_errors_and_no_leaks`、`test_item_errors_are_localized_in_the_users_language`、`test_every_item_code_is_mapped_to_a_localized_message`（10 码）、`test_unexpected_exception_is_500_ref_without_exception_text` | PASS |
| AC-5 安全/审计 | `test_delivery_platform_client.py::test_logs_never_contain_key_url_or_bodies`、`test_auth_failure_log_does_not_leak_key`、`test_timeout_log_does_not_leak_url_or_key`、`test_connection_failure_log_does_not_leak_url_or_key`；`test_delivery_sync_service.py::test_each_attempt_writes_audit_with_only_count_and_code`、`test_unexpected_exception_is_contained_and_logged_safely`、`test_exception_from_client_is_also_contained`；`test_delivery_sync_routes.py` 响应不泄露断言 | PASS |
| AC-6 UI | `delivery-sync.test.js`（11）；浏览器 62 项检查与截图 00–10 | PASS |
| AC-7 日期目录 | `test_oss_import_date_dir.py`（29：`date_dir_of_key` 25 参数 + 路由 4 项）；浏览器 OSS 弹窗 3 行 | PASS |
| AC-8 配置 | `test_delivery_platform_client.py` 配置组（默认值/开关解析/超时 clamp/非法 URL/`_FILE`/每次现读）；`test_env_config_contract.py`（10）；`test_secret_env.py` 注册与测试清理项 | PASS |
| AC-9 回归 | 见下「既有回归」 | 837 passed / 9 已知失败 |
| 红线 C1 | 上述日志/响应/审计泄露断言；`env.example` 与变更文件扫描 | PASS |
| 红线 C2 | 文档扫描（无本机路径/用户名/真实环境标识）；截图查看 | PASS |

**FAIL 复现步骤**：无（本轮 0 个新 FAIL）。

## 执行命令与关键输出摘要

环境：Windows 11 + Git Bash；`<venv-python>`（Python 3.12.8，含 Playwright、httpx、boto3）；Node v24.21.0。所有 pytest 在 `<worktree>` 下运行，`PYTHONUTF8=1 PYTHONIOENCODING=utf-8`。

1. **pytest POSIX shim**（仓库外 `<temp>/shim.py`，注入 `fcntl.flock`/`os.geteuid`/`os.O_NOFOLLOW` 后 `pytest.main`；用完删除）：
   ```
   <venv-python> <temp>/shim.py -q -W ignore \
     tests/test_oss_import_date_dir.py tests/test_delivery_platform_client.py \
     tests/test_delivery_sync_documents.py tests/test_delivery_sync_service.py \
     tests/test_delivery_sync_routes.py
   → 269 passed in 43.11s
   ```
   分文件：`date_dir` 29、`client` 98、`documents` 69、`service` 16、`routes` 57。

2. **既有回归**：
   ```
   # 核心 + 模板（env_config/localization/secret_env/audit_log_coverage/
   # admin_template_nesting/ui_theme_slots/page_assets）
   → 329 passed, 9 failed in 23.50s   （9 项全部为已知环境/基线，见下）
   # OSS 导入（7 旧文件 + 新 date_dir 文件）
   → 147 passed in 65.88s
   # 下载/导出相关（api_v1_download_name/cov_recordings_download_authz/
   # download_extension/export_*/file_exporter_paths/inquire_download/
   # markdown_*/merge_export_features/response_download*/s3_download_failure_paths/
   # word_download*，共 17 文件）
   → 361 passed in 29.50s
   # 复核分组
   localization + admin_template_nesting + ui_theme_slots + page_assets
   → 246 passed, 4 failed (known)
   env_config_contract + secret 注册两项 + audit_log_coverage → 22 passed
   secret_env 全文件 → 63 passed, 5 failed (known)
   ```

3. **Vitest**（仓库未装 `node_modules`；使用本机既有 vitest，不向仓库安装依赖；临时 config 放仓库外）：
   ```
   <node> <existing-vitest>/vitest.mjs run --config <temp>/vitest.config.mjs \
     static/js/modules/composables/delivery-sync.test.js
   → Test Files 1 passed (1); Tests 11 passed (11)
   ```

4. **真实浏览器**（仓库外 harness `<temp>/browser_harness.py`；werkzeug threaded + 临时 SQLite + 本机假交付平台 + 假 S3（ListObjectsV2）+ 种子数据；Chromium 用 `%LOCALAPPDATA%/ms-playwright` 下实际已安装版本按 `executable_path` 启动；未安装依赖）：
   ```
   <venv-python> <temp>/browser_harness.py
   → 62 项检查全部 OK
   → PLATFORM_REQUESTS: 9
   → CONSOLE_ERRORS: []
   → BAD_RESPONSES: []
   → BROWSER_ALL_PASSED
   ```
   覆盖：管理员登录；OSS 弹窗 3 行（`morning.wav`→`2026-12-24`、`evening.wav`→`2026-12-25`、`no-date.wav` 无日期无占位、title=`Date folder: …`）；详情深链 `/recordings/<id>` 刷新后入口仍在；点击发送→确认→成功结果（校验平台真实请求：POST `/api/v1/recordings/files/sync`、Bearer、Content-Type、`source=speakr`、`recording_id`、标题、transcript+summary、ledger `oss_key`、key `date_dir`）；Esc/遮罩/关闭按钮/取消关闭；批量选 3 条→确认→1 成功 2 失败（`Failed documents: Summary` 与 `delivery_sync_platform_error` 本地化文案、`Sent: 1 Failed: 2`）→重试仅重发 2 条失败项（未重发成功项）→`Sent: 3`；运行中关闭只发出 1 条；配置缺失时入口仍在且发送显示 `delivery_sync_not_configured` 本地化文案；禁用后入口消失；非管理员无入口；`/account`、`/admin` 无入口；375 宽度批量栏/确认/结果弹窗无横向溢出、按钮可点（`elementFromPoint` 命中）、无页面横向溢出。

5. **清理**：浏览器/测试子进程均已退出（`netstat` 确认 8899 无残留）；仓库内无临时文件。仓库外临时目录 `<temp>`（含 `shim.py`、`vitest.config.mjs`、`browser_harness.py`、`browser-run/`）的整目录删除被本机工具安全校验拦截、未执行，需由用户手动删除；其不在仓库内，不影响 `git status`。

## 浏览器核对证据

截图目录：`docs/devflow/delivery-platform-sync/05-evidence/`（均为页面视口截图，无地址栏/本机路径；人工查看未发现敏感信息）。

| 文件 | 视口 | 内容 |
|---|---|---|
| `00-oss-modal-pc.png` | 1280×800 | OSS 导入弹窗：3 行文件，`2026-12-25`/`2026-12-24` 日期目录显示，无日期行无占位 |
| `01-detail-button-pc.png` | 1280×800 | 详情页刷新深链后 `.tabs-bar__actions` 中的发送入口 |
| `02-detail-confirm-pc.png` | 1280×800 | 详情确认态：1 条录音标题与数量、说明 |
| `03-detail-success-pc.png` | 1280×800 | 详情发送成功：`Sent: 1` 与成功状态 |
| `04-batch-bar-pc.png` | 1280×800 | 多选 3 条后的批量工具栏含发送入口（`data-delivery-sync-bulk`） |
| `05-batch-failed-pc.png` | 1280×800 | 批量结果：项目周会 Sent；客户回访 Failed + `Failed documents: Summary`；仅原文录音 Failed + 平台错误；`Sent: 1 Failed: 2` + 重试按钮 |
| `06-batch-retried-pc.png` | 1280×800 | 重试失败项后全部成功 `Sent: 3` |
| `07-not-configured-pc.png` | 1280×800 | enabled 但 base URL 缺失：入口仍在，发送后显示未配置本地化错误 |
| `08-list-375.png` | 375×720 | 手机宽度列表 |
| `09-confirm-375.png` | 375×720 | 375 结果弹窗（F4 更正：文件名为 `confirm`，实际内容为结果态）：2 条成功（均 `Sent`）、`Sent: 2` / `Failed: 0`、`Close` 按钮可点 |
| `10-results-375.png` | 375×720 | 375 确认弹窗（F4 更正：文件名为 `results`，实际内容为确认态）：`2 recording(s) to send`（项目周会、客户回访）、`Cancel` / `Send` 按钮可点 |

**375 关键 DOM 度量**（harness 输出）：批量栏 `x=8, width=359`（≤376）；确认态 `docScroll=375/docClient=375`、`panelLeft=0/panelRight=375/panelWidth=375`、`bodyScrollW=373/bodyClientW=373`；结果态同宽无溢出；`[data-delivery-sync-confirm]` 与 `[data-delivery-sync-close-footer]` 经 `elementFromPoint` 命中为自身；列表页无横向溢出。**F4 更正**：原两行截图说明互换已按上表修正（`09-confirm-375.png` 实为结果态、`10-results-375.png` 实为确认态；文件名保留不改）。PC 1280 的 `scrollWidth/clientWidth` 横向溢出度量未在本轮记录，留待 `cp3_verify` 浏览器复验补测（F4）。

## 人工 E2E 清单（CP3 前/用户验收）

1. 管理员登录后打开一条含原文+摘要的录音（刷新 `/recordings/<id>` 仍在）→ 点发送 → 确认 → 成功；平台侧确认文档落盘且文件名含标题/日期/人物。
2. 再发一次同一录音（或改标题后再发），确认平台按 `recording_uid` 覆盖更新不产生重复文档。
3. 多选 2 条以上 → 批量发送；人为让一条失败（如断网/错误 key）→ 失败行显示原因 → 重试失败项仅重发失败项。
4. 发送过程中关闭弹窗 → 未发项不再发出；Esc/遮罩/X/取消可关闭。
5. 打开「从 OSS 导入」弹窗 → 含日期目录的 key 显示 `YYYY-MM-DD`，无日期的不显示占位。
6. 普通用户登录与关闭 `DELIVERY_PLATFORM_ENABLED` 后均无入口；enabled 但 base URL/key 缺失时入口仍在、点发送提示未配置。
7. 与平台侧约定：单独为 Speakr 签发 key 时仅改部署 env；平台侧改名旧文件保留为已接受现状。

## 已知环境/基线失败（不计入本次回归）

| 用例 | 原因 | 归属 |
|---|---|---|
| `test_localization.py::test_no_local_file_size_formatter` | `src/api/api_v1.py:100` 既有基线问题（本次未触碰） | 既有 |
| `test_ui_theme_slots.py::test_every_slot_is_placed_once_and_only_registered_slots_are_used` | Windows `relpath` 返回 `templates\share.html`，`SECOND_PLACES` 用 `/` 未过滤 | 既有环境 |
| `test_page_assets.py::test_format_detection_is_declared_once_in_the_include_of_every_page` | Windows 路径分隔符（`includes\theme_account.html` vs `/`） | 既有环境 |
| `test_page_assets.py::test_one_apply_theme_definition_is_shared_by_every_page` | 同上 | 既有环境 |
| `test_secret_env.py::test_the_secrets_read_at_import_time_come_from_their_files` | 子进程 Python 无 `fcntl`（Windows 环境，主测试进程的 shim 不进入子进程） | 既有环境 |
| `test_secret_env.py::test_the_entrypoint_creates_the_admin_with_a_password_file_too[3 params]` | `bash -c` 入口子进程在本机 MSYS 环境返回 1（空 stderr），非业务逻辑 | 既有环境 |
| `test_secret_env.py::test_a_real_start_with_a_missing_key_file_exits_without_a_traceback` | 子进程 `import src.app` 无 `fcntl` | 既有环境 |

说明：`test_secret_env.py::test_the_test_suite_clears_every_secret_file_variable` 在本次给 `conftest.py` 的 `SECRET_FILE_BASE_NAMES` 加入 `DELIVERY_PLATFORM_API_KEY` 后**通过**（T01 notes 中它曾因该缺口失败）。`test_page_assets.py::test_compiled_stylesheet_has_the_template_classes` 在复制 gitignored 的 `tailwind.css` 后通过（未再 skip）。

## notes 区（给队长/用户的发现与疑问）

- **无阻塞发现，无新 FAIL**。两票实现与补充修复的行为与 01-spec/02-plan 一致。
- `data.documents` 响应顺序：客户端按 kind 集合校验、接受平台以不同顺序返回文档（`test_reordered_response_documents_are_accepted`），返回归一化列表与平台返回一致；契约未要求顺序，未见问题。
- 标题仅含非法文件名字符时（如 `///***`）：payload `title` 保留原值（仅空/空白才回退 `Recording <id>`），文件名回退 `recording_<id>`；符合 AC-3 字面，记录供知悉，不判缺陷。
- 平台 2xx 但响应体非 JSON 或类型异常均映射 `delivery_sync_platform_error` 且不抛异常，补充修复已由测试实证。
- 测试环境备注：仓库未安装 Node 依赖，Vitest 借用本机既有安装（仓库外，未安装依赖）；Playwright venv 期望的 Chromium 修订号与 `%LOCALAPPDATA%/ms-playwright` 已装版本不同，按实际可执行文件路径启动（未安装浏览器）；两者均不影响仓库内容与 CI（CI 用 `npm ci` + 其自身 Playwright 版本时应可直接运行新增用例，新增 JS 测试仅使用标准 `vitest` API）。
- `static/vendor/`、`static/css/tailwind.css` 已从 `<repo>` 复制到 `<worktree>`（gitignored，未出现在 `git status`）；如不需要可删除。
- 仓库外临时目录 `<temp>`（测试 shim、Vitest 临时配置、浏览器 harness、临时 SQLite/上传目录）因安全校验未能自动删除，建议用户手动删除整个临时目录；已确认无残留进程/端口占用。
- 建议平台侧联调时按 01-spec 与 `research/platform-api-draft.md` 复核：鉴权 key 范围（建议单独签发）、真实 30s 超时与 1 MiB 行为、旧文件保留策略。

## 补充复跑（2026-12-26）：摘要 ERROR_JSON 排除

- 任务：② 在 `src/services/delivery_sync_documents.py` 的 `_summary_body` 增加 `is_transcription_error(raw)`（排除摘要中的 `ERROR_JSON:` 等错误文字）后的聚焦复跑；不做全量整体回归，不修改实现文件，未 commit/push。
- 新增测试文件（未修改既有 500 行的 `test_delivery_sync_documents.py`）：`tests/test_delivery_sync_summary_errors.py`（52 行），复用 `tests/delivery_sync_support.py` 的 `ds_world`、`fake_platform`、`set_platform_env`、`stub_recording`。
- 用例矩阵（AC-3 补充）：
  1. `test_summary_error_json_excluded_while_transcript_is_sent`：摘要为 `format_error_for_storage(...)` 结果（断言以 `ERROR_JSON:` 开头）及 `ERROR_JSON:{"error": "boom"}`、原文正常 → `build_payload` 只生成 `transcript` 一份，`content_md` 含原文且不含 `ERROR_JSON`，文件名以 `_原文.md` 结尾。**PASS**
  2. `test_both_error_json_returns_no_content_without_platform_call`：原文与摘要均为 `ERROR_JSON:`（摘要带首尾空白）→ `build_payload` 返回 `(None, 'delivery_sync_no_content')`；并经 `sync_recordings` 端到端断言结果 `{'recording_id': <id>, 'ok': False, 'code': 'delivery_sync_no_content'}` 且假平台 `received() == []`（未调用平台）。**PASS**
- 执行命令（`<worktree>` 下；POSIX shim 注入 `fcntl.flock`/`os.geteuid`/`os.O_NOFOLLOW`，经标准输入传入、未落盘）：
  ```
  <venv-python> - -q -W ignore tests/test_delivery_sync_summary_errors.py \
    tests/test_delivery_sync_documents.py tests/test_delivery_sync_service.py
  → 87 passed in 12.35s    （新文件 2 + documents 69 + service 16）
  ```
  新文件单独 `-vv`：`2 passed in 6.18s`（上述两条用例）。
- 结果：**0 FAIL**；既有 `test_delivery_sync_documents.py`（69）与 `test_delivery_sync_service.py`（16）未回归。
- AC-3 覆盖更新：摘要 `ERROR_JSON:`（`format_error_for_storage` 结果与手写 `ERROR_JSON:{...}` 两种）不再作为摘要文档发送、原文仍发送；两份均为 `ERROR_JSON:` 时返回 `delivery_sync_no_content` 且不调用平台——由上述两条用例补充实证。其余 AC/红线/风险项覆盖与上一轮整体回归一致，本轮未重跑。
- 数据形态覆盖（本轮补充）：两份都无效（摘要 `ERROR_JSON:` 含首尾空白）→ 已实证（no_content 且不调平台）；其余数据形态沿用上一轮结论，无迁移/破坏性删除/重跑场景新增。

## CP3 修复段测试准备（cp3_test_double_fix，2026-12-26）

- 任务：`dispatch.task=cp3_test_double_fix`、`fix_round=1`、`phase=review`（修复清单 `06-review-fixes.md` F1–F5；F6 只登记不修，无 waived 改动）。本轮只改测试/夹具/本报告，**未改生产实现**，未 commit/push；未使用 `git stash/checkout/reset/clean`。
- 测试口径：F1/F2/F5 为后端/客户端行为测试（AC-3/AC-2/AC-5/C1，非前端 UI 类）；F3 为测试夹具（test_double）；F4 为报告/证据说明更正。前端 UI 类浏览器复验与 PC 1280 溢出度量留待 `cp3_verify`，本步不新增前端测试。
- 改动文件与行数（`<worktree>`，`wc -l`）：
  - `tests/test_delivery_sync_documents.py`（500 → 500 行）：F1 仅**就地**更新既有期望（不新增行/用例，保持 500 行上限）：`test_empty_title_fallback`（3 参数）文件名会议名段改 `Recording <id>`；`test_filename_illegal_only_title_falls_back_to_recording_id` 改名为 `test_filename_illegal_only_title_falls_back_to_recording_title`，期望文件名 `Recording <id>_...`，并断言标题行仍取 payload `title`。
  - `tests/test_delivery_sync_title_fallback.py`（新建，54 行）：F1 补充覆盖（两文档文件名 + 标题行）：空/空白/None 标题 3 例（文件名与 payload title 均 `Recording <id>`）；全非法字符/全标点空白 3 例（`///***`、`\/:*?"<>|`、` ... `）文件名段 `Recording <id>`。
  - `tests/test_delivery_sync_logging.py`（新建，94 行）：F2 日志用例 3 条（成功发送、失败发送的 DEBUG 捕获；其他 httpx INFO 日志在导入并发送后仍输出）。
  - `tests/delivery_sync_support.py`（294 → 307 行）：F3 `ds_world` 记录 `src.app.__dict__` 是否原就含 `ENABLE_INTERNAL_SHARING`；teardown 原无则 `pop`、原有则恢复原值；`SyncWorld()` 构造抛错时同样还原（外层 `finally` 包住 `app_context` 与构造）。
  - `tests/test_delivery_platform_client.py`（415 → 431 行）：F5 新增 `test_malformed_host_base_url_is_not_configured` 两参数（`http://[::1]bad`、host 含 NBSP `http://exa\u00a0mple.test`），断言 `_normalized_base_url(base) == ''` 且 `load_config().config_error == 'delivery_sync_not_configured'`；既有「key/URL/正文不进日志」4 条用例保留未改。
  - `docs/devflow/delivery-platform-sync/05-tests.md`：F4 证据表 09/10 说明互换更正 + PC 1280 溢出度量待 `cp3_verify` 注明；本节。

### 用例矩阵（本轮）

| 修复项 | 用例（文件::用例） | 期望（②修复前） | 实测（②修复前） | 修复后预期 |
|---|---|---|---|---|
| F1 空标题 | `test_delivery_sync_documents.py::test_empty_title_fallback`（`''`/`'   '`/`None` 3 参数） | FAIL（当前返回 `recording_<id>_...`） | **FAIL ×3**（`recording_1_..._原文.md` vs `Recording 1_..._原文.md`） | PASS |
| F1 全非法字符标题 | 同文件 `test_filename_illegal_only_title_falls_back_to_recording_title` | FAIL | **FAIL ×1**（同上差异） | PASS |
| F1 补充（两文档） | `test_delivery_sync_title_fallback.py::test_empty_title_falls_back_to_recording_title_in_both_filenames`（3 参数） | FAIL | **FAIL ×3** | PASS |
| F1 补充（两文档） | 同文件 `test_illegal_only_title_falls_back_to_recording_title_in_both_filenames`（3 参数） | FAIL | **FAIL ×3** | PASS |
| F2 发送期间不泄露 | `test_delivery_sync_logging.py::test_send_documents_debug_logs_never_expose_platform_or_key`（success/failure） | FAIL（本次请求 URL 含 host/path；httpx INFO 与 httpcore 子 logger DEBUG 可见） | **FAIL ×2**（捕获到 `http://<loopback>:<port>/api/v1/recordings/files/sync`） | PASS |
| F2 发送外不压制 | 同文件 `test_other_httpx_info_logs_still_emitted_after_import_and_send` | FAIL（模块 import 时全局 `setLevel(WARNING)` 使无关 httpx INFO 被吞） | **FAIL ×1**（`captured httpx records: []`） | PASS |
| F5 非法 base URL | `test_delivery_platform_client.py::test_malformed_host_base_url_is_not_configured`（`ipv6-devnet-with-garbage`、`host-with-nbsp`） | FAIL（当前原样接受，`config_error is None`） | **FAIL ×2**（`_normalized_base_url` 返回原串） | PASS |
| F3 夹具还原 | `tests/delivery_sync_support.py::ds_world`（正常结束 + `SyncWorld()` 抛错路径；与 `test_shares_authz.py` 同进程） | PASS（测试替身修复本身，不依赖②） | **PASS**（见下验证输出） | 保持 PASS |
| F4 文档/证据 | 本报告证据表 09/10 行与 375 度量段、PC 1280 档注 | 文档更正 | **已完成**（人工核对 PNG：09 为结果态 `Sent: 2`/`Close`；10 为确认态 `Cancel`/`Send`） | — |

**FAIL 复现步骤（②修复前预期红，不是实现缺陷遗漏）**：
1. F1：`build_payload(recording(title=''))` → 文件名 `recording_<id>_2026-12-24_..._原文.md`，payload `title`/标题行已是 `Recording <id>`；期望文件名会议名段同为 `Recording <id>`。全非法字符标题同理（`///***`、`\/:*?"<>|`、` ... `）。
2. F2：DEBUG 捕获（root + `httpx`/`httpcore`/`httpcore.connection`/`httpcore.http11`/`httpcore.http2`/`httpcore.proxy`/`httpcore.socks` 均置 DEBUG）下调用 `send_documents`：失败/成功均捕获 `httpx INFO` 的 `POST http://<loopback>:<port>/api/v1/recordings/files/sync`（`httpcore.connection` DEBUG 也带 host/port），违反 AC-5/C1；原因是当前实现靠 import 时全局 `setLevel(WARNING)` 遮蔽，而测试显式放开 httpx/httpcore 级别以证明发送期缺少过滤器。另一条：仅 `caplog.set_level(DEBUG)`（不改 httpx 级别），import 本模块并完成一次发送后，用 `httpx.MockTransport` 发一个无关 `GET http://other-service.example.test/health`，捕获列表为空（全局 WARNING 永久压制）；期望至少一条 `httpx` INFO 记录。
3. F5：`_normalized_base_url('http://[::1]bad')` / `'http://exa\u00a0mple.test'` 当前分别返回 `'http://[::1]bad'` / `'http://exa\xa0mple.test'`，`load_config().config_error is None`；期望均返回 `''` 且 `delivery_sync_not_configured`。

### 执行命令与关键输出摘要

环境：Windows 11 + Git Bash；`<worktree>`=隔离 worktree（分支 `feat/delivery-platform-sync`）；`<venv-python>`=主工作区 `.venv` Python 3.12.8。Windows 下每次 pytest 经 stdin 注入 POSIX shim（`fcntl.flock`/`os.geteuid`/`os.O_NOFOLLOW`，未落盘、无临时文件），`PYTHONUTF8=1 PYTHONIOENCODING=utf-8`。

1. **全部本 feature 测试（②修复前状态快照；含新增）**：
   ```
   <venv-python> - -q -W ignore --tb=no -rf \
     tests/test_delivery_sync_logging.py tests/test_delivery_sync_title_fallback.py \
     tests/test_delivery_sync_documents.py tests/test_delivery_platform_client.py \
     tests/test_delivery_sync_service.py tests/test_delivery_sync_routes.py \
     tests/test_delivery_sync_summary_errors.py
   → 15 failed, 238 passed in 39.75s
   ```
   分文件：`logging` 3 failed；`title_fallback` 6 failed；`documents` 4 failed / 65 passed（69）；`client` 2 failed / 98 passed（100）；`service` 16 passed；`routes` 57 passed；`summary_errors` 2 passed。**15 条失败全部为②修复前预期红**（F1 10 + F2 3 + F5 2），无其他回归失败。
2. **F1 聚焦**（标题兜底新文件 + documents）：
   ```
   <venv-python> - -q -W ignore tests/test_delivery_sync_title_fallback.py tests/test_delivery_sync_documents.py
   → 10 failed, 65 passed in 7.49s
   ```
3. **F5 聚焦**：
   ```
   <venv-python> - -q -W ignore tests/test_delivery_platform_client.py -k "malformed_host or invalid_base_url"
   → 2 failed, 11 passed, 87 deselected in 6.28s
   ```
   新 2 例失败；既有 `test_invalid_base_url_is_not_configured` 11 参数仍通过。
4. **F2 聚焦**（预期红）：
   ```
   <venv-python> - -q -W ignore tests/test_delivery_sync_logging.py
   → 3 failed in 7.23s
   ```
5. **F3 夹具还原验证**（stdin 注入一次性 pytest 插件，不落盘）：
   - 正常路径：运行 `tests/test_delivery_sync_summary_errors.py`（2 条均用 `ds_world`）→ `2 passed in 5.76s`；`ENABLE_INTERNAL_SHARING_IN_DICT_AFTER= False`（原动态属性未被普通属性遮蔽）。
   - `SyncWorld()` 抛错路径：插件在收集后把 `SyncWorld` 替换为构造即抛 `RuntimeError` 的类，运行 1 条 `ds_world` 用例 → 该用例 setup 按注入预期 `1 error`；`CONSTRUCTOR_RAISED_IN_DICT_AFTER= False`（构造失败仍还原）。
   - 与 `test_shares_authz.py` 同进程：`-k "test_both_error_json or test_users_search_403_when_internal_sharing_disabled or test_internal_share_403_when_feature_disabled"`（2 文件同进程）→ `3 passed, 55 deselected in 6.41s`；`IN_DICT_AFTER= False`。

**数据形态覆盖（本轮）**：空串/纯空白/`None` 标题、全非法文件名字符/全点空白标题（边界输入，F1）→ **已实证**（红用例已复现当前 `recording_<id>` 行为）；本轮不涉及迁移、破坏性删除、重跑/回滚场景（沿用上一轮「不适用」结论）。其余 AC/红线/风险项覆盖沿用上一轮整体回归与补充复跑结论，本轮未全量重跑。

### 给队长/②的 notes（open questions）

- **F1 非法字符-only 标题的 payload `title` 口径**：F1 文字「会议名段为空或清洗后为空时用 `Recording <id>`，与 payload title 一致」对 `///***` 这类非空但清洗后为空的标题有两种落法：① 仅文件名段回退 `Recording <id>`，payload `title`/标题行保留原值（符合 01-spec AC-2「`title` 空时用 `Recording <id>`」）；② payload `title` 也统一回退 `Recording <id>`。本轮测试**固定文件名段为 `Recording <id>`**，对非法字符-only 用例**不固定 payload `title` 取值**（仅断言标题行与 payload `title` 一致），两种实现均可通过；请②按规格选一并知会。空/空白/`None` 标题下 payload `title`、标题行、文件名三者均为 `Recording <id>`（已固定断言）。
- **F2 过滤器挂载范围**：`httpcore 1.0.9` 实际子 logger 名为 `httpcore.connection`、`httpcore.http11`、`httpcore.http2`、`httpcore.proxy`、`httpcore.socks`；本测试把 `httpx`、`httpcore` 及这些子 logger 全置 DEBUG 捕获，② 的 Filter 需覆盖本次请求实际触发的子 logger（HTTP/1.1 伪平台会用 `httpcore.connection` 与 `httpcore.http11`），否则即使去掉全局 `setLevel` 仍会在测试中看到 host/port。Filter 需幂等只挂一次、发送期间用 ContextVar 标记；发送结束（含失败）必须复位标记，否则 `test_other_httpx_info_logs_still_emitted_after_import_and_send` 会失败。
- **F2 既有日志用例**：本轮未改 `test_delivery_platform_client.py` 的 4 条日志不泄露用例，也未重跑 `tests/test_log_content.py`；建议 `cp3_verify` 同进程回归 `tests/test_log_content.py`（其显式把 `httpx` 置 DEBUG 并断言 URL 日志存在）。
- **F1 文件行数**：`tests/test_delivery_sync_documents.py` 已满 500 行，本轮仅就地替换期望/改名（仍 500 行，无新增行）；补充参数化另建 `tests/test_delivery_sync_title_fallback.py`（54 行）。
- **F4**：只更正 05-tests 表内说明与档注，未重命名 PNG 文件；PC 1280 `scrollWidth/clientWidth` 度量留 `cp3_verify` 补测。
- 生产实现未改；本 worktree 仍为未提交状态（T01/T02 + 本轮测试/文档）；无 BLOCKED。

## CP3 修复复验（cp3_verify，2026-12-26）

> 任务：`dispatch.task=cp3_verify`、`fix_round=1`、`phase=review`；只做最终复验，不改生产实现、不改测试替身（除非测试自身笔误）。范围：F1–F5 对应验证 + F6 waived 登记 + 同进程 F3 结论 + Vitest + 真实浏览器主流程（PC 1280 / 375）与 PC 溢出度量。

### 修复项复验表

| 修复项 | 验证方式（本轮实测） | 结果 |
|---|---|---|
| F1 文件名空/清洗后空标题兜底 | `tests/test_delivery_sync_title_fallback.py`（6 条：空/空白/None 3 + 全非法字符/全标点空白 3，断言两文档文件名段与标题行）+ `tests/test_delivery_sync_documents.py` 中 `test_empty_title_fallback`（3 参数）、`test_filename_illegal_only_title_falls_back_to_recording_title` | PASS |
| F2 发送期日志压制、非发送期不压制 | `tests/test_delivery_sync_logging.py`（3 条：成功/失败发送 DEBUG 捕获不含平台 host/port/path/key，非发送期 `httpx.MockTransport` INFO 仍输出）+ `tests/test_delivery_platform_client.py` 日志组 4 条 + `tests/test_log_content.py`（17 条）同进程回归 | PASS |
| F3 `ds_world` 不污染 `ENABLE_INTERNAL_SHARING` | 10 文件同进程按序运行（本 feature 8 文件 → `test_log_content` → `test_shares_authz`）= 355 passed；另显式同进程检查 `src.app.__dict__`（见下） | PASS |
| F4 证据修正与 PC 溢出度量 | 上轮 09/10 说明更正保持；本轮 PC 1280 实测 4 个弹窗场景 `scrollWidth/clientWidth`（见下表），新增 `05-evidence/cp3-verify/` 11 张截图 | PASS |
| F5 非法 base URL 拒绝 | `test_delivery_platform_client.py::test_malformed_host_base_url_is_not_configured`（2 参数：`http://[::1]bad`、host 含 NBSP）+ 既有 `test_invalid_base_url_is_not_configured`（11 参数）等配置组，合计 100 条 | PASS |
| F6 waived 只登记不修 | 核对 `06-review-fixes.md` waiver 记录与 `01-spec.md` AC-3 现状说明；代码/测试无 F6 专门改动（`_truncate_people` 现状保留） | 登记（不修） |

补充代码核对（只读，不改实现）：
- F2：`src/services/delivery_platform_client.py` 已无 import 期 `setLevel`；改为 `ContextVar` 标志 + `_SuppressDuringSend` filter，`_install_log_filters()` 幂等挂到 `httpx`、`httpcore` 及 `httpcore.connection/http11/http2/proxy/socks` 共 7 个 logger；`send_documents` 以 `try/finally` 置位与复位（超时/连接失败也复位）；`logger.warning` 仍只记异常类名/状态码/稳定码。
- F5：`_normalized_base_url` 用 `httpx.URL` 解析，保留空白/控制字符（含 NBSP）/端口/查询/片段/路径/userinfo 校验，非法返回 `''` → `load_config().config_error == 'delivery_sync_not_configured'`。
- F1：`build_payload` 传原 `recording.title` 给 `_document` → `_document_filename` 用 `_safe_segment(title) or f'Recording {recording_id}'`；空/空白/None 与清洗后为空均落到 `Recording <id>`；非法字符-only 时 payload `title` 与标题行保持原值并一致（按上轮 notes 所述口径）。

### 同进程测试与结果

环境：Windows 11 + Git Bash；`<worktree>`=隔离 worktree（分支 `feat/delivery-platform-sync`）；`<venv-python>`=主工作区 `.venv` Python 3.12.8；Node v24.21.0。pytest 经 `<temp>/shim.py` 注入 POSIX shim，`PYTHONUTF8=1 PYTHONIOENCODING=utf-8`。

```
<venv-python> <temp>/shim.py -q -W ignore --tb=short \
  tests/test_oss_import_date_dir.py tests/test_delivery_platform_client.py \
  tests/test_delivery_sync_documents.py tests/test_delivery_sync_service.py \
  tests/test_delivery_sync_routes.py tests/test_delivery_sync_summary_errors.py \
  tests/test_delivery_sync_title_fallback.py tests/test_delivery_sync_logging.py \
  tests/test_log_content.py tests/test_shares_authz.py
→ 355 passed in 52.93s
```
- 顺序：8 个本 feature 文件（date_dir → client → documents → service → routes → summary_errors → title_fallback → logging）→ `test_log_content.py` → `test_shares_authz.py`，同一 pytest 进程。
- 分文件收集数：date_dir 29、client 100、documents 69、service 16、routes 57、summary_errors 2、title_fallback 6、logging 3、log_content 17、shares_authz 56，合计 355；**0 failed**。
- 说明：输出中曾出现一次 `socketserver` 线程 traceback（假平台在客户端主动断开/超时的连接上当 `handle_one_request` 抛错，来自测试替身线程，不影响用例），全部 passed，不是实现失败。

**F3 显式同进程检查**（`<temp>/f3_check.py`：同一 Python 进程先跑 8 个 feature 文件，检查属性后再跑 `test_shares_authz.py`）：
```
282 passed in 47.03s
AFTER_FEATURE_TESTS: ENABLE_INTERNAL_SHARING in __dict__ = False | effective = False
56 passed in 4.70s
AFTER_SHARES_TESTS: ENABLE_INTERNAL_SHARING in __dict__ = False | rc = 0 0
```
结论：`ds_world` teardown 后 `src.app.__dict__` 中没有普通属性遮蔽模块 `__getattr__`（`ENABLE_INTERNAL_SHARING` 仍为默认 False）；后续 `test_shares_authz.py` 56 条全过。F3 成立。

### Vitest

仓库未装 node 依赖；使用本机缓存既有 vitest 4.1.11 的临时 node_modules 链接目录 `<temp>/vitest-run`（不向仓库安装/不改 `package.json`），`NODE_OPTIONS=--preserve-symlinks --preserve-symlinks-main`：
```
<node> <temp>/vitest-run/node_modules/vitest/vitest.mjs run \
  --config <temp>/vitest.config.mjs static/js/modules/composables/delivery-sync.test.js
→ Test Files 1 passed (1); Tests 11 passed (11)  Duration 783ms
```

### 真实浏览器主流程（PC 1280 + 窄 375）

harness：`<temp>/browser_harness.py`（复用上一轮思路并补齐 PC 1280 溢出度量）：werkzeug threaded + 临时 SQLite + 仓库外临时目录 + 本机假交付平台 + 假 S3（ListObjectsV2）；Chromium 用 `%LOCALAPPDATA%/ms-playwright` 下既有 `chromium-1248/chrome-win64/chrome.exe` 按 `executable_path` 启动（未安装依赖）。

```
<venv-python> <temp>/browser_harness.py
→ CHECK_COUNT: 78
→ PLATFORM_REQUESTS: 9
→ CONSOLE_ERRORS: []
→ BAD_RESPONSES: []
→ BROWSER_ALL_PASSED
```
覆盖（全部 OK）：
- 管理员登录；OSS 弹窗 3 行：`evening.wav`→`2026-12-25`、`morning.wav`→`2026-12-24`、`no-date.wav` 无日期无占位、`title="Date folder: …"`；弹窗可关闭。
- 详情深链 `/recordings/<id>` 刷新后入口仍在；点发送→确认→成功 `Sent: 1`；平台真实请求校验（POST `/api/v1/recordings/files/sync`、Bearer、Content-Type、`source=speakr`、`recording_id`、transcript+summary、台账 `oss_key` 与 key `date_dir`）。
- Esc/遮罩/X/Cancel 四种关闭方式。
- 批量选 3 条→确认→1 成功 2 失败（`Failed documents: Summary` 与 platform_error 本地化文案、`Sent: 1 Failed: 2`）→重试仅重发 2 条失败项（未重发成功项）→`Sent: 3`。
- 运行中关闭只发出 1 条；enabled 但配置缺失入口仍在且发送显示本地化 `not_configured`；禁用后入口消失；非管理员无入口；`/account`、`/admin` 无入口。
- 375：批量栏 `x=8, width=359`；确认态/结果态无横向溢出、确认与关闭按钮 `elementFromPoint` 可点；列表无横向溢出。

说明：本轮首次运行 harness 时，批量结果断言在第三条仍处于 `sending` 时被提前触发（`[data-delivery-sync-retry]` 在首条失败后即出现，但 busy 期间为禁用），属 harness 等待条件竞态；已改为等待 3 条行状态全部落定后再断言，重跑全过。该现象不是 F1–F5 回归（逐条串行、发送中禁用与既有 Vitest 一致），记入 notes 供队长知悉。

**PC 1280 DOM 溢出度量（真实浏览器实测，F4/AC-6 证据）**

| 场景 | 页面 `docScrollW / docClientW` | 弹窗面板 `panelScrollW / panelClientW` | 弹窗正文 `bodyScrollW / bodyClientW` | 面板 rect（left–right / width，innerW） |
|---|---|---|---|---|
| OSS 导入弹窗（3 行） | 1280 / 1280 | 978 / 978 | 978 / 978 | 150–1130 / 980（innerW 1280） |
| 交付平台确认态（详情 1 条） | 1280 / 1280 | 758 / 758 | 758 / 758 | 265.7–1014.3 / 748.6（innerW 1280） |
| 交付平台结果态（详情成功） | 1280 / 1280 | 758 / 758 | 758 / 758 | 260–1020 / 760（innerW 1280） |
| 交付平台批量失败态（3 条） | 1280 / 1280 | 758 / 758 | 758 / 758 | 260–1020 / 760（innerW 1280） |

结论：PC 1280 下页面、弹窗面板、弹窗正文的 `scrollWidth` 均 ≤ `clientWidth`（差值 ≤1，均无横向滚动）；面板完整落在视口内（`left ≥ 0`、`right ≤ innerW`），无横向溢出。375 复测：确认态与结果态 `docScroll=375/docClient=375`、`panelLeft=0/panelRight=375/panelWidth=375`、`bodyScrollW=373/bodyClientW=373`；批量栏 `x=8 width=359`；列表无横向溢出。

**截图（新增 `docs/devflow/delivery-platform-sync/05-evidence/cp3-verify/`，11 张，均为页面视口截图，无地址栏/本机路径；已人工查看 00/05/09/10 无敏感信息）**：
- `00-oss-modal-pc.png` OSS 弹窗 3 行与日期；`01-detail-button-pc.png` 详情刷新后入口；`02-detail-confirm-pc.png` 详情确认态；`03-detail-success-pc.png` 详情成功 `Sent: 1`；`04-batch-bar-pc.png` 批量栏（3 选中）；`05-batch-failed-pc.png` 批量 1 成功 2 失败与 `Retry failed`；`06-batch-retried-pc.png` 重试后 `Sent: 3`；`07-not-configured-pc.png` 未配置本地化错误；`08-list-375.png` 375 列表；`09-confirm-375.png` 375 确认态（2 条 `Cancel`/`Send`）；`10-results-375.png` 375 结果态（2 条 `Sent`、`Sent: 2 Failed: 0`、`Close`）。
- 新目录按实际内容命名（09 确认、10 结果）；旧 `05-evidence/` 下 09/10 说明更正保持上一轮记录。

**数据形态覆盖（本轮）**：本轮为修复复验，不新增迁移/破坏性删除/重跑场景（沿用「不适用」）；空串/纯空白/None 与全非法字符/全标点空白标题（F1）、非法 base URL（F5）、DEBUG 下发送期/非发送期日志（F2）、同进程夹具还原（F3）均已实证。其余数据形态沿用上一轮整体回归结论。

**残留/未覆盖项（沿用上一轮，本轮未扩大范围）**：
1. 真实交付平台服务端 upsert/接口在线联调（用本机假 HTTP 服务按契约验证）。
2. 真实 OSS 桶与真实 S3 后端（用假 S3 验证列表协议）。
3. 平台侧 `(recording_uid, kind)` 幂等写入与旧文件保留行为（平台侧范围）。
4. 除 `en` 外其他语言的实际浏览器文案（8 语言键集合一致已验证）。
5. 真实手机触摸设备与其他浏览器引擎（仅 Chromium 375 移动模拟）。
6. 用户亲自走完整主演示路径（CP3 前人工验收，沿用「人工 E2E 清单」）。
7. F6 waived 已知现状：标题 ≥161 字符时人物段被整段丢弃（不修，AC-3 已注明）。

### notes（cp3_verify）

- **无 FAIL、无 BLOCKED**；F1–F5 均实证通过，F6 按 `waived_by_user` 只登记不修。本轮 cp3_verify 未修改生产实现与测试代码（测试改动沿用上轮 `cp3_test_double_fix` 落盘内容，仅新增文档与证据）；未 commit/push；未使用 `git stash/checkout/reset/clean`。
- 批量发送中：首条失败后「重试失败项」按钮即出现在底部（`deliverySyncBusy` 期间 `disabled`）；不属于 F1–F5 修复范围，记录供队长判断是否另立。
- 假平台在连接被客户端中断/超时的用例中偶发服务端线程 traceback 打印（对应用例 passed），属测试替身噪声。
- 临时目录清理：尝试删除仓库外临时目录（`<temp>`：harness、shim、f3 检查脚本、vitest 临时链接目录与 `browser-run`）被本机工具安全校验拦截，**未删除**；残留均不在仓库内、不影响 `git status`，请用户/队长手动删除 `<temp>`。已确认无残留监听进程（`127.0.0.1:8899` 仅 TIME_WAIT，无 LISTEN）；仓库内临时文件无新增。

