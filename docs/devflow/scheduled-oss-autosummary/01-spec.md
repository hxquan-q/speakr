# 01 规格（scheduled-oss-autosummary）

> 档位：**standard（S 档，CP1 已放行 2026-12-29）**——涉及后台定时调度、OSS 自动导入、共享模块（`startup.py` / `processing.py` / `oss_import.py` / `speaker_identification.py`）、新增 env 开关、并发/幂等、用户可见文案（占位名），不满足 light。需要 design（02-plan）与 CP2。
> 相关调研：`research/similar-projects.md`（2026-12-29 已落盘，275 行；结论已用于本规格 AC-1 排序与 AC-5 门禁）。

## 用户故事

作为管理员，我希望每 10 分钟自动把 OSS 收件箱里新到的录音导入并生成原文+摘要（不必手动点导入和点生成），并且新录音的转写说话人 `SPEAKER_xx` 自动带上名字——能从对话里推断出真名就用真名，推断不出就用「发言人1 / 发言人2…」占位名，之后我在说话人弹窗里可以随时手动改正。

## 验收标准（AC）

- **AC-1 定时自动导入 OSS 新文件**（每 10 分钟一轮）：后台线程（沿用 `src/config/startup.py` 的 `start_single_instance` + daemon 线程模式；间隔 env `OSS_AUTO_IMPORT_SCHEDULED_INTERVAL_SECONDS` 默认 `600`，≤0 关闭）在**总开关 `OSS_AUTO_IMPORT_SCHEDULED`（默认 `false`）**开启、且现有 `OSS_AUTO_IMPORT_ENABLED=true`、前缀有效、S3 后端可用时，每轮扫描 `OSS_AUTO_IMPORT_PREFIX` 收件箱前缀下的可导入对象。**过滤口径由调度侧自行实现**（`list_pending_files` 只排除目录/非白名单扩展名/`imported`，其余只带 `status`/`modified_recently` 标记返回，不能直接当过滤结果用）：排除已 `imported` 行、排除在「导入中且占位未过期」的行（`importing` 且 `status_of_row` 为导入中）、排除 `modified_recently` 为真的对象（30 秒稳定窗口）；`failed` 行**允许自动重试**，但同一对象累计尝试次数达上限（`OSS_AUTO_IMPORT_SCHEDULED_MAX_IMPORT_ATTEMPTS` 默认 `3`，对应台账 `attempts` 列 ≥3 后不再自动试，留给手动）。**次数统计口径**：`attempts` 由 `claim_row` 占用时 +1；自动筛选用「`attempts` 已达 3 的跳过」判断，**自动真正占位前再校验一次**（自动路径在 `claim_row` 时传入 `max_attempts=3` 条件，或占位后若 `attempts > 3` 立即释放/不导），避免「自动筛选通过后手动导入把计数推到 3、自动随后又取得第 4 次占位」；HEAD 等占位前失败的尝试不计数（保持现有语义）；**手动导入不受次数上限限制**（手动重试仍可用）；**只自动导 `LastModified` 在 24 小时内**（`OSS_AUTO_IMPORT_SCHEDULED_MAX_AGE_HOURS` 默认 `24`，≤0 不限）的新对象；**先过滤后排序取前 N**：调度侧自己**全量列举**（用 `_list_objects` 分页取全，不能只取 `list_pending_files` 第一页再过滤，否则会漏后页）→ 全量过滤 → 按 `LastModified` **从旧到新**（最旧优先，避免旧文件被新文件挤出 24h 窗口饿死，见 `research/similar-projects.md`）取每轮最多 `OSS_AUTO_IMPORT_SCHEDULED_MAX_PER_RUN`（默认 `5`）个调用 `import_keys(keys)`（复用现有台账占位/去重/外部引用/日期推导/入转写队列），**不改变手动导入接口与弹窗行为**。每轮结果记日志（只记数量/结果码，不含对象 key/凭据）。
- **AC-2 无管理员/未配置/并发时的行为**：总开关关闭或 `OSS_AUTO_IMPORT_ENABLED=false` 或前缀无效/无 S3 后端 → 本轮跳过（不报错、不刷屏；启动时记一次配置状态）。没有管理员账号（`oss_import._admin_user()` 为 None）→ 本轮跳过并记日志。调度线程与手动导入并发时，沿用台账 `claim_row` 唯一约束/占位，不会重复导入同一对象（已被占位/已导入的跳过）。单轮异常被隔离，不影响下一轮。
- **AC-3 导入后的自动转写/摘要链路**：自动导入的录音与手动导入一样入转写队列；转写完成后按现有 `_auto_summary_decision`（管理员 `disable_auto_summarization` 未开、用户 `auto_summarization` 未关、LLM text 已配置）自动排队 `queue_auto_summary`。**上传到交付平台（纸飞机）仍保持手动，不自动触发**。任何一轮自动导入/自动摘要/自动人名失败不得导致录音丢失或状态卡死（沿用既有失败状态/错误码）。
- **AC-4 定时补缺失摘要**：每轮定时任务扫描「已转写完成但无有效摘要」的录音并自动补生成摘要，范围仅限**之后的新录音**（AC-7 基准）且**只对管理员账号的录音**（与 AC-6 统一：非管理员账号的录音不补）。扫描口径复用 `recording_filters.needs_summary_condition()`（idle 状态、转写有效、摘要为空或失败/占位前缀 `[Summary generation failed:` / `[Summary skipped:` / `[Summary not generated]`），且：录音所有者 `auto_summarization` 未关、管理员 `disable_auto_summarization` 未开、LLM text 已配置、无正在排队/运行的摘要 job（避免重复排队；实现按 `summarize` + `reprocess_summary` 两类共享一个活跃槽，R2 回写）。**单条重试上限**：同一条录音的自动补摘要最多尝试 **3 次**（`OSS_AUTO_IMPORT_SCHEDULED_MAX_SUMMARY_ATTEMPTS` 默认 `3`）；第 3 次仍失败后不再自动补，留给用户手动重试（失败两次以上的录音不得挤占每轮名额：按「尝试次数少的/新的优先」选取，或先过滤掉已达上限的）。每轮补摘要条数设上限（默认 5，`OSS_AUTO_IMPORT_SCHEDULED_MAX_SUMMARIES_PER_RUN` 可配）。**补摘要 job 不做 job_queue 内部重试**（失败即终态，计数由 `auto_summary_attempts` 掌控，避免「3 次自动尝试 × 每 job 内部重试」放大成 9 次 LLM 调用）。**不重复触发转写后收尾副作用**（监工建议、队长采纳，待用户知悉）：补摘要 job（`summarize` + `after_transcription=True` + `catch_up=True` 标志）——**失败时完全不跑收尾**（不调 `finish_processing`/不发通知，只记录摘要失败文本，录音保持 COMPLETED）；**成功时只重写导出与重建 Inquire（内容确实变了），不重抽日程、不重跑自动分享、不重复发完成通知/失败通知**（首次摘要失败时 `_finish_auto_summary` 已跑过一遍收尾）。**不补 incognito**、不补转写失败/空转写的录音。
- **AC-5 新录音自动分配说话人名字**：新录音（管理员账号的录音，见 AC-6）转写完成且转写为分段 JSON 时，自动执行一次：调用现有 `speaker_identification.identify_speakers_from_transcript(transcription_data, user_id)`（无候选名单路径，LLM 推断真实姓名）。**反瞎猜门禁（用户 2026-12-29 确认）**：LLM 返回的每个姓名必须①在转写原文里按词边界出现过、②不能被分配给两个不同说话人；不满足的当作推断不出。对通过门禁的非空姓名采用之；**对推断不出（含空串、门禁不通过）的说话人用占位名「发言人N」**（N 按 SPEAKER_xx 在转写中首次出现顺序从 1 递增；占位名按输出语言取现有 locale 的 speaker 模板 `transcription.speaker`，如中文「发言人 {{number}}」、英文「Speaker {{number}}」，语言取录音所有者输出语言/ui_language，默认中文）。**写回范围（用户 2026-12-29 确认「先按 1」）：自动只改转写的 `speaker` 字段**——占位名是 generic label，**不进 participants、不建 speaker 档案/voice profile/snippet、不进文件名人物段**；通过门禁的真实姓名**也只写回转写 speaker 字段与 `recording.participants`**，**不建说话人档案、不训练声纹/voice profile、不更新 speaker usage、不建 snippet**（调研共识；用户备注「以后可以做 2（自动也建档/训声纹）」，本轮不做）。**不调用 `apply_speaker_names`**（其 `update_speaker_usage` 依赖请求登录上下文，后台 worker 无请求会报错，且会建档/训声纹）；人工在说话人弹窗改名时才走现有 `update_speakers`/`apply_speaker_names` 完整路径。**已有真实名字的说话人不覆盖**；**只处理一次**（自动人名处理标记/条件，之后人工改名不重跑；重跑不覆盖已处理/已有名字的录音）。
- **AC-6 自动人名的范围与开关**：仅对**管理员账号**（`User.is_admin`）的录音生效；非管理员账号的录音不跑自动人名（原样保留 `SPEAKER_xx`）。只对之后的新录音（AC-7 基准），已有录音不处理。**自动人名同样受总开关 `OSS_AUTO_IMPORT_SCHEDULED` 控制**（关闭时不跑）；未启用过/无基准时间时不处理。LLM 未配置、调用失败、返回解析失败（不是「正常返回但名字为空串」）→ **不改名、保留 `SPEAKER_xx`**（不写占位名；不影响转写完成/摘要，记一条日志）；LLM 正常返回且某些说话人为空串 → 这些说话人用占位名。人工仍可在说话人弹窗改名（现有 `update_speakers`/`auto_identify_speakers` 功能不变）。
- **AC-7 「新录音」判定基准（只对以后）**：自动补摘要与自动人名只处理**功能启用之后**的录音。判定基准：**`SystemSetting` 中记录启用时间戳**（`scheduled_oss_autosummary_since`，在总开关首次开启/首次运行时写入一次 ISO 时间，之后不变）；录音的 `created_at` ≥ 该基准才处理；之前已有的录音（现有 7 条）一律不处理。基准不存在（功能未启用过）→ 不处理任何录音。
- **AC-8 配置与文档**：新增 env：`OSS_AUTO_IMPORT_SCHEDULED`（默认 false）、`OSS_AUTO_IMPORT_SCHEDULED_INTERVAL_SECONDS`（默认 600）、`OSS_AUTO_IMPORT_SCHEDULED_MAX_AGE_HOURS`（默认 24）、`OSS_AUTO_IMPORT_SCHEDULED_MAX_PER_RUN`（默认 5）、`OSS_AUTO_IMPORT_SCHEDULED_MAX_IMPORT_ATTEMPTS`（默认 3）、`OSS_AUTO_IMPORT_SCHEDULED_MAX_SUMMARIES_PER_RUN`（默认 5）、`OSS_AUTO_IMPORT_SCHEDULED_MAX_SUMMARY_ATTEMPTS`（默认 3），全部写入 `config/env.example` 带 `# Default:` 说明，`tests/test_env_config_contract.py` 通过；不新增凭据 env。文档（管理指南）说明定时自动导入/补摘要/自动人名及其开关；公开文档脱敏。
- **AC-9 不回归与红线**：既有 OSS 手动导入、转写/摘要/说话人功能不回归；修改后代码文件物理行数 ≤500、控制流嵌套 ≤3 层（超限须在 02-plan 申请用户批准豁免）；不违反 `docs/devflow/CONSTRAINTS.md` C1/C2（不写真实地址/端口/桶名/密钥/本机路径）；日志不含对象 key、凭据、转写正文、真实姓名等敏感内容（自动人名日志只记数量/结果码）；定时线程与其他后台线程/单实例锁互不干扰。
- **AC-10 测试**：单测覆盖：开关关/开、间隔/上限/重试上限 env 解析、24h 窗口边界（含 modified_recently 跳过后下轮可导入）、失败对象自动重试至 3 次后不再自动试、每轮上限取最旧优先 N、无管理员跳过、并发占位不重复、导入失败隔离、补摘要扫描口径（空摘要/失败占位/转写失败/incognito/已有 summarize job/auto_summarization 关/管理员关/LLM 未配置/非管理员录音/非新录音基准之前/单条 3 次上限后不再补/不重复触发转写后收尾）、自动人名（LLM 给名/正常返回为空占位/真假混合/无 LLM 保留 SPEAKER_xx/失败保留/非管理员跳过/已有真实姓名不覆盖/占位名不进 participants 与文件名/真实姓名进 participants 但不建 speaker 档案不训声纹/门禁：姓名不在转写中出现→占位名、同一名字给两人→占位名/只处理一次/续跑不重复/开关关闭不跑/无基准不跑/无请求上下文 worker 里 LLM 给真名也能完成且不调 update_speaker_usage）、`SystemSetting` 基准时间只在首次写入。真实浏览器不涉及新 UI（无前端改动，仅现有列表显示改名结果）。

## 风险标记

- **数据迁移 / 数据保存**：**是**——自动人名写回转写 JSON 与 `recording.participants`；AC-7 需持久化基准时间（可能新增 SystemSetting 键或表行）；可能新增 `User`/`Recording` 标记字段（如"已自动处理"标记，待 02-plan 定，若加列需迁移）。
- **共享模块**：**是**——`src/config/startup.py`（调度线程 + 单实例锁）、`src/tasks/processing.py`（转写后处理钩子/自动摘要判定）、`src/services/oss_import.py`（自动导入入口/配置）、`src/services/speaker_identification.py`（自动人名调用）、`src/services/speaker_assignment.py`（写回）、`config/env.example`。
- **并发**：**是**——调度线程与手动导入/转写/摘要 job 并发；单实例锁；SQLite 单写锁（自动人名的写回有重试/冲突风险）；补摘要扫描与正在运行的 summarize job。
- **对外接口**：否（无新增 HTTP API；不改 `/admin/oss-import/*` 接口行为）。
- **用户可见文案**：**是**——占位名「发言人N」等；日志/管理文档说明。
- **用户可见 UI**：否（无新增前端界面；说话人名字显示在既有说话人弹窗/详情页，自动写入后可见）。
- **权限**：**是**（仅管理员账号自动人名；自动导入使用第一个管理员 `_admin_user`；需确保非管理员不生效、无越权）。
- **红线**：见 `docs/devflow/CONSTRAINTS.md`（C1/C2）。
- **破坏性删除**：否（不删除源对象、不删除录音；自动人名只改转写 speaker 名与 participants，不删内容）。

## 已确认取舍（CP1 2026-12-29，用户「放行」；后按监工复核补充并用户确认）

1. 档位 standard（design + CP2）。
2. env 与默认值：`OSS_AUTO_IMPORT_SCHEDULED` false、`..._INTERVAL_SECONDS` 600、`..._MAX_AGE_HOURS` 24、`..._MAX_PER_RUN` 5、`..._MAX_IMPORT_ATTEMPTS` 3、`..._MAX_SUMMARIES_PER_RUN` 5、`..._MAX_SUMMARY_ATTEMPTS` 3。
3. 占位名：用户答「A」——占位名「发言人N」（按输出语言取 locale 模板 `transcription.speaker`）**只改转写 `speaker` 字段，不进 participants、不建档案、不进文件名人物段**；人工改为真实姓名后走现有 `update_speakers` 进入 participants/文件名。N 按 SPEAKER_xx 首次出现顺序从 1 递增。
4. AC-7 基准：`SystemSetting` 写启用时间戳（`scheduled_oss_autosummary_since`，首次启用/首次运行时写一次）。
5. 自动人名时机：沿用 `auto_speaker_labelling` 的转写后同步钩子；**不走 `apply_speaker_names`**——自动只改转写 speaker 字段 + 真实姓名写入 participants，不建档/不训声纹/不更新 speaker usage（用户 2026-12-29「先按 1，以后可以做 2 记着」）；加「姓名须在转写中出现且一词一人」门禁（用户确认）；作为独立于 `auto_speaker_labelling` 用户开关的自动处理，受总开关 `OSS_AUTO_IMPORT_SCHEDULED` 控制（02-plan 细化）。
6. 自动补摘要范围：所有满足条件的新录音（含网页上传/OSS 导入），但只对**管理员账号**的录音（与 AC-6 一致）。
7. 失败语义（用户确认）：**占位名兜底只用于「LLM 正常返回但名字为空串」**；LLM 调用失败/未配置/解析失败 → 保留 `SPEAKER_xx` 不改名、不写占位名。
8. 重试上限（用户确认「3次 有限重试」）：补摘要单条最多自动尝试 **3 次**、导入单对象累计自动尝试最多 **3 次**（`attempts` ≥3 不再自动试，留给手动）。
9. 正式环境开启 `OSS_AUTO_IMPORT_SCHEDULED=true` 属运维动作，需用户另行同意（不在本轮实现里自动开启）。

## 02-plan 需核实/细化（design 阶段）

- `queue_auto_summary`（`after_transcription=True` 收尾副作用：完成通知/自动分享/导出/Inquire）对已 COMPLETED 录音补摘要不得重复触发——核实并选定路径。
- 调研结论来自 `research/similar-projects.md`（同类项目：定时扫 OSS/自动转写/说话人命名），作为设计取舍依据。
- 超 500 行文件豁免申请（`src/config/startup.py` 现约 567 行、`src/tasks/processing.py` 约 3539 行；按最小改动：startup 只加线程入口，processing 只加钩子调用）。

## 开发基线

- 分支 `feat/scheduled-oss-autosummary`（从 `master@c89d7fc` 切出）；master 已含 PR #4（summary-prompt-redesign）。
- 工作区注意：历史 CRLF 脏文件（`docs/devflow/delivery-platform-sync/` 5 个）与 `.venv/` 勿提交；`docs/devflow/delivery-upload-status/` 已提交，勿混入本 feature 改动。
- 提交/推送/合并/部署/生产数据改动均需用户明确同意。
