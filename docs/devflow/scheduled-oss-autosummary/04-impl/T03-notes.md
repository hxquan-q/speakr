# T03 实现 notes（自动说话人命名 + 同单修复 T02 F1/F2）

工作区：主工作区，分支 `feat/scheduled-oss-autosummary`（基线 `c89d7fc` + T01/T02 未提交改动）。**未改任何测试文件 / fixture / conftest**；未 commit / push / 部署；未碰 STATE.md / QUEUE.md / delivery-platform-sync 脏文件 / `.venv/`；未使用 `git stash`/`checkout`/`reset`。

## 改动摘要与涉及文件

### A. F1 / F2 修复（T02 验收 FAIL 两条）

- **F1（high，AC-4）`src/services/job_queue.py`**：失败终态 `mark_completed(recording, keep_error=True)` 改为 `mark_completed(recording, completed_at=recording.completed_at if catch_up else None, keep_error=True)`——仅 catch_up 传入原 `completed_at`，非 catch_up（普通 `after_transcription` 摘要失败）行为不变。`recording_outcome.mark_completed(recording, completed_at=None, keep_error=False)` 签名已支持 `completed_at`（`recording_outcome.py:54-63`）。
  - 行数：`git diff --numstat` = +19 −7（net **+12**），比 T02 收口时（net +20）还低，未超批准 +20。
- **F2（medium，AC-4）`src/services/reprocessing.py`**：`queue_catch_up_summary(recording, user)` 在 `auto_summary_attempts += 1` **之前**加 `if is_processing(recording): raise ReprocessError('recording_already_processing')`（与 `queue_follow_up_summary`/`queue_translation` 一致）。`git diff --numstat` = +20 −0（净增 +20；含 T02 的 `queue_catch_up_summary` 整体；文件 429 → 449，≤500）。
  - **调度侧 `src/services/scheduled_oss_autosummary.py::_run_catch_up_summary_cycle`**：新增 `except reprocessing.ReprocessError as exc:` 分支——rollback、`failed += 1`、`log.warning("Scheduled catch-up summary skipped: %s", exc.code)`，继续下一条（保持「单条失败不影响其他」；不打印转写/姓名）。文件 402 → 406 行（≤500）。
  - 测试 `tests/test_catch_up_summary.py` 9 用例全部转绿（见验证 2）。

### B. T03 自动说话人命名

**新建 `src/services/auto_speaker_naming.py`（287 行，≤500；AST 控制流嵌套最大 3）**：

- `auto_name_speakers(recording)`：不抛异常；返回 True 表示至少改名了一个说话人。外层 try/except → rollback + `log.warning` 仅记 `recording.id` 与 `type(exc).__name__`。
- `_eligible(recording)`：`scheduled_oss_autosummary.load_config().enabled` 为真；`get_since()` 非 None 且 `recording.created_at >= since`（无 created_at 视为不符合）；`auto_speaker_named_at is None`；owner `is_admin`（`db.session.get(User, recording.user_id)`）。不满足 → 返回 False，不写任何东西。
- `_segments_and_labels(recording)`：`json.loads(recording.transcription)` 必须是**非空 list**（分段 JSON），收集 `speaker` 首次出现顺序且 `is_generic_speaker_label` 为真的标签（保守：已有真名如声纹/服务给名的不动）。非 list/解析失败 → 返回 False（不设标记）。
- **无 generic label**（全是真名）：`_mark_only` 只写 `auto_speaker_named_at = now` 并 commit（核验录音身份见下）。
- 调 `speaker_identification.identify_speakers_from_transcript(segments, owner.id)`（无候选名单），并包在 `speaker_identification.quiet_speaker_logs()` 上下文内（见下「DEBUG 日志」）。
  - 抛异常（含 `LLMNotConfiguredError`/`ValueError`）→ 不改名，`_mark_only` 写标记并 commit，记 `type(exc).__name__`，返回 False。
  - 返回 `{}` / 非 dict → 视为失败：不改名，写标记并 commit，返回 False（LLM 解析失败 `safe_json_loads(..., {})` 的语义）。
  - 非空 dict：`_outcomes` 对每个 generic 标签：键**缺失** → 保留 `SPEAKER_xx`；键存在且值为空串/非字符串 → 占位名；键存在非空 → 走反瞎猜门禁（`_identified_real_name`）：
    1. 去空白后为空或 `is_generic_speaker_label(name)` 真 → 未识别；
    2. 与转写中已有真实姓名（其他 speaker 字段里 `is_real_speaker_name` 为真的值，去空白 + 忽略大小写）相同 → 未识别（已有真名不动，该说话人用占位名）；
    3. 与本次其他说话人分配到同一名字（去空白 + 忽略大小写）→ 涉事**都**未识别（一词一人）；
    4. 名字须在转写原文（所有 `sentence` 拼接）中出现，忽略大小写：CJK 名子串匹配；其他名按「前后不是拉丁字母/数字（含带重音拉丁 `\u00c0-\u024f`/`\u1e00-\u1eff`）」判断（**不用 `\b`**——Python 的 `\b` 把汉字算单词字符，「我叫Tom，今天开会」「请Tom来说一下」会被误判为未出现，监工指出已修）。不满足 → 未识别。
- 占位名 `_placeholder_names`：locale 取 owner `output_language` → `ui_language`（`normalize_language_code` / `match_language` 归一），读 `load_locale(code)['transcription']['speaker']` 模板（如 zh `发言人 {{number}}`、en `Speaker {{number}}`）；拿不到模板回退 `发言人 {{number}}`。从 1 起按 generic label 首次出现顺序编号（index+1），**每个占位说话人各不同**；若与转写里已有任何 speaker 名冲突则递增数字直到不冲突；占位名本身是 generic label（`is_generic_speaker_label('发言人 1')==True`、`Speaker 1` 亦 True）。
- 写回 `_write`：只在有改名时改 segments 的 `speaker` 值（真名或占位名；其他不动）；`recording.transcription = json.dumps(segments, ensure_ascii=False)`；若有**真名**才 `recording.participants = participants_from_segments(segments)`（自动排除占位名）；有改名即 `voice_profiles.record_label_names(recording, {原标签: 新名})` 同步 `speaker_label_map`（对占位名与真名都同步，只更新映射、不建档/不训声纹/不提交）；**不调用** `apply_speaker_names`/`apply_speaker_map`/`update_speaker_usage`/`update_voice_profiles(apply_names_to_profiles)`/`create_speaker_snippets`。最后 `recording.auto_speaker_named_at = now`。
- 录音身份保护 `_still_own_row`：写入（改名分支与只有标记分支共用）先 flush（取写锁）、再调 `src.tasks.processing._check_recording_before_commit(recording.id, loaded_created_at)`；若抛 `RecordingDeletedDuringJob`（行已删或 created_at 已变）→ 该函数已 rollback，记日志、返回 False、**不提交**（不写旧转写的标记/改名）。通过才 `db.session.commit()`。与 `processing.py:293-313` 同模式。
- 调试日志：每次改名后 `log.info("[Auto-Speaker-Naming] Recording %s: speakers=%d renamed=%d", ...)`（只 id/计数）；失败 `log.warning(... %s %s, recording_id, type(exc).__name__)`；运行期不打转写正文/姓名/响应。

**`src/services/speaker_identification.py`（431 → 464 行，≤500；diff +39 −7）**：新增
- `_QUIET = contextvars.ContextVar('speaker_identification_quiet', default=False)` 与 `quiet_speaker_logs()` 上下文管理器（try/finally reset，**只当前线程/任务**，不影响其它路径或并发请求）；
- `_debug(log, message, quiet)`：`_QUIET` 为真时用 `quiet` 文案（只长度/条数）。
- 替换 6 处含正文/姓名/原始响应的 DEBUG：`Formatted transcript (first 500 chars)`、`LLM Raw Response (schema mode)`、`LLM Raw Response`、`Parsed identified_map`、`Sanitized identified_map`、`Final speaker_map`。quiet 模式分别输出字符数/标签数/`N entries`/条数；非 quiet 行为与原文不变。
- `import json` 补回（我第一版误删，已恢复）；`contextvars`/`contextmanager` 新增。

**`src/tasks/processing.py`（3539 → 3569；diff +47 −17，net +30，≤批准 +35）**：在现有 `auto_speaker_labelling` 块之后、`_auto_summary_decision(recording)` / `generate_title_task` 之前插入：
```python
try:
    from src.services import auto_speaker_naming
    auto_speaker_naming.auto_name_speakers(recording)
except Exception as e:
    current_app.logger.warning(f"Speaker auto naming failed for recording {recording_id}: {type(e).__name__}")
```
（T02 的 catch_up 收尾改动仍在；T03 新增 6 行。总净增 +30。）

**`docs/admin-guide/system-settings.md`**（+22 行，仅改 Scheduled OSS import 节第 3 条，脱敏）：说明自动人名时机、反瞎猜门禁（原文出现+一词一人+非 label+已用真名不覆盖）、占位名规则（owner 界面语言 `transcription.speaker` 模板，按首次出现顺序编号）、漏键/失败保留 `SPEAKER_xx`、不建档/不训声纹/不计数、真名进 participants、占位名不进 participants、以及「需要标注说话人」筛选不再命中占位名录音的已知影响。

### 未改动（明确不做）
- 不改任何测试/fixture；不改 `record_state`/`recording_outcome.py`；不改 `recording_filters.py`；不 commit/push/部署。监工 SPR 三条（catch_up 取消走 finish_processing、LastModified 缺失对象保留、补摘要并发窗口）按队长指示留待后续单。

## 行数统计（`git diff --numstat` 相对 HEAD；新文件 wc -l）

| 文件 | diff | 净增 | 批准/上限 |
|---|---|---|---|
| `src/services/auto_speaker_naming.py`（新） | — | 287 行 | ≤500，嵌套 ≤3 ✓（AST 最大 3） |
| `src/services/speaker_identification.py` | +39 −7 | +32 | ≤500（464），嵌套 ≤2 ✓ |
| `src/services/job_queue.py` | +19 −7 | +12 | 豁免 +20 ✓（未增） |
| `src/services/reprocessing.py` | +20 −0（含 T02） | +20 | 429→449，≤500 ✓ |
| `src/services/scheduled_oss_autosummary.py` | — | 402→406 行 | ≤500，嵌套 ≤3 ✓ |
| `src/tasks/processing.py` | +47 −17 | +30 | 豁免 +35 ✓ |
| `docs/admin-guide/system-settings.md` | +22 | — | — |

（`startup.py`(+15)/`init_db.py`(+6)/`recording.py`(+5)/`oss_import*.py` 本轮未再动。）

## 验证证据（实际执行）

环境：Windows 11 + Git Bash；`.venv/Scripts/python.exe`（Python 3.12.8）；`PYTHONUTF8=1 PYTHONIOENCODING=utf-8`；仓库外 shim `<temp>/df_t03_shim.py`（内存注入 `fcntl.flock`/`os.geteuid`/`os.O_NOFOLLOW` 后 `pytest.main`，不落盘仓库、不改 conftest/pytest.ini）。

1. 编译与行数：
```
$ .venv/Scripts/python.exe -m py_compile src/services/auto_speaker_naming.py src/services/speaker_identification.py src/services/job_queue.py src/services/reprocessing.py src/services/scheduled_oss_autosummary.py src/tasks/processing.py && echo COMPILE_OK
COMPILE_OK
$ git diff --numstat -- src/services/job_queue.py src/services/reprocessing.py src/services/speaker_identification.py src/tasks/processing.py
19  7  src/services/job_queue.py
20  0  src/services/reprocessing.py
39  7  src/services/speaker_identification.py
47 17  src/tasks/processing.py
$ wc -l src/services/auto_speaker_naming.py src/services/speaker_identification.py src/services/scheduled_oss_autosummary.py src/services/reprocessing.py
  287 auto_speaker_naming.py
  464 speaker_identification.py
  406 scheduled_oss_autosummary.py
  449 reprocessing.py
```
AST 控制流嵌套（统计 if/for/while/try/with/match）：`auto_speaker_naming.py` 3、`scheduled_oss_autosummary.py` 3、`reprocessing.py` 2、`speaker_identification.py` 2。

2. T02 F1/F2 + T03 主回归：
```
$ <shim> tests/test_catch_up_summary.py -q --tb=short -p no:warnings
9 passed in 7.25s
PYTEST_RC= 0
$ <shim> tests/test_catch_up_summary.py tests/test_scheduled_oss_autosummary.py tests/test_reprocess_owner.py tests/test_reprocess_rule.py tests/test_reprocess_follow_ups.py tests/test_generic_speaker_labels.py tests/test_contextual_speaker_labelling.py tests/test_gap_job_queue.py tests/test_summary_job_after_transcript.py -q --tb=line -p no:warnings
590 passed in 35.01s
PYTEST_RC= 0
$ <shim> tests/test_auto_speaker_labelling_task_paths.py tests/test_speaker_labelling_task_more_paths.py tests/test_cov_processing.py -q --tb=line -p no:warnings
52 passed in 16.59s
PYTEST_RC= 0
```
（F1 对应 `test_catch_up_failure_keeps_completed_and_the_error_skips_finishing_and_retry`、F2 对应 `test_queue_catch_up_summary_refuses_a_recording_still_processing` 均在 9 passed 中，由红转绿。）

3. 其余回归：
```
$ <shim> tests/test_cov_processing.py tests/test_finish_processing.py tests/test_recording_outcome_paths.py tests/test_cov_job_queue.py tests/test_recording_outcome_owner.py -q --tb=line -p no:warnings
180 passed in 19.42s
PYTEST_RC= 0
$ <shim> tests/test_log_content.py tests/test_env_config_contract.py tests/test_llm_messages_unchanged.py -q --tb=line -p no:warnings
29 passed in 8.29s
PYTEST_RC= 0
$ <shim> tests/test_oss_import_ledger.py tests/test_oss_import_service.py tests/test_oss_import_routes.py tests/test_oss_import_dates.py -q --tb=line -p no:warnings
98 passed in 46.53s
PYTEST_RC= 0
$ <shim> tests/test_startup_single_instance.py -q --tb=no -p no:warnings
3 failed, 6 passed in 10.42s
```
`test_startup_single_instance.py` 3 failed 均为 Windows 子进程缺 `fcntl` 的**既有基线**（`test_three_workers_booting_together_start_each_task_exactly_once`、`test_eight_workers_do_not_start_eight_dispatchers`、`test_every_worker_can_still_enqueue_even_though_only_one_owns_the_queue`），与 T01/T02 相同。

4. 既有 Windows 基线失败（非本次引入）：
```
$ <shim> tests/test_cov_processing.py tests/test_access_owner.py tests/test_log_content.py tests/test_env_config_contract.py tests/test_recording_outcome_owner.py tests/test_pipeline_guards.py -q --tb=line -p no:warnings
3 failed, 78 passed in 22.83s
```
- `test_access_owner.py::test_no_other_module_compares_a_recordings_owner_with_a_user`：仅报 `src\services\oss_import_ledger.py:224: recording.user_id != admin.id`（HEAD 既有行 + 测试 `os.path.relpath` 反斜杠 vs 白名单正斜杠；本单未新增）。新增 `auto_speaker_naming.py` **未**产生 owner 比较违规（未出现在报错列表）。
- `test_pipeline_guards.py::test_steps_are_only_called_from_their_shared_home` / `test_naming_templates_are_applied_only_by_the_title_step`：报错指向 `src\services\titling.py`/`src\api\naming_templates.py`/`src\tasks\processing.py` 既有相对路径反斜杠匹配问题（HEAD 既有）。

5. T03 一次性冒烟（仓库外 `<temp>/df_t03_probe*.py`，独立临时 SQLite，不落盘仓库）：
```
switch_off False None 0                  # 开关关：不跑、不调 LLM、不设标记
before_since False                        # 早于基准：不处理
non_admin False                           # 非管理员：不处理
named_ok True ['张三', '李四', '张三'] 张三, 李四 True None   # 真名写回+participants+标记；speaker_label_map 为 None（无 embeddings）
generic_placeholders True True            # 发言人 1 / Speaker 1 是 generic label
once_only False                           # 第二次调用直接跳过（auto_speaker_named_at 已设）
empty_answer False ['SPEAKER_00','SPEAKER_01','SPEAKER_00'] True   # 返回 {} 不改名、写标记
exc False ['SPEAKER_00','SPEAKER_01','SPEAKER_00'] True            # 异常不改名、写标记，日志仅 RuntimeError
mixed ['张三', '发言人 2', '发言人 3', '王五'] participants= 张三, 王五
                                          # 合并覆盖：缺键 SPEAKER_01→保留? 实际 SPEAKER_01='赵六'(不在原文→未识别→占位2)、SPEAKER_02=''→占位3、既有真名 王五不动、非 generic 键 'stranger' 忽略
dup ['发言人 1', '发言人 2'] None         # 同名给两人→都占位，无真名 participants=None
existing_name ['张三', '发言人 1']        # 与已有真名重名→占位，已有真名不动
no_generic False 0 True                   # 无 generic label：不调 LLM，只设标记
not_json False 0 None                     # 非 JSON 分段：不处理、不设标记
speakers_created 0 samples 0              # 全程未建 Speaker/VoiceSample
english ['Speaker 1']                     # en owner 模板
```
边界探测（`_appears_in`）：
```
boundary 'Tom' '大家好，我叫Tom，今天开会' True OK
boundary 'Tom' '请Tom来说一下' True OK
boundary 'Tom' '我是 Tom 你好' True OK
boundary 'Tom' 'tomorrow we go' False OK
boundary 'Renée' 'Renée 到了' True OK
boundary 'Renée' '我们请renée发言' True OK
boundary 'Renée' 'Renees' False OK
boundary '张三' '张三来了' True OK
boundary '张三' '小张三丰' True OK
boundary '张三' '张四' False OK
english_in_cjk True ['Tom', '发言人 2']
```
录音身份保护（patch `_check_recording_before_commit` 抛 `RecordingDeletedDuringJob`）：
```
deleted_mark_only False 2026-12-30 02:33:35.961139
deleted_mark_only_db None                 # 只写标记分支：未提交、DB 仍为 None
deleted_write False 2026-12-30 02:33:35.970896 ['Tom']
deleted_write_db None ['SPEAKER_00']      # 改名分支：已 rollback、DB 原样
```
DEBUG 日志（app.logger DEBUG 级别、真实 `identify_speakers_from_transcript` + mock LLM）：
```
debug_has_transcript False debug_has_name False
  LINE INFO [Auto-Identify] Formatted transcript: 53 characters
  LINE DEBUG [Auto-Identify] Formatted transcript: 53 characters (2 labels)
  LINE INFO [Auto-Identify] Speaker labels: ['SPEAKER_00', 'SPEAKER_01']
  LINE INFO [Auto-Identify] Calling LLM
  LINE INFO [Auto-Identify] LLM Raw Response: 39 characters
  LINE DEBUG [Auto-Identify] LLM Raw Response: 39 characters
  LINE INFO [Auto-Identify] Parsed identified_map: 2 entries
  LINE DEBUG [Auto-Identify] Parsed identified_map: 2 entries
  LINE DEBUG [Auto-Identify] Sanitized identified_map: 2 entries
  LINE INFO [Auto-Identify] Final speaker_map: 1 of 2 speakers named
  LINE DEBUG [Auto-Identify] Final speaker_map: 2 entries
```
（注：探测脚本中 `mixed` 用例的 `SPEAKER_02` 不是实际标签，合并结果以正式行为为准：缺键保留 `SPEAKER_xx`；键存在空串占位；不满足门禁占位；已有真名不动；只有 `participants_from_segments` 排除占位名且全占位时为 None/空串。）

## Open questions

1. **`speaker_identification.py` 也改了（+32 净行）**：为满足 AC-9「自动路径日志不含转写正文/真实姓名」且不影响其它路径/并发请求，在该共享模块加了 `contextvars` 开关 `quiet_speaker_logs()` 与 6 处 DEBUG 文案替换（非 quiet 行为不变、行数 464 ≤500、嵌套 ≤2）。若监工希望把日志抑制完全放 `auto_speaker_naming.py`（例如临时给该 logger 挂 `logging.Filter`），可改为不改共享模块；当前按「最小改动、不动全局级别」实现，请复查确认。
2. **`_placeholder_names` 编号起点**：占位名按 generic label 首次出现顺序取 index+1（如两个标签都未识别 → 发言人 1、发言人 2；只有第二个标签未识别 → 发言人 2）。若产品希望未识别者从 1 连续编号（跳过已有真名不占号），请告知，改一行即可。
3. **无关脏文件**：`docs/devflow/QUEUE.md`、`docs/devflow/delivery-platform-sync/*`、`docs/devflow/summary-prompt-redesign/01-spec.md`、`docs/devflow/scheduled-oss-autosummary/00-requirement.md`、`STATE.md` 的 M 状态为本单前既有/队长写入，本单未触碰。
4. 监工 SPR 三条（catch_up 取消走 finish_processing、LastModified 缺失对象保留、补摘要并发窗口）按队长指示未在本单处理，留待后续单。
