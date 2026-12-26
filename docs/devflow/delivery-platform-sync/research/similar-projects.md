# 同类开源项目调研（delivery-platform-sync）

调研时间：2026-12-25。方式：`gh search repos` / `gh api` 读 README、源码、文档与 issue（网络正常，非 BLOCKED）。star 数为调研时点。

## 调研对象

| 仓库 | star | 技术栈 | 相关点 |
|---|---:|---|---|
| [Zackriya-Solutions/meetily](https://github.com/Zackriya-Solutions/meetily) | 33.7k | Tauri/Rust + Next.js/TS | 本地会议转写与摘要；Markdown 复制/导出、webhook 诉求 |
| [fastrepl/anarlog](https://github.com/fastrepl/anarlog) | 14.4k | Tauri/Rust + TS + SQLite | 会后 Automations：Markdown/Google Drive/Notion 同步、webhook |
| [wquguru/cicada](https://github.com/wquguru/cicada) | 4.9k | Swift + 多端移植 | 会议记录自动存 Markdown 文件夹（frontmatter/改名/重试） |
| [outline/outline](https://github.com/outline/outline) | 41.7k | Node/TS + React + PostgreSQL | 知识库 API、API Key 鉴权、Markdown 导入与大文件处理 |

## 关键做法

### Outline：API 鉴权、文档写入与失败教训
- API Key 走 `Authorization: Bearer <token>`；API Key 明确禁止用 cookie 传递，未带/过期/越权分别返回 401/403；支持 scope、过期时间与路由白名单检查（`server/middlewares/authentication.ts`）。
- 文档 API 以 JSON 传 `title`/`text`/`collectionId`，创建返回文档 id，更新按 id；没有发现内建幂等键/请求去重，调用方需自己保存外部 id 映射。
- 路由限流 25~100 次/分；issue #12078、#11921 显示批量写/批量导入极易 429，Speakr 批量发送必须限并发并逐条显示结果。
- issue #14941：中断的 Markdown ZIP 导入导致 12 个集合、1866 个文档被误删；#14676/#14897：并发 `documents.update` / 协同编辑可静默丢更新。平台 side 的 upsert 必须加唯一约束与行锁/事务，不能“先查后插”无保护。
- issue #14414：Markdown 读回再写会改写文本（`:name:` 变 emoji、`__x__` 变下划线）。平台宜原样保存 Markdown 或明确只做单向渲染，避免二次转换回写。

### Cicada：本地文件夹导出（最贴近“幂等 upsert + 改名”）
- 每条记录一个 `.md`：frontmatter（格式版本 `cicada: 1`、稳定 `id`、标题、带时区的起止时间、状态、标签）+ Markdown 正文（`docs/folder-export.md`）。
- 文件名 `<yyyy-MM-dd HHmm>[ <safe name>].md`；清洗 `/ \ : * ? " < > | # ^ [ ]` 与控制字符，合并空白，去首尾空格/点，按 UTF-8 字节截到 120；重名加 ` 2`、` 3`，**不覆盖非自己写的文件**。
- 记录改名后移动文件；正文未变不重复写；删除记录不删文件（避免误删）；写操作串行、临时文件原子 rename；失败项记入本地索引，启动/回前台/下次变更时重试。
- 这套“稳定 id + 派生文件名 + 状态索引”可直接映射到平台侧 `(source, recording_uid, doc_kind)` upsert（`recording_uid` 见 platform-api-draft 更正：`recording_id` 会被 SQLite 复用，不作身份）。

### Anarlog：批量动作、部分失败与 webhook
- Markdown 导出可选 Memo/Summary/Transcript/Action items；文件名支持 `{date} {title}.md`，可加录音短 ID 防重名；拒绝覆盖其他会议或无关文件。
- Notion 动作为向指定页面**追加** `日期 — 标题` 更新，不是原位更新；不适合本需求“重复发送覆盖同一文档”。
- Google Drive 导出：重跑摘要更新已有导出；改名同步导出文件名；重试只重发该动作，不重放已成功的 Slack/Notion/Linear 步骤。文档明确：丢失创建响应且 Drive 搜索未索引时重试可能产生重复，**不保证 exactly-once**。
- webhook：10s 超时，失败后 5s/30s 各重试一次（最多 3 次），最多 4 并发；载荷带事件/投递 ID、时间戳与 HMAC 签名；文档要求接收方校验签名并按 payload `id` 去重。
- issue #3625：并发同步产生重复日历事件，修复方式是用确定性 ID 让写入幂等覆盖，而非每次随机 UUID。

### Meetily：需求反证与内容体验
- 社区版缺导出/外发：issue #441（导出原文）、#1004（自动写 `summary.md`）、#595（摘要/原文完成时出站 webhook）长期开放；README 把 API/MCP/webhook/高级导出列为 Pro。说明“原文+摘要推送”是真实高频诉求。
- issue #717：摘要不包含会议日期/元数据，因摘要 prompt 只有模板+原文；故元数据必须由同步层显式注入，不能指望 LLM 摘要自带。
- issue #323：复制转写文本时时间戳/换行不可读；导出须把转写整理为可读 Markdown 段落/行。
- issue #149：默认随机会议名难识别，诉求用日期时间命名。安全相关 #845/#386：自托管后端无鉴权、CORS 通配会暴露 key 与转写，平台接收接口必须鉴权且限制请求体。
- 源码 `useCopyOperations.ts` / `blocknote-markdown.ts`：摘要以 BlockNote 结构保存，复制/导出前转 Markdown。

## Issue 区高频坑（跨项目）
- 批量写入/导入触发 429 或部分成功，缺逐条结果与重试入口（Outline #12078/#11921；Anarlog 失败步骤需人工确认）。
- 重试/并发造成重复：Google Drive 搜索索引延迟（Anarlog 文档）、并发同步随机 ID（#3625）、并发更新丢写（Outline #14676/#14897）。
- 重命名后外部文档/文件未迁移，或旧副本残留（Cicada/Anarlog 都把“改名移动/更新文件名”单列需求）。
- Markdown 往返转换损耗、转写换行/时间戳不可读（Outline #14414、Meetily #323）。
- 导入中断导致误删/状态不一致（Outline #14941）；未鉴权暴露敏感数据（Meetily #845）。
- 博主/用户反复要“自动导出 Markdown / webhook / Notion/Obsidian 同步”（Meetily #441/#595/#1004、Anarlog #1302/#1326/#4652）。

## 对 Speakr 方案的落地建议
- 鉴权与配置：Speakr 只从服务端环境变量读 `DELIVERY_PLATFORM_BASE_URL`、`DELIVERY_PLATFORM_API_KEY`（可选 `..._API_KEY_FILE` 适配 Docker secret）；仅用 `Authorization: Bearer` 发请求，禁止 query/cookie；启动校验缺失配置并禁用入口；日志/异常/响应永不打印 key 或 Authorization 头，只记 host、状态码、脱敏错误。
- 平台侧接收接口：机器 key 建议存哈希、支持 scope/过期/吊销（参考 Outline）；路由限流并返回 `Retry-After`；请求体与单个文档限制大小（如 1 MiB）并返回逐文档状态。
- 幂等/upsert：身份固定为 `(source, recording_uid, kind)`（`recording_uid` 为含创建时间的稳定 UID；`recording_id` 在 SQLite 删除后会被复用，不可单独作身份），kind 为 `transcript`/`summary`；平台用唯一索引 + 事务 upsert，重复调用返回同一 id 与 `created|updated|unchanged` 稳定状态码；标题改名只更新标题/文件名，不换 id；改名后旧文件名不得残留。下载 key/oss_key 仅作元数据，不参与身份。不要用每次随机 UUID/仅按标题查重。
- 部分失败与重试：按录音逐条发送（单条内两个文档由平台返回各文档结果）；4xx 不自动重试，超时/5xx/429 可做有限次退避（参考 10s 超时、最长 2~3 次、总并发 2~4），前提是服务端已幂等；超时后再点重试也安全。只重试失败录音/文档，不重放已成功项；UI 逐条显示 成功/部分失败(哪篇)/失败原因 + “重试失败项”，结果至少在当前页保持，是否落库同步记录在规格中确认。
- 文档内容与元数据：文件名 `<安全标题>_原文.md` / `_摘要.md` 或 `<日期>_<安全标题>_<kind>.md`；清洗非法字符、限长、同名加短 id；正文顶部加显式元数据块（source、recording_id、doc_kind、format_version、标题、会议日期带时区、参会人、oss_key）；日期等元数据由同步层注入而非 LLM 摘要；只发相对可读 Markdown，若含链接转绝对 URL（含平台可访问域名）；避免平台对存储 Markdown 做二次转换回写。
- 批量 UI：沿用 OSS 导入弹窗管理员/多选交互；批量提交时保持选择与逐项状态（成功/失败/进行中），失败项可单独重试；所有用户可见文案考虑现有 8 语言 locale。
- OSS key 日期显示：严格解析 `^recordings/([^/]+)/(\d{4}-\d{2}-\d{2})/([^/]+)$` 的第二段并校验是有效日历日期；另一小需求同时在 Speakr 导入弹窗按日期分组/显示列，平台侧列表显示日期/按日期筛选分组。无匹配显示“未知日期”且不丢弃记录；不要用对象 `last_modified`/mtime 推断。
- 对未定契约的补充：平台请求中保留 `oss_key` 可选；显式 `meeting_date` 优先、key 日期兜底；响应建议含 `document_id`、`kind`、`filename`、`status`、`error_code/message`。

## 复用 vs 自研
- 复用：Speakr 现有 Flask 服务、管理员鉴权、录音模型、OSS 导入弹窗与 locale；平台现有文件存储/文本预览、鉴权与限流中间件。借鉴 Cicada/Anarlog 的命名清洗、frontmatter、逐项重试模式（跨语言，不直接引库）。
- 自研：Speakr 同步 service（构造载荷、Bearer 调用、超时/有限退避、并发上限、错误码映射）与管理员批量/详情 UI；平台新增 sync 接口、幂等表/唯一约束、逐文档 upsert、逐文档响应；两端共用的 OSS key 日期解析规则。无需引入新框架/消息队列。
- 不适用：Outline 的富文档编辑器/整包导入流水线（复杂且出过误删/丢写）；Anarlog 的第三方 OAuth、桌面端 Google Drive/Notion 动作；Cicada 的本地目录监听与音频管理；Anarlog 自动 webhook 的固定重试（无 exactly-once，本需求手动重试+服务端幂等更稳）。

## 参考仓库与证据
- Meetily：https://github.com/Zackriya-Solutions/meetily （issues #441 #595 #1004 #717 #323 #149 #845 #386；`frontend/src/lib/blocknote-markdown.ts`、`useCopyOperations.ts`）
- Anarlog：https://github.com/fastrepl/anarlog （`docs/automations.mdx`、`docs/reference/webhooks.mdx`、`apps/desktop/src/product/local/webhooks.rs`、`workspace/automation_runner.rs`；issues #3625 #4652 #5321 #5384）
- Cicada：https://github.com/wquguru/cicada （`docs/folder-export.md`、`Sources/Cicada/FolderExport.swift`、`Tests/fixtures/folder-export/*`；issue #33）
- Outline：https://github.com/outline/outline （`server/middlewares/authentication.ts`、`server/routes/api/documents/documents.ts`；issues #12078 #11921 #14941 #14676 #14897 #14414 #4857 #12222）
