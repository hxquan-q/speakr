# 调研：定时扫描对象存储自动导入 + 自动摘要补全 + LLM 说话人命名（同类开源项目）

调研日期：2026-12-29（用户全局要求「新项目先调研，按 star 排序，至少精读 3 个高 star 同类项目」；只读调研，零代码改动）
配套需求：`docs/devflow/scheduled-oss-autosummary/00-requirement.md`
相关前序调研：`docs/devflow/oss-auto-import/research/similar-projects.md`（手动导入阶段的轮询/去重口径）

> 公开文档纪律：本文件不写服务器地址、端口、bucket 名、真实密钥及本机路径；star / license 均为 2026-12-29 通过 GitHub API 实查。

---

## 结论先行

1. **「S3/对象存储无事件能力时的轮询导入」成熟范式高度一致**：`ListObjectsV2` 分页全量列举前缀 → 稳定窗口（stability）过滤未写完对象 → 持久去重台账（`key + ETag` 唯一）→ 每轮上限（per-scan cap，串行导入）→ 陈旧/跳过失败可重试。S3 事件（SQS/Lambda）是首选，轮询是兜底；本部署无云事件基础设施，继续用轮询是对的。
2. **「只导 24 小时内新文件」对应 OpenTranscribe 的 age-skip 窗口**（配置项「跳过 N 天前修改的文件」），用对象 `LastModified` 判定。**不建议引入 `LastModified` 游标/水位来「推进扫描位置」**：S3 时间只有秒级精度、多文件同秒、乱序到达都会漏扫；本需求每轮全量 list 已导入台账过滤 + 24h 窗口过滤，天然幂等、无游标状态，反而更稳。
3. **「摘要缺失补生成」对应 transcriptionstream 的 `auto-summary.py`**：循环扫描「存在转写文件但不存在 summary」的目录并补生成。教训是：只有「缺摘要就生成」谓词而没有失败标记/退避时，LLM 故障会每轮反复打同一批录音；Speakr 的失败占位摘要会被 `needs_summary_condition()` 命中，必须加尝试上限或退避。
4. **「LLM 推断说话人姓名 + 推断不出填占位名」是社区公认的高风险区**：高频共识是 **「错名字比匿名更糟」（wrong names are worse than anonymous）**。做得好的项目全部采用「先约束、后应用」：只接受有原文引证（verbatim quote）的名字；低置信度/仅被提及的名字只作建议、不写入；一个名字不能给两个 speaker、一个 speaker 不能有两个名字；用户已命名的 speaker 永不被覆盖；失败/解析不了默认放弃，不猜。代表：Meetily PR #833（`naming.rs` 的确定性 grounding gate）、muhlba91/recording-transcriber（`reconcile_speakers.md` + 代码确定性应用）、silverstein/minutes（issue #245 事故复盘）、BasedHardware/omi PR #10954（同一份门禁 + 反证 pass + 可撤销）。
5. **LLM 推断出的名字不能走「训练声纹/保存说话人」路径**：omi PR #10954 的核心教训是「一次错误名字若同时写入声纹，会静默污染之后所有录音」。Speakr 现有 `apply_speaker_names` 会调用 `update_voice_profiles()` 建声纹、`update_speaker_usage()` 建已保存说话人——**自动命名必须走只改显示名的窄路径（或跳过声纹训练），人工改名才走完整 `apply_speaker_names`**。
6. **占位名「发言人1/发言人2」在 Speakr 现有规则里已被判定为 generic label**（`src/utils/speaker_labels.py` 的 `SPEAKER_WORDS` 含「发言人」，`is_generic_speaker_label("发言人1") == True`），因此 `participants_from_segments()` 会自动把它排除在 `participants` 之外。这与需求里「写入转写与 participants」字面有冲突，需在 01-spec 明确：**占位名只进转写文本显示，不进 `participants`、不建 speaker profile**；`participants` 只收 LLM 识别出的真实人名（否则会把「发言人1」当成已保存说话人、污染筛选项/用量）。

---

## 调研范围与方法

搜索与阅读手段（全部为公开渠道；只读）：

- `gh search repos`（按 star 排序）：`meeting transcription`、`speaker diarization`、`speaker identification`、`meeting notes`、`whisperx`、`diarization llm`、`whisper webui`、`transcription tools`、`Scriberr`、`OpenTranscribe`、`speakr`、`airbyte`、`minio`、`nextcloud`、`immich`、`s3 scanner`、`whisper watch folder` 等。
- `gh api` 读 README / 源码 / 文档 / issue / PR：Meetily PR #833、recording-transcriber、silverstein/minutes、Scriberr、OpenTranscribe、transcria、transcriptionstream、whisper-diarization、whisperX、paperless-ngx 配置文档、omi PR #10954、incremental-file-watcher。
- WebSearch：
  - `GitHub open source meeting transcription speaker LLM identify speaker names from transcript prompt`
  - `S3 bucket polling new files ingest deduplication cursor last modified watermark best practice python`
  - `OpenTranscribe watch sources auto import S3 polling interval age skip deduplication`
  - `LLM speaker identification meeting transcript pitfalls ... placeholder "Speaker 1" user rename`
  - `meeting transcription duplicate recordings imported twice polling S3 scheduled cron SQLite gunicorn single worker`
- 对照 Speakr 现状（只读）：`src/config/startup.py`、`src/services/oss_import.py`、`src/services/oss_import_ledger.py`、`src/tasks/processing.py`、`src/services/speaker_identification.py`、`src/services/speaker_assignment.py`、`src/services/recording_filters.py`、`src/utils/speaker_labels.py`、`src/services/job_queue.py`、`src/models/recording_status.py`、`config/env.example`。

---

## 项目清单（名称 / star / license / 链接 / 一句话）

| # | 项目 | star | license | 链接 | 一句话 | 相关性 |
|---|---|---|---|---|---|---|
| 1 | paperless-ngx | 50,046 | GPL-3.0 | [paperless-ngx/paperless-ngx](https://github.com/paperless-ngx/paperless-ngx) | 文档管理，consume 目录轮询 + 稳定延迟 + 去重（前序调研已精读，本次复核配置口径） | 轮询消费 / 稳定窗口 |
| 2 | Meetily | 33,821 | MIT | [Zackriya-Solutions/meetily](https://github.com/Zackriya-Solutions/meetily) | 本地会议转录桌面应用（Tauri + Rust + SQLite）；PR #833 实现「按对话证据 LLM 猜人名 + 校验门禁」 | **精读**：LLM 人名门禁、自动任务调度/去重 |
| 3 | WhisperX | 27,258 | BSD-2 | [m-bain/whisperX](https://github.com/m-bain/whisperX) | 词级时间戳 + pyannote 说话人分离（只给 SPEAKER 标签，不命名） | 说话人标签现状 |
| 4 | omi | 14,285 | MIT | [BasedHardware/omi](https://github.com/BasedHardware/omi) | 可穿戴对话助手；PR #10954（已关闭未合入）系统讨论 LLM 命名 speaker 的落地门禁与反证 | **精读（PR 设计文档）**：误命名风险与可撤销 |
| 5 | whisper-diarization | 5,676 | MIT | [MahmoudAshraf97/whisper-diarization](https://github.com/MahmoudAshraf97/whisper-diarization) | Whisper + NeMo 分离流水线（transcriptionstream 的上游） | 栈参考；长音频内存坑 |
| 6 | Speakr（公开上游参考） | 4,301 | MIT | [murtaza-nasir/speakr](https://github.com/murtaza-nasir/speakr) | 本应用的公开上游；v0.10.6-alpha 修复「多 worker 启动恢复重复转写」改为单进程选主 | 调度选主先例 |
| 7 | Scriberr | 3,188 | MIT | [rishikanthc/Scriberr](https://github.com/rishikanthc/Scriberr) | 自托管音频转录（Go 后端 + React）；CLI 文件夹 watcher、worker 队列；issue #322 文件夹监听重复转写 | **精读**：监听去抖/队列/zombie 恢复 |
| 8 | silverstein/minutes | 1,662 | MIT | [silverstein/minutes](https://github.com/silverstein/minutes) | 本地优先会议纪要（Rust）；SPEAKER_MAPPING_PROMPT、解析防幻觉、文件夹 watch 完整状态机、issue #245 误命名事故 | **精读**：人名映射解析 + watch 流程 |
| 9 | transcriptionstream | 950 | GPL-3.0 | [transcriptionstream/transcriptionstream](https://github.com/transcriptionstream/transcriptionstream) | 自托管分离/转写/摘要服务；`ts-control.sh` 进程守护 + `auto-summary.py` 缺摘要扫描 | **精读**：缺摘要补生成 + LLM 摘要提示词 |
| 10 | OpenTranscribe | 124 | AGPL-3.0 | [attevon-llc/OpenTranscribe](https://github.com/attevon-llc/OpenTranscribe) | 自托管转写平台；**Watch Sources** 支持 S3/SMB/本地轮询、age skip、imohash 三层去重、per-scan 上限、重试 | **精读（设计文档）**：与本报需求最贴近 |
| 11 | TranscrIA | 51 | Apache-2.0 | [Martossien/transcria](https://github.com/Martossien/transcria) | Flask + PostgreSQL 会议转写门户；持久化 GPU 任务队列、调度器唯一咨询锁（SQLite 下 no-op）、阶段断点续跑 | 单调度者锁 / 断点续跑 |
| 12 | recording-transcriber | 0（新项目，低 star 但文档/提示词质量最高） | MIT | [muhlba91/recording-transcriber](https://github.com/muhlba91/recording-transcriber) | 录音 → 带人名转写 + 纪要；`reconcile_speakers.md` 是本次看到的最佳「LLM 说话人命名」提示词与兜底范本 | **精读（提示词/代码/设计文档）**：低置信度不显示、失败回退、schema 重试 |
| 13 | incremental-file-watcher（子项目） | 仓库 57 | MIT | [sophie-nguyenthuthuy/data-engineering · incremental-file-watcher](https://github.com/sophie-nguyenthuthuy/data-engineering/tree/main/incremental-file-watcher) | S3/MinIO 前缀轮询 + JSONL manifest 去重 + 水位/迟到事件标记；S3→SQS 为主、轮询兜底 | **精读（代码）**：去重键 `bucket/key#etag`、成功后才记账 |
| 14 | Airbyte source-s3 | 22,568（主仓） | ELv2 | [airbytehq/airbyte · source-s3](https://github.com/airbytehq/airbyte/tree/master/airbyte-integrations/connectors/source-s3) | 工业级 S3 源连接器（checkpoint 语义、分页） | 仅口径参考（重架，不直接复用） |
| 15 | Nextcloud / Immich | 38k / 125k | AGPL | [nextcloud/server](https://github.com/nextcloud/server) · [immich-app/immich](https://github.com/immich-app/immich) | 外部存储扫描 cron 模式（Immich 外部库扫描间隔可配 cron） | 仅佐证定时扫描范式 |

---

## 精读笔记（高 star 优先，低 star 高相关单列）

### 1. Meetily（33,821★，MIT，Tauri + Rust + SQLite）— LLM 说话人命名门禁 + 自动任务调度

PR #833（2026-10 提交，open，`feat(speakers): identify, name and play back speakers in transcripts`）新增 `frontend/src-tauri/src/diarization/naming.rs`、`jobs.rs` 等。

**说话人命名流程（`naming.rs`）**

- 结构化输入 `NamingInput`：`lines`（`[MM:SS] spk_N: text`）、已有 `summary`（可选）、`speakers`（含 `display_name`、是否有声纹建议 `has_voice_suggestion`）、`known_people`（往期会议里叫过的名字）、`rejected_names`（用户在本会议里否决过的「speaker+name」）。
- 系统提示词要求模型只依据转写里出现过的名字，并给出证据类型 `kind`：
  - `self_intro`（本人自报姓名）、`addressed`（别人叫这个名字且随后该 speaker 回应）、`mentioned`（只是被谈论/不确定归属）。
  - 输出 JSON：`{"speakers":[{"key":"spk_2","name":"Noah","evidence":"Noah, where are you?","kind":"addressed","confidence":"high"}]}`；「Never guess or invent names. Leave out speakers you cannot name.」无则 `{"speakers": []}`。
  - 解析容忍 `<think>` 块/code fence/前后废话，只取第一个完整 JSON；形状不符的条目跳过；单块不可读跳过，全部不可读才报错。
- **确定性门禁 `verify()`（不依赖模型可信度）**：
  1. speaker 必须存在且尚未有 `display_name`（**不覆盖任何已有名字**）；
  2. 名字不超过 40 字符，且必须在转写行或摘要里以词边界出现；
  3. `evidence` 引文必须在本转写中以词边界出现，且引文至少包含名字的一个词；
  4. 该 (speaker, name) 未被用户否决；
  5. kind 规则：`self_intro` 的引用行必须属于该 speaker；`addressed` 的引用行必须属于别的 speaker 且**紧随其后的 2 行内出现该 speaker**；`mentioned` 永远不自动应用；
  6. 只有 `confidence == high` 且 kind 规则成立才 `Apply`，否则只 `Suggest`（UI 显示 `Speaker 2 · Noah?` 等用户确认）。
- **冲突消解 `decide()`**：同一 (speaker, name) 的多个提议合并，排序 `self_intro > addressed > mentioned`，再按已验证引文数量；**一个 speaker 只取一个名字、一个名字只给一个 speaker**（已被占用的 speaker/名字跳过）；已有声纹建议的 speaker 不接受对话猜测。
- **上下文超长**：按模型 `context_tokens - 固定开销(1000) - 摘要/人名列表 token` 切块，最小 500 token，重叠 100 token；每块都带摘要与已知人名列表。
- **自动触发时机（`jobs.rs` / `speakerNaming.ts`）**：录音保存后自动排队 Identify；`decideAutoGuessNames`：存在未命名 speaker 且开启相关功能才猜；**云端模型仅当用户已开启自动摘要（即本来就把转写发给云端）才允许自动猜**，否则只有本地模型才自动猜；自动摘要会等待 Identify 与自动命名完成（有超时上限）。
- **任务去重/互斥（`jobs.rs`）**：`JobQueue.statuses` 以 `meeting_id` 为键，同会议已在排队/运行则拒绝再次入队（`"Speaker identification is already queued or running for this meeting"`）；命名/识别运行期间拒绝用户编辑 speaker（`ensure_idle`）；重转写用 `RetranscribeClaim` RAII 守卫标记 `BUSY_RETRANSCRIBING`，`Drop` 时释放；自动任务失败静默（不弹 toast），手动才提示。
- **确认按钮语义**：用户点 Accept 才以 `user_tagged` 身份写声纹；自动推断不写声纹（仅在 UI 建议）。

**issue 区被吐槽的点**：issue #230（Speaker Diarization/Identification，几十条评论，社区长期诉求）里多位用户明确说「先自动分 speaker 1/2/3，之后再人工命名即可」；维护者多次被问「为什么识别在 Pro 版」；#56 讨论 WhisperX（Python、吃内存）vs Rust/ONNX；#387 自动检测会议、#356 Parakeet 长会议 bug 说明本地模型长音频会掉 chunk、语言误判等（与 Speakr 的 LLM 摘要不直接相关，但提示「长音频分块 + 失败静默」是通病）。

### 2. silverstein/minutes（1,662★，MIT，Rust 本地优先会议纪要）

**人名映射（`crates/core/src/summarize.rs`）**

- `SPEAKER_MAPPING_PROMPT`：给定 `SPEAKER_1…` 标签、**已知参会人列表**、转写前 3000 字符；线索为 direct address / role mentions / self-references / topic ownership；输出 `SPEAKER_1 = Name`，不确定输出 `SPEAKER_X = UNKNOWN`，「Only output the mappings, nothing else.」
- `parse_speaker_mapping()` 防幻觉：只接受 `valid_speakers` 中的标签；`UNKNOWN` 丢弃；**名字必须与已知参会人匹配**（忽略大小写，子串或按词匹配，>2 字符的词）；不匹配的名字丢弃（测试 `parse_speaker_mapping_rejects_hallucinated`）；产出 Medium 置信度。
- **事故复盘（issue #245，已关闭）**：用户 `identity.name` 设置正确，但 LLM 映射把对话里被讨论的名字「Charles」安到了用户自己的 speaker 上，覆盖了配置身份。结论写进 CLAUDE.md：「**wrong names are worse than anonymous, only High-confidence attributions rewrite transcript labels**」；修复原则：配置身份为最高优先级（L0），LLM 建议（L1）不得覆盖。
- 相关设计文档：`docs/plans/every-name-right-2026-06-11.md`、`docs/architecture/diarization.md`、`docs/investigations/diarization-quality-2026-10-18.md`。

**文件夹 watch 状态机（`crates/core/src/watch.rs`）**

- 流程：`detect new file → skip .icloud stubs / processed/ / failed/ → settle check（两次检查 size 稳定；空文件 sleep 后复检）→ acquire lock（watch.lock，带 PID 存活检查，过期锁删除）→ 扩展名过滤 → 探测音频时长分类（短=Memo 跳过分 speaker，长=Meeting）→ 读 sidecar JSON（缺失/损坏照常继续）→ pipeline → 成功 move 到 processed/ 并 emit 事件，失败 move 到 failed/ → 释放锁`。
- 大目录扫描限流：`WATCH_RESCAN_INTERVAL = 30s`，每轮最多 128 个目录项 / 16 条路径，续扫间隔 5s——避免一次性把大收件箱全读进内存。
- 去重本质：靠成功/失败后移动文件到 `processed/`、`failed/`，不是靠台账（失败文件不会自动重试）。

### 3. Scriberr（3,188★，MIT，Go 后端 + React）

- **文件夹 watcher（`internal/cli/watch.go`）**：`fsnotify` 只处理 `Write|Create`；扩展名白名单（mp3/wav/m4a/flac/ogg/aac/wma）；**每文件 2 秒 debounce 定时器**（新事件重置定时器）；到点后上传 API。watcher 进程退出即丢状态，没有持久化已处理记录。
- **issue #322（open）「CLI service potentially repeating transcriptions」**：用户用文件夹监听时同一文件反复转写数小时；维护者同意用文件哈希去重是好方案。教训：**仅靠内存 debounce/timer 不防重启、并发 watcher、重复事件；必须持久化去重（内容 hash 或对象 key+etag）**。
- **任务队列（`internal/queue/queue.go`）**：worker 池（`QUEUE_WORKERS` 固定或按 CPU 自动算 min/max，`QUEUE_AUTO_SCALE`）；启动时先同步重置 zombie 任务（上次进程遗留的 processing 状态），再一次性补入上一轮遗留 pending 任务，然后启动 worker；有界 channel（满则拒绝入队）；`EnqueueJob` 明确返回「队列关闭/已满」。
- 说话人：pyannote 仅给标签；UI 提供 `SpeakerRenameDialog` 改名；无 LLM 推断人名。

### 4. OpenTranscribe（124★，AGPL-3.0，FastAPI + Celery + PostgreSQL + MinIO）— 与本需求最接近的 Watch Sources 设计

文档：`docs-site/docs/developer-guide/watch-sources.md`、`docs-site/docs/user-guide/watch-sources.md`（v0.6.0 重写）。

- **数据模型**：`watch_source`（每源一行：source_type local/s3/smb、轮询间隔、age skip、扩展名、递归、auto-transcribe、min/max speakers、上次扫描状态等；密钥 AES-256-GCM 加密）；**`watch_source_file`（扫描见过的每个文件：指纹 imohash、status、skip_reason、链接到 media_file；`UNIQUE(watch_source_id, remote_path)` = 去重键 + 幂等保证）**。
- **调度**：Celery beat `watch_source.scan_all` 每分钟触发，只派发「到期」的已启用源（`polling_interval_minutes` 默认 15，范围 1–1440）；**Redis 锁**保证 `scan_all` 与每源 `scan_single` 不重入；另有 `stitch_and_import`、`send_notification`、每小时 `cleanup_temp`。
- **过滤**：
  - `Skip files older than (days)`：只导最近 N 天内修改的文件（**对应本需求的 24h 窗口**，按对象修改时间）；「Retry 一个因太旧被跳过的文件仍会再被跳过」。
  - `file_stability_seconds`（默认 30s）：最近 30 秒内修改的文件视为仍在写入，等下一轮。
  - 扩展名列表 + 魔数校验。
- **每轮上限**：`watch.max_imports_per_scan` 是 **per-scan cap，不是并发上限**；导入在 scan 内**串行**执行，调大只会拉长单次扫描时间，不会并行（旧名 `max_concurrent_imports` 已改名，因为代码从未并行）。
- **去重三层（基于 imohash 内容指纹）**：① 同路径 `(source, remote_path)` 唯一约束；② 同内容跨源/同源（记录 `duplicate_same_source` / `duplicate_other_source`）；③ 跨管线：对照 `media_file.imohash`（手动上传、URL 导入、历史 watch 导入）。**v0.6.0 修复的 bug**：第 ② 层误加了 `watch_source_id != source.id`，把正在扫描的源自己排除，导致同一源里同一录音两个文件名被重复导入；回归测试 `tests/unit/test_watch_source_dedup.py`。
- **重试语义**：失败/跳过行只能通过 UI「Retry」重新排队（重置为 Pending 并请求一次 scan），**不会自动重试**；已 imported 的行不提供 Retry（会重复导入）；在途文件/已并入 stitching 的分片不提供 Retry。
- **坑（v0.6.0 修复）**：`retry_count` 一列两用（多片等待的「等待扫描次数」与失败的「失败次数」共用），曾导致一个失败过两次的文件加入多片组后第一次分组就满足 `waited+1 >= wait_scans`，把不完整录音拼成截断录音再转写；修复为进入 `waiting_for_parts` 时清零。教训：**等待计数与失败计数必须分列**。
- **多片拼接**：默认正则 `^(.+?)_P(\d{3})(\.[^.]+)$`，可按时间窗分组、等待有限次 scan。
- **文件系统事件**：`watch.fs_events_*` 只是加速器（debounce = 稳定窗口 + 5s，带 `max_defer` 5 分钟上限与冷却），**每分钟 `scan_all` 轮询作为安全网永不关闭**；自动探测 inotify 是否可信（Docker Desktop/NFS/SMB 不可信时退回 `PollingObserver`）。
- **导入复用主上传管线**：`import_single_file` → `ingest_prepared_file`（魔数校验 → imohash → 三层去重 → MinIO 上传 → 建 MediaFile → 标签/集合 → commit → WS 事件 → 派发与手动上传相同的转写链）——「watch 导入与手动上传共享同一条 ingest 路径」。

### 5. transcriptionstream（950★，GPL-3.0）— 缺摘要补生成的朴素范式与坑

- **`ts-control.sh`**：死循环每 5 秒用 `ps -ef | grep -v grep | grep <script> | wc -l` 数进程数，低于 `MAX_CONCURRENT_TRANSFORMS` / `MAX_CONCURRENT_SUMMARYS` 就后台起新进程，起进程间 sleep 10s。缺点：进程计数竞态、无持久状态、进程崩溃无记录。
- **`auto-summary.py`**：遍历 `transcribed/` 下每个子目录，**若存在 `.txt` 和 `.srt` 且不存在 `summary.txt`** 就调 `ts-summarize.py` 生成摘要——即「**缺摘要就补**」的幂等谓词（靠输出文件存在性），并且是**独立于转写的循环**（`transcribe_example_d.sh` 注释：迁移到 `ts-control.sh` 让下一段转写不必等摘要完成；「Summaries will be automatically created for transcriptions missing them」）。
- **`ts-summarize.py`**：提示词是「总结转写，务必包含说话人姓名等信息」，固定输出 `Speakers/Topics/Ideas/Dates/Locations/Action Items/Summary`；先 GET 探测 Ollama 存活（5s 超时），失败 `sys.exit(1)`；POST `/api/generate` 写 `summary.txt`。无重试/退避/失败标记——LLM 不可用时每 5 秒循环都会重新尝试同一批目录。
- **坑**：README To-do 自述 `ts-web` 在 `summary.txt` 不存在时加载转写会报错（前端未处理「摘要缺失」中间态）；「lots of other annoyances」。教训：**补摘要期间/失败时前端要能处理「有转写、无摘要」的状态**（Speakr 的 `SUMMARIZING` 状态与失败占位文案已覆盖）。

### 6. muhlba91/recording-transcriber（0★，MIT；低 star 但提示词质量最高，单列）

- **`prompts/reconcile_speakers.md`**（全文要点）：
  - 任务：把各分块的 speaker id 按「同一个人」分组（漂移合并），并在录音证据支持时命名；每个 roster id 必须恰好出现在一个组。
  - **命名只来自录音内证据**：自我介绍、被点名后有人应答、主持人移交；保留称呼（Dr./Prof.），用最完整形式；**不确定则 `name` 留空**。
  - `aliases`：录音里叫过的所有形式。
  - **参会人名单只用于校正拼写**，「Never name someone only because the list has a matching role or a similar name.」
  - `confidence`：`high` = 明确介绍或点名+应答；`medium` = 一致的间接证据；`low` = 猜测，**low 置信度的名字不显示在转写里**。
  - `evidence`：一句带时间戳的英文说明。
- **确定性应用（`pipeline/speaker_reconciler.py`）**：模型只返回映射（JSON schema `MAPPING_SCHEMA` 约束字段/枚举），**代码确定性地应用映射**；`complete_with_retry` 指数退避（10/20/40s，MAX_ATTEMPTS）；调用/解析全失败 → 回退到最后一个分块 roster 里已有证据的名字并 `warnings` 标记，不报错中断；`low` 置信度保留编号标签（`transcript.speaker_label` 默认 `Speaker {number}`）。
- **设计文档（`docs/design.md`）**：每条名字必须附 `name_evidence`；「The attendee list may be wrong: it only fixes spellings and links name forms; it never names a voice on its own.」；风险表：speakers drift 或未命名 → speaker pass；若仍不可靠再考虑声纹注册（voice enrollment）。
- **可恢复性**：每块转写、speaker pass、纪要调用结果都缓存在 `work/`，中断重跑从断点继续；输入（音频/模型/提示词等）变化才失效缓存。

### 7. BasedHardware/omi PR #10954（14,285★ 仓库，PR 已关闭未合入）— 误命名风险的系统性设计

PR 正文是本次看到最完整的「为什么不能直接信 LLM 人名」论述：

- 风险模型：「A wrong name shown once is an annoyance. A wrong name that enrols a voiceprint writes the wrong person's voice into that Person's `speaker_embedding` and mislabels them in every later conversation, silently, with no path back.」
- **门禁（grounding only，纯函数无 I/O）**：引文必须在**同一条**转写片段内逐字出现（跨两条拼出来的引文拒绝）；引文包含所声称的名字；speaker 索引存在且未被用户或声纹匹配解析过；名字不是账号本人、不在停用词表；**一个 speaker 两个名字、或一个名字两个 speaker 都丢弃**；置信度过线。门禁只产出建议（`ResolutionPlan` 无 `assignments` 字段）。
- **反证 pass（refutation）**：每条存活建议再发一次独立模型调用，**任务是推翻该识别**，不确定就答 refuted；解析失败/超时/不可达一律视为 refuted。不对称性：误拒只让用户多点一下，误接受不可逆。
- **可撤销**：自动推断的声纹标注 `llm_inferred`，用户接受才算 `user_tagged`；撤销会清掉推断的样本和嵌入；重新指派 speaker 会撤销推断注册。
- **默认关闭**：`SPEAKER_RESOLUTION_ENABLED` 开关；仅在会话后处理中跑一次（不在实时逐段循环里），每会话上限（4 次注册 / 6 次反证），按置信度优先。
- 并发：按规范化名字确定性生成 Person id + 事务创建（两个会话同时结束不会造出两个人）。

### 8. incremental-file-watcher（子项目；MIT）— S3 前缀轮询的最小正确实现

- **`PollingBackend`**：`lister(bucket)` 返回 `(key, size, last_modified_ms, etag)`；对每个对象：`prev == etag` 跳过；首见发 `CREATED`，同 key 新 ETag 发 `MODIFIED`。
- **去重键**：`FileEvent.dedupe_key() = "{bucket}/{key}#{etag}"`（键+内容指纹；复用的 key 新内容算新对象）。
- **`Manifest`**：磁盘 append-only JSONL，每行 `dedupe_key, bucket, key, etag, last_modified_ms, processed_at_ms`；`RLock` 保护追加；**启动时用 manifest 重建去重集合与水位**（重启后与之前状态一致）。
- **`Runner.run_once()`**：对事件依次「已见？（跳过并计 duplicates）→ 是否迟到（仅标记）→ 调 processor → **成功后才** remember + 更新水位 + 写 manifest」；**失败的处理器不记账**，下一轮轮询自然重试；返回 `RunReport(processed, duplicates, late, failures)`。
- **迟到判定**：`event.last_modified_ms + grace_ms < watermark_ms`，其中 `watermark = max(manifest.last_modified_ms)`；迟到事件**仍然处理**，只是计数/可路由到慢管线。
- README 明确：**S3→SQS 事件驱动是首选，轮询是拿不到事件时的兜底**；两个必须回答的问题——「这个文件处理过吗」（客户端清单）、「这是不是老数据现在才看到」（水位 + grace）。

### 9. 其他参照（简）

- **paperless-ngx（50,046★）**：`PAPERLESS_CONSUMER_POLLING_INTERVAL`（0=原生事件；>0 按秒轮询，NFS/SMB 用）；`PAPERLESS_CONSUMER_STABILITY_DELAY` 默认 5.0s（同一 size+mtime 持续不变才消费）；忽略模式；重复文档策略。前序 `oss-auto-import` 调研已精读 `document_consumer.py` 的 `FileStabilityTracker`。
- **TranscrIA（51★，Flask + Postgres）**：`SchedulerLock` 用 `pg_try_advisory_lock` 保证全库唯一调度进程（**SQLite/单进程下明确是 no-op「总是已获取」，因为单进程即唯一**）；每个阶段 checkpoint，重派发从第一个未完成阶段续跑；「summary 在 upload 时自动启动（opt-in）」且支持「按说话人轮次转写摘要描述」。
- **whisper-diarization（5,676★）**：issue #301「Long audio (4 hrs) devours RAM leading to crash」提醒长音频分块/内存；README 自述重叠说话人暂未处理。
- **WhisperX（27,258★）**：只用 pyannote 给 `SPEAKER_xx`，README 自述「Diarization is far from perfect」；VAD 预处理降低幻觉。
- **Speakr 公开上游**：v0.10.6-alpha 修复「启动恢复在 3 个默认 gunicorn worker 里各跑一遍，把进行中作业重新入队导致同一音频重复转写」→ 每个后台任务只由选主进程负责。佐证「单 worker 是前提但选主仍要保留，且恢复逻辑必须幂等」。

---

## 类似需求的成熟做法与坑（汇总）

### A. 定时扫描对象存储自动入库

| 环节 | 成熟做法 | 出处 |
|---|---|---|
| 触发 | 无常驻事件能力时按固定间隔轮询 `list_objects_v2` 全量分页（`IsTruncated`/`NextContinuationToken`，每页 1000）；有 S3 事件则事件为主 + 定时轮询兜底 | incremental-file-watcher、OpenTranscribe、Filebeat/ClickHouse 文档 |
| 稳定窗口 | 最近 N 秒（常见 30s，paperless 5s）内修改的对象视为未写完，跳过并在下一轮再看；不记为失败 | OpenTranscribe `file_stability_seconds=30`、paperless `STABILITY_DELAY`、Speakr 现状 `modified_recently` |
| 去重身份 | `(bucket, key, etag)` 或 `(source, remote_path)` 唯一约束 + 内容指纹（imohash）跨路径/跨来源兜底 | OpenTranscribe 三层去重、incremental-file-watcher `key#etag`、Speakr `oss_auto_import_object` |
| 游标/水位 | 不要用 `LastModified` 当扫描游标（秒级精度、同秒多文件、乱序）；要么 key 字典序游标，要么「每轮全量 list + 去重台账」无游标。若用水位只用于标记迟到事件，不作为跳过依据 | incremental-file-watcher、S3 文档讨论 |
| 时间窗口 | 按对象 `LastModified` 过滤「最近 N 天」（age skip）；窗口边界结合稳定窗口自然重试 | OpenTranscribe 「Skip files older than (days)」 |
| 每轮上限 | per-scan cap（如 `max_imports_per_scan`），**串行**执行；超出留下一轮；排序确定（防饥饿）；不是并发上限 | OpenTranscribe、paperless、Speakr 需求「每轮≤5」 |
| 记账时机 | **只有成功（或明确终态）才写台账/推进状态**；失败不记或记 failed 可重试；崩溃窗口靠外部引用/哈希兜底收敛 | incremental-file-watcher Runner、Speakr `find_existing_recording` |
| 重试 | 失败行可重试（手动 Retry 或自动有限重试 + 退避）；等待计数与失败计数分开列；失败长期存在不反复刷日志/不让一轮超时 | OpenTranscribe v0.6.0 修复、Speakr `attempts` |
| 并发 | 每源/全局锁（Redis/文件锁/咨询锁）；claim 用条件更新+attempts 令牌；SQLite 单写者下避免长事务 | OpenTranscribe、TranscrIA、Speakr `claim_row` |
| 多 worker 重复 | 选主（文件锁/DB 咨询锁）+ 恢复逻辑幂等；多 worker 各自跑启动恢复曾致重复转写 | Speakr 公开上游 v0.10.6-alpha、jellyfin-auto-groupings #600、Argus #96 |
| 可观测 | 每轮报告 processed/duplicates/skipped/failures；每文件历史（状态/原因/尝试次数） | incremental-file-watcher `RunReport`、OpenTranscribe per-file history |
| UI 中间态 | 「已转写、无摘要」是正常可见状态，前端/列表不能因缺摘要报错 | transcriptionstream To-do、Speakr `SUMMARIZING` |
| 常见坑 | 同源同内容两个文件名被重复导入（去重层级写错排除自己）；`retry_count` 一列两用导致提前拼接；仅内存 debounce 丢了重启状态；`LastModified` 同秒漏扫；多条路径重复入队；gunicorn 多 worker 重复调度 | OpenTranscribe、Scriberr #322、Speakr 上游、社区 issue |

### B. 缺摘要自动补生成

- 幂等谓词 = `idle 且 转写有效 且（summary 为空 或 失败/跳过占位）`，Speakr 已有 `src/services/recording_filters.py::needs_summary_condition()`（含 `SUMMARY_NEEDS_PREFIXES`：`[Summary generation failed:`、`[Summary skipped:`、`[Summary not generated]`），可直接复用口径而不是重写 SQL。
- 独立于转写链的补扫任务（transcriptionstream 把摘要拆成单独循环，让转写不被摘要阻塞；Speakr 内部本来就是独立 `summarize` job 队列）。
- 坑：失败占位会被同一谓词反复命中 → 需要每录音一次/有限尝试或时间退避，且入队前检查是否已有未完成的 summarize job（避免重复排队）；必须在同一把调度锁/唯一队列下执行。

### C. LLM 说话人命名

- 共识：**只依据转写内明确证据（自报姓名 / 被点名且应答）；不确定/只是被提及 → 不应用**；错名字比匿名更糟（minutes #245、omi #10954、recording-transcriber、Meetily 均如此表述）。
- 结构：模型只产出「映射/建议」，**代码确定性校验后再应用**（evidence 逐字来自单行、名字出现在转写中、名字词在引文里、kind 规则、一词一人/一人一词、不覆盖已有名字、用户否决列表）；置信度低只建议不应用。
- 失败兜底：解析失败/调用失败 → 放弃命名、保留编号标签或占位名，**不阻挡转写与摘要**；不因为一次失败循环重试到死。
- 超出上下文：按 token 预算分块（最小块 + 重叠），每块带摘要/已知人名；全失败才报错；Speakr 主路径用 `transcript_length_limit=-1` 但 LLM 模型上下文仍有限，长会议要防「too long」失败（现有 `[Summary generation failed: The transcription is too long…]` 可复用文案）。
- 误命名风险：不要把 LLM 推断写进声纹/已保存说话人；若必须记录来源，标记推断态可撤销；用户手动改名永远优先，且自动任务不得再次改写。
- 占位名：`Speaker N`/「发言人N」属于 generic label，天然不进入 participants/saved speakers；占位名用于「转写可读」而非「身份」。

---

## 对 Speakr 本 feature 的设计建议（要点 5–10 条，附参考链接）

1. **调度接入沿用现有单实例选主 + daemon 线程，不引入第二套调度器**：在 `run_startup_tasks()` 里 `start_single_instance(app, <NEW_LOCK>, initialize_xxx, 'oss scheduled auto')`，新锁名必须加入 `SINGLE_INSTANCE_LOCKS`（`tests/test_startup_single_instance.py` 强制）；线程体内 `while True: sleep(interval)` 先睡后跑、整体 try/except 并失败后短 sleep 防 tight loop（照 `initialize_recording_session_cleanup`）；间隔 env `OSS_AUTO_IMPORT_SCHEDULED_INTERVAL_SECONDS` 默认 600，`<=0` 禁用；开关 env `OSS_AUTO_IMPORT_SCHEDULED` 默认 false（需求 E），且必须 `OSS_AUTO_IMPORT_ENABLED=true` 才生效；开关关时不启动线程。参考：[TranscrIA SchedulerLock](https://github.com/Martossien/transcria/blob/main/transcria/queue/scheduler_lock.py)、[Meetily jobs.rs](https://github.com/Zackriya-Solutions/meetily/pull/833/files)、Speakr 公开上游 v0.10.6-alpha 的多 worker 重复转写修复。
2. **导入扫描不引入游标/水位，用「全量 list + 台账 + 24h 窗口 + 每轮上限」**：复用 `oss_import.list_pending_files` 的 `_list_objects` 分页与台账排除（`imported` 不列出），在自动任务里对 pending 列表再按对象 `LastModified` 过滤 `now - lm <= 24h`（且 `modified_recently` 的仍跳过，下一轮自然重入窗口）；**按 `last_modified` 升序（oldest first）、同时间按 key 排序取前 N=5**（可配 `OSS_AUTO_IMPORT_SCHEDULED_MAX_PER_RUN`，`<=0` 视为不限制或禁用，spec 定），避免连续上传时老文件被新文件挤出 24h 窗口而饿死；不要用 `LastModified` 当游标（秒级精度/乱序会漏）。参考：[incremental-file-watcher](https://github.com/sophie-nguyenthuthuy/data-engineering/tree/main/incremental-file-watcher)、[OpenTranscribe watch-sources](https://docs.opentranscribe.app/docs/developer-guide/watch-sources/)、[AWS ListObjectsV2](https://docs.aws.amazon.com/AmazonS3/latest/API/API_ListObjectsV2.html)。
3. **导入调用复用 `import_keys(keys)`，幂等/并发交给现有台账**：不要另写下载/入库；这些 key 逐个调 `import_one`，单个失败（下载失败、`recently_modified`、`in_progress`、`already_imported`）不影响其它；与手动导入并发时 `claim_row` 的唯一约束 + attempts 令牌已保证只有一个赢家（`oss_import_in_progress` 属正常）。调度线程里**不要持有 SQLite 写事务做网络 I/O**；每轮记录并日志汇总（成功 key 数、各错误码计数、最近修改跳过数、超窗口跳过数），错误码沿用现有 `oss_import_*`，不把 bucket/凭据/对象全路径写日志。对持续 `failed` 的对象加尝试上限或下轮退避（`attempts` 已有），避免故障时每 10 分钟重复下载大文件。参考：[OpenTranscribe](https://github.com/attevon-llc/OpenTranscribe/blob/master/docs-site/docs/developer-guide/watch-sources.md)（per-scan cap / retry 语义 / 失败与等待分列）。
4. **自动补摘要复用 `recording_filters.needs_summary_condition()` + `queue_auto_summary()`，入队前查重**：候选 = `COMPLETED`（idle）且 `needs_summary_condition()` 命中、转写非错误占位、非 incognito、归属管理员；**只处理「以后新录音」**：用首次启用时写入的基准时刻（如 SystemSetting `auto_process_started_at`，或 spec 拍板的冻结常量）过滤 `created_at >= 基准`，不回填旧录音（需求 D）；同时遵守 `_auto_summary_decision`（admin `disable_auto_summarization`、用户 `auto_summarization`、`llm_config.is_configured('text')`）；入队前检查该 recording 是否已有排队/运行中的 `summarize`/`reprocess_summary` job，避免重复排队；每轮也设上限（拟 5，可配）。**失败占位摘要会被同一谓词反复命中**：加「每录音最多自动尝试 K 次」或「只尝试 created 后 N 小时内」，具体值 spec 拍板，防止 LLM 不可用时无限重试（transcriptionstream 的教训）。参考：[transcriptionstream auto-summary.py](https://github.com/transcriptionstream/transcriptionstream/blob/main/ts-gpu/auto-summary.py)、[TranscrIA resume/checkpoint](https://github.com/Martossien/transcria)。
5. **自动人名的时机与「只一次」**：在 `src/tasks/processing.py` 转写完成后、`generate_title_task` 之前（或与现有 `auto_speaker_labelling` 同一位置并行的一步）做，仅当：recording 属于第 1 个 admin（现有 `_admin_user()` 口径）、`created_at >= 新录音基准`、开关开启、该录音从未尝试过自动人名（**显式标记**：新增字段/标记表或记录，不要靠「转写里还有没有 SPEAKER_」推断，否则人工改名后会重复触发；标记在尝试前写入，失败也算已尝试，避免每轮重试收费）；不覆盖已有真实姓名、不改已有人工改动。LLM 未配置/调用失败/输出为空 → 只记录日志，保留/写入占位名，不影响转写与摘要。参考：[Meetily naming.rs](https://github.com/Zackriya-Solutions/meetily/pull/833/files)（拒绝覆盖已有名字、自动任务失败静默）、[omi PR #10954](https://github.com/BasedHardware/omi/pull/10954)（每会话只跑一次、默认关、限次）。
6. **推断结果要过「证据门禁」再落地，而非原样信任**：复用 `identify_speakers_from_transcript(transcription_data, admin.id)` 无候选名单路径（prompt 已要求不确定返回 `""`，`_sanitize_identified_map` 会清理 `unknown/n/a`、label-to-label、括号注释、generic label、截断超长名）；在其之上加低成本确定性校验：**模型给出的每个名字必须出现在转写文本中（忽略大小写/空白归一）**，且一个名字不能分配给两个 speaker（否则都丢弃或仅保留先出现者）；可进一步要求 prompt 返回 evidence/confidence（照 recording-transcriber 的 `reconcile_speakers.md`：只认自我介绍/点名应答，`low` 不显示；或 Meetily 的 `self_intro/addressed/mentioned`）。**校验不过的名字视为「推断不出」，用占位名**。参考：[recording-transcriber reconcile_speakers.md](https://github.com/muhlba91/recording-transcriber/blob/main/recording_transcriber/prompts/reconcile_speakers.md)、[silverstein/minutes issue #245](https://github.com/silverstein/minutes/issues/245)、[minutes summarize.rs](https://github.com/silverstein/minutes/blob/main/crates/core/src/summarize.rs)。
7. **占位名「发言人1 / 发言人2 …」的写入范围与按出现顺序**：顺序 = `SPEAKER_xx` 在转写 segments 中首次出现顺序（1 起）；写进每个 segment 的 `speaker` 字段（替换 `SPEAKER_xx`），**不写 `participants`、不调 `update_voice_profiles`、不写 `update_speaker_usage`、不建 voice profile**——因为 `is_generic_speaker_label("发言人1") == True`，`participants_from_segments()` 会自动排除占位名，与需求「写入转写与 participants」字面不一致，请在 01-spec 明确「participants 只含 LLM 识别出的真实人名；占位名仅显示在转写里」。自动写入真实人名时也建议**只改显示名，跳过声纹训练与已保存说话人建档**（防 LLM 猜错污染声纹，omi 教训）；人工改名仍走现有 `apply_speaker_names`（建声纹/用量/重建 chunks 完整路径）。若 spec 要求自动人名也进 participants，则只把「真实人名」传给重建 participants 的逻辑，绝不传占位名。参考：[omi PR #10954](https://github.com/BasedHardware/omi/pull/10954)（错误名字不要写进声纹）、[Speakr `speaker.py` 规则注释](https://github.com/murtaza-nasir/speakr)。
8. **只管理员 + 现有开关语义叠加**：调度任务固定以第一个 admin 身份运行（`oss_import._admin_user()`）；自动处理整体只对管理员生效（需求 B）；仍要遵守 `_auto_summary_decision`（admin 设置 `disable_auto_summarization`、用户 `auto_summarization` 偏好、`llm_config.is_configured('text')`），用户偏好关闭时不自动补摘要；`auto_speaker_labelling` 是「声纹/候选名单」开关，自动 LLM 人名是独立能力，建议独立 env 开关（默认随总开关或单独开关，spec 定），不要被 `auto_speaker_labelling=0` 意外关掉或意外打开。
9. **失败/重试与不变量清单（供 01-spec 验收）**：① 同一对象同 ETag 永不重复导入（台账 imported）；② 对象被修改（ETag 变）视为新对象；③ `modified_recently` 对象下一轮自动重入（不记 failed）；④ `failed` 对象下轮重试但有尝试上限；⑤ 调度与手动导入并发只有一个成功，另一方得到 `oss_import_in_progress`；⑥ 进程崩溃后重启不重复导入（`find_existing_recording`）；⑦ 自动补摘要不重复排队、不无限重试、不回填旧录音；⑧ 自动人名每录音至多一次、不覆盖人工名字、不写声纹/占位名不进 participants；⑨ LLM 未配置/失败不阻断转写与摘要，日志不含转写正文与真实人名；⑩ 开关默认关，关闭时线程不启动、零额外 list/LLM 调用。参考：[incremental-file-watcher Runner](https://github.com/sophie-nguyenthuthuy/data-engineering/tree/main/incremental-file-watcher)（成功才记账）、[OpenTranscribe](https://docs.opentranscribe.app/docs/developer-guide/watch-sources/)（去重/重试/限流坑）。
10. **（可选）运维可见性**：本轮结果只在日志（人数/条数/错误码计数），不暴露 bucket/对象全路径；若产品后续需要只读状态，沿用前 feature 讨论过的「管理员系统设置只读面板」，但本需求未要求，避免范围蔓延。`config/env.example` 及其契约测试要补新 env 注释。

---

## 参考过的仓库 / 文档清单

**高 star 精读**
- [Zackriya-Solutions/meetily](https://github.com/Zackriya-Solutions/meetily)（33,821★，MIT）及 [PR #833](https://github.com/Zackriya-Solutions/meetily/pull/833/files)、[issue #230](https://github.com/Zackriya-Solutions/meetily/issues/230)、[issue #56](https://github.com/Zackriya-Solutions/meetily/issues/56)
- [silverstein/minutes](https://github.com/silverstein/minutes)（1,662★，MIT）：`crates/core/src/summarize.rs`、`crates/core/src/watch.rs`、[issue #245](https://github.com/silverstein/minutes/issues/245)
- [rishikanthc/Scriberr](https://github.com/rishikanthc/Scriberr)（3,188★，MIT）：`internal/cli/watch.go`、`internal/queue/queue.go`、[issue #322](https://github.com/rishikanthc/Scriberr/issues/322)
- [paperless-ngx/paperless-ngx](https://github.com/paperless-ngx/paperless-ngx)（50,046★，GPL-3.0）：`docs/configuration.md`（`PAPERLESS_CONSUMER_POLLING_INTERVAL` / `STABILITY_DELAY`）、`src/documents/management/commands/document_consumer.py`
- [BasedHardware/omi](https://github.com/BasedHardware/omi)（14,285★，MIT）[PR #10954](https://github.com/BasedHardware/omi/pull/10954)（已关闭未合入，设计参考）
- [m-bain/whisperX](https://github.com/m-bain/whisperX)（27,258★）、[MahmoudAshraf97/whisper-diarization](https://github.com/MahmoudAshraf97/whisper-diarization)（5,676★，MIT）
- [murtaza-nasir/speakr](https://github.com/murtaza-nasir/speakr)（4,301★，MIT）v0.10.6-alpha 发布说明（多 worker 启动恢复去重）

**中等 star / 高相关**
- [attevon-llc/OpenTranscribe](https://github.com/attevon-llc/OpenTranscribe)（124★，AGPL-3.0）：[watch-sources 开发指南](https://docs.opentranscribe.app/docs/developer-guide/watch-sources/)、[用户指南](https://docs.opentranscribe.app/docs/user-guide/watch-sources/)
- [transcriptionstream/transcriptionstream](https://github.com/transcriptionstream/transcriptionstream)（950★，GPL-3.0）：`ts-gpu/ts-control.sh`、`ts-gpu/auto-summary.py`、`ts-gpu/ts-summarize.py`、`ts-gpu/transcribe_example_d.sh`
- [Martossien/transcria](https://github.com/Martossien/transcria)（51★，Apache-2.0）：`transcria/queue/scheduler.py`、`transcria/queue/scheduler_lock.py`、`tests/test_scheduler_lock.py`
- [sophie-nguyenthuthuy/data-engineering · incremental-file-watcher](https://github.com/sophie-nguyenthuthuy/data-engineering/tree/main/incremental-file-watcher)（仓库 57★，MIT）
- [airbytehq/airbyte · source-s3](https://github.com/airbytehq/airbyte/tree/master/airbyte-integrations/connectors/source-s3)（主仓 22,568★，ELv2）
- [muhlba91/recording-transcriber](https://github.com/muhlba91/recording-transcriber)（0★，MIT；新项目，提示词/兜底质量最高）：`prompts/reconcile_speakers.md`、`pipeline/speaker_reconciler.py`、`prompts/transcribe.md`、`docs/design.md`、`utils/retry.py`、`prompts/schemas.py`
- [nextcloud/server](https://github.com/nextcloud/server)（38,104★）、[immich-app/immich](https://github.com/immich-app/immich)（124,691★）：外部存储定时扫描的范式佐证

**公开文档 / 社区讨论**
- [AWS ListObjectsV2 API](https://docs.aws.amazon.com/AmazonS3/latest/API/API_ListObjectsV2.html)
- [Filebeat AWS S3 input](https://github.com/elastic/beats/blob/main/docs/reference/filebeat/filebeat-input-aws-s3.md)（轮询为兜底、事件优先）
- [ClickHouse ClickPipes S3 unordered mode](https://clickhouse.com/blog/clickpipes-s3-unordered-mode)（轮询规模与事件 at-least-once）
- [CoreWeave conditional requests](https://docs.coreweave.com/products/storage/object-storage/buckets/conditional-requests)（IfNoneMatch 避免重复下载）
- Gunicorn 多 worker 重复定时任务类 issue：[jellyfin-auto-groupings #600](https://github.com/EntchenEric/jellyfin-auto-groupings/issues/600)、[Argus #96](https://github.com/Sec-Link/Argus-Agentic-SOC-Platform/issues/96)
- 误命名事故/讨论：[minutes #245](https://github.com/silverstein/minutes/issues/245)、[minutes #169](https://github.com/silverstein/minutes/issues/169)、[omi PR #10954](https://github.com/BasedHardware/omi/pull/10954)

---

## 复用 vs 自研（结论）

**直接复用现成思路/库/现有轮子**
- 复用 Speakr 现有：`start_single_instance` 选主 + daemon 线程模式；`oss_import`（`_list_objects`、`list_pending_files`、`import_keys`、`claim_row` attempts 令牌、`find_existing_recording`）；`job_queue` 的 `summarize` 队列与 `AUTO_SUMMARY_PARAMS`；`recording_filters.needs_summary_condition` / `valid_transcription_condition`；`speaker_identification.identify_speakers_from_transcript` + `_sanitize_identified_map`；`speaker_labels.is_generic_speaker_label` / `participants_from_segments`；`apply_speaker_names`（仅人工路径）。
- 复用社区范式：per-scan cap + 串行导入 + 稳定窗口 + 成功才记账（incremental-file-watcher / OpenTranscribe / paperless）；evidence-gated 命名 + 低置信度不应用 + 失败静默保留占位（recording-transcriber / Meetily / omi / minutes）。

**必须自研（现成项目不直接提供）**
- 「10 分钟调度线程 + 24h 窗口 + 每轮 5 个 + 开关默认关」的具体编排与 env 契约（Speakr 自己的 `start_single_instance`/台账/配置契约测试）；
- 自动补摘要的「只对以后新录音」基准 + 每录音尝试上限 + 与 `job_queue` 未完成作业的去重检查；
- 自动人名的「只处理一次」标记、仅对管理员、真名/占位名分离写入（只改显示名、不碰声纹/用量/已保存说话人）与人工改名优先；
- 把现有无候选名单 LLM prompt 的输出加上「名字须在转写中出现 + 一词一人」的确定性门禁（现有 `identify_speakers_from_transcript` 没有 evidence/confidence 门禁）。

**不采用**
- S3 事件通知 / SQS / Lambda（部署主机无该基础设施，前序调研已排除）；
- 引入 `LastModified` 水位/游标跳过机制（秒级精度 + 乱序漏扫风险，台账已足够）；
- 新引入进度面板、多片拼接（OpenTranscribe 的 multipart stitching）、imohash（Speakr 已有 `file_hash`/ETag 台账）。
