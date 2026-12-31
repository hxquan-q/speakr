# 00 原始需求（scheduled-oss-autosummary）

> 来源：用户 2026-12-29 提出（原话见下），按 dev-flow 新建独立 slug（用户：定时任务优先，和 delivery-upload-status 分开）。本 feature 最优先；delivery-upload-status 先停 requirements 等本 feature 之后。

## 原始需求（用户原话，2026-12-29）

> 「还有一个功能就是也是最优先做的就是我要设置一个定时任务，生成了原文和摘要之后就每十分钟一个定时任务自动的生成原文和摘要，并且人物的speaker1，speaker2这种先自动的分配好名字靠llm或者是转录模型一起来识别（如果不对的话到时候我们人工可以在speak修改，这个是speaker本来就有功能） 有什么不明确的实现问我」

## 澄清问答（AskUserQuestion + 文字追问，用户已答，2026-12-29）

| # | 问题 | 用户回答 |
|---|---|---|
| A | 定时任务每 10 分钟做什么 | 「是上传到交付平台那一步先不要自动，但是会自动从oss取录音」+ 确认「两者都要」：每 10 分钟 ① 自动扫描 OSS 收件箱前缀导入新录音文件（**只导 24 小时内新上传/修改的文件**，**每轮最多 5 个**）；② 导入后照常转写/自动摘要（**上传交付平台仍手动，不自动**）；③ 定时扫描已转写完成但尚无有效摘要（摘要为空/失败占位）的录音自动补生成摘要；④ 新录音自动用 LLM 推断说话人姓名，**推断不出就用占位名「发言人1 / 发言人2 …」**写回转写 speaker 字段（2026-12-29 用户确认方案 A：占位名属 generic label，不进 participants、不建档、不进文件名人物段；人工改为真实姓名后才进参会人/文件名），人工可在说话人弹窗改名（现有功能）。 |
| B | 自动分人名谁生效 | 「只用管理员账号」——自动处理只对管理员账号生效（正式环境目前仅有一个管理员账号）。 |
| C | 自动分人名方式 | 「LLM推断+占位名」「现有LLM识别 + 占位兜底（推荐）」：用现有 `identify_speakers_from_transcript` 无候选名单路径 + 兜底占位名「发言人1…」；占位名只改转写 speaker 字段（不进 participants/文件名）；LLM 正常返回且该说话人为空串才用占位名，LLM 失败/未配置/解析失败保留 SPEAKER_xx（用户 2026-12-29 确认）；人工可改。 |
| D | 定时补摘要 & 自动人名对已有录音 | 「只对以后新录音」——不回填已有 7 条。 |
| E | 定时自动导入开关 | 「加开关，默认关」：新增 env 开关（如 `OSS_AUTO_IMPORT_SCHEDULED`，默认 false）；正式环境要开启时再设。 |
| F | 排序 | 「定时任务优先，两个分开」——本 feature 独立新建，排最优先；delivery-upload-status 暂缓。 |

## 现状（队长只读排查）

- **OSS 手动导入**：`src/services/oss_import.py`：`list_pending_files(offset, limit)` 扫收件箱前缀（`OSS_AUTO_IMPORT_PREFIX`，归一化结尾 `/`）返回未导入对象；`import_keys(keys)` 取第一个管理员 (`_admin_user`) 导入；台账 `oss_auto_import_object` 按 `(bucket,key,etag)` 去重（状态 importing/imported/failed）；`_object_summary` 对 `row.status == 'imported'` 返回 None（不列出）；`modified_recently` 标记 30 秒内修改的文件为不可导入；`OSS_AUTO_IMPORT_STABILITY_SECONDS` 默认 30。**当前无自动轮询**（2026-12-25 用户曾改手动导入，作废早期定时方案）。
- **转写后自动处理**：`src/tasks/processing.py`：转写完成后 `generate_title_task` → `will_auto_summarize`（`_auto_summary_decision`：admin `disable_auto_summarization` 未开、用户 `auto_summarization` 不 False、`llm_config.is_configured('text')`）时 `queue_auto_summary(recording_id)`（`summarize` job 走 summary workers）；`auto_speaker_labelling` 用户开关（默认 0）开启时才跑自动说话人标注——声纹匹配 `apply_auto_speaker_labels`；无向量时 `apply_contextual_auto_labels` 需要用户有 saved speaker profiles 候选名单，且只能从档案里选名（不能新造名）。
- **LLM 识别说话人**：`src/services/speaker_identification.py::identify_speakers_from_transcript(transcription_data, user_id, candidate_names=None)`：无候选名单时让 LLM 从对话推断真实姓名（返回 `{SPEAKER_xx: name}`，识别不出为空串；`_sanitize_identified_map` 清理）。web 路由 `auto_identify_speakers` 只返回 map 由前端确认，然后前端调 `update_speakers` 保存。`apply_speaker_names`（`speaker_assignment.py`）是改名/写 `participants`/建 voice profile/重建 chunks 的统一入口（`participants_from_segments` 只收真实人名，排除泛标签）。
- **后台线程模式**：`src/config/startup.py::start_single_instance(app, LOCK, fn, desc)` + 各 `initialize_*_scheduler` daemon 线程（如 `initialize_recording_session_cleanup` 用 `RECORDING_SESSION_CLEANUP_INTERVAL_SECONDS` 默认 3600，先 sleep 后循环）；新增周期任务沿用同模式（单实例锁 + 间隔 env）。APScheduler 用于若干其它定时任务。
- **生产现态（只读）**：7 条录音全 COMPLETED 且全有摘要；正式环境只有一个管理员用户（`auto_summarization=1`、`auto_speaker_labelling=0`、threshold=medium），无 speaker 档案；`OSS_AUTO_IMPORT_ENABLED=true`；`DELIVERY_PLATFORM_ENABLED=true`；`SUMMARY_MAX_TOKENS=32000`；`transcript_length_limit=-1`。

## 待 CP1 前待定（写 01-spec 前需拍板）

- 定时任务周期 env 名/默认（每 10 分钟：`..._INTERVAL_SECONDS=600`）与开关 env 名（建议 `OSS_AUTO_IMPORT_SCHEDULED` 默认 false，正式环境另行设）。
- 「只导 24h 内新文件」的判定字段：对象 `LastModified`（S3 list 结果已有）；`modified_recently`（30s）挡掉的下一轮自然变旧自动重试；每轮上限 5 个（可配置 env `..._MAX_PER_RUN`）。
- 自动补摘要扫描口径：`status=COMPLETED` 且 `summary` 为空/错误占位（`is_transcription_error`/`[Summary generation failed…` 等）且转写非错误占位且非 incognito、`auto_summarization` 开、未在 processing/summarizing/summarize job 中；只处理「新录音」（用户选「只对以后新录音」→ 需要判定基准，如上线时刻或一个「自动处理启用标记」）。
- 自动人名时机与范围（已按用户确认更新，见 01-spec AC-5/6/7）：转写完成后对管理员账号的新录音跑一次 LLM 推断；LLM 正常返回且某说话人为空串时用占位名「发言人N」（N 按 SPEAKER_xx 出现顺序）；占位名只改转写 speaker 字段（不进 participants/文件名）；LLM 失败/未配置保留 SPEAKER_xx；真实姓名走 apply_speaker_names（含 participants）；不覆盖已有真实姓名；只处理一次；受总开关控制；人工仍可改名。
- 过期/重试语义：每轮失败的对象（如下载失败/ingest 失败）是否下轮重试（台账 failed 可重试已有机制）；并发保护（调度线程与手动导入并发时占位冲突已有 claim_row 唯一约束）。
- 手动 OSS 导入弹窗行为不变（仍可用）；`/admin/oss-import/files` 列表是否排除自动导入处理的文件（现有台账 imported 即不列出）。
- 风险标记要写全（数据迁移：可能无新表；共享模块：startup.py/processing.py/oss_import.py/speaker_identification.py；红线 C1/C2；用户可见文案：占位名、可能日志）。
