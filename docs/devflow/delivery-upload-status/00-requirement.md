# 00 原始需求（delivery-upload-status）

> 来源：用户 2026-12-29 在本会话提出两个功能点；按 dev-flow 新建 slug，不归入已 done 的 summary-prompt-redesign。

## 原始需求（用户原话，2026-12-29）

1. 「我发现实际名字就和spark标题上的名字一样，这个名字的规则我是不满意的，要修改成我的那个要求」
2. 「就是上传到oss左边目录没有显示已上传oss，这样很容易让用户产生歧义导致多次上传，要加一个前端的显示。有什么不明确的事先问我」

## 澄清问答（AskUserQuestion，用户已答，2026-12-29）

| # | 问题 | 用户回答 |
|---|---|---|
| 1 | 「我的那个要求」的文件名长什么样 | 「有命名任务就带人物没有就这样命名，然后这个spark的名字和oss那边名字一样不用改，我很满意」——即维持现有规则 `<标题>_<日期>_<人物>_原文/摘要.md`；有人物（Speakers/参会人）时带上人物段，没有就按现状省略；spark 显示名与 OSS 名一致，不改。**结论：文件名规则本身无需改；缺人物段是因为 `recording.participants` 为空**，需要让「有命名人物时」人物段出现。 |
| 2 | 人物从哪来 | 「spark里面不是有一个定义人物名字的，如果没设置就不用改」——指 Speakr 已有的说话人命名功能（`POST /recording/<id>/update_speakers` / 转写里给 SPEAKER_xx 改名）。用户给说话人命名后，`recording.participants` 会由 `participants_from_segments` 自动写入（`src/api/recordings.py:835`、`src/services/speaker_assignment.py:68`），文件名自然带上人物段；没有命名就不带（现状）。**待核实：正式环境录音 2–8 的 transcription 是否分段 JSON、能否通过该功能命名、命名后 participants 是否更新**。 |
| 3 | 「已上传到 OSS」显示挂哪 | 「左侧列表标签」——左侧录音列表每行加一个小标签（如「已上传 OSS」）。 |
| 4 | 已上传怎么判定 | 「已上传+过期提示」——已上传标记 + 内容变化后显示「有更新待上传」。 |
| 5 | 过期判定 | 「内容指纹比对（推荐）」——上传时记录内容指纹（原文+摘要的哈希）；之后标题/参会人/日期变了或摘要重新生成，指纹不同 → 过期。 |
| 6 | 哪些算已上传 | 「两份都成功才算」——原文+摘要两份都成功写入 OSS 才算已上传；只成功一份不标。 |
| 7 | 状态存哪 / 与用户计划的日志功能关系 | 用户：「我还准备做一个日志的功能，到时候能在spark看到上传交付平台包括导入到oss，本地导入这些各种记录，应该不止是1，但是你可以先按照1做，还是说这个平台已经有了日志的功能了」——即用户另有一个更大的「活动日志/操作记录」规划（上传交付平台、OSS 导入、本地导入等记录）；本 feature 先按「1」做（已上传状态 + 过期提示），但要考虑以后复用到日志。**需回答用户：Speakr 已有管理后台「审计日志（audit log）」**（`/admin/audit-log`，`src/services/audit.py` 事件表 + 后台标签页）：已有 `recording.delivery_synced` 事件（每次纸飞机同步，details 只有 `count`/`code`）；OSS 导入/本地上传目前**没有**审计事件；且审计日志是后台管理页、非普通用户在列表能看到的日志。 |

## 现状（队长只读排查，2026-12-29）

- **文件名字段来源**：`src/services/delivery_sync_documents.py` 的 `_document_stem` / `download_filename` / `_document`：`<标题>_<日期>_<人物>_原文/摘要.md`；人物段来自 `recording.participants`（`_participants` / `_people_names`，分隔符归一为「、」，超长截断加「等」，为空则省略该段）。正式环境录音 2–8 的 `participants` 全为 NULL（`select count(*) where participants not null and != ''` = 0），所以两边都是 `<标题>_<日期>_原文/摘要.md`。
- **说话人命名与 participants**：`update_speakers`（`recordings.py:712`）→ `apply_speaker_names`（`speaker_assignment.py`）：分段 JSON 转写时用 `apply_speaker_map` 改名后 `recording.participants = participants_from_segments(transcript_data)`（只收录真实人名，排除 SPEAKER_xx 类标签）；纯文本转写则按 `participants` join。`auto_identify_speakers` 等也可能写 participants。改名后 `recording.participants` 是文件名人物段的唯一来源（文件名还要与下载名一致，都走同一个 `_document_stem`）。
- **已上传状态**：目前无本地台账（设计如此，`delivery_sync_documents.py` 注释：无本地台账）；只有审计事件 `recording.delivery_synced`（`delivery_sync.py:62`，details `{count}` 成功 / `{count, code}` 失败；不记录 key/文件名/正文）。OSS 写入逻辑：`delivery_docs_storage.write_documents` 逐份返回 `saved|unchanged|failed`；两份都成功 / 全 unchanged 时 `ok=true`。
- **列表数据**：左侧列表来自首页接口（`src/api/recordings.py` 列表返回 `recordings` 数组；每行模板按主题 `templates/themes/*/sidebar-row.html`，含徽章模式如 `recording.audio_deleted_at`、`hasSharingBadge` 等）；目前每行无「已上传 OSS」字段。
- **审计日志**：`src/services/audit.py` 事件表含 `recording.delivery_synced` 等；后台 `/admin/audit-log` 可查/导出；`AUDIT_LOG_ENABLED` 默认 on。OSS 导入与本地导入无审计事件。

## 待澄清 / CP1 前待定

- 功能 1：是否需要改代码？如果只是用户给说话人命名后人物段自动出现，代码已支持（`participants` 已随 `update_speakers` 更新，文件名自动带人物段），只需在用户操作后验证；但需确认正式环境录音 2–8 的 transcription 是否为分段 JSON（可改名）；若不能改名或用户想要别的「人物」来源再定。
- 功能 2：状态存储方式（新建本地台账表记录 recording_id/内容指纹/上传时间，还是复用审计事件扩展 details 记指纹）；「已上传」的显示文案/图标/位置（左侧列表每行标签，需多主题 sidebar-row 模板一致）；「过期」显示（标签变体「有更新待上传」）；首页列表接口需新增字段；是否把旧数据（历史已上传的录音 2 等）回填（审计里有 12-26/12-28 的 delivery_synced 成功记录，可回填指纹？还是只对之后生效）。
- 功能 2 与用户计划的「日志功能」：建议本 feature 用本地台账表（为日志留扩展），并回答现有 audit log 的情况（让用户决定是否把 OSS 导入/本地导入也纳入审计事件，作为后续 feature）。

> 注（2026-12-29 07:10）：曾在此追加的「定时任务（OSS 自动导入 + 补摘要 + 自动说话人命名）」需求，用户已确认独立为 `scheduled-oss-autosummary` 且最优先；该需求全文已迁至 `docs/devflow/scheduled-oss-autosummary/00-requirement.md`，本文件不再包含。
