# 交付平台接口调研 + 接口草案（供平台会话转平台侧开发）

> 2026-12-25 更新：本文是 **Speakr 侧发起的接口需求草案 v1**（对应 Speakr `01-spec.md` 契约；平台侧如最终契约不同，改 Speakr 客户端映射）。不在任何文档/代码写真实 key、内部地址或桶名。

## 现状（只读调研交付平台仓库 recordings 模块）
- 录音文件库只读 OSS：`GET /api/v1/recordings/files`、`GET /files/content`、`GET /files/download-url`、`POST /files/transcribe`、`POST /files/task-transcribe`。
- 没有接收外部系统推送文档的 API；没有机器凭证鉴权（现有仅用户 JWT 与 runner shared secret）。
- 录音文件页不显示 OSS key 中的日期目录（列表只展示文件名、大小、last_modified、类型）。
- 现有录音 OSS key 形态：`recordings/<设备ID>/<YYYY-MM-DD>/<文件名>.wav`（多层目录，日期目录为 `YYYY-MM-DD`）。

## 需求 1：新增「接收外部文档」接口（平台侧开发）

### 建议契约 v1
- **路径**：`POST /api/v1/recordings/files/sync`
- **鉴权**：机器 key，`Authorization: Bearer <API_KEY>`（平台颁发给 Speakr）。401/403 表示鉴权失败；不要回显 key。
- **请求头**：`Content-Type: application/json; charset=utf-8`
- **请求体**：
```json
{
  "source": "speakr",
  "recording_id": 1,
  "recording_uid": "r1-20261224T060222000000Z",
  "oss_key": "recordings/<设备ID>/<YYYY-MM-DD>/<文件名>.wav",
  "title": "会议标题",
  "meeting_date": "2026-12-24T06:02:22Z",
  "date_dir": "2026-12-24",
  "participants": "张三、李四",
  "documents": [
    {"kind": "transcript", "filename": "会议标题_2026-12-24_张三、李四_原文.md", "content_md": "# ..."},
    {"kind": "summary", "filename": "会议标题_2026-12-24_张三、李四_摘要.md", "content_md": "# ..."}
  ]
}
```
字段说明：
| 字段 | 必有 | 说明 |
|---|---|---|
| `source` | 是 | 固定 `"speakr"`（幂等键的一部分） |
| `recording_id` | 是 | Speakr 录音整数主键（信息/展示用；**不可作幂等身份**：SQLite 删除后会复用最大 id） |
| `recording_uid` | 是 | Speakr 录音稳定唯一身份：`r<id>-<created_at UTC YYYYMMDDTHHMMSSffffffZ>`（`created_at` 创建后不改；id 被复用后新录音 created_at 不同 → UID 不同）；**幂等键的一部分，也建议作存储目录名** |
| `oss_key` | 否/可 null | 原音频在 OSS 的 key（仅 OSS 导入来源的录音才有，格式 `recordings/<设备ID>/<YYYY-MM-DD>/<文件名>.<扩展>`，同一录音不变；Speakr 网页上传等没有时为 `null`）。**不要求平台能按 key 找到对象**，用于关联原音频/日期目录 |
| `title` | 是 | 录音标题（LLM 生成或用户设置；Speakr 空标题时用 `Recording <id>`） |
| `meeting_date` | 否/可 null | ISO 8601 UTC 字符串（`2026-12-24T06:02:22Z`），不是仅日期 |
| `date_dir` | 是（必有） | `YYYY-MM-DD`：`oss_key` 含合法日期目录时取之，否则录音所有者本地日期（`meeting_date` 无则 `created_at`）；供平台归类/存放路径用 |
| `participants` | 否/可 null | 参会人文本，单个字符串（如 `张三、李四`），不是数组 |
| `documents` | 是 | 1..2 项；`kind` 为 `"transcript"`（转写原文）或 `"summary"`（LLM 摘要）；`filename` 安全文件名，格式 `<会议标题>_<日期YYYY-MM-DD>_<人物>_原文.md` / `..._摘要.md`（人物为空时省略该段；超长压缩人物/标题）；`content_md` 为 Markdown 全文（UTF-8 ≤ 1 MiB/文档） |

### 幂等与语义要求（Speakr 依赖）
1. **幂等身份 = `(source, recording_uid, kind)`**：同身份重复调用覆盖/更新既有文档，不产生重复文件；`filename`（标题/参会人/日期）变化时按身份更新该文档的名字，不因改名多出一份；删除录音后 id 被复用时新录音 `recording_uid` 不同，不会覆盖旧会议文档。存储路径建议 `recordings-docs/<date_dir>/<recording_uid>/<filename>`（用 `recording_uid` 而非 `recording_id`）。
2. **部分/全部状态**：`documents` 可只含一项（例如只有转写、摘要尚未生成）；Speakr 传什么就写什么，未传的 kind 是否保留既有文档由平台定（建议保留）。
3. **响应（平台侧 2026-12-25 回稿）**：
   - 成功：HTTP 2xx，JSON `{"success": true, "data": {"documents": [{"kind": "transcript", "key": "...", "status": "saved"}]}}`；`status` 取 `saved` / `failed`（失败可带 `error_code`）。**单文档超限或写 OSS 失败可在 2xx 的 `documents` 里记 `failed` + `error_code`，其余文档照常写**。Speakr 判成功：2xx + 合法 JSON 对象 + `success === true` + `data.documents` 数组；任一文档 `status == "failed"` → 该条失败 `delivery_sync_document_failed`（结果保留逐文档状态，重试整条重推）；`success` 非 true 或结构不符 → `delivery_sync_platform_error`。
   - 失败：HTTP 400/413（整包结构校验失败）、401（鉴权）、503（OSS 未配置）等 + JSON 错误体；Speakr 按 HTTP 状态映射为稳定错误码，不直接展示平台原文。
4. **大小上限**：单个文档 `content_md` UTF-8 ≤ 1 MiB（与知识库单文件上限一致）；超限返回 413/400。Speakr 侧也会在发送前拒绝超限文档。
5. **时序**：同步请求在合理时间内返回（建议 ≤ 30s，Speakr 默认超时 30s 可配）；无需回调。Speakr 不做自动重试，失败由管理员手动重发（幂等保证安全）。
6. **可见性**：文档写入平台「录音文件」库后，按平台现有权限供用户查看文本；具体存储位置（DB 记录 / 对象存储 / 文件库）由平台定。
7. **实现提醒（来自同类项目调研）**：幂等 upsert 用数据库唯一约束 + 事务（勿先查后插，Outline #14676/#14897 并发丢写）；`content_md` 原样保存/单向渲染，避免 Markdown 往返转换改写（Outline #14414）；请求体与单文档限大小，批量/限流返回 429 并给出明确错误（Outline #12078/#11921）；接收接口必须鉴权（Meetily #845）。

### 待平台确认
- 路径、鉴权方式（Bearer key？key 轮换/多 key？）、错误响应格式。
- `oss_key` 可空是否接受；没有 `oss_key` 的文档如何归组/显示。
- 幂等身份是否按 `(source, recording_uid, kind)`；改名是否更新；存储目录是否用 `recording_uid` 替代 `recording_id`。
- 是否保留「只传一个文档时另一个旧文档」。
- 同步后文档出现在「录音文件」页的哪一层（按日期目录/按录音分组）。
- **文件名展示**：Speakr 发送的 `filename` 已含会议标题/日期/人物（用户 2026-12-25 追加要求）。若平台按 `<音频文件名>.transcript.md` 存 OSS 对象，列表/详情展示名应取 `filename`（或直接以 `filename` 存储），不要只显示 OSS key 末段，否则用户看不到带会议名/时间/人物的文件名。

## 平台侧跨会话反馈与 Speakr 侧回答（2026-12-25；身份字段已于下方更正为 recording_uid）
平台侧（另一会话）反馈：鉴权用平台部署已配的 runner 共享密钥作 Bearer（不新增平台 env）；请求体草案与本文一致；文档存 OSS 桶 `recordings-docs/<设备ID>/<YYYY-MM-DD>/<音频文件名去扩展>.transcript.md` / `.summary.md`（同场覆盖更新）；单文档 ≤ 1 MiB；200 返回每文档结果与错误码。Speakr 侧回答（已按下方更正）：
1. `recording_id`：Speakr `recording.id` 正整数主键（信息字段）；**不可单独作幂等身份**：SQLite 删除后会复用最大 id。另发稳定 `recording_uid = r<id>-<created_at UTC YYYYMMDDTHHMMSSffffffZ>` 作幂等身份与存储目录名（标题/摘要/参会人修改不变；id 复用后 created_at 不同 → uid 不同）。
2. `oss_key`：仅 OSS 导入来源的录音有（`recordings/<设备ID>/<YYYY-MM-DD>/<文件名>.<扩展>`，同一录音不变）；网页上传/其他来源为 `null`，平台需接受 `null` 并用 `date_dir`/`recording_uid` 兜底。
3. `meeting_date` 是 ISO 8601 UTC 完整时间（非仅日期）；另加 `date_dir`（`YYYY-MM-DD`，有 `oss_key` 日期目录优先，否则所有者本地日期）供归类与路径；`participants` 是单个字符串（非数组），可能为空字符串/`null`，中文分隔符常见。
4. `title` 必有（空则 `Recording <id>`）；`filename` 在对应文档存在时必有：单段安全文件名，≤约 180 字符（含 `_原文.md`/`_摘要.md` 后缀），无 `/ \ : * ? " < > |` 与控制字符；`content_md` 必有。
5. 每次请求最多 1 份 `transcript` + 1 份 `summary`（1..2 项；可能只有其中一个）。
6. Speakr 不自动重试；管理员手动重试时重推该录音的完整载荷（相同 `recording_uid`/`kind`，内容为当前最新原文/摘要），依赖平台按 `(source, recording_uid, kind)` 幂等覆盖；失败不会只重发某个 kind。
7. 请平台确认是否采用 Speakr 追加的 `date_dir` 字段；鉴权用平台现有 runner 共享密钥可接受，但该密钥同时管着平台内部工具执行接口（权限面过大），建议为 Speakr 单独发一把机器 key；Speakr 侧只配置 `DELIVERY_PLATFORM_API_KEY`，值由部署方定，不感知平台变量名。

### 平台侧第二次回稿（2026-12-25，采纳 Speakr 字段，最终以 01-spec 为准）
- 完全接受：`recording_id` 正整数；`oss_key` string|null（不参与存储路径）；`title` 必有；`meeting_date` ISO 8601 UTC 可空；`participants` 单个字符串可空；**`date_dir` `YYYY-MM-DD` 必有**；`filename` 必有、安全单段、≤255 字符、以 `.md` 结尾；`content_md` 必有、UTF-8 ≤ 1 MiB；每次 1..2 份、kind 不重复。
- 接口：`POST /api/v1/recordings/files/sync`，`Authorization: Bearer <runner shared secret>`（Speakr 配置名 `DELIVERY_PLATFORM_API_KEY` 即可）。
- 响应：`{success:true,data:{documents:[{kind,key,status:"saved"|"failed",error_code?}]}}`；整包结构校验失败 400/413，鉴权失败 401，OSS 未配置 503；单文档失败在 `documents` 中记 failed + 稳定 error_code，其余文档照常写。
- 存储与展示：不建数据库表；对象 key 原为 `recordings-docs/<date_dir>/<recording_id>/<filename>`（**按下方更正改用 `recording_uid`**），录音文件页展示名 = key 末段（即 Speakr `filename`，带会议名+日期+人物），按 `date_dir` 分组显示。
- **遗留偏差**：同一场文件名不变时覆盖同一对象；若标题/参会人变化导致 `filename` 变，平台写新对象且**旧文件暂不自动删除**（待用户裁定；若要求自动替换，平台可改按 `(recording_uid, kind)` 清理旧对象）。与 01-spec AC-4「不留旧文档」有偏差，Speakr 侧实现不依赖旧文件清理。

### 更正（2026-12-25 监工复核，2026-12-26 已通知平台会话，**待平台确认后定稿**）
- **身份字段**：原答复「recording_id 永久稳定、删除后不复用」有误——`Recording.id` 无 AUTOINCREMENT，SQLite 会复用最大 id（仓库 `recording_deletion.py:157/175`、`job_queue.py:772` 均有记载）。改为：新增 `recording_uid`（必有字符串，`r<id>-<created_at UTC YYYYMMDDTHHMMSSffffffZ>`）作幂等身份；幂等键 `(source, recording_uid, kind)`；存储目录用 `<recording_uid>`（`recordings-docs/<date_dir>/<recording_uid>/<filename>`）；`recording_id` 只作信息字段。`recording_uid` 派生规则确定、无需新增表/列；旧文件清理按 `recording_uid` 识别不会误伤复用 id 的新会议。
- **超时语义**：Speakr 客户端用 `httpx.Timeout(seconds)`，是连接/读/写/连接池等待的分项超时，不是总墙钟上限；平台只需保证正常响应在 30s 内返回（可配）。
- **鉴权范围**：复用平台现有 runner 共享密钥会同时覆盖平台内部工具执行接口，建议平台为 Speakr 单独签发一把 key（Speakr 侧配置项不变，待用户裁定）。

### 平台侧第三次回执（2026-12-26，已确认 recording_uid 更正）
- 采纳 `recording_uid`（必填，校验 `^r\d+-[0-9]{8}T[0-9]{12}Z$`）；幂等身份 `(source, recording_uid, kind)`；`recording_id` 保留为必有正整数信息字段；文档 key 改为 `recordings-docs/<date_dir>/<recording_uid>/<filename>`，展示名仍为 `filename`、按 `date_dir` 分组。
- 其余字段/响应/大小不变：平台收 2 MiB（Speakr 自限 1 MiB）、filename ≤255 字符（Speakr ≤180）、1..2 份文档、kind 不重复；响应 `{success:true,data:{documents:[{kind,key,status:"saved"|"failed",error_code:null|string}]}}`；整包 400/401/413/503 走既有错误包。
- 鉴权仍为 `Authorization: Bearer <runner 共享密钥>`（用户先前选定；Speakr 的独立 key 建议已转达，若用户改判会提前通知并更新契约）。
- 改名旧文件不自动删除的取舍仍待平台侧 CP2 确认；若平台后续按 `(recording_uid, kind)` 自动清理旧对象会再同步。
- 平台侧补充校验（2026-12-26）：同一请求 `documents` 中 `kind` 不得重复、**`filename` 也不得重复**（否则两文档算出同一 OSS key 后写覆盖先写），重复时整包 400 `VALIDATION_ERROR`、不写任何文件。Speakr 固定 `_原文.md` / `_摘要.md` 后缀，天然不重复。

## 需求 2：录音文件页显示日期目录（平台侧开发）
- 从 OSS key 提取 `recordings/<设备ID>/<YYYY-MM-DD>/` 的日期目录（与设备 ID），在录音文件列表/详情显示日期并支持按日期分类（如 date 列或按日期分组），与 Speakr 侧 OSS 导入弹窗显示保持一致。
- 新推送的 `.md` 文档按请求里的 `date_dir` 归到同一天，方便与音频一起分类。

## Speakr 侧对应实现（本 feature 范围，另见 docs/devflow/delivery-platform-sync/01-spec.md）
- 管理员详情页 + 列表多选批量「发送到交付平台」；发送转写原文 `.md` + 摘要 `.md` + 元数据，逐条结果、失败可重试。
- Speakr「从 OSS 导入」弹窗每行显示日期目录（`YYYY-MM-DD`）。
- 配置：`DELIVERY_PLATFORM_ENABLED` / `DELIVERY_PLATFORM_BASE_URL` / `DELIVERY_PLATFORM_API_KEY`（支持 `_FILE`）/ `DELIVERY_PLATFORM_TIMEOUT_SECONDS`。
