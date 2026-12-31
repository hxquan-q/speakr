# T02 实现 notes（OSS 自动导入 + 重试上限 + 补摘要扫描 + catch_up 收尾）

工作区：主工作区，分支 `feat/scheduled-oss-autosummary`（基线 `c89d7fc` + T01 未提交改动）。未改任何测试文件 / `conftest.py`；未 commit / push / 部署；未碰 STATE.md / QUEUE.md / delivery-platform-sync 脏文件 / `.venv/`；未使用 `git stash`/`checkout`/`reset`。

## 改动摘要与涉及文件

### 1. `src/services/oss_import_ledger.py`（237 → 260 行，net +23）

- 新增 `MAX_ATTEMPTS_ERROR = 'oss_import_max_attempts'`。
- `claim_row(bucket, key, etag, timeout_seconds, now, max_attempts=None)`：
  - `max_attempts` 非 None 时：新行（无行）若 `max_attempts < 1` 直接返回 `(None, 'oss_import_max_attempts')`；已有非 `imported` 行若 `row.attempts >= max_attempts` 返回 `(None, 'oss_import_max_attempts')`。
  - 条件 UPDATE 追加 `attempts < max_attempts`（防「先筛选后手动把计数推到上限、自动又占位」）。
  - UPDATE 未命中时用 `_reached_cap()` 复读行：达到上限返回 `oss_import_max_attempts`，否则原 `oss_import_in_progress`。
  - 手动路径（不传 `max_attempts`）行为完全不变。

### 2. `src/services/oss_import.py`（415 → 419 行，net +4）

- `import_keys(keys, max_attempts=None)` → `import_one(admin, key, config, max_attempts=None)` → `_import_one(admin, key, config, max_attempts=None)` → `ledger.claim_row(..., max_attempts=max_attempts)`。
- 手动路由 `src/api/oss_import.py:85` 仍调 `import_keys(keys)`（不传），未改 API 文件（`_MESSAGES` 未加新码：手动路径不会产生 `oss_import_max_attempts`；自动路径只把该码当跳过计数，不返回给 API。若后续测试/前端要求文案，再按 `_MESSAGES` + locale 模式补，记入 open questions）。

### 3. `src/services/reprocessing.py`（429 → 445 行，net +16）

- 新增 `queue_catch_up_summary(recording, user)`：
  - 先 `recording.auto_summary_attempts = (recording.auto_summary_attempts or 0) + 1` 并 `db.session.commit()`（**独立提交**，后续某条入队失败 rollback 不会丢前面已入队那条的计数——按队长补充 ②）；
  - 再 `job_queue.enqueue(user_id, recording_id, 'summarize', params={'after_transcription': True, 'catch_up': True})`；
  - 放在 `reprocessing.py` 内（`tests/test_reprocess_owner.py` 要求 REPROCESS_JOB_TYPES 入队只在 owner 模块）。

### 4. `src/services/scheduled_oss_autosummary.py`（206 → 402 行，新模块，≤500，嵌套 ≤3）

- `_import_skip(obj, config, rows, now, cfg)`：key 空/`/` 结尾/扩展名不在 `AUDIO_VIDEO_EXTENSIONS` → 跳过；台账行（`bucket, key, etag=obj ETag 去引号`）`imported` 跳过；`status_of_row(...)=='importing'` 跳过；`attempts >= max_import_attempts` 跳过（含过期 importing 与 failed）；`now - LastModified < stability_seconds` 跳过；`max_age_hours > 0` 且 `LastModified < now - max_age_hours` 跳过。
- `_import_candidates`：按前缀查本桶台账行建 `(key, etag)` 索引；过滤后按 `LastModified` 升序（最旧优先；缺失时间排最后）返回 `(candidates, skipped)`。
- `_run_oss_import_cycle(cfg, since)`：`oss_import._list_objects(client, bucket, prefix)` 全量分页列举（不用 `list_pending_files`）→ 过滤排序 → 取前 `max_per_run` → `oss_import.import_keys(selected, max_attempts=cfg.max_import_attempts)`；`_SKIPPED_CODES = {oss_import_max_attempts, already_imported, in_progress, recently_modified}` 计为 skipped 不算 failed；日志只记 `candidates/imported/failed/skipped`（及错误码），不含 key/桶名/凭据。
- `_admin_auto_summary_disabled()`：读 `SystemSetting.get_setting('disable_auto_summarization', False)`，兼容 bool/字符串。
- `_catch_up_candidates(since, cfg)`：`Recording` join `User`：`recording_filters.needs_summary_condition()`（idle、转写有效、摘要空或失败/占位前缀）**且** `Recording.created_at >= since` **且** `User.is_admin == True` **且** `User.auto_summarization.isnot(False)`（SQLite/PG 中 NULL 视为开启，只有显式 False 才排除）**且** `coalesce(auto_summary_attempts, 0) < max_summary_attempts` **且** 无 active `ProcessingJob`（`job_type in ('summarize','reprocess_summary')` 且 `status in ACTIVE_JOB_STATES`，用 `~exists()` 子查询）；按 `attempts` 升序、`created_at` 升序取前 `max_summaries_per_run`。
- `_run_catch_up_summary_cycle(cfg, since)`：`since is None` → 跳过并记一次 `no_baseline`；管理员关 → `admin_disabled`；`llm_config.is_configured('text')` 否 → `no_text_model`；候选逐条 `reprocessing.queue_catch_up_summary(recording, owner)`，单条异常 rollback 并记 `type(exc).__name__`，不影响其他；日志只记计数。
- `start(app)`（新增，从 `startup.py` 原样搬来的线程启动 + 循环，按队长补充 ③ 搬迁逻辑）：开关关/间隔 ≤0 记一条日志返回 False；否则先 `with app.app_context(): ensure_since(app)` 再起 daemon 线程 `ScheduledOssAutosummary`（先 `time.sleep(interval)` 后 `run_cycle(app)`，异常只记类名继续）。
- 注：incognito 不落库（`/api/recordings/incognito` 无 DB 记录），故补摘要范围天然不含 incognito；转写失败/空转写被 `needs_summary_condition()` 的 `valid_transcription_condition()` 排除。

### 5. `src/services/job_queue.py`（2000 → 2020 行；`git diff --numstat` = +25 −5）

- 新增 `is_catch_up(params)`：`isinstance(params, dict) and bool(params.get('catch_up'))`。
- 成功收尾：`elif not is_background(job_type) and not is_catch_up(params): self._emit_completion_notices(...)`（catch_up 不发完成 webhook/邮件）。
- 失败路径：
  - `catch_up = is_catch_up(...)`；重试分支 `if not is_permanent_error and job.retry_count < MAX_RETRIES and not catch_up:`（catch_up 不做 job_queue 内部重试，直接进「重试耗尽」终态：`job.status='failed'`）。
  - `notify_failure = not is_background(job_type) and not catch_up`（catch_up 失败不走 `_finish_auto_summary`、不发失败/完成通知；仍走已有 `mark_completed(recording, keep_error=True)` 保留失败摘要文本、录音 COMPLETED）。
- `_run_summarization`：`extra = {'catch_up': True} if is_catch_up(params) else {}`，`generate_summary_only_task(..., **extra)`——非 catch_up 调用参数形状不变（兼容 `test_gap_job_queue.py::test_the_arguments_of_a_summary_job` 对 kwargs 的精确断言）。

### 6. `src/tasks/processing.py`（3539 → 3563 行；`git diff --numstat` = +41 −17）

- 新增 `_rewrite_summary_exports(recording_id)`：`ENABLE_AUTO_EXPORT` → `export_recording`；`ENABLE_INQUIRE_MODE` → `queue_inquire_chunks`；异常只日志。`finish_processing` 原有两段收尾改用该 helper（行为不变）。
- `finish_processing(..., catch_up=False)`：`catch_up=True` 时走开头早返回分支——`mark_completed(recording, completed_at=recording.completed_at, keep_error=keep_error)`（**恢复/保持 COMPLETED、保留原 completed_at**；成功时 `keep_error=False` 清 `error_message`）+ commit + `_rewrite_summary_exports`；**不**抽日程、**不** `apply_team_tag_auto_shares`、**不** `run_deferred_follow_up_summary`。
- `generate_summary_only_task(..., catch_up=False)`：
  - LLM 未配置出口：调 `finish_processing(recording_id, catch_up=catch_up)`（catch_up → 恢复 COMPLETED 保留 completed_at、清 error_message、重写导出/Inquire；不抽日程/分享/通知）→ catch_up 直接 return，不发 `emit_summary_result`；
  - 转写太短出口：同上；
  - 开始处 `if not catch_up: recording.status = 'SUMMARIZING'`（catch_up 不被 enqueue 的 SUMMARIZING 卡住；实际 enqueue 已置 SUMMARIZING，随后出口/成功均恢复 COMPLETED，见 below 修复说明）；
  - 成功出口：`finish_processing(..., catch_up=catch_up)`；catch_up 不 `emit_summary_result`；
  - 失败出口：`if not after_transcription and not catch_up: mark_failed(...)`，否则只写 `error_message` 保留 COMPLETED（与 after_transcription 一致），由 job_queue `mark_completed(keep_error=True)` 收尾。
- 修复说明（队长补充 ①）：最初版本 catch_up 成功跳过 `mark_completed` 导致 enqueue 置的 `SUMMARIZING` 残留、旧 `error_message` 保留；现改为 catch_up 分支 `mark_completed(completed_at=recording.completed_at, keep_error=keep_error)`，所有正常出口（成功 / LLM 未配置 / 转写太短）都恢复 COMPLETED 并保留原 `completed_at`，成功清空 `error_message`；失败路径由 job_queue `mark_completed(keep_error=True)` 保留错误文本并保持 COMPLETED（已有逻辑，已冒烟验证）。

### 7. `src/config/startup.py`（567 → 582 行；`git diff --numstat` = +15 −0）

- 线程循环/启动逻辑搬到 `scheduled_oss_autosummary.start(app)`（按队长补充 ③）；`initialize_scheduled_oss_autosummary(app)` 只剩 4 行委托；锁常量 + 注册行保持（T01 已加，分别占 1 行）。
- diff 构成：锁常量 1 行 + `SINGLE_INSTANCE_LOCKS` 1 行 + 函数 4 行 + 注册块 7 行 + 空行 2 行 = 15 行。

### 8. 豁免文件净增行数（队长补充 ③ 要求列明）

| 文件 | `git diff --numstat`（相对 HEAD） | 豁免批准 | 说明 |
|---|---|---|---|
| `src/config/startup.py` | +15 −0 | +~20 | 锁常量、`SINGLE_INSTANCE_LOCKS` 注册、`initialize_scheduled_oss_autosummary` 4 行委托、`run_startup_tasks` 注册块；**未超**批准。逻辑已搬至新模块 `scheduled_oss_autosummary.start`。 |
| `src/services/job_queue.py` | +25 −5（net +20） | +~12（02-plan）/+~15（监工复核口径） | `is_catch_up` helper、成功不发通知 1 处、失败不重试 1 处、`notify_failure` 屏蔽 1 处、`_run_summarization` 传 catch_up 2 行、必要注释。**超出批准 ~5–8 行**：catch_up 的 4 个分流点（成功通知/重试/失败通知/dispatch 传参）都在 `_run_job` 与 `_run_summarization` 内，无法移到新模块（需要访问 `job_queue` 私有流程）。请队长向用户补确认。 |
| `src/tasks/processing.py` | +41 −17（net +24） | +~10 | `_rewrite_summary_exports` helper（从 `finish_processing` 原块抽出，净行少）、`finish_processing` catch_up 参数+docstring+早返回 4 行、`generate_summary_only_task` catch_up 参数+docstring+三个出口与状态守卫若干行。**超出批准 ~14 净行**：catch_up 的 4 个出口（LLM 未配置/短转写/成功/失败）都必须在同一函数内分流；已抽 helper 尽量压缩。请队长向用户补确认。 |

> 说明：T01 已记录 startup.py +43，本轮按队长要求把线程循环搬去新模块后降为 +15（含 T01 的锁/注册），属缩减；job_queue 与 processing 超出部分见上表。

## 验证证据（实际执行）

环境：Windows，`.venv/Scripts/python.exe`（Python 3.12.8），`PYTHONUTF8=1 PYTHONIOENCODING=utf-8`；pytest 经 stdin heredoc 注入 `fcntl`/`os.geteuid`/`os.O_NOFOLLOW` shim（不落盘、不改仓库文件；T01 notes 同法）。

1. 编译与行数：
```
$ .venv/Scripts/python.exe -m py_compile src/services/scheduled_oss_autosummary.py src/services/oss_import.py src/services/oss_import_ledger.py src/services/reprocessing.py src/services/job_queue.py src/tasks/processing.py src/config/startup.py && echo COMPILE_OK
COMPILE_OK
$ wc -l src/services/scheduled_oss_autosummary.py src/services/oss_import.py src/services/oss_import_ledger.py src/services/reprocessing.py src/services/job_queue.py src/tasks/processing.py src/config/startup.py
   402 src/services/scheduled_oss_autosummary.py
   419 src/services/oss_import.py
   260 src/services/oss_import_ledger.py
   445 src/services/reprocessing.py
  2020 src/services/job_queue.py
  3563 src/tasks/processing.py
   582 src/config/startup.py
```
新模块 `scheduled_oss_autosummary.py` 402 行 ≤500，控制流嵌套 AST 统计最大 3（`_run_catch_up_summary_cycle`/`_run_oss_import_cycle` 的 try/if 链）；`oss_import_ledger.py` 嵌套最大 3；其余新改函数 ≤2。

2. OSS 导入既有测试（全部 8 个文件）：
```
tests/test_oss_import_ledger.py tests/test_oss_import_service.py tests/test_oss_import_routes.py
tests/test_oss_import_concurrency.py tests/test_oss_import_date_dir.py tests/test_oss_import_dates.py
tests/test_oss_import_job_delete.py tests/test_oss_import_takeover.py
147 passed in 61.05s
PYTEST_RC= 0
```

3. 补摘要 / job_queue / processing 相关既有测试：
```
tests/test_gap_job_queue.py tests/test_cov_job_queue.py tests/test_summary_job_after_transcript.py
tests/test_finish_processing.py tests/test_empty_summary_reply.py tests/test_events_without_summary.py
tests/test_reprocess_owner.py tests/test_reprocess_follow_ups.py tests/test_cov_processing.py
tests/test_recording_outcome_owner.py tests/test_recording_status_sets.py
469 passed in 29.71s
PYTEST_RC= 0
```
（第一次跑时为 4 failed：`test_gap_job_queue::test_the_arguments_of_a_summary_job` 2 个 —— 因 `_run_summarization` 无条件传 `catch_up=False` 破坏了该测试对 kwargs 的精确断言，已改为仅 catch_up 时 `**extra` 传参后转绿；`test_pipeline_guards` 2 个为 Windows `os.path.relpath` 反斜杠导致的既有基线失败，与本次改动无关，见下。）

4. reprocess rule / 其他：
```
tests/test_env_config_contract.py tests/test_reprocess_rule.py tests/test_job_cancel.py
tests/test_job_actions_paths.py tests/test_job_actions_owner.py tests/test_cov_processing.py
tests/test_recording_outcome_paths.py tests/test_reprocessing_service.py tests/test_index_chunks_job.py
255 passed in 26.64s
PYTEST_RC= 0
```

5. 启动单实例（单进程子集，排除 3 个多进程用例）：
```
6 passed, 3 deselected in 5.79s
PYTEST_RC= 0
```
全量 3 个多进程用例在 Windows 下因 `fcntl` 缺失失败（既有环境限制，T01 同）。

6. 其他相关（含既有基线失败，如实记录）：
```
tests/test_localization.py tests/test_server_i18n.py tests/test_startup_single_instance.py
tests/test_env_config_contract.py tests/test_system_settings_owner.py tests/test_access_owner.py
tests/test_job_actions_owner.py tests/test_recording_changes.py
5 failed, 255 passed
```
失败明细均为**既有基线问题**（非本次引入）：
- `test_localization.py::test_no_local_file_size_formatter`（`src/api/api_v1.py:100`，HEAD 已有；T01 notes 已记录）。
- `test_startup_single_instance.py` 3 个多进程用例（Windows 缺 `fcntl`/`os.geteuid`）。
- `test_access_owner.py::test_no_other_module_compares_a_recordings_owner_with_a_user` 指向 `src/services/oss_import_ledger.py:224` 的 `recording.user_id != admin.id` —— 该行来自 HEAD（`git show HEAD:src/services/oss_import_ledger.py` 第 201 行同样存在），因测试 `os.path.relpath` 在 Windows 用反斜杠导致 `src\services\...` 不在白名单；本票未新增此比较，属既有 Windows 环境问题。
- 另 `test_pipeline_guards.py` 2 个失败同理（`rel` 反斜杠 vs 白名单正斜杠，HEAD 既有）。

7. 一次性冒烟（仓库外 stdin heredoc 脚本，独立临时 SQLite + `SPEAKR_SKIP_BACKGROUND_TASKS=true`，不落盘进仓库）：
```
CAND_KEYS ['recording/c.mp3']
SKIPPED 6
FILTER_OK
CATCHUP_KEYS [('r1', 0), ('rshort', 0)]
CATCHUP_OK
QUEUED 1 SUMMARIZING {"after_transcription": true, "catch_up": true}
QUEUE_OK
```
覆盖：目录/非白名单扩展/超 24h/`modified_recently` 过滤；`imported` 行跳过；`failed` 且 `attempts=3` 跳过；`failed` 且 `attempts=2` 保留；最旧优先排序；补摘要候选排除基准前/非管理员/attempts 达上限/有 active summarize job；`queue_catch_up_summary` 独立提交计数 +1 并入队 `{'after_transcription': True, 'catch_up': True}`。

8. catch_up 执行冒烟（独立临时 SQLite，stdin heredoc）：
```
PARAMS {"after_transcription": true, "catch_up": true}
SUCCESS COMPLETED Fresh summary True None
CALLS 1 1 0 0 0 0 0      # export=1 inquire=1 events=0 shares=0 emit_summary_result=0 completion_notices=0 failure_notices=0
SUCCESS_OK
FAIL failed 1 COMPLETED [Summary generation failed: Error code:  [Summary generation failed: Error code: 500 - server]
CALLS2 0 0 0 0 0 0      # finish_processing=0 export=0 inquire=0 emit_summary_result=0 completion_notices=0 failure_notices=0
FAIL_OK
NOCFG COMPLETED [Summary skipped: OpenRouter client not configured] None
NOCFG_OK
```
覆盖：catch_up 成功 → COMPLETED、summary 新值、`completed_at` 保留原值、旧 `error_message` 清空，只调 export+Inquire（不抽日程/不自动分享/不发 `emit_summary_result`/不发完成通知）；失败 → job `failed` 且 `retry_count=1`（未再入队重试）、录音 COMPLETED、失败摘要文本保留、不调 `finish_processing`/不调导出/不发失败或完成通知；LLM 未配置 → COMPLETED、写 skipped 文本、清 error_message。

## 与 T01 notes 的差异说明

- T01 写在 `startup.py` 的 `initialize_scheduled_oss_autosummary` 线程体已搬到 `scheduled_oss_autosummary.start(app)`，`startup.py` 只剩委托（净增从 +43 降到 +15，含 T01 锁/注册）。
- T01 行数 206 → 402（新增两个 cycle 实现 + `start`）。

## Open questions

1. **豁免行数超出**（需队长向用户补确认）：`src/services/job_queue.py` net +20（批准 +~12/+~15）、`src/tasks/processing.py` net +24（批准 +~10）。原因见上表：catch_up 的分流点必须在同一函数内。已尽可能把重复块抽成 helper（`_rewrite_summary_exports`）并把线程循环搬出 `startup.py`；`startup.py` 现 +15 未超。若用户不批超，可再压缩：job_queue 侧可去掉 `is_catch_up` 的 docstring 与多余注释、processing 侧可去掉 `_rewrite_summary_exports` 复用（回到原两段原样 + catch_up 分支内联两份），但可读性会下降、行数仅能再降约 8–10 行，仍可能高于 +12/+10；届时请裁决。
2. **`oss_import_max_attempts` 错误码文案**：自动路径只吞掉不计失败，不返回给 API；手动路由 `_MESSAGES` 未加此项（手动不会产生）。若 ③ 的测试或前端要求该码有英文/多语言文案，需在 `static/locales/*.json` 的 `server.apiError` 补 key（本票未改前端 locale 文件，因为手动路径无此码，加了反会触发 `test_no_locale_carries_keys_english_does_not` 类一致性问题——需同时改 8 个 locale 文件）。
3. **catch_up 成功时 `completed_at`**：按 02-plan/队长补充保持录音原有 `completed_at`（不刷新为本轮摘要完成时间）；若产品希望补摘要成功刷新 `completed_at`，需要改 `finish_processing` 的 `catch_up` 分支（一行），请队长确认口径。
4. **手动导入与自动上限交互的边界**：`claim_row(max_attempts)` 在 `row.attempts >= max_attempts` 拒绝自动占位；若手动导入正把行推到 `attempts=3` 且随后失败，自动下一轮筛选会跳过（attempts>=3）——与 AC-1「手动导入不受上限限制、自动达上限留给手动」一致，无需处理，仅记录。
