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

## T03 验收（直写对象存储，2026-12-26）

> 任务：`dispatch.active_role: tester`、`ticket: T03`、`round: 0`、`task: t03_acceptance`（票级验收 + 相关回归；T03 返工说明见 STATE 最近 history）。
> 范围：01-spec「方案变更（2026-12-26）：改为直写对象存储，平台只读」整节 + 本轮相关回归。旧 HTTP 发送相关 AC 由该节取代。
> 测试口径：**非**纯前端 UI 类（后端对象存储写入/key 校验/API/日志/配置/locale 清理 + 真实 boto3 网络层拦截 + 前端 Vitest 错误码清理）；本轮未改模板/前端生产行为，未做浏览器核对。
> 结论：**未通过（2 FAIL，待②修复后复验）**。本 feature 9 个测试文件共 262 条：**260 passed / 2 failed**；指定回归 227 条：**221 passed / 6 failed**（6 条均为既有环境/基线问题，见下）；前端 Vitest **11 passed**；无 BLOCKED。
> 变更边界：仅改/增 `tests/` 测试、根 `conftest.py`（测试隔离名单）、`static/js/modules/composables/delivery-sync.test.js` 与本报告；**未改任何生产实现文件**，未 commit/push，未做真实网络请求/真实 OSS 写入。

### 本轮任务与范围

- 按 01-spec 方案变更节「测试要求」把旧 HTTP 客户端测试替换为存储写入测试；更新受影响的既有测试与测试夹具；移除旧 HTTP 配置/错误码/密钥名单残留；补一条真实 boto3/botocore 仅拦截网络层的用例；补 01-spec 13:48 新增的 `ClientError` 日志断言。
- 测试文件变更：
  - 删除：`tests/test_delivery_platform_client.py`（旧 HTTP 客户端已删除）。
  - 新增：`tests/test_delivery_docs_storage.py`（106 条）、`tests/test_delivery_docs_storage_real.py`（1 条）、`tests/test_delivery_docs_contract.py`（3 条）。
  - 改写/更新：`tests/delivery_sync_support.py`、`tests/test_delivery_sync_documents.py`（500→486 行）、`tests/test_delivery_sync_service.py`、`tests/test_delivery_sync_routes.py`、`tests/test_delivery_sync_logging.py`、`tests/test_delivery_sync_summary_errors.py`、`conftest.py`（移除 `DELIVERY_PLATFORM_API_KEY` 名单项）、`tests/test_secret_env.py`（补旧密钥已移除断言）、`static/js/modules/composables/delivery-sync.test.js`（改掉被删的 HTTP 错误码）。
  - 未需改动、回归通过：`tests/test_oss_import_date_dir.py`、`tests/test_delivery_sync_title_fallback.py`。
  - 注：实际持有 `SECRET_FILE_BASE_NAMES` 名单的是根 `conftest.py`（`tests/conftest.py` 无该名单）；已同步移除。

### 用例矩阵（T03）

| 要求/AC | 用例（文件::用例） | 结果 |
|---|---|---|
| 配置：仅认 `DELIVERY_PLATFORM_ENABLED` | `test_delivery_docs_storage.py::test_load_config_defaults_and_only_has_the_switch`、`test_old_http_env_vars_are_ignored`、`test_enabled_flag_parsing`（11 参数）；`test_delivery_sync_service.py::test_old_http_env_does_not_configure_the_feature`；`test_delivery_sync_routes.py::test_disabled_returns_503_and_leaks_nothing` | PASS |
| 后端：`get_storage_service().s3` + bucket，与 OSS 导入同路径 | `test_delivery_docs_storage.py::test_storage_backend_uses_s3_with_bucket`、`test_storage_backend_matches_the_oss_import_path`、`test_storage_backend_is_none_when_unavailable`（5 参数）；`test_delivery_sync_service.py::test_not_configured_returns_top_level_code`（4 参数）；`test_delivery_sync_routes.py::test_not_configured_returns_503_and_leaks_nothing`（4 参数） | PASS |
| key 前缀固定桶顶层、不拼存储前缀、中文原样 | `test_delivery_docs_storage.py::test_document_key_exact_chinese_key_and_fixed_top_level_prefix` | PASS |
| `date_dir` 真实日期合法性 | 同文件 `test_valid_date_dirs`（3）、`test_invalid_date_dirs_raise`（18：闰年/非闰年 02-29、13 月、00、不补零、尾斜杠/空白/换行、非字符串等）；`test_invalid_payload_identity_fails_every_document_without_writes[date_dir]` | PASS |
| `recording_uid` 正则 `^r\d+-\d{8}T\d{12}Z$` | 同文件 `test_valid_recording_uids`（2）、`test_invalid_recording_uids_raise`（17）；`test_invalid_payload_identity_fails_every_document_without_writes[recording_uid]` | PASS |
| filename 单段 `.md`、无 `/ \` 控制字符、≤255 字符 | 同文件 `test_valid_filenames`（3，含 255 字符）、`test_invalid_filenames_raise`（18：空、`.md`、非 `.md`、斜杠/反斜杠、NUL/控制字符/DEL、256 字符、非字符串） | PASS |
| key UTF-8 ≤1023 字节；非法不写入 | 同文件 `test_key_utf8_byte_limit_is_1023`（按 4 字节字符命中 1023 边界）、`test_key_over_byte_limit_fails_without_write`、`test_key_error_message_does_not_echo_inputs` | PASS |
| 原文/摘要两份不重名；重复名处理 | 同文件 `test_generated_transcript_and_summary_keys_are_distinct_and_valid`（`build_payload` 两份 key 均合法且不同）、`test_duplicate_filenames_fail_both_documents_without_writes`（同一文件名 → 两份 failed、0 次写入） | PASS |
| 非法文档/内容 → 该文档 failed 且不写入 | 同文件 `test_invalid_document_fails_without_write_and_other_is_saved`（6 参数：坏文件名、空内容、空白、None、未知 kind）、`test_invalid_payload_identity_fails_every_document_without_writes`（2）、`test_malformed_payload_shapes` | PASS |
| `write_documents` 调 `put_object` 参数 | 同文件 `test_put_object_arguments_utf8_body_and_result_shape`：kwargs 恰为 Bucket/Key/Body/ContentType；`ContentType=text/markdown; charset=utf-8`；无 ACL/ContentEncoding；Body 为 UTF-8 bytes；Key 精确；结果 `{kind,status}` | PASS |
| 覆盖写/改名保旧/不删除/不改 `recordings/` | 同文件 `test_repeated_sync_overwrites_the_same_key`（同 key 两次内容更新、对象数不变）、`test_rename_keeps_old_objects_and_never_deletes`（新旧 4 个 key 均在；无 delete 调用；所有 key 以 `recordings-docs/` 开头） | PASS |
| >1 MiB 该份 failed、不截断；其他份继续 | `test_delivery_sync_documents.py::test_document_over_one_mib_is_accepted_at_payload_stage`；`test_delivery_docs_storage.py::test_document_size_limit_boundary_per_document`（1,048,576 saved / 1,048,577 failed）、`test_oversized_document_is_not_truncated_and_other_is_still_saved`（中文 1,048,578 字节摘要 failed、原文 saved 且原样写入） | PASS |
| 两份独立失败隔离；写入异常只影响对应文档 | `test_delivery_docs_storage.py::test_put_exception_only_affects_its_document`（摘要失败/原文失败两向）、`test_client_creation_failure_fails_all_documents_without_leaking`；`test_delivery_sync_service.py::test_one_failure_does_not_stop_the_rest`、`test_document_failed_result_keeps_documents`、`test_no_content_recording_fails_without_write` | PASS |
| **真实 boto3 客户端仅拦截网络层**（中文文件名、URL 编码 key、Content-Type、UTF-8 body、非 aws-chunked） | `test_delivery_docs_storage_real.py::test_real_boto3_put_request_path_content_type_utf8_body_and_no_aws_chunked` | **FAIL**（见 FAIL-1） |
| 日志不含 filename/key/正文/桶名/异常原文 | `test_delivery_sync_logging.py::test_write_logs_never_expose_filename_key_content_bucket_or_exception_text`、`test_sync_logs_never_expose_title_participants_content_or_keys`、`test_successful_write_emits_no_sensitive_log_records`；`test_delivery_docs_storage.py::test_client_creation_failure_fails_all_documents_without_leaking` | PASS |
| `ClientError` 日志仅含错误码 + HTTP 状态码（01-spec 13:48 追加） | `test_delivery_sync_logging.py::test_client_error_log_has_only_oss_code_and_http_status` | **FAIL**（见 FAIL-2） |
| 错误码仅 8 个；6 个 HTTP 码与文案清理；locale 键集合 | `test_delivery_docs_contract.py::test_every_locale_has_exactly_the_eight_delivery_error_codes`、`test_storage_context_text_for_not_configured_and_document_failed`；`test_delivery_sync_routes.py::test_every_stable_code_is_mapped_to_a_localized_message`（8 参数）、`test_item_errors_are_localized_in_the_users_language` | PASS |
| `config/env.example` 与 secret 名单清理 | `test_delivery_docs_contract.py::test_env_example_documents_only_the_delivery_switch`；`test_secret_env.py` 注册/清理用例；`test_env_config_contract.py` 10 条 | PASS |
| API 禁用/未配置/文档失败响应与不泄露 | `test_delivery_sync_routes.py::test_disabled_returns_503_and_leaks_nothing`、`test_not_configured_returns_503_and_leaks_nothing`、`test_results_shape_ordering_localized_errors_and_no_leaks`、`test_unexpected_exception_is_500_ref_without_exception_text` | PASS |
| 权限/CSRF/逐条 VIEW/审计/异常兜底 | `test_delivery_sync_routes.py::test_anonymous_is_rejected`、`test_non_admin_gets_403_admin_required`、`test_csrf_enabled_post_without_token_rejected_and_with_token_succeeds`、`test_invalid_body_is_400_invalid_ids`（20）、`test_more_than_50_ids_is_400_too_many_with_max`、`test_exactly_50_ids_is_allowed`；`test_delivery_sync_service.py`（3 权限 + 顺序 + 审计 + 2 异常兜底）；入口按钮可见性 14 条（含参数化：管理员/非管理员/禁用/启用但未配置/account+admin/匿名/OSS 导入按钮未破坏） | PASS |
| 摘要 `ERROR_JSON` 与错误/占位排除 | `test_delivery_sync_summary_errors.py`（2）；`test_delivery_sync_documents.py` 错误/占位组 | PASS |
| 红线 C1/C2 | 上述日志/响应/审计断言；假值仅 `docs-test-bucket`、`https://s3.invalid`、`old.invalid`、`old-key-not-real`、`fake-access-key` 等测试假值；新增报告/测试无本机路径、真实地址/桶/密钥 | PASS |

### FAIL 明细 / 复现步骤

**FAIL-1（新发现，待②）真实 boto3 请求出现 `aws-chunked` 分块流式上传**

- 用例：`tests/test_delivery_docs_storage_real.py::test_real_boto3_put_request_path_content_type_utf8_body_and_no_aws_chunked`（**FAIL**）。
- 环境/复现：真实 `S3StorageBackend(bucket=<测试假桶>, endpoint_url='https://s3.invalid', region='us-east-1', use_path_style=True, verify_ssl=False)` + 真实 boto3/botocore（venv 1.45.8）；仅 monkeypatch `botocore.httpsession.URLLib3Session.send` 捕获请求并返回假 200，无任何网络；中文文件名 payload 经 `write_documents` 写入。
- 期望：`PUT` path 为 `/docs-test-bucket/recordings-docs/2026-12-24/r1-20261224T060222123456Z/<URL 编码中文文件名>`，`Content-Type: text/markdown; charset=utf-8`，请求体为原文 UTF-8 字节，无 `aws-chunked`（无 `Content-Encoding: aws-chunked`、无 `STREAMING-*` payload hash、无 chunk 帧）。
- 实际：URL path（中文百分号编码）、`Content-Type` 断言已通过；随后 `Content-Encoding` 为 `aws-chunked`，`Transfer-Encoding: chunked`，`X-Amz-Content-SHA256: STREAMING-UNSIGNED-PAYLOAD-TRAILER`，`X-Amz-Trailer: x-amz-checksum-crc32`，请求体为 `17\r\n...\r\n0\r\nx-amz-checksum-crc32:...\r\n\r\n` 分块帧。
- 原因（只读核对 + 探针）：`src/services/storage/s3.py::_create_client` 仅对阿里云 OSS / 腾讯 COS endpoint 设置 `request_checksum_calculation='when_required'`；通用 HTTPS endpoint（AWS S3 / MinIO / `.invalid` 假地址）保留 botocore ≥1.36 默认 `when_supported`，`put_object` 因此启用 flexible checksum trailer + `aws-chunked`。现有测试 `test_cov_storage_s3.py::test_get_client_checksum_option_only_for_aliyun_oss` 明确要求通用 AWS/MinIO 不设置该全局选项，需在文档写入路径或后端可选开关上解决。补充探针（未落库）：带 `*.aliyuncs.com` 假 endpoint 时现有 OSS 分支输出无 `Content-Encoding`/`Transfer-Encoding`、原始 UTF-8 body、SHA256 payload（通过）；但方案变更节测试要求用 `.invalid` 类假地址断言，且写入要求为 https endpoint，故判 FAIL。
- 涉及文件：`src/services/delivery_docs_storage.py`（写入路径如何拿到无 checksum 的 boto3 客户端/请求配置）与 `src/services/storage/s3.py`（现有 checksum 配置策略）；待队长派②。requirements.lock 固定 botocore 1.43.118（≥1.36，预期同行为），本机 venv 为 1.45.8，未单独安装 1.43.118 复测。

**FAIL-2（STATE 13:48 已排期由②处理）`ClientError` 日志未记录 OSS 错误码与 HTTP 状态码**

- 用例：`tests/test_delivery_sync_logging.py::test_client_error_log_has_only_oss_code_and_http_status`（**FAIL**）。
- 复现：伪造 botocore `ClientError`（`Response.Error.Code='AccessDenied'`、`ResponseMetadata.HTTPStatusCode=403`、带 message/RequestId/HostId），令假客户端 `put_object` 抛出；`caplog` DEBUG 捕获。
- 期望：日志含 `AccessDenied` 与 `403`；不含桶名、对象 key、文件名、正文、`secret-denied-message`、`secret-request-id`、`secret-host-id`、`recordings-docs/`、http(s) 地址。
- 实际：日志仅 `WARNING src.services.delivery_docs_storage ... Delivery document write failed: recording 1, kind transcript, ClientError`（无 `AccessDenied`/`403`，断言第 90 行失败）。
- 原因：`src/services/delivery_docs_storage.py::_log_exception` 只记 `type(exc).__name__`，未按 01-spec 13:48 追加项提取 `ClientError` 的错误码与 HTTP 状态码。
- 涉及文件：`src/services/delivery_docs_storage.py`（`_log_exception`）；待②按 STATE 13:48 排期修复后由③复跑。

### 执行命令与关键输出摘要

环境：Windows 11 + Git Bash；`<workspace>`=当前工作区（`feat/delivery-sync-oss`）；`<venv-python>`=主工作区 `.venv` Python 3.12.8（boto3/botocore 1.45.8，pytest 9.2.0）；Node v24.21.0。
所有 pytest 在 `<workspace>` 下运行，经 stdin 注入 POSIX shim（`fcntl.flock`/`os.geteuid`/`os.O_NOFOLLOW`，未落盘），`PYTHONUTF8=1 PYTHONIOENCODING=utf-8`。

1. **本 feature 全部测试（同一 pytest 进程）**：
   ```
   <venv-python> - -q -W ignore --tb=short -rf \
     tests/test_delivery_docs_storage.py tests/test_delivery_docs_storage_real.py \
     tests/test_delivery_docs_contract.py tests/test_delivery_sync_documents.py \
     tests/test_delivery_sync_service.py tests/test_delivery_sync_routes.py \
     tests/test_delivery_sync_logging.py tests/test_delivery_sync_summary_errors.py \
     tests/test_delivery_sync_title_fallback.py
   → 2 failed, 260 passed in 17.99s
   ```
   分文件收集数：`docs_storage` 106、`docs_storage_real` 1、`docs_contract` 3、`documents` 68、`service` 17、`routes` 55、`logging` 4、`summary_errors` 2、`title_fallback` 6，合计 262。失败仅 FAIL-1（real 1）与 FAIL-2（logging 1），其余 260 条通过。

2. **指定回归（同一 pytest 进程）**：
   ```
   <venv-python> - -q -W ignore --tb=short -rf \
     tests/test_env_config_contract.py tests/test_localization.py \
     tests/test_audit_log_coverage.py tests/test_secret_env.py \
     tests/test_log_content.py tests/test_oss_import_date_dir.py
   → 6 failed, 221 passed in 23.91s
   ```
   6 条失败均为既有环境/基线（见下「已知环境/基线失败」），非本轮引入；`test_env_config_contract.py` 10、`test_log_content.py` 17、`test_oss_import_date_dir.py`（29）全部通过；`test_secret_env.py::test_the_test_suite_clears_every_secret_file_variable` 在 conftest 移除旧名单后通过。

3. **Vitest**（仓库未装依赖；本轮用本机 bun 缓存中的既有 vitest 4.1.11 及其依赖复制到仓库外临时目录后运行，未向仓库安装/未改 `package.json`；临时目录已删除）：
   ```
   node <temp>/node_modules/vitest/vitest.mjs run \
     --config <temp>/vitest.config.mjs static/js/modules/composables/delivery-sync.test.js
   → Test Files 1 passed (1); Tests 11 passed (11)  Duration 1.05s
   ```
   前端测试仅把被删的 `delivery_sync_platform_error`/`delivery_sync_auth_failed` 替换为现存错误码（`delivery_sync_no_content`、`delivery_sync_recording_not_found`、`delivery_sync_document_failed`），断言条数不变（11）。

4. **真实 boto3 用例证据**：`test_delivery_docs_storage_real.py` 使用 `S3StorageBackend` 真实客户端（`endpoint_url=https://s3.invalid`、`use_path_style=True`），仅替换 `URLLib3Session.send`，捕获到 2 个 `PUT` 请求；path 中文按 UTF-8 百分号编码（`%E6%B5%8B%E8%AF%95%E4%BC%9A%E8%AE%AE_...`）、`Content-Type: text/markdown; charset=utf-8`、无 `x-amz-acl` 均符合；随后在 `Content-Encoding: aws-chunked` 处失败（FAIL-1 复现）。

### 已知环境/基线失败（不计入本轮回归）

| 用例 | 原因 | 归属 |
|---|---|---|
| `test_localization.py::test_no_local_file_size_formatter` | `src/api/api_v1.py:100` 既有基线问题（本次未触碰） | 既有 |
| `test_secret_env.py::test_the_secrets_read_at_import_time_come_from_their_files` | 子进程 Python 无 `fcntl`（Windows；主进程 shim 不进入子进程） | 既有环境 |
| `test_secret_env.py::test_the_entrypoint_creates_the_admin_with_a_password_file_too[3 params]` | `bash -c` 入口子进程在本机 MSYS 返回 1（空 stderr） | 既有环境 |
| `test_secret_env.py::test_a_real_start_with_a_missing_key_file_exits_without_a_traceback` | 子进程 `import src.app` 无 `fcntl` | 既有环境 |

### 数据形态覆盖

- 他用户/其他租户数据：**已实证** — 他人录音按 `recording_not_found` 且不写入（`test_view_access_owner_shared_and_admin_no_extra_right`、`test_admin_has_no_extra_view_right_over_another_users_recording`、`test_non_admin_owner_can_sync_own_recording_but_not_others`）；`test_oss_import_date_dir` 列表排除既有规则沿用通过。
- 共享/复用记录：**已实证** — 内部分享可 VIEW 并写入；删除后 id 复用时 `recording_uid` 不同（既有 `test_recording_uid_differs_when_deleted_id_is_reused`）。
- 被规则跳过的对象：**已实证** — 错误/占位正文不生成文档、两份都无效 → `no_content` 且 0 写入（`test_delivery_sync_summary_errors.py`、documents 测试）；空内容/空文件名/未知 kind/非法 date_dir 或 uid/重复文件名/超 1 MiB/超 1023 字节/控制字符全部 failed 且不写入（`test_delivery_docs_storage.py`）；重复文件名两份均不写；两个评选类错误前缀仍排除。
- 重跑/幂等：**已实证** — 同一 key 重复写覆盖且内容更新、对象数不增（`test_repeated_sync_overwrites_the_same_key`）；改名后旧 key 保留、不调用删除（`test_rename_keeps_old_objects_and_never_deletes`）；无本地同步台账/迁移（代码核对：无模型/表改动）。
- 破坏性删除/回滚：**不适用**（只写不删；本轮无迁移、无删除逻辑）。
- 软删行：**不适用**（本 feature 无软删逻辑）。
- 缺表/缺列：**不适用**（无 schema 变更；测试沿用临时 SQLite 建表运行）。
- 未实证：真实 OSS 桶写入（按边界不执行）；真实 OSS 返回 403 AccessDenied（用 `ClientError` 模拟）；生产 OSS 特定 endpoint 与通用 HTTPS endpoint 的差异仅做仓库外探针（未作为正式通过证据）。

### 未覆盖项（单列）

1. 真实 OSS/S3 桶写入与 SDK 真实 HTTP 往返（本轮仅拦截网络层验证请求；按任务边界不联网、不写真实存储）。
2. 真实 OSS 返回 403 AccessDenied 等错误（用构造的 `ClientError` 验证日志逻辑）。
3. 生产 OSS 域名分支的自动化用例（探针显示 OSS/COS 分支会关闭 checksum trailer，但要求的通用 `.invalid` HTTPS endpoint 用例当前 FAIL；修复后应保留 `.invalid` 用例并复验）。
4. 部署时清理正式环境三项旧 env（非代码执行项，属部署备注）。
5. 前端浏览器核对未重跑：本轮未改模板/生产 JS 行为，仅清理既有 Vitest 引用；上一轮 UI 证据仍有效，如队长要求可另行复跑。

### notes 区（T03）

- **需②处理的两项**：FAIL-1（generic HTTPS endpoint 的 `aws-chunked`，新发现）与 FAIL-2（`ClientError` 日志缺错误码/HTTP 状态码，STATE 13:48 已排期）。修复后请派③复跑本 feature 全部测试并确认这两条转绿；本轮未改任何实现文件。
- `docs/admin-guide/audit-log.md` 第 57 行事件说明仍为 “was sent to the delivery platform”，未随「直写对象存储」语境同步（01-spec 方案变更节要求同步既有说明）；属文档小项，交队长定是否由②一并更新，本轮未计入测试 FAIL。
- 8 语言 `delivery_sync_document_failed` 文案仍含 “Try again.”/“请重试”；STATE 13:48 标注为可选清理项，本轮 `test_delivery_docs_contract.py` 只断言存储语境，未强制去除重试措辞。
- `test_delivery_docs_storage.py` 采用假 `FakeDocsBackend`/`FakeDocsClient` 做断言（含覆盖写、改名保旧、逐份隔离、大小边界）；真实 boto3 用例单独在 `test_delivery_docs_storage_real.py`，只替换 `URLLib3Session.send` 网络层，未使用任何 socket/网络。
- 未触碰 `test_oss_import_support.py` / `oss_import_*` 生产代码；`test_oss_import_date_dir.py` 原样通过。
- 临时目录（Vitest 依赖树/配置）位于仓库外，已删除；仓库内未安装 Node 依赖、未新增临时文件。

---

## T03 修复复跑 + T04 验收（2026-12-26）

> 任务：`dispatch` `{active_role: tester, ticket: "T03 fix + T04", round: 0, task: t03_t04_verify}`；范围：T03 FAIL-1（真实 boto3 用例改 OSS 风格假 endpoint）/ FAIL-2 回归 + 防御用例、T04 下载命名（原文 txt/md/模板导出、摘要 md/docx、notes/chat/音频不变）及指定回归。
> 测试口径：**非**纯前端 UI 类（后端存储写入 / 真实 boto3 网络层拦截 / 下载文件名响应）；本轮未改前端生产行为，不做浏览器核对。
> 结论：**通过**。T03 FAIL-1（真实 boto3 用例改用 OSS 风格假 endpoint）转绿；FAIL-2 既有 `ClientError` 日志用例通过并补 6 条防御用例；T04 下载命名断言全部更新/新增并通过。本 feature 9 文件同一 pytest 进程 **268 passed / 0 failed**；受影响下载/合并/word + 指定回归 21 文件 **1472 passed / 8 failed**（8 条均为已知 Windows/既有基线，见下）；`test_cov_storage_s3.py` 58 passed；Vitest **11 passed**。无新 FAIL / BLOCKED。
> 变更边界：仅改 `tests/` 下测试文件与本报告；**未改生产实现**、未改 `conftest.py`、未改 `delivery-sync.test.js`；未 commit/push；未做真实网络请求 / 未写真实 OSS；测试仅用假值；Vitest 临时依赖目录位于仓库外且用完已删除。

### 用例矩阵（本轮）

| 项 | 用例（文件::用例） | 结果 |
|---|---|---|
| T03 FAIL-1 真实 boto3 走 OSS 分支（`_is_aliyun_oss_endpoint`） | `tests/test_delivery_docs_storage_real.py::test_real_boto3_put_request_path_content_type_utf8_body_and_no_aws_chunked` | **PASS** |
| T03 FAIL-2 ClientError 日志回归 | `tests/test_delivery_sync_logging.py::test_client_error_log_has_only_oss_code_and_http_status` | **PASS** |
| T03 FAIL-2 防御：非法 `Error.Code` 不回显（换行/65 字符/空格 3 参数） | 同文件 `test_client_error_with_invalid_code_never_echoes_it` | **PASS ×3** |
| T03 FAIL-2 防御：缺失 `ResponseMetadata` 不报错、只留安全字段（合法 Code / 非 str Code / 空 response 3 参数） | 同文件 `test_client_error_without_response_metadata_logs_only_safe_fields` | **PASS ×3** |
| T04 原文下载（无模板/默认模板/显式模板，txt+md） | `tests/test_cov_recordings_read.py::test_download_transcript_diarized_no_template_basic_format`、`test_download_transcript_diarized_uses_default_template`、`test_download_transcript_ascii_title_unified_filename_uses_rfc5987`、`test_download_transcript_unicode_title_uses_rfc5987`、`test_download_transcript_strips_path_illegal_characters`；`tests/test_download_filename_unified.py::test_transcript_txt_and_md_use_unified_filename`（4 参数）、`test_template_exports_keep_unified_name_without_template_name_or_formatted`；`tests/test_transcript_template_header_vtt.py::test_download_txt_with_header` | **PASS** |
| T04 摘要下载（md/docx） | `tests/test_cov_recordings_read.py::test_download_summary_markdown`、`test_download_summary_markdown_non_ascii_title`；`tests/test_download_filename_unified.py::test_summary_md_and_docx_use_unified_filename` | **PASS** |
| T04 合并导出 Markdown/txt | `tests/test_merge_export_features.py::test_transcript_download_markdown_format`、`test_transcript_download_txt_default_unchanged` | **PASS** |
| T04 摘要 docx + RFC2231 日志（summary；notes/chat 保持旧名） | `tests/test_word_downloads_unchanged.py::test_word_download_unchanged[summary-ascii/japanese]`、`test_non_ascii_filename_logs_rfc2231_header_at_debug_only[summary]` | **PASS** |
| T04 中文标题 / 有无人参会人 / 空标题兜底 `Recording <id>` | `tests/test_download_filename_unified.py::test_transcript_txt_and_md_use_unified_filename`（4 参数，含中文逗号归一）、`test_absent_participants_omit_the_people_segment`（3 参数）、`test_empty_title_falls_back_to_recording_id`（3 参数） | **PASS** |
| T04 超长截断 ≤255（先压人物加「等」/超长标题压标题） | 同文件 `test_overlong_names_are_truncated_to_at_most_255`（2 参数） | **PASS** |
| T04 Speakr 下载 basename 与交付平台文档 basename 一致（仅扩展名不同） | 同文件 `test_download_basenames_match_the_delivery_platform_document_names` | **PASS** |
| T04 notes / chat / 音频下载文件名未改 | 同文件 `test_notes_chat_and_audio_downloads_keep_their_previous_names`；既有 `test_word_downloads_unchanged.py` notes/chat 用例 | **PASS** |
| 指定回归：localization / env_config_contract / audit_log_coverage / secret_env / log_content / oss_import_date_dir | 6 文件同进程：`env_config_contract` 10、`audit_log_coverage` 10、`log_content` 17、`oss_import_date_dir` 29 全过；`localization` 93 passed / 1 既有基线；`secret_env` 62 passed / 5 既有环境 | **1472 passed / 8 known failed** |
| 下载/存储相关额外回归 | `test_cov_storage_s3.py` 58 passed；`test_download_extension` 37、`test_api_v1_download_name` 6、`test_export_filename_template` 20、`test_word_download_helpers` 49、`test_access_paths` 429、`test_cov_recordings_download_authz` 4、`test_audit_log_recordings` 17、`test_response_download` 29、`test_response_download_buttons` 9、`test_transcript_template_rendering` 384 全过 | **PASS** |
| 本 feature 全部 9 文件同一 pytest 进程 | 见下命令 1 | **268 passed** |
| 前端 Vitest | `static/js/modules/composables/delivery-sync.test.js` | **11 passed** |
| 红线 C1/C2（本轮改动） | 新增/改动测试仅用假值（`oss-test.aliyuncs.com`、`docs-test-bucket`、`fake-access-key`、`fake-secret-key`、`speaker.example.test` 等）；无本机绝对路径/用户名/真实地址/密钥；扫描改动测试文件无本机用户目录/temp 目录路径；报告脱敏 | **PASS** |

### FAIL 明细 / 复现步骤

- 本轮 **无新增 FAIL**（旧 FAIL-1/FAIL-2 均已转绿）。
- 8 条失败全部为既有 Windows 环境/基线问题（见下表），与 T03 修复及 T04 改动无关。

### 执行命令与关键输出摘要

环境：Windows 11 + Git Bash；`<venv-python>`=主工作区 `.venv` Python 3.12.8（boto3/botocore 1.45.8、pytest 9.2.0）；Node v24.21.0。所有 pytest 在 `<workspace>`（分支 `feat/delivery-sync-oss`）下运行，经 stdin 注入 POSIX shim（`fcntl.flock`/`os.geteuid`/`os.O_NOFOLLOW`，不落盘），`PYTHONDONTWRITEBYTECODE=1 PYTHONUTF8=1 PYTHONIOENCODING=utf-8`。

1. **本 feature 全部 9 文件（同一 pytest 进程）**：
   ```
   <venv-python> - -q -W ignore --tb=short -rf \
     tests/test_delivery_docs_storage.py tests/test_delivery_docs_storage_real.py \
     tests/test_delivery_docs_contract.py tests/test_delivery_sync_documents.py \
     tests/test_delivery_sync_service.py tests/test_delivery_sync_routes.py \
     tests/test_delivery_sync_logging.py tests/test_delivery_sync_summary_errors.py \
     tests/test_delivery_sync_title_fallback.py
   → 268 passed in 11.81s
   ```
   分文件收集数：`docs_storage` 106、`docs_storage_real` 1、`docs_contract` 3、`documents` 68、`service` 17、`routes` 55、`logging` 10（原 4 + 新 6）、`summary_errors` 2、`title_fallback` 6，合计 268。

2. **受影响下载/合并/word 文件 + 指定回归（21 文件同一 pytest 进程）**：
   ```
   <venv-python> - -q -W ignore --tb=short -rf \
     tests/test_cov_recordings_read.py tests/test_merge_export_features.py \
     tests/test_word_downloads_unchanged.py tests/test_download_filename_unified.py \
     tests/test_transcript_template_header_vtt.py tests/test_download_extension.py \
     tests/test_api_v1_download_name.py tests/test_export_filename_template.py \
     tests/test_word_download_helpers.py tests/test_access_paths.py \
     tests/test_cov_recordings_download_authz.py tests/test_audit_log_recordings.py \
     tests/test_response_download.py tests/test_response_download_buttons.py \
     tests/test_transcript_template_rendering.py tests/test_localization.py \
     tests/test_env_config_contract.py tests/test_audit_log_coverage.py \
     tests/test_secret_env.py tests/test_log_content.py tests/test_oss_import_date_dir.py
   → 8 failed, 1472 passed in 72.07s
   ```
   分文件收集数：`cov_recordings_read` 89（2 既有环境失败）、`merge_export_features` 76、`word_downloads_unchanged` 25、`download_filename_unified` 16、`transcript_template_header_vtt` 63、`download_extension` 37、`api_v1_download_name` 6、`export_filename_template` 20、`word_download_helpers` 49、`access_paths` 429、`cov_recordings_download_authz` 4、`audit_log_recordings` 17、`response_download` 29、`response_download_buttons` 9、`transcript_template_rendering` 384、`localization` 94（1 既有基线失败）、`env_config_contract` 10、`audit_log_coverage` 10、`secret_env` 67（5 既有环境失败）、`log_content` 17、`oss_import_date_dir` 29，合计 1480。之后对新增文件补充显式模板 `format=md` 与无参会人摘要 docx 断言，单跑 `tests/test_download_filename_unified.py → 16 passed in 7.08s`（用例数不变）。
3. **存储后端回归**：
   ```
   <venv-python> - -q -W ignore tests/test_cov_storage_s3.py
   → 58 passed in 8.13s
   ```
4. **Vitest**（未向仓库安装依赖；从本机 bun 缓存复制既有 `vitest@4.1.11` 及依赖到仓库外临时目录 `<temp>`，临时 config 放 `<temp>`，用完删除）：
   ```
   node <temp>/node_modules/vitest/vitest.mjs run --config <temp>/vitest.config.mjs
   → Test Files  1 passed (1)
   → Tests       11 passed (11)    Duration 695ms
   ```
5. **真实 boto3 用例证据（假 OSS endpoint，仅拦截网络层）**：
   - 构造：`S3StorageBackend(bucket='docs-test-bucket', region='us-east-1', endpoint_url='https://oss-test.aliyuncs.com', access_key_id='fake-access-key', secret_access_key='fake-secret-key', use_path_style=False, verify_ssl=False)`；`_is_aliyun_oss_endpoint` 为 True，走与生产相同的 OSS 分支（`request_checksum_calculation='when_required'`、addressing style `virtual`）。
   - 拦截：`monkeypatch.setattr(URLLib3Session, 'send', fake_send)`，另将 `socket.getaddrinfo`/`socket.create_connection` 替换为抛 `AssertionError`，确保无真实 DNS/HTTP。
   - 捕获 2 个 `PUT`（原文/摘要）：`https://docs-test-bucket.oss-test.aliyuncs.com/recordings-docs/2026-12-24/r1-20261224T060222123456Z/<UTF-8 百分号编码中文文件名>`；`Content-Type: text/markdown; charset=utf-8`；无 `x-amz-acl`；无 `Content-Encoding: aws-chunked`、无 `STREAMING-*` 的 `x-amz-content-sha256`、无 `x-amz-trailer`、无 `Transfer-Encoding: chunked`；请求体恰为原文 UTF-8 字节（非 chunk 帧）。
6. **改动文件（均在 `<workspace>`，未 commit）**：
   - `tests/test_delivery_docs_storage_real.py`（100 行，改用 OSS 风格假 endpoint + 中文 URL/Content-Type/UTF-8 body/非 aws-chunked 断言）。
   - `tests/test_delivery_sync_logging.py`（174 行，+6 条防御用例；既有 4 条与 `test_client_error_log_has_only_oss_code_and_http_status` 保留并通过）。
   - `tests/test_cov_recordings_read.py`（2011 行，7 条旧下载名断言更新 + `make_recording` 增加可选 `meeting_date`，固定测试日期/UTC 时区；`test_download_transcript_ascii_title_plain_filename` 更名 `test_download_transcript_ascii_title_unified_filename_uses_rfc5987`）。
   - `tests/test_merge_export_features.py`（1698 行，2 条 Markdown/txt 导出断言更新）。
   - `tests/test_word_downloads_unchanged.py`（624 行，summary-ascii/japanese 期望与 RFC2231 DEBUG 原名更新；notes/chat 期望未改）。
   - `tests/test_transcript_template_header_vtt.py`（358 行，grep 发现旧模板名断言 `Weekly_WebVTT.txt`，更新为统一命名并固定 fixture 日期/UTC 时区）。
   - `tests/test_download_filename_unified.py`（新建 260 行，16 条：中文/有无人参会人/空标题兜底/模板导出/超长截断 ≤255/与 `build_payload` 平台 basename 一致/notes+chat+音频旧名保持）。
   - `docs/devflow/delivery-platform-sync/05-tests.md`（本报告）。

### 已知环境/基线失败（不计入本轮回归）

| 用例 | 原因 | 归属 |
|---|---|---|
| `test_cov_recordings_read.py::test_audio_local_send_file`、`::test_audio_download_secure_filename` | Windows `send_file` 打开临时音频后 `os.remove` 被占用（`PermissionError [WinError 32]`，`tmp*.mp3`），非命名逻辑 | 既有环境（T04 notes 已注明 2 条） |
| `test_localization.py::test_no_local_file_size_formatter` | `src/api/api_v1.py:100` 既有基线问题（本次未触碰） | 既有基线 |
| `test_secret_env.py::test_the_secrets_read_at_import_time_come_from_their_files` | 子进程 Python 无 `fcntl`（Windows；主进程 shim 不进入子进程） | 既有环境 |
| `test_secret_env.py::test_the_entrypoint_creates_the_admin_with_a_password_file_too[3 params]` | `bash -c` 在本机 MSYS 环境返回 1（空 stderr），非业务逻辑 | 既有环境 |
| `test_secret_env.py::test_a_real_start_with_a_missing_key_file_exits_without_a_traceback` | 子进程 `import src.app` 无 `fcntl` | 既有环境 |

### 数据形态覆盖

- 本轮测试数据形态：**已实证** — 中文标题、中文逗号/英文逗号参会人、无参会人（`None`/空串/空白）、空标题（`None`/空串/空白）兜底 `Recording <id>`、超长标题与 40 人参会人截断（≤255、含「等」与不含「等」两分支）、模板导出（默认模板/显式模板/无模板）与摘要 md/docx、notes/chat/音频旧命名、平台 basename 对照；ClientError 非法 Code（换行/超长/空格）与缺失 `ResponseMetadata`（合法 Code/非 str Code/空 response）；真实 boto3 中文 key 百分号编码与 OSS virtual-host URL。
- 重跑/幂等/覆盖：**沿用上一轮**（`test_delivery_docs_storage.py` 本轮同进程全部通过；覆盖写、改名保旧、不删除无回归）。
- 命中迁移/破坏性删除/回滚：**不适用**（本轮无迁移、无删除逻辑、无真实 OSS 写入）。
- 未实证：真实 OSS 桶与真实网络往返（按边界只拦截网络层）；真实 403 AccessDenied（以构造 `ClientError` 验证日志字段）；生产 OSS 账号权限与正式环境配置。

### notes 区（给队长）

- **无新 FAIL、无 BLOCKED**；T03 FAIL-1/FAIL-2 均已实证转绿，T04 命名统一按 01-spec 实现且测试覆盖完整。未改任何生产实现；未改 `conftest.py`、`delivery-sync.test.js`；未 commit/push。
- **额外发现并更新的旧断言**：除 ② notes 列出的 `test_cov_recordings_read.py`（7）、`test_merge_export_features.py`（2）、`test_word_downloads_unchanged.py`（3）外，`tests/test_transcript_template_header_vtt.py::test_download_txt_with_header` 仍断言 `filename="Weekly_WebVTT.txt"`（模板名进入文件名），已更新为统一命名并固定 fixture 时间；全 tests grep 其余 `_formatted`/模板名/`summary-` 断言仅剩 `test_word_download_helpers.py` 对通用响应的合成名称单测（不受影响，49 passed）。
- `test_delivery_sync_logging.py` 防御用例断言精确日志行白名单（`recording id`/`kind`/`ClientError`/安全 `error_code`/`http_status`），非法 Code 不回显；缺失 `ResponseMetadata` 时合法 Code 仍以 `error_code=` 输出、无 `http_status`，不报错。
- `test_download_filename_unified.py` 为新文件（260 行）；`test_cov_recordings_read.py` 等既有大文件仅就地更新受影响断言；未新增依赖/未改 `package.json`。
- Vitest 临时目录 `<temp>`（复制自本机 bun 缓存的 vitest 4.1.11 及 42 个依赖包、临时 config）在仓库外，运行后已删除；仓库内无 `node_modules`/临时文件。
- 已知基线 8 条失败（2 音频 Windows 文件占用 + 1 `test_no_local_file_size_formatter` + 5 `test_secret_env` 子进程环境）与上一轮/T04 notes 一致，建议沿用既有豁免说明。

---

## T05 验收（2026-12-26）

> 任务：`dispatch` `{active_role: tester, ticket: T05, round: 0, task: t05_verify}`；范围：T05 重复上传检测（后端 `head_object` 比较 `ContentLength`+`ETag` 跳过 `put_object` / 前端 `duplicate` 状态与文案 / 8 locale / 真实 boto3 适配）＋本 feature 全部测试同进程＋指定回归＋Vitest。
> 测试口径：**非**纯前端 UI 类（后端存储写入行为 + 真实 boto3 网络层拦截 + 前端 composable 状态逻辑 + locale/模板标记契约）；本轮未跑浏览器核对，未新增前端布局测试；模板新增 `data-delivery-sync-duplicate-hint`/`data-delivery-sync-duplicate-count` 仅做服务端渲染 HTML 标记存在断言（见「未覆盖项」）。
> 结论：**通过**。后端 T05 行为（相同跳过、不同覆盖、head 缺失/异常回落、全部/部分 unchanged、失败隔离、既有校验不被绕过、ETag 引号/大小写）全部实证；真实 boto3 适配 HEAD→PUT 并新增 HEAD 命中不 PUT；前端 Vitest **15 passed**；本 feature 9 文件同一 pytest 进程 **306 passed / 0 failed**；指定回归 8 文件 **295 passed / 6 failed**（6 条均已知 Windows/既有基线）；**无新 FAIL / BLOCKED**。
> 变更边界：仅改 `tests/` 下测试文件（`delivery_sync_support.py`、`test_delivery_docs_storage.py`、`test_delivery_docs_storage_real.py`、`test_delivery_docs_contract.py`、`test_delivery_sync_service.py`、`test_delivery_sync_routes.py`、`test_delivery_sync_logging.py`）、`static/js/modules/composables/delivery-sync.test.js` 与本报告；**未改生产实现**、未改 `conftest.py`；未 commit/push；未真实网络/未写真实 OSS；测试仅用假值（`docs-test-bucket`、`oss-test.aliyuncs.com`、`fake-access-key`、`fake-secret-key` 等）；Vitest 临时依赖目录位于仓库外且用完已删除。

### 用例矩阵（T05）

| 项 | 用例（文件::用例） | 结果 |
|---|---|---|
| 后端：同内容已存在（HEAD 返回相同 ContentLength+ETag）→ 不调用 put、`unchanged`、code None | `tests/test_delivery_docs_storage.py::test_repeated_identical_sync_is_unchanged_without_put`；`tests/test_delivery_sync_service.py::test_repeated_sync_reports_unchanged_with_ok_true_and_writes_changed_only` | **PASS** |
| 后端：不同内容（同大小不同 ETag / 大小不同）→ 照常 put、`saved` 覆盖 | `tests/test_delivery_docs_storage.py::test_same_size_different_etag_is_saved_and_overwritten`、`test_different_size_content_is_saved_and_overwritten`、`test_head_metadata_mismatch_or_malformed_falls_back_to_put[length-smaller/length-bigger/etag-mismatch]` | **PASS** |
| 后端：head 缺失/无 `head_object`/抛异常（404、403 AccessDenied、RuntimeError、Timeout）/返回非 dict → 回落 put 且不记日志 | `tests/test_delivery_docs_storage.py::test_missing_key_head_404_falls_back_to_put`、`test_missing_or_non_callable_head_falls_back_to_put`、`test_head_exception_falls_back_to_put_and_is_not_logged[404-client-error/403-access-denied/runtime-error/timeout]`、`test_non_dict_head_response_falls_back_to_put[none/list/str/int]` | **PASS** |
| 后端：全部 unchanged → code None；部分 unchanged + 部分 saved → code None 且逐文档状态正确 | `tests/test_delivery_docs_storage.py::test_repeated_identical_sync_is_unchanged_without_put`、`test_repeated_sync_overwrites_the_changed_document_and_skips_the_rest`；`tests/test_delivery_sync_service.py::test_repeated_sync_reports_unchanged_with_ok_true_and_writes_changed_only` | **PASS** |
| 后端：有任一 failed 时仍 `delivery_sync_document_failed`（含其余 unchanged） | `tests/test_delivery_docs_storage.py::test_failed_write_with_unchanged_other_still_returns_document_failed`；既有 `test_put_exception_only_affects_its_document`、invalid/oversize 用例 | **PASS** |
| 后端：重复文件名/超限（文档 >1MiB、key >1023 字节）/非法 key/空内容/非法 kind 校验不被 head 绕过（不进入 head） | `tests/test_delivery_docs_storage.py::test_duplicate_filenames_fail_even_when_head_would_match`、`test_oversized_document_fails_even_when_head_would_match`、`test_validation_failures_never_reach_head[bad-filename/bad-date-dir/blank-content/bad-kind]`、`test_key_over_byte_limit_fails_without_write` | **PASS** |
| 后端：ETag 带引号/大写/无引号均可识别；畸形元数据（bool/str length、null/int ETag、缺字段）回落 put | `tests/test_delivery_docs_storage.py::test_etag_quotes_and_case_are_ignored[quoted/quoted-upper/unquoted/unquoted-upper]`、`test_head_metadata_mismatch_or_malformed_falls_back_to_put[9 参数]` | **PASS** |
| 既有重复同步用例按新语义调整；`FakeDocsClient` 可配置 head；日志用例显式走 head 回落 | `tests/test_delivery_docs_storage.py::test_repeated_sync_overwrites_the_changed_document_and_skips_the_rest`（原 `test_repeated_sync_overwrites_the_same_key` 拆分/更新）；`tests/delivery_sync_support.py::FakeDocsClient`（默认按内存对象模拟 HEAD，`head_enabled`/`head_error`/`head_response` 可配）；`tests/test_delivery_sync_logging.py::test_write_logs_never_expose_filename_key_content_bucket_or_exception_text`（`head_enabled=False` 走回落 put） | **PASS** |
| 真实 boto3：HEAD 404 → PUT（编码 path/Content-Type/UTF-8 body/无 aws-chunked） | `tests/test_delivery_docs_storage_real.py::test_real_boto3_head_miss_then_put_path_content_type_utf8_body_and_no_aws_chunked` | **PASS** |
| 真实 boto3：HEAD 返回正确 ContentLength+ETag → 只发 HEAD 不发 PUT、unchanged | `tests/test_delivery_docs_storage_real.py::test_real_boto3_head_hit_with_same_content_sends_no_put` | **PASS** |
| locale：8 语言 `deliverySync.status.duplicate`/`duplicateHint`/`duplicateCount` 存在、键集一致、占位符 `{{count}}`（无单花括号）；`server.apiError.*` 8 码不变 | `tests/test_delivery_docs_contract.py::test_every_locale_has_duplicate_status_hint_and_count_placeholder`、`test_every_locale_has_exactly_the_eight_delivery_error_codes`、`test_storage_context_text_for_not_configured_and_document_failed` | **PASS** |
| service/routes：`unchanged` 透传、`ok=true` 与 documents 状态；既有失败码断言保持 | `tests/test_delivery_sync_service.py::test_repeated_sync_reports_unchanged_with_ok_true_and_writes_changed_only`；`tests/test_delivery_sync_routes.py::test_repeated_send_returns_ok_true_with_unchanged_documents`、`test_index_includes_duplicate_result_markers`；既有 `test_results_shape_ordering_localized_errors_and_no_leaks`、`test_every_stable_code_is_mapped_to_a_localized_message` 等 | **PASS** |
| 前端 Vitest：全部 unchanged → `duplicate` 标签/样式类；部分 unchanged/空 or 缺失 documents → `success`；`duplicateCount`；duplicate 行不参与失败重试 | `static/js/modules/composables/delivery-sync.test.js::shows duplicate status and counts when every document is unchanged`、`treats a mix of unchanged and saved documents as a success`、`keeps ok responses without documents as success, not duplicate`、`counts duplicate rows and never retries them`；更新 `labels statuses and failed kinds in the user language`；TRANSLATIONS 新增 3 键 | **PASS** |
| 本 feature 全部 9 文件同一 pytest 进程 | 见下命令 1 | **306 passed / 0 failed** |
| 指定回归 8 文件同一 pytest 进程 | 见下命令 2 | **295 passed / 6 failed（均既有基线）** |
| Vitest 全部 delivery-sync 相关 | 见下命令 3 | **15 passed / 0 failed** |
| 红线 C1/C2（本轮改动） | 新增/改动测试仅用假值（`docs-test-bucket`、`oss-test.aliyuncs.com`、`fake-access-key`、`fake-secret-key` 等）；无本机绝对路径/用户名/真实地址/真实桶名/密钥；报告脱敏 | **PASS** |

### 执行命令与关键输出摘要

环境：Windows 11 + Git Bash；`<venv-python>`=主工作区 `.venv` Python 3.12.8（boto3/botocore 1.45.8、pytest 9.2.0）；Node v24.21.0；bun 1.4.3（仅用于从本机缓存离线复制 Vitest 依赖）。所有 pytest 在 `<workspace>`（分支 `feat/delivery-sync-oss`，HEAD=1bba6fa + 未提交 T05 改动）下运行，经 stdin 注入 POSIX shim（`fcntl.flock`/`os.geteuid`/`os.O_NOFOLLOW`，不落盘），`PYTHONDONTWRITEBYTECODE=1 PYTHONUTF8=1 PYTHONIOENCODING=utf-8`。

1. **本 feature 全部 9 文件（同一 pytest 进程）**：
   ```
   <venv-python> - -q -W ignore --tb=short -rf \
     tests/test_delivery_docs_storage.py tests/test_delivery_docs_storage_real.py \
     tests/test_delivery_docs_contract.py tests/test_delivery_sync_documents.py \
     tests/test_delivery_sync_service.py tests/test_delivery_sync_routes.py \
     tests/test_delivery_sync_logging.py tests/test_delivery_sync_summary_errors.py \
     tests/test_delivery_sync_title_fallback.py
   → 306 passed in 12.16s
   ```
   分文件收集数：`docs_storage` 139（原 106）、`docs_storage_real` 2（原 1）、`docs_contract` 4（原 3）、`documents` 68、`service` 18（原 17）、`routes` 57（原 55）、`logging` 10、`summary_errors` 2、`title_fallback` 6，合计 306。

2. **指定回归 8 文件（同一 pytest 进程）**：
   ```
   <venv-python> - -q -W ignore --tb=short -rf \
     tests/test_download_filename_unified.py tests/test_cov_storage_s3.py \
     tests/test_localization.py tests/test_env_config_contract.py \
     tests/test_audit_log_coverage.py tests/test_secret_env.py \
     tests/test_log_content.py tests/test_oss_import_date_dir.py
   → 6 failed, 295 passed in 23.67s
   ```
   分文件收集数：`download_filename_unified` 16、`cov_storage_s3` 58、`localization` 94（1 既有基线失败）、`env_config_contract` 10、`audit_log_coverage` 10、`secret_env` 67（5 既有环境失败）、`log_content` 17、`oss_import_date_dir` 29，合计 301。6 条失败均为已知基线（见下），与 T05 改动无关。

3. **Vitest**（未向仓库安装依赖；从本机 bun 缓存离线解析 `vitest@4.1.11` 及其 51 个依赖到仓库外临时目录 `<temp>`，临时 config 与待测文件副本放 `<temp>`，`vite` 选 7.3.6，运行后整目录已删除）：
   ```
   node <temp>/node_modules/vitest/vitest.mjs run --config <temp>/vitest.config.mjs
   → Test Files  1 passed (1)
   → Tests       15 passed (15)    Duration 688ms
   ```
   仅 `static/js/modules/composables/delivery-sync.test.js` 与 delivery-sync 相关（全仓库 `grep delivery-sync|deliverySync --include=*.test.js` 仅此 1 个文件）。

### 真实 boto3 用例证据（假 OSS endpoint，仅拦截网络层）

- 构造：`S3StorageBackend(bucket='docs-test-bucket', region='us-east-1', endpoint_url='https://oss-test.aliyuncs.com', access_key_id='fake-access-key', secret_access_key='fake-secret-key', use_path_style=False, verify_ssl=False)`；`_is_aliyun_oss_endpoint` 为 True，走与生产相同的 OSS 分支（`request_checksum_calculation='when_required'`、`virtual` addressing）。
- 拦截：`monkeypatch.setattr(URLLib3Session, 'send', fake_send)`，并将 `socket.getaddrinfo`/`socket.create_connection` 替换为抛 `AssertionError`，确保无真实 DNS/HTTP。
- HEAD 404 场景（`test_real_boto3_head_miss_then_put_path_content_type_utf8_body_and_no_aws_chunked`）：
  - 请求序列恰为 `HEAD, PUT, HEAD, PUT`；HEAD/PUT 均指向 `https://docs-test-bucket.oss-test.aliyuncs.com/recordings-docs/2026-12-24/r1-20261224T060222123456Z/<UTF-8 百分号编码中文文件名>`；中文路径已 percent-encode。
  - PUT 请求头：`Content-Type: text/markdown; charset=utf-8`；无 `x-amz-acl`；无 `Content-Encoding: aws-chunked`、无 `STREAMING-*` 的 `x-amz-content-sha256`、无 `x-amz-trailer`、无 `Transfer-Encoding: chunked`；请求体恰为文档 UTF-8 字节（非 chunk 帧）。
  - 结果：`documents == [{'kind':'transcript','status':'saved'}, {'kind':'summary','status':'saved'}]`，`code is None`。
- HEAD 命中场景（`test_real_boto3_head_hit_with_same_content_sends_no_put`）：
  - fake HEAD 按 URL 路径（编码后 key）返回已存对象的 `Content-Length` 与带引号的 MD5 `ETag`。
  - 请求序列仅 `HEAD, HEAD`（2 次），无任何 PUT；请求体均为空；结果 `['unchanged', 'unchanged']`，`code is None`。

### 已知环境/基线失败（不计入本轮回归）

| 用例 | 原因 | 归属 |
|---|---|---|
| `test_localization.py::test_no_local_file_size_formatter` | `src/api/api_v1.py:100` 既有基线问题（本轮未触碰） | 既有基线 |
| `test_secret_env.py::test_the_secrets_read_at_import_time_come_from_their_files` | 子进程 Python 无 `fcntl`（Windows；主进程 shim 不进入子进程） | 既有环境 |
| `test_secret_env.py::test_the_entrypoint_creates_the_admin_with_a_password_file_too[3 params]` | `bash -c` 在本机 MSYS 环境返回 1（空 stderr），非业务逻辑 | 既有环境 |
| `test_secret_env.py::test_a_real_start_with_a_missing_key_file_exits_without_a_traceback` | 子进程 `import src.app` 无 `fcntl` | 既有环境 |

（与上一轮/T04 基线一致；上一轮的 2 条 Windows 音频文件占用用例 `test_cov_recordings_read.py::test_audio_*` 本轮未纳入回归集合。）

### 数据形态覆盖

- **已实证**：
  - 相同内容（正确 `ContentLength` + MD5 ETag）→ 全部 unchanged、无 put、对象与键集合不变；
  - 同大小但不同 ETag、不同大小不同内容、以及强制 head 返回“ETag 匹配但长度不匹配/长度匹配但 ETag 不匹配”→ 覆盖写并 `saved`；
  - HEAD 404 / 403 AccessDenied `ClientError` / RuntimeError / Timeout / 无 `head_object` / 非可调用 / 返回非 dict / 畸形元数据（bool 或 str 的 ContentLength、`ETag: None`/int、缺字段）→ 回落 put（且不产生 delivery_docs_storage 日志）；
  - 部分 unchanged + 部分 saved（transcript unchanged、summary saved 与反向）→ code None、逐文档状态正确；部分 unchanged + failed → 仍 `delivery_sync_document_failed`；
  - 重复文件名（预置匹配对象）→ 两份均 failed、不调用 head/put；超限文档（预置 >1MiB 匹配对象）→ failed、不调用 head/put；key >1023 字节/非法 filename/date_dir/空内容/非法 kind → failed、不进入 head；
  - ETag 形式：`"md5"`、`"MD5"`、`md5`、`MD5` 均识别为 unchanged；
  - 真实 boto3 中文 key 百分号编码、OSS virtual-host URL、HEAD→PUT 序列、无 aws-chunked；HEAD 命中仅 HEAD。
- **重跑/幂等**：`test_repeated_identical_sync_is_unchanged_without_put` 与 service/routes 重复同步用例实证二次/三次同步不新增 put、不改对象、不删除；元数据基线（对象内容/键集合）未被覆盖；head 不可用时回落 put 覆盖同 key（`test_write_logs...`）。
- **命中迁移/破坏性删除/回滚演练**：**不适用**（T05 无数据迁移、无删除逻辑、无真实 OSS 写入）。
- **未实证**：真实 OSS 桶与真实网络往返；真实 OSS HEAD 403 响应（以构造 `ClientError` 覆盖）；分片上传对象（ETag 非内容 MD5）时的真实行为（按设计比较不匹配则照常 put 覆盖，未实测真实分片 ETag）；浏览器 DOM 渲染 duplicate 提示行/汇总计数（见未覆盖项）。

### FAIL 明细 / 复现步骤

- 本轮 **无新增 FAIL**、无 BLOCKED。6 条失败全部为既有 Windows/基线问题（见上表）。

### 未覆盖项

- 真实 OSS 桶/网络往返与真实 HEAD 403 `AccessDenied` 响应（按边界只拦截网络层 + 构造 ClientError）。
- 前端 UI 浏览器核对：duplicate 行提示 `data-delivery-sync-duplicate-hint`、汇总 `data-delivery-sync-duplicate-count` 仅做服务端渲染 HTML 标记存在断言（`test_index_includes_duplicate_result_markers`）与 composable 逻辑测试；未用真实浏览器核对渲染/样式/窄宽度（本轮任务范围未要求浏览器；如需视觉证据请队长另行派单）。
- 模板选择器无独立 DOM 组件测试（仓库现有 Vitest 为纯 composable/node 环境，jsdom 不计算布局）。

### notes 区（给队长）

- **无新 FAIL、无 BLOCKED**；T05 后端/前端/locale/真实 boto3 用例全部通过。未改任何生产实现；未改 `conftest.py`；未 commit/push；未做真实网络/真实 OSS 写入；测试仅用假值。
- 测试改动摘要：
  - `tests/delivery_sync_support.py`：`FakeDocsClient` 新增按内存对象模拟的 `head_object`（缺失 key 抛 404 `ClientError`，返回 `{ContentLength, ETag: "<md5>"}`），并提供 `head_enabled`/`head_error`/`head_response` 可配置开关；`put_object` 返回对应 MD5 ETag。既有无关用例（fresh backend 无对象 → HEAD 404 → PUT）仍稳定。
  - `tests/test_delivery_docs_storage.py`：原 `test_repeated_sync_overwrites_the_same_key` 按新语义拆为 `test_repeated_identical_sync_is_unchanged_without_put` 与 `test_repeated_sync_overwrites_the_changed_document_and_skips_the_rest`；新增 32 条（含参数化）覆盖同内容跳过、同大小/不同大小覆盖、head 404/403/异常/缺失/非 dict/畸形回落、ETag 引号/大小写、失败隔离、校验不被绕过。
  - `tests/test_delivery_docs_storage_real.py`：`fake_send` 按 method 响应（HEAD 404 → PUT 200），断言 HEAD/PUT 序列与既有 PUT 编码 path/Content-Type/UTF-8 body/无 aws-chunked；新增真实 boto3 HEAD 命中不 PUT 用例。
  - `tests/test_delivery_docs_contract.py`：新增 8 locale 新键一致性 + `{{count}}` 占位符（排除单花括号）断言；既有 8 个 apiError 码与存储语境断言保持不变并通过。
  - `tests/test_delivery_sync_service.py` / `tests/test_delivery_sync_routes.py`：新增 repeated sync unchanged/partial 状态与 `ok=true` 断言；routes 增加 index 模板 duplicate 标记断言；既有失败码断言保持。
  - `tests/test_delivery_sync_logging.py`：`test_write_logs_never_expose_...` 在第二次写入前设 `head_enabled=False`，确保走 head 回落 put 的失败日志路径（不再因相同内容 unchanged 跳过 put 而漏测日志）。
  - `static/js/modules/composables/delivery-sync.test.js`：TRANSLATIONS +3 键；新增 4 条用例（all unchanged → duplicate/标签/样式类/计数、混合 → success、空/缺失 documents → success、duplicate 不参与重试且计数正确），并更新状态标签/样式断言。
- 观察：`_head_object` 对任何异常（含 403 AccessDenied）都静默回落 put 且不单独记日志；测试已验证符合 T05 notes 约定。若 head 成功但 put 失败，仍按既有 `_log_exception` 记录安全字段。
- 如平台侧/用户要求页面级「请勿重复上传」提示的浏览器证据，可另行派浏览器核对任务（当前仅 Vitest + 模板标记 + 既有路由渲染）。


