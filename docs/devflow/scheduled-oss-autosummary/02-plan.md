# 02 技术方案（scheduled-oss-autosummary）

> 依据：`01-spec.md`（CP1 已放行 2026-12-29）、`research/similar-projects.md`（275 行，2026-12-29 调研：Meetily 33.8k★、paperless-ngx 50k★、whisperX 27k★、omi 14k★、Scriberr 3.2k★、minutes 1.7k★、OpenTranscribe 124★、transcriptionstream 950★、transcria 51★、recording-transcriber、incremental-file-watcher 等）。
> 档位：standard；module 划分按「职责单一、新文件 ≤500 行、嵌套 ≤3」；超 500 行旧文件仅做极小接入，豁免见下。

## 调研结论摘要（用于设计取舍）

- **轮询导入**：社区一致做法 = `ListObjectsV2` 全量分页 → 稳定窗口（已有 `modified_recently` 30s）→ 持久去重台账（已有 `oss_auto_import_object`）→ 每轮上限串行导入（per-scan cap）→ 成功才记账/失败可重试。**不用 `LastModified` 当游标/水位**（秒级精度、同秒多文件、乱序会漏）；「全量 list + 台账 + 24h 窗口」天然幂等。排序用 **最旧优先** 防老文件被新文件挤出 24h 窗口饿死（paperless/OpenTranscribe/incremental-file-watcher 同向）。
- **补摘要**：复用已有的幂等谓词 `recording_filters.needs_summary_condition()`；入队前查是否已有未完成 summarize job；必须有每录音尝试上限（transcriptionstream 的"缺就生成"无退避是反例）。
- **自动人名**：社区共识「错名字比匿名更糟」（minutes #245、omi #10954、Meetily、recording-transcriber）。模型只产建议 → 代码确定性校验（名字须在转写出处、一词一人、不覆盖已有名字）→ 只改显示；**不要把 LLM 推断写进声纹/已保存说话人**（omi #10954：一次错名进声纹会静默污染后续所有录音）；人工改名才走完整建档路径。
- **调度接入**：沿用 `start_single_instance` 选主 + daemon 线程，不引入新调度器；新锁名必须加进 `SINGLE_INSTANCE_LOCKS`（`tests/test_startup_single_instance.py`）。

## 模块划分

| 模块 | 类型 | 职责 | 预计行数 | 嵌套 |
|---|---|---|---|---|
| `src/services/scheduled_oss_autosummary.py` | 新 | 定时任务配置读取（env）、单轮执行 `run_cycle()`：① OSS 自动导入（全量列举→过滤→最旧优先取前 N→`import_keys`）② 补摘要扫描（候选过滤→每轮上限→入队）③ 基准时间 `scheduled_oss_autosummary_since` 首次写入。日志只记计数/错误码 | ~230 | ≤3 |
| `src/services/auto_speaker_naming.py` | 新 | 新录音自动说话人命名：`auto_name_speakers(recording)`——条件检查（开关/基准/管理员/只一次/分段 JSON）、调 `identify_speakers_from_transcript`（无候选名单）、反瞎猜门禁（名字须在转写原文出现 + 一词一人）、占位名「发言人N」（locale `transcription.speaker` 模板）、只写转写 speaker 字段 + 真名写 `participants`（不建档/不训声纹/不更新 usage/不建 snippet）、失败保留 `SPEAKER_xx`、写 `auto_speaker_named_at` 标记 | ~170 | ≤3 |
| `src/config/startup.py`（567 行，改） | 改 | 新增 `SCHEDULED_OSS_AUTOSUMMARY_LOCK` 加入 `SINGLE_INSTANCE_LOCKS`；`initialize_scheduled_oss_autosummary(app)` daemon 线程（先 sleep 后每轮 `run_cycle`，异常隔离）；`run_startup_tasks` 里 `start_single_instance` 注册 | +~20 行 | ≤2 |
| `src/tasks/processing.py`（3539 行，改） | 改 | 转写完成后、`generate_title_task` 之前插入自动说话人命名一步：满足条件时调 `auto_speaker_naming.auto_name_speakers(recording)`（失败隔离，不影响转写/摘要） | +~10 行 | ≤2 |
| `src/services/oss_import.py`（415 行，改/暴露） | 改 | 新增 `list_importable(now, max_age_hours, max_attempts, config=None)` → `(objects, None)`/`(None, code)` 或直接复用 `_list_objects`/`extension_allowed`；`import_keys(keys, max_attempts=None)` → `import_one(admin, key, config, max_attempts=None)` → `_import_one(admin, key, config, max_attempts=None)` → `ledger.claim_row(..., max_attempts=...)`（手动路径一律不传、行为不变）。暴露调度要用的过滤所需数据（已有 `_list_objects`/`extension_allowed`/`load_config`/`import_keys`/`_s3_backend`/`_admin_user` 可复用）：可能新增 `list_importable(now, max_age_hours, max_attempts)` 返回筛选后待导入对象（或放在新模块里直接调 `_list_objects`，二选一，尽量不改现有函数签名） | +~0–15 行 | ≤3 |
| `src/services/oss_import_ledger.py`（237 行，改） | 改 | `claim_row(..., max_attempts=None)` 可选参数：自动路径传 3 → 若 `row.attempts >= 3` 返回 `(None, 'oss_import_max_attempts')`；手动路径不传（行为不变）；条件 UPDATE 加 `attempts < 3`（避免先筛选后手动把计数推到 3 仍被自动占位） | +~8 行 | ≤2 |
| `src/services/reprocessing.py`（429 行，改） | 改 | 新增 `queue_catch_up_summary(recording, user)`：入队 `summarize` job params `{'after_transcription': True, 'catch_up': True}`；入队前校验（in-progress 拒绝；`test_reprocess_owner.py` 要求 REPROCESS_JOB_TYPES 入队只在此模块，reprocess_summary 类型受此规则约束，summarize 在 ALLOWED 但放这里最稳）；同时递增 `recording.auto_summary_attempts` | +~30 行（459，<500） | ≤2 |
| `src/services/job_queue.py`（2000 行，改） | 改 | 对 `summarize` + `params.catch_up` 的 job：成功时不重抽日程、不重跑自动分享、不重复发完成通知（只重写导出+Inquire 重建）；失败时**完全不跑收尾**（不调 `_finish_auto_summary`、不发通知，只记失败摘要，录音保持 COMPLETED）；且 **catch_up job 不做 job_queue 内部重试**（失败即终态，`retry_count`/重试分支跳过，次数由 `auto_summary_attempts` 掌控）。判定 helper `is_catch_up(params)` | +~15 行 | ≤2 |
| `src/models/recording.py`（831 行，改） | 改 | 新增两列：`auto_summary_attempts INTEGER DEFAULT 0`、`auto_speaker_named_at DATETIME`（自动人名「已尝试」标记） | +~4 行 | — |
| `src/init_db.py`（1816 行，改） | 改 | `add_column_if_not_exists` 两列（旧库升级）；新库由 `create_all` 建列 | +~4 行 | — |
| `config/env.example` | 改 | 7 个新 env 注释块（带 `# Default:`） | +~30 行 | — |
| `docs/admin-guide/*.md`（如 `system-settings`/相关指南） | 改 | 说明定时自动导入/补摘要/自动人名、开关与重试上限（脱敏） | 按需 | — |

新增 env（`scheduled_oss_autosummary.load_config()` 每次调用读，测试可改）：
- `OSS_AUTO_IMPORT_SCHEDULED`（bool，默认 false；总开关：定时导入 + 补摘要 + 自动人名 均受此控制）
- `OSS_AUTO_IMPORT_SCHEDULED_INTERVAL_SECONDS`（默认 600；≤0 不启动线程）
- `OSS_AUTO_IMPORT_SCHEDULED_MAX_AGE_HOURS`（默认 24；仅自动导入窗口，按对象 `LastModified`）
- `OSS_AUTO_IMPORT_SCHEDULED_MAX_PER_RUN`（默认 5；每轮自动导入上限）
- `OSS_AUTO_IMPORT_SCHEDULED_MAX_IMPORT_ATTEMPTS`（默认 3；台账 `attempts` 上限，手动不受限）
- `OSS_AUTO_IMPORT_SCHEDULED_MAX_SUMMARIES_PER_RUN`（默认 5）
- `OSS_AUTO_IMPORT_SCHEDULED_MAX_SUMMARY_ATTEMPTS`（默认 3）

## 关键流程设计

### 1. 定时轮（`run_cycle(app)`，每 `INTERVAL_SECONDS` 秒一轮）

前置：`load_config().enabled` 为真，且 `oss_import.load_config()` enabled、prefix 有效、S3 后端可用、有管理员 `_admin_user()`；否则本轮跳过（启动时日志记一次配置状态，不刷屏）。
- 基准：`SystemSetting` 键 `scheduled_oss_autosummary_since`；**总开关开启时于调度线程启动处（sleep 之前）写入**当前 UTC ISO 时间（`iso_z(datetime.utcnow())`）并 commit，已存在则不覆盖（只写一次）；`run_cycle` 里若仍缺失也补写一次。
- **a) 自动导入**：
  1. `_list_objects(client, bucket, prefix)` 全量列举（已有，自动分页）。
  2. 过滤（对每个对象）：
     - `key` 以 `/` 结尾、扩展名不在 `AUDIO_VIDEO_EXTENSIONS` → 跳过；
     - 台账行 `(bucket,key,etag=obj ETag)`：`imported` → 跳过；`importing` 且 `status_of_row(...) == 'importing'` → 跳过；`importing` 过期 → 视为 failed 可重试；`failed` 且 `attempts >= max_attempts` → 跳过；
     - `modified_recently`（`now - LastModified < stability_seconds`）→ 跳过；
     - `LastModified` 早于 `now - MAX_AGE_HOURS`（且 MAX_AGE_HOURS > 0）→ 跳过。
  3. 过滤后的对象按 `LastModified` **升序**（最旧优先），取前 `MAX_PER_RUN` 个，调用 `oss_import.import_keys(keys)`（内部逐个 `import_one`，异常隔离；`claim_row` 传 `max_attempts=MAX_IMPORT_ATTEMPTS`，返回 `oss_import_max_attempts` 当作跳过，不记失败）。
  4. 日志：`Scheduled OSS import: candidates=N imported=M failed=K skipped=S`（不含 key）。
- **b) 补摘要**（同一轮、导入之后）：
  1. 候选查询：`Recording` 满足 `recording_filters.needs_summary_condition()`（idle、转写有效、摘要空或失败/占位前缀） **且** `Recording.created_at >= since` **且** owner `is_admin=True` **且** `User.auto_summarization` 不为 False **且** `Recording.auto_summary_attempts < MAX_SUMMARY_ATTEMPTS` **且** 无 active `ProcessingJob`（job_type in `summarize`/`reprocess_summary` 且 status in queued/processing）；按 `auto_summary_attempts` 升序、`created_at` 升序取前 `MAX_SUMMARIES_PER_RUN` 个。
  2. 管理员设置 `disable_auto_summarization` 关闭时跳过整段；`llm_config.is_configured('text')` 未配置时跳过整段。
  3. 对每个候选调 `reprocessing.queue_catch_up_summary(recording, owner)`（入队 `summarize` job `{'after_transcription': True, 'catch_up': True}` 并 `auto_summary_attempts += 1`）；单条失败（如已处理中）跳过不影响其他。
  4. 日志计数。
- 整轮异常捕获（`app.logger.error` 只记 type/计数，不打印对象 key/凭据/转写内容）；线程循环 `time.sleep(interval)` 后执行，异常后继续下一轮。
- `run_cycle` 内部尽量短：每步 commit 后做网络/LLM 之外的工作；不在同一事务里做网络 I/O。

### 2. 自动说话人命名（转写完成后，`processing.py` 钩子）

位置：转写完成 `transcript_stored = True` 之后、`generate_title_task` 之前（与现有 `auto_speaker_labelling` 并列、互不替代）。
条件（全部满足才执行；任一不满足直接返回，记一次 debug/info 日志）：
- `OSS_AUTO_IMPORT_SCHEDULED` 为真；`scheduled_oss_autosummary_since` 存在且 `recording.created_at >= since`；
- `recording.owner.is_admin` 为真；`recording.auto_speaker_named_at is None`；
- `recording.transcription` 是 JSON list（分段转写）；非 incognito（incognito 不进此流程）。

流程：
1. 解析 segments，收集 SPEAKER 标签按首次出现顺序；若所有 speaker 已是真实姓名（无 generic label），只写 `auto_speaker_named_at` 并返回。
2. 调 `identify_speakers_from_transcript(segments, owner.id)`（无候选名单）；捕获 **一切异常** 与「未配置」→ 不改名，写 `auto_speaker_named_at = now`（只尝试一次，不烧钱重试），日志记 `type(exc).__name__`（不记转写正文/姓名）。**解析失败不抛异常**：`safe_json_loads(response, {})` 失败返回 `{}`、函数返回空字典或缺少键——返回空字典（`{}`）视为失败 → **不改名**（写 `auto_speaker_named_at` 但不改任何 speaker）；返回值**缺某个说话人的键** → 该说话人保留 `SPEAKER_xx`（不使用占位名）；只有「键存在且值为空串」才用占位名。（监工 2026-12-30 核对结论）
3. LLM 正常返回后：**反瞎猜门禁**：
   - 名字在转写原文（拼接所有 `sentence` 文本）中出现（拉丁名按 `\b` 词边界、CJK 名按原样子串匹配，忽略大小写）；不满足 → 该说话人当作未识别；
   - 两个不同说话人被给同一名字（去空白、忽略大小写比较）→ 两者都当作未识别（一词一人）；**且 LLM 给的名字不得与转写中已经存在的真实姓名（如声纹匹配已起的「张三」）相同**（去空白、忽略大小写）——相同则该说话人当作未识别、用占位名，已有真名不动（参照 apply_contextual_auto_labels 排除已用名的做法）；
   - 名字为空串/`is_generic_speaker_label(name)` 真（如 LLM 返回 "Speaker 1"）→ 未识别。
4. 对每个 generic label 的说话人：通过门禁 → 用该真名；未识别 → 占位名。占位名 = locale `transcription.speaker` 模板（取 owner `output_language` 或 `ui_language` 对应 locale；无则中文/英文按界面语言 fallback；模板默认 `发言人 {{number}}` / `Speaker {{number}}`），`{{number}}` 从 1 起按首次出现顺序。
5. 写回（**只写转写 segments 的 `speaker` 字段** + 真名更新 participants）：
   - 逐条 segment 替换 `speaker` 值（generic label → 真名或占位名）；已有真实姓名的说话人不动；
   - `recording.transcription = json.dumps(segments, ensure_ascii=False)`；
   - 若至少有一个真名：`recording.participants = participants_from_segments(segments)`（自动排除占位名等 generic label）；
   - **同步 `recording.speaker_label_map`**：调 `voice_profiles.record_label_names(recording, {原标签: 新名})`（只更新映射、不建档/不训声纹/不提交；让人工之后把「发言人N」改成真名时仍能把声纹追溯回 SPEAKER_xx；监工 2026-12-30 核对）；
   - **不调用** `apply_speaker_names`/`apply_speaker_map`/`update_speaker_usage`/`update_voice_profiles`/`create_speaker_snippets`（避免 worker 无请求上下文报错，也避免错名进档案/声纹）；
   - `recording.auto_speaker_named_at = now`；`db.session.commit()`（失败 rollback 并记日志，不影响转写/摘要后续）。
6. 后续 API 行为不变：用户仍可在说话人弹窗改名（`update_speakers` → `apply_speaker_names` 完整路径，此时占位名/真名都按人工操作处理）。
7. **已知影响（告知用户，不改本轮）**：列表「需要标注说话人」筛选（`recording_filters.needs_speakers_condition`）按转写中是否含 `SPEAKER_` 判断；改成「发言人N」占位名后这些录音不再出现在该筛选结果里（管理文档说明，监工 2026-12-30 核对）。

### 3. 数据库变更（init_db 迁移）

- `add_column_if_not_exists(engine, 'recording', 'auto_summary_attempts', 'INTEGER DEFAULT 0', ...)`
- `add_column_if_not_exists(engine, 'recording', 'auto_speaker_named_at', 'DATETIME', ...)`
- 新 `SystemSetting` 键 `scheduled_oss_autosummary_since` 由调度线程首次运行写入（不预置）。
- 无新表。

### 4. 并发与安全

- 调度线程唯一：`start_single_instance` + 新锁名进 `SINGLE_INSTANCE_LOCKS`（测试会校验未知/未用锁名）。
- 与手动导入并发：沿用台账 `claim_row` 唯一约束 + 条件更新；自动传 `max_attempts` 防止超 3 次占位。
- 与正在运行的 summarize job 并发：入队前查 active job，且 `job_queue.enqueue` 自身对同 recording 同 job_type 的 active job 去重。
- 与手动改名/编辑并发：自动人名在转写完成钩子里执行（此时 recording 刚转写完成、不可能同时被人工编辑，`_check_recording_before_commit`/`loaded_created_at` 沿用现有保护：写入前校验 id 未被复用/录音未被删）。
- 日志脱敏：不记 key、桶名、地址、凭据、转写正文、真实姓名；只记计数、错误码、异常类名。红线 C1/C2。

### 5. 测试策略

- 新测试文件（预计）：`tests/test_scheduled_oss_autosummary.py`（配置解析、过滤/排序/上限/24h 窗口/重试上限/catch-up 扫描条件/基准写入/无管理员跳过）、`tests/test_auto_speaker_naming.py`（门禁/占位名/只一次/管理员/失败保留/无请求上下文/不建档）、`tests/test_scheduled_processing_startup.py`（启动锁注册、线程循环异常隔离）；必要时扩 `tests/test_env_config_contract.py` 的 env 列表由 env.example 自动覆盖。
- 沿用现有测试工具：`tests/oss_import_support.py` 假 S3、现有 conftest 世界夹具；无真实网络/OSS/LLM。
- 回归：OSS 导入既有测试、processing/auto-summary/说话人相关既有测试、startup 单实例测试、env 契约测试。

## 代码约束豁免申请（需 CP2 用户批准）

全局约束「修改后的代码文件物理行数 ≤500（含注释与空行）、控制流嵌套 ≤3」。本 feature 需在这些**既有超大文件**中做最小接入，申请豁免（仅限本 feature 改动行，不改其它逻辑、不新增禁用结构）：

| 文件 | 现行数 | 预计改动 | 豁免理由 |
|---|---|---|---|
| `src/config/startup.py` | 567 | +~20 行（锁常量、线程初始化函数、注册一行） | 调度线程必须走现有 `start_single_instance` 选主模式，这是唯一注册位置；无法绕过（不能另起第二套调度器——调研共识） |
| `src/tasks/processing.py` | 3539 | +~10 行（转写完成钩子一次调用） | 自动人名只能在转写完成后、`generate_title_task` 之前的管线位置接入（`auto_speaker_labelling` 同位置）；逻辑写在新模块，只加调用 |
| `src/services/job_queue.py` | 2000 | +~15 行（`catch_up` 成功不重跑收尾/失败不跑收尾/不内部重试） | `after_transcription` 完成/失败通知与 `_finish_auto_summary` 在 queue 的收尾分支，需在此小改才能满足 AC-4「不重复触发收尾副作用」 |
| `src/models/recording.py` | 831 | +~4 行（两列声明） | 只加两个字段明细 |
| `src/init_db.py` | 1816 | +~4 行（两行 add_column_if_not_exists） | 旧库升级迁移 helper 唯一位置 |

其余改动文件均 ≤500 行（新模块 ~230/~170；`reprocessing.py` 429→~459；`oss_import.py` 415；`oss_import_ledger.py` 237）。

## 取舍理由

- 不引入调度库（APScheduler 已有但只在巨大旧文件；本地部署单 worker）：沿用现有 daemon 线程 + 单实例锁，零新依赖。
- 不做 `LastModified` 游标：全量列举 + 台账 + 24h 窗口足够且无漏扫；对象数在收件箱前缀量级可控（每轮一次 ListObjectsV2 分页）。
- 自动人名不走 `apply_speaker_names`：1) 调研结论错名不进声纹/档案（用户确认「先按 1，以后可以做 2 记着」——02-plan 记作后续可选增强：自动建档/训声纹）；2) 现有 `update_speaker_usage` 依赖 `current_user.is_authenticated`，worker 无请求上下文会 `AttributeError`（监工实测）；新模块只改记录字段，干净绕开。
- catch-up 摘要复用 `summarize` job + `after_transcription=True` 并以 `catch_up` 标志：失败时完全不跑收尾（不调 `finish_processing`/不发通知，保持 COMPLETED）；成功时只重写导出与 Inquire 重建，不重抽日程、不重跑自动分享、不重复发完成/失败通知；catch_up job 不做 job_queue 内部重试（次数由 `auto_summary_attempts` 掌控）。
- 重试计数：导入用台账已有 `attempts`；补摘要新增 `recording.auto_summary_attempts`（手动重试不计数、不限次，自动最多 3 次）。

## 遗留 / 后续（用户已记）

- 「自动人名也建档/训声纹」（用户说的「2」）：本轮不做，记 `DEFERRED.md` 备查。
- 正式环境开启 `OSS_AUTO_IMPORT_SCHEDULED=true`：属运维动作，实现完并 CP3 后另行征得用户同意再改 env（容器级 env 需重建）。
