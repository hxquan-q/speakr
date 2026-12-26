# 01 规格（delivery-platform-sync）

> 需求来源见 `00-requirement.md`（用户 2026-12-25 提出：把转写原文 + LLM 摘要发到交付平台录音文件；当前录音平台的 recordings 目录主要是日期，日期也要在录音平台里显示出来，方便分类）。
> 本 feature **只改 Speakr 侧**。交付平台侧的接收接口与「录音文件」页日期显示由平台会话/平台侧排期实现，接口需求草案 v1 见 `research/platform-api-draft.md`。

## 用户故事
1. 作为管理员，我在一条录音的详情页点「发送到交付平台」，把这条录音的转写原文（.md）和 LLM 摘要（.md）连同标题、日期、参会人、录音 ID、原 OSS key 推送交付平台新接收接口，供同事在交付平台「录音文件」里查看。
2. 作为管理员，我在录音列表进入多选模式后，可以勾选多条录音一起发送；弹窗逐条显示进度与结果，失败的可单独重试，不影响其他条；重复发送不产生重复文档。
3. 作为管理员，我在「从 OSS 导入」弹窗里能看到每个 OSS 文件所在目录的日期（如 `recordings/<设备ID>/<YYYY-MM-DD>/<文件名>.wav` → `YYYY-MM-DD`），导入前就能按日期分辨要导入哪天的录音。

## 术语与契约
- **交付平台同步接口（假设契约 v1，详见 `research/platform-api-draft.md`）**：`POST {DELIVERY_PLATFORM_BASE_URL}/api/v1/recordings/files/sync`
  - 鉴权：`Authorization: Bearer <DELIVERY_PLATFORM_API_KEY>`；`Content-Type: application/json; charset=utf-8`。
  - 请求体 JSON：
    - `source`：固定 `"speakr"`
    - `recording_id`：Speakr 录音整数 id（信息/展示用；**不可单独作幂等身份**：SQLite 删除后会复用最大 id）
    - `recording_uid`：必有字符串，Speakr 录音的稳定唯一身份：`r<id>-<created_at UTC YYYYMMDDTHHMMSSffffffZ>`（如 `r12-20261224T060222123456Z`；`created_at` 创建后不改，id 被复用后新录音的 `created_at` 不同 → UID 不同）；平台按 `(source, recording_uid, kind)` 幂等覆盖/更新，不因改名产生重复文档
    - `oss_key`：原 OSS 对象 key（仅 OSS 导入来源的录音有；格式 `recordings/<设备ID>/<YYYY-MM-DD>/<文件名>.<扩展>`，同一录音生命周期内不变；否则 `null`）
    - `title`：录音标题（空则 `Recording <id>`）
    - `meeting_date`：ISO 8601 UTC 字符串（如 `2026-12-24T06:02:22Z`；无则 `null`；不是仅日期）
    - `date_dir`：必有 `YYYY-MM-DD`（非 null）；有 `oss_key` 且 key 含合法日期目录时取其日期目录，否则取录音所有者本地日期（`meeting_date`，无则 `created_at`）；供平台归类/存放路径使用（与 AC-7 的提取规则一致）
    - `participants`：参会人文本（单个字符串，如 `张三、李四`；无则 `null`；不是数组）
    - `documents`：1..2 项（最多 1 份原文 + 1 份摘要），每项 `{kind: "transcript"|"summary", filename: "<标题>_<日期>_<人物>_原文.md"|"<标题>_<日期>_<人物>_摘要.md", content_md: "<Markdown 全文>"}`（文件名规则见 AC-3）
  - 成功：HTTP 2xx（JSON 可选含 `documents: [{kind, status, ...}]`）；失败：4xx/5xx JSON。
- **配置（环境变量，每次调用现读，与 oss-import 一致；不新增数据库表/管理员设置页）**：
  - `DELIVERY_PLATFORM_ENABLED` 默认 `false`（开才显示入口并允许发送）
  - `DELIVERY_PLATFORM_BASE_URL` 默认空；合法值为 http/https 绝对 URL（去尾斜杠；平台根地址，不含路径）
  - `DELIVERY_PLATFORM_API_KEY` 默认空；secret，支持 `_FILE` 形式（加入 `SECRET_NAMES`）；绝不进日志/文档/错误/响应。值由部署方按平台侧约定配置（Speakr 不感知平台变量名）。**鉴权 key 范围**：用户 2026-12-26 裁定请平台为 Speakr 单独签发一把机器 key（复用平台 runner 共享密钥会同时覆盖平台内部工具执行接口）；平台侧回复暂仍用现有 runner 共享密钥并已转达该建议，若改判只换配置值、Speakr 代码不变。
  - `DELIVERY_PLATFORM_TIMEOUT_SECONDS` 默认 `30`（限 1..120）
- **文档大小上限**：每个 `content_md` 的 UTF-8 字节数 ≤ 1 MiB（1,048,576）；超限该条失败，不截断、不发送半份。
- **日期目录（`date_dir`）**：OSS key 中文件名之前最后一个合法的 `YYYY-MM-DD` 路径段（必须是真实公历日期）；没有则 `null`。
- **录音可访问**：沿用 `recording_access` 的 VIEW 权限（所有者或被内部分享；站点管理员对他人录音无额外查看权）；不可访问的 id 一律按不存在处理，不泄露存在性。

## 验收标准

- **AC-1 入口与权限（管理员 + 功能开启）**：
  - 仅当当前用户为管理员且 `DELIVERY_PLATFORM_ENABLED=true` 时，首页外壳（`/`、`/recordings/<id>`、`/label/<name>`，由 `index()` 渲染；沿用 oss-import 的 `show_oss_import_button` 模式新增上下文变量，禁止无条件塞进 account/admin/group-admin/inquire 共用模板）在以下两处渲染入口：①录音详情页操作区（`data-delivery-sync-open`）；②列表多选批量工具栏（`data-delivery-sync-bulk`，选中数 ≥1 时可见）。非管理员或功能关闭时不渲染入口。
  - 若 `DELIVERY_PLATFORM_ENABLED=true` 但 base URL / API key 缺失或非法：入口仍显示，点开/发送时显示 `delivery_sync_not_configured` 的本地化错误（同 oss-import 约定）。
  - 后端 `POST /admin/delivery-sync/send`：`login_required`，非管理员 403（`admin_required`），受现有 CSRF 保护（POST 需 `X-CSRFToken`，前端带）；每个 `recording_id` 逐个检查当前用户的 VIEW 权限，不可访问/不存在按单条失败 `delivery_sync_recording_not_found` 返回（不泄露存在性）。
  - 功能关闭时 API 返回明确错误（HTTP 503 或 400，JSON 含稳定码 `delivery_sync_disabled`）；未配置返回 `delivery_sync_not_configured`。两者响应均不含配置值。

- **AC-2 发送 API 与平台调用**：
  - 新增管理员接口 `POST /admin/delivery-sync/send`（新蓝图/模块，不改 `src/api/admin.py`）：请求体 `{"recording_ids": [int, ...]}`，非空、每项正整数、单次最多 50 条；非法/空 400 `delivery_sync_invalid_ids`，超限 400 `delivery_sync_too_many_ids`。
  - 后端按顺序逐个处理，每条独立构建请求并调用交付平台；任一条失败不中断其余；HTTP 200 返回 `{"results": [...]}`，每项含 `recording_id`、`ok`；成功项含平台返回的文档摘要（至少 kind/status，若平台有返回）；失败项含稳定错误码 `code` 与本地化消息 `error`。结果顺序与请求一致。
  - 成功标准（按平台侧 2026-12-25 回稿响应契约）：平台返回 2xx、响应体为合法 JSON 对象、`success === true` 且 `data.documents` 为数组（每项含 `kind`、`status: "saved"|"failed"`，失败可带 `error_code`）。`data.documents` 全部 `status == "saved"` → 该条成功，结果带回各文档的 kind/status；任一文档 `status == "failed"` → 该条失败 `delivery_sync_document_failed`（结果保留 `documents` 逐文档状态，其余文档照常已写入，重试整条重推）。2xx 但不是合法 JSON 对象、`success` 不为 true 或 `data.documents` 缺失/非数组 → `delivery_sync_platform_error`（防 base URL 配错命中代理/登录页或契约漂移；因平台按对象 key 覆盖，重发安全）。响应结构校验须先判字段类型（`kind`/`status` 非字符串、item 非对象等）→ `delivery_sync_platform_error`，不得抛异常变成 `delivery_sync_failed`。
  - 请求按「术语与契约」的字段与头发送；`source` 固定 `speakr`；`title` 空时用 `Recording <id>`；`meeting_date` 为 UTC ISO 8601 带 `Z`（空则 `null`）；`participants` 原样（空则 `null`）；`recording_uid` 按上述规则生成。
  - HTTP 客户端行为：连接/读/写/连接池等待超时均取 `DELIVERY_PLATFORM_TIMEOUT_SECONDS`（`httpx.Timeout(seconds)` 为**分项超时，不是总墙钟上限**；批量逐条串行由前端控制）；**不跟随重定向**（3xx 视为失败，防止 API key 被转发到其他主机）；TLS 校验保持开启；**不自动重试**（失败由管理员手动重试，平台幂等保证安全）；异常文本/平台响应体不得原样进入结果或日志（见 AC-5）。
  - 平台客户端调用收敛在独立模块（服务/客户端），便于平台契约变化时只改映射；测试用本机假 HTTP 服务（127.0.0.1）验证请求方法/路径/头/体、超时、各类错误映射。

- **AC-3 同步内容（原文 + 摘要 Markdown + 元数据）**：
  - `oss_key`：取该录音的 OSS 导入台账行（`oss_auto_import_object` 中 `recording_id=该录音` 的 imported 行）的 `key`；没有台账行（网页上传、未关联等）则为 `null`。不访问 S3/OSS，不新增查询外部存储。
  - `recording_uid`：`r{recording.id}-{created_at UTC YYYYMMDDTHHMMSSffffffZ}`（`created_at` 创建后不改；`created_at` 缺失时用固定值 `19700101T000000000000Z`，**不得用会随编辑变化的 `updated_at`**）；标题/摘要/参会人修改不变；删除后 id 被新录音复用（SQLite 会复用最大 id）时新录音 `created_at` 不同 → UID 不同，平台不会把两场会议当成同一份文档。`recording_id` 仍随请求发送作信息字段，但不作身份。**待平台侧确认本更正后契约定稿。**
  - `date_dir`：必有 `YYYY-MM-DD`：`oss_key` 能提取到合法日期目录（AC-7 规则）时用该日期目录；否则录音所有者本地日期（`meeting_date`，无则 `created_at`，再兜底 UTC 当前日期）。
  - `documents` 内容：
    - **原文文档**（仅当 `recording.transcription` 去空白非空）：`kind="transcript"`，`filename` 按下方文件名规则生成（`..._原文.md`），`content_md` = `# <标题>` + 元数据行 + 转写正文。转写正文与现有 Markdown 下载口径一致：若转写是带说话人的分段 JSON，使用**录音所有者**的默认转写模板渲染（所有者不存在或无默认模板时用内置基础格式）；非分段纯文本原样输出。只发原始转写，不发翻译稿。
    - **摘要文档**（仅当 `recording.summary` 去空白非空）：`kind="summary"`，`filename` 按下方文件名规则生成（`..._摘要.md`），`content_md` = `# <标题>` + 元数据行 + 摘要正文（站内根相对 Markdown 链接按现有 MD 下载规则绝对化：`APP_BASE_URL` 优先，未设时用当前请求根）。
    - **元数据行**（两文档都有，固定中文标签，空字段省略）：录音日期（录音所有者本地日期 `YYYY-MM-DD`，取 `meeting_date`，无则 `created_at`）、参会人、录音 ID（`- 录音 ID: <id>`）。具体 Markdown 排版在设计定稿，但必须包含这三项（有值时）。
    - **无内容/错误文字判定（2026-12-26 监工缺陷补充，含摘要 ERROR_JSON 补充）**：`transcription` 与 `summary` 先 strip；若原文经 `is_transcription_error()`（`TRANSCRIPTION_ERROR_PREFIXES`：`ERROR_JSON:`、`Transcription failed:`、`Processing failed:` 等）判定为错误文字，视为无原文；**摘要同样适用 `is_transcription_error()`**（`job_queue` 失败时会把 `ERROR_JSON:{...}` 写进 `recording.summary`），且另外排除以 `[Summary generation failed`、`[Summary skipped`（含 `[Summary skipped due to short transcription]` 等变体）、`[Summary not generated]` 开头（不要直接用带冒号的 `recording_filters.SUMMARY_NEEDS_PREFIXES` 去匹配 skipped 变体）。错误/占位文字**不得**生成对应文档，绝不作为正文发送。原文正常而摘要失败（`ERROR_JSON:` 或 `[Summary ...`）→ 只发原文；两份都无有效内容（含两份都是错误/占位文字，如两份都是 `ERROR_JSON:`）→ 该条失败 `delivery_sync_no_content`，不调用平台。
  - **文件名规则（2026-12-25 用户补充：文件名要带上会议名、时间、人物）**：`<会议名>_<日期>_<人物>_原文.md` / `<会议名>_<日期>_<人物>_摘要.md`。
    - 会议名：`recording.title`（LLM 自动生成或用户设置的标题；空则 `Recording <id>`）。
    - 日期：录音所有者本地日期 `YYYY-MM-DD`（`meeting_date`，无则 `created_at`）。
    - 人物：`recording.participants`（尽量带上；分隔符清洗为可读形式，如把英文逗号统一为 `、`）；为空则省略该段。
    - 单段安全文件名：先去掉路径分隔符/控制字符/`<>:"\|?*`，合并空白，前后去点与空格；总长度有上限（沿用导出文件名上限口径，含后缀 ≤ 约 180 字符），超长时先压缩人物段（按名单边界截断并加「等」，保留尽量多的人），仍超长再压缩会议名段，日期与 `_原文`/`_摘要` 后缀始终保留；空段不产生多余下划线；相同输入得到相同文件名。会议名段为空或清洗后为空 → 文件名会议名段用 `Recording <id>`（如 `Recording 12`）；payload `title` 与正文标题仍按 AC-2 仅原始为空/空白时回退 `Recording <id>`（非空但全为非法字符的标题保留原值）。
    - *已知现状（F6，CP3 2026-12-26 登记不修）*：标题 ≥161 字符时人物段会被整段丢弃（`_truncate_people` 预算不足）；因标题上限 200 字符、极少触发且正文元数据仍含参会人，按监工授权/用户裁定只登记不修，AC 接受该现状。
  - 任一文档 `content_md` UTF-8 字节数 > 1 MiB → 该条失败 `delivery_sync_document_too_large`，不调用平台、不截断。

- **AC-4 幂等、重复发送与并发**：
  - 同一录音重复发送（内容未变或已变更：摘要重新生成、标题/参会人/日期修改等）每次都是新的平台调用，Speakr 不拦截重发；平台按 `(source, recording_uid, kind)` 覆盖/更新，不产生重复文档；标题/参会人/日期变化时平台按身份更新文件名（不因 filename 变化留旧文档）。Speakr 每次都发送同一 `recording_uid`/`kind` 身份与最新文件名。**删除录音后 id 被复用是新录音 → 新 `recording_uid`，不得覆盖旧会议文档。**
    - *平台侧现状与用户裁定（2026-12-26）*：平台按 `(source, recording_uid, kind)` 幂等、对象 key `recordings-docs/<date_dir>/<recording_uid>/<filename>`（平台已回执采纳 recording_uid）；filename 变化时平台写新对象、**旧文件不自动删除**。经用户确认（2026-12-26 00:03 授权监工裁定 + 本会话直接确认）**暂不要求平台自动清理旧文件，保留旧文件**，作为已接受的现状；Speakr 侧始终发送最新 filename，不依赖旧文件清理。
  - Speakr **不新增本地同步台账表**、不持久化「已同步」状态、不做后台自动重试/定时同步；页面刷新后不显示持久化的已发送标记。
  - 两个管理员并发或同一用户重复点击发送同一录音：Speakr 两侧请求各自独立、无本地写入/锁；平台幂等 upsert 保证最多一份；前端在发送中禁用按钮防重复提交。批量发送逐条串行，不并发打平台。

- **AC-5 错误码、本地化与安全**：
  - 稳定错误码（均进 8 个语言文件 `server.apiError.*`，键集合与 `en.json` 一致）：`delivery_sync_disabled`、`delivery_sync_not_configured`、`delivery_sync_invalid_ids`、`delivery_sync_too_many_ids`、`delivery_sync_recording_not_found`、`delivery_sync_no_content`、`delivery_sync_document_too_large`、`delivery_sync_timeout`、`delivery_sync_connection_failed`、`delivery_sync_auth_failed`（平台 401/403）、`delivery_sync_platform_rejected`（平台其他 4xx）、`delivery_sync_platform_error`（5xx/3xx/非 JSON/`success` 非 true/结构异常）、`delivery_sync_document_failed`（平台 2xx 但某文档 `status="failed"`）、`delivery_sync_failed`（兜底）。非管理员 403 复用 `admin_required`。
  - 平台响应体、异常原文、请求头（含 API key）、base URL 凭据不得出现在 API 响应、日志、错误消息、审计详情中；日志只记录录音 id、HTTP 状态码（如有）、稳定错误码/异常类名与错误引用 id（沿用 oss-import `_logged_failure` 风格）。
  - API key 只放到 `Authorization` 头，不进 URL/query；`DELIVERY_PLATFORM_API_KEY` 加入 `SECRET_NAMES` 并用 `secret_from_env` 读取（支持 `_FILE` 与既有密钥脱敏规则）；`config/env.example` 只写占位/默认值。
  - 每次录音同步尝试（成功/失败）写审计事件 `recording.delivery_synced`（`recording_id`、outcome 成功/失败、details 仅含发送文档数/失败码等非敏感字段；不含标题、正文、参会人、平台地址、密钥）；注册进 `src/services/audit.py` 的 `EVENTS` 并使 `tests/test_audit_log_coverage.py` 通过。

- **AC-6 用户可见 UI（详情页 + 列表批量 + 结果弹窗，真实浏览器核对）**：
  - 新增统一「发送到交付平台」弹窗（独立模板 + 独立 JS 组合式模块，接入 `index.html` 与 `app.modular.js` 的最小改动；具体接入点/豁免在 02-plan 申请）：
    - 详情页入口点击后以当前录音打开弹窗；批量入口点击后以选中的录音列表打开弹窗。
    - 弹窗先展示将发送的录音（标题/数量）与说明（发送转写原文 + LLM 摘要的 Markdown 到交付平台），提供「发送 / 取消」；点发送后逐条串行调用 `POST /admin/delivery-sync/send`（每条一次请求，便于逐条更新进度与超时隔离），每条显示 等待中/发送中/成功/失败（失败显示本地化原因）；发送中按钮禁用、防重复提交。
    - 单条失败不终止后续；全部结束后显示成功/失败数量；有失败项时提供「重试失败项」（只重发失败项）；`delivery_sync_document_failed` 时显示失败的文档类型（原文/摘要，取结果 `documents` 中 status=failed 的 kind）；关闭弹窗时停止尚未发送的条目，已发送的保持已发送（平台幂等）。
    - 空结果/无内容/未配置等错误态有明确提示；网络错误（fetch 异常）不使弹窗崩溃，该条标失败并可重试。
    - 所有新增用户可见文案进 `static/locales/*.json` 全部 8 个语言文件（en/de/es/fr/lv/pt-BR/ru/zh；新 namespace 与 `server.apiError.delivery_sync_*`；`tests/test_localization.py` 通过）。
    - 真实浏览器核对（PC 1280 + 窄宽度 375）：详情页入口、批量入口、确认发送、逐条结果、失败重试、Esc/遮罩/关闭按钮关闭弹窗、键盘可达；弹窗无横向溢出/无双滚动条；控制台与关键网络请求无意外错误。手机详情页不要求新增入口（沿用用户 2026-12-25 对移动端的口径：不在移动端使用），但批量栏/弹窗在 375 宽度不得破版。

- **AC-7 OSS 导入弹窗显示日期目录**：
  - `GET /admin/oss-import/files` 每个文件项新增 `date_dir` 字段：从 key 提取文件名之前最后一个合法 `YYYY-MM-DD` 目录段（如 `recordings/<设备ID>/<YYYY-MM-DD>/<文件>` → `YYYY-MM-DD`；非法日期或不存在 → `null`）。仅增量字段，不额外访问 S3，不改变现有字段、排序（`last_modified` 倒序）、分页、状态与导入行为。
  - 「从 OSS 导入」弹窗每行在 `date_dir` 非空时显示该日期（原样 `YYYY-MM-DD`，不做时区/本地化换算；带本地化可访问标签/`title`，`data-oss-import-date` 便于核对）；为空时不显示日期（不显示占位错误）。选择/全选/导入/重试/loading/error/empty 等既有交互不变。
  - 该字段有后端提取单元测试（覆盖正常两层目录、无日期、非法日期、多段日期取最近一段、根级文件等）与浏览器核对（弹窗行中可见日期）。

- **AC-8 配置与文档**：
  - 上述 4 个新 env 全部写入 `config/env.example`（带 `# Default: ...` 说明，API key 只写占位/默认空），`tests/test_env_config_contract.py` 通过；`DELIVERY_PLATFORM_API_KEY` 加入 `SECRET_NAMES`（`_FILE` 支持与相应测试通过）。
  - 不新增其他环境变量；不修改现有 OSS/ASR/存储/LLM 配置语义。

- **AC-9 既有行为不回归与范围**：
  - 不改变现有转写原文/摘要的下载（md/docx）内容与路由；不改变 oss-auto-import 的导入、日期推导（AC-4）、台账、弹窗既有接口字段（除增量 `date_dir`）；不改 S3 存储后端/FunASR 相关逻辑。
  - 不新增数据库表/列/迁移（全新安装与现有库均可直接运行）；不新起后台线程（不改 `start_single_instance`）；不修改 `src/api/admin.py`、大文件改动在 02-plan 中列出并申请豁免（如需）。
  - 相关既有测试通过（本地已知环境性失败按上一票清单排除：test_localization 需全 locale 键一致、test_startup_single_instance、test_page_assets、test_ui_theme_slots 以本地环境实际结果为准）。
  - 仓库文档/代码/测试/fixture 不含真实平台地址、API key、桶名、内部主机/账号/路径。

## 明确不做（范围边界）
- 不做自动同步/后台轮询/定时任务；不自动重试；不做本地同步台账或「已同步」持久状态。
- 不发送音频、笔记（notes）、聊天记录、附件或翻译稿；只发原文 + 摘要两份 Markdown。
- 不做项目归属自动识别/知识库路由（用户已裁定：项目归属先靠人识别）；不在本仓库改交付平台代码，不改交付平台「录音文件」页（平台侧另一会话/平台侧开发，见 `research/platform-api-draft.md` 需求 2）。
- 不改 OSS 导入后的录音日期推导规则（仍按 oss-auto-import AC-4：文件名 > 文件内 creation_time > OSS LastModified > 当前）；本次只在导入弹窗展示日期目录。
- 不改管理员设置页/新增热设置页；配置只走环境变量。
- 不为手机端详情页新增入口。

## 风险标记
- 权限：**是**（新管理员 API、非管理员 403、CSRF、按录音 VIEW 权限逐条校验、入口仅管理员）
- 数据迁移：无（不新增表/列；仅新增审计事件注册）
- 破坏性删除：无（不删除本地或平台数据；重复发送为外部覆盖更新）
- 并发：**是**（重复点击/并发发送同一录音依赖平台幂等；批量逐条串行；前端 busy 防重复）
- 对外接口：**是**（新增对交付平台的出站 HTTP 调用与契约假设；新增 `POST /admin/delivery-sync/send`；新增 4 个 env；OSS 导入列表响应增量字段 `date_dir`）
- 共享模块：**是**（`src/app.py` 首页上下文与蓝图注册、`src/services/audit.py`、`src/utils/secret_env.py`、`config/env.example`、`static/js/app.modular.js`、`templates/index.html`、`templates/components/sidebar.html`、详情面板模板、`static/locales/*.json`、`src/services/oss_import.py`、OSS 导入弹窗模板/JS）
- 红线：**是**（见 `docs/devflow/CONSTRAINTS.md` C1/C2：凭据/真实平台地址/密钥/服务器标识不得出现在代码、文档、日志、错误消息、响应；公开仓库文档脱敏）
- 用户可见文案：**是**（弹窗/入口/错误/日期标签，8 个语言文件）
- 用户可见 UI：**是**（详情页入口、批量栏入口、发送结果弹窗、OSS 导入弹窗日期显示；真实浏览器核对：PC 1280 + 窄宽度 375）

## 开发基线（CP2 重开：待用户重新选择，见 02-plan §6）
- 上一票 `oss-auto-import` 的代码**不在 `origin/master`**（仅在工作区未提交改动里）；本 feature 依赖其台账/列表/弹窗/测试夹具，必须从包含上一票代码的基线切分支。可选：① 用户同意在 `feat/oss-auto-import` 上本地 commit 上一票，本 feature 从该提交切分支/worktree；② 上一票先 push 并开 PR 合并进 master，本 feature 从新 master 切。**不得从当前 `origin/master`(77a018d) 直接开工**。CP2 放行后曾建的隔离 worktree（分支 `feat/delivery-platform-sync`，基于 77a018d）缺上一票文件，暂不使用；是否在选定基线后复用（rebase）或删除由用户定。

## 参考与取舍
调研全文见 `research/similar-projects.md`（Meetily 33.7k★、Anarlog 14.4k★、Cicada 4.9k★、Outline 41.7k★）；交付平台接口现状与草案见 `research/platform-api-draft.md`（含 2026-12-25 跨会话对齐回答）。
- **复用**：Speakr 现有 `Recording`/`recording_access`、Markdown 下载的格式化与链接绝对化逻辑（`format_transcription_with_template`、`absolutize_markdown_links`、`link_base_url`）、`secret_env` 的 secret/`_FILE` 机制、`audit` 事件框架、oss-import 的 admin 接口/惰性错误码/`index()` 入口开关/弹窗交互模式、i18n 机制；借鉴 Outline 的 `Authorization: Bearer` API Key 鉴权与 401/403 语义、Cicada/Anarlog 的文件名清洗/限长/改名后按身份更新文件名、Anarlog 的逐项状态与仅重试失败项、Meetily #717 的教训（日期/参会人等元数据必须由同步层显式注入，不能指望 LLM 摘要自带）。
- **自研**：交付平台 HTTP 客户端与载荷构造（幂等身份、错误码映射、超时/不跟随重定向/不自动重试）、管理员发送 API、详情/批量入口与结果弹窗（逐条状态、失败重试、取消）、OSS key 日期目录提取与弹窗展示。平台侧（另一会话）自研 sync 接口、唯一约束+事务 upsert、逐文档结果响应。
- **不照搬**：Outline 的富文档编辑器/整包导入流水线（曾出误删/并发丢写 issue）；Anarlog 的第三方 OAuth/桌面目录监听与自动 webhook 固定重试；Cicada 的本地目录监听。调研建议的「超时/5xx/429 服务端自动退避」本轮不做（focused 手动重试 + 平台幂等已满足需求，避免隐藏重试与重复；4xx 同样不自动重试）。
- **平台侧提醒**（写入 `research/platform-api-draft.md`）：接收接口必须鉴权且限制请求体/单文档大小；`content_md` 原样保存、避免 Markdown 往返转换改写；幂等 upsert 用唯一约束+事务（不能仅先查后插）；改名按身份更新、不残留旧文件；批量/限流返回 429 时给出明确错误。

## 门禁
CP1：请用户逐条确认 AC、范围边界、风险标记、standard 档位，以及开发基线处理方式与是否沉淀 `CONSTRAINTS.md`。确认后才进入 design（02-plan + 03-tickets + CP2）。

---

# 方案变更（2026-12-26）：改为直写对象存储，平台只读（取代 HTTP 发送）

**来由**：用户经平台侧监工转达（原话：「直接让spark传文档到oss 的recordings docs目录里面 然后让平台读取 oss目录就行了」「同意吧 但是spark上传文档的目录你要和他说清楚」）：Speakr 不再调用交付平台 HTTP API，而是把原文/摘要 Markdown 直接写入 Speakr 当前使用的同一对象存储桶（与录音存储同一存储后端）的固定前缀，交付平台只读取该前缀。本页为完整替换规格；原 01-spec 中与「调用平台 HTTP 接收接口」相关的条款（AC-2/AC-3/AC-4 中响应字段/HTTP 错误映射/HTTP 配置/超时等及 AC-8 的 HTTP 三项 env）由本页取代，其余入口、权限、弹窗、文档生成、OSS 导入日期目录等不变。

## 目录与对象 key 规则
- key 结构固定：`recordings-docs/<date_dir>/<recording_uid>/<filename>`。
- 根前缀固定为桶顶层 `recordings-docs/`；不得放到 `recordings/` 下，不得拼接存储前缀配置（如 `FILE_STORAGE_KEY_PREFIX`）。
- `date_dir`：真实日期 `YYYY-MM-DD`，沿用既有 `delivery_sync_documents.build_payload` 的计算结果。
- `recording_uid`：格式不变 `r<id>-<created_at UTC YYYYMMDDTHHMMSSffffffZ>`，校验正则 `^r\d+-\d{8}T\d{12}Z$`。
- `filename`：命名规则不变（`<标题>_<日期>_<人物>_原文.md` / `<标题>_<日期>_<人物>_摘要.md`，保留既有清洗/空标题兜底 `Recording <id>`）；单段文件名，不含 `/`、`\`、控制字符，以 `.md` 结尾，长度 ≤255 字符；原文与摘要两份文件名互不相同。
- key 用原始中文生成，不手工 percent-encode（编码与签名交给 SDK）。
- 生成与校验由同一个函数完成：最终 key 必须以 `recordings-docs/` 开头且 UTF-8 字节数 ≤1023；任一项校验失败 → 该文档标记 failed，不发起写入。

## 写入要求
- 使用存储后端现有 boto3 客户端直接 `put_object`（`Bucket` 为后端 bucket，`Key` 为上述 key，`Body` 为 UTF-8 正文）；不使用 `upload_fileobj`/分片上传（避免 `aws-chunked` 不被兼容对象存储接受）。
- `ContentType` 固定 `text/markdown; charset=utf-8`；不设置公开 ACL；沿用后端 https endpoint 与既有凭据（不新增凭据配置）。
- 单文档正文 ≤1 MiB；超过则仅该文档 failed，不截断上传。（>512 KiB 时平台预览截断、下载完整，属平台读取侧行为，Speakr 不截断。）
- 重复同步覆盖同一 key（`put_object` 覆盖）；改名后旧名对象保留，不执行任何删除。
- 原文、摘要两份独立写入，一份失败不影响另一份继续写；只在 `recordings-docs/` 前缀写入，不写/不改 `recordings/` 或其他前缀。
- 日志不得包含文件名、正文或对象 key；沿用既有敏感信息脱敏约束。boto3 `ClientError` 失败日志额外记录 OSS 错误码（`Response.Error.Code`）与 HTTP 状态码（`ResponseMetadata.HTTPStatusCode`）两个值，便于区分 403 AccessDenied；不记 message、桶名、RequestId 或地址。

## 配置与开关
- 仅保留总开关 `DELIVERY_PLATFORM_ENABLED`；移除 HTTP 专用配置 `DELIVERY_PLATFORM_BASE_URL`、`DELIVERY_PLATFORM_API_KEY`、`DELIVERY_PLATFORM_TIMEOUT_SECONDS`（代码、`config/env.example`、`secret_env` 名单、`conftest.py` 及 locale 文案同步清理；不新增其他 env）。
- 「未配置」判定改为对象存储后端是否可用：与 OSS 导入功能同一方式，取 `get_storage_service().s3` 并确认 bucket 可用；不可用 → `delivery_sync_not_configured`。总开关关闭 → `delivery_sync_disabled`。

## API 与错误码
- `POST /admin/delivery-sync/send` 路径、请求体、权限/CSRF/逐条校验/批量上限、`{"results":[...]}` 响应结构不变：每条含 `recording_id`、`ok`；成功项含 `documents: [{kind, status}]`（每份写入结果）；失败项含稳定 `code` 与本地化 `error`，文档级失败时保留 `documents` 逐文档 `kind`/`status`（`saved`|`failed`）；结果顺序与请求一致。不再有 HTTP 平台响应体校验/映射。
- 仅保留 8 个错误码：`disabled`、`not_configured`、`invalid_ids`、`too_many_ids`、`recording_not_found`、`no_content`、`document_failed`、`failed`。
- 删除 6 个 HTTP 专用错误码及 8 个 locale 中对应文案（`delivery_sync_document_too_large`、`delivery_sync_timeout`、`delivery_sync_connection_failed`、`delivery_sync_auth_failed`、`delivery_sync_platform_rejected`、`delivery_sync_platform_error`）；`delivery_sync_not_configured`、`delivery_sync_document_failed` 文案改为存储写入语境；`docs/admin-guide/audit-log.md` 等既有说明同步。
- 其余沿用原规格：只发非空且非错误/占位的原文与摘要（错误/占位视为无内容），两份都无 → `no_content`；无本地台账、不自动重试；审计事件 `recording.delivery_synced` 记录逐文档结果。

## 测试要求
- 既有 HTTP 相关测试改为存储写入用例：key 生成/校验（date_dir、uid 正则、非法文件名、重复名、前缀、byte 上限、校验失败不写入）、覆盖写、两份独立失败隔离、日志脱敏（含 ClientError 日志只含错误码与 HTTP 状态码，不含 key/桶名/message）、错误码与 locale 清理、env 契约。
- 至少一条测试使用真实 boto3 客户端且只拦截网络层（如 botocore 事件/自定义 HTTP 会话），用中文文件名断言发出的请求 path（编码后 key）、`Content-Type`、请求体，并断言请求体不是 `aws-chunked` 传输。
- 其余既有回归（OSS 日期目录等）保持通过。

## 部署备注（非本次执行）
- 后续部署新版本仍需用户另行同意；届时清理正式环境不再使用的三项旧 env（BASE_URL/API_KEY/TIMEOUT_SECONDS），只保留总开关。

## 风险标记（更新）
- 对外写入改为同一对象存储桶 `recordings-docs/` 前缀的对象写入（只写不删）；权限、并发、共享模块、红线、用户可见文案/UI 同原规格。

---

# T04（light）：Speakr 下载文件名与交付平台命名统一

- 来由：用户在本会话确认（2026-12-26）：交付平台命名保持 `<标题>_<日期>_<人物>_原文.md` / `_摘要.md`；Speakr 自身下载文件名也统一成这套取名方法（小改动从简，按 light 档）。
- 改动方案：复用 `delivery_sync_documents._document_filename` 的规则（标题清洗、日期 `_owner_local_date`、参会人拆分/截断、空标题/清洗后空兜底 `Recording <id>`、总长上限、无人物省略人物段）作为 Speakr 自身下载文件名：
  - 原文下载（`/recording/<id>/download/transcript`，txt/md，含模板导出）：`<标题>_<日期>_<人物>_原文.<ext>`；不再带 `_<模板名>` / `_formatted`（内容仍按模板渲染，只改文件名；扩展名 txt/md 保留）。
  - 摘要下载（`/recording/<id>/download/summary`，md/docx）：`<标题>_<日期>_<人物>_摘要.<ext>`（不再用 `summary-<标题>` 前缀）。
  - 笔记（notes）/对话（chat）/音频下载文件名保持不变；交付平台 OSS key 命名不变。
- 测试：原文（txt/md/模板导出）与摘要（md/docx）文件名断言覆盖中文标题、有/无参会人、空标题兜底、长度截断，及既有下载回归。
- 风险标记：用户可见文案（下载文件名）；共享模块 `src/api/recordings.py`、`src/services/delivery_sync_documents.py`；无新增对外接口、无数据迁移、无破坏性删除、无权限变化。

---

# T05（小改动）：重复上传检测与「请勿重复上传」提示

- 来由：用户反馈（2026-12-26）：对已存在相同内容再次发送时显示「上传成功」有误导，应检测到相同内容并提示「请勿重复上传」。
- 行为：
  - 后端 `delivery_docs_storage.write_documents` 在每份文档 `put_object` 前调用 `head_object`（同一 `Bucket`/`Key`）；若对象存在且 `ContentLength == len(body)` 且 ETag（去引号、小写）等于正文 MD5 → 不重复上传，该文档结果 `status: unchanged`；若存在但内容不同 → 照常 `put_object` 覆盖，`status: saved`；若不存在或 head 失败/不可用 → 照常 put。PDF? 无。
  - 原文与摘要两份各自独立判断；全部无 failed 时整体仍 `ok=true`（`documents` 各自带 `saved|unchanged|failed`）；失败错误码/重试语义不变；不删除对象、不改审计事件形状。
  - 前端结果行：当返回文档全部为 `unchanged` 时行状态为 `duplicate`，标签显示「请勿重复上传」，并在行下提示「已存在相同内容，未重复写入」；成功/失败/重试逻辑不变；完成汇总新增重复条数（有重复时显示）。
  - 部分文档保存、部分 unchanged 时按成功显示（至少一份新写入）。
- 文案：8 个 locale 新增 `deliverySync.status.duplicate`、`deliverySync.duplicateHint`、`deliverySync.duplicateCount`（占位符按 i18n 用 `{{count}}`）。
- 测试：后端相同跳过（不调用 put）、不同覆盖、head 不存在/抛错回落、部分 unchanged；真实 boto3 用例适配 head 请求；前端 duplicate 状态与 Vitest；locale 键一致与既有回归。
- 风险标记：用户可见文案/UI（结果状态）；共享模块 `delivery_docs_storage.py`、`delivery-sync.js`、`delivery-sync-modal.html`、8 locale；无新增接口字段破坏（`documents[].status` 增加 `unchanged` 取值）。
