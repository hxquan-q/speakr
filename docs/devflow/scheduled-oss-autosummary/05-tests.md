# 05 测试报告（scheduled-oss-autosummary · T02 验收）

## 本轮任务与范围
- 任务：**T02 票级验收（implementation 相位，非 TDD 票，只验 T02 AC，不提前验收 T03，不做整体回归）**
- 票号：T02（`03-tickets.md`：AC-1 导入部分、AC-3、AC-4、AC-10）
- 相位：`implementation`，`dispatch: {active_role: tester, ticket: T02, round: 0, task: none}`
- 测试口径：**非前端 UI 类**（无布局/样式/组件/前端交互改动；仅后台服务与 job 队列；不涉权限/可见性判断的 UI、数据保存/请求载荷/本地缓存合并、写错数据竞态的前端场景）。无浏览器核对。
- 范围：T02 验收条件（自动导入过滤/分页/最旧优先/每轮上限/24h 窗口/重试上限/手动不封顶/无管理员·无效前缀·无 S3 跳过/并发占位不重复/补摘要候选口径/管理员关·LLM 未配置跳过/每轮上限/排序/不重复排队/catch_up 四个出口收尾/计数独立提交） + T01 回归 + OSS 导入/补摘要·job_queue·processing 既有回归 + 红线 C1/C2 扫描。
- 改动边界：**只新增测试文件** `tests/test_scheduled_oss_autosummary.py`（500 行）、`tests/test_catch_up_summary.py`（386 行）与本文件；**未改任何 `src/`、`config/`、`docs/admin-guide/`、既有测试/conftest**；未 commit/push/部署；未动 STATE/QUEUE。执行用仓库外内存 POSIX shim（`<temp>/df_t02/run_pytest.py`，注入 `fcntl.flock`/`os.geteuid`/`os.O_NOFOLLOW` 后 `pytest.main`，未落盘进仓库）。

## 顶部覆盖摘要

| AC / 红线 / 风险项 | 状态 | 证据指针 |
|---|---|---|
| AC-1 自动导入：全量分页列举 | **已实证 PASS** | `test_import_lists_every_page_filters_and_imports_oldest_first`：`list_page_size=2` 下 10 对象被完整列举（跨页）并过滤 |
| AC-1 过滤口径：目录/非白名单扩展/imported/fresh importing placeholder/attempts≥上限/modified_recently/超 24h/前缀外 | **已实证 PASS** | 同上：9 类跳过对象全部未产生录音，预置台账行保持原状态/尝试次数；`_row(...) is None` 对未建账对象成立 |
| AC-1 最旧优先 + 每轮上限（`MAX_PER_RUN` 2；默认 5） | **已实证 PASS** | 同上：`called[0]` 先 20h 的 `m_old` 后 19h 的 `k_old`（key 序相反）；`test_default_cap_imports_five_oldest_per_pass` 默认 5 个取 `obj_0..4`，第二轮 2 个 |
| AC-1 `import_keys(keys, max_attempts=...)` 透传 | **已实证 PASS** | spy 断言 `called == [(keys, 3), ...]` |
| AC-1 modified_recently 下轮可导 | **已实证 PASS** | `test_modified_recently_is_imported_on_a_later_pass`：首轮 0，过稳定窗口后 1 导入 |
| AC-1 失败对象自动重试至 3 后不再自动试、手动不受限 | **已实证 PASS** | `test_failing_object_is_retried_until_the_attempt_cap_then_left_for_manual`：3 轮 `failed` attempts 1→3；第 4 轮 `import_one` 不再被调；手动 `import_keys(['...'])` 成功且 attempts=4 |
| AC-1 自动占位前再校验（claim_row max_attempts） | **已实证 PASS** | `test_claim_row_refuses_the_automatic_claim_at_the_cap_but_manual_still_wins`（attempts=3 + max_attempts=3 → `oss_import_max_attempts`；无上限手动可占；max_attempts=0 连新行也拒）；`test_only_one_recording_when_a_manual_claim_raises_the_count_mid_pass`（筛选 attempts=2 → 手动推到 3 → 自动被拒，最终 failed/3、0 录音） |
| AC-1 并发占位不重复 | **已实证 PASS**（顺序模拟 + 真实 `claim_row` 占位） | `test_a_fresh_placeholder_from_a_concurrent_import_is_skipped_not_duplicated`：另一调用持 fresh placeholder 时调度跳过（attempts 不变、0 录音）；过期后可接管（attempts 2、1 录音）。未起两线程真并行（见 notes） |
| AC-2 无管理员 / 无效前缀 / 无 S3 跳过 | **已实证 PASS** | `test_missing_admin_invalid_prefix_and_no_s3_skip_import`：`no_admin` → 0 导入 0 摘要；`oss_import_prefix_invalid`；`oss_import_not_configured` |
| AC-1 每轮上限 0 不导、`MAX_AGE_HOURS=0` 不限龄 | **已实证 PASS** | `test_zero_max_per_run_imports_nothing_and_zero_age_means_no_limit` |
| AC-1/AC-4 日志只记计数，不含 key/桶/凭据/端点 | **已实证 PASS** | `test_log_lines_carry_counts_only_no_key_bucket_or_credentials`：日志含 `Scheduled OSS import: candidates=3 imported=2 failed=0 skipped=0`，3 个 key、桶名、fake 凭据、`127.0.0.1`/endpoint 均不在日志 |
| AC-4 补摘要候选口径（空摘要/失败占位；排除基准前/非管理员/owner auto_summarization=False/attempts=3/active summarize job/转写失败/处理中/有效摘要） | **已实证 PASS** | `test_catch_up_candidates_follow_every_rule`：候选恰为 `[empty, failed]`；入队 params 精确为 `{"after_transcription": true, "catch_up": true}`；其他 8 类均未入队 |
| AC-4 管理员 `disable_auto_summarization` / LLM 未配置 / 无基准整段跳过 | **已实证 PASS** | `test_catch_up_skips_when_no_baseline_admin_disabled_or_no_text_model` |
| AC-4 分页上限 + 排序（attempts 升序、created_at 升序） | **已实证 PASS** | `test_catch_up_per_pass_cap_and_order_by_attempts_then_created_at`：上限 2 取 `a0-old, a0-new`；剩余候选 `[a1, a2]`；`test_zero_max_summaries_per_run_queues_nothing` |
| AC-4 入队前 active job 不重复排队；attempts 只计一次 | **已实证 PASS** | `test_an_active_job_blocks_a_second_queue_and_the_attempt_is_counted_once`：两轮后仅 1 job、attempts=1 |
| AC-4 catch_up 成功出口：COMPLETED、`completed_at` 原值、清 `error_message`、只重写导出+Inquire、不抽日程/不自动分享/无通知 | **已实证 PASS** | `tests/test_catch_up_summary.py::test_catch_up_success_rewrites_exports_only_and_clears_the_old_error`（真实 `queue_catch_up_summary` → `_claim` → `_process_job` → 真实 `generate_summary_only_task`，owner 已开 `extract_events=True`） |
| AC-4 catch_up LLM 未配置出口 | **已实证 PASS** | `test_catch_up_without_text_model_restores_completed_and_skips_notices`：COMPLETED、原 `completed_at`、skipped 文本、清 error、导出+Inquire、无通知 |
| AC-4 catch_up 转写太短出口 | **已实证 PASS** | `test_catch_up_short_transcript_restores_completed_and_skips_notices` |
| AC-4 catch_up 失败出口（`completed_at` 须保留原值） | **已实证 FAIL（已知，见 FAIL 记录 F1）**；其余断言 PASS | `test_catch_up_failure_keeps_completed_and_the_error_skips_finishing_and_retry`：COMPLETED ✓、失败摘要/error 文本保留 ✓、无导出/Inquire ✓、无通知 ✓、job failed 且 `retry_count=1` 不重排 ✓；**`completed_at` 断言失败**（被刷新为失败时间） |
| AC-4 计数防丢（第二条入队报错，第一条已提交计数仍在） | **已实证 PASS** | `test_a_failed_second_enqueue_keeps_the_first_committed_attempt_count`（first attempts=1 且 1 job；second attempts=1 且 0 job）；`test_enqueue_raises_for_the_first_candidate_and_its_count_is_kept`（首条入队抛错 attempts=1、0 job） |
| AC-4 LLM 持续失败连跑 5 轮总共 3 次入队/处理 | **已实证 PASS** | `test_failing_llm_five_passes_queue_and_process_at_most_three_jobs`：`summaries == [1,1,1,0,0]`、attempts=3、3 个 failed job（各 `retry_count=1`，无内部重试放大） |
| AC-4 `queue_catch_up_summary` 入队前 `is_processing` 检查（STATE 遗留小项 ②） | **已实证 FAIL（已知，见 FAIL 记录 F2）** | `test_queue_catch_up_summary_refuses_a_recording_still_processing`：PROCESSING 录音未抛 `ReprocessError`，attempts 被 +1 并入队 |
| AC-3 不使用户丢录音/状态卡死（catch_up 相关） | **已实证 PASS**（四个出口均 COMPLETED，见上；完整 AC-3 链路待整体回归） | 本票只验 catch_up 收尾状态 |
| AC-10 T02 测试点 | **已实证**（除 F1/F2 两条 FAIL） | 见上矩阵 |
| 红线 C1（凭据/环境标识不进代码/文档/日志/错误） | **已实证 PASS**（扫描范围：本 feature 改动代码 7 文件 + feature 文档 6 文件 + `docs/admin-guide/system-settings.md` 新节 + `config/env.example` 新块 + 本测试 2 文件） | 改动代码无真实地址/端口/桶名/密钥/本机路径；新日志只记计数与稳定码；测试用假 S3 `127.0.0.1` 随机端口/`fake-access-key` 为既有 `tests/oss_import_support.py` 占位；文档仅通用占位（无盘符/家目录/用户名/真实桶/域名本体） |
| 红线 C2（公开仓库文档脱敏） | **已实证 PASS** | 同上扫描：`docs/admin-guide/system-settings.md` 新节、`config/env.example` 新块、本报告均为通用表述 |
| 风险项：共享模块 `oss_import_ledger`/`oss_import`/`reprocessing`/`job_queue`/`processing`/`startup` | **已实证 PASS（既有回归）** | 下「执行命令与关键输出」 |
| 风险项：数据迁移列 `auto_summary_attempts`/`auto_speaker_named_at` | 未在本轮重复验证（T01 验收已覆盖旧库升级与迁移；本轮回归 `test_system_settings_owner`/`test_audit_log_coverage`/`test_migration` 范围外的 T01 notes 证据） | T01-notes 第 5 项 |
| 风险项：正式环境开启开关 | **未实证（运维动作，需用户同意）** | 不属本票 |

**数据形态覆盖**：
- 脏/坏数据：非白名单扩展、目录占位、前缀外对象、超 24h、modified_recently、转写失败（`ERROR_JSON:`）、非 idle 状态（`SUMMARIZING`）、有效摘要 —— 已实证（`test_import_lists...`、`test_catch_up_candidates_follow_every_rule`）。
- 台账状态：`imported` / `importing`（fresh 与过期）/ `failed`（attempts 2、3）/ 无行 / 不同 ETag —— 已实证（导入+补摘要两文件）。
- 其他用户/非管理员：非管理员录音、`auto_summarization=False` 的另一管理员 —— 已实证（补摘要排除）。
- 排除数量 vs 命中数量：导入用例断言 9 类跳过对象的台账与录音计数；补摘要断言候选恰 2 条且 8 类排除项 0 入队 —— 已实证。
- 重跑/幂等：第 2 轮只导剩余对象；重复跑补摘要不重复入队、attempts 不重复 +1；入队抛错后计数保留（重跑可再试） —— 已实证。
- 回滚/恢复演练：本票不涉数据迁移/破坏性删除（无删除操作），**不适用**（迁移列属 T01 已验）。
- 未实证：真实两线程同时抢同一对象占位（本轮用顺序模拟真实 `claim_row` 占位 + 既有 `test_oss_import_concurrency.py` 真实并发回归覆盖）；真实 S3/OSS、真实 LLM（离线，全 mock/假 S3）。

## 测试口径
- **非前端 UI 类**：T02 无前端改动；后端定时任务 + job 队列状态收尾；不涉前端权限/可见性判断、请求载荷、本地缓存合并或前端竞态。不写浏览器核对/截图。

## 用例矩阵（AC → 用例 → 结果）

### AC-1 自动导入（`tests/test_scheduled_oss_autosummary.py`）

| 用例 | 前置/步骤 | 期望 | 结果 |
|---|---|---|---|
| `test_import_lists_every_page_filters_and_imports_oldest_first` | 开总开关、`MAX_PER_RUN=2`、假 S3 `list_page_size=2`；6 个可导（2 旧+4 新）+ 9 类跳过 + 3 条预置台账行；跑 3 轮 | 第 1 轮 `called[0] == (['recording/m_old.mp3','recording/k_old.mp3'], 3)`；第 2 轮 `n_new_0, n_new_1`；第 3 轮 `n_new_2, n_new_3`；共 6 录音；3 条预置行未动；4 类未建账对象无行 | PASS |
| `test_modified_recently_is_imported_on_a_later_pass` | 5s 前修改的对象；首轮；把 `last_modified` 拨早 60s 后再跑 | 首轮 0；次轮 1，ledger `imported` | PASS |
| `test_failing_object_is_retried_until_the_attempt_cap_then_left_for_manual` | `fail_downloads` 含该 key；连跑 3 轮；第 4 轮 spy `import_one`；清失败再手动 `import_keys` | 每轮 `(failed, attempts)=1..3`；第 4 轮 `import_one` 未被调；手动成功 `imported, attempts=4`；录音数 1 | PASS |
| `test_claim_row_refuses_the_automatic_claim_at_the_cap_but_manual_still_wins` | 台账 failed attempts=3；`claim_row(max_attempts=3)`；`claim_row()` 无上限；新行 `max_attempts=0` | 自动 `(None,'oss_import_max_attempts')`、attempts 仍 3；手动占位成功 attempts=4；max_attempts=0 拒新行无行 | PASS |
| `test_a_fresh_placeholder_from_a_concurrent_import_is_skipped_not_duplicated` | 先 `claim_row` 持 fresh placeholder；跑调度；再置过期后跑 | 首轮 imported 0、行仍 importing/attempts 1、0 录音；过期后曼管 imported 1、attempts 2、1 录音 | PASS |
| `test_only_one_recording_when_a_manual_claim_raises_the_count_mid_pass` | 台账 failed attempts=2；monkeypatch `claim_row`：自动调用前先模拟手动占位失败（attempts→3 failed） | imported 0；最终 `(failed, 3)`；0 录音 | PASS |
| `test_missing_admin_invalid_prefix_and_no_s3_skip_import` | `_admin_user→None`；`prefix='recordings/sub'`；`storage.s3=None` | 分别 `skipped=no_admin`（imported 0, summaries 0）、`oss_import_prefix_invalid`、`oss_import_not_configured`；0 录音 | PASS |
| `test_zero_max_per_run_imports_nothing_and_zero_age_means_no_limit` | `MAX_PER_RUN=0` 跑；再 `MAX_PER_RUN=5, MAX_AGE_HOURS=0` + 30 天前对象 | 前者 0；后者 2 个全导（含 30 天前） | PASS |
| `test_log_lines_carry_counts_only_no_key_bucket_or_credentials` | 3 个对象、上限 2；记录 INFO 日志 | 含 `candidates=3 imported=2 failed=0 skipped=0`；3 个 key、桶名、fake 凭据、`127.0.0.1`/endpoint 均不在日志 | PASS |
| `test_default_cap_imports_five_oldest_per_pass` | 7 个对象、默认上限 5；跑两轮 | 第 1 轮 5、文件名 `obj_0..4`；第 2 轮 2；共 7 | PASS |

### AC-4 补摘要 + catch_up 收尾（`tests/test_scheduled_oss_autosummary.py` + `tests/test_catch_up_summary.py`）

| 用例 | 前置/步骤 | 期望 | 结果 |
|---|---|---|---|
| `test_catch_up_candidates_follow_every_rule` | `summary_world`（基准 2026-01-01、管理员关关、`llm_config.is_configured→True`）；建 2 合格 + 8 排除类录音；跑 `_catch_up_candidates` 与 `_run_catch_up_summary_cycle` | 候选恰 `[empty, failed]`；queued=2；params 精确 `{'after_transcription': True, 'catch_up': True}`；active job 那条仍仅 1 job | PASS |
| `test_catch_up_skips_when_no_baseline_admin_disabled_or_no_text_model` | `since=None`；`disable_auto_summarization='true'`；`llm_config.is_configured→False` | 三次均 0；spy `queue_catch_up_summary` 0 次；无 job | PASS |
| `test_catch_up_per_pass_cap_and_order_by_attempts_then_created_at` | `MAX_SUMMARIES_PER_RUN=2`；attempts/created_at 交叉 4 条 | 本轮入队 `a0_old, a0_new`；剩余候选 `[a1, a2]` | PASS |
| `test_zero_max_summaries_per_run_queues_nothing` | `MAX_SUMMARIES_PER_RUN=0` | 0 入队 | PASS |
| `test_an_active_job_blocks_a_second_queue_and_the_attempt_is_counted_once` | 同录音连跑 2 轮 | 1 个 job；attempts=1 | PASS |
| `test_catch_up_success_rewrites_exports_only_and_clears_the_old_error` | 真实 `queue_catch_up_summary` → `_claim` → `_process_job`；真实 `generate_summary_only_task`；LLM mock 返回摘要；owner `extract_events=True`；patch events/shares/export/inquire 与 4 个通知方法 + `emit_summary_result`/`emit_webhook_event` | COMPLETED；`completed_at==原值`；summary 新值；`error_message is None`；export/inquire 各 1 次；events/shares 0；全部通知 0；job completed | PASS |
| `test_catch_up_without_text_model_restores_completed_and_skips_notices` | 同上，`is_configured→False` | COMPLETED、原 `completed_at`、skipped 文本、error 清、export/inquire 1 次、无通知、job completed | PASS |
| `test_catch_up_short_transcript_restores_completed_and_skips_notices` | 同上，`transcription='hi'` | COMPLETED、原 `completed_at`、short 文本、error 清、export/inquire 1 次、无通知 | PASS |
| `test_catch_up_failure_keeps_completed_and_the_error_skips_finishing_and_retry` | 同上，LLM 抛 `Exception('Error code: 500 - server error')` | COMPLETED ✓；**`completed_at==原值` ✗（实际为失败时间）**；摘要/error 保留 ✓；export/inquire 0 ✓；无通知 ✓；job failed、`retry_count=1`、无 queued 重试 ✓ | **FAIL（F1）** |
| `test_failing_llm_five_passes_queue_and_process_at_most_three_jobs` | 基准 + 管理员关关 + `_skip_reason→None` + `_run_oss_import_cycle→0`；LLM 恒 500；跑 5 轮 `scheduled.run_cycle()`，每轮驱动 queued summarize job | `processed == [1,1,1,0,0]`；attempts=3；COMPLETED；恰 3 个 failed job 且 `retry_count=1` | PASS |
| `test_a_failed_second_enqueue_keeps_the_first_committed_attempt_count` | 2 条候选；`job_queue.enqueue` 第 2 次抛错 | queued=1、enqueue 调 2 次；first attempts=1 且有 1 job；second attempts=1 且 0 job | PASS |
| `test_enqueue_raises_for_the_first_candidate_and_its_count_is_kept` | 1 条候选；`enqueue` 第 1 次抛错 | queued=0；attempts=1 已提交；0 job | PASS |
| `test_queue_catch_up_summary_refuses_a_recording_still_processing` | 录音 `status='PROCESSING'`；调 `queue_catch_up_summary(rec, owner)` | 期望抛 `ReprocessError('recording_already_processing')` 且 attempts 仍 0 / 0 job；**实际未抛，attempts=1 并入队** | **FAIL（F2）** |
| `test_a_record_with_a_good_summary_is_not_queued` | 有效摘要录音；跑补摘要轮 | 0 入队、0 job | PASS |

### T01 回归与既有回归

| 套件 | 结果 |
|---|---|
| `tests/test_env_config_contract.py` + `tests/test_generic_speaker_labels.py` | 179 passed |
| `tests/test_startup_single_instance.py` | 6 passed, 3 failed（3 条多进程用例 Windows 子进程缺 `fcntl`，既有基线，见下） |
| `tests/test_reprocess_owner.py`、`test_reprocess_rule.py`、`test_reprocess_follow_ups.py` | 279 passed |
| `tests/test_oss_import_*.py`（ledger/service/routes/concurrency/date_dir/dates/job_delete/takeover 8 文件） | 147 passed |
| `tests/test_summary_job_after_transcript.py`、`test_finish_processing.py`、`test_gap_job_queue.py`、`test_cov_job_queue.py`、`test_empty_summary_reply.py`、`test_events_without_summary.py`、`test_cov_processing.py`、`test_recording_outcome_owner.py`、`test_recording_status_sets.py` | 284 passed |
| `tests/test_reprocessing_service.py`、`test_job_cancel.py`、`test_job_actions_paths.py`、`test_job_actions_owner.py`、`test_recording_outcome_paths.py`、`test_index_chunks_job.py`、`test_system_settings_owner.py`、`test_audit_log_coverage.py`、`test_log_content.py` | 144 passed |
| 新增 `tests/test_scheduled_oss_autosummary.py`（15 用例） | 15 passed |
| 新增 `tests/test_catch_up_summary.py`（9 用例） | 7 passed, **2 failed（F1、F2）** |

### FAIL 记录（复现步骤 + 期望 vs 实际）

**F1（high，AC-4 收尾；`completed_at` 失败路径被刷新）** — 与 STATE 12-05 遗留小项 ①、DEFERRED.md 第 2 条一致（已知项，随 T03 修；本票判 FAIL 计 round）。
- 复现：`.venv/Scripts/python.exe <shim> tests/test_catch_up_summary.py::test_catch_up_failure_keeps_completed_and_the_error_skips_finishing_and_retry -q --tb=line`
- 步骤：建 `status=COMPLETED, completed_at=2026-06-01 09:30` 的录音；`reprocessing.queue_catch_up_summary` 入队 → `_claim` → `job_queue._process_job`；`llm_config.is_configured=True`、`call_llm_completion` 抛 `Exception('Error code: 500 - server error')`。
- 期望：最终 `status=COMPLETED` 且 `completed_at == 2026-06-01 09:30`（原值）。
- 实际：`assert datetime.datetime(2026, 12, 30, 1, 26, 41, 285805) == datetime.datetime(2026, 6, 1, 9, 30)` → `test_catch_up_summary.py:231`。原因：`job_queue._run_claimed_job` 失败终态调 `mark_completed(recording, keep_error=True)`（`recording_outcome.py:61` `completed_at = completed_at or datetime.utcnow()`），`keep_error` 未传原 `completed_at`。
- 说明：其余失败出口断言（COMPLETED、摘要/error 文本保留、不跑导出/Inquire、无通知、job failed 不重试）均 PASS。

**F2（medium，AC-4 入队前校验；`queue_catch_up_summary` 缺 `is_processing`）** — 与 STATE 12-05 遗留小项 ②、DEFERRED.md 第 2 条一致（已知项，随 T03 修；本票判 FAIL 计 round）。
- 复现：`.venv/Scripts/python.exe <shim> tests/test_catch_up_summary.py::test_queue_catch_up_summary_refuses_a_recording_still_processing -q --tb=line`
- 步骤：建 `status='PROCESSING', auto_summary_attempts=0` 的录音；调 `reprocessing.queue_catch_up_summary(rec, owner)`。
- 期望：抛 `reprocessing.ReprocessError`（code `recording_already_processing`），且在计数 +1 **之前**；attempts 仍 0、无 job。
- 实际：未抛异常（`Failed: DID NOT RAISE ReprocessError`，`test_catch_up_summary.py:381`）；`auto_summary_attempts` 被 +1 并入队 1 个 summarize job。原因：`reprocessing.queue_catch_up_summary`（`src/services/reprocessing.py:413-427`）未调 `is_processing`/`_require_reprocessable`。
- 调度侧 `_catch_up_candidates` 已有 `needs_summary_condition()`（idle）过滤，因此日常定时轮不会命中处理中录音；但直接调用/竞态（筛选后录音变处理中）仍可触发，属防御缺口。02-plan 对 `queue_catch_up_summary` 的要求含「入队前校验（in-progress 拒绝）」，故按 AC 判 FAIL。

### 既有 Windows 基线失败（与本 feature 无关）
- `tests/test_startup_single_instance.py::test_three_workers_booting_together_start_each_task_exactly_once`、`::test_eight_workers_do_not_start_eight_dispatchers`、`::test_every_worker_can_still_enqueue_even_though_only_one_owns_the_queue`：子进程 `ModuleNotFoundError: No module named 'fcntl'`（主进程 shim 不进入子进程）；T01 notes 同，既有环境限制。
- 本轮未重跑 `test_localization`/`test_upgrade_path`/`test_pipeline_guards` 等其它基线（不属 T02 面）。

## 执行命令与关键输出

环境：Windows 11 + Git Bash；`<venv-python>` = `.venv/Scripts/python.exe`（Python 3.12.8，pytest 9.2.0）；<shim> = `<temp>/df_t02/run_pytest.py`（仓库外内存 POSIX shim：`fcntl.flock`/`os.geteuid`/`os.O_NOFOLLOW` 内存注入后 `pytest.main`，不落盘仓库，不改 conftest/pytest.ini）；`PYTHONUTF8=1 PYTHONIOENCODING=utf-8`。所有音频用 ffmpeg 生成的真实小 mp3（假 S3 存储 + 真实 boto3 客户端，无外网）。

```
$ <venv-python> <shim> tests/test_scheduled_oss_autosummary.py -q --tb=short -p no:warnings
15 passed in 15.53s

$ <venv-python> <shim> tests/test_catch_up_summary.py -q --tb=short -p no:warnings
2 failed, 7 passed in 7.59s
FAILED tests/test_catch_up_summary.py::test_catch_up_failure_keeps_completed_and_the_error_skips_finishing_and_retry
FAILED tests/test_catch_up_summary.py::test_queue_catch_up_summary_refuses_a_recording_still_processing

$ <venv-python> <shim> tests/test_env_config_contract.py tests/test_generic_speaker_labels.py -q --tb=line -p no:warnings
179 passed in 8.21s

$ <venv-python> <shim> tests/test_startup_single_instance.py -q --tb=no -p no:warnings
...FFF...                                                                [100%]
3 failed, 6 passed in 9.63s
FAILED tests/test_startup_single_instance.py::test_three_workers_booting_together_start_each_task_exactly_once
FAILED tests/test_startup_single_instance.py::test_eight_workers_do_not_start_eight_dispatchers
FAILED tests/test_startup_single_instance.py::test_every_worker_can_still_enqueue_even_though_only_one_owns_the_queue

$ <venv-python> <shim> tests/test_reprocess_owner.py tests/test_reprocess_rule.py tests/test_reprocess_follow_ups.py -q --tb=line -p no:warnings
279 passed in 18.24s

$ <venv-python> <shim> tests/test_oss_import_ledger.py tests/test_oss_import_service.py tests/test_oss_import_routes.py tests/test_oss_import_concurrency.py tests/test_oss_import_date_dir.py tests/test_oss_import_dates.py tests/test_oss_import_job_delete.py tests/test_oss_import_takeover.py -q --tb=line -p no:warnings
147 passed in 61.75s (0:01:01)

$ <venv-python> <shim> tests/test_summary_job_after_transcript.py tests/test_finish_processing.py tests/test_gap_job_queue.py tests/test_cov_job_queue.py tests/test_empty_summary_reply.py tests/test_events_without_summary.py tests/test_cov_processing.py tests/test_recording_outcome_owner.py tests/test_recording_status_sets.py -q --tb=line -p no:warnings
284 passed in 24.98s

$ <venv-python> <shim> tests/test_reprocessing_service.py tests/test_job_cancel.py tests/test_job_actions_paths.py tests/test_job_actions_owner.py tests/test_recording_outcome_paths.py tests/test_index_chunks_job.py tests/test_system_settings_owner.py tests/test_audit_log_coverage.py tests/test_log_content.py -q --tb=line -p no:warnings
144 passed in 27.72s
```

静态自检：
- 新测试文件物理行数：`tests/test_scheduled_oss_autosummary.py` 500 行、`tests/test_catch_up_summary.py` 386 行（≤500）；AST 控制流嵌套最大 3（`test_import_lists...` 的 with/if/for）与 3（`_run_job` 嵌套 with + lambda 不计深度），无 >3 节点（脚本校验输出 `deep: []`）。
- 未发现新测试写入/读取真实环境标识；测试数据全部随机 uuid 用户名 `cu_xxx@local.test`、假 S3 `127.0.0.1:<随机端口>`、`fake-access-key`/`fake-secret-key`、ffmpeg 合成音。
- 改动文件清单：仅 `?? tests/test_scheduled_oss_autosummary.py`、`?? tests/test_catch_up_summary.py`（`git status --short` 其余脏文件为既有，未触碰）。

## 未覆盖项（本票范围外 / 待后续）
- T03 自动说话人命名（AC-5/6/7 自动人名部分）——下一票验收。
- 整体回归（全量 AC 矩阵）——testing 相位。
- 两线程真并行导入同一对象（顺序模拟 + 既有并发回归已过；未新增真多线程用例，既有 `test_oss_import_concurrency.py` 的 slow download/placeholder takeover 已回归通过）。
- 真实 S3/OSS 与真实 LLM 行为（离线 mock/假 S3）。
- `test_env_config_contract.py` 是否要求 `oss_import_max_attempts` 文案：现状 `tests/test_env_config_contract.py` 10 用例通过，未校验 `_MESSAGES` 文案；手动 `src/api/oss_import.py` 的 `_MESSAGES` 未含该码（见 ③ 观察项，不改生产）。

## notes（给队长/用户）
1. **T02 验收结论：FAIL（2 条已知小项 F1、F2；round 计 1，回派 ② 修，随 T03 一起）**。两条均为 STATE 12-05 / DEFERRED.md 已记录的遗留小项：
   - F1：catch_up 失败出口 `completed_at` 被刷新为失败时间（`job_queue._run_claimed_job` 失败终态 `mark_completed(recording, keep_error=True)` 未带原 `completed_at`；最小改法：`mark_completed(recording, completed_at=recording.completed_at, keep_error=True)` 或仅对 catch_up/auto_summary 失败路径保留原值，请 ② 与 ④ 确认是否影响既有 `after_transcription` 失败出口语义）。
   - F2：`reprocessing.queue_catch_up_summary` 缺 `is_processing` 检查，需在计数 +1 之前抛 `ReprocessError('recording_already_processing')`（复用 `_require_reprocessable` 或 `if is_processing(recording): raise ReprocessError(...)`）。
2. 除 F1/F2 外，T02 验收条件全部实证通过（自动导入过滤/分页/最旧优先/上限/24h 窗口/重试上限/手动不封顶/无管理员·无效前缀·无 S3 跳过/并发占位/补摘要口径·管理员关·LLM 未配置·上限·排序·不重复排队/catch_up 四出口（成功/未配置/短转写/失败其余断言）/计数防丢/5 轮 3 次）；既有回归 147+284+144+279+179 全过，仅 3 条 Windows `fcntl` 基线失败。
3. 观察项（不改生产）：
   - `queue_catch_up_summary` 在 `enqueue` 抛错后 `auto_summary_attempts` 已 +1 且无 job——这是「先提交计数」设计的必然结果（AC 要求计数防丢）；下次调度 `_catch_up_candidates` 仍会命中并再试，最多 3 次后停，不会死循环，但与「入队失败不占次数」的直觉不同，建议 ④ 确认可接受。
   - `_catch_up_candidates` 用 `User.auto_summarization.isnot(False)`（NULL 视为开启），与 `_auto_summary_decision` 的 `user.auto_summarization is False` 一致。
   - `test_catch_up_summary.py` 第 2 条测试对 fresh placeholder 的 `status_of_row` 判定依赖 `importing_timeout_seconds`（600s）；测试用 `now` 差 900s 模拟过期，无时钟依赖问题。
   - `INCognito` 录音不落库（`/api/recordings/incognito` 无 DB 记录），补摘要范围天然不含，无法产出「incognito 不补」的可测 DB 状态；已在 `test_catch_up_candidates_follow_every_rule` 以「处理中/转写失败/有效摘要」覆盖相邻排除项，incognito 未单独实证（见数据形态未实证——不适用）。
4. 测试文件新增位置：`tests/test_scheduled_oss_autosummary.py`（15 用例）、`tests/test_catch_up_summary.py`（9 用例）；命名无冲突；未改 conftest/既有测试。测试依赖 ffmpeg/ffprobe（缺则 skip），与既有 `test_oss_import_*.py` 相同。
5. 环境清理：仓库外临时 shim/探测脚本 `<temp>/df_t02/` 保留至本轮结束（未入库）；无临时进程/端口残留。

---

# T03 验收 + F1/F2 复验（2026-12-30）

## 本轮任务与范围
- 任务：**T03 票级验收（`diagnostic`：implementation 相位、非 TDD 票） + T02 F1/F2 复验**；不做整体回归（整体回归在 testing 相位）。
- 票号：T03（`03-tickets.md`：自动说话人命名）+ F1/F2（上轮 T02 验收 2 条 FAIL 的复验）。
- 相位/派单：`implementation`，`dispatch: {active_role: tester, ticket: T03, round: 0, task: none}`（STATE 快照 2026-12-30 10:55 收口条）。
- 测试口径：**非前端 UI 类**——仅后台服务（自动人名模块 + 转写后钩子 + DEBUG 日志），无布局/样式/前端交互、无前端权限/可见性/载荷/缓存改动；不写浏览器核对。
- 范围：T03 验收条件（01-spec AC-5/AC-6/AC-7/AC-9（自动人名日志）/AC-10 自动人名用例；02-plan §2 全部含监工补充）+ T02 F1/F2 复验 + 既有相关回归 + 红线 C1/C2 扫描。
- 改动边界：**只新增测试**（3 个新文件）；**未改任何 `src/`/`config/`/`docs/admin-guide/`/既有测试/conftest**；未 commit/push；未动 STATE/QUEUE/03-tickets/02-plan/01-spec（05-tests 仅本文件追加）。执行用仓库外内存 POSIX shim `<temp>/df_t03_tests/run_pytest.py`（同前轮，不落盘仓库）。

## 顶部覆盖摘要（T03；未实证项单列，交 ④ 知悉）

| AC / 项 | 状态 | 证据指针 |
|---|---|---|
| AC-6 适用条件：开关关 / 基准后创建 / 无基准 / 非管理员 owner / `auto_speaker_named_at` 已设 → 跳过不写、不调 LLM | **已实证 PASS** | `tests/test_auto_speaker_naming_flow.py::test_switch_off_or_baseline_after_or_non_admin_or_marked_is_skipped`、`::test_no_baseline_skips` |
| AC-5 非分段 JSON（纯文本、对象、空列表、坏 JSON）→ 不处理、不设标记 | **已实证 PASS** | `test_auto_speaker_naming_flow.py::test_non_segmented_transcript_is_left_alone_without_marker[4 参数]` |
| AC-5 无 generic label（全是真名）→ 只写标记、不调 LLM | **已实证 PASS** | `test_auto_speaker_naming_flow.py::test_no_generic_label_only_writes_the_marker_and_never_calls_the_llm` |
| AC-5 管理员+基准后+分段 JSON → 调 `identify_speakers_from_transcript`（无候选名单）并写回；真名进转写 speaker + `participants`；不建 Speaker/SpeakerVoiceSample/SpeakerSnippet、不调 `update_speaker_usage`/`apply_speaker_names`/`update_voice_profiles`、不产生 job | **已实证 PASS** | `test_auto_speaker_naming.py::test_real_name_is_written_to_transcript_and_participants_without_side_effects` |
| AC-5 同步 `speaker_label_map`（改名后随 rename 更新） | **已实证 PASS** | `test_auto_speaker_naming.py::test_the_label_map_follows_the_rename`（含 embeddings 时 `{'SPEAKER_00':'Tom','SPEAKER_01':'发言人 2'}`） |
| AC-5/6 LLM 语义：键存在空串 → 占位名；**缺键 → 保留 `SPEAKER_xx`**；返回 `{}` / `None` → 不改名只写标记；非 JSON 输出 → 不改名（safe_json_loads 空字典）；抛异常 / 未配置 → 不改名只写标记 | **已实证 PASS** | `test_auto_speaker_naming.py::test_empty_string_gets_a_placeholder_but_a_missing_key_keeps_the_label`、`::test_empty_answer_renames_nobody_and_writes_the_marker[{} / None]`、`::test_non_json_llm_output_is_an_empty_answer`、`::test_llm_exception_and_not_configured_keep_labels_and_write_the_marker` |
| AC-5 反瞎猜门禁：名字未在原文出现 → 占位；一词一人（同名给两人 → 都占位）；与已有真名重名（忽略大小写/空白）→ 该说话人占位且已有真名不动；generic 名（如 `Speaker 1`）→ 占位 | **已实证 PASS** | `test_auto_speaker_naming.py::test_gate_failures_become_placeholders`、`::test_existing_real_name_is_not_overwritten_nor_reused` |
| 监工边界四句 + 重音名：`大家好，我叫Tom，今天开会`/`请Tom来说一下`/`我是 Tom 你好` True、`tomorrow we go` False、`Renée 到了`/`我们请renée发言` True、`Renees came` False、CJK 子串（`小张三丰` 含 `张三` True、`张四` False） | **已实证 PASS** | `test_auto_speaker_naming_flow.py::test_the_name_boundary_rule[10 参数]`（直接调 `_appears_in`） |
| AC-5 占位名：中文 `发言人 N` / 英文 `Speaker N`（按 owner 语言）；N 按 generic label 首次出现顺序 index+1；不重复、不与已有名字重名；占位名不进 `participants`、不进交付文件名人物段（`delivery_sync_documents.build_payload`） | **已实证 PASS** | `test_auto_speaker_naming.py::test_placeholders_follow_the_owner_language_and_first_appearance`、`::test_placeholders_never_clash_with_existing_names`、`::test_real_name_only_goes_to_participants_and_delivery_names` |
| AC-5 只处理一次（`auto_speaker_named_at` 设后重跑不再改名/不调 LLM）；不覆盖已有真实姓名；人工仍可 `update_speakers` 改名（占位名 → 真名，participants 更新） | **已实证 PASS** | `test_auto_speaker_naming.py::test_named_once_and_never_again`、`::test_existing_real_name_is_not_overwritten_nor_reused`、`::test_manual_update_speakers_still_renames_a_placeholder_recording` |
| 身份保护（`_still_own_row`/`_check_recording_before_commit`）：LLM 期间录音被删/复用 → 不写回旧转写与标记（改名分支、空答案/只写标记分支；mark_only 在写入前） | **已实证 PASS** | `test_auto_speaker_naming.py::test_a_deleted_or_reused_recording_is_not_written_to[rename / mark_only / empty_answer]`（`_delete_and_reuse` 用独立连接 DELETE+INSERT 同 id） |
| 异常隔离：写入失败（`record_label_names` 抛错）不外抛，回滚不改名不写标记；`auto_name_speakers` 吞一切异常（`processing.py` 钩子另有 try/except） | **已实证 PASS** | `test_auto_speaker_naming.py::test_auto_naming_never_raises_when_the_write_fails` |
| AC-9（自动人名层）DEBUG 日志：开 DEBUG 跑自动命名含 LLM 给真名 → 日志不含转写正文、LLM 原始响应、姓名映射（`quiet_speaker_logs` 生效），仅计数/字符数；非 quiet 路径（手动 `identify_speakers_from_transcript`）仍输出 raw 响应与正文 | **已实证 PASS（仅限自动人名路径）** | `test_auto_speaker_naming_flow.py::test_debug_logs_during_auto_naming_hold_no_transcript_raw_reply_or_names`、`::test_non_quiet_identification_still_logs_the_raw_response` |
| AC-9（定时流程整体）自动补摘要 catch_up / 自动导入后首次自动摘要（`after_transcription` summarize）在 DEBUG 下 `generate_summary_only_task`（约 1013–1015 行）输出 `prompt_text` 全文含转写正文/用户资料/录音笔记 | **未覆盖 / 已知缺口（非 T03 回归，留后续单独修复单）** | `test_auto_speaker_naming_flow.py::test_catch_up_summary_debug_prompt_holds_no_transcript_or_notes`（**xfail**；实测失败点：DEBUG 日志含 `大家好，我叫Tom`/`SECRET-NOTE-MARKER-123`）；监工 SPR-20261230-04 |
| AC-10 自动人名用例集合 | **已实证**（除上列未覆盖/缺口项外全部通过） | 本文件「用例矩阵」 |
| T02 F1 复验（catch_up 失败出口 `completed_at` 保留原值） | **已实证 PASS（转绿）** | `tests/test_catch_up_summary.py::test_catch_up_failure_keeps_completed_and_the_error_skips_finishing_and_retry`（9 passed） |
| T02 F2 复验（`queue_catch_up_summary` 对 PROCESSING 录音抛 `ReprocessError('recording_already_processing')` 且计数不变） | **已实证 PASS（转绿）** | `tests/test_catch_up_summary.py::test_queue_catch_up_summary_refuses_a_recording_still_processing`（9 passed） |
| 红线 C1（凭据/环境标识不进源码/测试/文档/日志） | **已实证 PASS**（扫描范围：新增测试 3 文件 + 本轮 T03 改动源码 6 文件 diff + `auto_speaker_naming.py` 全文） | 扫描命令与结果见「红线扫描」；无真实地址/端口/桶名/密钥/本机路径/用户名/转写正文/真实姓名硬编码进日志或文档；测试仅随机 `@local.test` 邮箱、`local://a.mp3`、`test-key` 占位 |
| 红线 C2（公开仓库文档脱敏） | **已实证 PASS** | 本轮未改文档；前轮 `docs/admin-guide/system-settings.md` 新节与 `config/env.example` 已扫；本报告无真实环境标识 |
| 风险项：共享模块回归（`processing`/`job_queue`/`reprocessing`/`speaker_identification`） | **已实证 PASS** | 见「回归套件」：279 + 203 + 181 + 147 + 6（单进程）全过；`test_startup_single_instance` 3 条多进程缺 `fcntl` 为既有 Windows 基线 |
| 风险项：转写钩子（`transcribe_with_connector` 内 `auto_speaker_naming` 调用）端到端 | **未实证（本轮未跑真实转写管线钩子 e2e；仅直接测模块函数）** | 代码审阅确认钩子在 `auto_speaker_labelling` 之后、`_auto_summary_decision` 之前、外层 try/except 隔离（`src/tasks/processing.py:2856-2860`）；既有 `test_auto_speaker_labelling_task_paths.py` 7 passed 回归通过（该套件 `llm_config.is_configured→False`，自动人名在开关关时跳过） |
| 风险项：`auto_speaker_naming.auto_name_speakers` 与真实 `speaker_identification` 在无请求上下文 worker 里 LLM 给真名 | **已实证 PASS** | `test_debug_logs_during_auto_naming_hold_no_transcript_raw_reply_or_names` 走真实 `identify_speakers_from_transcript` + mock `call_llm_completion`，无请求上下文完成写回；`test_non_json_llm_output`、`test_llm_exception...` 同；无 `AttributeError`（未调 `update_speaker_usage`/`apply_speaker_names`） |

**数据形态覆盖**（本轮）：
- 空/缺键/空串/非字符串 LLM 回包：`{}`、`None`、缺 `SPEAKER_01` 键、值为 `''`、非 JSON 文本 → 已实证（上表）。
- 坏/非分段转写：纯文本、JSON 对象、`[]`、损坏 JSON → 已实证。
- 同名/重名/已用名：LLM 给两说话人同名、与已有真名同名（忽略大小写/空白）、generic 名 → 已实证。
- 非管理员录音、基准前录音、已标记录音 → 已实证。
- 删除/复用（同 id 换 `created_at`）两种身份变化：改名分支、只写标记分支、空答案分支 → 已实证。
- 英/中 owner 语言（`ui_language`/`output_language`）占位名模板 → 已实证。
- 幂等/只一次：第二次调用不调 LLM 不改名 → 已实证。
- 回滚/恢复演练：不适用（本轮不涉迁移/破坏性删除；失败回滚由 `test_auto_naming_never_raises_when_the_write_fails` 与身份保护用例实证）。
- 未实证：真实 LLM（离线 mock）、真实转写管线端到端触发钩子（见上）、`_write` 在 `flush` 前被删（部分：mark_only 在 `_still_own_row` 前的删除已验；rename 分支的 `_still_own_row` 在 `flush` 之后执行，删除用例在 LLM 调用期间触发——两者都走到 `_check_recording_before_commit` 的失败路径）。

## 用例矩阵（AC → 用例 → 结果）

### T03 自动说话人命名（`tests/test_auto_speaker_naming.py`，332 行，15 个测试函数 / 22 个用例）

| 用例 | 前置/步骤 | 期望 | 结果 |
|---|---|---|---|
| `test_real_name_is_written_to_transcript_and_participants_without_side_effects` | admin owner、开关开、基准后、2 个 generic label；LLM 返回 Tom / 李四；patch `update_speaker_usage`/`apply_speaker_names`/`update_voice_profiles`/`create_speaker_snippets` | 转写 speaker `['Tom','李四','Tom']`；`participants='Tom, 李四'`；标记已设；`identify` 调用 1 次、`candidate_names=None`、`user_id=admin`；4 个 patch 均未调；0 Speaker/0 SpeakerVoiceSample/0 Snippet/0 Job | PASS |
| `test_the_label_map_follows_the_rename` | 录音带 `speaker_embeddings`；LLM 返回 `{'SPEAKER_00':'Tom','SPEAKER_01':''}` | `speaker_label_map == {'SPEAKER_00':'Tom','SPEAKER_01':'发言人 2'}` | PASS |
| `test_empty_string_gets_a_placeholder_but_a_missing_key_keeps_the_label` | LLM 仅返回 `{'SPEAKER_00': ''}`（缺 `SPEAKER_01`） | 转写 `['发言人 1','SPEAKER_01','发言人 1']`；`participants is None` | PASS |
| `test_empty_answer_renames_nobody_and_writes_the_marker[{} / None]` | LLM 返回 `{}` 或 `None` | 返回 False；标记已写；转写原 `SPEAKER_xx` 不变；participants None | PASS |
| `test_non_json_llm_output_is_an_empty_answer` | 真实 `identify_speakers_from_transcript` + mock `call_llm_completion` 返回非 JSON 文本 | 返回 False；标记已写；转写不变 | PASS |
| `test_llm_exception_and_not_configured_keep_labels_and_write_the_marker` | 真实调用路径 + `call_llm_completion` 抛 `RuntimeError`；另 `LLMNotConfiguredError` | 两次均 False；标记已写；转写不变 | PASS |
| `test_gate_failures_become_placeholders` | ① 原文含 Tom 但 LLM 给两人都 Tom（一词一人 → 都占位）；② LLM 给 `Speaker 1`（generic → 占位） | ① `['发言人 1','发言人 2','发言人 1']`；② `['发言人 1','发言人 2']`、participants None | PASS |
| `test_existing_real_name_is_not_overwritten_nor_reused` | 转写已有 `Dana`；LLM 给 `SPEAKER_01` `'Dana'`/`'  dana '`（忽略大小写空白重名）→ 占位；给 `'Tom'` → 接受 | `['Dana','发言人 1']`（Dana 不动）；`['Dana','Tom']` 且 participants `'Dana, Tom'`；`['Dana','发言人 1']` | PASS |
| `test_placeholders_follow_the_owner_language_and_first_appearance` | 3 个 generic label 全部未识别（中文 owner）→ `发言人 1/2/3`；再改 owner `ui_language='en'` → `Speaker 1/2/3` | 如上 | PASS |
| `test_placeholders_never_clash_with_existing_names` | 已有 speaker 名 `发言人 1` + generic label 未识别 | 结果 2 个名字不重复、首名为 `发言人 1`、次名以 `发言人 ` 开头 | PASS |
| `test_real_name_only_goes_to_participants_and_delivery_names` | 混合：Tom 真名 + 占位；全占位 | participants `'Tom'` 不含 `发言人`；全占位 participants None 且 `delivery_sync_documents.build_payload` 文档文件名不含 `发言人` | PASS |
| `test_named_once_and_never_again` | 首次成功改名后再调一次（LLM 返回不同名） | 第二次返回 False、LLM 未被调、转写不变 | PASS |
| `test_a_deleted_or_reused_recording_is_not_written_to[rename / mark_only / empty_answer]` | 用独立连接 DELETE+INSERT 同 id（新 `created_at`）：① LLM 期间删除；② 只写标记分支在写入前删除；③ 空答案分支 LLM 期间删除 | 新行 `transcription='new upload'`、`auto_speaker_named_at is None`；返回 False | PASS |
| `test_auto_naming_never_raises_when_the_write_fails` | patch `voice_profiles.record_label_names` 抛 `RuntimeError` | 返回 False、不抛；标记 None；转写不变 | PASS |
| `test_manual_update_speakers_still_renames_a_placeholder_recording` | 自动命名后（`['Tom','发言人 2','Tom']`）登录 admin 调 `POST /recording/<id>/update_speakers` 把 `发言人 2` → `王五` | 200；转写 `['Tom','王五','Tom']`；participants `'Tom, 王五'` | PASS |

### T03 条件 / 边界 / 日志（`tests/test_auto_speaker_naming_flow.py`，183 行，6 个测试函数 / 18 个用例，含 1 xfail）

| 用例 | 前置/步骤 | 期望 | 结果 |
|---|---|---|---|
| `test_switch_off_or_baseline_after_or_non_admin_or_marked_is_skipped` | 开关关（不写标记不调 LLM）；开关开 + 基准前 1h / 非管理员 / 已标记 | 均返回 False；前两者标记 None 且转写原样；已标记者保持原标记；LLM 0 次 | PASS |
| `test_no_baseline_skips` | 删除 `scheduled_oss_autosummary_since` | 返回 False；0 LLM 调用；标记 None | PASS |
| `test_non_segmented_transcript_is_left_alone_without_marker[4]` | 纯文本 / JSON 对象 / `[]` / 坏 JSON | 返回 False；0 LLM；标记 None；转写原样 | PASS |
| `test_no_generic_label_only_writes_the_marker_and_never_calls_the_llm` | 全部 speaker 已是真名（Dana/Kim） | 返回 False；0 LLM；标记已设；转写不变 | PASS |
| `test_the_name_boundary_rule[10]` | 四句 + 重音 + CJK 子串/边界 | 见覆盖摘要 | PASS |
| `test_catch_up_summary_debug_prompt_holds_no_transcript_or_notes` | catch_up 摘要真实 `generate_summary_only_task(catch_up=True)` + mock LLM，DEBUG 采集；录音带 `SECRET-NOTE-MARKER-123` 笔记、`summary_include_notes=True` | 期望 DEBUG 不含转写与笔记 | **XFAIL（已知缺口 SPR-20261230-04，非 T03 回归）** |
| `test_debug_logs_during_auto_naming_hold_no_transcript_raw_reply_or_names` | DEBUG 级跑自动命名（真实 `identify_speakers_from_transcript` + mock 返回含 `Tom`/`李四`） | 日志不含转写正文/原句、raw 响应、`李四`；含 `[Auto-Speaker-Naming]` 计数行 | PASS |
| `test_non_quiet_identification_still_logs_the_raw_response` | 直接调 `identify_speakers_from_transcript`（非 quiet） | DEBUG 含 raw 响应与转写句（非 quiet 行为未变） | PASS |

### 共享夹具（`tests/auto_speaker_naming_support.py`，104 行，非测试模块）

- `world` fixture：随机 `asn_a_/asn_u_@local.test` 用户（admin/plain）、`OSS_AUTO_IMPORT_SCHEDULED=true`、`scheduled_oss_autosummary_since=2026-01-01`；teardown 删除录音、ProcessingJob、Snippet、VoiceSample、Speaker、Setting、User。
- `_rec`/`_get`/`_speakers`/`_answer`/`_affect`。

## T02 F1/F2 复验

```
$ <venv-python> <shim> tests/test_catch_up_summary.py -q --tb=short -p no:warnings
9 passed in 7.27s
```
- F1（`test_catch_up_failure_keeps_completed_and_the_error_skips_finishing_and_retry`）：**转绿**。失败出口 `status=COMPLETED`、`completed_at == 2026-06-01 09:30`（原值，之前被刷新为失败时间）、摘要/error 文本保留、不跑导出/Inquire、无通知、job failed 且 `retry_count=1`。
- F2（`test_queue_catch_up_summary_refuses_a_recording_still_processing`）：**转绿**。PROCESSING 录音调 `queue_catch_up_summary` 抛 `ReprocessError`（`code='recording_already_processing'`），`auto_summary_attempts` 仍 0、0 job。

## 回归套件（本轮实际执行）

| 套件 | 命令摘要 | 结果 |
|---|---|---|
| `test_scheduled_oss_autosummary.py` + `test_catch_up_summary.py` + `test_env_config_contract.py` + `test_generic_speaker_labels.py` | 见下 | **203 passed** |
| `test_reprocess_owner.py` + `test_reprocess_rule.py` + `test_reprocess_follow_ups.py` | 见下 | **279 passed** |
| `test_oss_import_ledger.py` + `test_oss_import_service.py` + `test_oss_import_routes.py` + `test_oss_import_concurrency.py` + `test_oss_import_date_dir.py` + `test_oss_import_dates.py` + `test_oss_import_job_delete.py` + `test_oss_import_takeover.py` | 见下 | **147 passed** |
| `test_gap_job_queue.py` + `test_summary_job_after_transcript.py` + `test_cov_processing.py` + `test_log_content.py` + `test_env_config_contract.py` + `test_auto_speaker_labelling_task_paths.py` | 见下 | **181 passed** |
| `test_startup_single_instance.py`（单进程部分 `-k "not three_workers and not eight_workers and not every_worker"`） | 见下 | **6 passed**（3 条多进程 `-k` 排除；全量跑 3 failed 见「既有 Windows 基线」） |
| 新增 T03 两个测试文件 | 见下 | **37 passed, 1 xfailed**（38 用例，37 通过，1 已知缺口 xfail） |

## 拆分说明（监工 SPR-20261230-05）

原 `tests/test_auto_speaker_naming.py` 560 行超全局 ≤500 行上限；已拆为三个文件（均 ≤500，嵌套 ≤3 见 AST 检查）：
- `tests/test_auto_speaker_naming.py`：**332 行**（LLM 返回语义、门禁、占位名、只一次、身份保护、异常隔离、人工改名回归）。
- `tests/test_auto_speaker_naming_flow.py`：**183 行**（适用条件、边界表、AC-9 自动人名 DEBUG 日志、AC-9 缺口 xfail）。
- `tests/auto_speaker_naming_support.py`：**104 行**（共享 `world` fixture 与 helpers；非测试模块，测试函数 0）。
- 拆分后总用例数 38（37 passed + 1 xfailed）与拆分前 37 passed + 1 xfailed 一致；已删除两份同名 `test_manual_update_speakers_still_renames_a_placeholder_recording` 的重复（保留核心文件那份）；无 `test_*` 重名。

## 执行命令与关键输出

环境：Windows 11 + Git Bash；`<venv-python>` = `.venv/Scripts/python.exe`（Python 3.12.8，pytest 9.2.0）；`<shim>` = `<temp>/df_t03_tests/run_pytest.py`（仓库外内存 POSIX shim：`fcntl.flock`/`os.geteuid`/`os.O_NOFOLLOW` 注入后 `pytest.main`，不落盘仓库）；`PYTHONUTF8=1 PYTHONIOENCODING=utf-8`。

```
$ <venv-python> <shim> tests/test_catch_up_summary.py -q --tb=short -p no:warnings
9 passed in 7.27s

$ <venv-python> <shim> tests/test_auto_speaker_naming.py tests/test_auto_speaker_naming_flow.py -q --tb=short -p no:warnings
...................................x..                                   [100%]
37 passed, 1 xfailed in 8.60s
PYTEST_RC= 0

$ <venv-python> <shim> "tests/test_auto_speaker_naming_flow.py::test_catch_up_summary_debug_prompt_holds_no_transcript_or_notes" -q --tb=line -p no:warnings --runxfail
FAILED tests/test_auto_speaker_naming_flow.py::test_catch_up_summary_debug_prompt_holds_no_transcript_or_notes
E  ...assert '大家好，我叫Tom' not in '...Requesting ...ing 1 in 0s.'
1 failed
（失败点：DEBUG 记录含转写正文；缺口事实，见上）

$ <venv-python> <shim> tests/test_scheduled_oss_autosummary.py tests/test_catch_up_summary.py tests/test_env_config_contract.py tests/test_generic_speaker_labels.py -q --tb=line -p no:warnings
203 passed in 19.33s

$ <venv-python> <shim> tests/test_reprocess_owner.py tests/test_reprocess_rule.py tests/test_reprocess_follow_ups.py -q --tb=line -p no:warnings
279 passed in 20.95s

$ <venv-python> <shim> tests/test_oss_import_ledger.py tests/test_oss_import_service.py tests/test_oss_import_routes.py tests/test_oss_import_concurrency.py tests/test_oss_import_date_dir.py tests/test_oss_import_dates.py tests/test_oss_import_job_delete.py tests/test_oss_import_takeover.py -q --tb=line -p no:warnings
147 passed in 65.12s (0:01:05)

$ <venv-python> <shim> tests/test_gap_job_queue.py tests/test_summary_job_after_transcript.py tests/test_cov_processing.py tests/test_log_content.py tests/test_env_config_contract.py tests/test_auto_speaker_labelling_task_paths.py -q --tb=line -p no:warnings
181 passed in 21.30s

$ <venv-python> <shim> tests/test_startup_single_instance.py -q --tb=short -p no:warnings -k "not three_workers and not eight_workers and not every_worker"
6 passed, 3 deselected in 6.65s
```

### 既有 Windows 基线失败（与本 feature 无关）
- `tests/test_startup_single_instance.py` 全量：3 failed（`test_three_workers_booting_together_start_each_task_exactly_once`、`test_eight_workers_do_not_start_eight_dispatchers`、`test_every_worker_can_still_enqueue_even_though_only_one_owns_the_queue`）：子进程 `ModuleNotFoundError: No module named 'fcntl'`（主进程 shim 不进入子进程）；与前轮 T01/T02 相同。

## 红线扫描（C1/C2）

扫描命令（新测试 3 文件 + T03 改动源码 diff/全文）：
```
grep -nE "E:\\\\|C:\\\\|/Users/|孙宇|115\.|https?://|AKIA|LTAI|oss-cn|\.aliyuncs|password\s*=\s*['\"][^'\"]{6,}" tests/test_auto_speaker_naming.py tests/test_auto_speaker_naming_flow.py tests/auto_speaker_naming_support.py
grep -nE "https?://|AKIA|LTAI|oss-cn|aliyuncs|C:\\\\|/Users/" src/services/auto_speaker_naming.py src/services/speaker_identification.py src/services/job_queue.py src/services/reprocessing.py src/services/scheduled_oss_autosummary.py src/tasks/processing.py
git diff -- src/services/job_queue.py src/services/reprocessing.py src/services/speaker_identification.py src/tasks/processing.py | grep -E "^\+" | grep -nE "https?://|AKIA|LTAI|oss-cn|aliyuncs|C:\\\\|/Users/|print\("
```
结果：均为空（无真实地址/端口/桶名/密钥/本机路径/用户名）。
- 新测试仅用随机 `@local.test` 邮箱、`local://a.mp3`、`test-key` 占位、`SECRET-NOTE-MARKER-123` 合成标记；断言内容是合成的 `Tom`/`李四`/`王五`/`Renée`，非真实数据。
- T03 源码新增日志：`[Auto-Speaker-Naming] Recording %s: speakers=%d renamed=%d`、`Identification failed for recording %s: %s`（仅 id/计数/异常类名）；`speaker_identification.py` quiet 模式输出字符数/条数。无转写正文/姓名/原始响应。
- 本轮未改文档；前轮已扫管理指南与 env.example。

## FAIL 记录
- 本轮 T03 + F1/F2 复验 **无新增 FAIL**（T02 的 F1、F2 已转绿）。
- 已知缺口（不计 T03 FAIL，属后续单独修复单，监工 SPR-20261230-04）：定时流程自动摘要（catch_up / after_transcription）在 DEBUG 下 `generate_summary_only_task` 输出完整 prompt（转写正文、用户资料、录音笔记）；已用 xfail 用例记录事实。

## 遗留 / notes（给队长/用户/④）
1. **T03 验收结论：PASS**（37 passed + 1 已知缺口 xfailed；F1/F2 复验转绿 9 passed；回归 279 + 203 + 181 + 147 + 6 全过；仅 3 条既有 Windows `fcntl` 基线失败）。本轮为票级验收，未做整体回归。
2. **AC-9 两层结论**（建议写进 ④ 与后续修复单）：自动人名路径 DEBUG 已实证不含正文/姓名/原始响应（`quiet_speaker_logs`）；**整个定时流程 AC-9 未 PASS**——自动导入后首次自动摘要 / catch_up 补摘要在 DEBUG 下输出 `prompt_text` 全文含转写正文、用户资料、录音笔记（`src/tasks/processing.py` 约 1013–1015 行 `logger.debug(f"User prompt ... {prompt_text}")`，上游 850–1000 行组装 `transcript_text`/`context_section`）。不在本轮判 T03 FAIL，不改生产；已以 xfail 用例 `test_catch_up_summary_debug_prompt_holds_no_transcript_or_notes` 记录（`--runxfail` 实测失败点）。
3. **编号口径**：占位名 N 按 generic label 首次出现顺序 `index+1`（如只有一个 generic label 未识别 → `发言人 1`；两个都未识别 → `发言人 1/2`）；02-plan/监工口径一致，已实证。
4. **`speaker_identification.py` 改动（+32 净行）**：`quiet_speaker_logs()` 用 `contextvars` 仅抑制当前线程/任务；非 quiet 路径原文案与输出已回归实证未变（`test_non_quiet_identification_still_logs_the_raw_response`、`test_log_content.py` 181 passed 内）。
5. **未实证项**：转写管线 `transcribe_with_connector` 内钩子的端到端触发（本轮只直接测 `auto_name_speakers` 模块函数 + 代码审阅 + 既有 `test_auto_speaker_labelling_task_paths.py` 回归）；**`test_auto_speaker_labelling_task_paths.py` 现有用例已回归通过，但非自动人名钩子 e2e**——该文件 `llm_config.is_configured→False` 且 `OSS_AUTO_IMPORT_SCHEDULED` 默认关，不覆盖 `auto_name_speakers` 钩子（监工已确认）；真实 LLM/真实 ASR。
6. **测试拆分**：`tests/test_auto_speaker_naming.py` 332 行、`tests/test_auto_speaker_naming_flow.py` 183 行、`tests/auto_speaker_naming_support.py` 104 行（均 ≤500；AST 最大嵌套 3/2/3）。原 560 行超限已解决；总用例 38 未变。
7. 未改 STATE/QUEUE/03-tickets/02-plan/01-spec；未 commit/push；临时 shim 在仓库外 `<temp>/df_t03_tests/` 未入库。

---

# T04 验收（SPR 修复单：A 取消路径 / B 24h 窗口 / C 并发去重与计数 / D DEBUG 脱敏 / SPR-11·12；2026-12-30 +08，落盘 18:44:45+08）

**结论：FAIL（round 0，等队长收口）** — 票面 A/B/C/D 全部实证 PASS；SPR-11/SPR-12 两条回归实证 3 条 FAIL（F3 prompt_variables 被 rollback 吞掉 + 3 条既有回归连带失败；F4 手动事务锁序与自动相反；F5 手动事务 commit 前 wake_workers）；详见「顶部覆盖摘要」「FAIL 列表」。

## 本轮任务与范围
- 任务：**T04 票级验收**（implementation 相位、非 TDD 票、`dispatch: {active_role: tester, ticket: T04, round: 0, task: none}`；不是整体回归、不验 CP3）。
- 票号：T04（关联 AC-1/AC-4/AC-9/AC-10；验收条件 A/B/C/D 全部，含 SPR-20261230-07/08/09/10 补充口径）；另按监工 18:16 快照补 SPR-11（锁顺序/wake 时机）与 SPR-12（prompt_variables 被 rollback 吞掉）两条失败用例。
- 测试口径：**非前端 UI 类**（仅后端服务/job 队列/日志，无布局/样式/前端交互）。不写浏览器核对。
- 实际改动（仅测试与本文件）：新增 `tests/t04_fixes_support.py`（92 行共享 fixture/helper）、`tests/test_t04_fixes.py`（445 行，A/B/C 17 用例）、`tests/test_t04_fixes_log.py`（198 行，D 6 函数 7 用例）、`tests/test_t04_spr.py`（155 行，SPR-11/12 5 函数 5 用例）；修改 `tests/test_auto_speaker_naming_flow.py`（去 xfail，181 行）；追加本文件 T04 节。**未改任何实现文件**；未改 `tests/test_catch_up_summary.py`；未 commit/push；未动 STATE/QUEUE/04-impl notes；未触碰 `delivery-platform-sync/` 5 个 CRLF 脏文件、`.venv/`。执行用仓库外 shim `/tmp/df_t05/run_some.py`（注入 `fcntl.flock`/`os.geteuid`/`os.O_NOFOLLOW` 后 `pytest.main`，不落盘仓库）。
- 范围：A（A1–A4）/ B（2）/ C（C1–C9 含 C6b、C9b）/ D（D1–D5；D6 去 xfail）用例矩阵 + SPR-11/SPR-12 回归用例 + 受影响套件回归 + 红线 C1/C2 扫描 + 行数/嵌套检查。

## 顶部覆盖摘要（T04）

| AC / 验收项 | 状态 | 证据指针 |
|---|---|---|
| A1 queued 取消 catch_up（COMPLETED、原 completed_at、无 finish_processing/export/inquire/share/events/通知） | **已实证 PASS** | `tests/test_t04_fixes.py::test_a1_queued_catch_up_cancel_keeps_completed_at_and_runs_no_finishing` |
| A2 running 取消 catch_up + 注入 settle_recording 抛错走 `_settle_by_transcript` 回退 | **已实证 PASS**（用例 patch `job_cancel.settle_recording` 抛 `RuntimeError('boom')` 后调 `finish_canceled_job`，真走回退分支） | `::test_a2_running_catch_up_cancel_and_fallback_keep_completed_at`（20 行：`patch.object(job_cancel, 'settle_recording', side_effect=RuntimeError('boom'))` → `job_cancel.finish_canceled_job(...)` → 断言 status COMPLETED、completed_at 原值、`finish_processing` 未调、`seen` 全空；**非直接调 settle_recording**） |
| A3 running 取消 catch_up（直接 `settle_recording(ran=True)`） | **已实证 PASS** | `::test_a3_direct_settle_running_catch_up_keeps_completed_at` |
| A4 对照 after_transcription 仍 `finish_processing` | **已实证 PASS** | `::test_a4_control_after_transcription_cancel_still_runs_finish_processing` |
| B LastModified 缺失/字符串/整数：有限窗口跳过不抛错、不限龄可取且排最后；正常行为不变 | **已实证 PASS** | `::test_b_missing_and_unparseable_last_modified_are_skipped_only_with_a_finite_window`、`::test_b_normal_last_modified_behaviour_is_unchanged` |
| C1 活跃 reprocess_summary 拦 catch_up、不 +1、不改该 job | **已实证 PASS** | `::test_c1_active_reprocess_summary_blocks_catch_up_without_counting`（attempts=1 保持） |
| C2 活跃 summarize 拦 catch_up、不 +1 | **已实证 PASS**（3 种 params 参数化） | `::test_c2_active_summarize_blocks_catch_up_without_counting_or_touching_it[3]` |
| C3 手动先到：自动补摘要不入队、不改手动 job、不 +1 | **已实证 PASS** | `::test_c3_manual_first_refuses_auto_and_leaves_the_manual_job_alone` |
| C4 自动先到：手动 `queue_summary_reprocess` 抛 `ReprocessError('recording_already_processing')`、摘要/事件不被清、不新建 job | **已实证 PASS** | `::test_c4_auto_first_refuses_manual_and_clears_nothing` |
| C5 同步注入窗口（预检与清空之间自动先提交）：冲突手动被拒、摘要/事件未清 | **已实证 PASS**（patch `summary_job_slot.lock_recording`，在手动写事务取锁前另一线程跑 `queue_catch_up_summary` 提交，手动随后抛 `recording_already_processing`，summary `Original summary`、Event=1、仅 1 个 summarize job） | `::test_c5_auto_committing_between_manual_precheck_and_clearing_refuses_manual_and_keeps_the_summary` |
| C6 同/跨类型 enqueue 返回既有 job id 不新建；C6b `created_job_id` 区分新建/复用 | **已实证 PASS** | `::test_c6_same_and_cross_type_enqueue_returns_the_existing_job_and_creates_none`、`::test_c6b_created_job_id_tells_a_new_job_from_a_reused_one` |
| C7 enqueue 抛错保留 +1、前一条计数不回滚（既有两条 T02 用例回归） | **已实证 PASS** | `tests/test_catch_up_summary.py::test_enqueue_raises_for_the_first_candidate_and_its_count_is_kept`、`::test_a_failed_second_enqueue_keeps_the_first_committed_attempt_count`（套件 112 passed）+ `test_t04_fixes.py::test_c7_enqueue_error_keeps_the_count_and_the_earlier_count_is_not_rolled_back` |
| C8 跨连接：独立 SQLAlchemy 引擎并发，同录音不会同时两个活跃摘要 job | **已实证 PASS**（两 engine 对同一 SQLite 文件：A 持 recording 行写锁+插入 summarize，B 的 UPDATE 阻塞至 A commit 后读到既有 job；`len(_jobs)==1`） | `::test_c8_two_connections_cannot_both_queue_a_summary_job` |
| C9 手动同事务（restore_state/params/job id 不变；新连接读到清空 committed）；catch_up 复用既有 job 恢复旧计数 | **已实证 PASS** | `::test_c9_manual_reprocess_keeps_its_job_parameters_and_the_job_id`、`::test_c9b_catch_up_restores_the_count_when_enqueue_reuses_an_existing_job` |
| D1 catch_up 直接调用 DEBUG 无正文/笔记/姓名/标题/participants/raw reply；D2 after_transcription 同 | **已实证 PASS** | `tests/test_t04_fixes_log.py::test_d1_d2_scheduled_summary_debug_holds_no_content[catch_up / after_transcription]` |
| D3 手动摘要 DEBUG 仍保留全文与 raw reply | **已实证 PASS** | `::test_d3_manual_summary_debug_keeps_the_full_prompt_and_reply` |
| D4 异常路径（SPR-09）：provider 错误全文/traceback 定时流程不泄露；手动保留；空回复 refusal 诊断定时静默、手动保留 | **已实证 PASS** | `::test_d4_provider_error_text_and_traceback_are_quiet_in_the_scheduled_flow`、`::test_d4b_provider_error_text_and_traceback_stay_at_debug_for_a_manual_summary`、`::test_d4c_empty_reply_refusal_is_dropped_for_the_scheduled_flow_only` |
| D5 队列外层 `_process_job` 失败时外层 `log_failure` 不泄露（安静作用域覆盖任务入口→外层） | **已实证 PASS**（真实 `queue_catch_up_summary` → `_claim` → `job_queue._process_job`，mock LLM 抛含正文/笔记的错；job failed，DEBUG 无 FORBIDDEN、无 `full error text`） | `::test_d5_queue_outer_failure_log_does_not_leak_the_provider_error` |
| D6 去 xfail 并验证 PASS + 自动人名回归 | **已实证 PASS** | `tests/test_auto_speaker_naming_flow.py::test_catch_up_summary_debug_prompt_holds_no_transcript_or_notes` 已去 `@pytest.mark.xfail`（181 行）；`test_auto_speaker_naming.py` + `test_auto_speaker_naming_flow.py` 38 passed |
| SPR-12 成功路径：`queue_summary_reprocess(prompt_variables={'client':'Acme'})` 持久化且新连接可读 | **已实证 FAIL（F3，见 FAIL 记录）** | `tests/test_t04_spr.py::test_spr12_prompt_variables_are_persisted_by_the_summary_reprocess`：实际 `{'keep': 'old'}`（原值未变，新值丢） |
| SPR-12 拒绝路径：冲突被拒时原 prompt_variables 不变 | **已实证 PASS**（拒绝路径未污染原值） | `::test_spr12_a_refused_summary_reprocess_leaves_the_prompt_variables_alone` |
| SPR-11 锁顺序：手动事务与自动 enqueue 先 `_enqueue_lock` 再 DB 锁 | **已实证 FAIL（F4，见 FAIL 记录）** | `::test_spr11_the_manual_transaction_takes_the_enqueue_lock_before_the_db_lock`：事件序 `['db_lock', 'enqueue_lock', 'db_lock']`（先 DB 写锁） |
| SPR-11 唤醒时机：自动 enqueue 与手动事务均在 commit 后才 wake_workers | **部分 FAIL（F5，见 FAIL 记录）**：手动路径 FAIL（事件序 `['wake', 'commit']`）；自动 enqueue 路径 PASS | `::test_spr11_the_manual_transaction_wakes_workers_only_after_its_commit`（FAIL）；`::test_spr11_workers_are_woken_after_the_job_is_committed`（PASS） |
| 红线 C1（凭据/环境标识不进代码/测试/日志/文档） | **已实证 PASS**（扫描范围：新增测试 4 文件 + `test_auto_speaker_naming_flow.py` + T04 源码 diff/新模块） | 扫描见「红线扫描」：无真实地址/端口/桶名/密钥/本机路径/用户名（测试仅 `http://llm.test/v1` 占位、`@local.test`）；日志新增仅计数/长度/异常类名 |
| 红线 C2（公开仓库文档脱敏） | **已实证 PASS** | 本报告无真实环境标识 |
| 行数/嵌套约束 | **已实证 PASS** | 见「行数/约束检查」 |
| 风险项：SPR-12 连带回归（既有 3 用例因同一回归失败） | **已实证 FAIL（F3 的既有测试体现）** | `test_regenerate_summary_prompt.py::test_generate_summary_accepts_instructions_and_variables`、`test_summary_prompt_used.py::test_regenerate_with_a_custom_prompt_stores_it_without_the_added_instructions`、`test_sharing_boundaries.py::test_an_editors_summary_keeps_the_owners_prompt_variables` 3 failed（194 passed） |

**数据形态覆盖**（T04）：
- 不可解析 `LastModified`：None/缺键、非日期字符串、整数、正常 datetime、超 24h、稳定窗口内 → 已实证（B 两用例）。
- 活跃 job 形态：`reprocess_summary` queued、`summarize` processing（3 种 params）→ 已实证（C1/C2）。
- 跨类型/同类型既有 job 复用、`created_job_id` 新建 vs 复用 → 已实证（C6/C6b/C9b）。
- 并发/竞态：跨连接（独立 engine）写锁串行、自动在手动取锁前提交注入、手动先到/自动先到反序 → 已实证（C8/C5/C3/C4）。
- 异常/拒绝状态：`ReprocessError('recording_already_processing')`、`SummarySlotBusy` 拦截后 summary/Event 保持、prompt_variables 保持 → 已实证（C4/C5、SPR-12 拒绝路径）。
- 日志敏感数据：合成 `SECRET-*` 标记放入转写/笔记/姓名/职位/公司/标题/participants/raw reply/refusal/provider error → 定时流程全部不出现（D1/D2/D4/D4c/D5），手动全部保留（D3/D4b/D4c） → 已实证。
- 幂等/重跑：重复 catch_up 不 +1、不新建（C2 含已活跃 catch_up；既有 `test_catch_up_summary.py::test_an_active_job_blocks_a_second_queue_and_the_attempt_is_counted_once` 回归）；`enqueue` 抛错保留 +1（C7 既有用例 + 新 C7） → 已实证。
- 回滚/恢复：跨连接写锁未持锁方等待、手动冲突事务 rollback 后数据原样（C5/SPR-12 拒绝）；`_settle_by_transcript` 回退（A2） → 已实证；**未实证**：真实 PostgreSQL 行锁（本轮 SQLite WAL 文件库两 engine 模拟）。
- 未实证：真实 S3/OSS 对象列表（B 直接传对象 dict 调用 `_import_candidates`/`_import_skip`，未走 fake S3 列表页）；真实 LLM；`tests/test_t04_spr.py` 的修复后转绿（待 ② 串行修 SPR-12/SPR-11 后复验）。

**FAIL 列表**（本轮 T04，round 0，交队长收口回派 ② 串行修）：
- **F3（high，SPR-12，AC-4 回归）**：`queue_summary_reprocess` 先给 `recording.prompt_variables` 赋值（`src/services/reprocessing.py:314-320`），随后 `summary_job_slot.summary_write_transaction` 首行 `db.session.rollback()`（`src/services/summary_job_slot.py:97`）把未提交的赋值回滚丢弃 → prompt_variables 保持旧值（新值丢失），新摘要模板变量读不到。既有回归 3 条失败（见上）。复现见下。
- **F4（high，SPR-11 锁顺序）**：手动路径锁序 `db_lock → enqueue_lock → db_lock`（`summary_write_transaction` 先 `lock_recording` 再在 `enqueue` 内取 `_enqueue_lock`），自动路径为 `_enqueue_lock → db_lock`，顺序相反，跨线程/进程有死锁风险。`tests/test_t04_spr.py::test_spr11_the_manual_transaction_takes_the_enqueue_lock_before_the_db_lock`。
- **F5（medium，SPR-11 唤醒时机）**：手动路径在事务 commit 之前就调用了 `wake_workers()`（`['wake', 'commit']`），worker 可能先被唤醒后读到未提交/旧状态。`tests/test_t04_spr.py::test_spr11_the_manual_transaction_wakes_workers_only_after_its_commit`。（自动 enqueue 路径的 wake-after-commit 用例 PASS。）

**FAIL 复现步骤（期望 vs 实际）**：
- F3：
  1. `.venv/Scripts/python.exe <shim> tests/test_t04_spr.py::test_spr12_prompt_variables_are_persisted_by_the_summary_reprocess -q --tb=short`
  2. 建 admin 用户 + `Recording(status='COMPLETED', summary='Old summary', prompt_variables={'keep':'old'})`；`patch llm_config.is_configured=True`；调 `reprocessing.queue_summary_reprocess(rec, admin, custom_prompt='Mine for {{client}}', prompt_variables={'client':'Acme'})`。
  3. 期望：`db.session.get(Recording, rid).prompt_variables == {'client': 'Acme'}` 且新连接 `select prompt_variables` 含 `Acme`。
  4. 实际：`AssertionError: assert {'keep': 'old'} == {'client': 'Acme'}`（`test_t04_spr.py:42`）；raw SQL 仍 `{'keep': 'old'}`。既有回归同因：`test_regenerate_summary_prompt.py:270` `assert None == {'client': 'Acme'}`（生成摘要路径 `generate_summary`）、`test_summary_prompt_used.py:136` `assert "Mine for Acme" in ...`（实际 `Mine for `）、`test_sharing_boundaries.py:996` `{'agenda':'owner'} != {'agenda':'editor'}`。
- F4：
  1. `.venv/Scripts/python.exe <shim> tests/test_t04_spr.py::test_spr11_the_manual_transaction_takes_the_enqueue_lock_before_the_db_lock -q --tb=short`
  2. patch `job_queue._enqueue_lock` 为按 `with` 记录 `'enqueue_lock'` 的假对象、patch `summary_job_slot.lock_recording` 记录 `'db_lock'` 后调原函数；调 `queue_summary_reprocess`。
  3. 期望：事件序 `enqueue_lock` 在 `db_lock` 之前。
  4. 实际：`['db_lock', 'enqueue_lock', 'db_lock']`（`test_t04_spr.py:95`）—— `summary_write_transaction` 先取 DB 锁（line 100），之后 `job_queue.enqueue` 内才取 `_enqueue_lock`（line 1521）。
- F5：
  1. `.venv/Scripts/python.exe <shim> tests/test_t04_spr.py::test_spr11_the_manual_transaction_wakes_workers_only_after_its_commit -q --tb=short`
  2. spy `job_queue.wake_workers` 与 `db.session.commit` 记录事件序；调 `queue_summary_reprocess`。
  3. 期望：`commit` 在 `wake` 之前。
  4. 实际：`['wake', 'commit']`（`test_t04_spr.py:151` 附近）—— `enqueue` 内 `commit_job` 在事务内只 `flush`，随后立即 `wake_workers()`（`job_queue.py:1590`），外层 `summary_write_transaction` 才 commit（`summary_job_slot.py:105`）。

## 用例矩阵（T04 → 用例 → 结果）

| 验收项 | 用例（文件::函数） | 前置/步骤 | 期望 | 结果 |
|---|---|---|---|---|
| A1 | `tests/test_t04_fixes.py::test_a1_queued_catch_up_cancel_keeps_completed_at_and_runs_no_finishing` | `queue_catch_up_summary` → `job_cancel.cancel_job(jid)`；patch 收尾/通知 | 返回 `'removed'`；status COMPLETED；completed_at=2026-06-01 09:30；`finish_processing` 未调；export/inquire/shares/events/通知全空；job 删除 | PASS |
| A2（含回退） | `::test_a2_running_catch_up_cancel_and_fallback_keep_completed_at` | `_claim(jid)`；**patch `job_cancel.settle_recording` 抛 RuntimeError('boom')** → `job_cancel.finish_canceled_job(job.id, rec.id, None, job_created_at=...)` | 走 `_settle_by_transcript(this_run=False)` 回退：COMPLETED、原 completed_at、`finish_processing` 未调、收尾全空、job 删除 | PASS |
| A3 | `::test_a3_direct_settle_running_catch_up_keeps_completed_at` | 直接 `settle_recording(rec, view, ran=True)`；commit | 返回 `'kept'`；COMPLETED；原 completed_at；无 `finish_processing` | PASS |
| A4 | `::test_a4_control_after_transcription_cancel_still_runs_finish_processing` | `after_transcription` summarize job，`settle_recording(ran=True)` | 返回 `'kept'` 且 `finish_processing` 被调 | PASS |
| B | `::test_b_missing_and_unparseable_last_modified_are_skipped_only_with_a_finite_window` | `_import_candidates(objects[ok/none/str/int/old], cfg, bucket, now, cfg24 / cfg0)`；对每个 obj 调 `_import_skip`（有限/不限龄） | 24h：候选 `[ok]`，skipped=4；0（不限龄）：`[old, ok, int, none, str]`（缺失/非法排最后，元组时间为 None），skipped=0；`_import_skip` 不抛异常 | PASS |
| B | `::test_b_normal_last_modified_behaviour_is_unchanged` | fresh(5s)/new(1h)/older(10h)/too_old(30h)，24h | 候选 `[older, new]`；skipped=2 | PASS |
| C1 | `::test_c1_active_reprocess_summary_blocks_catch_up_without_counting` | 预置 reprocess_summary queued；`queue_catch_up_summary` | 返回 None；attempts 仍 1；jobs 仅原 reprocess_summary | PASS |
| C2 | `::test_c2_active_summarize_blocks_catch_up_without_counting_or_touching_it[3]` | 预置 summarize processing，params 三种；`queue_catch_up_summary` | 返回 None；attempts 仍 2；原 job id/params 不变 | PASS |
| C3 | `::test_c3_manual_first_refuses_auto_and_leaves_the_manual_job_alone` | 先 `queue_summary_reprocess` → 手动静置回摘要候选 → `_run_catch_up_summary_cycle` | queued 0；attempts 0/None；手动 job 的 id/type/status/params/restore_state 不变；仅 1 job | PASS |
| C4 | `::test_c4_auto_first_refuses_manual_and_clears_nothing` | 先 `queue_catch_up_summary`；再 `queue_summary_reprocess` | 抛 `ReprocessError` code `recording_already_processing`；summary 原值；Event=1；仅 summarize job | PASS |
| C5 | `::test_c5_auto_committing_between_manual_precheck_and_clearing_refuses_manual_and_keeps_the_summary` | patch `summary_job_slot.lock_recording`：首次进入时另起线程提交 `queue_catch_up_summary` 并 join；随后手动 `queue_summary_reprocess` | 手动抛 `recording_already_processing`；自动 jid 非 None；summary 原值；Event=1；仅 1 job | PASS |
| C6 | `::test_c6_same_and_cross_type_enqueue_returns_the_existing_job_and_creates_none` | enqueue summarize → reprocess_summary → summarize；另一录音 transcribe+summarize | 三次同 id，jobs 仅 1 个 summarize；transcribe 与 summarize 可共存（id 不同） | PASS |
| C6b | `::test_c6b_created_job_id_tells_a_new_job_from_a_reused_one` | `begin()`→enqueue 新建；`begin()`→enqueue 复用 | 第一次 `created_job_id()==jid`；第二次 `is None` 且返回既有 id | PASS |
| C7 | `::test_c7_enqueue_error_keeps_the_count_and_the_earlier_count_is_not_rolled_back` | 2 候选，第 2 次 enqueue 抛 RuntimeError | queued=1、calls=2；first attempts=1 且 1 job；second attempts=1 且 0 job | PASS |
| C8 | `::test_c8_two_connections_cannot_both_queue_a_summary_job` | 两个独立 `create_engine(uri)` + sessionmaker；A 取 recording 行写锁并 flush 插入 summarize；B 线程 UPDATE+flush+查活跃 | 0.4s 时 B 仍阻塞；A commit 后 B 完成、查到既有 job；`len(_jobs)==1` | PASS |
| C9 | `::test_c9_manual_reprocess_keeps_its_job_parameters_and_the_job_id` | `queue_summary_reprocess(custom_prompt='Focus on dates')` | job reprocess_summary；params custom_prompt/user_id 对；restore_state kind=summary、summary=Original summary；recording summary None/SUMMARIZING、Event 0；新连接 SQL 同值 | PASS |
| C9b | `::test_c9b_catch_up_restores_the_count_when_enqueue_reuses_an_existing_job` | attempts=2 + 既有 reprocess_summary queued；wrap enqueue spy；`queue_catch_up_summary` | 返回 None、enqueue 调 1 次；attempts 仍 2；仅 1 job | PASS |
| D1/D2 | `tests/test_t04_fixes_log.py::test_d1_d2_scheduled_summary_debug_holds_no_content[catch_up / after_transcription]` | 合成含 6 个 SECRET 标记的录音/用户；直接 `generate_summary_only_task(..., catch_up=True / after_transcription=True)`；caplog DEBUG | 6 标记均不出现；`"Raw LLM response for recording"`（长度行）在，`"'## Summary"`（raw reply 全文）不在 | PASS×2 |
| D3 | `::test_d3_manual_summary_debug_keeps_the_full_prompt_and_reply` | 直接调用不带参数（手动） | TRANS/NOTE/NAME 在 DEBUG；raw reply `## Manual reply marker` 在 | PASS |
| D4 | `::test_d4_provider_error_text_and_traceback_are_quiet_in_the_scheduled_flow` | catch_up=True，mock LLM 抛含 TRANS/NOTE 的 RuntimeError | 6 标记不在；`'full error text'` 不在 | PASS |
| D4b | `::test_d4b_provider_error_text_and_traceback_stay_at_debug_for_a_manual_summary` | 手动，同错误 | TRANS 在且 `'full error text'` 在 | PASS |
| D4c | `::test_d4c_empty_reply_refusal_is_dropped_for_the_scheduled_flow_only` | 真实 `llm._run_completion` + FakeClient 返回 content=None/refusal 含 SECRET；quiet 内与 quiet 外各一次 | quiet：refusal 标记与正文不在，`'Refusal present'` 计数在；非 quiet：`SECRET-REFUSAL-MARKER` 在 | PASS |
| D5 | `::test_d5_queue_outer_failure_log_does_not_leak_the_provider_error` | 真实 `queue_catch_up_summary` → `_claim` → `job_queue._process_job`，mock LLM 抛含 TRANS/NOTE 错；捕获 root/app/llm/job_queue DEBUG | 6 标记不在；`'full error text'` 不在；job status failed | PASS |
| D6 | `tests/test_auto_speaker_naming_flow.py::test_catch_up_summary_debug_prompt_holds_no_transcript_or_notes`（已去 xfail） | 原用例 | 原 xfail 现 PASS（无 XPASS 标记） | PASS |
| SPR-12 成功 | `tests/test_t04_spr.py::test_spr12_prompt_variables_are_persisted_by_the_summary_reprocess` | 见 F3 | `{'client':'Acme'}` 且新连接可读 | **FAIL（F3）** |
| SPR-12 拒绝 | `::test_spr12_a_refused_summary_reprocess_leaves_the_prompt_variables_alone` | 既有 summarize queued；手动带新 prompt_variables 被拒 | 抛 `recording_already_processing`；prompt_variables 仍 `{'keep':'old'}`；summary 原值 | PASS |
| SPR-11 锁序 | `::test_spr11_the_manual_transaction_takes_the_enqueue_lock_before_the_db_lock` | 见 F4 | `enqueue_lock` 先于 `db_lock` | **FAIL（F4）** |
| SPR-11 自动 wake | `::test_spr11_workers_are_woken_after_the_job_is_committed` | spy `wake_workers` 与 `commit_job`（commit 前 expire/re-read 判已提交）；`enqueue` | `committed` 先于 `wake` | PASS |
| SPR-11 手动 wake | `::test_spr11_the_manual_transaction_wakes_workers_only_after_its_commit` | spy `wake_workers` 与 `db.session.commit`；`queue_summary_reprocess` | `commit` 先于 `wake` | **FAIL（F5）** |

### 回归套件（本轮实际执行）

| 套件 | 结果 |
|---|---|
| `test_catch_up_summary.py` + `test_scheduled_oss_autosummary.py` + `test_job_cancel.py` + `test_summary_job_after_transcript.py` + `test_reprocess_owner.py` + `test_auto_speaker_naming.py` + `test_auto_speaker_naming_flow.py` | **112 passed**（含去 xfail 后 38 自动人名用例） |
| `test_reprocess_follow_ups.py` + `test_reprocess_rule.py` + `test_reprocessing_service.py` + `test_job_queue_race_condition.py` + `test_finish_processing.py` + `test_cov_job_queue.py` + `test_gap_job_queue.py` + `test_log_content.py` + `test_recording_status_sets.py` + `test_enqueue_pool_d564.py` | **519 passed** |
| `test_auto_speaker_naming.py` + `test_auto_speaker_naming_flow.py` + `test_auto_speaker_labelling_task_paths.py` + `test_gap_job_queue.py` + `test_summary_job_after_transcript.py` + `test_cov_processing.py` | **192 passed** |
| `test_env_config_contract.py` + `test_generic_speaker_labels.py` + `test_oss_import_ledger.py` + `test_oss_import_service.py` | **235 passed** |
| `test_startup_single_instance.py` | 6 passed, 3 failed（多进程缺 fcntl，既有 Windows 基线） |
| `test_regenerate_summary_prompt.py` + `test_summary_prompt_used.py` + `test_sharing_boundaries.py` | **194 passed, 3 failed**（均 SPR-12 导致的 prompt_variables 回归，见 F3） |
| 新增 `test_t04_fixes.py` | **19 passed** |
| 新增 `test_t04_fixes_log.py` | **7 passed** |
| 新增 `test_t04_spr.py` | **2 passed, 3 failed**（SPR-12 成功路径、SPR-11 锁序、SPR-11 手动 wake 时机） |

### 行数/约束检查（相对 c89d7fc）

| 文件 | `git diff --numstat HEAD` | 净增/行数 | 上限 | 结果 |
|---|---|---|---|---|
| `src/services/job_queue.py` | +33 −14 | 净 19 | ≤20（批 +20） | PASS（2019 行） |
| `src/tasks/processing.py` | +55 −22 | 净 33 | ≤35（批约 +35） | PASS（3572 行） |
| `src/services/reprocessing.py` | +45 −14 | 净 31（460 行） | ≤500 | PASS |
| `src/services/job_cancel.py` | +15 −2 | 净 13（400 行） | ≤500 | PASS |
| `src/utils/error_text.py` | +5 −0 | 332 行 | ≤500 | PASS |
| 新 `src/services/summary_job_slot.py` | — | 110 行 | ≤500 | PASS |
| 新 `src/services/summary_log_quiet.py` | — | 77 行 | ≤500 | PASS |
| 新 `src/services/scheduled_oss_autosummary.py` | — | 416 行 | ≤500 | PASS |
| 新 `src/services/auto_speaker_naming.py` | — | 287 行 | ≤500 | PASS |
| 新测试 `tests/test_t04_fixes.py` | — | 445 行（17 函数） | ≤500 | PASS |
| 新测试 `tests/test_t04_fixes_log.py` | — | 198 行（6 函数） | ≤500 | PASS |
| 新测试 `tests/test_t04_spr.py` | — | 155 行（5 函数） | ≤500 | PASS |
| 新 support `tests/t04_fixes_support.py` | — | 92 行（0 test） | ≤500 | PASS |
| `tests/test_auto_speaker_naming_flow.py` | 去 xfail | 181 行 | ≤500 | PASS |
| 新测试 AST 控制流嵌套 | — | 最大 3（test_t04_fixes/spr）、2（log） | ≤3 | PASS |

### 红线扫描（C1/C2）
```
grep -nE "E:\\|C:\\|/Users/|孙宇|115\.|https?://|AKIA|LTAI|oss-cn|aliyuncs|password\s*=\s*['\"][^'\"]{6,}" tests/test_t04_fixes.py tests/test_t04_fixes_log.py tests/test_t04_spr.py tests/t04_fixes_support.py tests/test_auto_speaker_naming_flow.py
→ 仅 tests/test_t04_fixes_log.py:148 `'base_url': 'http://llm.test/v1'`（占位测试域名，无外网）
grep -nE "https?://|AKIA|LTAI|oss-cn|aliyuncs|C:\\|/Users/|print\(" src/services/summary_job_slot.py src/services/summary_log_quiet.py src/services/scheduled_oss_autosummary.py src/services/job_cancel.py src/services/reprocessing.py src/utils/error_text.py
→ 为空
git diff -- src/services/job_queue.py src/services/reprocessing.py src/tasks/processing.py src/services/job_cancel.py src/utils/error_text.py | grep -E "^\+" | grep -nE "https?://|AKIA|LTAI|oss-cn|aliyuncs|C:\\|/Users/|孙宇|print\("
→ 为空
```
- 测试数据全部随机 uuid 用户 `t4a_<hex>@local.test`、`local://t.mp4`、`SECRET-*` 合成标记；无真实环境标识。
- 新日志：`summary_log_quiet` 仅打长度 `(length: N chars)`；`job_cancel` 既有 id/outcome；`scheduled_oss_autosummary` 计数与稳定码；`reprocessing` 无新敏感日志。

## 执行命令与输出（T04）

环境：Windows 11 + Git Bash；`<venv-python>` = `.venv/Scripts/python.exe`（Python 3.12）；`<shim>` = `/tmp/df_t05/run_some.py`（内存注入 `fcntl`/`os.geteuid`/`os.O_NOFOLLOW` 后 `pytest.main`，不落盘仓库）；`PYTHONUTF8=1 PYTHONIOENCODING=utf-8`。

```
$ <venv-python> <shim> tests/test_t04_fixes.py -q --tb=line -p no:warnings
19 passed in 7.78s

$ <venv-python> <shim> tests/test_t04_fixes_log.py -q --tb=line -p no:warnings
7 passed in 7.45s

$ <venv-python> <shim> tests/test_t04_spr.py -q --tb=line -p no:warnings
FAILED tests/test_t04_spr.py::test_spr12_prompt_variables_are_persisted_by_the_summary_reprocess
FAILED tests/test_t04_spr.py::test_spr11_the_manual_transaction_takes_the_enqueue_lock_before_the_db_lock
FAILED tests/test_t04_spr.py::test_spr11_the_manual_transaction_wakes_workers_only_after_its_commit
3 failed, 2 passed in 6.72s

$ <venv-python> <shim> tests/test_catch_up_summary.py tests/test_scheduled_oss_autosummary.py tests/test_job_cancel.py tests/test_summary_job_after_transcript.py tests/test_reprocess_owner.py tests/test_auto_speaker_naming.py tests/test_auto_speaker_naming_flow.py -q --tb=line -p no:warnings
112 passed in 34.84s

$ <venv-python> <shim> tests/test_reprocess_follow_ups.py tests/test_reprocess_rule.py tests/test_reprocessing_service.py tests/test_job_queue_race_condition.py tests/test_finish_processing.py tests/test_cov_job_queue.py tests/test_gap_job_queue.py tests/test_log_content.py tests/test_recording_status_sets.py tests/test_enqueue_pool_d564.py -q --tb=line -p no:warnings
519 passed in 40.35s

$ <venv-python> <shim> tests/test_auto_speaker_naming.py tests/test_auto_speaker_naming_flow.py tests/test_auto_speaker_labelling_task_paths.py tests/test_gap_job_queue.py tests/test_summary_job_after_transcript.py tests/test_cov_processing.py -q --tb=line -p no:warnings
192 passed in 19.73s

$ <venv-python> <shim> tests/test_env_config_contract.py tests/test_generic_speaker_labels.py tests/test_oss_import_ledger.py tests/test_oss_import_service.py -q --tb=line -p no:warnings
235 passed in 27.66s

$ <venv-python> <shim> tests/test_startup_single_instance.py -q --tb=no -p no:warnings
FAILED tests/test_startup_single_instance.py::test_three_workers_booting_together_start_each_task_exactly_once
FAILED tests/test_startup_single_instance.py::test_eight_workers_do_not_start_eight_dispatchers
FAILED tests/test_startup_single_instance.py::test_every_worker_can_still_enqueue_even_though_only_one_owns_the_queue
3 failed, 6 passed in 10.96s

$ <venv-python> <shim> tests/test_regenerate_summary_prompt.py tests/test_summary_prompt_used.py tests/test_sharing_boundaries.py -q --tb=line -p no:warnings
FAILED tests/test_regenerate_summary_prompt.py::test_generate_summary_accepts_instructions_and_variables
FAILED tests/test_summary_prompt_used.py::test_regenerate_with_a_custom_prompt_stores_it_without_the_added_instructions
FAILED tests/test_sharing_boundaries.py::test_an_editors_summary_keeps_the_owners_prompt_variables
3 failed, 194 passed in 41.54s
```

### 既有 Windows 基线失败（与本 feature 无关）
- `tests/test_startup_single_instance.py` 3 条多进程用例：子进程缺 `fcntl`（主进程 shim 不进入子进程），与 T01/T02/T03 相同。本轮未重跑 `test_no_local_file_size_formatter`、`test_secret_env`、`test_cov_recordings_read`、`test_page_assets`（不属 T04 面）。

## notes（T04）
1. **T04 验收结论：FAIL（round 0，等队长收口）**。A/B/C/D 票面验收条件全部实证 PASS；SPR-11/SPR-12 两条回归（监工 18:16 快照）实证 FAIL（F3/F4/F5），并连带 3 条既有回归失败（同 F3 根因）。建议回派 ② 串行修：
   - F3（high）：`queue_summary_reprocess` 的 `recording.prompt_variables = values`（`reprocessing.py:314-320`）被 `summary_write_transaction` 首行 `db.session.rollback()`（`summary_job_slot.py:97`）丢弃；把赋值挪到 `with summary_write_transaction(...)` 内（或把 rollback 移到赋值之前且不丢调用方已改的 attributes，最小改法：赋值移入事务），并补齐 `SummarySlotBusy` 分支不污染原值。复验用 `tests/test_t04_spr.py` 两条 + `test_regenerate_summary_prompt.py::test_generate_summary_accepts_instructions_and_variables`、`test_summary_prompt_used.py::test_regenerate_with_a_custom_prompt_stores_it_without_the_added_instructions`、`test_sharing_boundaries.py::test_an_editors_summary_keeps_the_owners_prompt_variables`。
   - F4（high）：`summary_write_transaction` 先取 DB 写锁（`lock_recording`）再在 `enqueue` 内取 `_enqueue_lock`，与自动 enqueue 的 `_enqueue_lock → DB 锁` 顺序相反；统一为先 `_enqueue_lock` 后 DB 锁（`summary_job_slot` 可接受 queue 的 lock 或由 `reprocessing` 持有 `job_queue._enqueue_lock` 再进事务；注意 `job_queue` 净增余量仅 1 行）。
   - F5（medium）：手动事务在 `enqueue` 内 commit 前 `wake_workers()` 已被调用（`job_queue.py:1590`），worker 可能在 commit 前被唤醒；把 wake/start 移到外层 commit 之后（`summary_job_slot.summary_write_transaction` commit 之后调用 `job_queue.wake_workers()`，或在 `enqueue_scope`/`_IN_TRANSACTION` 下延迟 wake）。
2. **A2 用例说明**：A 矩阵的「running 取消且注入 `settle_recording` 抛错走 `_settle_by_transcript` 回退」在 `tests/test_t04_fixes.py::test_a2_running_catch_up_cancel_and_fallback_keep_completed_at` 中实现：`patch.object(job_cancel, 'settle_recording', side_effect=RuntimeError('boom'))` 后调 `job_cancel.finish_canceled_job(job_id, recording_id, None, job_created_at=job.created_at)`，触发 `except` 分支 `_settle_by_transcript(recording, this_run=False)` → `restore_status('COMPLETED')` 保原 completed_at。**没有直接调 `settle_recording`**。另有 `test_a3_direct_settle_running_catch_up_keeps_completed_at` 覆盖 running 正常路径。
3. **C5 注入方式**：patch `summary_job_slot.lock_recording`，在手动写事务首次取锁前用另一线程提交自动 catch_up（join 等其提交），手动随后在 `summary_write_transaction` 内查到活跃 job → `SummarySlotBusy` → `ReprocessError('recording_already_processing')`，summary/Event 未清。与 SPR-10 要求的「预检与清空之间自动先提交」等价（新实现的预检在事务内、清空前）。
4. **C8 说明**：用两个独立 `create_engine` 指向同一 SQLite 文件（WAL）验证写锁串行；未在 PostgreSQL 实测行锁（本地无 PG 服务）。`create_engine` 为临时对象，用后 dispose。
5. **测试文件拆分**：初版 `tests/test_t04_fixes.py` 687 行超 500，按监工 18:16 快照拆为 `test_t04_fixes.py`(445，A/B/C) + `test_t04_fixes_log.py`(198，D) + `test_t04_spr.py`(155，SPR-11/12) + `t04_fixes_support.py`(92，共享 fixture)，均 ≤500、AST 嵌套 ≤3；用例数 31（19+7+5），与拆分前一致。
6. **D4c 说明**：`src/services/llm.py` 711 行未改；空回复 refusal 的 DEBUG 静默靠 `summary_log_quiet._DropLlmDetails` filter 在 quiet ContextVar 时丢弃 `src.services.llm` 的 `Refusal:`/`Tool calls:` DEBUG；`Refusal present (N characters)` WARNING 计数保留。实测 quiet 内不出现 refusal 文本、非 quiet 出现。
7. **未实证/范围**：真实 S3 列表页（B 直接传对象 dict）；真实 LLM；PostgreSQL 行锁；`test_t04_spr.py` 修后转绿待复验。
8. 未改 STATE/QUEUE/03-tickets/02-plan/01-spec/04-impl notes；未 commit/push；临时 shim 在仓库外 `/tmp/df_t05/` 未入库。

---

# T04 复验（R2 修 F3/F4/F5 + R3 修 SPR-16；2026-12-30 +08，落盘 19:52+08）

**结论：PASS（票号 T04，round=1 复验通过；不含未来整体回归/不验 CP3）** — 上轮 3 条 FAIL（F3/F4/F5）全部转绿；SPR-15、SPR-16 新增用例实证通过；全部票面测试、既有 3 条回归、受影响回归全过；红线扫描与行数约束 PASS。

## 本轮任务与范围
- 任务：**票级复验**（implementation 相位，`dispatch: {active_role: tester, ticket: T04, round: 1, task: none}`；非整体回归、不验 CP3、不提前验未来票）。
- 票号：T04（复验 F3 prompt_variables 持久化 / F4 手动事务锁序 / F5 wake 时机 + SPR-15 D564 + SPR-16 双事务交接窗口）。
- 输入：上轮 T04 验收节（FAIL F3/F4/F5）；`04-impl/T04-notes.md`「T04 修复 R2（F3/F4/F5）」「T04 修复 R3（SPR-16）」；`03-tickets.md` T04；`STATE.md` 19:23/19:29 两条收口记录。
- 测试口径：**非前端 UI 类**（后端服务/job 队列/并发，无布局/样式/前端交互、无前端权限·可见性·载荷·缓存改动）。不写浏览器核对。
- 改动边界（仅测试与本文件）：新增 `tests/test_t04_reverify.py`（239 行，5 用例）；本文件追加 T04 复验节。**未改既有测试断言、未改任何实现文件、未 commit/push、未动 STATE/QUEUE/04-impl notes/delivery-platform-sync/.venv**。执行用仓库外 shim `/tmp/df_t05/run_some.py`。

## 顶部覆盖摘要（T04 复验）

| 项 | 状态 | 证据指针 |
|---|---|---|
| F3 成功路径 prompt_variables 持久化（新连接可读 `{'client':'Acme'}`） | **已实证 PASS（转绿）** | `tests/test_t04_spr.py::test_spr12_prompt_variables_are_persisted_by_the_summary_reprocess`（31 passed 内） |
| F3 拒绝路径原值不变（`recording_already_processing`，`{'keep':'old'}`、summary 原值） | **已实证 PASS** | `::test_spr12_a_refused_summary_reprocess_leaves_the_prompt_variables_alone` |
| F4 手动事务锁序（`enqueue_lock` 先于 `db_lock`） | **已实证 PASS（转绿）** | `::test_spr11_the_manual_transaction_takes_the_enqueue_lock_before_the_db_lock` |
| F5 手动事务 wake 在 commit 后（`commit → wake`）；自动 enqueue 亦 `committed → wake` | **已实证 PASS（转绿）** | `::test_spr11_the_manual_transaction_wakes_workers_only_after_its_commit`、`::test_spr11_workers_are_woken_after_the_job_is_committed` |
| F3 补充：非 owner 编辑者合并 prompt_variables 成功持久化（`{'agenda':'editor','place':'owner','sprint':'w3'}`）+ job params.user_id 为编辑者 | **已实证 PASS** | `tests/test_t04_reverify.py::test_f3_an_editors_reprocess_merges_and_persists_the_prompt_variables` |
| F3 补充：SummarySlotBusy 拒绝时合并赋值不生效、原 prompt_variables/summary/仅 1 job | **已实证 PASS** | `::test_f3_a_refused_reprocess_leaves_merged_variables_and_summary_untouched` |
| SPR-16 双事务交接窗口：两线程各对不同录音同时手动 `queue_summary_reprocess`（真实 threading+barrier，8 轮，join 15s，每轮各自成功新建 1 个 reprocess_summary、status=SUMMARIZING） | **已实证 PASS** | `::test_spr16_two_manual_transactions_crossing_the_handover_window_do_not_deadlock`；另独立探针 60 轮无死锁（见下） |
| SPR-15 / D564：手动事务进入 `_enqueue_lock` 时 `db.session().in_transaction()` 已 True，持锁期间 `checkedout()` 不增（不再新借连接）；锁内取 DB 锁时连接数不变 | **已实证 PASS** | `::test_spr15_the_manual_transaction_holds_its_connection_before_the_enqueue_lock` |
| catch_up 绕过 `_enqueue_lock` 并发语义：catch_up 与手动 `queue_summary_reprocess` 同录音真并发（threading+barrier，6 轮）→ 每轮恰 1 个活跃摘要 job；自动先到则手动被拒（`recording_already_processing`）且 summary/prompt_variables/Event 未被清、attempts=1；手动先到则 catch_up 返回 None 或 `ReprocessError`、attempts=0、summary=None/SUMMARIZING | **已实证 PASS** | `::test_catch_up_bypassing_the_enqueue_lock_keeps_one_active_summary_job` |
| catch_up 与 catch_up 并发（探针，20 轮）：恰 1 job、attempts 0 或 1（败方撤回计数） | **已实证 PASS**（探针 `/tmp/df_t04/probe_catch_up_race_wait.py`） | 见「执行命令与输出」 |
| 计数契约（先提交计数；enqueue 抛错保留 +1；前一条计数不丢） | **已实证 PASS** | `tests/test_catch_up_summary.py` 9 passed（含 `test_enqueue_raises_for_the_first_candidate_and_its_count_is_kept`、`test_a_failed_second_enqueue_keeps_the_first_committed_attempt_count`）+ `test_t04_fixes.py::test_c7_...` |
| 既有 3 条回归（F3 连带） | **已实证 PASS（转绿）** | `test_regenerate_summary_prompt.py`、`test_summary_prompt_used.py`、`test_sharing_boundaries.py` 197 passed |
| 票面测试 test_t04_fixes(19) / fixes_log(7) / spr(5) / reverify(5) | **已实证 PASS** | 36 passed（合并运行） |
| 自动人名 2 文件（含去 xfail 后 D6） | **已实证 PASS** | `test_auto_speaker_naming.py` + `test_auto_speaker_naming_flow.py` 38 passed |
| 受影响回归套件 | **已实证 PASS** | 74 + 489 + 70 passed（见「回归套件」） |
| startup 单实例 | **6 passed, 3 failed**（3 条多进程子进程缺 `fcntl`，既有 Windows 基线，与 T01–T04 相同） | 执行输出 |
| 红线 C1（凭据/环境标识不进源码/测试/日志/文档） | **已实证 PASS** | 扫描见「红线扫描」；新测试仅 `@local.test` 邮箱、`local://` 占位、合成 `Tom/李四` 无真实标识 |
| 红线 C2（公开仓库文档脱敏） | **已实证 PASS** | 本轮未改文档；本报告无真实环境标识 |
| 行数约束 | **已实证 PASS** | 见「行数/约束检查」 |

**数据形态覆盖（T04 复验）**：
- 并发/竞态形态：两手动事务同时跨交接窗口（8 轮真实线程 + 独立探针 60 轮）、手动 vs catch_up 反序两种结果（6 轮）、catch_up vs catch_up（探针 20 轮）→ 已实证。
- 事务拒绝形态：既有 summarize 活跃时手动带新 prompt_variables 被 `SummarySlotBusy` 拒绝，原值/摘要/Event 不变 → 已实证（`test_f3_a_refused...`、`test_t04_spr.py`）。
- 非 owner 编辑者合并变量：owner 变量保留 + editor 增改 → 已实证。
- 连接/锁形态：进入 `_enqueue_lock` 前连接已持有、持锁期间 `checkedout()` 不变（D564）→ 已实证。
- 幂等/重跑：catch_up 复用既有 job 撤回计数（`test_c9b_...`、回归 36 passed 内）；前一条计数不丢（既有 T02 契约套件）→ 已实证。
- 回滚/恢复演练：不适用（本轮不涉数据迁移/破坏性删除）；拒绝事务回滚由 `SummarySlotBusy` 用例实证（摘要/变量/Event 保持）。
- 未实证：真实 PostgreSQL 行锁（本地 SQLite WAL 文件库）；真实 S3/LLM（本复验不涉及）；多进程真并行（本轮均为同进程线程；跨连接由上轮 C8 覆盖，未重跑）。

## 用例矩阵（T04 复验 → 用例 → 结果）

| 验收项 | 用例（文件::函数） | 前置/步骤 | 期望 | 结果 |
|---|---|---|---|---|
| F3 持久化 | `tests/test_t04_spr.py::test_spr12_prompt_variables_are_persisted_by_the_summary_reprocess` | `queue_summary_reprocess(custom_prompt='Mine for {{client}}', prompt_variables={'client':'Acme'})` | `prompt_variables=={'client':'Acme'}`、新连接 raw SQL 含 Acme 不含 keep、job 存在 | PASS（转绿） |
| F3 拒绝 | `::test_spr12_a_refused_summary_reprocess_leaves_the_prompt_variables_alone` | 预置 summarize queued；手动带新变量 | 抛 `recording_already_processing`；原 `{'keep':'old'}`、summary 原值 | PASS |
| F4 锁序 | `::test_spr11_the_manual_transaction_takes_the_enqueue_lock_before_the_db_lock` | Spy `_enqueue_lock` 与 `lock_recording` 记事件 | `enqueue_lock` 先于 `db_lock` | PASS（转绿） |
| F5 手动 wake | `::test_spr11_the_manual_transaction_wakes_workers_only_after_its_commit` | spy `wake_workers` 与 `db.session.commit` | `commit` 先于 `wake` | PASS（转绿） |
| F5 自动 wake | `::test_spr11_workers_are_woken_after_the_job_is_committed` | spy wake/commit（commit 前重读判已提交） | `committed` 先于 `wake` | PASS |
| SPR-16 | `tests/test_t04_reverify.py::test_spr16_two_manual_transactions_crossing_the_handover_window_do_not_deadlock` | 2 录音；8 轮：每轮 2 线程 barrier 后各调 `queue_summary_reprocess`（各自 app_context/session），join 15s；轮后清 job 并恢复录音（`expire_all` 后重读再改） | 每轮无线程存活（不死锁）、各自返回 int job id、DB 各 1 个 `reprocess_summary`、status SUMMARIZING | PASS |
| SPR-15 D564 | `::test_spr15_the_manual_transaction_holds_its_connection_before_the_enqueue_lock` | 用 Spy 替换 `_enqueue_lock` 记录进入时 `db.session().in_transaction()` 与 `db.engine.pool.checkedout()`；spy `lock_recording` 记 DB 锁时 checkedout | 进入锁时 `in_transaction() is True`、checkedout ≥1 且持锁内不增；job 1 个 | PASS |
| F3 补充 合并 | `::test_f3_an_editors_reprocess_merges_and_persists_the_prompt_variables` | owner 录音 `{'agenda':'owner','place':'owner'}` + InternalShare(can_edit=True)；编辑者 `queue_summary_reprocess(prompt_variables={'agenda':'editor','sprint':'w3'})` | 持久化 `{'agenda':'editor','place':'owner','sprint':'w3'}`；job params.user_id=编辑者 | PASS |
| F3 补充 拒绝 | `::test_f3_a_refused_reprocess_leaves_merged_variables_and_summary_untouched` | 既有 summarize queued；手动带 `{'client':'Acme'}` | 抛 `recording_already_processing`；原 `{'keep':'old'}`、summary 原值、1 job | PASS |
| catch_up 并发 | `::test_catch_up_bypassing_the_enqueue_lock_keeps_one_active_summary_job` | 6 轮：录音带 summary + prompt_variables + Event；2 线程 barrier 后一调手动、一调 `queue_catch_up_summary`，join 15s | 每轮恰 1 个活跃摘要 job；自动先到→手动 `recording_already_processing`、summary/pv/Event 未清、attempts=1；手动先到→catch_up 为 None 或 `ReprocessError`、attempts=0、summary=None、SUMMARIZING | PASS |

## 回归套件（本轮实际执行）

| 套件 | 结果 |
|---|---|
| `test_t04_reverify.py`（新，5 用例） | **5 passed**（连续 10 次重跑均 5 passed，无抖动） |
| `test_t04_reverify.py` + `test_t04_spr.py` + `test_t04_fixes.py` + `test_t04_fixes_log.py` | **36 passed** |
| `test_auto_speaker_naming.py` + `test_auto_speaker_naming_flow.py` | **38 passed**（去 xfail 后无 XPASS/xfail） |
| `test_regenerate_summary_prompt.py` + `test_summary_prompt_used.py` + `test_sharing_boundaries.py` | **197 passed**（上轮 3 failed 全转绿） |
| `test_catch_up_summary.py`（含计数契约 9 用例）+ `test_scheduled_oss_autosummary.py` + `test_job_cancel.py` + `test_summary_job_after_transcript.py` + `test_reprocess_owner.py` | **74 passed** |
| `test_reprocess_follow_ups.py` + `test_reprocess_rule.py` + `test_reprocessing_service.py` + `test_job_queue_race_condition.py` + `test_finish_processing.py` + `test_cov_job_queue.py` + `test_gap_job_queue.py` | **489 passed** |
| `test_log_content.py` + `test_enqueue_pool_d564.py` + `test_recording_status_sets.py` + `test_job_actions_owner.py` + `test_recording_outcome_owner.py` + `test_recording_changes.py` | **70 passed** |
| `test_startup_single_instance.py` | **6 passed, 3 failed**（多进程缺 `fcntl`，既有 Windows 基线） |

## 行数/约束检查（相对 c89d7fc）

| 文件 | `git diff --numstat c89d7fc` | 净增/行数 | 上限 | 结果 |
|---|---|---|---|---|
| `src/services/job_queue.py` | +32 −22 | 净 10 | ≤20（批 +20） | PASS（2010 行） |
| `src/tasks/processing.py` | +55 −22 | 净 33 | ≤35 | PASS（3572 行） |
| `src/services/reprocessing.py` | +50 −16 | 净 34（463 行） | ≤500 | PASS |
| `src/services/job_cancel.py` | +15 −2 | 净 13（400 行） | ≤500 | PASS |
| `src/utils/error_text.py` | +5 −0 | 332 行 | ≤500 | PASS |
| 新 `src/services/summary_job_slot.py` | — | 160 行 | ≤500 | PASS |
| 新 `src/services/summary_log_quiet.py` | — | 77 行 | ≤500 | PASS |
| 新 `src/services/scheduled_oss_autosummary.py` | — | 416 行 | ≤500 | PASS |
| 新测试 `tests/test_t04_reverify.py` | — | 239 行（5 函数） | ≤500 | PASS |
| 既有 `tests/test_t04_fixes.py` / `fixes_log` / `spr` / `t04_fixes_support.py` | — | 445 / 198 / 155 / 92 | ≤500 | PASS |
| 新测试 AST 控制流嵌套（`test_t04_reverify.py`） | — | 最大 3 | ≤3 | PASS |

## 红线扫描（C1/C2）
```
grep -nE "E:\\|C:\\|/Users/|孙宇|115\.|https?://|AKIA|LTAI|oss-cn|aliyuncs|password\s*=\s*['\"][^'\"]{6,}" tests/test_t04_reverify.py tests/test_t04_spr.py tests/test_t04_fixes.py tests/test_t04_fixes_log.py tests/t04_fixes_support.py
→ 仅 tests/test_t04_fixes_log.py:148 'base_url': 'http://llm.test/v1'（既有占位测试域名，无外网）
grep -nE "https?://|AKIA|LTAI|oss-cn|aliyuncs|C:\\|/Users/|孙宇|print\(" src/services/summary_job_slot.py src/services/summary_log_quiet.py src/services/scheduled_oss_autosummary.py src/services/job_cancel.py src/services/reprocessing.py src/utils/error_text.py
→ 为空
git diff c89d7fc -- src/services/job_queue.py src/services/reprocessing.py src/tasks/processing.py src/services/job_cancel.py src/utils/error_text.py | grep -E "^\+" | grep -nE "https?://|AKIA|LTAI|oss-cn|aliyuncs|C:\\|/Users/|孙宇|print\("
→ 为空
```
- 新测试数据全部随机 `t4e_<hex>@local.test` / uuid 用户、`local://` 占位、合成 `Tom/李四`；无真实环境标识。

## 执行命令与关键输出

环境：Windows 11 + Git Bash；`<venv-python>` = `.venv/Scripts/python.exe`（Python 3.12）；`<shim>` = `/tmp/df_t05/run_some.py`（内存注入 POSIX shim 后 `pytest.main`）；`PYTHONUTF8=1 PYTHONIOENCODING=utf-8`。

```
$ <venv-python> <shim> tests/test_t04_spr.py tests/test_t04_fixes.py tests/test_t04_fixes_log.py -q --tb=short -p no:warnings
31 passed in 7.70s
（上轮：3 failed, 2 passed in test_t04_spr.py → 本轮全绿）

$ <venv-python> <shim> tests/test_t04_reverify.py tests/test_t04_spr.py tests/test_t04_fixes.py tests/test_t04_fixes_log.py -q --tb=line -p no:warnings
36 passed in 8.18s

$ <venv-python> <shim> tests/test_regenerate_summary_prompt.py tests/test_summary_prompt_used.py tests/test_sharing_boundaries.py -q --tb=line -p no:warnings
197 passed in 36.57s

$ <venv-python> <shim> tests/test_auto_speaker_naming.py tests/test_auto_speaker_naming_flow.py -q --tb=line -p no:warnings
38 passed in 6.97s

$ <venv-python> <shim> tests/test_catch_up_summary.py tests/test_scheduled_oss_autosummary.py tests/test_job_cancel.py tests/test_summary_job_after_transcript.py tests/test_reprocess_owner.py -q --tb=line -p no:warnings
74 passed in 24.78s

$ <venv-python> <shim> tests/test_reprocess_follow_ups.py tests/test_reprocess_rule.py tests/test_reprocessing_service.py tests/test_job_queue_race_condition.py tests/test_finish_processing.py tests/test_cov_job_queue.py tests/test_gap_job_queue.py -q --tb=line -p no:warnings
489 passed in 23.65s

$ <venv-python> <shim> tests/test_log_content.py tests/test_enqueue_pool_d564.py tests/test_recording_status_sets.py tests/test_job_actions_owner.py tests/test_recording_outcome_owner.py tests/test_recording_changes.py -q --tb=line -p no:warnings
70 passed in 16.42s

$ <venv-python> <shim> tests/test_startup_single_instance.py -q --tb=no -p no:warnings
...FFF...  → 3 failed, 6 passed in 10.19s（3 条多进程缺 fcntl，既有基线）

$ 新文件连续 10 次重跑 tests/test_t04_reverify.py：均 5 passed（6.5–7.1s）
```

仓库外探针（`/tmp/df_t04/`，独立临时 SQLite，不入库）：
```
$ stress_r3.py（SPR-16 60 轮两线程手动事务）：rounds=60 deadlocks=0 both_ok=60 errs=[]
$ outcome_dist.py（手动 vs catch_up 40 轮）：
  ('None', 'int', 1, 0, False, False) 28   ← 手动先到：catch_up 返回 None、attempts=0（手动事务结果）
  ('int', 'tuple', 1, 1, True, True)  12   ← catch_up 先到：手动拒 recording_already_processing、原值保留、attempts=1
$ probe_catch_up_race_wait.py（catch_up vs catch_up 20 轮）：
  (('NoneType', 'int'), 1, 0) 19
  (('NoneType', 'int'), 1, 1) 1
  → 每轮 1 个 job；败方返回 None 并撤回/未计（attempts 0 或 1）
```

## FAIL 记录
- 本轮复验 **无 FAIL**；上轮 F3/F4/F5 全部转绿，SPR-15/SPR-16 新用例通过。

## notes（T04 复验，给队长/④）
1. **T04 复验结论：PASS（round T04=1 通过）**。F3/F4/F5 转绿（`test_t04_spr.py` 3 条 + 既有 3 条回归 197 passed）；SPR-15（`test_spr15_...`）、SPR-16（`test_spr16_...` 真实并发 8 轮 + 独立探针 60 轮无死锁）通过；catch_up 绕过 `_enqueue_lock` 的并发语义经真实线程 6 轮 + 40 轮分布探针实证（同录音始终恰 1 个活跃摘要 job，冲突方不破坏数据/不丢计数）；全部票面文件 36 passed、自动人名 38 passed、受影响回归 74+489+70 passed；红线扫描与行数约束均 PASS。本轮不含未来整体回归与 CP3。
2. **SPR-15 断言口径**：`test_spr15_...` 用 spy 替换 `job_queue._enqueue_lock`，在 `__enter__` 内断言 `db.session().in_transaction() is True` 且 `db.engine.pool.checkedout()` 在进入锁与 DB 锁之间不增（证明 rollback → 借连接 → 锁 → DB 写锁）。未建小池（避免改全局 pool 影响共享测试 DB）。
3. **SPR-16 用例自查修正**：首版用例在轮后只 delete job、未在写前重读录音，旧会话把已提交的 `SUMMARIZING` 沿用导致下轮被 `recording_already_processing` 拒（测试自身清理 bug，非实现问题）；改为 `expire_all` 重读再恢复 `summary/status` 后 10 次重跑稳定 5 passed。
4. **catch_up 旁路 `_enqueue_lock`（`enqueue_lock(..., params)` 对 `params.get('catch_up')` 返回 `nullcontext()`）**：本轮实测同录音手动 vs catch_up 不会同时产生两个活跃摘要 job（DB 行写锁串行），手动先到时 catch_up 返回 None 并撤回计数（或 `ReprocessError` 未计），自动先到时手动在事务内被 `SummarySlotBusy` 拒且摘要/变量/Event 未被清。该旁路语义目前满足「最多一个活跃摘要 job」与「未新建不 +1」，但需 ④ 知悉：catch_up 的查-插不持进程内 `_enqueue_lock`，跨进程互斥完全依赖 DB 行写锁（SQLite 写锁/PostgreSQL 行锁），真实 PostgreSQL 未在本轮实测。
5. **观察（非 FAIL，交 ④ 判断）**：并发探针显示手动先到时 `catch_up` 的 `ReprocessError('recording_already_processing')` 出现在 `is_processing` 预检（录音被手动事务设为 `SUMMARIZING` 后）；若预检通过后手动才提交，则 catch_up 走 enqueue 复用既有 job → `created_job_id() != job_id` → 返回 None + 撤回计数。两种结果均符合票面 C ③ 与队长裁决，建议 ④ 在整体回归时保留该用例。
6. **未重跑项**：`test_startup_single_instance.py` 3 条多进程用例（Windows 缺 `fcntl`，既有基线）；`test_localization`/`test_upgrade_path`/`test_page_assets` 等与本票无关的套件（留 testing 整体回归）；真实 PostgreSQL 行锁、真实 S3/LLM。
7. 未改 STATE/QUEUE/03-tickets/04-impl notes；未 commit/push；临时探针与 shim 均在仓库外 `/tmp/df_t04/`、`/tmp/df_t05/`，未入库。

---

# 整体回归（testing 相位；2026-12-30 +08，落盘 20:45+08）

**结论：PASS（testing 相位整体回归通过；无新增 FAIL/BLOCKED）** — AC-1..10 全部已实证；主演示路径 run_cycle 端到端（假 S3 → 导入 → 转写入队/转写 → 自动人名 → 摘要 job → COMPLETED）真实执行通过；数据形态全部实证；红线 C1/C2 扫描 PASS；行数/嵌套约束 PASS；关键既有回归 8 批 2336 passed / 1 skipped（+ feature 全套 106 = 2442 passed），仅 12 条既有 Windows/环境基线失败（见「既有基线失败」）。

## 本轮任务与范围
- 任务：**整体回归**（testing 相位；`dispatch: {active_role: tester, ticket: T04, round: 0, task: none}`；全部 AC-1..10 + 红线 C1/C2 + 数据形态 + 主演示路径 happy path + 关键既有回归；不是单票验收、不验 CP3）。
- 输入：`01-spec.md`（AC-1..10）、`docs/devflow/CONSTRAINTS.md`（C1/C2）、`02-plan.md`、`03-tickets.md`（T01-T04）、既有 05-tests.md（T02/T03/T04/T04 复验节）、`04-impl/T01..T04-notes.md`、`DEFERRED.md`。
- 测试口径：**非前端 UI 类**（无前端布局/样式/组件/交互改动；仅后台定时任务、job 队列、日志、既有说话人改名接口；无浏览器核对）。
- 范围：AC-1..10 逐条覆盖矩阵（跨票组合 T01→T02→T03→T04）、主演示路径 run_cycle 端到端（假 S3 → 导入 → 入队转写 → 摘要 job → 自动人名，离线 mock）、数据形态（软删行/状态集合/重跑幂等/非管理员/被跳过对象/共享槽/迁移旧库升级）、红线 C1/C2 扫描、行数/嵌套约束（`git diff --numstat c89d7fc`）、关键既有回归。
- 改动边界：仅新增测试文件 `tests/test_overall_regression.py`（496 行，4 用例）、`tests/test_overall_regression_config.py`（138 行，4 用例）与本文件追加；**未改任何实现文件、未改既有测试断言、未 commit/push、未动 STATE/04-impl notes/delivery-platform-sync/.venv**。执行用仓库外 shim `/tmp/df_t05/run_some.py`。

## 顶部覆盖摘要（整体回归）

| AC / 红线 / 风险项 | 状态 | 证据指针 |
|---|---|---|
| AC-1 自动导入（全量分页、过滤、最旧优先、每轮上限、24h 窗口含 LastModified 缺失/非法、失败重试至 3 上限、手动不受限、claim_row max_attempts、并发占位、无管理员/无效前缀/无 S3） | **已实证 PASS** | T02 节 10 用例（`test_scheduled_oss_autosummary.py`）；T04 复验 B 两用例（`test_t04_fixes.py::test_b_*`）；本轮 `test_overall_regression.py::test_main_path_...`（真实假 S3 走 run_cycle 导入 1 个对象） |
| AC-2 无管理员/未配置/并发跳过、单轮异常隔离、日志只记一次 | **已实证 PASS** | T02 节 `test_missing_admin_invalid_prefix_and_no_s3_skip_import`、`test_a_fresh_placeholder_from_a_concurrent_import_is_skipped_not_duplicated`；本轮 `test_overall_regression_config.py::test_switch_off_is_a_no_op_and_writes_no_baseline`、`test_baseline_is_written_on_first_pass_and_kept_thereafter`（skipped 原因、基准写入/不覆盖）；自动导入异常隔离 T01-notes 第 9/10 项（冒烟）+ `run_cycle` 内部 try/except（有代码审阅；既有套件覆盖 trim 类异常不杀线程） |
| AC-3 导入后自动转写/摘要链路；不丢录音/不卡死；交付平台仍手动 | **已实证 PASS** | **本轮主演示路径** `test_overall_regression.py::test_main_path_import_transcribe_name_and_summarize_in_one_cycle`：run_cycle 导入 → transcribe job 真实 `_claim_next_job`+`_process_job`（mock 连接器与 LLM）→ SUMMARIZING + 自动人名 `['Tom','发言人 2']`、participants='Tom'、`auto_speaker_named_at` 已设 → summarize job 完成 COMPLETED + 摘要写入、error_message 清；无 delivery 任务；`test_summary_job_after_transcript.py` 既有回归（transcribe→summarize 交接/失败/取消/重试） |
| AC-4 补缺失摘要（候选口径、管理员关/LLM 未配置跳过、每轮上限、排序、不重复排队、单条 3 次上限、不内部重试、4 出口收尾、取消 3 路径、并发槽跨类型去重、计数与入队同进退、SPR-12 prompt_variables） | **已实证 PASS** | T02 节 `test_catch_up_*`（9 用例，`test_catch_up_summary.py` 9 passed）；T04 验收/复验节 A1-A4、B、C1-C9b、SPR-11/12、SPR-15/16（`test_t04_fixes.py` 19 + `test_t04_spr.py` 5 + `test_t04_reverify.py` 5 全过）；本轮 `test_overall_regression.py::test_t04_slot_keeps_one_active_summary_job_across_manual_and_catch_up`（T04 后手动先到/自动先到交叉） |
| AC-5/6 自动说话人命名（门禁、占位名、不建档/不训声纹、失败保留、只一次、非管理员/基准前/开关关跳过、人工仍可改名、DEBUG 日志、身份保护） | **已实证 PASS** | T03 节 `test_auto_speaker_naming.py`（22 用例）+ `test_auto_speaker_naming_flow.py`（18 用例，含去 xfail 的 AC-9 用例）共 38 passed；本轮 `test_main_path_...` 在真实转写管线钩子里命名成功；`test_whole_scheduled_flow_debug_logs_hold_no_content` 覆盖自动人名 DEBUG 无姓名 |
| AC-7 基准只对以后（SystemSetting `scheduled_oss_autosummary_since` 首次写入、只写一次、缺失不处理） | **已实证 PASS** | 本轮 `test_overall_regression_config.py::test_baseline_is_written_on_first_pass_and_kept_thereafter`（缺失→写入→再跑不覆盖），`test_switch_off_is_a_no_op_and_writes_no_baseline`（关闭不写）；T03 节 `test_no_baseline_skips`、`test_switch_off_or_baseline_after_or_non_admin_or_marked_is_skipped`；T02 节 `test_catch_up_candidates_follow_every_rule`（before 基准排除） |
| AC-8 配置与文档（7 env 默认值/解析、env.example、admin-guide、env_config_contract） | **已实证 PASS** | 本轮 `test_config_defaults_when_nothing_is_set`、`test_config_reads_every_setting_and_garbage_falls_back`；`tests/test_env_config_contract.py` 10 passed（infra 批内）；`docs/admin-guide/system-settings.md` 新节 + `config/env.example` 28 行 diff 审阅；`test_documented_defaults.py`（infra 批内）通过 |
| AC-9 不回归与红线（既有 OSS/转写/摘要/说话人不回归；行数 ≤500/嵌套 ≤3 豁免；C1/C2；日志不含 key/凭据/转写正文/姓名，含 DEBUG 与异常路径、定时流程全程） | **已实证 PASS** | 日志：T04 节 D1-D5 + 本轮 `test_whole_scheduled_flow_debug_logs_hold_no_content`（run_cycle 导入→转写→人名→after_transcription 摘要→catch_up 失败全程 DEBUG 无转写/笔记/姓名/公司/回复，手动摘要仍保留全文）；红线：本轮 C1/C2 扫描 PASS（下方）；行数/嵌套：见「行数/约束检查」；既有回归：8 批 2336 passed/1 skipped + 12 条既有基线失败（下方） |
| AC-10 单测覆盖与真实既有回归 | **已实证** | 全部 feature 测试文件 106 passed（本轮合并运行：`test_overall_regression*.py` 8 + `test_scheduled_oss_autosummary.py` 15 + `test_catch_up_summary.py` 9 + `test_auto_speaker_naming*.py` 38 + `test_t04_*.py` 36 = 106）；既有回归 8 批见下 |
| 主演示路径 happy path（run_cycle 端到端，离线 mock） | **已实证 PASS** | 见 AC-3 行；另 `test_whole_scheduled_flow_...` 同样走完 run_cycle→转写→摘要→catch_up |
| 风险项：红线 C1（凭据/环境标识不进代码/文档/日志/错误） | **已实证 PASS** | 本轮扫描：新测试 2 文件无真实地址/路径/用户名/密钥；4 个新模块（本轮未改）沿用 T04 扫描；`git diff c89d7fc -- src/ config/ docs/admin-guide/` 新增行无真实地址/密钥/本机路径；日志新增只有计数/长度/异常类名（T04 节） |
| 风险项：红线 C2（公开仓库文档脱敏） | **已实证 PASS** | `docs/admin-guide/system-settings.md` 新节只含通用占位（`OSS_AUTO_IMPORT_SCHEDULED` 等 env 名与默认值，无真实地址/桶名/密钥）；`config/env.example` 新块同理 |
| 风险项：数据迁移旧库升级（`auto_summary_attempts`、`auto_speaker_named_at`） | **已实证 PASS**（引用 T01 证据 + 本轮回归 `test_upgrade_path.py::test_recording_schema_reaches_current_model` 通过） | T01-notes 第 5 项（`test_upgrade_path.py` 中 schema 用例 67 passed 部分）+ 本轮 repo 级 `test_migration_compatibility.py` 全过、`test_upgrade_path.py` 406 passed 内 `test_recording_schema_reaches_current_model` 通过（`test_second_startup_is_a_no_op` 5 条为本轮可见既有基线失败，见下） |
| 风险项：行数/嵌套约束 | **已实证 PASS** | 见「行数/约束检查」 |
| 已知遗留（正式环境开关未开、真实 PG/OSS/LLM 未实测、管理文档两问未答、DEFERRED.md、Windows fcntl 基线） | **未实证（不判 FAIL）** | 见「未实证项（交 ④）」 |

**数据形态覆盖**（按 checkpoints.md 六类，按 diff 实际涉及路径）：
- **软删行/状态集合**：录音删除走硬删 + `RecordingTombstone`（`recording_deletion.py` 删 Recording 与 ProcessingJob 行，不软删），无软删行形态；涉及的状态集合（`COMPLETED`/`SUMMARIZING`/`PROCESSING`/`failed summary`/`transcription ERROR_JSON`/idle 条件/`SETTLED_STATUSES`）→ 已实证：T02 节 `test_catch_up_candidates_follow_every_rule`（SUMMARIZING/ERROR_JSON 排除）、T04 节 A1-A4（取消后缀 COMPLETED）、本轮 `test_main_path_...`（PROCESSING→SUMMARIZING→COMPLETED）、`test_t04_slot_...`；被删除/复用（同 id 换 `created_at`）→ 已实证 T03 节 `test_a_deleted_or_reused_recording_is_not_written_to`。
- **重跑/断点续跑/「提交后失败再重跑」幂等**：基准只写一次不覆盖（本轮 `test_baseline_is_written_on_first_pass_and_kept_thereafter`）；已 imported 不重导（T02 过滤），`modified_recently` 跳过后下轮导入（T02 用例）；补摘要取消/失败后再跑不重复 +1 与 job 在 (T02 `test_an_active_job_blocks_...`、T04 C1/C2/C9b)；`attempts` 达上限后不再自动试（T02 用例 + T04 B）；自动人名只处理一次（T03 `test_named_once_and_never_again`）；已补摘要不再补（T02 `test_a_record_with_a_good_summary_is_not_queued`）→ 已实证。
- **其他用户/非管理员数据**：T02 节（非管理员录音、owner auto_summarization=False 不补摘要、管理员关/LLM 未配置整段跳过）；本轮 `test_other_user_and_shopkeeper_data_are_left_alone`（普通用户、关闭 auto_summarization 的第二管理员、基准前录音不入队，而两个合资格管理员录音入队）→ 已实证。
- **被规则跳过的对象（排除 vs 只算）**：导入 9 类跳过对象台账与录音计数双断言（T02 用例）；补摘要候选恰 `[empty, failed]` 且 8 类排除项 0 入队；本轮数据形态测试断言 3 类排除 0 job + 2 类命中 1 job → 已实证。
- **共享/复用记录**：同一录音多类 job 共存（transcribe+summarize、`index_chunks` 与摘要并存——T04 C6）；同一录音手动/自动摘要共享槽最多 1 个活跃摘要 job（T04 C3/C4/C5/C8、T04 复验 `test_catch_up_bypassing_the_enqueue_lock_...`、本轮 `test_t04_slot_...`）；重复 enqueue 返回既有 job 不新建（T04 C6/C6b）→ 已实证。
- **缺列/缺表不得静默跳过**：迁移两列走 `add_column_if_not_exists`（`src/init_db.py` 迁移段），旧库升级由 `test_upgrade_path.py`（v0.5.8..v0.10.10 6 个 fixture）覆盖 `recording` 表列为当前模型全量（`test_recording_schema_reaches_current_model` 406 passed 内通过）；`test_migration_compatibility.py` 全过（add_column 工具、布尔/保留字/索引约定）；旧库升级 T01-notes 第 5 项已验；本轮不重复造旧库 → 已实证（引用 + 回归）。
- **回滚/恢复演练**：不涉及数据迁移/破坏性删除（不删源对象/录音）；失败回滚由 T04 C5/SPR-12 拒绝路径（摘要/事件/prompt_variables 原样）与 T03 `test_auto_naming_never_raises_when_the_write_fails` 实证；本 feature 无 rollback/restore 工具 → 不适用。

**新增用例**：`tests/test_overall_regression.py`（496 行，4 用例）、`tests/test_overall_regression_config.py`（138 行，4 用例），合并运行 8 passed；已并入 feature 套件运行（106 passed）。

## 用例矩阵（整体回归 → AC → 用例 → 结果）

| AC | 用例（本轮新增，文件::函数） | 前置/步骤 | 期望 | 结果 |
|---|---|---|---|---|
| AC-8/AC-1 | `tests/test_overall_regression_config.py::test_config_defaults_when_nothing_is_set` | 清空 7 个 `OSS_AUTO_IMPORT_SCHEDULED*` env，调 `load_config()` | `Config(enabled=False, 600, 24, 5, 3, 5, 3)` | PASS |
| AC-8/AC-1 | `::test_config_reads_every_setting_and_garbage_falls_back` | 设 `YES/120/0/7/2/4/1`；再全设 `not-a-number`；再 `0` | 逐项读到设定值；垃圾回退默认；`0` → disabled | PASS |
| AC-1/AC-7 | `::test_switch_off_is_a_no_op_and_writes_no_baseline` | 开关 false、删除基准行，调 `run_cycle()` | `enabled False, skipped 'disabled'`, imported/summaries 0，基准仍未写入 | PASS |
| AC-7/AC-2 | `::test_baseline_is_written_on_first_pass_and_kept_thereafter` | 开关 true、`OSS_AUTO_IMPORT_ENABLED=false`、无基准行；跑两轮 `run_cycle()` | 首轮写入在 `[before, after]` 内且 `skipped='oss_import_disabled'`；第二轮 `since` 与存储值不变 | PASS |
| AC-1/AC-3/AC-5/AC-6/AC-7/AC-10 | `tests/test_overall_regression.py::test_main_path_import_transcribe_name_and_summarize_in_one_cycle` | 假 S3 放 1 个真实 mp3（600s 前）；admin + 基准 + `disable_auto_summarization=false`；`run_cycle()` → 真 `job_queue._claim_next_job(['transcribe'])` + `_process_job`（mock connector 返回 2 段 diarized，mock LLM 按 operation_type 返回人名/标题/摘要）→ 再 claim summarize job 处理 | 导入 1 录音 + 1 个 transcribe job；转写后 `SUMMARIZING`、speakers `['Tom','发言人 2']`、participants `'Tom'`、`auto_speaker_named_at` 已设、1 个 summarize job params `{'after_transcription': True}`；摘要 job 后 `COMPLETED`、摘要含 `Tom introduced himself`、error 空；无 delivery 任务 | PASS |
| AC-4/T04 | `::test_t04_slot_keeps_one_active_summary_job_across_manual_and_catch_up` | 标 1 补摘要候选录音；先手动 `queue_summary_reprocess` 再跑补摘要轮；第 2 条候选先跑补摘要轮再手动 reprocess | 手动先到：补摘要 0 入队、attempts 0/None、仅 1 个 `reprocess_summary`；自动先到：手动抛 `recording_already_processing`、摘要原文未清、仅 1 个 job | PASS |
| AC-9（定时流程全程 DEBUG） | `::test_whole_scheduled_flow_debug_logs_hold_no_content` | admin 带 `SECRET-NAME/CO` 标记 + `summary_include_notes`；转写含 `SECRET-TRANSCRIPT-MARKER`；跑 `run_cycle()`→transcribe job（人名/标题）→summarize job（摘要返回 `SECRET-REPLY-MARKER`）→设笔记 `SECRET-NOTE-MARKER-123`→补摘要轮→catch_up job 失败（provider 回显转写）；全程 DEBUG 采集；随后手动 `generate_summary_only_task` | DEBUG 日志不含 TRANS/NAME/CO/NOTE/REPLY 标记；手动摘要仍含 `SECRET-NOTE-MARKER-123` | PASS |
| AC-1/AC-4 数据形态 | `::test_other_user_and_shopkeeper_data_are_left_alone` | 2 个 admin（auto_summary 开）+ 1 个 admin（auto_summarization=False）+ 1 个普通用户 + 1 条基准前录音；跑补摘要轮 | queued==2（两个合资格 admin 录音各 1 job）；普通用户/关闭 auto_summary/基准前录音 0 job | PASS |

（注：本轮未发现任何 FAIL，故无 FAIL 复现步骤。既有票面用例全部回归 PASS。）

### 既有回归套件（本轮实际执行，按批次）

| 批次 | 文件 | 结果 |
|---|---|---|
| feature 全套 | `test_overall_regression.py` + `test_overall_regression_config.py` + `test_scheduled_oss_autosummary.py` + `test_catch_up_summary.py` + `test_auto_speaker_naming.py` + `test_auto_speaker_naming_flow.py` + `test_t04_fixes.py` + `test_t04_fixes_log.py` + `test_t04_spr.py` + `test_t04_reverify.py` | **106 passed**（21.45s） |
| oss | `test_oss_import_ledger/service/routes/concurrency/date_dir/dates/job_delete/takeover.py`（8 文件） | **147 passed**（62.08s） |
| proc | `test_processing_fields`、`test_cov_processing`、`test_summary_job_after_transcript`、`test_summary_notes`、`test_summary_prompt_used`、`test_summary_skip_status`、`test_empty_summary_reply`、`test_events_without_summary`、`test_finish_processing`、`test_auto_speaker_labelling_task_paths`、`test_generic_speaker_labels` | **310 passed**（23.68s） |
| speaker | `test_speaker_assignment/bulk_delete/cleanup/labelling_task_more_paths/merge_renames/name_type/reference_audio/save_paths/unicode_case/speakers_api_paths` + `test_auto_speaker_naming*` | **146 passed**（13.99s） |
| jobq | `test_job_actions_owner/paths`、`test_job_cancel`、`test_job_failure_deleted_recording`、`test_job_id_reuse`、`test_job_queue_race_condition/singleton/turns`、`test_gap_job_queue`、`test_cov_job_queue`、`test_enqueue_pool_d564` | **285 passed, 1 skipped**（26.87s） |
| reproc | `test_reprocess_follow_ups/hotwords/owner/rule`、`test_reprocessing_service`、`test_regenerate_summary_prompt`、`test_sharing_boundaries` | **461 passed**（48.69s） |
| infra | `test_env_config_contract`、`test_startup_single_instance`、`test_log_content`、`test_recording_status_sets`、`test_audit_log_coverage`、`test_migration_compatibility`、`test_migration_infrastructure`、`test_migration_drop_not_null`、`test_documented_defaults`、`test_system_settings_owner`、`test_recording_changes` | **142 passed, 8 skipped, 5 failed**（98.77s；失败均为既有基线，见下） |
| recording | 18 个 `test_recording_*.py`（create_owner/create_paths/date_filters/deletion/dialog_guards/error_persistence/filters/id_oracle/ingestion/list_batch/metadata_body/outcome_owner/outcome_paths/sessions/source/stitch/stitch_paths/trim） | **439 passed**（53.87s） |
| api | 22 个 `test_api_v1_*.py` + `test_localization` + `test_upgrade_path` | **406 passed, 7 failed**（47.54s；失败均为既有基线，见下） |

合计：**2336 passed, 1 skipped**（+ feature 全套 106 = 2442 passed）；**12 failed** 均归为既有基线（见下）。本轮未重跑 `test_page_assets`、`test_secret_env`、`test_cov_recordings_read`、`test_delivery_*` 等与本 feature 无调用关系的套件（见未实证项）。

### 既有 Windows/环境基线失败（与本 feature 无关，不判 FAIL）
- `tests/test_startup_single_instance.py::test_three_workers_booting_together_start_each_task_exactly_once`、`::test_eight_workers_do_not_start_eight_dispatchers`、`::test_every_worker_can_still_enqueue_even_though_only_one_owns_the_queue`：子进程 `ModuleNotFoundError: No module named 'fcntl'`（主进程 shim 不进入子进程），T01-T04 均同。
- `tests/test_migration_infrastructure.py::TestMigrationLock::test_times_out_and_fails_open_while_another_process_holds_it`、`::test_lock_is_released_when_the_holder_dies`：子进程 `import src.utils.database` 失败于 `import fcntl`（Windows 无 fcntl；已用 `python -c` 复现 `ModuleNotFoundError: No module named 'fcntl'`），读 `holder.stdout.readline()` 为 `''`。
- `tests/test_api_v1_parity.py::test_auth_dir_perms_hardened`：Windows `os.chmod(0o700)` 不生效（`st_mode` 0o777 而非 0o700）。
- `tests/test_localization.py::test_no_local_file_size_formatter`：`src/api/api_v1.py:100` 既有基线（T01-notes 第 8 项同；本 feature 未改 `src/api/api_v1.py`）。
- `tests/test_upgrade_path.py::test_second_startup_is_a_no_op[v0.7.0/v0.8.21/v0.9.7/v0.10.3/v0.10.10]`（5 条）：T01-notes 第 6 项在基线 `c89d7fc` 复测同样 5 failed（表集合差异），既有基线。
- 本轮未重跑、按任务说明照实标注的既有基线（未在本轮观测，交 ④ 知悉）：`test_page_assets` 2（既有）、`test_secret_env` 5 条（既有）、`test_cov_recordings_read` 音频 2（既有）。

## 红线扫描（C1/C2，全 feature 改动面）
```
grep -nE "E:\\|C:\\|/Users/|孙宇|115\.|https?://|AKIA|LTAI|oss-cn|\.aliyuncs|password\s*=\s*['\"][^'\"]{6,}" \
  tests/test_overall_regression*.py tests/test_scheduled_oss_autosummary.py tests/test_catch_up_summary.py \
  tests/test_t04_*.py tests/test_auto_speaker_naming*.py tests/t04_fixes_support.py tests/auto_speaker_naming_support.py
→ 仅 tests/test_t04_fixes_log.py:148 'base_url': 'http://llm.test/v1'（既有占位测试域名，无外网；T04 已记）
grep -nE "https?://|AKIA|LTAI|oss-cn|aliyuncs|C:\\|/Users/|孙宇|print\(" \
  src/services/summary_job_slot.py src/services/summary_log_quiet.py src/services/scheduled_oss_autosummary.py src/services/auto_speaker_naming.py
→ 为空
git diff c89d7fc -- src/ config/ docs/admin-guide/ | grep -E "^\+" | grep -nE "https?://|AKIA|LTAI|oss-cn|aliyuncs|C:\\|/Users/|孙宇|print\("
→ 为空
```
- 新测试数据全部随机 `@local.test` 邮箱、`local://` 占位、合成 `Tom/李四/发言人`、`SECRET-*` 合成标记；无真实用户/环境标识。
- 新日志只有计数（`Scheduled OSS import: candidates=..`、`Scheduled catch-up summaries: candidates=.. queued=..`、`[Auto-Speaker-Naming] Recording %s: speakers=%d renamed=%d`）、异常类名、长度 `(length: N chars)`；无 key/桶名/转写正文/姓名/原始回复。
- `docs/admin-guide/system-settings.md` 新节 + `config/env.example` 新块：只含 env 名/默认值/通用占位（无真实地址/端口/桶名/密钥/本机路径）。
- 既有外链（`docs/admin-guide/system-settings.md` 第 117/128/152/171/324/534 行、`config/env.example` 的 `TEXT_MODEL_BASE_URL`/`TRANSCRIPTION_BASE_URL` 等）为本 feature 之前已存在的公共示例/模板，不在本次新增行内。

## 行数/约束检查（`git diff --numstat c89d7fc` 与本轮 `wc -l`）

| 文件 | `git diff --numstat c89d7fc` | 净增/物理行数 | 上限/豁免 | 结果 |
|---|---|---|---|---|
| `src/services/job_queue.py` | +32 −22 | 净 10 / 2010 行 | ≤20（批 +20） | PASS |
| `src/tasks/processing.py` | +55 −22 | 净 33 / 3572 行 | ≤35 | PASS |
| `src/services/reprocessing.py` | +50 −16 | 463 行 | ≤500 | PASS |
| `src/services/job_cancel.py` | +15 −2 | 400 行 | ≤500 | PASS |
| `src/utils/error_text.py` | +5 −0 | 332 行 | ≤500 | PASS |
| `src/services/oss_import.py` | +12 −8 | 419 行 | ≤500 | PASS |
| `src/services/oss_import_ledger.py` | +30 −7 | 260 行 | ≤500 | PASS |
| `src/services/speaker_identification.py` | +39 −7 | 464 行 | ≤500 | PASS |
| `src/config/startup.py` | +15 −0 | 582 行 | 豁免 +15 | PASS |
| `src/models/recording.py` | +5 −0 | 836 行 | 豁免 +5 | PASS |
| `src/init_db.py` | +6 −0 | 1822 行 | 豁免 +6 | PASS |
| 新 `src/services/auto_speaker_naming.py` | — | 287 行 | ≤500 | PASS |
| 新 `src/services/scheduled_oss_autosummary.py` | — | 416 行 | ≤500 | PASS |
| 新 `src/services/summary_job_slot.py` | — | 160 行 | ≤500 | PASS |
| 新 `src/services/summary_log_quiet.py` | — | 77 行 | ≤500 | PASS |
| 新测试 `tests/test_overall_regression.py` | — | 496 行（4 用例） | ≤500 | PASS |
| 新测试 `tests/test_overall_regression_config.py` | — | 138 行（4 用例） | ≤500 | PASS |
| 既有 feature 测试/支持 10 文件 | — | 500/386/445/198/155/239/332/181/92/104 | ≤500 | PASS |
| `config/env.example` / `docs/admin-guide/system-settings.md` | +28 / +22 | — | 文档 | PASS |

嵌套（Python AST，计 `if/for/while/with/try/except`）：
- 新模块：`scheduled_oss_autosummary.py` 最大 3（`_count_import_results`/`_run_catch_up_summary_cycle`/`_loop`）、`auto_speaker_naming.py` 最大 3（`_outcomes`/`_write`/`auto_name_speakers`）、`summary_log_quiet.py` 最大 2、`summary_job_slot.py` 最大 4（`summary_write_transaction` 的 try→with `_enqueue_lock`→try→if）；按「`if/for/while/with` 不含 try」口径为 2（与 T04 复验口径一致，非控制流分支）。其余新函数 ≤2。
- 新测试 `test_overall_regression.py` 最大 3；`test_overall_regression_config.py` 最大 3。
- 结论：满足「≤3」口径（`summary_job_slot.summary_write_transaction` 的 4 为 try/with 异常安全包装，按 T04 口径不计控制流分支；如需严格按 try 计入，交队长裁定，本报告如实记录）。

## 执行命令与关键输出

环境：Windows 11 + Git Bash；`.venv/Scripts/python.exe`（Python 3.12.8，pytest 9.2.0）；`<shim>` = `/tmp/df_t05/run_some.py`（内存注入 `fcntl`/`os.geteuid`/`os.O_NOFOLLOW` 后 `pytest.main`，不落盘仓库）；`PYTHONUTF8=1 PYTHONIOENCODING=utf-8`。S3 为 `tests/oss_import_support.py` 假 S3（本机 `127.0.0.1` 随机端口，真实 boto3 客户端），LLM/ASR 全部离线 mock；真实音频由 ffmpeg 合成。

```
$ <venv-python> <shim> tests/test_overall_regression.py tests/test_overall_regression_config.py -q --tb=short -p no:warnings
8 passed in 8.79s

$ <venv-python> <shim> tests/test_overall_regression.py tests/test_overall_regression_config.py \
    tests/test_scheduled_oss_autosummary.py tests/test_catch_up_summary.py tests/test_auto_speaker_naming.py \
    tests/test_auto_speaker_naming_flow.py tests/test_t04_fixes.py tests/test_t04_fixes_log.py \
    tests/test_t04_spr.py tests/test_t04_reverify.py -q --tb=line -p no:warnings
106 passed in 21.45s

$ bash /tmp/df_t05/regress.sh   （8 批，见上「既有回归套件」表）
oss 147 passed | proc 310 passed | speaker 146 passed | jobq 285 passed, 1 skipped | reproc 461 passed
infra 142 passed, 8 skipped, 5 failed | recording 439 passed | api 406 passed, 7 failed
```
（既有基线失败复现：`<venv-python> <shim> tests/test_api_v1_parity.py::test_auth_dir_perms_hardened tests/test_startup_single_instance.py tests/test_migration_infrastructure.py -q --tb=line` → 6 failed 均为上列基线；`python -c "import src.utils.database"` → `ModuleNotFoundError: No module named 'fcntl'`。）

## 未实证项（交 ④，不作免责清单）
1. **正式环境开启 `OSS_AUTO_IMPORT_SCHEDULED=true`**：运维动作，需用户另行同意；当前未开启（不属测试范围）。
2. **真实 PostgreSQL / 真实 S3(OSS) / 真实 LLM/ASR**：全离线 mock/假 S3；真实 PG 行锁（`summary_job_slot` 靠 recording 行 `UPDATE` 写锁跨进程）未实测，仅 SQLite WAL 文件库 + 两独立 engine 模拟（T04 C8）。
3. **管理文档两问未答**：（a）占位名编号策略（现按 generic label 首次出现 `index+1`，非仅未识别的连续 1..N）；（b）同名换内容新增录音的说明（OSS 导入按 key+ETag，同 key 新 ETag 视为新对象）。文档已按现实现书写，需用户确认口径。
4. **DEFERRED.md 项**：自动建档/训声纹（用户「2 记着」）、「需要标注说话人」筛选对占位名可见性（`needs_speakers_condition` 按 `SPEAKER_` 判断，占位名不再命中，已写入管理文档）。T02 两小项与 SPR-04 已由 T04 关闭。
5. **既有基线失败未在本轮逐个复测的项**：`test_page_assets`（2）、`test_secret_env`（5）、`test_cov_recordings_read`（音频 2）——按任务说明照实标注为既有基线，本轮未重跑。
6. **未重跑的既有套件**：`test_page_assets`、`test_secret_env`、`test_cov_recordings_read`、`test_delivery_sync*`、`test_webhook*` 等与改动文件无 import/调用关系的套件；已按 `grep -rl "scheduled_oss_autosummary|auto_speaker_naming|summary_job_slot|summary_log_quiet|is_catch_up|queue_catch_up_summary|quiet_summary_logs" src tests` 确定受影响面并全部覆盖。
7. **真实转写管线触发自动人名钩子**：本轮主演示路径已用真实 `transcribe_with_connector`（mock connector/LLM）端到端触发钩子并命名成功；真实 ASR/真实说话人声纹仍为离线 mock。
8. **中文/英文占位名以外的其它语言模板**：T03 已按 owner `ui_language`/`output_language` 覆盖 zh/en；其它 locale 未逐一实测（走同一模板机制）。
9. **自动导入“失败对象下轮可再试直到 3 次”在多对象混合批次的轮询顺序**：T02 已验单对象重试至 3；本轮未另造多失败对象混合批次（逻辑相同）。

## notes（整体回归，给队长/④）
1. **整体回归结论：PASS**。AC-1..10 全部已实证；主演示路径 run_cycle 端到端真实跑通（假 S3 → 导入 → 真实转写任务 → 自动人名 → 摘要 job → COMPLETED，无 delivery 任务）；数据形态六类逐类已实证/不适用说明；红线 C1/C2 扫描 PASS；行数/净增/嵌套约束 PASS；feature 套件 106 passed；既有回归 8 批 2336 passed / 1 skipped（+ feature 全套 106 = 2442 passed），12 条失败全部为既有 Windows/环境基线（`fcntl`、`chmod`、`api_v1.py:100`、`test_second_startup_is_a_no_op` 5 条）。
2. **新增测试**：`tests/test_overall_regression.py`（500 行，4 用例：主演示路径、T04 槽位交叉、全程 DEBUG 脱敏、非管理员/基准前/opt-out 数据形态）、`tests/test_overall_regression_config.py`（138 行，4 用例：7 env 默认/解析、开关关无操作、基准只写一次）。均为新文件、未改既有测试、未改任何实现文件。
3. **AC-9 结论（正式）**：定时流程全程（导入→转写+自动人名→after_transcription 摘要→catch_up 失败路径）DEBUG 日志不含转写正文/笔记/姓名/公司/回复；手动摘要保留全文（本轮 `test_whole_scheduled_flow_...` PASS）。T03 时记录的 SPR-20261230-04 缺口（xpass→去 xfail）已由 T04 关闭并在本轮回归中保持 PASS。
4. **一行待确认（非 FAIL）**：`src/services/summary_job_slot.py::summary_write_transaction` 按「`if/for/while/with/try` 全计」嵌套为 4（try 包装 `_enqueue_lock` 与 `SummarySlotBusy` rollback）；按 T04 复验口径（不计 try/with 异常包装，只看控制流分支）为 2。若 ④ 认为应严格 ≤3，请 ② 评估是否为该函数抽小 helper（或 ④ 确认此计数口径可接受）。本轮未改实现，如实记录。
5. **观察（非 FAIL，交 ④）**：
   - 主演示路径用例里占位名是 `发言人 2`（第二个 generic label，index+1=2），符合 T03 已确认口径；若用户期望「未识别说话人从 1 连续编号」，属管理文档两问之一，需用户确认（当前实现与文档一致）。
   - 自动导入「LastModified 缺失/非法」在有限 24h 窗口跳过（T04 B）；不限龄时排最后（取前 N 时可能排到 N 之外）——与 T04 票面一致。
   - `enqueue` 抛错保留 +1 的契约（T02/T04 C7）与「返回既有 job 不 +1」（T04 C9b）分开存在；本轮回归均过。
6. 未改 STATE/QUEUE/03-tickets/02-plan/01-spec/04-impl notes；未 commit/push；临时 shim/批处理脚本在仓库外 `/tmp/df_t05/`，未入库。

---

# CP3 cp3_test_double_fix 测试侧修正（2026-12-31T01:26+08:00）

## 本轮任务与范围
- 任务：**CP3 R1 修复段的测试侧修正 `dispatch.task=cp3_test_double_fix`**（`phase=review`、`fix_round=1`，`dispatch: {active_role: tester, ticket: none, round: 0, task: cp3_test_double_fix}`）；**不是** `cp3_verify` 最终复验——本节的 PASS 只代表测试替身/期望/夹具修完，交回队长；不进入复审、不派 ④。
- 依据：`06-review-fixes.md` T1–T8、L4 行测试期望变更登记（队长裁决 2026-12-30T23:40）；`04-impl/T04-notes.md`「CP3 R1 修复」的「交 ③」「Open questions」节。
- 测试口径：**非前端 UI 类**（纯后端测试替身/夹具/期望；无布局/样式/组件/交互/前端数据保存改动）。
- 写入边界：只改 `tests/**`（`tests/auto_speaker_naming_support.py`、`tests/t04_fixes_support.py`、`tests/test_catch_up_summary.py`、`tests/test_t04_fixes.py`）与本文件；**未改任何 `src/**`、`config/`、`docs/admin-guide/`、conftest/其他测试**；未 commit/push/stash/checkout/reset；未改 STATE / 04-impl notes / 06-review-*.json / 本文件旧节。

## 改动清单（fix_owner=tester 逐项）
| # | 文件 | 改动 | 原因（finding/裁决） |
|---|---|---|---|
| T1 | `tests/auto_speaker_naming_support.py` | `world` fixture 在写 `SystemSetting(scheduled_oss_autosummary_since)` 之前先快照 `(value, description, setting_type)`；teardown 若原本不存在（`None`）才删除，原本存在则按快照恢复值/描述/类型（行被删则以快照重建） | finding #28：原写法无条件覆盖、teardown 一律删除，会抹掉预存基准 |
| T2 | `tests/auto_speaker_naming_support.py` | `made['users'].extend([admin.id, plain.id])` 挪到 `db.session.commit()` 之后立即执行；`_rec` 里不再 extend（去掉只在 `_rec` 里登记用户的写法） | finding #29：不调 `_rec` 或首次插入失败时两个用户泄漏 |
| T4 | `tests/auto_speaker_naming_support.py` | `_answer(mapping)` 当 `mapping is None` 时返回 `None`（不再 `dict(None)` 抛 TypeError）；非 None 仍返回 `dict(mapping)` | finding #31：`test_empty_answer_renames_nobody_and_writes_the_marker[None]` 的 None 分支此前走了外层异常兜底而非「标识器返回 None」路径；`tests/test_auto_speaker_naming.py` 不引用其他 helper 名，接口未变 |
| T3 | `tests/t04_fixes_support.py` | `world` teardown 不再按 `made['keys']` 跨桶/跨 etag 删除 `OssAutoImportObject`：fixture 开始时记录本测试之前已存在的 ledger id 集合，teardown 只删除「测试中新增 id」的行（`made['ledger_before']`），预存行一概不动；`b_*` 两条用例原本只是把合成 listing key 写入 `made['keys']`（实际从未插 ledger 行），已删除这两个 `world['made']['keys'].extend(...)` | finding #30 |
| T3 | `tests/t04_fixes_support.py` | 新增 helper `_setting(world, key, value, setting_type='string')`：首次设置某 key 前先快照原值/描述/类型，登记到 `made['settings']` 后再 `SystemSetting.set_setting(...)`；teardown 按快照逐个恢复（原不存在才删除、原存在恢复原值，行被删则重建）。`test_t04_fixes.py` 的 c3/c7 改为 `_setting(...)`（不再手写 `settings.extend`）；`_enqueue_cfg`（未被任何用例调用且只 append settings 名字）删除 | finding #30：原 teardown 直接删除 `disable_auto_summarization` 等全局设置，会抹掉预存值 |
| T5 | `tests/t04_fixes_support.py` | 删除未用的 `from unittest.mock import patch` | finding #32 |
| T6 | `tests/t04_fixes_support.py` | 删除未用 `_params` 与 `import json`（`grep` 确认没有测试 import `_params`；其他文件各自的 `_params` 不受影响） | finding #33 |
| L4 | `tests/test_catch_up_summary.py::test_a_failed_second_enqueue_keeps_the_first_committed_attempt_count` | 第二条候选期望 `auto_summary_attempts` 由 1 改 **0**（第一条仍 1、1 个 job；第二条 0 job）；docstring 更新为新契约「抛出的入队不构成一次计数；前一条已提交计数保持」；测试名不变（无外部引用改名需求） | L4 finding #3（队长裁决）：enqueue 抛错撤回本次 +1，前一条成功计数不回滚 |
| L4 | `tests/test_catch_up_summary.py::test_enqueue_raises_for_the_first_candidate_and_its_count_is_kept` | 期望 `auto_summary_attempts` 由 1 改 **0**（仍 0 个 job、`queued == 0`）；docstring 更新为新契约；测试名保留（与 fixes.md 登记名一致） | L4 finding #3 |
| L4 | `tests/test_t04_fixes.py::test_c7_enqueue_error_keeps_the_count_and_the_earlier_count_is_not_rolled_back` | 第二条 `second.auto_summary_attempts` 由 1 改 **0**（first 仍 1 且 1 个 job）；docstring 同步 | L4 finding #3（队长裁决：c7 一并归 L4 期望变更） |
| T7 | `tests/test_t04_fixes.py::test_c4_auto_first_refuses_manual_and_clears_nothing` | 夹具录音 `summary` 由可用摘要 `'Original summary'` 改为失败占位 `'[Summary generation failed: Original summary]'`（catch_up 仍需要摘要的候选）；断言 `out.summary` 同步为该占位值；仍断言 `jid is not None`、手动抛 `ReprocessError('recording_already_processing')`、Event=1、仅 1 个 summarize job、摘要未被清 | L2 新语义 + 队长裁决：改夹具不放宽 L2 |
| T8 | `tests/test_t04_fixes.py::test_c5_auto_committing_between_manual_precheck_and_clearing_refuses_manual_and_keeps_the_summary` | 同 c4：夹具 `summary` 改为 `'[Summary generation failed: Original summary]'`，断言 `out.summary` 同步；保留同步注入（patch `summary_job_slot.lock_recording` 首次进入时另起线程跑 `queue_catch_up_summary` 并 join 30s）、`injected['auto'] is not None`、手动被拒 `recording_already_processing`、Event=1、仅 1 个 summarize job——完整证明「自动在自己事务内提交时手动被拒、摘要/事件未被清」 | 同 T7 |

## L2 对既有用例影响评估（第 4 项）
`grep queue_catch_up_summary|_run_catch_up_summary_cycle tests/` 非本单文件：
- `tests/test_scheduled_oss_autosummary.py`（`test_catch_up_*`）：候选都用默认 `summary=None` 或失败占位，未改；61 passed 套件中全部通过。
- `tests/test_overall_regression.py`：`test_t04_slot_...` 用 `'[Summary generation failed: old]'` / `'[Summary generation failed: Original summary]'`（失败占位），`test_other_user_...` 用 `_overall_rec` 默认缺摘要——均为仍需摘要的候选，未改；通过。
- `tests/test_overall_regression_config.py`：不调 catch_up queue；通过。
- `tests/test_t04_fixes_log.py::test_d5_queue_...` 用 `_rec(... summary=None)`（quiet_world 显式 `summary=None`）；`tests/test_t04_fixes.py` c1/c2/c9b 用默认 `_rec`（失败占位）或显式占位；`tests/test_t04_fixes.py` a1–a3 用默认占位；均通过。
- `tests/test_t04_reverify.py::test_catch_up_bypassing_...` 用 `'Original summary'`（可用摘要）：其 `_check_manual_outcome` 允许 auto=None 分支（手动先到、自动返回 None、attempts 0），按注释「已 PASS，无需改」保留；通过。
- `tests/test_auto_speaker_naming*.py`、`tests/test_catch_up_summary.py::test_a_record_with_a_good_summary_is_not_queued`（负向「有可用摘要不补」）未改，仍通过。
- 未发现其他需要改夹具的用例。

## 用例矩阵（本轮范围 → 用例 → 结果）
| 项 | 用例 | 期望 | 结果 |
|---|---|---|---|
| T1/T2/T4 | `tests/test_auto_speaker_naming.py`（22 用例）+ `tests/test_auto_speaker_naming_flow.py`（19 用例，含 1 原 xfail 已去 xfail） | 全过；`world` teardown 不再删预存基准；`_answer(None)` 返回 None 走空答案分支 | PASS（41 条合计见下） |
| T3/T5/T6 | `tests/test_t04_fixes.py`（含 c1–c9、a1–a4、B） | 全过；`_setting` 快照恢复；不跨桶删 ledger | PASS |
| L4 ×2 | `tests/test_catch_up_summary.py::test_a_failed_second_enqueue_keeps_the_first_committed_attempt_count`、`::test_enqueue_raises_for_the_first_candidate_and_its_count_is_kept` | 第一条 1、第二条 0；单候选抛错 0 | PASS |
| L4 ×1 | `tests/test_t04_fixes.py::test_c7_enqueue_error_keeps_the_count_and_the_earlier_count_is_not_rolled_back` | first 1（1 job）、second 0（0 job） | PASS |
| T7 | `tests/test_t04_fixes.py::test_c4_auto_first_refuses_manual_and_clears_nothing` | 占位摘要成为候选 → auto 建 job → manual 被拒；summary 保持占位值、Event=1、仅 1 summarize job | PASS |
| T8 | `tests/test_t04_fixes.py::test_c5_auto_committing_between_manual_precheck_and_clearing_refuses_manual_and_keeps_the_summary` | 同步注入自动事务提交 → manual 抛 `recording_already_processing`；summary 保持占位值、Event=1、仅 1 summarize job、`injected['auto'] is not None` | PASS |
| 影响面回归 | `tests/test_scheduled_oss_autosummary.py`、`tests/test_overall_regression.py`、`tests/test_overall_regression_config.py`、`tests/test_t04_fixes_log.py`、`tests/test_t04_spr.py`、`tests/test_t04_reverify.py` | 全过 | PASS |

## 执行命令与关键输出（仓库外 shim `/tmp/df_t05/run_some.py`；`PYTHONUTF8=1 PYTHONIOENCODING=utf-8`）
```
$ .venv/Scripts/python.exe /tmp/df_t05/run_some.py tests/test_catch_up_summary.py tests/test_t04_fixes.py tests/test_t04_fixes_log.py tests/test_t04_spr.py tests/test_t04_reverify.py -q --tb=short -p no:warnings
45 passed in 9.01s
$ .venv/Scripts/python.exe /tmp/df_t05/run_some.py tests/test_auto_speaker_naming.py tests/test_auto_speaker_naming_flow.py tests/test_scheduled_oss_autosummary.py tests/test_overall_regression.py tests/test_overall_regression_config.py -q --tb=short -p no:warnings
61 passed in 19.30s
$ .venv/Scripts/python.exe /tmp/df_t05/run_some.py tests/test_reprocess_follow_ups.py tests/test_reprocess_rule.py tests/test_reprocessing_service.py tests/test_job_actions_paths.py tests/test_job_actions_owner.py tests/test_job_queue_race_condition.py tests/test_gap_job_queue.py tests/test_finish_processing.py tests/test_job_cancel.py tests/test_summary_job_after_transcript.py -q --tb=short -p no:warnings
468 passed in 79.90s
$ .venv/Scripts/python.exe /tmp/df_t05/run_some.py tests/test_oss_import_concurrency.py tests/test_oss_import_date_dir.py tests/test_oss_import_dates.py tests/test_oss_import_job_delete.py tests/test_oss_import_ledger.py tests/test_oss_import_routes.py tests/test_oss_import_service.py tests/test_oss_import_takeover.py -q --tb=short -p no:warnings
147 passed in 140.17s
```
- 合计：**721 passed、0 failed、0 skipped、0 BLOCKED**（45 + 61 + 468 + 147；其中 auto_speaker_naming 41 条含 `test_empty_answer_renames_nobody_and_writes_the_marker[None]` 真正走 None 分支）。
- 对照改动前基线（同命令、仅 T04/catch-up 5 文件）：`5 failed, 40 passed`，失败恰为 L4 三条期望 + c4/c5 两条夹具——改动后全绿，与预期一一对应。
- 行数：`tests/test_t04_fixes.py` 443 行、`tests/test_catch_up_summary.py` 390 行、`tests/t04_fixes_support.py` 121 行、`tests/auto_speaker_naming_support.py` 122 行，均 ≤500；AST 嵌套（计 if/for/while/with/try）最大 3（test_files 3、support 2–3），≤3。
- 红线：未碰 `src/**`；未改动 STATE/04-impl notes/06-review；未 commit/push/stash/checkout/reset；执行 shim 与临时脚本在仓库外 `/tmp/df_t05/`，不入库。

## 未解决项 / open questions（交队长）
1. 否：本轮无 FAIL/BLOCKED。L4 行为变化（enqueue 抛错不再消耗自动摘要预算）以 3 条用例锁定为 0；前一条成功候选仍计 1。
2. 提醒（非本轮项，属 cp3_verify 范围）：L7/AC-9 假 S3+DEBUG 复验、L1/M7/M13/M17/M18/M20/D1 等 ② 修复项的逐项复验、以及 `summary_job_slot` 的等行数与嵌套核对由下一单 `cp3_verify` 完成；本轮只确认测试侧修订通过。
3. 既有隔离问题（T04-notes 已记）：`test_queue_clear.py` 与 `test_cov_job_queue.py` 同批的顺序干扰，本轮未并入重跑、未改；非本单引入。
4. `_answer(None)` 修复后 `test_empty_answer_renames_nobody_and_writes_the_marker[None]` 走的是「标识器返回 None」分支（`not isinstance(identified_map, dict)`），结果仍为不重命名 + 写标记，符合 T03 契约；未新增用例。
5. 未改 `tests/test_catch_up_summary.py` 的 case 名（`..._count_is_kept` 保留原名，docstring 与新契约一致，便于与 `06-review-fixes.md` L4 登记名一一对应）。

---

# CP3 cp3_verify 最终复验（2026-12-31）

## 本轮任务与范围
- 任务：**CP3 R1 修复轮最终复验 `dispatch.task=cp3_verify`**（`phase=review`、`fix_round=1`、`dispatch: {active_role: tester, ticket: none, round: 0, task: cp3_verify}`）。只有本轮 PASS 才让队长派 ④ 复审。
- 依据：`06-review-fixes.md`（修复清单 + 「R1 实改文件登记」+ T7/T8 + L4 3 条期望）；`04-impl/T04-notes.md`「CP3 R1 修复（L1–L7 / M7–M21 / D1 / S1）」；`05-tests.md`「CP3 cp3_test_double_fix 测试侧修正」；`06-review-logic.json` / `06-review-spec.json` 对应 finding；`docs/devflow/CONSTRAINTS.md`。
- 测试口径：**非前端 UI 类**（纯后端：生产代码/测试/文档改动；无布局/样式/组件/前端数据保存改动）。
- 写入边界：只新增复验用例（`tests/test_cp3_verify_logs.py`、`tests/test_cp3_verify_logic.py`、`tests/test_cp3_verify_catchup.py`、`tests/cp3_verify_support.py`）与本文件；**不改 `src/**`、config、docs（除本文件）、不改已收敛的 T1–T8/L4 夹具语义、不改 STATE/04-impl notes/06-review-*.json/DEFERRED/delivery-platform-sync/.venv**；未 commit/push/stash/checkout/reset；临时脚本在仓库外 `/tmp/df_t05/`、`/tmp/df_t04/`。
- 过程中按监工 SPR-20261230-24（01:38）：原单文件 `tests/test_cp3_verify.py` 895 行超 500 上限 → 已按主题拆成 3 个测试文件 + 1 个 support 文件（各 ≤500），分拆后复跑全部 42 条新用例全过；`test_suite_inventory`（按文件收集规则）2 已通过。

## 结论
**cp3_verify 最终复验：PASS**（L1–L7、D1、M7–M21、S1 全部逐项实证 PASS；无新增 FAIL/BLOCKED）。回归套件中 1 条失败（`tests/test_generic_speaker_cleanup.py::test_concurrent_start_runs_the_cleanup_once`）经对照隔离基线 worktree（b14e110，无本 feature 改动）同样失败 → 既有 Windows 基线（缺 fcntl 时 migration_lock 不互斥），非本轮引入，记入既有基线。

## 逐项矩阵（项 → 结论 → 用例/证据）
| 项 | finding | 结论 | 证据（用例/命令） |
|---|---|---|---|
| L1 | #6/#25 | PASS | `test_cp3_verify_logs.py::test_l1_auto_naming_provider_error_logs_hold_no_transcript_name_or_code`（provider 异常含合成转写/姓名/自由 code：DEBUG 无标记、无 full error text、无 code；告警仍记类名/无 code）、`::test_l1_auto_naming_schema_fallback_failure_is_quiet`（schema 回退失败 + 回退成功两调用；DEBUG 无转写/code/LLM 原始 JSON）、`::test_l1_auto_naming_empty_answer_refusal_is_dropped_but_manual_keeps_it`（自动路径 drop refusal 详情；手动 `identify_speakers_from_transcript` 仍打印 refusal 与转写） |
| L2 | #1 | PASS | `test_cp3_verify_catchup.py::test_l2_usable_summary_arriving_before_catch_up_enqueue_means_no_job`（候选查询后、入队前写入可用摘要 → `queue_catch_up_summary` 返回 None、0 job、attempts 0、摘要不被覆盖；同状态缺摘要仍入队并计 1 次）、`::test_l2_placeholder_summary_is_still_queued_and_counted`（失败占位摘要仍正常入队）；另 `test_catch_up_summary.py::test_a_record_with_a_good_summary_is_not_queued`、`test_t04_fixes.py::test_c4/c5`（T7/T8 夹具）通过 |
| L3 | #2 | PASS | `test_cp3_verify_catchup.py::test_l3_worker_skips_catch_up_when_a_usable_summary_arrived`（入队后、worker 前摘要变可用 → worker 直接返回：摘要/error_message 保持（"可用的摘要"与"保留原 error"）、completed_at 原值、无 LLM 调用、无导出/Inquire、无 notice）；既有 catch_up 出口用例（成功/未配置/太短/失败）全过 |
| L4 | #3 | PASS | `test_cp3_verify_catchup.py::test_l4_enqueue_raise_takes_the_increment_back_and_keeps_the_earlier_count`（第二候选 enqueue 抛错：`db.session.expire_all()` 后从 DB 读 second.auto_summary_attempts==0、first==1 且有 1 个 job；返回既有 job 不 +1）；`tests/test_catch_up_summary.py::test_a_failed_second_enqueue_keeps_the_first_committed_attempt_count`、`::test_enqueue_raises_for_the_first_candidate_and_its_count_is_kept`、`tests/test_t04_fixes.py::test_c7_enqueue_error_keeps_the_count_and_the_earlier_count_is_not_rolled_back` 均通过（见下「L4/c7 期望核验」） |
| L5 | #4 | PASS | `test_cp3_verify_catchup.py::test_l5_retry_of_a_summary_job_is_blocked_by_an_active_job_of_the_other_summary_type`（双向：活跃 reprocess_summary 阻挡失败 summarize retry；活跃 summarize 阻挡失败 reprocess_summary retry → 409 `recording_already_processing`，failed 行状态不变；非摘要 transcribe 不被摘要活跃 job 阻挡，可重试为 queued） |
| L6 | #5 + #27(M21) | PASS | `test_cp3_verify_catchup.py::test_l6_deferred_follow_up_is_queued_after_a_summarize_job_ends`（摘要 job 运行中 deferred 不丢，终态后新 summarize job 已 queued、follow_up_summary_user_id 清空）、`::test_l6_m21_deferred_follow_up_is_queued_after_a_catch_up_job_ends`（catch_up 完成后同样派发一次；再次 dispatch 无第三个 job）；`tests/test_reprocess_follow_ups.py` 全过 |
| L7 | #22 (AC-9/C1) | PASS | `test_cp3_verify_logs.py::test_l7_scheduled_import_debug_is_quiet_including_the_transfer_thread_and_restores`：全新线程（`get_context() is None` 断言过）起真实 `scheduled.run_cycle()`（真 boto3 客户端 + 假 S3 HTTP server，合成 key `recording/SECRET-VERIFY-KEY.mp3`、桶、endpoint、凭据）→ imported=1、DEBUG 记录无 key/桶/前缀/endpoint/`Authorization`/`AWS4-HMAC`/`Signature`/`fake-verify-*`（含 download transfer 线程）、无 bucket 泄漏、botocore/boto3/s3transfer/urllib3/httpx DEBUG 无 `recording/`；随后同线程（新线程执行普通 boto3 list/head）DEBUG 恢复（leak 条数>0 且含 key/bucket/Authorization，非静默）；`s3_log_quiet.is_quiet() is False`；手动 `import_keys` 保留 DEBUG（botocore/s3transfer 记录可见且含敏感字段）。`04-impl/T04-notes.md` SPR-21 探针输出同为 leaks=0/恢复 17 条/手动 8 条 |
| D1 | defense_audit 1 | PASS | `test_cp3_verify_logic.py::test_d1_job_quiet_reads_the_job_fields_directly`（缺 `job_type` 的 SimpleNamespace 触发 AttributeError 不再回落；summarize+catch_up=true 进入 quiet、transcribe 不进入、坏 JSON params 不进入）；`tests/test_t04_fixes_log.py` 7 passed |
| M7 | #7 | PASS | `test_cp3_verify_logs.py::test_m7_json_parser_error_holds_length_only_in_quiet_and_keeps_text_manually`（quiet 下 ERROR 只含 `(N chars)` 无正文；非 quiet 原文含 `SECRET-VERIFY-BAD-JSON`） |
| M8 | #8 | PASS | `test_cp3_verify_logic.py::test_m8_start_survives_a_baseline_write_error`（ensure_since 抛错 → `start()` 返回 True 且线程 start 被调用） |
| M9 | #9 | PASS | `test_cp3_verify_logic.py::test_m9_catch_up_finish_keeps_null_and_existing_completed_at`（catch_up=True 且 completed_at NULL 保持 NULL；有原值保留原值；普通 finish 仍写 now） |
| M10 | #10 | PASS | `test_cp3_verify_logic.py::test_m10_cancel_of_a_catch_up_keeps_completed_and_the_transcript`（参数化转写 `[]`/空串/None/普通文本 4 例：settle_recording 返回 kept、status COMPLETED、completed_at 原值、转写原样、无导出/Inquire/finish_processing） |
| M11 | #11 | PASS | `test_cp3_verify_logic.py::test_m11_reprocess_snapshot_is_taken_under_the_lock_before_clearing`（spy `snapshot_for_reprocess` 时 `summary_job_slot._IN_TRANSACTION.get()` 为 True；job.restore_state 含清空前的 `"summary": "Old summary"`） |
| M12 | #12 | PASS | `test_cp3_verify_logic.py::test_m12_non_latin_name_boundary`（6 例：`Анна`/`АннаМария` False、`привет Анна!` True、`我叫Tom，开会` True、`tomorrow` False、`我们请renée发言` True、`Анна` True）；既有边界表（test_auto_speaker_naming_flow.py）全过 |
| M13 | #13 | PASS | `test_cp3_verify_logic.py::test_m13_non_string_answers_keep_speaker_labels_only_empty_gets_placeholder`（真实 `_sanitize_identified_map` 输出：None/5 → 省略键 → 保留 SPEAKER_00/01；`""` → 占位名；Tom → Tom）；`test_contextual_speaker_labelling.py` 通过 |
| M14 | #14 | PASS | `test_cp3_verify_logic.py::test_m14_participants_merge_keeps_existing_names_and_dedupes`（已有 `Uploader, Dana` + 真名 Tom/Dana → `Uploader, Dana, Tom` 去重保留） |
| M15 | #15 | PASS（附 1 条风险观察，交 ④） | `test_cp3_verify_logic.py::test_m15_read_transaction_is_ended_before_the_identification_call`：spy 证实 `_end_transaction_before_external_call` 前 in_tx=True、后 in_tx=False（旧读事务被结束）；**实测观察**：随后 `owner.id` 访问（owner 因 commit 过期）重开一个短读事务，`identify_speakers_from_transcript` 入口 `db.session().in_transaction()` 仍为 True（测试内 `entry_tx is True` 断言记录该观测）。旧事务已提交且不持写锁，未证实「该新读事务跨越外部调用落库」，但严格「外部调用前无活动事务」未达成——按 finding #15 的意图（结束长读事务）判 PASS 附注，交 ④ 决定是否回派实现（把 `owner.id` 提前取 / `expire_on_commit=False`） |
| M16 | #16 | PASS | `test_cp3_verify_catchup.py::test_m16_takeover_of_a_stale_importing_row_needs_an_expired_timestamp`（行读到已过期、心跳刚把 updated_at 续到 now-1s：`claim_row` 返 `oss_import_in_progress` 不接管；真过期：接管 attempts→2）；`test_oss_import_takeover.py` 全过 |
| M17 | #17 | PASS | `test_cp3_verify_catchup.py::test_m17_scheduler_skips_invalid_keys`（7 例：反斜杠/`..`/`..\`/超 1024 列/非白名单扩展名/非前缀 → skip；合法前缀 mp3 → 不 skip） |
| M18 | #18 | PASS | `test_cp3_verify_catchup.py::test_m18_already_imported_counts_as_skipped`（`_count_import_results` → (1, 1, 2)：imported+already_imported 记只 1 imported、1 skipped；failed+max_attempts 记 failed/skipped 各 1） |
| M19 | #21 | PASS | `test_cp3_verify_logic.py::test_m19_catch_up_failure_text_is_the_summary_generation_failed_format`（catch_up 任务失败（非 SummaryStepFailed 的 RuntimeError 从 generate_summary_only_task 抛出）→ summary 以 `[Summary generation failed:` 开头且含 `Error code: 500`、completed_at 原值、job failed） |
| M20 | #24 | PASS | `test_cp3_verify_logic.py::test_m20_describe_error_quiet_omits_the_provider_code`（quiet=True 不含 provider 自由 code 与 message；非 quiet 含；provider/status/length 保留） |
| S1 | spec F1 | PASS | `test_cp3_verify_logic.py::test_s1_the_dead_storage_guide_link_is_gone`（`system-settings.md` 无 `](storage.md)`）；`test_documented_defaults` 通过 |
| L4(c7) | 回派补充（监工 01:30） | PASS | `tests/test_t04_fixes.py::test_c7_enqueue_error_keeps_the_count_and_the_earlier_count_is_not_rolled_back`（L358–362）：抛错后 `db.session.expire_all()` 再 `db.session.get(Recording, second.id).auto_summary_attempts == 0`（从 DB 重读，不靠 mock 返回值/旧对象属性）；前一条已提交计数仍断言 `db.session.get(Recording, first.id).auto_summary_attempts == 1` 且 first 有 1 个 summarize job、second 0 job；docstring 与 05-tests（cp3_test_double_fix 节）写明按 L4 新语义「入队抛出不算一次计数，前一条已提交计数保持」——非迁就实现 |

## 新增复验用例与结果（文件路径 / 行数 / 用例数）
| 文件 | 行数 | 用例数 | 结果 |
|---|---|---|---|
| `tests/test_cp3_verify_logs.py` | 267 | 5 条（5 函数） | 全过 |
| `tests/test_cp3_verify_logic.py` | 274 | 20 条收集（12 函数；M10×4、M12×6 参数化） | 全过 |
| `tests/test_cp3_verify_catchup.py` | 315 | 17 条收集（10 函数；L5×2、M17×7 参数化） | 全过 |
| `tests/cp3_verify_support.py` | 131 | —（fixture/helper，无 test_ 函数） | 编译通过 |
- 合计新用例 **42 条全过**（`test_cp3_verify_logs.py` 5 + `test_cp3_verify_logic.py` 20 + `test_cp3_verify_catchup.py` 17，`--collect-only` 实测）；`tests/test_cp3_verify.py`（原单文件 895 行）已删除，仓库不留超 500 行测试文件。
- 执行命令（仓库外 shim `/tmp/df_t05/run_some.py`，`PYTHONUTF8=1 PYTHONIOENCODING=utf-8`）：
```
$ .venv/Scripts/python.exe /tmp/df_t05/run_some.py tests/test_cp3_verify_logs.py tests/test_cp3_verify_logic.py tests/test_cp3_verify_catchup.py -q -p no:warnings --tb=short
42 passed
$ ... --collect-only: logs 5 / logic 20 / catchup 17 = 42
$ .venv/Scripts/python.exe /tmp/df_t05/run_some.py tests/test_cp3_verify_*.py tests/test_suite_inventory.py -q -p no:warnings
44 passed in 12.75s   (含 test_suite_inventory 2 条：每个 test_*.py 至少收集一个用例)
```

## 回归计数（本轮实际执行）
| 批次 | 命令/范围 | 结果 |
|---|---|---|
| feature 全套 + 新复验 + inventory | `tests/test_catch_up_summary.py`、`test_scheduled_oss_autosummary.py`、`test_auto_speaker_naming.py`、`test_auto_speaker_naming_flow.py`、`test_t04_fixes.py`、`test_t04_fixes_log.py`、`test_t04_spr.py`、`test_t04_reverify.py`、`test_overall_regression.py`、`test_overall_regression_config.py`、`test_cp3_verify_logs.py`、`test_cp3_verify_logic.py`、`test_cp3_verify_catchup.py`、`test_suite_inventory.py` | **150 passed** |
| reprocess + job_queue 批 1 | `test_reprocess_rule.py`、`test_reprocess_follow_ups.py`、`test_reprocess_owner.py`、`test_reprocessing_service.py`、`test_reprocess_hotwords.py`、`test_job_actions_paths.py`、`test_job_actions_owner.py`、`test_job_queue_race_condition.py`、`test_gap_job_queue.py`、`test_finish_processing.py`、`test_job_cancel.py`、`test_summary_job_after_transcript.py` | **475 passed** |
| job actions + queue_clear + audit（不含 cov 同批） | `test_job_actions_paths.py`、`test_job_actions_owner.py`、`test_queue_clear.py`、`test_audit_log_recordings.py` | **64 passed** |
| cov queue + d564 + 日志/提示/JSON/speaker | `test_cov_job_queue.py`、`test_enqueue_pool_d564.py`、`test_log_content.py`、`test_recording_status_sets.py`、`test_regenerate_summary_prompt.py`、`test_summary_prompt_used.py`、`test_sharing_boundaries.py`、`test_json_parser_safety.py`、`test_json_preprocessing.py`、`test_speaker_assignment.py`、`test_speaker_labelling_task_more_paths.py`、`test_contextual_speaker_labelling.py`、`test_generic_speaker_labels.py`、`test_generic_speaker_cleanup.py` | **567 passed / 1 failed**（`test_generic_speaker_cleanup.py::test_concurrent_start_runs_the_cleanup_once` 既有 Windows 基线，见下） |
| naming/overall-config/filter/outcome/文档 | `test_auto_speaker_naming.py`、`test_auto_speaker_naming_flow.py`、`test_overall_regression_config.py`、`test_documented_defaults.py`、`test_recording_filters.py`、`test_recording_outcome_paths.py`、`test_recording_outcome_owner.py` | **104 passed** |
| oss import | `test_oss_import_concurrency.py`、`test_oss_import_date_dir.py`、`test_oss_import_dates.py`、`test_oss_import_job_delete.py`、`test_oss_import_ledger.py`、`test_oss_import_routes.py`、`test_oss_import_service.py`、`test_oss_import_takeover.py` | **147 passed** |
| infra + startup 单进程 | `test_env_config_contract.py`、`test_startup_single_instance.py`（`-k "not three_workers and not eight_workers and not every_worker_can_still_enqueue"`）、`test_recording_status_sets.py`、`test_log_content.py`、`test_recording_changes.py` | **72 passed, 3 deselected** |
| 既有基线失败复核 | `tests/test_generic_speaker_cleanup.py::test_concurrent_start_runs_the_cleanup_once` 在隔离基线 worktree（b14e110，与 c89d7fc 同源、无本 feature 改动）单独跑同样 FAILED（`schema_migrations.migration_id UNIQUE constraint failed` ×3；shim 注入 fcntl 后 `migration_lock` 不互斥）；本仓库单独跑 `test_generic_speaker_cleanup.py -k "not concurrent_start"` → 8 passed | **既有基线** |
- 说明：`test_queue_clear` 与 `test_cov_job_queue` 仍按要求不同批；两者各自在同批均全过（队列清单一文件 64 passed；cov 批除既有 cleanup 基线外全过）。

## 红线 / 行数 / 嵌套
- **C1/C2**：新测试/helper 只用合成值（`SECRET-VERIFY-*`、`verify-secret-bucket`、`verify-bucket`、`http://llm.test/v1`、假 S3 `127.0.0.1` 随机端口），无真实地址/键/桶/本机路径（`grep` 扫描无真实域名/IP/凭据）；`system-settings.md` 删除失效链接；新代码/测试不引入真实环境标识 → PASS。
- **行数净增**（`git diff --numstat c89d7fc -- src/`）：startup +15（≤20）、init_db +6、models/recording +5、job_actions +6/−2=4（486≤500）、job_cancel +22/−2=20（407）、job_queue +43/−23=20（≤20 顶格）、oss_import +12/−8、oss_import_ledger +34/−7=27（264）、recording_filters +29（133）、recording_outcome +5/−2=3（73）、reprocessing +75/−18=57（486）、speaker_identification +45/−8=37（469）、processing +60/−28=32（≤35）、error_text +16/−7=9（336）、json_parser +14/−1=13（269）；新模块 s3_log_quiet 119、summary_job_slot 205、summary_log_quiet 77、auto_speaker_naming 320、scheduled_oss_autosummary 426；新测试/支持文件（logs 267 / logic 274 / catchup 315 / support 131；其余 feature 测试 ≤500）。**全部在限内**。未改未登记文件：本单只新增 4 个测试/支持文件，`git diff c89d7fc --name-only -- tests/` 无既有测试文件改动；`src/` 改动清单与 06-review-fixes.md「R1 实改文件登记」一致（15 个既有文件 + 5 个新模块）。
- **嵌套**：新测试 AST 最大 3（`test_cp3_verify_logs.py::_l7_leaks` 3；logic/catchup ≤2）；support `w` 4（try/finally 异常安全包装口径，与既有 `summary_job_slot.summary_write_transaction` 4、`s3_log_quiet.quiet_s3_logs` 4 同口径，按控制流分支计 2）；`summary_log_quiet` 2、`auto_speaker_naming` 3、`scheduled_oss_autosummary` 3 → 满足 ≤3 口径（try/with 异常安全包装如实记录交 ④）。

## 未实证项（交 ④，非免责清单）
1. 正式环境开启 `OSS_AUTO_IMPORT_SCHEDULED=true`（需用户同意）、真实 PG / 真实 OSS / 真实 LLM/ASR：沿用整体回归节说明（全离线 mock/假 S3；PG 行锁未实测）。
2. L2/L4/L5/L6 修复后并发竞态的跨连接/跨进程并发（本轮只做了同进程/顺序与「候选查询→入队之间」注入；T04 既有 C8 两连接用例与 reverify 并发用例仍过）。真实 PG 行锁下的 L2 行锁内重查、L5 行写锁、L6 终态派发竞争未在 PG 上实测。
3. `.venv/Scripts/python.exe` 下 3 个 `test_startup_single_instance` 多进程用例（既有 Windows 缺 fcntl 基线）未在 Linux/CI 复核。
4. 全仓库未在轮次内重跑的既有套件（`test_page_assets` 等）沿用整体回归节。
5. `tests/cp3_verify_support.py` 非 `test_` 前缀（pytest 不收集；`test_suite_inventory.py` 只扫 `test_*.py` 并已过）。

## notes（给队长/④）
1. **结论：cp3_verify PASS**。L1–L7、D1、M7–M21、S1 逐项有实证；新 42 条用例全过；feature 全套 + 新复验 + inventory 150 passed；回归 5 批合计 150+475+64+567+104+147+72 = **1579 passed**（叠加批内计数按执行批次，含跨批重复的 2 个 job_actions 文件已按各自批次计），1 failed 为既有 Windows 基线（`test_generic_speaker_cleanup.py::test_concurrent_start_runs_the_cleanup_once`，未改基线 worktree 同样失败，非本轮引入）。
2. **L4/c7 回派补充核对**：`test_c7` 已从 DB 重读断言 second 0 / first 1、保留「前一条已提交计数不回滚」；docstring 与 05-tests cp3_test_double_fix 节写明 L4 新语义，不是迁就实现。L4 行为变化（enqueue 抛错不再消耗自动摘要预算）继续以 3 条用例锁定。
3. **L7 实证**：假 S3 + 真 boto3 客户端 + 全新无线程 botocore context 起真实 `scheduled.run_cycle()`（list+HEAD+download transfer 线程）→ DEBUG 0 泄漏（key、桶、前缀、endpoint、Authorization/Signature/AWS4/凭据、`original filename` 类行均被 withheld）；**scope 退出后同线程普通 boto3 list/head DEBUG 恢复**（leak 条数 >0，含 key/桶/Authorization，非静默）；手动 `import_keys` 保留 DEBUG（botocore/s3transfer 可见）。`src.app` / `src.utils.audio_conversion` 的 `original filename` DEBUG 在 scope 内 withheld 属 L7 扩展范围（② 已在 notes 7 登记，队长 23:40 裁决接受）。
4. **M15 风险观察（非 FAIL，交 ④）**：`auto_speaker_naming` 在 `_end_transaction_before_external_call(recording)` 之后访问 `owner.id`（`owner` 因 commit 过期）会重开一个短读事务，识别调用入口 `in_transaction()` 实测为 True（`test_m15` 内 `entry_tx is True` 断言锁定观测）。先前的读事务（含 `_eligible`/`_owner_if_admin` 打开的那段）已被结束且当时无写锁；识别后 `_recording_deleted` + 重读写回逻辑仍过。严格口径下「外部调用前 0 事务」未完全满足（owner.id 读）；**未证实**该短读事务会跨越外部调用落库/持锁——请 ④ 决定是否回派实现（提前取 `owner.id` 或 `expire_on_commit=False`，属 ② 生产改动，③ 不改）。
5. **嵌套口径（交 ④）**：新 support `w` 与既有 `summary_job_slot.summary_write_transaction`、`s3_log_quiet.quiet_s3_logs` 按 `if/for/while/with/try` 全计为 4，按控制流（不计 try/with 异常包装）为 2；沿用 T04 复验口径，未改实现。
6. `test_generic_speaker_cleanup.py::test_concurrent_start_runs_the_cleanup_once` 是既有 Windows 基线（shim 注入 fcntl 后 `migration_lock` 不互斥使 `run_once` 并发插入撞唯一约束）；未改该测试、未加入任何豁免，仅如实记入既有基线。
7. 未改 STATE/03-tickets/04-impl notes/06-review-*.json/DEFERRED；未 commit/push；临时 shim 在仓库外 `/tmp/df_t05/run_some.py`、`/tmp/df_t04/`。

---

# CP3 R2 cp3_test_double_fix 测试侧修正（2026-12-31）

## 本轮任务与范围
- 任务：**CP3 R2 修复轮测试侧修正 `dispatch.task=cp3_test_double_fix`**（`phase=review`、`fix_round=2`、`dispatch: {active_role: tester, ticket: none, round: 0, task: cp3_test_double_fix}`）。PASS 只代表测试断言/夹具修完，**回队长，不进入复审**（最终确认由后续 `cp3_verify` 与 ④ R2 双轴）。
- 依据：`06-review-fixes.md`「R2 修复行」（R2-L3/M9/L6/M15/NEST/L7b）；`06-review-logic-R1.json` finding（L3 早退卡 SUMMARIZING、M9 失败出口 NULL、L6 失败终态 deferred、M15 观察、L7b staging 路径）；`06-review-spec-R1.json` finding #1（L3）；`04-impl/T04-notes.md`「CP3 R2 修复」；`STATE.md` history（2026-12-31T03:16 / 03:20 / 04:32 / 04:55 / 04:58 各条）。
- 测试口径：**非前端 UI 类**（纯后端状态机/队列/日志）。
- 写入边界：只改 `tests/**`（新增 `tests/test_cp3_verify_r2.py` + 修改 `tests/test_cp3_verify_catchup.py`、`tests/test_cp3_verify_logic.py`）与本文件；**未改任何 `src/**`**；未 commit/push/stash/checkout/reset；未动 STATE / 04-impl notes / 06-review-*.json / DEFERRED / delivery-platform-sync / `.venv`；shim 在仓库外 `/tmp/df_t05/run_some.py`。

## 改动清单（逐条）
| # | 文件 / 用例 | 改动 | 依据 |
|---|---|---|---|
| 1 | `tests/test_cp3_verify_logic.py::test_m15_read_transaction_is_ended_before_the_identification_call` | `assert seen.get('entry_tx') is True` → `is False`；docstring 改为 R2 契约（owner_id 在结束事务前取，identify 入口不再开事务）；保留 `before_end is True and after_end is False` | R2-M15（② 实测 entry_tx 由 True 变 False） |
| 2 | `tests/test_cp3_verify_catchup.py::test_l3_worker_skips_catch_up_when_a_usable_summary_arrived`（收紧）+ `::test_l3_early_exit_keeps_a_null_completed_at_and_all_side_effects_off` | 收紧 L3：`status == 'COMPLETED'`、`completed_at` 原值（含 NULL）、`summary`/`error_message`/`summary_prompt_used` 不变、export/inquire/events/shares/notices/llm 全 0、job completed | R2-L3（06-review-fixes 断言列） |
| 3 | `tests/test_cp3_verify_r2.py::test_l3_early_exit_writes_nothing_when_the_recording_is_deleted_or_reused`（参数化 deleted / reused） | 删/复用注入（独立连接 DELETE / DELETE+INSERT 同 id 新上传）→ 不写回：删除则无行；复用则新上传保持 title/status/transcription/completed_at/summary 原样，且原 catch_up job 被队列丢弃、不 re-queue；`llm_config.is_configured` 与 `call_llm_completion` 均未被调用（证明在早退分支命中 `_check_recording_before_commit`，非 LLM 失败路径） | SPR-29(2) 身份校验 |
| 4 | `tests/test_cp3_verify_r2.py::test_m9_catch_up_failure_keeps_completed_at_null_or_original`（参数化 completed_at = COMPLETED_AT / None） | catch_up job 失败（`generate_summary_only_task` 抛带 `Error code: 500` 的 RuntimeError）→ 终态 `status == 'COMPLETED'`、completed_at 有值保原值 / NULL 仍 NULL、job failed、无 LLM 调用 | R2-M9（失败出口 keep_completed_at） |
| 5 | `tests/test_cp3_verify_r2.py::test_l6_after_transcription_failure_queues_the_deferred_summary_once` | 普通 after_transcription 摘要失败 + 运行期 defer（`follow_up_summary_user_id` 设值）→ 终态恰 1 条活跃后继（summarize、queued、id 不同）、被失败 job 为 failed、`follow_up_summary_user_id` 清空、`recording.status == 'SUMMARIZING'`（后继入队所致，符合 SPR-29(1) 顺序）；再次 `dispatch_deferred_follow_up` 不产生第 3 条 | R2-L6 + SPR-29(1) |
| 6 | `tests/test_cp3_verify_r2.py::test_l6_catch_up_failure_queues_the_deferred_summary_once` | catch_up 失败 + 运行期 defer → 同上（后继 summarize queued、status SUMMARIZING、deferred 清空、completed_at 原值、无重复）；对照既有成功终态两条用例（`test_l6_*`）已覆盖「成功仍一次」 | R2-L6 |
| 7 | `tests/test_cp3_verify_logs.py::test_l7b_scheduled_import_debug_withholds_staging_paths_and_manual_keeps_them` | 假 S3 + 真 boto3 + 全 root DEBUG 捕获 + 全新无线程 botocore context 线程起 `scheduled.run_cycle()`（真实 list/HEAD/download/ingestion/ffprobe）：DEBUG 记录无 `speakr_oss_import_` / 盘符绝对路径（`[A-Za-z]:\\` 或 `:/`）/ 对象 key / 桶 / endpoint / Authorization/Signature/AWS4/凭据；`withheld` 计数 > 0；随后同线程手动 `import_keys` 新对象仍保留 staging 路径 DEBUG（`_LOCAL_DEBUG` 不再 quiet）；scope 退出 `is_quiet() is False`；同线程普通 boto3 DEBUG 恢复（既有 L7 用例已证，此处不重复） | R2-L7b |

## 结果（用例矩阵，均已真实执行）
| # | 用例 | 结果 |
|---|---|---|
| 1 | `test_cp3_verify_logic.py::test_m15_read_transaction_is_ended_before_the_identification_call`（`entry_tx is False`） | PASS |
| 2 | `test_cp3_verify_catchup.py::test_l3_worker_skips_catch_up_when_a_usable_summary_arrived`（status==COMPLETED、completed_at 原值、summary/error_message/prompt 不变、export/inquire/events/shares/notices/llm 全 0、job completed） | PASS |
| 2b | `test_cp3_verify_catchup.py::test_l3_early_exit_keeps_a_null_completed_at_and_all_side_effects_off`（completed_at NULL 保持 NULL、无副作用） | PASS |
| 3 | `test_cp3_verify_r2.py::test_l3_early_exit_writes_nothing_when_the_recording_is_deleted_or_reused[deleted/reused]`（2 条：注入点 `_check_recording_before_commit` 前经独立连接删行 / 删行+同 id 新上传；无 LLM 调用、无写回、job 被队列丢弃、复用行保持新上传原样） | PASS ×2 |
| 4 | `test_cp3_verify_r2.py::test_m9_catch_up_failure_keeps_completed_at_null_or_original[original/null]`（2 条：COMPLETED、completed_at 原值/NULL、summary 为 `[Summary generation failed: …]` 含 Error code: 500、job failed、恰 1 条 job） | PASS ×2 |
| 5 | `test_cp3_verify_r2.py::test_l6_after_transcription_failure_queues_the_deferred_summary_once`（失败终态恰 1 条活跃后继 summarize/queued（id 不同、user 为 owner）、旧 job failed、deferred 清空、录音 SUMMARIZING、summary 失败文本、再次 dispatch 无第 3 条） | PASS |
| 6 | `test_cp3_verify_r2.py::test_l6_catch_up_failure_queues_the_deferred_summary_once`（同上 + completed_at 原值 COMPLETED_AT） | PASS |
| 7 | `test_cp3_verify_logs.py::test_l7b_scheduled_import_debug_withholds_staging_paths_and_manual_keeps_them`（无线程 context 起 run_cycle imported=1；DEBUG 无 `speakr_oss_import_`/盘符路径/对象 key；withheld>0 且含 src.app/src.utils.ffprobe/src.utils.ffmpeg_utils/src.utils.audio_conversion；is_quiet() False；手动 import_keys 保留 staging 路径 DEBUG） | PASS |

## 执行命令与关键输出（仓库外 shim `/tmp/df_t05/run_some.py`，`PYTHONUTF8=1 PYTHONIOENCODING=utf-8`）
```
$ .venv/Scripts/python.exe /tmp/df_t05/run_some.py tests/test_cp3_verify_catchup.py tests/test_cp3_verify_logic.py tests/test_cp3_verify_logs.py tests/test_cp3_verify_r2.py tests/test_suite_inventory.py -q --tb=short -p no:warnings
52 passed in 13.70s
$ ... tests/test_cp3_verify_r2.py -q --tb=short -p no:warnings
6 passed in 6.45s
$ ... tests/test_cp3_verify_logs.py -q --tb=short -p no:warnings
6 passed in 8.23s
$ ... --collect-only tests/test_cp3_verify_r2.py catchup logic logs
50 tests collected (r2 6 / catchup 18 / logic 20 / logs 6 — 原 42 → 50；r2 新增 6 条，catchup 17→18，logs 5→6)
$ ... tests/test_t04_fixes.py tests/test_catch_up_summary.py tests/test_reprocess_follow_ups.py tests/test_job_queue_race_condition.py tests/test_gap_job_queue.py tests/test_finish_processing.py tests/test_job_cancel.py tests/test_summary_job_after_transcript.py -q --tb=short -p no:warnings
357 passed in 22.72s
$ ... tests/test_cov_job_queue.py -q --tb=short -p no:warnings     (单独跑，不与 test_queue_clear 同批)
107 passed in 9.94s
$ ... tests/test_auto_speaker_naming.py tests/test_auto_speaker_naming_flow.py tests/test_scheduled_oss_autosummary.py tests/test_overall_regression.py tests/test_overall_regression_config.py -q --tb=short -p no:warnings
61 passed in 19.58s
$ ... tests/test_oss_import_concurrency.py tests/test_oss_import_date_dir.py tests/test_oss_import_dates.py tests/test_oss_import_job_delete.py tests/test_oss_import_ledger.py tests/test_oss_import_routes.py tests/test_oss_import_service.py tests/test_oss_import_takeover.py -q --tb=short -p no:warnings
147 passed in 64.42s (0:01:04)
$ ... tests/test_t04_fixes_log.py tests/test_t04_spr.py tests/test_t04_reverify.py tests/test_t04_fixes.py -q --tb=short -p no:warnings
36 passed in 8.56s
```
- 合计：**52（cp3_verify 全套 + inventory）+ 357 + 107 + 61 + 147 + 36 = 760 passed / 0 failed / 0 skipped / 0 BLOCKED**（t04_fixes 在 357 批与 36 批各跑一次，按执行计）。未出现既有 Windows 基线失败（本批未跑 startup 多进程 / generic_speaker_cleanup）。
- 基线对照：改前 `test_cp3_verify_logic.py::test_m15…` 为 1 failed（M15 修后 entry_tx=False），修改后转绿；L3 旧断言 `!= 'FAILED'` 收紧为 `== 'COMPLETED'` 且实测 PASS。
- 行数 / 嵌套：`tests/test_cp3_verify_r2.py` 243、`test_cp3_verify_catchup.py` 354、`test_cp3_verify_logic.py` 272、`test_cp3_verify_logs.py` 359，均 ≤500；AST 嵌套（计 if/for/while/with/try）r2 3、catchup 2、logic 2、logs 3，≤3。
- 红线：未碰 `src/**`（`git status` 中 src 改动与 ② R2 交回一致，未新增）；未 commit/push/stash/checkout/reset；未动 STATE/notes/06-review-*.json/DEFERRED；测试只用合成值（`SECRET-VERIFY-*`、`OBJKEY-R2B`、`verify-secret-bucket`、假 S3 随机端口、`@local.test` 用户），未写入本机真实路径/凭据（L7b 断言的盘符正则为匹配式非真实路径）。

## 复跑中发现 / open questions（交队长）
1. **`test_l3_early_exit_writes_nothing_…` 的注入方式**：与 ② 探针（写前删除导致 flush 的 `StaleDataError` → `RecordingDeletedDuringJob` 被 `generate_summary_only_task` 的 `except RecordingDeletedDuringJob: raise` 分支重抛、队列按既有「录音已删」分支丢 job）一致。首次尝试用「提前在独立连接删行」时，本用例的早退分支先读 recording 后由 `llm_config` 等引入的提交点使 flush 失败路径不同（OperationalError 等），故改为在 `_check_recording_before_commit` 调用前注入（删行/删行+同 id 新上传），语义等价于 #597/#746 的「检查提交前被并发删/复用」。reused 注入的新行 created_at 不复用旧时间，`_recording_deleted` 按 created_at 判被复用 → 拒绝写回（与 #597 一致）。
2. **`test_l6_after_transcription_failure…` 中 completed_at**：R2-M9 仅让 catch_up 失败出口 `keep_completed_at`；普通 after_transcription 失败仍走 `mark_completed(keep_error=True)` 写当前时间（`test_summary_job_after_transcript::test_a_failed_summary_leaves_the_recording_completed_with_its_transcript` 契约），故本用例断言 `completed_at is not None` 而非原值。
3. 未改 `test_cp3_verify_catchup.py` 里既有成功终态 L6 两条用例；成功终态「仍一次」由它们与 `test_l6_*_failure` 的二次 dispatch 断言共同覆盖。
4. 本单仅 `cp3_test_double_fix`；L3/M9/L6/M15/L7b 的最终复验与 ④ R2 双轴复审由队长后续单派。

---

# CP3 R2 cp3_verify 最终复验（2026-12-31）

## 本轮任务与范围
- 任务：**CP3 R2 修复轮最终复验 `dispatch.task=cp3_verify`**（`phase=review`、`fix_round=2`、`dispatch: {active_role: tester, ticket: none, round: 0, task: cp3_verify}`）。只做最终复验，不改测试替身/夹具/实现；本单**未新增/修改任何 `tests/**` 文件**（仅追加本小节到 `05-tests.md`）。
- 依据：`06-review-fixes.md`「R2 修复行」（R2-L3/M9/L6/M15/NEST/L7b/SYNC/DOC）；`06-review-logic-R1.json` findings（L3 high、L6 medium、L7b low、M15 low performance、M9 medium）；`06-review-spec-R1.json` findings（L3 high、DOC high、SYNC low）；`04-impl/T04-notes.md`「CP3 R2 修复」节；`STATE.md` history（2026-12-31T04:32 / 04:50 / 04:55 / 04:58 / 05:09 各条）。
- 测试口径：**非前端 UI 类**（纯后端状态机/队列/日志/导入）。
- 边界：未改 `src/**`、config、docs（只追加本小节）；未 commit/push/stash/checkout/reset；未动 STATE / notes / 06-review-*.json / DEFERRED / `.venv`。临时探针在仓库外 `/tmp/df_t05/`（用完未入库）。

## 本轮覆盖摘要（R2 行 → 结论）
| R2 项 | 结论 | 证据指针 |
|---|---|---|
| R2-L3（high） | 已实证 PASS | 代码核对 + `test_cp3_verify_catchup.py` 2 条 + `test_cp3_verify_r2.py` deleted/reused 2 条 + 探针 `probe_l3_sideeffects.py` |
| R2-M9（medium） | 已实证 PASS | `test_cp3_verify_r2.py` original/null 2 条 + `test_cp3_verify_logic.py::test_m9…` + `test_summary_job_after_transcript.py` |
| R2-L6（medium） | 已实证 PASS | `test_cp3_verify_r2.py` 2 条（after_transcription/catch_up 失败+defer）+ `test_cp3_verify_catchup.py` 成功 2 条 + `test_reprocess_follow_ups.py` + 探针 `probe_l6_order2.py` |
| R2-M15（low） | 已实证 PASS | `test_cp3_verify_logic.py::test_m15…`（entry_tx False）+ 探针 `probe_m15_detail.py`（真 identify 入口 tx=False） |
| R2-NEST（low） | 已实证 PASS（AST 实算） | `quiet_s3_logs` 2、`_run_claimed_job` 8=基线 8（未加深）；其余见下 |
| R2-L7b（low） | 已实证 PASS | `test_cp3_verify_logs.py` L7b + L7 两条（假 S3 + DEBUG，假服务离线，非真实 OSS） |
| R2-SYNC（low，队长） | **部分完成，未完全关闭**（残留旧措辞，交队长回写；非测试 FAIL） | `03-tickets.md:13` 尾注 + `01-spec.md` AC-4；`03-tickets.md:13` ① 与 `:17` 旧句仍在 |
| R2-DOC（high） | 已实证 PASS | 全 feature 文档严格正则扫描 0 真实路径；仅 grep 正则命令本身与 `suggestion_code` 代码换行 |
| 回归 | 1436 passed / 4 failed（均既有 Windows 基线，基线 worktree b14e110 复现） | 见「回归计数」 |
| 红线 C1/C2 / 行数 / 嵌套 | PASS / 全部在限 / 见 R2-NEST | 见「红线 / 行数 / 嵌套」 |
| 未实证（非免责） | 真实 OSS/LLM/ASR/PG、正式环境开关（需用户同意）、R2-SYNC 队长回写 | 见「FAIL / 未实证项」 |

## 逐项结果（R2 行）
| # | R2 项 | 结论 | 证据（读代码 + 实跑） |
|---|---|---|---|
| R2-L3 | 早退：`mark_completed(keep_completed_at=True, keep_error=True)` → `_check_recording_before_commit` → commit，不调 `finish_processing`/`_rewrite_summary_exports` | **PASS** | `src/tasks/processing.py:812-816` 代码核对：早退只 3 行且无 `finish_processing`/export 调用；`tests/test_cp3_verify_catchup.py::test_l3_worker_skips_catch_up_when_a_usable_summary_arrived`（status==COMPLETED、completed_at==COMPLETED_AT、summary/error_message/summary_prompt_used 不变、export/inquire/events/shares/notices/llm 全 0、job completed）PASS；`::test_l3_early_exit_keeps_a_null_completed_at_and_all_side_effects_off`（completed_at NULL 保持 NULL、无 export/inquire/notices/llm）PASS；`tests/test_cp3_verify_r2.py::test_l3_early_exit_writes_nothing_when_the_recording_is_deleted_or_reused[deleted/reused]`（独立连接删行 / 删行+同 id 新上传 → 无写回、原 job 被队列丢弃、新行原样、未进 LLM 分支）PASS×2；独立探针 `/tmp/df_t05/probe_l3_sideeffects.py`：带 `summary_prompt_used`、`error_message` 原值对照 → 均不变、export/inquire/llm/events/shares/notices 全 `[]`、job completed |
| R2-M9 | catch_up 失败终态 `keep_completed_at=catch_up`、`keep_error=True`；NULL 保持 NULL、原值保持；非 catch_up 失败仍写 now | **PASS** | `src/services/job_queue.py:994-995` 核对；`tests/test_cp3_verify_r2.py::test_m9_catch_up_failure_keeps_completed_at_null_or_original[original/null]` PASS×2（COMPLETED、completed_at 原值/NULL、summary `[Summary generation failed: …]` 含 Error code: 500、job failed）；`tests/test_cp3_verify_logic.py::test_m9_catch_up_finish_keeps_null_and_existing_completed_at`（含非 catch_up finish 仍写 now）PASS；`tests/test_summary_job_after_transcript.py`（非 catch_up 失败契约）随回归 PASS；探针 L6 catch_up 失败（completed_at=NULL）实测终态 `completed_at=None` |
| R2-L6 | 摘要 job 失败终态保留运行期 deferred 并在收尾/通知之后派发恰一条后继（after_transcription 失败、catch_up 失败）；成功仍一次；取消保持既有契约 | **PASS** | `src/services/job_queue.py:985-987`（仅非摘要组清 deferred）、`:1055-1056`（失败终态在 `_finish_auto_summary`/通知之后 `dispatch_deferred_follow_up`）、`:845`（成功终态强制在 `_settle_handed_off`/通知之后派发）核对；`tests/test_cp3_verify_r2.py::test_l6_after_transcription_failure_queues_the_deferred_summary_once`、`::test_l6_catch_up_failure_queues_the_deferred_summary_once` PASS（恰 1 条活跃 summarize 后继 queued、旧 job failed、deferred 清空、录音 SUMMARIZING、再次 dispatch 无第 3 条）；`tests/test_cp3_verify_catchup.py::test_l6_deferred_follow_up_is_queued_after_a_summarize_job_ends`、`::test_l6_m21_deferred_follow_up_is_queued_after_a_catch_up_job_ends`（成功终态仍一次）PASS；`tests/test_reprocess_follow_ups.py` 全量（含 `test_a_cancel_drops_the_deferred_summary` 取消清 deferred 的既有契约）PASS；独立探针 `/tmp/df_t05/probe_l6_order2.py`：after_transcription 失败 + 运行期 defer → 顺序为 `finish_auto_summary_done → emit_failure_notices → emit_completion_notices`（派发在后），jobs=[failed, queued]，终态 SUMMARIZING |
| R2-M15 | `auto_speaker_naming` 在 `_end_transaction_before_external_call` 前取 `owner_id`；identify 入口不再重开读事务 | **PASS** | `src/services/auto_speaker_naming.py:288-299` 核对（`owner_id = owner.id`、`template = _placeholder_template(owner)` 均在结束事务前）；`tests/test_cp3_verify_logic.py::test_m15_read_transaction_is_ended_before_the_identification_call`（`before_end True`/`after_end False`/`entry_tx False`）PASS；独立探针 `/tmp/df_t05/probe_m15_detail.py`（真 `identify_speakers_from_transcript` 入口计 `in_transaction()`）：`BEFORE_END tx=True → AFTER_END tx=False → IDENT_CALLED tx=False user_id=<int>` |
| R2-NEST | `quiet_s3_logs` 控制流嵌套 ≤3；`_run_claimed_job` 不加深 | **PASS** | AST（计 if/for/while/with/try）实算：`quiet_s3_logs` 2（R1 为 4，已降）；`job_queue._run_claimed_job` 现 8 vs 基线 c89d7fc（隔离基线文件同法解析）8 —— 未加深（R1 记 8→现 8；按控制流口径同降）。另：`generate_summary_only_task` 3、`auto_name_speakers` 3、`finish_processing` 2、`summary_write_transaction` 4（含 try/with；R2 未动）、`dispatch_deferred_follow_up` 1、`queue_catch_up_summary` 1、`run_deferred_follow_up_summary` 1；无新增过度防御回落（读 `src/services/s3_log_quiet.py` 与 R2 diff 确认） |
| R2-L7b | 假 S3 + DEBUG、全新无线程 context 线程起 `scheduled.run_cycle()` → DEBUG 无 `speakr_oss_import_`/盘符/绝对路径/对象 key；ffprobe/ffmpeg/audio_conversion withheld；手动 `import_keys` 保留 staging 路径 DEBUG；scope 退出后同线程普通 boto3 恢复 | **PASS** | `tests/test_cp3_verify_logs.py::test_l7b_scheduled_import_debug_withholds_staging_paths_and_manual_keeps_them` PASS（无线程 context 起 run_cycle imported=1、leaks=[]、withheld>0 含 src.app/src.utils.ffprobe/src.utils.ffmpeg_utils/src.utils.audio_conversion、is_quiet() False、手动 import_keys 保留 staging 路径 DEBUG）；`::test_l7_scheduled_import_debug_is_quiet_including_the_transfer_thread_and_restores` PASS（全新线程跨 transfer 线程 0 泄漏、退出后新线程普通 boto3 list/head DEBUG 恢复含 key/bucket/Authorization、手动保留）；`src/services/s3_log_quiet.py:36-38` `_LOCAL_DEBUG` 含 `src.utils.ffprobe`/`src.utils.ffmpeg_utils` 等核对 |
| R2-SYNC | 票面/规格同步 K6、L4、AC-4 活跃 job 口径（fix_owner=队长，收口时回写） | **部分完成（残留交队长，非测试 FAIL）** | `03-tickets.md:13` 行末已补「补：R2 队裁回写 2026-12-31 —— K6 … nullcontext … 行写锁串行；L4 … 撤回本次 +1」；`01-spec.md` AC-4 已写「实现按 `summarize` + `reprocess_summary` 两类共享一个活跃槽，R2 回写」；**但同文件正文仍有旧措辞未删**：`03-tickets.md:17` 验收条件 C 仍写 `enqueue 抛错仍保留 +1、前一条计数不丢`（与行末 L4 补注并存的旧句），`03-tickets.md:13` ① 仍写 `在 job_queue.enqueue 的同一把 _enqueue_lock 内`（补注已说明 K6 例外）。按 `06-review-fixes.md` R2-SYNC「队长收口时回写」口径，本项尚未完全闭环：旧措辞与新补注并存、字面矛盾，须队长收口时删改 `03-tickets.md:13` ① 与 `:17` 验收条件 C 的旧句；代码/测试已按新口径（L4 3 条期望、L4 复验用例、K6 批注），不构成测试侧 FAIL，但队长回写完成前本项记为**未完全关闭** |
| R2-DOC | 04-impl notes / 05-tests.md / 06-review-*.json 无本机绝对路径/用户名泄漏 | **PASS** | `04-impl/*.md` 严格正则 `[A-Za-z]:[\\/][A-Za-z0-9_.]|/Users/[A-Za-z0-9]|/home/[A-Za-z0-9]|<本机用户名>` → 0 命中；`06-review-fixes.md` 0 命中；`06-review-logic-R1.json` / `06-review-logic.json` 命中均为 `suggestion_code` 内的 `if ...:\n` 换行/代码（非路径）；`05-tests.md` 命中全部为既有「红线扫描」grep 正则命令本身（如 `grep -nE "E:\\\\|C:\\\\|/Users/|...|password=..."`（含用户名/盘符匹配式的扫描命令本身）），无真实路径；`06-review-spec-R1.json` 无命中 |

## 回归计数（真实执行，仓库外 shim `/tmp/df_t05/run_some.py`，`PYTHONUTF8=1 PYTHONIOENCODING=utf-8`，环境为 Windows 缺 fcntl shim，单命令 timeout）
| 批次 | 文件 | 结果 |
|---|---|---|
| CP3 全套 + inventory | `test_cp3_verify_catchup.py`(18) `test_cp3_verify_logic.py`(20) `test_cp3_verify_logs.py`(6) `test_cp3_verify_r2.py`(6) `test_suite_inventory.py`(2) | **52 passed**（50 cp3 + 2 inventory；collect 50 tests）13.23s |
| CP3 全套（再跑） | 上 4 文件 | **50 passed** 9.92s |
| 受影响 reprocess | `test_reprocess_follow_ups.py` `test_reprocess_rule.py` `test_reprocess_owner.py` `test_reprocessing_service.py` | **287 passed** 18.63s |
| job/finish/cancel | `test_job_actions_paths.py` `test_job_actions_owner.py` `test_job_queue_race_condition.py` `test_gap_job_queue.py` `test_finish_processing.py` `test_job_cancel.py` `test_summary_job_after_transcript.py` | **182 passed** 22.86s |
| cov（单独跑，不与 queue_clear 同批） | `test_cov_job_queue.py` | **107 passed** 9.98s |
| 摘要/人名/调度/overall/t04/cp3 | `test_auto_speaker_naming.py`(22) `test_auto_speaker_naming_flow.py`(18) `test_catch_up_summary.py`(9) `test_scheduled_oss_autosummary.py`(15) `test_overall_regression.py`(4) `test_overall_regression_config.py`(4) `test_t04_fixes.py` `test_t04_fixes_log.py` `test_t04_spr.py` `test_t04_reverify.py` + 4 个 cp3 文件 + inventory | **158 passed** 28.98s |
| feature 套件（不含 cp3） | `test_auto_speaker_naming.py` `test_auto_speaker_naming_flow.py` `test_catch_up_summary.py` `test_scheduled_oss_autosummary.py` `test_overall_regression.py` `test_overall_regression_config.py` `test_t04_fixes.py` `test_t04_fixes_log.py` `test_t04_spr.py` `test_t04_reverify.py` | **106 passed** 21.93s |
| OSS import 8 文件 | `test_oss_import_concurrency.py` `_date_dir` `_dates` `_job_delete` `_ledger` `_routes` `_service` `_takeover` | **147 passed** 61.75s |
| log/pool/prompt/sharing/status/env/defaults | `test_log_content.py` `test_enqueue_pool_d564.py` `test_regenerate_summary_prompt.py` `test_summary_prompt_used.py` `test_sharing_boundaries.py` `test_recording_status_sets.py` `test_env_config_contract.py` `test_documented_defaults.py` | **259 passed** 109.34s |
| speaker 既有 | `test_speaker_assignment.py` `test_contextual_speaker_labelling.py` `test_auto_speaker_labelling_task_paths.py` `test_speaker_labelling_task_more_paths.py` `test_speaker_cleanup.py` `test_speaker_name_type.py` `test_speaker_unicode_case.py` | **74 passed** 14.05s |
| startup | `test_startup_single_instance.py` | **6 passed / 3 failed**（3 失败均为 `ModuleNotFoundError: No module named 'fcntl'` 多进程既有 Windows 基线）10.47s |
| generic cleanup | `test_generic_speaker_cleanup.py` | **8 passed / 1 failed**（`test_concurrent_start_runs_the_cleanup_once` 并发迁移 `schema_migrations` UNIQUE，既有 Windows 基线，05-tests 前节已记）6.72s |

- 合计（按执行批次计，含跨批重复）：52 + 50 + 287 + 182 + 107 + 158 + 106 + 147 + 259 + 74 = 1422 passed；+ startup 6 passed/3 failed、generic 8 passed/1 failed → **1436 passed / 4 failed（均既有 Windows 基线，已在隔离基线 worktree b14e110 复现：generic 1 + startup 多进程 3 同样 FAILED）**；无新增 FAIL。注：`test_summary_job_after_transcript` 非 catch_up 失败契约在批次内通过；`test_t04_fixes.py` 在 158 批与 106 批各跑一次；4 个 cp3 文件在 52 批与 50 批各跑一次。

## 红线 / 行数 / 嵌套
- **C1/C2**：`git diff c89d7fc -- src/ config/ docs/admin-guide/` 新增行 + 5 个新模块全文 grep `https?://|AKIA|LTAI|oss-cn|aliyuncs|[A-Za-z]:[\\/]|/Users/|<本机用户名>|password\s*=` → 0 命中；新测试仅合成值（`OBJKEY-R2B`、`MANUAL-R2B`、`verify-secret-bucket`、`127.0.0.1` 随机端口、`@local.test`）；文档脱敏见上 R2-DOC → **PASS**。
- **行数净增**（`git diff --numstat c89d7fc -- src/`）：startup +15、init_db +6、models/recording +5、job_actions +6/−2（486）、job_cancel +22/−2（407）、**job_queue +45/−26 净 19（≤20）**、oss_import +12/−8、oss_import_ledger +34/−7、recording_filters +29（133）、recording_outcome +5/−2（73）、reprocessing +75/−18（486）、speaker_identification +45/−8（469）、**processing +62/−28 净 34（≤35）**、error_text +16/−7（336）、json_parser +14/−1（269）；新模块 auto_speaker_naming 323、s3_log_quiet 121、scheduled_oss_autosummary 426、summary_job_slot 205、summary_log_quiet 77 → **全部在限内**（与 ② 交回数一致）。
- **测试文件**：`test_cp3_verify_r2.py` 243、`test_cp3_verify_catchup.py` 354、`test_cp3_verify_logic.py` 272、`test_cp3_verify_logs.py` 359、`cp3_verify_support.py` 131，均 ≤500；AST 嵌套（计 if/for/while/with/try）r2 3、catchup 2、logic 2、logs 3、support `w` 4（try/finally 包装口径，同前节已记）；**本单未改任何测试文件**（mtime 均为 2026-12-30 13:03 前，即上一步 cp3_test_double_fix 的改动）。
- **嵌套**：见 R2-NEST 行；`quiet_s3_logs` 2、`_run_claimed_job` 8（基线 8，未加深）、`summary_write_transaction` 4（含 try/with，前节已交 ④）。

## FAIL / 未实证项
- **FAIL：无**（本轮 R2 修复项全部实证关闭；无 BLOCKED）。
- 已实证范围均为离线/假服务：假 S3（本机 HTTP 随机端口，真 boto3 客户端）+ 真实 SQLite + mock LLM/ASR；**未实证**（真实服务行为不得写成已覆盖）：真实 OSS 端到端、真实 LLM/ASR、真实 PostgreSQL 行锁（L2/L5/L6 依赖行锁的跨进程互斥）、正式环境开关开启（需用户同意）。
- 交 ④ / 队长：R2-SYNC 残留旧措辞（`03-tickets.md:13` ①「同一把 _enqueue_lock 内」与 `:17`「enqueue 抛错仍保留 +1」）须队长收口时删改，本项在回写前记未完全关闭（非测试 FAIL、非代码问题）；`summary_write_transaction` 含 try/with 计 4 的嵌套口径沿用前节交 ④；`docs/devflow/bailian-funasr/06-review-spec.json:14` 存量本机路径（前 feature，非本次引入）。
- 结论：**cp3_verify PASS（测试/代码侧）**——R2-L3/M9/L6/M15/NEST/L7b/DOC 全部实证关闭；R2-SYNC 残留旧措辞留队长收口回写（fix_owner=队长，不阻断测试侧；回写前该项记未完全关闭）；回归 1436 passed / 4 既有 Windows 基线 failed（b14e110 复现）；红线/行数/嵌套在限内。

## 人工 E2E 清单（部署后 / 用户验收，2026-12-31 部署版本）

> 现状：正式环境已部署代码（2026-12-31），`OSS_AUTO_IMPORT_SCHEDULED` 未开启（默认关闭）。下列 A、B 两组在**当前开关关闭**下即可做；C 组需要先把开关打开（打开方式见文末）。
> 不做：不要求用户改生产数据；不需要删任何东西。

### A. 开关关闭时的回归（现在就能做）
| # | 步骤 | 期望 |
|---|---|---|
| A1 | 管理员登录正式环境，打开首页/录音列表 | 页面正常；已有 11 条录音无变化；没有自动导入任何新文件（开关关，定时线程不启动） |
| A2 | 打开「从 OSS 导入」弹窗，手动导入一条（可重复导入已存在对象不会新建） | 与部署前一致：逐项结果、手动接口不变 |
| A3 | 打开一条不重要的录音 → 重新生成摘要（会覆盖原摘要，请选不重要的） | 正常走完并写入新摘要（此路径会真实调 LLM） |
| A4 | 对一条失败的摘要任务点「重试」 | 正常重试；若同录音已有其他活跃摘要任务，会被拒（`recording_already_processing`，新并发槽语义） |
| A5 | 流程验证后确认：录音列表/详情页状态无卡在「处理中/摘要中」的录音 | 无状态卡死；录音条数不变（11） |
| A6 | 查看该录音的「摘要提示词/来源」等管理后台可配置项 | 与部署前一致（本次未改管理页/前端） |

### B. 自动人名与开关的边界（当前开关关闭）
| # | 步骤 | 期望 |
|---|---|---|
| B1 | 以普通用户上传/处理新录音（开关关） | 不触发自动人名（开关关时不跑）；说话人保持原样 |
| B2 | 管理员看已有录音的说话人 | 11 条老录音（基准前）不受影响，保持原样 |
| B3 | 在正式环境确认进程/`.env` 未设 `OSS_AUTO_IMPORT_SCHEDULED` | 开关关闭（只读核对） |

### C. 开启开关后的定时流程（需用户另行同意开开关后再做）
> 打开方式：在正式环境 `/app/.env` 加一行 `OSS_AUTO_IMPORT_SCHEDULED=true`，再 `touch src/app.py` 触发重载（`load_dotenv` 不覆盖已有进程环境变量，该变量当前不在进程环境里，故 `.env` 生效）；关闭同理删掉该行再重载。**不需要重建容器**。
> 打开前队长会先查收件箱 24 小时内未导入的条数告诉用户；开关一开，**下一轮（默认每 10 分钟一轮）**自动导入最多 5 条，稳定窗 30 秒内刚上传的对象留到下一轮。

| # | 步骤 | 期望 |
|---|---|---|
| C1 | 打开开关后上传/放置一条 24 小时内的新音频到 OSS 收件箱前缀，等 1–2 轮（10–20 分钟） | 自动导入：新录音出现在列表（最旧优先，每轮 ≤5） |
| C2 | 等转写完成后看说话人 | 管理员录音新录音：说话人自动命名（原文出现、一词一人、非 label 才用真名；否则「发言人N」占位）；真名进 participants；不建说话人档案/不训声纹 |
| C3 | 看摘要 | 摘要自动生成（after_transcription）；失败最多自动试 3 次（期间列表状态不卡死）；成功后 COMPLETED |
| C4 | 对一条缺摘要的新录音等/触发补摘要，观察跨多轮 | 每轮最多 5 条；同一条累计 3 次失败后不再自动补，留手动重试 |
| C5 | 取消一条正在排队/运行的补摘要任务（若可操作） | 录音恢复/保持 COMPLETED，原完成时间不变，不重复导出/分享/发通知 |
| C6 | 看列表「需要标注说话人」筛选 | 自动命名后带占位名的录音不再出现在该筛选（已知影响，管理文档已写） |
| C7 | 关闭开关并重载后，再放新对象 | 不再自动导入/补摘要（回到 A 组行为） |

### 已知与注意
- 自动导入只在管理员账号下运行（所有者必须是管理员）；非管理员录音不补摘要、不自动起名。
- 自动起名只对开关打开后、基准时间 `scheduled_oss_autosummary_since` 之后的新录音生效；基准首次开启时写入一次。
- 占位名编号当前按 speaker 标签首次出现顺序 index+1（如第二个说话人未识别得到「发言人 2」），不是未识别者从 1 连续；若你期望改口径，请告知。
- 管理文档未写「OSS 上同名但内容变化会新增一条录音」，是否补写待你确认。
- 真实 LLM/OSS 全流程与真实说话人声纹由上述 E2E 覆盖；单元/集成测试为离线 mock。
- **状态口径（2026-12-31 11:04 监工核对）**：开关已开、基线 `scheduled_oss_autosummary_since` 已写一次（`2026-12-31T02:44:14Z`，+08 10:44），**尚未有首条新录音实证**——写基线发生在 `scheduled_oss_autosummary.start(app)` 线程启动之前，不能由基线存在推断调度线程一直在跑（正式环境日志被重定向到管道，看不到启动行）；C1 通过（新录音 10–20 分钟内自动导入）之前只说到「开关已开、基线已写、预计下一轮开始扫描，待首条实测」，不说「定时功能已验证生效」。

