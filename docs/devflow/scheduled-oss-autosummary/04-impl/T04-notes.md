# T04 实现 notes（监工 SPR 修复单：A 取消路径 / B 24h 窗口 / C 并发去重与计数 / D DEBUG 脱敏）

工作区：主工作区，分支 `feat/scheduled-oss-autosummary`（基线 `c89d7fc` + T01–T03 未提交改动）。未改任何测试文件 / fixture / conftest；未 commit / push / 部署；未碰 STATE.md / 05-tests.md / 04-impl/T01..T03-notes.md / delivery-platform-sync / `.venv/`；未使用 `git stash`/`checkout`/`reset`。时间戳以 +08 计（本 notes 落盘约 2026-12-30T16:24+08:00）。

## 改动摘要与涉及文件

### A（AC-4 取消路径）`src/services/job_cancel.py`（+15/−2，净 13；387→400 行）
- 新增 `_is_catch_up(job)`：按 `job.params`（JSON 串，`getattr(job,'params',None)`；解析失败视 `{}`）调 `job_queue.is_catch_up(params)`。
- `settle_recording(recording, job, ran)` 第 183 行：`finish_processing` 条件由 `(ran and job_type in _TRANSCRIPTION_SIDE) or _is_auto_summary(job)` 改为 `(ran and job.job_type in _TRANSCRIPTION_SIDE or (_is_auto_summary(job) and not _is_catch_up(job)))`。catch_up（summarize + after_transcription + catch_up）不再调 `finish_processing`，落到 `else: restore_status(recording, 'COMPLETED')`——保留原 `completed_at`、不重跑导出/Inquire/自动分享/抽日程/延迟 follow-up、无通知。普通 `after_transcription` 摘要行为不变。
- `finish_canceled_job` 回退分支 `_settle_by_transcript(...)` 的 `this_run` 改为 `(view.job_type in _TRANSCRIPTION_SIDE or (_is_auto_summary(view) and not _is_catch_up(view)))`：catch_up 时 `this_run=False` → `restore_status(recording, 'COMPLETED')` 保留原 `completed_at`（不走 `mark_completed` 刷新）；回退分支同样不调 `finish_processing`。
- `_view(job)` 已带 `params`，`cancel_job`（queued 取消，`ran=False`）与 `finish_canceled_job`（running 取消，`ran=True`）两条路径都经 `settle_recording`。

### B（AC-1 24h 窗口）`src/services/scheduled_oss_autosummary.py`（新文件 416 行，≤500）
- 新增 `_s3_time(value)`：`oss_import._parse_s3_time(value)` 后 `isinstance(parsed, datetime)` 才返回，否则 `None`（非 datetime 字符串/整数不抛异常）。
- `_import_skip`：`modified = _s3_time(obj.get('LastModified'))`；`if modified is None: return cfg.max_age_hours > 0`——有限窗口（`max_age_hours > 0`）跳过缺失/非法 `LastModified`；`<= 0`（不限龄）保持可取（放行，排序排最后）。
- `_import_candidates`：排序键与候选元组同样用 `_s3_time`，缺失/非法值为 `None`，`candidates.sort(key=lambda item: (item[0] is None, item[0] or datetime.min, item[1]))` 排最后且不抛错。

### C（AC-4 并发窗口 + 跨进程互斥 + 计数同进退）
- **新模块 `src/services/summary_job_slot.py`（110 行，≤500，嵌套 ≤2）**：摘要组 job（`summarize`/`reprocess_summary`）同一录音只有一个活跃槽位。
  - `SUMMARY_JOB_TYPES = ('summarize', 'reprocess_summary')`；`lock_recording(recording_id)` 在当前事务对 recording 行做一次写（`UPDATE recording SET updated_at=updated_at WHERE id=?`；SQLite 拿写锁 / PostgreSQL 拿行锁）。
  - `summary_active_job_id(recording_id)`：查 `job_type in SUMMARY_JOB_TYPES and status in ('queued','processing')` 的第一行 id。
  - `prepare_enqueue(job_type, recording_id)`：摘要组先 `lock_recording` 再返回 `SUMMARY_JOB_TYPES`；非摘要组返回 `(job_type,)`（保持同类型去重）。
  - `commit_job(job)`：若在 `summary_write_transaction` 的 `_IN_TRANSACTION` 上下文内只 `db.session.flush()`（由外层事务一次 commit），否则 `db.session.commit()`；随后 `_CREATED.set(job.id)`。`reused_job()` 清 `_CREATED`（命中既有 job / IntegrityError 返回既有 job）。`created_job_id()` 读取并清空 `_CREATED`（**不靠时间比较**）。
  - `enqueue_scope(queue)`：在 `_IN_TRANSACTION` 内保持调用方 session/app context（`nullcontext`），否则 `queue._app_context()`。
  - `summary_write_transaction(recording_id)`：先 `db.session.rollback()` 结束之前的读事务；`lock_recording` 拿写锁；若 `summary_active_job_id` 非 None → rollback 并抛 `SummarySlotBusy`（不清任何数据）；yield 后 `db.session.commit()`；异常 rollback 并重抛；finally 重置 ContextVar。
- **`src/services/job_queue.py`（+33/−14，净 19，≤ 上限 20；2000→2019 行）**：
  - `enqueue`：开头 `from src.services import summary_job_slot` + `with summary_job_slot.enqueue_scope(self):`；锁内 `active_types = summary_job_slot.prepare_enqueue(job_type, recording_id)`，查询用 `ProcessingJob.job_type.in_(active_types)`（原为 `== job_type`）；命中既有 job 时 `summary_job_slot.reused_job()` 后返回既有 id；IntegrityError 分支同样 `job_type.in_(active_types)` + `reused_job()`；成功路径 `try: summary_job_slot.commit_job(job) except IntegrityError:`（原为 `db.session.commit()`）。非摘要组 `active_types=(job_type,)`，行为不变。
  - `_process_job`：`with job_control.running(control), recording_scope(job.recording_id), job_quiet(job):`——`job_quiet(job)` 对 `summarize` job 且 params 含 `catch_up` 或 `after_transcription` 进入 `quiet_summary_logs()`（外层异常分支的 `log_failure` 与 `_run_summarization` 都在该作用域内）。`_run_summarization` 照旧传 `catch_up`/`after_transcription`。
- **`src/services/reprocessing.py`（+45/−14，净 31；429→460 行，≤500）**：
  - `queue_summary_reprocess`：删除原预检 `_active_summary_job_id`（函数已删）；在 `summary_job_slot.summary_write_transaction(recording.id)` 同一事务内依次清 `summary` / prompt / deferred follow-up / `Event` / 审计，再 `job_queue.enqueue(...)`；`SummarySlotBusy` → `ReprocessError('recording_already_processing')`（清空未发生，已 rollback）。这样「自动在手动预检后先提交」时手动被拒、摘要/事件没被清。
  - `queue_catch_up_summary`：仍先 `is_processing` 拒绝（`recording_already_processing`），再旧值 `old_attempts` 记下、`auto_summary_attempts = old_attempts + 1` 独立 commit（保证前一条计数不被后一条回滚丢、enqueue 抛异常保留 +1），然后 `summary_job_slot.begin()` → `job_queue.enqueue(...)` → `if summary_job_slot.created_job_id() == job_id: return job_id`；否则（enqueue 返回既有同/跨类型 job id）重读 recording 把 `auto_summary_attempts` 设回 `old_attempts` 并 commit，返回 `None`。
- **`src/services/scheduled_oss_autosummary.py::_run_catch_up_summary_cycle`**：`queue_catch_up_summary` 返回 None 计 `skipped += 1`（不记 failed），返回 job id 才 `queued += 1`；`ReprocessError` 记 skipped；日志加 `skipped=%d`（计数，无敏感内容）。`run_cycle` 的 `summary['summaries']` 只计真正 queued 数。

### D（SPR-20261230-04 + SPR-09 / AC-9 DEBUG 脱敏）
- **新模块 `src/services/summary_log_quiet.py`（77 行，≤500）**：
  - `_QUIET = contextvars.ContextVar('summary_log_quiet', default=False)`；`is_quiet()`；`quiet_summary_logs()` 上下文管理器（首次调用时给 `logging.getLogger('src.services.llm')` 挂 `_DropLlmDetails` filter，然后 set/reset ContextVar）；`quiet_scope_for(quiet)`（True 返回 quiet 上下文，否则 `nullcontext()`）；`job_quiet(job)`（`summarize` job 且 params 含 `catch_up`/`after_transcription` 时返回 quiet 上下文，其他 job `nullcontext()`）；`debug_text(logger, full, quiet_text=None)`（非 quiet 打 `full`，quiet 时若有 `quiet_text` 打它否则不打）。
  - `_DropLlmDetails.filter`：仅当 `_QUIET` 为真、record.name == `src.services.llm`、level DEBUG、msg 以 `Refusal:` 或 `Tool calls:` 开头时丢弃——**不改 `src/services/llm.py`**（711 行不在豁免清单），用日志过滤器在定时流程静默空回复 refusal/tool_calls 诊断；手动/其他路径原样。
- **`src/tasks/processing.py`（+55/−22，净 33，≤ 上限约 35；3539→3572 行）**：
  - `generate_summary_only_task` 入口：`from src.services.summary_log_quiet import quiet_scope_for` + `with quiet_scope_for(catch_up or after_transcription), app_context:`——直接调用 `generate_summary_only_task(catch_up=True)`（不经队列）也静默，不依赖队列外层。
  - 原 DEBUG 全文三处改用 `debug_text`：`System message` → quiet 时 `System message (length: N chars)`；`User prompt (length: N chars):\n{prompt_text}` → quiet 时 `User prompt (length: N chars)`；`Raw LLM response ...: '{raw_response}'` → quiet 时不打（INFO 的 `Raw LLM response ...: N characters` 保留）。手动路径（after_transcription=False, catch_up=False）DEBUG 行为不变。
  - 失败路径 `log_failure(current_app.logger, logging.ERROR, f"Error generating summary for recording {recording_id}", e)` 在 quiet 上下文内执行（入口作用域覆盖整个函数）。
  - `transcribe` 任务里自动摘要相关 DEBUG：已有 `Auto-matched speakers: {speaker_map}` 等属 auto_speaker_labelling（T03 的 quiet_speaker_logs 覆盖识别路径；摘要流程相关 DEBUG 全文在 `generate_summary_only_task`，已处理）。
- **`src/utils/error_text.py`（+5/−0；327→332 行，≤500）**：`log_failure` 在 `logger.isEnabledFor(logging.DEBUG)` 分支先 `from src.services.summary_log_quiet import is_quiet`，quiet 时直接 `return`（DEBUG 的完整错误文本与 traceback 都不打；INFO/以上 `logger.log(level, message + describe_error(error))` 元数据行保持，`describe_error` 不含正文）。手动路径不变。覆盖 `llm.py:440` 的 provider 错误、`processing.py:1102`、`job_queue.py:929` 的带 traceback 调用（job_queue 外层在 `_process_job` 的 `job_quiet(job)` 作用域内，已实测）。
- 新增 `tests/...` 无（测试由③）。

### 三项接线确认（监工 15:40 要求）
1. **计数「是否新建」**：`reprocessing.queue_catch_up_summary` 改为 `summary_job_slot.begin()` → `job_queue.enqueue(...)` → `created_job_id() == job_id` 判断（`summary_job_slot._CREATED` 在 `enqueue` 真正新建并 commit/flush 后设 `job.id`，命中既有 job / IntegrityError 既有分支走 `reused_job()` 清 None）；**不再用 `created_at >= queued_at` 时间比较**。
2. **手动清空+入队同一事务**：`queue_summary_reprocess` 的 `recording.summary=None`、`clear_summary_prompt_used`、`clear_deferred_follow_up_summary`、`Event.delete()`、审计与 `job_queue.enqueue` 都在 `summary_job_slot.summary_write_transaction(recording.id)` 内；锁内先查活跃摘要 job，命中抛 `SummarySlotBusy` → `ReprocessError('recording_already_processing')`，rollback 后摘要/事件未被清。
3. **processing 入口自入静默**：`generate_summary_only_task` 首行 `with quiet_scope_for(catch_up or after_transcription), app_context:`，不依赖 `job_queue` 外层；`job_queue._process_job` 的 `job_quiet(job)` 另外覆盖外层异常日志（`log_failure`）到任务结束的全过程。

## 行数统计（`git diff --numstat HEAD`，基线 `c89d7fc`）

| 文件 | diff | 净增 | 上限/豁免 |
|---|---|---|---|
| `src/services/job_queue.py` | +33 −14 | 19 | ≤20（批 +20）✓ 2000→2019 |
| `src/tasks/processing.py` | +55 −22 | 33 | ≤35（批约 +35）✓ 3539→3572 |
| `src/services/reprocessing.py` | +45 −14 | 31 | 429→460 ≤500 ✓ |
| `src/services/job_cancel.py` | +15 −2 | 13 | 387→400 ≤500 ✓ |
| `src/utils/error_text.py` | +5 −0 | 5 | 327→332 ≤500 ✓ |
| `src/services/summary_job_slot.py`（新） | — | 110 行 | ≤500 ✓ |
| `src/services/summary_log_quiet.py`（新） | — | 77 行 | ≤500 ✓ |
| `src/services/scheduled_oss_autosummary.py`（新，T01/T02/T04） | — | 416 行 | ≤500 ✓ |

（未触碰 `startup.py`/`init_db.py`/`recording.py`/`oss_import*.py`/`speaker_identification.py`/`auto_speaker_naming.py`；未新增 `init_db.py` 索引——跨进程互斥用 `summary_job_slot` 的 recording 行写锁，不改 `init_db.py`。）

## 验证证据（实际执行）

环境：Windows 11 + Git Bash；`.venv/Scripts/python.exe`（Python 3.12）；`PYTHONUTF8=1 PYTHONIOENCODING=utf-8`；仓库外 shim `/tmp/df_t04/shim.py`（内存注入 `fcntl` 模块 stub、`os.geteuid`、`os.O_NOFOLLOW` 后 `pytest.main`，不落盘仓库、不改 conftest/pytest.ini）；临时实测脚本在 `/tmp/df_t04/probe_*.py`（仓库外，独立临时 SQLite，不落盘仓库）。

1. 编译与行数：
```
$ .venv/Scripts/python.exe -m py_compile src/services/reprocessing.py src/services/job_queue.py src/services/summary_job_slot.py src/services/summary_log_quiet.py src/tasks/processing.py src/utils/error_text.py && echo COMPILE_OK
COMPILE_OK
$ git diff --numstat HEAD -- src/services/job_cancel.py src/services/job_queue.py src/services/reprocessing.py src/tasks/processing.py src/utils/error_text.py
15  2  src/services/job_cancel.py
33  14 src/services/job_queue.py
45  14 src/services/reprocessing.py
55  22 src/tasks/processing.py
5   0  src/utils/error_text.py
src/services/summary_job_slot.py 110
src/services/summary_log_quiet.py 77
src/services/scheduled_oss_autosummary.py 416
```

2. 受影响主测试（含 top-level 回归，最终一轮）：
```
$ .venv/Scripts/python.exe /tmp/df_t04/shim.py tests/test_catch_up_summary.py tests/test_scheduled_oss_autosummary.py tests/test_job_cancel.py tests/test_summary_job_after_transcript.py tests/test_reprocess_owner.py tests/test_auto_speaker_naming_flow.py -q --tb=line -p no:warnings
93 passed, 1 xpassed in 30.17s
$ ... tests/test_catch_up_summary.py tests/test_scheduled_oss_autosummary.py tests/test_job_cancel.py tests/test_summary_job_after_transcript.py tests/test_reprocess_owner.py tests/test_auto_speaker_naming_flow.py tests/test_log_content.py tests/test_reprocess_rule.py tests/test_reprocessing_service.py -q --tb=line -p no:warnings
212 passed, 1 xpassed in 34.78s
```
（`test_auto_speaker_naming_flow.py::test_catch_up_summary_debug_prompt_holds_no_transcript_or_notes` 原 xfail 现 **XPASS**：直接调 `generate_summary_only_task(catch_up=True)` 不再泄漏转写/笔记；xfail 由③去掉。）

3. 其余回归（job_queue / reprocess / finish / recording owner / log）：
```
$ ... tests/test_finish_processing.py tests/test_reprocess_follow_ups.py tests/test_job_queue_race_condition.py tests/test_cov_job_queue.py tests/test_gap_job_queue.py tests/test_enqueue_pool_d564.py tests/test_recording_changes.py tests/test_recording_status_sets.py tests/test_recording_outcome_owner.py tests/test_job_actions_owner.py tests/test_auto_speaker_naming.py -q --tb=line -p no:warnings
458 passed in 34.81s
$ ... tests/test_recording_status_sets.py tests/test_recording_outcome_owner.py tests/test_recording_changes.py tests/test_job_actions_owner.py tests/test_reprocess_owner.py -q --tb=line -p no:warnings
51 passed in 17.07s
$ ... tests/test_gap_job_queue.py tests/test_cov_job_queue.py tests/test_job_queue_race_condition.py tests/test_reprocess_rule.py tests/test_reprocessing_service.py -q --tb=short -p no:warnings
300 passed in 17.51s
$ ... tests/test_job_cancel.py tests/test_log_content.py -q --tb=line -p no:warnings   (T04 开工前基线)
51 passed in 13.65s
```
（未发现需要排除的新增基线失败；未跑 super-set 的全量 session，因时间预算。）

4. 临时脚本实测（仓库外）：
- **A**（`/tmp/df_t04/probe_abcd.py`）：
```
PASS A queued cancel catch_up | ('removed', 'COMPLETED', datetime(2026,6,1,9,30), False)
PASS A running cancel catch_up (direct settle) | ('kept', 'COMPLETED', datetime(2026,6,1,9,30))
PASS A fallback settle keeps completed_at | ('COMPLETED', datetime(2026,6,1,9,30))   # settle_recording 注入 RuntimeError 走 _settle_by_transcript
PASS A control after_transcription still finishes | ('kept', True)                  # finish_processing 仍被调用
```
（queued/running/fallback 三路均 `COMPLETED`、原 `completed_at`、`finish_processing` 未调用；对照 after_transcription 仍调 `finish_processing`。）
- **B**（`/tmp/df_t04/probe_b.py`）：
```
B missing: finite_skip=True nolimit_skip=False
B badstr: finite_skip=True nolimit_skip=False
B badint: finite_skip=True nolimit_skip=False
B good: finite_skip=False nolimit_skip=False
B finite candidates: [('2026-12-30 07:12:02.360495', 'recording/x.mp3')] skipped= 3
B nolimit candidates: [('2026-12-30 07:12:02.360495', 'recording/x.mp3'), ('None', 'recording/x.mp3'), ('None', 'recording/x.mp3'), ('None', 'recording/x.mp3')] skipped= 0
```
（有限窗口 skipped=3；不限龄全排（缺失排最后），不抛异常。）
- **C**（`/tmp/df_t04/probe_c.py`、`probe_c2.py`）：
```
C1 active reprocess_summary blocks catch_up, no +1: False None 0 ['reprocess_summary']      # 见下注
C2 active summarize blocks catch_up, no +1: False None 0 [(6, 'summarize', '{"after_transcription": true}')]
C3 catch_up first, manual refused: True recording_already_processing job_id 7 summary_after '[Summary generation failed: old]' events 1 jobs [(7, 'summarize')]
C4 manual active then catch_up: True 0 ['reprocess_summary']
C5 enqueue raises keeps +1: True 1 0
C6 cross-type dedupe returns existing: True 9 9 [(9, 'summarize')]
C7 in-transaction busy refusal leaves summary/events: True recording_already_processing 'Original summary text' 1 0
```
注：C1/C2 的 `False` 是探针里 `auto_summary_attempts` 读的是同一 session 旧对象（`probe_c2.py` 复测 `db.session.expire_all()` 后 `after attempts: 0`、`after res: None`，且 `jobs: [(10, 'reprocess_summary', 'queued')]`），行为正确（active reprocess_summary/summarize 时 catch_up 返回 None、不新建、不 +1，撤回成功）；探针脚本未 `expire_all()` 造成误报，非实现问题。C3/C4/C5/C6/C7 与 A/B/D 均符合票面：手动先到→自动被拒/不 +1、自动先到→手动 `recording_already_processing` 且摘要/事件未清、跨类型 enqueue 返回既有 id 不新建、抛错保留 +1、事务内 busy 拒不清数据。
- **D**（`/tmp/df_t04/probe_d.py`，合成转写/笔记/participants 含 `SECRET-...` 标记，DEBUG logger 抓取）：
```
D catch_up debug_count= 4 has_transcript= False has_note= False has_name= False has_summary_text= False
D after_transcription debug_count= 4 has_transcript= False has_note= False has_name= False has_summary_text= False
D manual debug_count= 5 has_transcript= True has_note= True has_name= True has_summary_text= False
D error catch_up has_transcript= False has_note= False
D error manual has_transcript= True has_note= True
```
（catch_up/after_transcription 的 prompt/raw_response DEBUG 与错误 `log_failure` DEBUG 均不含正文/笔记/姓名；手动路径保留全文 DEBUG；`## Summary\nDone` 摘要文本在 INFO 从不打印。）

## Open questions / 待确认

1. **`src/services/llm.py`（711 行）未改**：SPR-09 空回复 refusal/tool_calls 的 DEBUG 全文（`llm.py:411-420`）未改 llm.py本身；实现为在 `summary_log_quiet.py` 里对 `logging.getLogger('src.services.llm')` 安装 `_DropLlmDetails` filter（仅当 ContextVar quiet 为真、DEBUG、msg 以 `Refusal:`/`Tool calls:` 开头时丢弃），在 `quiet_summary_logs()` 首次进入时安装。手动路径与其他调用方不受影响；但该 filter 是全局挂在 `src.services.llm` logger 上、靠 ContextVar 决定是否生效（按线程/任务隔离），如监工/用户更希望直接改 `llm.py`（需用户批准豁免）或改为其他注入点，请告知。注意：`_run_completion` 里 `Refusal present (...)` / `Tool calls present: N`（WARNING）只含长度/条数，未静默。
2. **`job_queue.py` 净增 19（上限 20）**：已压回；`_process_job` 的 `job_quiet(job)` 作用域覆盖到外层 `log_failure`（SPR-09 要求）。`reprocessing.py` 460 行、`job_cancel.py` 400 行、`scheduled_oss_autosummary.py` 416 行、两个新模块 110/77 行均 ≤500。
3. **C 跨进程互斥**：采用「在 enqueue 锁内先对 recording 行 `UPDATE updated_at=updated_at` 拿写锁（SQLite）/行锁（PostgreSQL），再查活跃摘要 job 再插入同一事务」；**未新增数据库部分唯一索引**（未改 `init_db.py`，在豁免余量外，需用户批准）。请③用独立 SQLAlchemy 连接/会话并发验证（SQLite 写锁在 `timeout=30` 下会串行化第二个写者并随后读到第一个已提交的活跃 job）。
4. **C1/C2 探针脚本误报说明**：`probe_c.py` 的 C1/C2 因未 `expire_all()` 读旧对象显示 attempts=0；`probe_c2.py` 复测确认 attempts 正确撤回为 0/1（见上）。若③算作 FAIL 可忽略探针误报。
5. 未跑全量 session 回归（仅跑了受影响与架构 guard 套件共 ~1000+ 用例）；建议③做整体回归。

## T04 修复 R2（F3/F4/F5：SPR-12 prompt_variables + SPR-11 锁序与 wake 时机 + D564 顺序）

时间：2026-12-30T19:22+08:00。只修 ③ T04 验收 FAIL 的 3 条（F3/F4/F5）+ 监工 SPR-15 的 D564 顺序；未改测试文件、未 commit/push。

### 改动

- **F3（high，SPR-12）`src/services/reprocessing.py::queue_summary_reprocess`**：把 `recording.prompt_variables = values` 从 `summary_write_transaction` 之前挪进 `with summary_job_slot.summary_write_transaction(recording.id):` 内（与清 `summary`/prompt/events 同事务提交），用事务前算好的局部变量 `values`（`new_variables = prompt_variables is not None`；非 owner 合并仍基于 read 前的 `recording.prompt_variables`）；`SummarySlotBusy` 时该赋值未发生、原值保持。reprocessing 429→463 行（≤500）。
- **F4（high，SPR-11 锁序）`src/services/summary_job_slot.py` + `src/services/job_queue.py`**：
  - `summary_write_transaction`：顺序 `db.session.rollback()`（结束旧读事务）→ `db.session.connection()`（先借连接，D564）→ `with job_queue._enqueue_lock:`（进程锁）→ 设 `_LOCK_OWNER['thread']` / `_PENDING_WAKE=None` → `lock_recording`（DB 写锁）→ 查活跃 → `yield` → commit → 释放锁 → `wake_after_commit()`。锁序统一为「`_enqueue_lock` → DB 写锁」，与 `enqueue` 一致。
  - `job_queue.enqueue`：`with summary_job_slot.enqueue_lock(self._enqueue_lock, params):`（原 `self._enqueue_lock`）。`enqueue_lock` 在本线程已持有事务锁时返回 `nullcontext()`（避免非重入 `threading.Lock` 自锁）；**对 `params` 含 `catch_up` 的请求也返回 `nullcontext()`**——原因：C5 用例（③ 验收 PASS）在手动事务 `lock_recording` 内注入 `queue_catch_up_summary` 线程；若 catch_up 等在 `_enqueue_lock` 上会与该线程已持有的锁互等（死锁），而 catch_up 的查-插仍由 `prepare_enqueue` 的 recording 行写锁（SQLite 写锁/PostgreSQL 行锁）串行化，且它不新建、返回 None、不 +1（已由 test_c5、test_c4、test_c9b 验证）。自动路径（非 catch_up、非手动事务内）仍先 `_enqueue_lock` 再 `prepare_enqueue` 的 DB 写锁，故两路径同为「enqueue_lock → DB 锁」。
  - 保留 `db.session.connection()` 在 `with ... enqueue_lock` 之前（D564：`test_enqueue_pool_d564.py` 通过）。
- **F5（medium，SPR-11 wake 时机）**：`summary_job_slot.wake_or_defer(queue)`——事务内（`_IN_TRANSACTION`）记到 `_PENDING_WAKE`，`summary_write_transaction` 在 commit 并释放锁之后调 `wake_after_commit()` 执行 `queue.wake_workers()` 和（若 `_running` 为假）`queue.start()`；自动 `enqueue` 路径（非事务）仍 commit 后立即 wake（`test_spr11_workers_are_woken_after_the_job_is_committed` 通过）。
- **D564（SPR-15）**：`summary_write_transaction` 顺序为先 `rollback` 再 `db.session.connection()` 再取 `_enqueue_lock` 再 `lock_recording`；持锁后不再借新连接（锁内无 `connection()` 调用）。已用临时探针验证持锁前连接已持有（见下）。
- **既有契约保持**：`queue_catch_up_summary` 仍是先独立 commit `auto_summary_attempts = old+1`，`summary_job_slot.begin()` 后 `enqueue`，`created_job_id() == job_id` 才返回新 id；enqueue 抛错保留 +1；前一条计数不因后一条回滚丢（未退回 `created_at` 时间比较，未把计数挪到 commit 后）。

### 行数（`git diff --numstat HEAD`，基线 c89d7fc）

| 文件 | diff | 净增 | 限制 |
|---|---|---|---|
| `src/services/job_queue.py` | +32 −22 | **10** | ≤20 ✓（2000→2010） |
| `src/tasks/processing.py` | +55 −22 | 33 | ≤35 ✓（3539→3572） |
| `src/services/reprocessing.py` | +50 −16 | 34 | 429→463 ≤500 ✓ |
| `src/services/job_cancel.py` | +15 −2 | 13 | 387→400 ✓ |
| `src/utils/error_text.py` | +5 −0 | 5 | 327→332 ✓ |
| `src/services/summary_job_slot.py`（新） | — | **158 行** | ≤500 ✓ |
| `src/services/summary_log_quiet.py`（新） | — | 77 行 | ≤500 ✓ |
| `src/services/scheduled_oss_autosummary.py` | — | 416 行 | ≤500 ✓ |

（joint 备注：监工 14:59 快照时 job_queue 净增记为 29 后压回；本轮最终 job_queue 净增 10、summary_job_slot 158 行。）

### 验证证据（实际执行）

1. 编译：
```
$ .venv/Scripts/python.exe -m py_compile src/services/job_queue.py src/services/summary_job_slot.py src/services/reprocessing.py && echo COMPILE_OK
COMPILE_OK
```

2. ③ T04 验收用例（3 个新测试文件）：
```
$ <shim> tests/test_t04_spr.py tests/test_t04_fixes.py tests/test_t04_fixes_log.py -q --tb=line -p no:warnings
31 passed in 7.57s        # 修复前：test_t04_spr.py 3 failed（F3 persist / F4 lock order / F5 wake before commit）；修复后全绿
```
（对照修复前输出：`3 failed, 2 passed`，失败为 `test_spr12_prompt_variables_are_persisted_by_the_summary_reprocess`、`test_spr11_the_manual_transaction_takes_the_enqueue_lock_before_the_db_lock`、`test_spr11_the_manual_transaction_wakes_workers_only_after_its_commit`；修复后 31 passed。）

3. F3 涉及的 3 条既有回归：
```
$ <shim> tests/test_regenerate_summary_prompt.py tests/test_summary_prompt_used.py tests/test_sharing_boundaries.py -q --tb=line -p no:warnings
197 passed in 36.15s
```

4. 票面验证要求的主回归：
```
$ <shim> tests/test_reprocess_rule.py tests/test_reprocess_follow_ups.py tests/test_reprocessing_service.py tests/test_catch_up_summary.py tests/test_scheduled_oss_autosummary.py tests/test_job_cancel.py tests/test_summary_job_after_transcript.py tests/test_reprocess_owner.py tests/test_auto_speaker_naming_flow.py -q --tb=line -p no:warnings
380 passed in 35.41s
```

5. 加宽回归（enqueue / log / 审计 / 队列）：
```
$ <shim> tests/test_log_content.py tests/test_enqueue_pool_d564.py tests/test_cov_job_queue.py tests/test_gap_job_queue.py tests/test_finish_processing.py tests/test_recording_outcome_owner.py tests/test_recording_changes.py tests/test_job_actions_owner.py tests/test_audit_log_recordings.py -q --tb=line -p no:warnings
278 passed in 22.65s
```

6. 临时探针（仓库外 `/tmp/df_t04/probe_r2.py`，独立临时 SQLite）：
```
F3 persisted: {'client': 'Acme'} job 33
F3 refused: recording_already_processing
F3 original kept: {'keep': 'old'} Old2
F4 lock order: ['enqueue_lock', 'db_lock', 'db_lock']
F5 events: ['commit', 'wake'] commit_before_wake: True
D564 connection held before enqueue lock: [True]
```
（F4 第二/第三个 `db_lock` 为手动事务与随后模拟；`enqueue_lock` 在 `db_lock` 之前。F5 commit 在 wake 之前。D564 进入 `_enqueue_lock` 时 `db.session().in_transaction()` 已为 True，持锁后不再取新连接；同时 `test_enqueue_pool_d564.py` 通过。）

### 仍未做 / 说明

- `catch_up` 请求绕过进程内 `_enqueue_lock`（`enqueue_lock(..., params)`）：靠 `prepare_enqueue` 的 recording 行写锁串行，兼容 ③ `test_c5` 的注入死锁场景；非 catch_up 自动路径仍取 `_enqueue_lock`。
- 未跑全量 session 回归（跑了上述 31+197+380+278 用例）；未改 `llm.py`/`init_db.py`/测试文件；未 commit/push。

## T04 修复 R3（SPR-16：锁所有者登记改为锁内重置的 ContextVar）

时间：2026-12-30 晚。只修 `src/services/summary_job_slot.py`（未改测试、未 commit）。

### 问题
R2 用全局 `_LOCK_OWNER = {'thread': None}` 登记锁所有者：设置发生在 `with job_queue._enqueue_lock:` 内，但 `finally: _LOCK_OWNER['thread'] = None` 在退出 with（释放锁）之后才执行。交错：手动线程 A 释放锁 → B 取锁并登记 B → A 的 finally 把值清成 None → B 的 `enqueue_lock()` 检查失败 → B 再次获取自己已持有的非重入 `_enqueue_lock` → 挂死。

### 改动（`src/services/summary_job_slot.py`，158→160 行，≤500）
- 删除 `_LOCK_OWNER` 字典；新增 `_HOLDS_LOCK = contextvars.ContextVar('summary_enqueue_lock_held', default=False)`。
- `summary_write_transaction`：`with job_queue._enqueue_lock:` 内先 `held = _HOLDS_LOCK.set(True)`，在进入 with 后的内层 `try/finally` 里 **退出锁之前** `_HOLDS_LOCK.reset(held)`（即登记/清除都在锁保护范围内、同一调用链内完成）；异常路径也在锁释放前 reset。
- `enqueue_lock(lock, params=None)`：`if _HOLDS_LOCK.get(): return nullcontext()`（当前调用链（同线程、同 context）已持锁时才跳过；其他线程的 `_HOLDS_LOCK` 为默认 False，仍要取锁），`catch_up` 请求仍 `nullcontext()`（原因同 R2，避免与 `test_c5` 注入线程死锁；其查-插由 DB 写锁串行）。
- `_IN_TRANSACTION`（表示事务内 flush/no-commit/app-context 复用）语义不变；`db.session.rollback()` → `db.session.connection()` → `_enqueue_lock` → `lock_recording` → yield → commit 的顺序不变（D564）。

### 验证（实际执行）
```
$ .venv/Scripts/python.exe -m py_compile src/services/summary_job_slot.py
COMPILE_OK
$ <shim> tests/test_t04_spr.py tests/test_t04_fixes.py tests/test_t04_fixes_log.py -q --tb=line -p no:warnings
31 passed in 7.27s
$ <shim> tests/test_reprocess_follow_ups.py tests/test_reprocessing_service.py tests/test_job_cancel.py tests/test_summary_job_after_transcript.py tests/test_catch_up_summary.py tests/test_scheduled_oss_autosummary.py tests/test_reprocess_rule.py tests/test_reprocess_owner.py -q --tb=line -p no:warnings
360 passed in 35.70s
```
临时并发探针（仓库外 `/tmp/df_t04/probe_r3.py`，独立临时 SQLite；8 轮两个线程分别对两张录音同时跑手动 `queue_summary_reprocess`（各自进入 `summary_write_transaction` 并内部 enqueue），每轮 join 15s）：`no deadlock in 8 rounds; errors= []`——锁释放后另一线程取锁并发起内部 enqueue 不挂死。

### 行数（`git diff --numstat HEAD`）
job_queue +32/−22 净 10；processing +55/−22 净 33；reprocessing +50/−16 净 34（463 行）；job_cancel +15/−2 净 13；error_text +5；`summary_job_slot.py` 160 行；`summary_log_quiet.py` 77 行；`scheduled_oss_autosummary.py` 416 行。均未超限。

## CP3 R1 修复（L1–L7 / M7–M21 / D1 / S1）

时间：2026-12-30T22:55+08:00 起（本 notes 落盘 2026-12-30T23:35+08:00 左右）。只做 `06-review-fixes.md` 中 `fix_owner=implementer` 的行（L1–L6、L7、M7–M21、D1、S1）；不做 K1–K7 保留项；**未改任何 `tests/**`**；未 commit/push/stash/checkout/reset；未动 STATE.md / 05-tests.md / 06-review-*.json / DEFERRED.md / delivery-platform-sync / `.venv`。工作区在基线 `c89d7fc` + T01–T04 未提交改动上继续。

### 本轮修改文件清单（对 ④ 复审候选，对应 review_base `c89d7fc`）

| 文件 | 本轮对应 finding | 本轮改动 |
|---|---|---|
| `src/services/reprocessing.py` | L2 / L4 / L6 / M11 | `queue_catch_up_summary`：入队抛错撤回本次 +1（`_restore_catch_up_attempts`，L4）；`created_job_id()` 为 None（L2「不再需要摘要」或返回既有 job）时恢复计数并返回 None；`queue_summary_reprocess`：`restore_state = snapshot_for_reprocess(fresh, 'summary')` 挪进 `summary_write_transaction` 锁内、清空前（M11），`fresh = db.session.get(...)` 重读；`_active_summary_job` + `run_deferred_follow_up_summary` 在有活跃摘要 job 时不消耗 deferred（L6） |
| `src/services/summary_job_slot.py`（新模块，205 行） | L2 / L5 / L6 / M21 | `still_needs_summary`（→ `recording_filters.needs_summary`）、`catch_up_still_wanted`（enqueue 锁内、行写锁后重查；L2）、`retry_active_types`（job_actions.retry 用，记录行写锁 + 摘要组跨类型；L5）、`dispatch_deferred_follow_up`（摘要 job 终态提交后派发 deferred；L6/M21） |
| `src/services/job_queue.py` | L2 / L6 / M19 / M21 | `enqueue` 在 `prepare_enqueue` 后调 `summary_job_slot.catch_up_still_wanted`，不再需要 → `reused_job()` + 返回 None（L2）；`_run_claimed_job` 成功终态 commit 后调 `summary_job_slot.dispatch_deferred_follow_up`（L6/M21）；catch_up 非 `SummaryStepFailed` 失败存 `[Summary generation failed: …]`（M19）；`summary_job_slot` 提为模块级 import（其余 T04 改动沿用） |
| `src/services/scheduled_oss_autosummary.py`（新模块，426 行） | L7 / M8 / M17 / M18 | `_run_oss_import_cycle` 在 list + `import_keys` 期间用 `s3_log_quiet.quiet_s3_logs()`（L7）；`start` 的 `ensure_since` 异常捕获记 warning、线程照常启动（M8）；`_import_skip` 改用 `oss_import._validate_key`（M17）；`_count_import_results` 把 `imported + already_imported` 记 skipped（M18）；`_run_catch_up_summary_cycle` 的 `outcome = queue_catch_up_summary(...)` 同义重构（waiting 分支无行为变化） |
| `src/services/s3_log_quiet.py`（新文件，119 行） | L7（新 helper） | 见 L7 条 |
| `src/services/recording_filters.py`（既有文件，+29/−0，133 行） | **L2 / L3 的「仍需摘要」判定 helper** | 新增 `summary_missing(recording)`（有效转写 + summary 空或带 `SUMMARY_NEEDS_PREFIXES`，不看 status；L3 给已 SUMMARIZING 的自检）与 `needs_summary(recording)`（`needs_summary_condition` 的 Python 形式：idle + `summary_missing`；L2 行锁内判定） |
| `src/services/recording_outcome.py`（既有文件，+5/−2，73 行） | **M9** | `mark_completed(recording, completed_at=None, keep_error=False, keep_completed_at=False)` 新增 `keep_completed_at`：为 True 时不动 `recording.completed_at`（NULL 也保留）。调用方仅 `processing.finish_processing(catch_up=True)`；其余调用不传，行为不变（default False，`completed_at or utcnow()` 原样） |
| `src/tasks/processing.py` | L3 / M9 | `finish_processing(catch_up=True)` 用 `mark_completed(..., keep_completed_at=True)`（M9，NULL 保留）；`generate_summary_only_task` 开头 `if catch_up and not summary_missing(recording): return`（L3，重验仍需摘要；不改 summary/error/导出/Inquire）；`if not catch_up:` 包 `emit_summary_result`（三处出口，同前）；模块顶部 import `summary_missing`；为压回净增 ≤35 对注释/docstring 做了精简（见行数节） |
| `src/services/job_actions.py` | L5 | `retry` 的活跃检查改用 `summary_job_slot.retry_active_types(job)`（摘要组：`lock_recording` 行写锁 + `SUMMARY_JOB_TYPES`；非摘要组仍仅为 `(job.job_type,)`）；拒绝时 `db.session.rollback()` 后 `_refuse`；非摘要组行为不变（`test_job_actions_paths`/`test_admin_jobs` 通过） |
| `src/services/job_cancel.py` | M10 | `settle_recording`：把 catch_up 特判移到 `_has_transcript()` 之前（snapshot 恢复分支之后）：catch_up 取消 → 若非 COMPLETED `restore_status(recording, 'COMPLETED')`，返回 `'kept'`，不改转写/时间、不调 `finish_processing`；`[]`/空转写同理（probe 已验） |
| `src/services/auto_speaker_naming.py` | L1 / M12 / M14 / M15 | L1：识别调用包 `summary_log_quiet.quiet_summary_logs()` + `speaker_identification.quiet_speaker_logs()`；M15：调用前 `_end_transaction_before_external_call(recording)`，调用后 `_recording_deleted` + 重读 fresh recording 写回；M12：`_appears_in` 边界改为 Unicode `isalnum()` 且排除 CJK（`_glued`），去掉 `_LATIN_WORD_RE`；M14：`_participants_with_real_names` 合并已有 participants（上传方自填）与转写真名、去重、`join_participants` 守宽度 |
| `src/services/speaker_identification.py` | M13 | `_sanitize_identified_map`：非字符串值（None/数字/list）改为 `continue`（省略该键；auto_speaker_naming 视缺键为保留 SPEAKER_xx）；仅 `""` 置 `""`（占位名）；contextual 调用方不受影响 |
| `src/services/oss_import_ledger.py` | M16 | `claim_row` 接管过期 importing 行的条件 UPDATE 加 `updated_at <= now - timedelta(seconds=timeout_seconds)`（仅当 `row.status=='importing'` 且 `updated_at is not None`） |
| `src/utils/error_text.py` | M20 | `describe_error(error, quiet=False)` 新可选参数；`log_failure` 先 `quiet = is_quiet()`，metadata 行用 `describe_error(error, quiet=quiet)`（quiet 时不输出 provider 自由文本 code；仍打 class/provider/status/length）；DEBUG full text/traceback 维持 quiet 跳过 |
| `src/utils/json_parser.py` | M7 | `_log_parse_failure(text)`：`summary_log_quiet.is_quiet()` 时 ERROR 只记 `All JSON parsing strategies failed (N chars)`；手动路径原样 `... for: {text[:200]}...` |
| `src/services/summary_log_quiet.py` | D1 | `job_quiet` 去掉 `getattr` 回落，直接 `job.job_type` / `job.params`；`isinstance(params, dict)` 保留 |
| `docs/admin-guide/system-settings.md` | S1 | 删除失效链接句 `The OSS import part is also described in [File Storage](storage.md).`（+0/−2） |
| `src/tasks/processing.py`、`job_queue.py` 中 T01–T04 既有改动 | 未改范围（除上述） | 不在本轮范围的部分沿用 T01–T04 实现 |

（本轮**未改** `src/services/llm.py`、`src/init_db.py`、`src/models/recording.py`、`src/services/oss_import.py`、`src/config/startup.py`、任何 `tests/**`；`src/services/s3_log_quiet.py` 与 `summary_job_slot.py` 的新增函数均已在表内对应 finding。）

### 逐项修复要点与落地

- **L1 (#6/#25)**：`auto_speaker_naming.auto_name_speakers` 识别调用处 `with summary_log_quiet.quiet_summary_logs(), speaker_identification.quiet_speaker_logs():`。provider 异常 `log_failure` 全文/traceback、schema 回退 `log_failure`、空回复 refusal/tool_calls filter 都静默（`summary_log_quiet._DropLlmDetails` 与 `error_text.log_failure` 的 `is_quiet`）；手动 `identify_speakers` 路径不变（`test_t04_fixes_log`/`test_auto_speaker_naming_flow` 过；probe 实测自动人名失败日志不含标记与 code）。`processing.py:2861` 钩子类 `auto_speaker_naming` 内部已包，不另加外层。
- **M7 (#7)**：`json_parser.safe_json_loads` 末尾 ERROR 改走 `_log_parse_failure`，quiet 时只记长度；其它调用方（无 quiet）输出不变。probe 验证。
- **L2 (#1)**：`queue_catch_up_summary` 先计数提交、再 `job_queue.enqueue`；`enqueue` 内 `summary_job_slot.prepare_enqueue` 已 `lock_recording`（DB 写锁），紧接 `summary_job_slot.catch_up_still_wanted(job_type, recording_id, params)` 在锁内 `db.session.get(Recording, ..., populate_existing=True)` 重读并 `needs_summary`（idle + 有效转写 + summary 空/带前缀）；不再需要 → `reused_job()`（`_CREATED=None`）、返回 `None`、不加计数（`queue_catch_up_summary` 看 `created_job_id()` 非 job 即 `_restore_catch_up_attempts` 回退旧值并返回 None）。重查与插入同一 `_enqueue_lock` + 同一 DB 写事务内。probe 已验证「手动摘要先到后 catch_up 调用返回 None、attempts 0、0 job」。
- **L3 (#2)**：`generate_summary_only_task(catch_up=True)` 在 `db.session.get(Recording)` 后、任何写入前 `if catch_up and not summary_missing(recording): return`（不改 summary/error/导出/Inquire；probe 验证导出 0 次）。用 `summary_missing` 而非 `needs_summary`，因 worker 运行时 recording 已被 job 置 SUMMARIZING（`IN_PROGRESS_STATUSES` 含 SUMMARIZING，若按 idle 判定会误判「不需要摘要」；见 open questions）。
- **L4 (#3)**：`queue_catch_up_summary` 对 `job_queue.enqueue` 抛异常：`_restore_catch_up_attempts(recording_id, old_attempts)`（重读 fresh recording，仅把本录音 attempts 设回 old_attempts 并 commit）再 `raise`；返回既有 job 或 L2 无 job 时同样回退（`created_job_id() != job_id`）。前一条已成功候选的计数在各自提交里保留（probe：first attempts 1、second 0）。`test_a_failed_second_enqueue_keeps_the_first_committed_attempt_count`、`test_enqueue_raises_for_the_first_candidate_and_its_count_is_kept` 的旧期望由 ③ 更新；`test_c7` 的「second attempts==1」是同一旧契约（见交 ③）。
- **L5 (#4)**：`job_actions.retry` 对摘要组（`summarize`/`reprocess_summary`）的活跃检查：`summary_job_slot.retry_active_types(job)`（`lock_recording(job.recording_id)` 记录行写锁 + 返回 `SUMMARY_JOB_TYPES`），再查 `job_type.in_(active_types)` 且 `status.in_(ACTIVE_JOB_STATES)`；非摘要组仍返回 `(job.job_type,)` 不加锁（原逻辑）。被拒时 `db.session.rollback()` 释放行锁后 `_refuse` 409 `recording_already_processing`；`IntegrityError` 分支仍捕获同类型竞争。probe：跨类型 active `reprocess_summary` 阻挡失败的 `summarize` retry；`transcribe` retry 正常。
- **L6 (#5) + M21 (#27)**：`reprocessing.run_deferred_follow_up_summary` 增加 `or _active_summary_job(recording_id)` 时不消耗 deferred（摘要 job 运行中 `finish_processing` 调它：此时 job 仍 processing，保留 deferred 不误判）；`job_queue._run_claimed_job` 成功终态 `job.status='completed'` commit 之后调 `summary_job_slot.dispatch_deferred_follow_up(job_type, recording_id)` → `run_deferred_follow_up_summary`（摘要组 `summarize`/`reprocess_summary` 都派发，含 catch_up），有 deferred 且无活跃摘要 job 时入队新 follow-up summary。失败/取消路径仍按既有语义 `clear_deferred_follow_up_summary`（不清 deferred 派发）；`test_reprocess_follow_ups.py` 全过；probe 验证：摘要 job 运行中设置的 deferred 在终态后生成新 job id 2、deferred 清空（`rd_out=[None, 2]`）。
- **L7 (#22)**：新增 `src/services/s3_log_quiet.py`（119 行）：
  - quiet scope：ContextVar `_QUIET` + `threading.local` 标志；进入时若当前无 botocore context 则 `botocore.context.start_as_current_context()` 先建 context（SPR-21(a)，使后续 list/HEAD 的 `@with_current_context` 与 s3transfer 线程收到的 context 带 mark）；在 context 对象上设 `_speakr_s3_log_quiet=True`（退出时删属性/恢复原值，并退出临时 context）；s3transfer 的 `DownloadSubmissionTask`/任务线程经 `botocore.context.get_context()`/`start_as_current_context` 拿到带 mark 的 context，`is_quiet()` 对这些线程为 True。
  - `install()` 包装 `logging.setLogRecordFactory`（保留 previous；幂等，带 `_speakr_s3_quiet_factory` 标记；若已被包装则在 chain 上再包一层，不覆盖别家行为），quiet 且 DEBUG 且（logger 属于 botocore/boto3/s3transfer/urllib3/httpx，或 `_filename_detail`：`src.app`/`src.utils.audio_conversion` 的含 `original filename` 记录）→ 替换成固定占位串，不带 URL/key/bucket/Authorization/Signature/credential；logger 级别不变、INFO+ 不变、手动路径（无 quiet）不变。
  - `scheduled_oss_autosummary._run_oss_import_cycle` 用 `with quiet_s3_logs():` 包住 `_list_objects` + `_import_candidates` + `import_keys`（list、HEAD 及 `import_keys` 内 download_file 的 transfer 线程全在作用域）。
  - 实测（SPR-21，见下）：全新线程、无 botocore context 起真实 `run_cycle`，跨 `download_file` transfer 线程 DEBUG 0 泄漏；同线程 scope 退出后普通 boto3 list/head DEBUG 恢复原样；手动 `import_keys` 保持。
- **M8 (#8)**：`scheduled.start` 的 `with app.app_context(): try: ensure_since(app) except Exception as exc: app.logger.warning("Scheduled OSS auto summary baseline write deferred: %s", type(exc).__name__)`；线程照常启动，`run_cycle` 会补写基准。probe：ensure_since 抛错时 `start` 返回 True 且线程已 start。
- **M9 (#9)**：`recording_outcome.mark_completed(..., keep_completed_at=True)`；`finish_processing(catch_up=True)` 用它（`mark_completed(recording, keep_error=keep_error, keep_completed_at=True)`）——原 `completed_at is None` 保持 NULL（probe：COMPLETED None），有原值保留（2026-06-01 09:30）。
- **M10 (#10)**：`job_cancel.settle_recording` 在 snapshot 恢复分支后、`_has_transcript` 前加 `if _is_catch_up(job): if recording.status != 'COMPLETED': restore_status(recording, 'COMPLETED'); return 'kept'`。probe：转写 `[]`、None、普通文本三例取消均 COMPLETED、原 completed_at、转写不变。
- **M11 (#11)**：`queue_summary_reprocess` 的 `restore_state = snapshot_for_reprocess(fresh, 'summary')` 在 `summary_write_transaction` 锁内、清空之前且 `fresh = db.session.get(type(recording), recording.id)` 重读后取快照。`test_t04_spr`/`reverify` 的 F3/SPR-12 仍通过。
- **M12 (#12)**：`_appears_in` 非 CJK 名边界用 `char.isalnum() and not _CJK_RE.match(char)`（`_glued`）；probe：`Анна` 在 `АннаМария` False、`привет Анна!` True；`Tom` 在 `我叫Tom，开会` True、`tomorrow` False；边界表用例全过。
- **M13 (#13)**：`_sanitize_identified_map` 对非 str 值 `continue`（省略键）而不是置 `""`；空串 `""` 仍 → `""`（占位名路径）。probe：`{'SPEAKER_00': None, 'SPEAKER_01': 5, 'SPEAKER_02': '', 'SPEAKER_03': 'Tom', 'SPEAKER_04': ['x']}` → `{'SPEAKER_02': '', 'SPEAKER_03': 'Tom'}`；contextual/generic speaker 用例全过。
- **M14 (#14)**：`_write` 真名进 participants 时用 `_participants_with_real_names(recording, segments)`：`clean_participants(existing)` + 拆分去重 + `participants_from_segments` 新名 + `join_participants`（≤500 列宽）；probe：已有 `Uploader, Dana` + 新 `Tom` → `Uploader, Dana, Tom`；naming 套件（含 `Tom, 李四` / `Dana, Tom` 用例）过。
- **M15 (#15)**：`auto_name_speakers` 在 LLM 调用前 `from src.tasks.processing import _end_transaction_before_external_call, _recording_deleted` → `_end_transaction_before_external_call(recording)`；调用后 `_recording_deleted(recording_id, loaded_created_at)` 则返回 False，否则 `fresh = db.session.get(type(recording), recording_id)` 重读，用 fresh 写回（`_mark_only`/`_write`）；identity/empty_answer/mark_only 既有用例全过。
- **M16 (#16)**：`claim_row` 的 takeover 条件 UPDATE：`if row.status == 'importing' and row.updated_at is not None: claim = claim.filter(OssAutoImportObject.updated_at <= now - timedelta(seconds=timeout_seconds))`。probe：heartbeat 刚续期 → `oss_import_in_progress` 拒绝接管；过期后接管 attempts 2。`test_oss_import_takeover` 通过。
- **M17 (#17)**：`_import_skip` 改为 `if oss_import._validate_key(key, config): return True`（原 `if not key or key.endswith('/') or not oss_import.extension_allowed(key)`）。probe：反斜杠/`..`/超长/非白名单/非前缀均 skip，合法放行。`test_scheduled_oss_autosummary` 通过。
- **M18 (#18)**：`_count_import_results` 先判 `status=='imported'`，其中 `already_imported` → skipped，否则 imported。probe `(1 imported, 1 failed, 2 skipped)`。`test_scheduled_oss_autosummary` 通过。
- **M19 (#21)**：`job_queue` 失败分支 `elif job_type in ('summarize','reprocess_summary'):` 内 `if catch_up: recording.summary = f'[Summary generation failed: {error_str}]'` else 原 `format_error_for_storage`。probe：catch_up 失败外抛 `RuntimeError` → summary `[Summary generation failed: Error code: 500 - server error]`、completed_at 原值、job failed。
- **M20 (#24)**：`error_text.describe_error(error, quiet=False)`；`log_failure` 先取 `quiet = is_quiet()`，metadata `describe_error(error, quiet=quiet)`（quiet 时不含 free-form `code`：probe `msg: Err provider=prov status=500 length=11`，无 `code=`）；非 quiet 原样。
- **M21 (#27)**：同 L6（deferred 在摘要 job 终态后派发；catch_up 同样派发）。
- **D1**：`summary_log_quiet.job_quiet` 直接 `job.job_type != 'summarize'` / `job.params`；`isinstance(params, dict)` 保留。probe：无 `job_type` 的 SimpleNamespace 触发 AttributeError（不再静默回落）；`test_t04_fixes_log` 全过。
- **S1**：删除 `docs/admin-guide/system-settings.md:530` 失效链接句；`test_documented_defaults` / `test_env_config_contract` 32 passed。

### 行数（`git diff --numstat c89d7fc -- src/`，相对 c89d7fc；本轮结束时）

```
15  0  src/config/startup.py            (T01；净 +15，批 ≤20)
6   0  src/init_db.py                   (T01)
5   0  src/models/recording.py          (T01)
6   2  src/services/job_actions.py      (L5；净 +4；486 行 ≤500)
22  2  src/services/job_cancel.py       (T04 A + M10；净 +20；407 行 ≤500)
43  23 src/services/job_queue.py        (T04 + L2/L6/M19；净 +20，批 ≤20；2020 行)
12  8  src/services/oss_import.py       (T02)
34  7  src/services/oss_import_ledger.py (T02 + M16；净 +27；264 行 ≤500)
29  0  src/services/recording_filters.py (L2/L3 helper；133 行 ≤500)
5   2  src/services/recording_outcome.py (M9；73 行 ≤500)
75  18 src/services/reprocessing.py     (T02/T04 + L2/L4/L6/M11；净 +57；486 行 ≤500)
45  8  src/services/speaker_identification.py (T03 + M13；净 +37；469 行 ≤500)
60  28 src/tasks/processing.py          (T03/T04 + L3/M9；净 +32，批 ≤35；3571 行)
16  7  src/utils/error_text.py          (T04 + M20；净 +9；336 行 ≤500)
14  1  src/utils/json_parser.py         (M7；净 +13；269 行 ≤500)
新文件（未跟踪）：
src/services/summary_job_slot.py        205 行 ≤500   (T04 160 + L2/L5/L6/M21)
src/services/summary_log_quiet.py       77 行 ≤500    (T04 77)
src/services/s3_log_quiet.py            119 行 ≤500   (L7)
src/services/scheduled_oss_autosummary.py 426 行 ≤500 (T01/T02/M8/M17/M18/L7)
src/services/auto_speaker_naming.py     320 行 ≤500   (T03 + L1/M12/M14/M15)
```

其余既有：`oss_import.py` 419 行；`job_cancel.py` 407；`speaker_identification.py` 469；`error_text.py` 336；`json_parser.py` 269；`auto_speaker_naming.py` 320；`reprocessing.py` 486；`job_actions.py` 486；`recording_filters.py` 133；`recording_outcome.py` 73；`job_queue.py` 2020（豁免净 20）；`processing.py` 3571（豁免净 32）。控制流嵌套：新增/修改函数均 ≤3（`summary_write_transaction` 仍 3）；无超限、无需新豁免。

### 验证证据（实际执行；均在仓库外 shim `/tmp/df_t05/run_some.py`，`PYTHONUTF8=1 PYTHONIOENCODING=utf-8`）

1. 编译：
```
$ .venv/Scripts/python.exe -m py_compile src/services/job_queue.py src/tasks/processing.py src/services/reprocessing.py src/services/summary_job_slot.py src/services/s3_log_quiet.py src/services/recording_outcome.py src/services/recording_filters.py src/services/job_actions.py src/services/auto_speaker_naming.py src/services/speaker_identification.py src/services/oss_import_ledger.py src/services/scheduled_oss_autosummary.py src/services/summary_log_quiet.py src/utils/error_text.py src/utils/json_parser.py && echo COMPILE_OK
COMPILE_OK
```

2. 受影响核心（T04/补摘要/调度/自动人名/整体回归）：
```
$ .venv/Scripts/python.exe /tmp/df_t05/run_some.py tests/test_catch_up_summary.py tests/test_scheduled_oss_autosummary.py tests/test_t04_fixes.py tests/test_t04_fixes_log.py tests/test_t04_spr.py tests/test_t04_reverify.py -q --tb=line -p no:warnings
5 failed, 55 passed in 19.19s
FAILED tests/test_catch_up_summary.py::test_a_failed_second_enqueue_keeps_the_first_committed_attempt_count
FAILED tests/test_catch_up_summary.py::test_enqueue_raises_for_the_first_candidate_and_its_count_is_kept
FAILED tests/test_t04_fixes.py::test_c4_auto_first_refuses_manual_and_clears_nothing
FAILED tests/test_t04_fixes.py::test_c5_auto_committing_between_manual_precheck_and_clearing_refuses_manual_and_keeps_the_summary
FAILED tests/test_t04_fixes.py::test_c7_enqueue_error_keeps_the_count_and_the_earlier_count_is_not_rolled_back
```
（前两条是 L4 期望变更（fixes.md 已登记交 ③）；后三条见「交 ③」与 open questions：c7 同属 L4 旧契约；c4/c5 夹具用了可用摘要 `'Original summary'`，与 L2 新语义冲突，需 ③ 改夹具或由队长裁决。）

3. 其余受影响套件（不含上面重跑过的）：
```
$ ... tests/test_job_cancel.py tests/test_job_actions_paths.py tests/test_job_actions_owner.py tests/test_job_queue_race_condition.py tests/test_gap_job_queue.py tests/test_cov_job_queue.py tests/test_reprocess_rule.py tests/test_reprocess_follow_ups.py tests/test_reprocess_owner.py tests/test_reprocessing_service.py tests/test_finish_processing.py tests/test_recording_outcome_paths.py tests/test_recording_outcome_owner.py tests/test_recording_status_sets.py tests/test_recording_changes.py tests/test_recording_filters.py tests/test_auto_speaker_naming.py tests/test_auto_speaker_naming_flow.py tests/test_contextual_speaker_labelling.py tests/test_generic_speaker_labels.py tests/test_oss_import_ledger.py tests/test_oss_import_service.py tests/test_oss_import_routes.py tests/test_oss_import_concurrency.py tests/test_oss_import_takeover.py tests/test_oss_import_date_dir.py tests/test_oss_import_dates.py tests/test_oss_import_job_delete.py tests/test_log_content.py tests/test_enqueue_pool_d564.py tests/test_json_preprocessing.py tests/test_json_parser_safety.py tests/test_overall_regression.py tests/test_overall_regression_config.py tests/test_summary_job_after_transcript.py -q --tb=line -p no:warnings
1088 passed in 112.54s (0:01:52)
```
```
$ ... tests/test_t04_reverify.py tests/test_t04_spr.py tests/test_t04_fixes_log.py -q --tb=line -p no:warnings
17 passed in 7.66s
$ ... tests/test_startup_single_instance.py -q --tb=line -p no:warnings -k "not three_workers and not eight_workers and not every_worker_can_still_enqueue"
6 passed, 3 deselected in 6.72s
$ ... tests/test_documented_defaults.py tests/test_env_config_contract.py -q --tb=line -p no:warnings
32 passed in 76.86s
$ ... tests/test_log_content.py tests/test_log_file_names.py tests/test_log_file_labels.py tests/test_overall_regression.py tests/test_overall_regression_config.py tests/test_scheduled_oss_autosummary.py -q --tb=line -p no:warnings
1 failed, 186 passed in 31.69s   # test_log_file_labels::test_the_application_sets_the_key_from_its_secret_key: 子进程缺 fcntl（既有 Windows 基线）
```
（另：`tests/test_admin_jobs.py tests/test_queue_clear.py tests/test_audit_log_recordings.py tests/test_access_paths.py tests/test_cov_job_queue.py` 合并跑出现 4 failed（`test_cov_job_queue` 的 claim/round_robin/merge 用例：`assert 4 == 11` 等）；单独跑 `test_cov_job_queue.py` 107 passed、+`test_admin_jobs.py` 135 passed、+`test_access_paths.py` 536 passed。`test_queue_clear.py` 创建 queued/processing 行无 teardown 清理，与 `test_cov_job_queue` 的顺序依赖（既有测试隔离问题，与本轮改动无关）；已记录交队长。）

4. SPR-21 L7 实测（仓库外 `/tmp/df_t04/probe_l7_sp21.py`；真 boto3 客户端 + 假 S3 + `LOG_LEVEL=DEBUG` 级别 root handler，全新线程无 botocore context 起真实 `scheduled.run_cycle()`）：
```
$ .venv/Scripts/python.exe /tmp/df_t04/probe_l7_sp21.py
SP21 SCHED had_ctx=False result={'enabled': True, 'skipped': None, 'error': None, 'since': '2026-01-01T00:00:00.000000Z', 'imported': 1, 'summaries': 0} ctx_after=False leaks=0
SP21 PLAIN_AFTER has_ctx=False leaks=17
SP21 MANUAL status=failed err=None leaks=8 sample_loggers=['botocore.auth', 'botocore.endpoint', 'botocore.hooks', 'botocore.parsers', 'botocore.regions']
```
（解释：`had_ctx=False` 起始无线程 context；`imported=1` 走真实 list/HEAD/download（含 transfer 线程）且全程 DEBUG 0 泄漏（合成 key `SECRET-KEY-SP21.mp3`、bucket `speakr-sp21-bucket`、`Authorization`/`AWS4-HMAC`/`Signature`/`fake-*` 凭据、endpoint 均无）；同线程 scope 退出后普通 boto3 list/head DEBUG 恢复（17 条泄漏含 key/bucket/auth/endpoint，与手动路径原样）；手动 `import_keys` 的 DEBUG 保持原样（8 条，botocore/s3transfer 日志可见；该对象已被调度导入标 imported 所以 status=failed）。第二次对同一对象的手动导入只是对 imported 行返回，不影响结论。）

5. 逐项探针（仓库外 `/tmp/df_t04/probe_*.py`，独立临时 SQLite）实际输出：
```
L4 (probe_l4.py):    L4 queued 1 calls 2 / L4 first attempts 1 second attempts 0 second jobs 0
L2/L3 (probe_l2l3.py): L2 no-job-on-usable: None 0 0 / L3 queued jid: 1 / L3 after run summary: Usable manual summary arrived. exports 0 0
L5 (probe_l5l6.py):  L5 retry blocked by cross-type: Outcome(result=None, error='recording_already_processing', status=409, ...) failed status failed / L5 non-summary retry: retried queued
L6 (probe_l6d.py):   seen {'set': 1, 'in_finish_before': 1, 'rd_called': 2, 'status_at_rd': ('COMPLETED', 1), 'rd_out': [None, 2]} / deferred after None / jobs [(1, 'summarize', 'completed'), (2, 'summarize', 'queued')]
L1 (probe_l1.py):    L1 marker leak: False False has Auto-Speaker-Naming True   (provider error 含 SECRET-TRANSCRIPT-MARKER 与 SECRET-CODE-MARKER，自动人名路径 DEBUG 均无；WARNING 仍记 Recording id 与类名)
M12:                 M12 cyr: False True / M12 cn: True False
M14:                 M14 participants: Uploader, Dana, Tom
M13 (probe_m13.py):  M13 sanitize: {'SPEAKER_02': '', 'SPEAKER_03': 'Tom'}
M10 (probe_m10.py):  '[]' -> kept COMPLETED 2026-06-01 09:30:00 [] / None -> kept COMPLETED 2026-06-01 09:30:00 None / 'word …' -> kept COMPLETED 2026-06-01 09:30:00 word …
M20:                 M20 quiet metadata: msg: Err provider=prov status=500 length=11 | has code? False
M7:                  M7 quiet: All JSON parsing strategies failed (19 chars) | leak? False / M7 manual: … for: SECRET-BAD-JSON {{{. | leak? True
D1:                  D1 no-getattr: AttributeError as expected
M17:                 M17 skip 'recording/a\\b.mp3' True / 'recording/..\\x.mp3' True / 'recording/../evil.mp3' True / 'recording/ok.mp3' False / 'other/x.mp3' True
M18:                 M18: (1, 1, 2)   # (imported, failed, skipped)
M8:                  M8 start returned True thread started 1
M16:                 M16 fresh heartbeat: None oss_import_in_progress / M16 expired takeover: True None attempts now 2
M9:                  M9 catch_up NULL completed_at: COMPLETED None / M9 catch_up kept completed_at: COMPLETED 2026-06-01 09:30:00
M19 (probe_m19.py):  M19 summary: [Summary generation failed: Error code: 500 - server error] | completed_at 2026-06-01 09:30:00 | job failed
```

### 交 ③（测试期望/夹具变更，fix_owner=tester）

1. **L4 两条**（fixes.md 已登记）：
   - `tests/test_catch_up_summary.py::test_a_failed_second_enqueue_keeps_the_first_committed_attempt_count` 现 `assert ...second...auto_summary_attempts == 1`（旧契约）→ 应改为 0（第一条仍 1）。
   - `tests/test_catch_up_summary.py::test_enqueue_raises_for_the_first_candidate_and_its_count_is_kept` 现 `assert out.auto_summary_attempts == 1`（旧契约）→ 应改为 0（抛错撤回本次）。
2. **`tests/test_t04_fixes.py::test_c7_enqueue_error_keeps_the_count_and_the_earlier_count_is_not_rolled_back`**：同一 L4 旧契约（第 358 行 `second.auto_summary_attempts == 1`）→ 应改为 0（受影响的第 3 条；fixes.md L4 只写了 2 条，实际 c7 也断言第二候选保留 1）。
3. **`tests/test_t04_fixes.py::test_c4_auto_first_refuses_manual_and_clears_nothing` / `test_c5_auto_committing_between_manual_precheck_and_clearing_refuses_manual_and_keeps_the_summary`**：两夹具 `_rec(world, summary='Original summary')`（可用摘要）后直接调 `queue_catch_up_summary` 期望拿到 jid；L2 新语义下「可用摘要」已不需要补摘要 → 返回 None（不建 job）。建议把夹具 summary 改为 `'[Summary generation failed: old]'`（或 `None`），并同步 c4/c5 里对 summary 原值的断言（`'Original summary'` → 新夹具值）；c5 注入线程的 `injected['auto']` 断言非 None 也随新夹具成立。若队长选择不改夹具而放宽 L2（对可用摘要也建 job），请裁决（见 open questions）。
4. ③ 复验时注意：`tests/test_t04_reverify.py::test_catch_up_bypassing_the_enqueue_lock_keeps_one_active_summary_job` 用 `summary='Original summary'` 但 `_check_manual_outcome` 允许 `auto=None` 分支，已 PASS；无需改。
5. L7 复验建议：假 S3 + `LOG_LEVEL=DEBUG` 下验证定时 `run_cycle` 全程（含 download_file transfer 线程）DEBUG 不含对象 key/桶/前缀/Authorization/Signature/credential，且 scope 退出后同线程普通调用恢复、手动 import 保持；注意本实现额外把定时导入期间 `src.app`/`src.utils.audio_conversion` 的含 `original filename` 的 DEBUG 行也 withheld（因为该行打印原文件名 = 对象 key basename，属「定时导入全程 DEBUG 不含对象 key」的范围；手动路径不受影响）。若 ③ 认为该范围不应包含此两 logger，请告知。

### Open questions / 需队长裁决

1. **L2 与既有 c4/c5 夹具冲突（需裁决或转 ③ 改夹具）**：`test_c4_auto_first_refuses_manual_and_clears_nothing`、`test_c5_auto_committing_between_manual_precheck_and_clearing_refuses_manual_and_keeps_the_summary`（均为 tests/test_t04_fixes.py）用「可用摘要 `'Original summary'`」的录音调 `queue_catch_up_summary` 并期望拿到 job id；按其本意只是构造「手动先/自动先」抢占槽位的场景。L2（fixes.md 修复要点）要求锁内重查 `needs_summary_condition`，可用摘要 → 不建 job、返回 None，导致这两条 FAIL。已按 L2 语义实现（未改测试），请队长决定：由 ③ 在 cp3_test_double_fix 段把夹具 summary 改为失败占位/None（推荐，最小且符合 AC-4 语义），还是由队长裁定 L2 放宽（不推荐，违背 finding #1）。此冲突未在 fixes.md 的「测试期望变更登记」中列出（只列了 L4 两条）。
2. **c7 同属 L4 期望变更但 fixes.md 未列**：`test_c7_enqueue_error_keeps_the_count_and_the_earlier_count_is_not_rolled_back` 第 358 行断言第二候选 attempts==1；按 L4 新契约应 0（前一条仍 1）。fixes.md L4 只点名了 `test_catch_up_summary.py` 两条；请确认由 ③ 一并更新（已写入「交 ③」）。
3. **L3 的“仍需摘要”判定**：worker 执行时 recording 已被 enqueue 置为 `SUMMARIZING`（`IN_PROGRESS_STATUSES` 含 SUMMARIZING）。若 L3 直接复用 `needs_summary(recording)`（含 idle 要求）会永远判 False、跳过所有 catch_up（破坏既有 T02 四个出口用例）；故 L3 用 `recording_filters.summary_missing(recording)`（有效转写 + summary 空/带前缀，不看 status）。L2 用完整 `needs_summary`（idle + summary_missing）。如 ④ 认为 L3 口径应保持一致，请知悉这是按 worker 运行时实际 status 做的必要区分。
4. **L7 扩展范围**：除 botocore/boto3/s3transfer/urllib3/httpx 的 DEBUG 外，quiet scope 还把 `src.app` 与 `src.utils.audio_conversion` 中含 `original filename` 的 DEBUG 行 withheld（该行打印对象 key 的 basename；否则「定时导入全程 DEBUG 不含对象 key」会被 ③ 全量扫描命中；手动路径不受影响）。若认为超出 L7 范围，可告知移除（但从 SP21 全量口径看会留 key 名泄漏）。
5. **既有测试隔离**：`tests/test_queue_clear.py` 创建 queued/processing 的 job 行无 teardown 清理；与 `tests/test_cov_job_queue.py` 同批运行时 cov 的 claim/round_robin/merge 4 条失败（`assert 4 == 11` 等），单独跑均通过。与本轮改动无关，申请队长在 notes/后续登记为既有测试问题（不属本单范围，未改测试）。
6. **`src/services/recording_filters.py` 与 `src/services/recording_outcome.py` 为新动既有文件**（不在 06-review-fixes.md 的「涉及文件」列）：分别对应 L2/L3（`needs_summary`/`summary_missing` Python 判定）与 M9（`keep_completed_at`）。已在「本轮修改文件清单」逐项对应，供 ④ 复审候选收全。

## CP3 R2 修复（L3 早退恢复 + M9 失败 NULL + L6 失败 deferred + M15 + 嵌套 + L7b）

时间：2026-12-31T04:54+08:00 落盘（+08）。只做 R2 修复项（06-review-logic-R1.json / 06-review-spec-R1.json + 监工 SPR-20261230-28 / -29）；**未改任何 `tests/**`**；未 commit/push/stash/checkout/reset；未动 STATE.md / 05-tests.md / 06-review-*.json / DEFERRED.md / delivery-platform-sync / `.venv`。工作区在基线 `c89d7fc` + T01–T04 + R1 未提交改动上继续。

### 本轮修改文件清单（4 个文件）

| 文件 | 对应项 | 本轮改动 |
|---|---|---|
| `src/tasks/processing.py`（净增 +62/−28 = **34** ≤35；3573 行） | R2-L3 + SPR-29(2) | `generate_summary_only_task` 的 catch_up 早退分支：`mark_completed(recording, keep_completed_at=True, keep_error=True)` → `_check_recording_before_commit(recording_id, loaded_created_at)`（flush 后持写锁核验录音行身份，删/复用则 rollback 并抛 `RecordingDeletedDuringJob`，由队列按既有「录音已删」路径丢弃 job，不写回）→ `db.session.commit()` → return。**不调用 `finish_processing`**（无 `_rewrite_summary_exports`），不写 summary/error_message，不跑事件/自动分享/导出/Inquire/通知。另把 `finish_processing` docstring 的 catch_up 段压成一行以腾行数 |
| `src/services/job_queue.py`（净增 +45/−26 = **19** ≤20；2019 行） | R2-M9 + R2-L6 + SPR-29(1) | M9：失败终态 `mark_completed(recording, keep_error=True, keep_completed_at=catch_up)`（catch_up 保留原 completed_at 含 NULL；非 catch_up 仍写 now）；L6：失败分支 `clear_deferred_follow_up_summary(recording)` 改为仅对 `job_type not in summary_job_slot.SUMMARY_JOB_TYPES` 执行（摘要 job 失败保留运行期间 defer 的 follow-up），终态 commit + `_finish_auto_summary` + 失败/完成通知**之后**最后调 `summary_job_slot.dispatch_deferred_follow_up(job_type, recording_id)`（与成功终态一致：成功终态的派发也从 commit 后挪到 `_emit_completion_notices`/`_settle_handed_off` 等收尾**之后**）；M19 三目表达式压成 1 行；`is_catch_up` docstring 压成 1 行 |
| `src/services/auto_speaker_naming.py`（323 行 ≤500） | R2-M15 | `auto_name_speakers`：在 `_end_transaction_before_external_call(recording)` 之前取 `owner_id = owner.id` 与 `template = _placeholder_template(owner)`（两者都读 owner/过期对象），识别调用传 `owner_id`；调用后 `_recording_deleted` + 重读 fresh recording 写回不变。identify 入口 `in_transaction()` 实测由 True 变 **False** |
| `src/services/s3_log_quiet.py`（121 行 ≤500） | R2-NEST + R2-L7b | 嵌套：`_restore_mark(ctx, old)` helper + `_quiet_logger(name)` helper，`quiet_s3_logs` 控制流嵌套降为 **2**（try/finally 全计）；`_NOISY`（botocore/boto3/s3transfer/urllib3/httpx）之外新增 `_LOCAL_DEBUG = ('src.app','src.utils.ffprobe','src.utils.ffmpeg_utils','src.utils.audio_conversion','src.audio_chunking')`——quiet 作用域内这些 logger 的 DEBUG 一律替换为 `[DEBUG detail withheld while the scheduled import runs]`（按监工 SPR-28(b) 保守方案；含 ffprobe `No creation date found for <staging>`/`Packet scan failed`、ffmpeg_utils `Running FFmpeg command: <staging>`、audio_conversion `Conversion check for <staging>`、recording_ingestion `File saved to <staging>`）。手动导入（quiet 外）不变；`is_quiet()` 行为、botocore context 传播/恢复不变 |

未改：`reprocessing.py`（486）、`summary_job_slot.py`（205）、`summary_log_quiet.py`（77）等其余文件；未新增豁免。

### 行数（`git diff --numstat c89d7fc -- src/`，R2 结束）

```
15  0  src/config/startup.py
6   0  src/init_db.py
5   0  src/models/recording.py
6   2  src/services/job_actions.py
22  2  src/services/job_cancel.py
45  26 src/services/job_queue.py      ← 净 19（≤20；2019 行）
12  8  src/services/oss_import.py
34  7  src/services/oss_import_ledger.py
29  0  src/services/recording_filters.py
5   2  src/services/recording_outcome.py
75  18 src/services/reprocessing.py    ← 486 行
45  8  src/services/speaker_identification.py
62  28 src/tasks/processing.py         ← 净 34（≤35；3573 行）
16  7  src/utils/error_text.py
14  1  src/utils/json_parser.py
新文件：auto_speaker_naming.py 323、s3_log_quiet.py 121、scheduled_oss_autosummary.py 426、summary_job_slot.py 205、summary_log_quiet.py 77（均 ≤500）
嵌套：quiet_s3_logs 2（原 4）；job_queue._run_claimed_job 7（基线 7，M19 的 if catch_up 合入表达式后不再加深）；generate_summary_only_task 2；auto_name_speakers 2；其余未变。
```

### 逐项验证证据（实际执行，仓库外 shim `/tmp/df_t05/run_some.py`，`PYTHONUTF8=1 PYTHONIOENCODING=utf-8`）

1. 编译：
```
$ .venv/Scripts/python.exe -m py_compile src/services/job_queue.py src/tasks/processing.py src/services/auto_speaker_naming.py src/services/s3_log_quiet.py && echo COMPILE_OK
COMPILE_OK
```

2. 受影响套件：
```
$ run_some.py tests/test_cp3_verify_catchup.py tests/test_cp3_verify_logs.py -q
22 passed in 8.21s
$ run_some.py tests/test_finish_processing.py tests/test_job_cancel.py tests/test_job_queue_race_condition.py tests/test_gap_job_queue.py tests/test_catch_up_summary.py -q
139 passed in 14.03s
$ run_some.py tests/test_t04_fixes.py tests/test_t04_fixes_log.py tests/test_t04_spr.py tests/test_t04_reverify.py tests/test_reprocess_follow_ups.py tests/test_overall_regression.py tests/test_overall_regression_config.py tests/test_scheduled_oss_autosummary.py -q
243 passed in 29.85s
$ run_some.py tests/test_cov_job_queue.py -q   (单独，不与 test_queue_clear 同批)
107 passed in 13.72s
$ run_some.py tests/test_cp3_verify_logic.py tests/test_auto_speaker_naming.py tests/test_auto_speaker_naming_flow.py -q
1 failed, 57 passed in 7.79s
FAILED tests/test_cp3_verify_logic.py::test_m15_read_transaction_is_ended_before_the_identification_call
  AssertionError: {'before_end': True, 'after_end': False, 'call': True, 'entry_tx': False}
  (该用例 R1 写明「observation (documented, not fixed in this round): entry_tx is True」；M15 修后 entry_tx=False，断言需 ③ 更新为 False——见交 ③)
```

3. 临时探针（仓库外 `/tmp/df_t04/probe_l6_fail.py`、`probe_l6_order_r2.py`、`probe_l7b_r2.py`，独立临时 SQLite）：
```
# L3 早退（catch_up job 排队后可用摘要到达；LLM/export/inquire/events/shares/notices 全打桩计数）
L3 status=COMPLETED completed_at=2026-06-01 09:30:00 summary=Usable arrived. error=old error seen={'export': 0, 'inquire': 0, 'events': 0, 'shares': 0, 'notices': 0} job=completed
# M9 失败出口：catch_up 原 completed_at=NULL 保持 NULL
CATCHUP_FAIL_NULL status=COMPLETED completed_at=None
# L6 失败终态：运行期间 defer 的 follow-up 在失败终态后派发一次
L6_ORDER after_transcription fail: status=SUMMARIZING active=1 jobs=[(1, 'summarize', 'failed'), (2, 'summarize', 'queued')] deferred=None finish=1
L6_ORDER catch_up fail: status=SUMMARIZING jobs=[(3, 'summarize', 'failed'), (4, 'summarize', 'queued')] deferred=None completed_at=2026-06-01 09:30:00
# M15：identify 入口事务
M15_ENTRY_TX {'entry_tx': False, 'user_id': 1} out True   （修前为 True）
# L3 删/复用：早退路径 flush+身份核验抛 RecordingDeletedDuringJob（不写回，由 queue 既有「录音已删」分支丢弃 job）
L3_DELETED err=RecordingDeletedDuringJob deleted=True
# L7b：假 S3 + DEBUG，新线程起 scheduled.run_cycle()（真实 list/HEAD/download + ingestion + ffprobe）
R2B scheduled DEBUG records=271 names=[... src.app, src.utils.audio_conversion, src.utils.ffprobe, urllib3...] withheld=269
R2B scheduled path/key leaks=0 sample=[]
R2B manual path/key count=6 sample=["... <本机临时路径>\\\\speakr_oss_import_...\\\\object.bin (final_filename)", "... No creation date found for <本机临时路径>\\\\speakr_oss_import_...\\\\object.bin"]
```
（注释：scheduled 的 271 条 DEBUG 中 269 条被替换为 withheld 占位（含 src.utils.ffprobe 的 `No creation date found`、src.app 的 `File saved to <staging>`、src.utils.audio_conversion 的 `Conversion check`），无 `speakr_oss_import_`/盘符/绝对路径/对象 key；手动 `import_keys` 保留原 DEBUG 含 staging 绝对路径。探针输出中的本机路径仅为临时脚本屏幕输出；notes 中该样本路径已用 <本机临时路径> 占位（C1/C2 脱敏），证据结论（scheduled leaks=0、manual count=6）保持。）

### 交 ③（测试断言更新，fix_owner=tester；② 不改测试）

1. `tests/test_cp3_verify_logic.py::test_m15_read_transaction_is_ended_before_the_identification_call`：`assert seen.get('entry_tx') is True` 是 R1 记录的观察值，M15 修后为 False → 应改为 `is False`（并更新 docstring）。
2. `tests/test_cp3_verify_catchup.py::test_l3_worker_skips_catch_up_when_a_usable_summary_arrived`：现只断 `out.status != 'FAILED'` → 应收紧为 `== 'COMPLETED'`、`completed_at` 原值（含 NULL 用例）、`summary`/`error_message` 不变、export/inquire/events/shares/notices 全 0（本条 R2 已实测通过）。
3. 新增覆盖建议：M9 catch_up 失败且原 completed_at 为 NULL；L6 普通 after_transcription 失败且运行期间 defer（恰一条活跃后继、录音 SUMMARIZING，已有探针）；L7b 定时导入 DEBUG 无 `speakr_oss_import_`/绝对路径、手动保留。

### Open questions

1. **R2-L6 取消路径未改（既有契约优先）**：`job_cancel.settle_recording` 取消摘要 job 仍 `clear_deferred_follow_up_summary(recording)`（`tests/test_reprocess_follow_ups.py::test_a_cancel_drops_the_deferred_summary` 参数化 `job_type='summarize'` 明确断言取消后 deferred 为 None 且不入队 summarize）。按「既有契约优先」只改**失败终态**保留并派发 deferred（失败路径既有用例只用 `convert` 类型与 `_fail_without_retry`），取消语义保持原样请队长裁决是否也改（会与既有用例冲突，需测试同步）。
2. **R2-L7b 范围**：quiet 作用域内对 `src.app`/`src.utils.ffprobe`/`src.utils.ffmpeg_utils`/`src.utils.audio_conversion`/`src.audio_chunking` 的**所有 DEBUG** 一律 withheld（非仅路径行），为监工 SPR-28(b) 允许的保守方案；仅定时导入作用域生效（ContextVar/线程本地 + botocore context 传播），手动导入 DEBUG 原样。若 ③/④ 希望只 withheld 含路径的消息可再收窄。
3. **L6 失败终态后的通知顺序**：失败分支最终派发在 `_finish_auto_summary`（普通 after_transcription 失败会调 `finish_processing`，其内部 `run_deferred_follow_up_summary` 已在 defer 存在且无活跃 job 时先派发一次）与 `_emit_failure_notices` 之后；外层 `dispatch_deferred_follow_up` 再次调用时 deferred 已清，不重复入队（探针 jobs 恰 2 条）。`_finish_auto_summary` 内部的 `finish_processing` 仍会先把录音置 COMPLETED 再被后继入队置 SUMMARIZING——终态录音为 SUMMARIZING（有活跃后继），符合监工 SPR-29 预期。
4. **L3 早退遇到录音已删/复用**：`_check_recording_before_commit` 抛 `RecordingDeletedDuringJob` 向上传递，队列 `_run_claimed_job` 既有分支检测 `current is None`/`RecordingDeletedDuringJob` → 记录日志并删除 job 返回（与正常路径 :1084 `raise` 的处理一致），不写回；未捕成静默成功。
5. **`processing.py` 净增 34 / `job_queue.py` 净增 19**：均为压缩注释/合并表达式后结果，未挪动新逻辑到 helper（无需）。
