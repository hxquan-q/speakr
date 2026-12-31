# CP3 修复清单（scheduled-oss-autosummary）

review_base: c89d7fc63863ac5cffe988bcb9c5918d773ddd76
review_axis: dual
fix_round: 1
scope_source: git
初审产物: 06-review-logic.json（native 公司GPT gpt-6.2-sol，42 reviewed / 6 skipped，6 high / 23 medium / 4 low，defense_audit 1 条）; 06-review-spec.json（42 reviewed / 7 skipped，3 low，open_questions 6）
呈现与圈定: 用户 2026-12-30 17:45 托管授权「除部署和推远端其他的都自动审核放行」；队长自动审核圈定本清单（gate 已按托管置 released/open，fix_round=1）。critical/high 全部 fix；medium/low 逐条 dispose。未改任何豁免行数上限；若实现超限停下问用户。
排除区（非本 feature、复审 skipped）: docs/devflow/delivery-platform-sync/*（5 个 CRLF 无关脏文件）、docs/devflow/summary-prompt-redesign/01-spec.md（无关脏文件）、.venv/（依赖树）、仓库外 ocr 临时输出文件（如 <temp>/ocr-ssa-logic-native.json）

## 修复行

| # | 来源 | 出自轴 | severity | 涉及文件 | 修复类型 | fix_owner | 豁免/waiver |
|---|---|---|---|---|---|---|---|
| L1 | finding #6, #25（合并） | logic | high | src/services/auto_speaker_naming.py, src/tasks/processing.py, src/services/speaker_identification.py, src/utils/json_parser.py | behavior | implementer | no |
| L2 | finding #1 | logic | high | src/services/reprocessing.py, src/services/summary_job_slot.py, src/services/scheduled_oss_autosummary.py, src/services/recording_filters.py, src/services/job_queue.py | behavior | implementer | no |
| L3 | finding #2 | logic | high | src/tasks/processing.py, src/services/recording_filters.py | behavior | implementer | no |
| L4 | finding #3（改 T04 ④ 裁决：enqueue 抛错撤回本次 +1，前一条成功计数仍不回滚） | logic | high | src/services/reprocessing.py | behavior | implementer | no；测试期望变更登记（fix_owner=tester）：tests/test_catch_up_summary.py::test_enqueue_raises_for_the_first_candidate_and_its_count_is_kept、::test_a_failed_second_enqueue_keeps_the_first_committed_attempt_count、tests/test_t04_fixes.py::test_c7_enqueue_error_keeps_the_count_and_the_earlier_count_is_not_rolled_back（3 条均由 ③ 在 cp3_test_double_fix 段更新，队长裁决 2026-12-30T23:40） |
| L5 | finding #4 | logic | high | src/services/job_actions.py, src/services/summary_job_slot.py | behavior | implementer | no |
| L6 | finding #5 | logic | high | src/services/job_queue.py, src/services/reprocessing.py, src/tasks/processing.py | behavior | implementer | no |
| L7 | finding #22（原 K3 改判：AC-9/C1，监工 SPR-20261230-20） | logic | medium | src/services/scheduled_oss_autosummary.py, src/services/s3_log_quiet.py（新） | behavior | implementer | no |
| M7 | finding #7 | logic | medium | src/utils/json_parser.py | behavior | implementer | no |
| M8 | finding #8 | logic | medium | src/config/startup.py | behavior | implementer | no |
| M9 | finding #9 | logic | medium | src/tasks/processing.py, src/services/reprocessing.py, src/services/recording_outcome.py | behavior | implementer | no |
| M10 | finding #10 | logic | medium | src/services/job_cancel.py | behavior | implementer | no |
| M11 | finding #11 | logic | medium | src/services/reprocessing.py | behavior | implementer | no |
| M12 | finding #12 | logic | medium | src/services/auto_speaker_naming.py | behavior | implementer | no |
| M13 | finding #13 | logic | medium | src/services/speaker_identification.py | behavior | implementer | no |
| M14 | finding #14 | logic | medium | src/services/auto_speaker_naming.py | behavior | implementer | no |
| M15 | finding #15 | logic | medium | src/services/auto_speaker_naming.py | behavior | implementer | no |
| M16 | finding #16 | logic | medium | src/services/oss_import_ledger.py | behavior | implementer | no |
| M17 | finding #17 | logic | medium | src/services/scheduled_oss_autosummary.py | behavior | implementer | no |
| M18 | finding #18 | logic | low | src/services/scheduled_oss_autosummary.py | behavior | implementer | no |
| M19 | finding #21 | logic | medium | src/services/job_queue.py | behavior | implementer | no |
| M20 | finding #24 | logic | medium | src/utils/error_text.py | behavior | implementer | no |
| M21 | finding #27 | logic | medium | src/tasks/processing.py, src/services/job_queue.py | behavior | implementer | no |
| D1 | defense_audit entry 1（summary_log_quiet.job_quiet getattr 回落；监工 SPR-19 指证据不成立） | logic | high | src/services/summary_log_quiet.py | defense | implementer | no |
| T1 | finding #28 | logic | medium | tests/auto_speaker_naming_support.py | test_double | tester | no |
| T2 | finding #29 | logic | medium | tests/auto_speaker_naming_support.py | test_double | tester | no |
| T3 | finding #30 | logic | medium | tests/t04_fixes_support.py | test_double | tester | no |
| T4 | finding #31 | logic | low | tests/auto_speaker_naming_support.py | test_double | tester | no |
| T5 | finding #32 | logic | low | tests/t04_fixes_support.py | test_double | tester | no |
| T6 | finding #33 | logic | low | tests/t04_fixes_support.py | test_double | tester | no |
| T7 | L2 夹具（队长裁决 23:40：改夹具不改实现） | logic | high | tests/test_t04_fixes.py::test_c4_auto_first_refuses_manual_and_clears_nothing | test_double | tester | no |
| T8 | L2 夹具（同上） | logic | high | tests/test_t04_fixes.py::test_c5_auto_committing_between_manual_precheck_and_clearing_refuses_manual_and_keeps_the_summary | test_double | tester | no |
| S1 | spec finding F1（storage.md 无效链接） | spec | low | docs/admin-guide/system-settings.md | user_visible_copy | implementer | no |

## 队裁保留 / 不修（medium/low）

| # | 内容 | 出自轴 | severity | 处置与理由 |
|---|---|---|---|---|
| K1 | #19 LLM 未配置在排队后发生仍写 skipped 文本并重跑 export/Inquire | logic | medium | 队裁保留：T02 已验收契约（catch_up 未配置出口 = skipped 文本 + COMPLETED + 重写导出/Inquire），③ 既有用例 test_catch_up_without_text_model_restores_completed_and_skips_notices 锁定；调度侧已在未配置时整段跳过，此路径仅排队后瞬时关模型；改会破坏已验契约 |
| K2 | #20 短转写（<10 字）被 needs_summary 命中、每轮重试至 3 次上限 | logic | medium | 队裁保留：转写太短出口同 T02 契约，最多 3 次自动尝试后停止，不影响正确性；不扩大修复面 |
| K3 | #22 定时导入 DEBUG 下 botocore/boto3 端点日志含 URL/对象 key/签名头 | logic | medium | **已改判为 fix（见修复行 L7）**：监工 SPR-20261230-20 指出涉及 AC-9/C1，不能仅按 medium 转 DEFERRED；手动导入旧行为不豁免新定时路径 |
| K4 | #23 file_exporter DEBUG 导出路径文件名 | logic | medium | 队裁保留：file_exporter logger 固定 INFO，默认不输出；改它属既有文件，收益低 |
| K5 | #26 catch_up 入队时 status 被置 SUMMARIZING | logic | medium | 队裁保留：T04 已验收契约（③ test_a1 断言入队后 SUMMARIZING，运行结束恢复 COMPLETED），录 ?? 中途瞬态 |
| K6 | spec F2 catch_up 绕过进程内 _enqueue_lock | spec | low | 队裁接受实现：靠 recording 行写锁串行（SQLite 写锁/PG 行锁），③ 同进程并发与跨连接已实证同录音最多 1 活跃摘要 job；由队长在 03-tickets 同步票面文字（不改代码） |
| K7 | spec F3 自动人名 schema 回退日志 | spec | low | 随 L1 一并修复（进入 summary_log_quiet 作用域后 log_failure 静默），不单独列 |

## 修复要点（给 ②）

- **L1 (#6/#25, security/high)**：`auto_speaker_naming.auto_name_speakers` 调用识别时同时进入 `summary_log_quiet.quiet_summary_logs()` 与 `speaker_identification.quiet_speaker_logs()`（两处：识别调用点与 processing 钩子外层即可，钩子在 auto_speaker_naming 内部已包，优先只包在 auto_speaker_naming 内）；使 provider 异常 `log_failure` 全文/traceback、schema 回退 `log_failure`、空回复 refusal/tool_calls 过滤在自动人名路径静默；手动 `identify_speakers` 路径不变。**M7 (#7)**：`json_parser.safe_json_loads` 末尾 ERROR 打 `cleaned_json[:200]` 在 quiet 时改为只记长度（复用 `summary_log_quiet.is_quiet()` 或调用方传 quiet；注意 json_parser 别的新调用方不受影响）。
- **L2 (#1, high)**：`queue_catch_up_summary` 在拿锁/建 job 前（行锁内，可在 `summary_job_slot.summary_write_transaction` 或 `enqueue` 的锁内新校验）重查当前 recording 是否**仍然需要摘要**（Python 等价 `needs_summary_condition`：idle 状态 + 有效转写 + summary 空或带 SUMMARY_NEEDS_PREFIXES）；不再需要 → 不建 job、不加计数（返回 None）；并保证重查与插入在同一数据库写序列化内。可在 `recording_filters` 增加小 helper 或在 `summary_job_slot` 写 Python 判定（注意不超文件行数）。
- **L3 (#2, high)**：`generate_summary_only_task(catch_up=True)` 开头（拿到 recording 后、做任何写入前）重验该录音仍需摘要；不再需要 → 直接返回（不改 summary/error/导出/Inquire）；注意别破坏 T02/T04 既有 catch_up 出口测试。
- **L4 (#3, high)**：推翻 T04 ④ 裁决——`queue_catch_up_summary` 在 `enqueue` 抛异常时**撤回本次 +1**（只撤本次：重新读取 recording 后把 attempts 减 1 并 commit，或与 enqueue 放同一事务；不得影响其它录音/前一条已成功候选的计数；`test_a_failed_second_enqueue_keeps_the_first_committed_attempt_count` 中第一条 attempts 仍应为 1、第二条为 0；`test_enqueue_raises_for_the_first_candidate_and_its_count_is_kept` 失败候选 attempts 应为 0——这两条测试期望由 ③ 在 cp3_verify 更新）。"返回既有 job 不 +1" 语义保持。复现：enqueue 抛错后 attempts 不增。
- **L5 (#4, high)**：`job_actions.retry` 对摘要组 job（`summarize`/`reprocess_summary`）的活跃检查扩大为两种 job_type（复用 `summary_job_slot.SUMMARY_JOB_TYPES`），并在 recording 行写锁内做（`lock_recording` 或等价）避免与 enqueue 竞争；非摘要组保持原逻辑。job_actions.py 现 482/500（余 18 行），放不下把判定 helper 放 `summary_job_slot`。
- **L6 (#5, high) + M21 (#27)**：deferred follow-up 在摘要 job 仍 processing 时被调（`finish_processing` → `run_deferred_follow_up_summary` → `queue_follow_up_summary` → `enqueue summarize` 被共享槽返回当前 job id 丢弃）。改成：摘要 job 终结（completed/failed 提交、槽位释放）之后再执行 deferred follow-up（例如在 `job_queue._run_claimed_job` 终态提交后对摘要 job 调一次 `run_deferred_follow_up_summary(recording_id)`，或 `finish_processing` 捕到共享槽被打回后延后；需保证 `reprocess_summary`/`summarize` 完成后，若 recording.follow_up_summary_user_id 仍存在则派发一次；catch_up 完成后同样派发 deferred）。注意不要重复丢弃或无限循环（新 job 自身也终结后再查一次）。既有 `test_reprocess_follow_ups.py` 必须全过。
- **D1**：`summary_log_quiet.job_quiet` 去掉 `getattr(job, 'job_type', None)` / `getattr(job, 'params', None)` 回落，直接访问 `job.job_type`/`job.params`（job 恒为 ProcessingJob）；`isinstance(params, dict)` 校验保留。
- **M8 (#8)**：`scheduled.start` 里 `ensure_since(app)` 的瞬时 DB 异常捕获记 warning（不抛），让线程照常启动、run_cycle 后续补写；startup.py 净增现 +15，上限约 +20（余 5 行）。
- **M9 (#9)**：`finish_processing(catch_up=True)` 当原 `completed_at is None` 时保留 NULL（不改写成 now）；更优是在 `finish_processing` 或 helper 判断后仅设 status/清 error，不经 `mark_completed` 的 `or utcnow()`。
- **M10 (#10)**：`job_cancel.settle_recording` 把 catch_up 特判移到 `_has_transcript()` 判定之前（在 snapshot 恢复分支之后）：catch_up 取消 → 若 status!=COMPLETED restore_status('COMPLETED')，返回 'kept'，不改转写/时间/不跑 finish_processing；`[]` 转写案例同理。
- **M11 (#11)**：`queue_summary_reprocess` 的 `restore_state = snapshot_for_reprocess(...)` 挪进 `summary_write_transaction` 锁内、清空之前（reread recording）。
- **M12 (#12)**：`auto_speaker_naming._appears_in` 非 CJK 名边界改为 Unicode 字母/数字判断（相邻字符 `.isalpha()/.isalnum()`；保留 "我叫Tom" 可用）。
- **M13 (#13)**：`speaker_identification._sanitize_identified_map` 对非字符串值（None/数字/list）**不置 ""**（改为省略该键或保留原值，使 auto_speaker_naming 视为缺键→保留 SPEAKER_xx）；明确 `""` 才 → 占位名；注意不破坏其它调用方既有测试（上下文标注路径行为需回归）。
- **M14 (#14)**：`auto_speaker_naming._write` 真名进 participants 时与已有 participants 合并（保留上传方自填，去重，受 join/长度限制）。
- **M15 (#15)**：识别 LLM 调用前结束读事务（`db.session.commit()`/`_end_transaction_before_external_call` 等价），调用后再重读 recording 写回。
- **M16 (#16)**：`oss_import_ledger.claim_row` 接管过期 importing 行的条件 UPDATE 加 `updated_at <= now - timeout`（仅当 row.status=='importing'）。
- **M17 (#17)**：`_import_skip` 用 `oss_import._validate_key(key, config)` 拒非法 key（反斜杠/`..`/超长/非白名单），与候选排序/上限一致。
- **M18 (#18)**：`_count_import_results` 把 `status=='imported' and already_imported` 记 skipped，不算 failed。
- **M19 (#21)**：`job_queue` 失败分支对 catch_up 且非 `SummaryStepFailed` 时把失败文本存为 `[Summary generation failed: ...]`（调度可重试的格式）而非 `ERROR_JSON:`。
- **M20 (#24)**：`error_text.log_failure` quiet 时 metadata 行不输出 provider 自由文本 `code`（只 class/provider/status/length）。
- **S1**：`docs/admin-guide/system-settings.md:530` 删除失效链接 `The OSS import part is also described in [File Storage](storage.md).` 或改为有效表述；不改 storage.md 范围。
- **T1-T6 + T7/T8 + L4 三条期望**：由 ③ 在 **cp3_test_double_fix** 修复段（独立派单，在 ② cp3_fix 之后串行）修测试夹具/用例卫生与期望：world fixture 恢复原 SystemSetting 值、先注册 users 再可能失败、t04_fixes_support 只删自己插入的 rows/id、`_answer(None)` 保留 None、删未用 import/`_params`；L4 三条期望（tests/test_catch_up_summary.py 两条 + tests/test_t04_fixes.py::test_c7…）按新契约（抛错撤回本次 +1，前一条成功计数不回滚）更新；T7/T8 把 c4/c5 的录音夹具改为缺失/占位摘要（L2 新语义：仍需摘要才入队），断言「摘要/事件不被清（保留夹具原摘要值）」不变，不放宽 L2 实现语义。
- **L7 (#22, AC-9/C1)**：定时 OSS 导入（`scheduled_oss_autosummary._run_oss_import_cycle` 的 list、`oss_import.import_keys` 的 HEAD/download 及其 transfer 线程）期间，抑制/脱敏 botocore、boto3、s3transfer（及 httpx/urllib3 如出现）在 DEBUG 的 HTTP 请求/头记录（含 URL/对象 key/签名 `Authorization` 头）；用上下文变量 + logging.Filter 按上下文生效（不影响手动导入的既有日志约定，或手动保持不变；不全局降级 logger）；实现放新小模块（如 `src/services/s3_log_quiet.py` ≤500）或 `oss_import.py` 内的上下文管理器；**注意 transfer 回调在线程池线程运行**——s3transfer 的 download_file 在独立线程里调 client，需把 quiet 标志传播到这些线程（例如包装 client 或在 `ObjectStorageSource._download` 期间让 filter 对 botocore/boto3 的日志按线程/上下文判断；最简单的可靠做法：在 `_run_oss_import_cycle` 整个导入阶段用包了同一 client 的 botocore `event` 钩子/自定义 `s3transfer` 线程 wrapper，或临时对 logger 加仅本进程定时线程拥有的 filter + 用 `threading.local`/contextvar；**若难以在不改手动路径的前提下做到，写 notes open questions 交队长，不要静默放弃**）。③ 用合成值（假 S3 + LOG_LEVEL=DEBUG/caplog）验证定时导入全程 DEBUG 不含对象 key/桶名/前缀/`Authorization`/`Signature`/credential，手动路径日志约定保持；并跑 `tests/test_oss_import_*.py` 回归。行数：oss_import.py 419（≤500 余 81）、scheduled_oss_autosummary.py 416（余 84）、新模块 ≤500。
- 行数/约束（必须守）：job_queue 净增 ≤20（现 10）、processing 净增 ≤35（现 33，余 2——新逻辑优先放新 helper 模块/reprocessing/summary_job_slot）、reprocessing ≤500（现 463）、job_actions ≤500（现 482）、startup 净增 ≤20（现 15）、speaker_identification ≤500（现 464）、summary_job_slot ≤500（现 160）、新模块 ≤500；嵌套 ≤3；不改豁免清单、② 不改 tests（tests 侧由 ③ 在 cp3_test_double_fix 段处理）。若任何限制放不下：停下写 notes open questions，由队长问用户，禁超。

## 委派
- ②（cp3_fix）：修 L1–M21、D1、S1 中 fix_owner=implementer 的全部项，先改生产代码，自测受影响用例并在 T04-notes.md 追加「CP3 R1 修复」节（逐项：改动/文件/净增/命令输出）。涉及既有测试期望变化的（L4 三条）与 c4/c5 夹具不要改测试，注明交给 ③。
- ③ 修复段（**cp3_test_double_fix**，独立派单，在 ② cp3_fix 交回之后串行）：改 fix_owner=tester 的 T1–T8（含 c4/c5 夹具）与 L4 指名的三条测试期望，并跑受影响测试确认测试自身修正通过；PASS 只代表替身/测试修完，回队长不进入复审。
- ③ 最终复验（**cp3_verify**，再独立派单）：只做最终复验不改替身——跑 ② 修复后的受影响回归 + 新增复验用例（L1–L7、D1、M7–M21、S1 逐项）+ 红线和行数核对；全部 PASS 才算 cp3_verify PASS。FAIL 按 fix_owner 回派。
- ④ 复审（新上下文，delegate）：候选 = 本 fixes.md 文件 ∪ 04-impl notes 本轮文件 ∪ git diff --name-only --no-renames <review_base> ∪ 未跟踪文件；读当前内容；review_axis=dual；产物 06-review-logic-R1.json / 06-review-spec-R1.json（必带 fix_impact）。

## R1 实改文件登记（② 交回 2026-12-30T23:40，notes 已逐项对应）

- L1–L7、D1、M7–M21、S1 全部由 ② 完成；`recording_filters.py`（L2/L3，+29）、`recording_outcome.py`（M9，+5/−2）、`s3_log_quiet.py`（L7，新 119 行）、`summary_job_slot.py`（L2/L5/L6/M21，205 行）已登记进对应文件列。
- 最终净增（相对 c89d7fc）：job_queue 净 20（顶格）、processing 净 32、reprocessing 486、speaker_identification 469、job_actions 486、job_cancel 407、json_parser 269、error_text 336、oss_import_ledger 264、startup +15、recording +5、init_db +6、新模块 s3_log_quiet 119 / summary_job_slot 205 / auto_speaker_naming 320 / scheduled_oss_autosummary 426 / summary_log_quiet 77 —— 均 ≤500/在限。
- 队长 23:40 裁决：c4/c5 改夹具不改实现；L4 期望含 test_c7 共 3 条；L3 用 summary_missing（不看 status）；L7 顺带 withheld original filename DEBUG 行接受；test_queue_clear 与 cov 顺序干扰为既有隔离问题非本轮。测试侧修订（T1–T8、L4 3 条）交 ③ cp3_test_double_fix。

## R2 修复行（fix_round=2，来源 06-review-logic-R1.json / 06-review-spec-R1.json；由 ② cp3_fix 修，③ cp3_test_double_fix / cp3_verify 验，④ R2 复审）

| # | 来源 | 出自轴 | severity | 涉及文件 | 修复类型 | fix_owner | 豁免/waiver |
|---|---|---|---|---|---|---|---|
| R2-L3 | logic R1 high + spec R1 high #1 | both | high | src/tasks/processing.py, src/services/reprocessing.py / src/services/summary_job_slot.py（helper 若需）、tests/test_cp3_verify_catchup.py（断言） | behavior | implementer（测试断言归 tester） | no；**禁止调用 finish_processing(catch_up=True)（会 _rewrite_summary_exports 触发导出/Inquire）**；用纯状态收尾 mark_completed(keep_completed_at=True, keep_error=True)+commit；断言：status=='COMPLETED'、completed_at 原值（含 NULL）不变、summary/error_message 不变、export/inquire/events/shares/notify 全 0 |
| R2-M9 | logic R1 medium（job_queue.py:993-996） | logic | medium | src/services/job_queue.py, src/services/summary_job_slot.py/recording_outcome.py（helper 控行数） | behavior | implementer | no；catch_up 失败出口 keep_completed_at=True，NULL 保持 NULL、有值保原值 |
| R2-L6 | logic R1 medium（job_queue.py:822-830 / 985-987） | logic | medium | src/services/job_queue.py, src/services/summary_job_slot.py | behavior | implementer | no；摘要 job 失败终态也派发运行期间 defer 的 follow-up（与成功终态一致，一次、不重复）；与既有 test_reprocess_follow_ups 冲突则写 open questions 交队长 |
| R2-M15 | logic R1 low（auto_speaker_naming.py:296-301） | logic | low | src/services/auto_speaker_naming.py | behavior | implementer | no；结束事务前先取 owner_id，identify 入口不再重开读事务 |
| R2-NEST | logic/spec R1 open question 嵌套口径 | logic | low | src/services/s3_log_quiet.py, src/services/job_queue.py | behavior | implementer | no；quiet_s3_logs 控制流嵌套 ≤3（抽 helper）；_run_claimed_job 不因 M19 加深（基线 7） |
| R2-L7b | logic R1 low（ffprobe/ffmpeg staging 绝对路径 DEBUG） | logic | low | src/services/s3_log_quiet.py | behavior | implementer | no；**队长改判 fix**：定时导入 quiet 作用域内 ffprobe/ffmpeg_utils DEBUG 的 staging 绝对路径（No creation date found/Packet scan failed/Running FFmpeg command 等）须 withheld/只记不含路径；手动导入不变；③ 假 S3+DEBUG 验证无绝对路径 |
| R2-SYNC | spec R1 low #3（票面/规格同步） | spec | low | docs/devflow/scheduled-oss-autosummary/03-tickets.md, 01-spec.md | internal_doc | 队长 | 队长收口时回写 K6（catch_up 行写锁串行不取 _enqueue_lock）、L4（enqueue 抛错撤回本次 +1）、AC-4 活跃 job 口径（summarize+reprocess_summary）；不改代码 |
| R2-DOC | spec R1 high #2（本机路径） | spec | high | 06-review-fixes.md（已脱敏）、06-review-spec-R1.json（已脱敏为占位） | internal_doc | 队长 | 已完成（本机绝对路径/用户名换占位，证据保留） |

行数红线（R2 必守）：job_queue 净增 ≤20（现顶格 20，新增须同量削减或移 helper）、processing 净增 ≤35（现 32）、reprocessing ≤500（486）、auto_speaker_naming ≤500（320）、summary_job_slot ≤500（205）、s3_log_quiet ≤500（119）；超限停下问用户。
