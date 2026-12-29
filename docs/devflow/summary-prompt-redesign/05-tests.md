# 05 测试报告（summary-prompt-redesign）

## 本轮任务与范围
- 任务：**T01 整体回归（light 档唯一票，覆盖 AC-1..7 + AC-6a）** + 同步测试断言与 LLM 消息夹具 + 补 AC-2 回退路径用例
- 票号：T01（普通票，非 TDD；01-spec「改动方案」无 `tdd` 标记）
- 相位：`testing`，`dispatch: {active_role: tester, ticket: T01, round: 0, task: none}`
- 测试口径：**非前端 UI 类**（仅后端提示词常量与提示词构造文案；无布局/样式/组件/前端交互改动，不涉权限/可见性判断、数据保存/缓存合并、写错数据竞态）。摘要正文与分节标题属用户可见文案，实际生成质量需用户人工 E2E 确认（见下）。
- 范围：01-spec 全部 AC（AC-1..7 + AC-6a）；共享模块回归（摘要提示词解析/重生成、incognito、prefix cache、LLM 消息夹具、localization、系统设置）。
- 改动边界：只改测试/夹具——`tests/test_default_summary_prompt.py`、`tests/test_prefix_cache_prompts.py`、`tests/test_transcription_prompts.py`、`tests/fixtures/llm_messages/prefix_cache_layout.json` 与本文件；**未碰任何 `src/` 文件**；未 commit/push/部署/改生产。

## 顶部覆盖摘要

| AC / 红线 / 风险项 | 状态 | 证据指针 |
|---|---|---|
| AC-1 新默认摘要提示词（七节顺序、中文固定标题、英文标题、会议时间来源/未给出时自然翻译说明、不编造、短录音一两句代替七节、内容多不得太短、无字数上限、不写死语言） | **已实证 PASS（提示词文本；CP3 最终复验 53 passed 转绿，见「CP3 最终复验（cp3_verify）」段）**；实际模型产出质量待用户 E2E | `tests/test_default_summary_prompt.py` 8 个断言用例：`test_default_summary_prompt_is_meaningful`、`test_chinese_and_english_headings_are_pinned`、`test_meeting_time_comes_from_context_and_is_never_invented`、`test_only_transcript_facts_are_used`、`test_suggestions_are_advice_not_meeting_facts`、`test_short_recording_allows_one_or_two_sentences`、`test_substantial_meeting_must_not_be_summarized_too_short`、`test_no_word_limit_and_output_language_follows_the_system_or_transcript`；CP3 修订前测试 49 passed，CP3 测试先行 7 红（待②）见 CP3 修复段 |
| AC-2 生效路径一致（init_db 种子、`resolve_summary_prompt_detail` 默认分支、incognito 回退、后台/账户页回退） | **已实证 PASS** | `test_fresh_install_seeds_the_constant`（新库种子 == 常量）；新增 `test_fallback_paths_use_the_constant_when_no_admin_prompt_is_set`（删 `admin_default_summary_prompt` 后：`resolve_summary_prompt_detail` 返回 `(DEFAULT_SUMMARY_PROMPT, 'default')`、`describe_summary_prompt` 的 `default` 选项 == 常量、GET `/account` 页面含常量全文）；`tests/test_incognito_text_paths.py::test_the_summary_is_asked_with_the_users_prompt_else_the_administrators_else_the_shipped_one[None-None-...]`（incognito 回退）PASS；代码引用检索：`src/init_db.py:1329`、`src/services/summary_prompt.py:140,166`、`src/tasks/processing.py:627-628,3452-3453`、`src/api/auth.py:1336-1337` 均引用同一常量 |
| AC-3 测试同步（章节断言、prefix cache、incognito、LLM 消息夹具） | **已实证 PASS** | `test_default_summary_prompt.py` 旧章节断言改为新七节并补规则断言；`test_prefix_cache_prompts.py` 旧系统消息断言改为新中性措辞；`tests/fixtures/llm_messages/prefix_cache_layout.json` 以 `CAPTURE_LLM_MESSAGES=1` 重新生成——结构 diff 仅 4 处摘要相关消息变化（见「夹具变更」）；CP3 最终复验再次重生成（新增 F1 标题规则说明，仍仅 4 处摘要相关、共享前缀字节不变，见「CP3 最终复验（cp3_verify）」段）；全仓 grep 旧措辞（`Identify the key issues` / `Key Issues Discussed` / `Make sure every important nuance` / `generates comprehensive summaries`）在 tests 中只剩已同步项，其余为 01-spec/notes 历史记录或范围外静态前端预览（见 notes） |
| AC-4 语言跟随用户输出语言（`Language Requirement` 保留、不硬编码输出语言、不改语言机制） | **已实证 PASS** | 提示词断言含 `output language required by the system` / `if none is given, use the language of the transcript` 且不含 `Language Requirement`（由既有代码注入）；`test_no_word_limit_and_output_language_follows_the_system_or_transcript` PASS；`test_incognito_text_paths.py::test_the_summary_is_asked_in_the_users_output_language_when_one_is_set[German-True/None-False]` PASS；`test_transcription_prompts.py::test_incognito_summary_keeps_the_upstream_layout`（语言后缀保留）PASS；夹具内 `Language Requirement: ... French` 原样未变 |
| AC-5 优先级与流程不变（标签 > 文件夹 > 用户 > 系统设置 > 代码默认、重新生成流程、无新配置项/env） | **已实证 PASS** | `git diff` 显示 `src/config/prompts.py` 只改常量与注释、`src/transcription_prompts.py` 只改 3 处字符串（无控制流/配置读取变更）；回归 `test_prompt_resolution.py`、`test_regenerate_summary_prompt.py`、`test_summary_prompt_used.py`、`test_prompt_variables_integration.py`、`test_title_prompt.py`、`test_summary_notes.py`、`test_prompt_variables.py` 共 111 passed；`test_folder_settings_off.py`、`test_tag_apply_paths.py`、`test_summary_job_after_transcript.py`、`test_summary_skip_status.py`、`test_empty_summary_reply.py`、`test_events_without_summary.py` 等回归通过（见执行输出） |
| AC-6 不回归（既有测试、行数 ≤500、嵌套 ≤3、C1/C2） | **已实证 PASS（Windows 既有基线失败另列）** | CP3 最终复验：目标 5 文件 53 passed；回归 111 passed；受影响面 319 passed + 1 既有基线失败；admin 面 213 passed + 2 条 HEAD 可复现 Windows 既有基线；既有基线文件 149 passed + 7 既有基线失败；`src/config/prompts.py` 79 行、`src/transcription_prompts.py` 295 行（均 ≤500，无新增控制流）；F5 三文件超 500 行属用户批准豁免（行数见「CP3 最终复验（cp3_verify）」）；红线扫描见下 |
| AC-6a 系统消息措辞中性化（共享前缀未改、摘要后缀/系统消息同步测试与夹具） | **已实证 PASS** | 代码：`src/transcription_prompts.py:221-222`（incognito 系统消息）、`:256`（前缀缓存摘要后缀）、`:276`（非前缀缓存系统消息）三处 `comprehensive` 移除；断言：`test_prefix_cache_prompts.py::test_flag_on_shares_system_and_transcript_prefix`（断言新摘要后缀 + 无 `comprehensive`）、`test_flag_off_keeps_upstream_prompts`（断言新系统消息 + 无 `comprehensive`）、`test_transcription_prompts.py::test_flag_off_keeps_the_upstream_layout`、`test_incognito_summary_keeps_the_upstream_layout`、新增 `test_prefix_cached_summary_suffix_is_neutral_about_length`；共享前缀字节一致测试 `test_title_and_summary_share_system_message_and_prefix`、`test_flag_on_shares_system_and_transcript_prefix`、`test_flag_on_with_summary_timestamps_keeps_shared_prefix`、breakpoints 两例全部 PASS |
| AC-7 正式环境切换与重新生成（运维动作） | **本机未实证（待队长执行时用户同意）** | 01-spec AC-7；本轮按边界不执行任何正式环境动作（不更新运行设置、不改 `.env`、不重生成录音、不触碰 OSS） |
| 红线 C1（凭据/环境标识不进代码/文档/日志/错误/API/夹具） | **已实证 PASS** | 扫描范围覆盖 feature 目录全部文档（`00-requirement.md` / `01-spec.md` / `04-impl/T01-notes.md` / `05-tests.md` / `06-review-fixes.md` / `06-review-logic.json` / `06-review-spec.json` / `STATE.md`，本 L 档无 02/03 目录）+ 相关代码（`src/config/prompts.py`、`src/transcription_prompts.py`）+ 测试/fixture（`test_default_summary_prompt.py`、`test_transcription_prompts.py`、`test_prefix_cache_prompts.py`、`test_llm_messages_unchanged.py`、`tests/fixtures/llm_messages/prefix_cache_layout.json`）：仅既有测试占位 `https://openrouter.example/api/v1`、`@local.test`、`Example Co`、`password='x'`/`"unused"`/`api_key="test-only"`；文档用 `<workspace>` / `<venv-python>` 等占位；未抄录测试输出中的本机临时路径。CP3 最终复验重新扫描（新增 F5 三文件与证据 PNG）见「CP3 最终复验（cp3_verify）」段 |
| 红线 C2（公开仓库文档脱敏） | **已实证 PASS** | 扫描范围同上（feature 目录全部文档）；CP3 最终复验扫描无盘符路径/家目录路径/用户名/真实地址/端口/桶名/密钥模式命中；`00-requirement.md:42` 已为「本地仓库根目录」；详情见「CP3 最终复验（cp3_verify）」段 |
| 风险项：用户可见文案（摘要正文与分节标题） | **提示词文本已实证；实际文案质量待用户 E2E** | 见上方 AC-1/AC-4 用例；实际生成的中文七节是否自然、长度是否合适需用户用录音 2/3 验证（见人工 E2E 清单） |
| 风险项：共享模块 `src/config/prompts.py` | **已实证 PASS** | `DEFAULT_SUMMARY_PROMPT` 全部引用点（init_db / auth / summary_prompt / processing）回归通过；新库种子测试 PASS |

**数据形态覆盖**：本 feature 不涉数据迁移/破坏性删除（01-spec 风险标记「无」），无 schema 变化、无 verify 流程、无断点续跑元数据。实际涉及形态：
- **短录音（极少内容）**：提示词规则已实证（`test_short_recording_allows_one_or_two_sentences`：允许整篇一两句、不凑长度）；真实模型是否遵守 → 未实证，待用户 E2E（录音 3）。
- **内容多的长会议**：提示词规则已实证（`test_substantial_meeting_must_not_be_summarized_too_short`：各节覆盖背景/要点/关键事实数据/结论/下一步/建议、不为简短删内容；`test_no_word_limit_and_output_language_follows_the_system_or_transcript`：无字数上限）；真实模型输出长度是否够 → 未实证，待用户 E2E（录音 2）。
- **有会议时间（OSS 导入，`meeting_date` 来自文件名）vs 无会议时间（手动上传）**：提示词规则已实证（`test_meeting_time_comes_from_context_and_is_never_invented`：取上下文 `Recording date` / `Recording time (local)`，仅日期只写日期，无则写未给出/未指定并接受自然翻译措辞、不编造日期/时间）；写入路径本 feature 未改，实际显示值 → 未实证，待用户 E2E/AC-7。
- **不编造（发言人/决定/负责人/任务/日期）**：提示词规则已实证（`test_only_transcript_facts_are_used`）；实际输出 → 待用户 E2E。
- **排除旧结构 / 命中新结构**：已实证——`test_default_summary_prompt_is_meaningful` 同时断言七个新标题按序命中且旧 `### Minutes` / `Key Issues Discussed` / `responsible party` 不在提示词中。
- **重跑/重新生成摘要**：既有 `test_regenerate_summary_prompt.py`（含未改动提示词时不重复发送、保存目标、取消恢复等）与 `test_summary_prompt_used.py` 全部 PASS；自动摘要流程 `test_summary_job_after_transcript.py`、`test_summary_skip_status.py`、`test_empty_summary_reply.py`、`test_events_without_summary.py` PASS。本 feature 不涉迁移/破坏性删除，故**不适用**回滚/恢复演练。
- **软删行 / 其他租户 / 共享复用记录**：本 feature 不读取/写入新数据；既有共享/标签/文件夹/编辑者视角回归（`test_regenerate_summary_prompt.py`、`test_prompt_resolution.py`、`test_folder_settings_off.py`、`test_tag_apply_paths.py`）PASS，未见回归。
- **未实证类别**：真实 LLM 生成输出（离线单测，无真实模型调用）；正式环境运行配置与录音重生成（AC-7）；OSS 摘要更新。以上由人工 E2E 覆盖。

## 测试口径
- 非前端 UI 类：改动仅为后端提示词文本/系统消息措辞，无布局、样式、组件或前端交互变更；不涉权限/可见性判断、数据保存/载荷/本地缓存合并、写错数据竞态。不新写单元/组件测试以外的 UI 检查，不做浏览器自动化；摘要正文属用户可见文案，按人工 E2E 由用户判断。

## 用例矩阵（AC → 用例 → 结果）

### AC-1 新默认摘要提示词（`tests/test_default_summary_prompt.py`）

| 用例 | 前置/步骤 | 期望 | 结果 |
|---|---|---|---|
| `test_default_summary_prompt_is_meaningful`（改写） | 读取 `DEFAULT_SUMMARY_PROMPT` | 非空字符串；`## Meeting Time / ## Topic / ## Key Points / ## Conclusions / ## Next Steps / ## Suggestions / ## Speakers` 全部存在且按序；旧 `### Minutes`、`Key Issues Discussed`、`responsible party` 不存在 | PASS |
| `test_chinese_and_english_headings_are_pinned`（新增） | 同上 | 含「When the output language is Chinese, use exactly these headings: 会议时间 / 会议主题 / 要点 / 结论 / 下一步 / 建议 / 发言人.」；含其他语言英文标题规则原文 | PASS |
| `test_meeting_time_comes_from_context_and_is_never_invented`（新增） | 同上 | 会议时间取上下文 `recording date and local time`；无会议时间写 not specified 且 `never invent a date` | PASS |
| `test_only_transcript_facts_are_used`（新增） | 同上 | `Use only what the transcript and context say.`；`Never invent details, decisions, owners, tasks or dates.` | PASS |
| `test_short_recording_allows_one_or_two_sentences`（新增） | 同上 | 短录音规则：`keep the whole summary to one or two sentences instead of padding it` | PASS |
| `test_substantial_meeting_must_not_be_summarized_too_short`（新增） | 同上 | `do not make the summary too short`、`do not drop content to keep it brief`，且列出各节细节项（`goals and background`、`key facts/figures/nuances`、`conclusions`、`next steps`、`suggestions`） | PASS |
| `test_no_word_limit_and_output_language_follows_the_system_or_transcript`（新增） | 同上 | 含 `There is no word limit in this prompt`；含 `output language required by the system` 与 `if none is given, use the language of the transcript`；不含 `Language Requirement`（由代码注入） | PASS |

### AC-2 生效路径一致

| 用例 | 前置/步骤 | 期望 | 结果 |
|---|---|---|---|
| `test_fresh_install_seeds_the_constant`（既有） | conftest 已初始化新库 | `SystemSetting.get_setting('admin_default_summary_prompt') == DEFAULT_SUMMARY_PROMPT` | PASS |
| `test_fallback_paths_use_the_constant_when_no_admin_prompt_is_set`（新增） | 临时删除 `admin_default_summary_prompt` 行；建临时用户与录音 | `resolve_summary_prompt_detail(rec) == (DEFAULT_SUMMARY_PROMPT, 'default')`；`describe_summary_prompt` 的 `prompt` 与 `key=='default'` 选项均 == 常量；登录用户 GET `/account` 200 且响应体含常量全文；finally 恢复原设置行并清理临时行 | PASS |
| `test_the_summary_is_asked_with_the_users_prompt_else_the_administrators_else_the_shipped_one`（既有，3 参数） | incognito 摘要，无用户/管理员提示词 | `Summarization Instructions:\n{DEFAULT_SUMMARY_PROMPT}\n` 在 user 消息中，其他候选提示词不在 | PASS ×3 |

### AC-3 测试同步 + AC-6a 系统消息措辞

| 用例（`tests/test_prefix_cache_prompts.py`） | 前置/步骤 | 期望 | 结果 |
|---|---|---|---|
| `test_flag_off_keeps_upstream_prompts`（断言同步） | 关闭前缀缓存，跑标题+摘要两次调用 | 摘要 system 以 `You are an AI assistant that summarizes meeting transcripts. Respond only with the summary in Markdown format.` 开头；summary system 不含 `comprehensive`；标题/摘要 system 不同；上游 user 包装不变 | PASS |
| `test_flag_on_shares_system_and_transcript_prefix`（补断言） | 开启前缀缓存，跑两调用 | 标题/摘要 system 字节一致、共享前缀（含转写）字节一致；摘要后缀含 `Task: produce a Markdown summary of the transcript above following the Summarization Instructions exactly.`；摘要 user 不含 `comprehensive` | PASS |
| `test_flag_on_with_summary_timestamps_keeps_shared_prefix`（既有） | 前缀缓存开 + 时间戳开 | 共享前缀字节一致且含 `[00:00:00]` / `[00:01:05]` | PASS |
| `test_breakpoints_split_shared_prefix_into_marked_part`（既有） | 前缀缓存开、breakpoints 开/关对比 | 共享前缀首段带 `cache_control`，两调用首段一致，拼接文本与无 breakpoints 相同 | PASS |
| `test_breakpoints_without_prefix_layout_change_nothing`（既有） | 仅 breakpoints 开 | 与上游字符串提示词一致 | PASS |
| `test_breakpoint_request_body_through_openai_sdk`（既有） | OpenAI SDK MockTransport | 请求体 text parts 原样发送 | PASS |

| 用例（`tests/test_transcription_prompts.py`） | 前置/步骤 | 期望 | 结果 |
|---|---|---|---|
| `test_title_and_summary_share_system_message_and_prefix`（既有） | 前缀缓存开，纯函数 | 标题/摘要 system == `SHARED_LLM_SYSTEM_MSG`；共享前缀 == `shared_user_prefix` | PASS |
| `test_task_specific_content_stays_after_the_transcript_block`（既有） | 同上 | 任务内容在转写块之后 | PASS |
| `test_flag_off_keeps_the_upstream_layout`（补断言） | 前缀缓存关 | 摘要 system 含 `You are an AI assistant that summarizes meeting transcripts.` 且不含 `comprehensive`；上游包装不变 | PASS |
| `test_incognito_summary_keeps_the_upstream_layout`（补断言） | incognito 摘要构造 | system 以新中性措辞开头且不含 `comprehensive`；Markdown 要求、语言后缀保留 | PASS |
| `test_prefix_cached_summary_suffix_is_neutral_about_length`（新增） | 前缀缓存开摘要构造 | 后缀为新中性文案且不含 `comprehensive` | PASS |
| 其余 6 个纯函数用例（build_user_content、transcript_prompt 前缀/布局/要求 system/breakpoints） | 既有 | 全部通过 | PASS |

| 用例（`tests/test_llm_messages_unchanged.py` + 夹具） | 前置/步骤 | 期望 | 结果 |
|---|---|---|---|
| 夹具重新生成（`CAPTURE_LLM_MESSAGES=1`） | 跑捕获写回 `prefix_cache_layout.json` | 写出成功（`1 passed, 1 skipped`，skip 原因 `fixture written`） | PASS |
| 夹具结构 diff（vs HEAD） | 对比重生成前后 JSON | 仅 4 处摘要相关变化：`off/summary[0]`、`breakpoints_without_prefix_cache/summary[0]`（新系统消息）；`prefix_cache/summary[1]`、`prefix_cache_with_breakpoints/summary[1]/content[1]/text`（新摘要后缀）；标题/翻译/说话人识别/共享前缀全部未变（`git diff --numstat`: 4 insertions, 4 deletions） | PASS |
| `test_llm_messages_are_identical_to_the_capture_from_master` | 正常模式跑 4 种 flag 组合 | 与夹具逐字节一致 | PASS |
| `test_the_capture_covers_both_layouts` | 夹具自检 | 不同模式按预期有差异，`breakpoints_without_prefix_cache == off` | PASS |

### AC-4 / AC-5 语言与流程

| 用例 | 结果 |
|---|---|
| `test_incognito_text_paths.py` 全部（含输出语言 German/无语言、提示词优先级、长度限制、无模型/空回复/失败/超预算、标题、转写） | PASS |
| `test_prompt_resolution.py`（标签/文件夹/用户/管理员/默认优先级与可见性） | PASS |
| `test_regenerate_summary_prompt.py`（重新生成弹窗提示词解析/保存/编辑器视角/路由权限/未改动不重复） | PASS |
| `test_summary_prompt_used.py`、`test_prompt_variables.py`、`test_prompt_variables_integration.py`、`test_title_prompt.py`、`test_summary_notes.py` | PASS |
| `test_folder_settings_off.py`、`test_tag_apply_paths.py`、`test_summary_job_after_transcript.py`、`test_summary_skip_status.py`、`test_empty_summary_reply.py`、`test_events_without_summary.py` | PASS |
| `test_system_settings_owner.py`、`test_config_authz.py`、`test_admin_hotwords_and_bugfixes.py`、`test_incognito_log_privacy.py`、`test_local_dates_in_text.py`、`test_gap_system_settings.py` | PASS |
| `test_localization.py` | 319 passed + 1 既有基线失败（`test_no_local_file_size_formatter`，见下） |

### AC-6 约束与红线

| 检查项 | 证据 | 结果 |
|---|---|---|
| 修改文件物理行数 ≤500 | `src/config/prompts.py` 72 行；`src/transcription_prompts.py` 280 行 | PASS |
| 控制流嵌套 ≤3 | 两文件 diff 仅为注释/字符串字面量，无新增分支/循环/嵌套；`src/config/prompts.py` 无常量外控制流 | PASS |
| 不引入新配置项/env | `git diff -- src/` 无新增 env/配置读取；仅 `DEFAULT_SUMMARY_PROMPT` 文本 + 3 处系统消息/后缀字符串 | PASS |
| 红线 C1/C2 | 见顶部覆盖摘要扫描结论；本文件与改动均无真实环境标识/本机路径 | PASS |

### 既有 Windows 基线失败（与本 feature 无关）

| 用例 | 失败摘要 | 判定 |
|---|---|---|
| `tests/test_localization.py::test_no_local_file_size_formatter` | `AssertionError: ... src\api\api_v1.py:100`（`API_SIZE_FORMATTERS` 用正斜杠，Windows `os.path.relpath` 产出反斜杠，既有基线） | 既有基线（delivery-platform-sync 05-tests 已多次记录同一失败） |
| `tests/test_secret_env.py::test_the_secrets_read_at_import_time_come_from_their_files` | 子进程导入 `src.app` 时 `ModuleNotFoundError: No module named 'fcntl'`（主进程 shim 不进入子进程，Windows 环境） | 既有基线 |
| `tests/test_secret_env.py::test_the_entrypoint_creates_the_admin_with_a_password_file_too[extra0-True]` | 子进程/入口脚本环境问题（同既有基线） | 既有基线 |
| `tests/test_secret_env.py::test_the_entrypoint_creates_the_admin_with_a_password_file_too[extra1-True]` | 同上 | 既有基线 |
| `tests/test_secret_env.py::test_the_entrypoint_creates_the_admin_with_a_password_file_too[extra2-False]` | 同上 | 既有基线 |
| `tests/test_secret_env.py::test_a_real_start_with_a_missing_key_file_exits_without_a_traceback` | 子进程 `import src.app` 无 `fcntl`（同既有基线） | 既有基线 |
| `tests/test_cov_recordings_read.py::test_audio_local_send_file` | `PermissionError: [WinError 32]` 临时音频文件被占用（Windows 文件锁） | 既有基线 |
| `tests/test_cov_recordings_read.py::test_audio_download_secure_filename` | `PermissionError: [WinError 32]` 临时音频文件被占用（Windows 文件锁） | 既有基线 |

## 执行命令与关键输出（实际执行原文摘要）

环境：Windows 11 + Git Bash；`<workspace>` = 当前仓库工作区（分支 `feat/summary-prompt-redesign`，未提交）；`<venv-python>` = 工作区 `.venv` Python 3.12.8（pytest 9.2.0）。所有 pytest 经**仓库外内存 POSIX shim**（不落盘、不改 `conftest.py`/`pytest.ini`）注入 `fcntl.flock`/`os.geteuid`/`os.O_NOFOLLOW` 后调用 `pytest.main`；命令环境 `PYTHONUTF8=1 PYTHONIOENCODING=utf-8`。

### 1. 夹具重新生成（`tests/fixtures/llm_messages/prefix_cache_layout.json`）

```
$ CAPTURE_LLM_MESSAGES=1 <venv-python> -c "<内存 shim; pytest.main(['tests/test_llm_messages_unchanged.py', '-q', '--tb=short', '-p', 'no:warnings', '-rs'])"
s.                                                                       [100%]
SKIPPED [1] tests\test_llm_messages_unchanged.py:202: fixture written
1 passed, 1 skipped in 7.03s
PYTEST_RC= 0
```

夹具结构 diff（对比 HEAD，只列变化路径）：
```
CHANGED /breakpoints_without_prefix_cache/summary[0]/content   # 系统消息：generates comprehensive summaries → summarizes meeting transcripts
CHANGED /off/summary[0]/content                                # 同上
CHANGED /prefix_cache/summary[1]/content                       # 摘要后缀：produce a comprehensive Markdown summary... → produce a Markdown summary ... following the Summarization Instructions exactly...
CHANGED /prefix_cache_with_breakpoints/summary[1]/content[1]/text  # 同上
（其余 title / translation_segments / translation_plain_text / speaker_identification_* 全部未变）
$ git diff --numstat -- tests/fixtures/llm_messages/prefix_cache_layout.json
4	4	tests/fixtures/llm_messages/prefix_cache_layout.json
```

### 2. 目标 5 文件（最终一次，含新增 AC-2 用例与 AC-4 断言）

```
$ <venv-python> -c "<内存 shim; pytest.main([
    'tests/test_default_summary_prompt.py',
    'tests/test_prefix_cache_prompts.py',
    'tests/test_incognito_text_paths.py',
    'tests/test_transcription_prompts.py',
    'tests/test_llm_messages_unchanged.py',
    '-q', '--tb=short', '-p', 'no:warnings'])"
.................................................                        [100%]
49 passed in 8.12s
PYTEST_RC= 0
```

### 3. 摘要提示词解析 / 重生成回归（7 文件）

```
$ <venv-python> -c "<内存 shim; pytest.main([
    'tests/test_summary_prompt_used.py',
    'tests/test_regenerate_summary_prompt.py',
    'tests/test_prompt_resolution.py',
    'tests/test_prompt_variables.py',
    'tests/test_prompt_variables_integration.py',
    'tests/test_title_prompt.py',
    'tests/test_summary_notes.py',
    '-q', '--tb=short', '-p', 'no:warnings'])"
........................................................................ [ 64%]
.......................................                                  [100%]
111 passed in 11.52s
PYTEST_RC= 0
```

### 4. 受影响面回归（13 文件，含既有基线）

```
$ <venv-python> -c "<内存 shim; pytest.main([
    'tests/test_localization.py',
    'tests/test_system_settings_owner.py',
    'tests/test_config_authz.py',
    'tests/test_admin_hotwords_and_bugfixes.py',
    'tests/test_folder_settings_off.py',
    'tests/test_incognito_log_privacy.py',
    'tests/test_local_dates_in_text.py',
    'tests/test_tag_apply_paths.py',
    'tests/test_summary_job_after_transcript.py',
    'tests/test_summary_skip_status.py',
    'tests/test_empty_summary_reply.py',
    'tests/test_events_without_summary.py',
    'tests/test_gap_system_settings.py',
    '-q', '--tb=short', '-p', 'no:warnings'])"
.................................................................F...... [ 22%]
........................................................................ [ 45%]
........................................................................ [ 67%]
........................................................................ [ 90%]
................................                                         [100%]
=================================== FAILURES ===================================
______________________ test_no_local_file_size_formatter ______________________
tests\test_localization.py:412: in test_no_local_file_size_formatter
    assert not offenders, (
E   AssertionError: file sizes formatted outside i18n.formatFileSize / format_file_size:
E       src\api\api_v1.py:100
E   assert not ['src\\api\\api_v1.py:100']
FAILED tests/test_localization.py::test_no_local_file_size_formatter - Assert...
1 failed, 319 passed in 40.26s
PYTEST_RC= 1
```
判定：唯一失败为既有 Windows 基线（见上表），与本 feature 无关。

### 5. 既有基线确认（`test_secret_env` + `test_cov_recordings_read`）

```
$ <venv-python> -c "<内存 shim; pytest.main(['tests/test_secret_env.py', 'tests/test_cov_recordings_read.py', '-q', '--tb=line', '-p', 'no:warnings'])"
...（失败摘要：子进程无 fcntl / bash 条目环境；Windows WinError 32 临时音频文件占用）
FAILED tests/test_secret_env.py::test_the_secrets_read_at_import_time_come_from_their_files
FAILED tests/test_secret_env.py::test_the_entrypoint_creates_the_admin_with_a_password_file_too[extra0-True]
FAILED tests/test_secret_env.py::test_the_entrypoint_creates_the_admin_with_a_password_file_too[extra1-True]
FAILED tests/test_secret_env.py::test_the_entrypoint_creates_the_admin_with_a_password_file_too[extra2-False]
FAILED tests/test_secret_env.py::test_a_real_start_with_a_missing_key_file_exits_without_a_traceback
FAILED tests/test_cov_recordings_read.py::test_audio_local_send_file - Permis...
FAILED tests/test_cov_recordings_read.py::test_audio_download_secure_filename
7 failed, 149 passed in 21.05s
PYTEST_RC= 1
```
判定：7 条均为任务说明与历史 05-tests 已记录的 Windows 既有基线，与本 feature 无关。

### 6. 改动文件与行数事实

```
$ git diff --stat -- src/ tests/
 src/config/prompts.py                              |  44 +++++--
 src/transcription_prompts.py                       |  12 +-
 .../fixtures/llm_messages/prefix_cache_layout.json |   8 +-
 tests/test_default_summary_prompt.py               | 135 ++++++++++++++++++++-
 tests/test_prefix_cache_prompts.py                 |  12 +-
 tests/test_transcription_prompts.py                |  18 +++
$ wc -l src/config/prompts.py src/transcription_prompts.py tests/test_default_summary_prompt.py \
        tests/test_prefix_cache_prompts.py tests/test_transcription_prompts.py
   72 src/config/prompts.py
  280 src/transcription_prompts.py
  166 tests/test_default_summary_prompt.py
  299 tests/test_prefix_cache_prompts.py
  159 tests/test_transcription_prompts.py
```
（未提交；工作区另有队长维护的 QUEUE/STATE 与 delivery-platform-sync 5 个换行符差异文件、`.venv/`，本轮均未触碰。）

### 7. 旧措辞全仓 grep（同步核对）

`grep -rn "comprehensive summaries\|Identify the key issues\|Key Issues Discussed\|Make sure every important nuance\|produce a comprehensive Markdown summary"`：
- tests 中仅剩已同步的 `test_default_summary_prompt.py`（旧章节**排除**断言）、`test_prefix_cache_prompts.py`（`comprehensive not in` 断言）、重写后的夹具（无旧措辞）；
- 其它命中为 `docs/devflow/summary-prompt-redesign/` 历史记录、以及**范围外静态前端预览文案**（见 notes 第 1 条）。

## FAIL 记录
- 本轮**无新增 FAIL**（所有非基线用例 PASS）。
- 既有基线失败 8 条（`test_localization::test_no_local_file_size_formatter` 1 条、`test_secret_env` 5 条、`test_cov_recordings_read` 音频 2 条），均与改动无关，证据见上。

## CP3 修复段（cp3_test_double_fix）

- 任务：`dispatch: {active_role: tester, ticket: T01, round: 1, task: cp3_test_double_fix}`（`fix_round=1`，`fix_owner=both` 的先行测试侧）
- 任务正本：`docs/devflow/summary-prompt-redesign/06-review-fixes.md`（F1–F7 修复清单与修复说明）
- 范围：只改测试断言与夹具计划；**未改任何生产文件**（`src/**`）、未改 `templates/**`/`static/**`、未碰 STATE/QUEUE 与无关脏文件、未 commit/push/部署/改生产
- 测试口径：非前端 UI 类（同 05-tests 顶部口径；本轮为后端提示词常量与提示词构造文案的测试断言同步）

### 本轮改动（测试侧先行）

| 文件 | 改动 | 对应 |
|---|---|---|
| `tests/test_default_summary_prompt.py` | F7：AC-2 用例改为先 `assert saved is not None`，快照 `saved_value = saved.value`、`saved_type = saved.setting_type` 到局部变量，`finally` 用快照恢复（不再访问已删除 ORM 对象的 `saved.value`） | F7 |
| `tests/test_default_summary_prompt.py` | 开头/标题断言：中文标题列表 + 任意其他语言英文标题列表 + 正文跟随输出语言/转写语言；并断言不再出现「Write the headings and content in the output language」（F1 标题冲突） | F1 |
| `tests/test_default_summary_prompt.py` | Meeting Time 断言：`Recording date` / `Recording time (local)` 字段（`Current date` 若提及只能是否定语境）、仅日期时只写日期、两者都没有时写未给出/未指定、不编造日期或时间 | F2 |
| `tests/test_default_summary_prompt.py` | 新增 Suggestions 断言：基于讨论给建议、不得写成会议事实/决议、无用内容时一行说明未提及 | F3 |
| `tests/test_default_summary_prompt.py` | 短录音断言：用一两句代替七个分节、不写分节标题、不凑内容（padding）；开头允许短录音例外 | F4 |
| `tests/test_default_summary_prompt.py` | 其余断言改稳健签名：只要求「只用转写与上下文」「不编造 details/decisions/owners/tasks/dates」「内容多不得写太短 + 各节细节项」「无字数上限 + 输出语言跟随系统/转写」，避免对整段逐字脆弱比对（接受自然翻译措辞） | F1–F4 |
| `tests/test_transcription_prompts.py` | 新增 3 条：`build_summary_prompt`（前缀缓存开/关）、`build_incognito_summary_prompt` 在指定输出语言（French）时，语言指令必须注明分节标题按提示词标题规则固定、不随输出语言翻译（签名匹配多种合法措辞）；同时把 incognito 既有布局断言从 `.endswith(...)` 放宽为 `in`，以允许语言指令追加标题说明 | F1 |
| `tests/fixtures/llm_messages/prefix_cache_layout.json` | **本轮未改**（② 尚未改生产代码）；② 改完 Language Requirement 后需由 ③ `cp3_verify` 以 `CAPTURE_LLM_MESSAGES=1` 重生成并核对仅摘要相关消息变化、共享前缀字节不变 | AC-3 / F1 |

### 修前红（② 实现前，测试先行）

执行：`<venv-python>`（`.venv` Python 3.12）+ 仓库外内存 POSIX shim（`fcntl.flock` / `os.geteuid` / `os.O_NOFOLLOW`，不落盘、不改 conftest/pytest.ini），`PYTHONUTF8=1`，`pytest.main([...])`。

```
$ <venv-python> -c "<内存 shim; pytest.main([
    'tests/test_default_summary_prompt.py',
    'tests/test_prefix_cache_prompts.py',
    'tests/test_incognito_text_paths.py',
    'tests/test_transcription_prompts.py',
    'tests/test_llm_messages_unchanged.py',
    '-q', '--tb=line', '-p', 'no:warnings'])"
7 failed, 46 passed in 8.20s
PYTEST_RC= 1
```

失败项（均为「修订后的期望未满足」，非环境问题）：

| 失败用例 | 预期失败原因（关键断言与实际） |
|---|---|
| `tests/test_default_summary_prompt.py::test_chinese_and_english_headings_are_pinned` | `AssertionError: headings must follow the fixed rule, not the arbitrary output language`——当前提示词仍含 `Write the headings and content in the output language ...`（F1） |
| `tests/test_default_summary_prompt.py::test_meeting_time_comes_from_context_and_is_never_invented` | `AssertionError: Meeting Time must reference the context's Recording date field`——当前 Meeting Time 未写 `Recording date` / `Recording time (local)` 字段与仅日期规则（F2） |
| `tests/test_default_summary_prompt.py::test_suggestions_are_advice_not_meeting_facts` | `AssertionError: suggestions must not be presented as meeting facts or decisions`——当前 Suggestions 仅一句「based on the discussion」，缺「非事实/决议」与空内容一行说明（F3） |
| `tests/test_default_summary_prompt.py::test_short_recording_allows_one_or_two_sentences` | `AssertionError: short-recording rule must replace the seven sections`——当前短录音规则仍是「keep the whole summary to one or two sentences instead of padding it」，未说明代替七节/不写分节标题、开头未允许例外（F4） |
| `tests/test_transcription_prompts.py::test_prefix_cached_language_requirement_keeps_headings_fixed` | `AssertionError: the output-language instruction must mention the section headings`——前缀缓存开时 Language Requirement 未注明标题固定不翻译（F1） |
| `tests/test_transcription_prompts.py::test_upstream_language_requirement_keeps_headings_fixed` | 同上——前缀缓存关时 Language Requirement 未注明标题固定不翻译（F1） |
| `tests/test_transcription_prompts.py::test_incognito_language_directive_keeps_headings_fixed` | 同上——incognito 语言指令未注明标题固定不翻译（F1） |

其余 46 项通过，包括：
- `test_fallback_paths_use_the_constant_when_no_admin_prompt_is_set`（F7 修改后通过，临时删除/恢复 `admin_default_summary_prompt` 行正常）；
- `test_default_summary_prompt_is_meaningful`、`test_only_transcript_facts_are_used`、`test_substantial_meeting_must_not_be_summarized_too_short`、`test_no_word_limit_and_output_language_follows_the_system_or_transcript`、`test_fresh_install_seeds_the_constant`；
- `test_prefix_cache_prompts.py` 全部（当前生产代码的共享前缀/系统消息措辞未变）；
- `test_incognito_text_paths.py` 全部；
- `test_transcription_prompts.py` 其余 11 项；
- `test_llm_messages_unchanged.py` 2 项（当前 fixture 与当前生产一致）。

### 待 ② 实现项（cp3_fix）

1. **F1**：`src/config/prompts.py::DEFAULT_SUMMARY_PROMPT` 开头改为「正文用系统输出语言（无则跟随转写语言）；标题按规则固定——中文输出用『会议时间 / 会议主题 / 要点 / 结论 / 下一步 / 建议 / 发言人』，其他语言用英文标题 Meeting Time / Topic / Key Points / Conclusions / Next Steps / Suggestions / Speakers」，去掉「headings and content in the output language」这类会翻译标题的表述；`build_summary_prompt`（前缀缓存开/关两个分支）与 `build_incognito_summary_prompt` 的语言指令注明分节标题按提示词规则固定、不翻译。
2. **F2**：Meeting Time 段改用上下文 `Recording date` / `Recording time (local)` 字段（不是 `Current date`）；只有日期时只写日期不写时间；两者都没有时写会议时间未给出/未指定；不得编造日期或时间。
3. **F3**：Suggestions 段改为基于讨论给建议、明确不得写成会议事实/决议；无内容可建议时一行说明未提及。
4. **F4**：短录音规则改为用一两句代替七个分节（不写分节标题、不凑内容）；开头允许短录音例外（按顺序使用这些分节，除非录音很短）。
5. **同步文档/注释**：`src/config/prompts.py` 注释、`01-spec.md` 的 AC-1/AC-4/「新提示词草案」按 `06-review-fixes.md` 同步（提示词保持英文正文）。
6. **F5**：`static/js/admin/main.js` 的 `originalDefaultPrompt`/`resetDefaultPrompt` 与 `templates/admin.html` 预览回退改为取服务端新默认（`admin_default_summary_prompt`/已注入常量），不再有旧 comprehensive 模板（不在本组后端单测覆盖内；由 ② 实现，③ cp3_verify 复核）。
7. **F6**：00-requirement.md:42 已由队长脱敏；05-tests 红线扫描口径与本次结果已补入本段。

### 待 ③ cp3_verify 复跑/收尾项（② 完成后）

- 以 `CAPTURE_LLM_MESSAGES=1` 重生成 `tests/fixtures/llm_messages/prefix_cache_layout.json`（② 改了 Language Requirement 后，French 输出的摘要系统/后缀消息预期变化；标题/翻译/说话人识别及共享前缀必须字节不变），并复查 `test_llm_messages_unchanged.py`、`test_the_capture_covers_both_layouts`。
- 重跑目标 5 文件（本段 7 条红用例转绿）与摘要提示词解析/重生成/受影响面回归；确认无新增失败（Windows 既有基线除外）。
- 核对 F5 页面行为（管理后台默认提示词文本域/重置/预览回退取新默认）与 `src/config/prompts.py`、`src/transcription_prompts.py` 行数 ≤500、控制流嵌套 ≤3；最终复验结论写入本文件。

### 红线扫描（F6，本轮重新执行）

- **扫描范围**：`docs/devflow/summary-prompt-redesign/` 全部文档（`00-requirement.md`、`01-spec.md`、`04-impl/T01-notes.md`、`05-tests.md`、`06-review-fixes.md`、`06-review-logic.json`、`06-review-spec.json`、`STATE.md`；本 L 档无 02/03 目录）+ 代码（`src/config/prompts.py`、`src/transcription_prompts.py`）+ 测试/fixture（`tests/test_default_summary_prompt.py`、`tests/test_transcription_prompts.py`、`tests/test_prefix_cache_prompts.py`、`tests/test_llm_messages_unchanged.py`、`tests/fixtures/llm_messages/prefix_cache_layout.json`）。
- **扫描模式**：盘符路径（`<盘符>:\`/`<盘符>:/`）、家目录路径（`/Users/`、`/home/`）、用户名（含本机用户/仓库账号字样）、URL、IPv4/localhost、端口（URL/localhost 端口、`port=`）、桶名/云端点（`oss-`、`s3://`、`gs://`、`bucket`、`aliyuncs`、`amazonaws`、`myhuaweicloud`）、密钥模式（`sk-`/`AKIA`/`LTAI`/`ghp_`/`AIza`/私钥头）、凭据赋值、邮箱。
- **结果：PASS（无红线命中）**
  - 盘符/家目录路径：文档 0 命中（`00-requirement.md:42` 已是「本地仓库根目录」；`05-tests.md` 与 `06-review-logic.json` 中仅出现代码字符串里的 `\n` 等转义与行号 `:1662`，非路径/端口）；代码与测试中无本机绝对路径。
  - 用户名/邮箱：文档/代码/测试无本机用户名；邮箱仅既有测试占位 `prefix_cache_test@local.test`（`tests/test_prefix_cache_prompts.py:45`）与 `*@local.test` 占位。
  - URL/IP/端口：仅既有测试占位 `https://openrouter.example/api/v1`（`tests/test_prefix_cache_prompts.py:290` 与本文件 C1 行说明）；无 IP、无 localhost、无端口、无桶名/云端点、无密钥模式命中。
  - 凭据赋值仅占位：`password='x'`、`user.password = "unused"`、`api_key="test-only"`。
- 说明：文档中的日期/时间（如 OSS 文件名示例）非 C1/C2 所列禁用标识；扫描输出未抄录任何本机临时路径。

## 人工 E2E 清单（用户/队长执行；AC-7 另需用户明确同意）
1. **长会议（录音 2）**：用新默认提示词重新生成后，检查输出按顺序为七节（中文输出时标题固定为「会议时间 / 会议主题 / 要点 / 结论 / 下一步 / 建议 / 发言人」）；内容多时要点/结论/下一步/建议足够详细（覆盖背景目标、每个要点关键事实数据），不是过度简短；未因长度被截断导致摘要失败（确认 `SUMMARY_MAX_TOKENS=32000` 已生效（容器级环境变量改后重建生效））。
2. **短录音（录音 3）**：输出允许整篇一句话或两句带过，不硬凑成长篇/编造内容。
3. **会议时间**：OSS 导入录音（录音 3）显示其 `meeting_date`（来自 OSS 文件名日期的北京时间 `<YYYY-MM-DD HH:MM>`，此处不写具体值）；手动上传且无会议时间的录音（录音 2）显示会议时间未给出/未注明（接受自然翻译措辞，不要求字面量「未注明」），不拿上传/创建时间冒充。
4. **不编造**：发言人来自转写中的真实标签/姓名；无凭空的人名、负责人、任务、日期。
5. **语言**：用户配置了输出语言时整篇（含中文固定标题规则/相应语言标题）跟随该语言；未配置时跟随转写语言。
6. **运行中设置更新（AC-7）**：正式环境 `system_setting.admin_default_summary_prompt` 已显式更新为新提示词（已有库 `init_db` 不会自动更新）；`SUMMARY_MAX_TOKENS` 设为 32000（容器级环境变量改后重建生效）。重生成前保留旧摘要文本给用户确认。
7. **OSS 摘要更新（AC-7）**：录音 2 重生成后，用户在页面再点一次录音 2 的纸飞机，确认 OSS 上摘要 md 内容变为新摘要；不动其他录音/OSS 文件。
8. **后台/账户页**：账户页「默认提示词」显示新七节提示词（回退值来自常量，本轮单测已断言 `/account` 页面含常量全文；实际页面视觉效果可由用户顺带确认）。

## notes（给队长/用户）
1. **范围外旧静态文案残留（非本票缺陷，供参考）**：`templates/admin.html`（系统消息预览）、`static/js/account/main.js`（系统消息预览）、`static/js/admin/main.js`（仪表盘默认摘要提示词示例仍含旧 `Key Issues Discussed` 结构）仍是旧措辞。01-spec「改动方案 / 不改的内容」明确本票不改这些模板/前端说明文字，因此未动；若用户看到后台/账户页的说明示例仍是旧结构，属展示文案未同步，可另开票处理（不影响实际发给模型的新默认提示词与系统消息）。
2. **AC-7 未执行**：本机未做任何正式环境动作（未更新运行设置、未改 `.env`、未重生成录音、未触碰 OSS）。待 CP3 后由队长按 01-spec AC-7 执行前再次取得用户明确同意；重生成前保留旧摘要、OSS 摘要需用户再点录音 2 纸飞机。
3. **新增 AC-2 用例说明**：`test_fallback_paths_use_the_constant_when_no_admin_prompt_is_set` 会临时删除 `admin_default_summary_prompt` 行并在 `finally` 恢复原值、清理临时用户/录音；单独运行与合并运行均通过（9 passed / 49 passed）。
4. **夹具更新方式**：按 `tests/test_llm_messages_unchanged.py` 文件头说明以 `CAPTURE_LLM_MESSAGES=1` 重写；结构 diff 仅 4 处摘要相关消息（新系统消息 + 新摘要后缀），标题、翻译、说话人识别、共享前缀字节未变。未手改夹具内容。
5. **Windows 既有基线**：`test_localization::test_no_local_file_size_formatter`、`test_secret_env` 5 条、`test_cov_recordings_read` 音频 2 条，与任务说明及历史 05-tests 记录一致；未改 `conftest.py`/`pytest.ini`，pytest 经仓库外内存 shim 运行。
6. **无 commit/push/部署**；未触碰 `src/`、`QUEUE.md`、`STATE.md`、`docs/devflow/delivery-platform-sync/` 下既有未提交文件与 `.venv/`。
7. **CP3 修复段（cp3_test_double_fix）已先行完成测试侧**：只改 `tests/test_default_summary_prompt.py`、`tests/test_transcription_prompts.py` 与本文件；未改生产代码与 fixture。目标 5 文件当前 `7 failed, 46 passed`（7 条均为修订后期望未满足，见 CP3 修复段）；待 ② cp3_fix 实现 F1–F5 后，由 ③ cp3_verify 重生成 `tests/fixtures/llm_messages/prefix_cache_layout.json`（Language Requirement 变化影响 French 摘要消息；共享前缀须字节不变）并复跑目标 5 文件与受影响面回归。因为 ② 尚未改生产，当前 fixture 未重生成、`test_llm_messages_unchanged.py` 暂时保持通过（② 改完未重生成 fixture 前该项预期红，属计划内中间态）。

## CP3 最终复验（cp3_verify）

- 任务：`dispatch: {active_role: tester, ticket: T01, round: 1, task: cp3_verify}`（`fix_round=1`；本段为 CP3 闭环最终复验结论）
- 任务正本：`06-review-fixes.md`（F1–F7、F5 用户批准的代码约束豁免、豁免/已知残留）
- 范围：重生成 `tests/fixtures/llm_messages/prefix_cache_layout.json`；复跑目标 5 文件；F5 静态+行为+真实浏览器复核；回归（摘要解析/重生成 7 文件、受影响面 13 文件、admin 面 3 文件、既有基线 2 文件）；F6 红线扫描；豁免行数记录；人工 E2E 清单更新。
- 本次改动边界：只重生成 `tests/fixtures/llm_messages/prefix_cache_layout.json`、新增本段与 2 张截图证据（`05-evidence/`）；**未改任何实现文件**（`src/**`、`static/**`、`templates/**` 的改动均为 ② 本轮 CP3 修复）；未改其它测试文件；未 commit/push/部署/改生产数据库/碰 OSS；未动 `STATE.md`/`QUEUE.md`/`docs/devflow/delivery-platform-sync/*`/`.venv/`。
- 测试口径：非前端 UI 类（F5 为管理后台「默认提示词」取值数据绑定小改：bootstrap 注入新默认、空值回退、重置与预览回退；无布局/样式/交互结构变更，不涉权限/可见性判断、数据保存载荷、本地缓存合并或写错数据竞态；按静态检查 + 服务端渲染 + 隔离环境行为校验 + 真实浏览器核对验收；页面视觉仍可由用户人工 E2E 确认）。

### 覆盖摘要（F1–F7 与未覆盖项）

| 项 | 状态 | 证据指针 |
|---|---|---|
| **F1** 分节标题固定规则（中文/英文，不翻译）+ 3 处语言指令注明标题不翻译 | **已实证 PASS** | `src/config/prompts.py:28-30`（正文跟随输出语言/转写语言；标题按规则固定）；`src/transcription_prompts.py:42-46` `_HEADING_RULE_NOTE`，用于 `:216`（incognito）、`:270`（前缀缓存摘要后缀）、`:281`（非前缀缓存 system）；用例 `test_chinese_and_english_headings_are_pinned`、`test_prefix_cached_language_requirement_keeps_headings_fixed`、`test_upstream_language_requirement_keeps_headings_fixed`、`test_incognito_language_directive_keeps_headings_fixed` PASS；fixture 中 French 语言指令已含该说明（见「1. fixture」） |
| **F2** 会议时间取上下文 `Recording date` / `Recording time (local)`（非 `Current date`）、仅日期只写日期、都无写未给出/未指定、不编造 | **已实证 PASS** | `src/config/prompts.py:32-33`；用例 `test_meeting_time_comes_from_context_and_is_never_invented` PASS |
| **F3** Suggestions 为基于讨论的建议、不得写成会议事实/决议、无依据一行说明 | **已实证 PASS** | `src/config/prompts.py:47-48`；用例 `test_suggestions_are_advice_not_meeting_facts` PASS |
| **F4** 短录音一两句代替七个分节、不写分节标题、不凑内容；开头允许短录音例外 | **已实证 PASS** | `src/config/prompts.py:28`（开头例外）、`:55`（Rules 短录音代替七节）；用例 `test_short_recording_allows_one_or_two_sentences` PASS |
| **F5** 管理后台默认提示词：bootstrap 注入新默认、空值回退新默认、重置/预览回退新默认、保存覆盖值保留、旧硬编码模板移除 | **已实证 PASS** | 静态：`src/api/admin.py:83,91`、`templates/admin.html:76`、`static/js/admin/main.js:1396,2947,3053`、`templates/admin.html:1939`；旧模板字符串在 3 文件 0 命中；`node --check` / `py_compile` OK。行为（隔离临时 SQLite）：12/12 检查 OK。真实浏览器（Playwright Chromium，真实 `/login`、隔离临时 SQLite）：14/14 检查 OK；截图 `05-evidence/f5-admin-default-prompt-pc.png`、`05-evidence/f5-admin-default-prompt-375.png`。已知残留（仅说明性静态预览：`templates/admin.html:1918`、`static/js/account/main.js:386` 旧 comprehensive 措辞）按 `06-review-fixes.md` 本轮不改 |
| **F6** 红线 C1/C2：`00-requirement.md:42` 脱敏 + 05-tests 扫描口径补齐 | **已实证 PASS** | `00-requirement.md:42` 已为「本地仓库根目录」；本轮扫描覆盖 feature 全部 8 个文本文件 + 9 个改动源码/测试/fixture + 2 张证据 PNG：0 盘符/UNC 路径、0 本机用户名/仓库账号、0 密钥模式；命中项均为既有占位/公共默认/XML 命名空间或文档扫描说明，详见「5. F6 红线扫描」 |
| **F7** AC-2 回退用例 `finally` 快照恢复 | **已实证 PASS** | `tests/test_default_summary_prompt.py:246-283`：`assert saved is not None`、`saved_value`/`saved_type` 局部快照、`finally` 用快照恢复；目标 5 文件复跑 PASS |
| 豁免行数（F5 三文件，用户 2026-12-28 05:41 批准） | **已记录** | `git diff --numstat`：`src/api/admin.py` +2/-0、`static/js/admin/main.js` +4/-7、`templates/admin.html` +1/-0（合计 +7/-7）；行数 3063 / 3891 / 3306（均 >500，仅限 F5 最小改动、未改其它逻辑、未新增控制流块）；`src/config/prompts.py` 79 行、`src/transcription_prompts.py` 295 行（均 ≤500） |
| 回归/不回归（AC-6） | **已实证 PASS（Windows 既有基线单列）** | 目标 5 文件 53 passed；摘要解析/重生成 7 文件 111 passed；受影响面 13 文件 319 passed + 1 既有基线；admin 面 3 文件 213 passed + 2 条 HEAD 可复现的 Windows 路径分隔符既有基线；原既有基线确认 149 passed + 7 failed |
| 数据形态覆盖（本轮） | **已实证** | 本 feature 不涉数据迁移/破坏性删除/verify/断点续跑元数据（同顶部）；本轮实证了三种状态：新库种子 == 常量、saved value 为空串时回退常量、保存了 admin 覆盖值时保留覆盖值（F5 行为与浏览器检查）；fixture 以捕获机制重生成且测试逐字节匹配 |
| **未覆盖项**：AC-7 正式环境动作（更新运行中 `admin_default_summary_prompt`、设 `SUMMARY_MAX_TOKENS=32000`（容器级环境变量改后重建生效）、重生成录音 2/3、用户点纸飞机更新 OSS）、真实模型输出质量/长度 | **本机未实证** | 按边界未执行任何正式环境动作；待队长按 01-spec AC-7 另行征得用户同意后执行（重生成前保留旧摘要）；人工 E2E 清单见下；本机未调用真实 LLM |

### 1. fixture 重生成与 diff 摘要

- 方式：`CAPTURE_LLM_MESSAGES=1 <venv-python> <repo-outside-shim> tests/test_llm_messages_unchanged.py -q --tb=short -p no:warnings -rs`
- 输出：`s.` / `SKIPPED [1] tests\test_llm_messages_unchanged.py:202: fixture written` / `1 passed, 1 skipped in 7.04s`（`PYTEST_RC=0`）。
- 结构 diff（相对重生成前工作区快照；递归叶子路径）：**仅 4 处，全部为摘要相关消息**：
  - `/off/summary[0]/content`（摘要 system 消息）
  - `/breakpoints_without_prefix_cache/summary[0]/content`（同上；`off` 与 `breakpoints_without_prefix_cache` 仍完全相同）
  - `/prefix_cache/summary[1]/content`（摘要 user 后缀）
  - `/prefix_cache_with_breakpoints/summary[1]/content[1]/text`（摘要 user 后缀，cache_control 之后文本段）
- 变化内容：3 处语言指令追加 `_HEADING_RULE_NOTE` 原文：`Section headings follow the heading rule in the prompt (Chinese headings for Chinese, English headings for any other language) and are not translated.`（French 输出场景）；相对 HEAD 同时包含上轮 AC-6a 变化（摘要 system `generates comprehensive summaries` → `summarizes meeting transcripts`；前缀缓存摘要后缀改为 `produce a Markdown summary of the transcript above following the Summarization Instructions exactly...`），因为这些变化落在同一 4 个叶子上，故相对 HEAD 仍 `4 insertions, 4 deletions`（`git diff --numstat`: `4 4 tests/fixtures/llm_messages/prefix_cache_layout.json`）。
- 字节不变核对（脚本对 HEAD 与重建前快照逐项断言，全部通过）：
  - 4 种模式下 `title` 消息、`translation_segments`、`translation_plain_text`、`speaker_identification_contextual`、`speaker_identification_manual` 与 HEAD **完全一致**；
  - prefix_cache 两模式：`title[0]` 与 `summary[0]` 系统消息 == `SHARED_LLM_SYSTEM_MSG`，且与 HEAD 字节一致；`title` 与 `summary` 的共享 user 前缀（到 `"""\n\n`）彼此字节一致且与 HEAD 字节一致；breakpoints 模式首段 cache_control 文本 == 共享前缀；
  - off 两模式：summary user 消息（含转写块）与 HEAD 完全一致（未变化）；
  - 其余转写/标题/翻译/说话人识别消息中无任何字节变化。
- 复核：正常模式下 `tests/test_llm_messages_unchanged.py` 2 项全绿（逐字节一致 + 夹具自检覆盖两种布局）。

### 2. F1–F7 复核矩阵

| # | 复核用例 / 检查 | 执行 | 结果 |
|---|---|---|---|
| F1 | `test_default_summary_prompt.py::test_chinese_and_english_headings_are_pinned` | 目标 5 文件复跑 | PASS |
| F1 | `test_transcription_prompts.py::test_prefix_cached_language_requirement_keeps_headings_fixed` | 同上 | PASS |
| F1 | `test_transcription_prompts.py::test_upstream_language_requirement_keeps_headings_fixed` | 同上 | PASS |
| F1 | `test_transcription_prompts.py::test_incognito_language_directive_keeps_headings_fixed` | 同上 | PASS |
| F2 | `test_default_summary_prompt.py::test_meeting_time_comes_from_context_and_is_never_invented` | 同上 | PASS |
| F3 | `test_default_summary_prompt.py::test_suggestions_are_advice_not_meeting_facts` | 同上 | PASS |
| F4 | `test_default_summary_prompt.py::test_short_recording_allows_one_or_two_sentences` | 同上 | PASS |
| F1–F4 | `test_default_summary_prompt.py::test_default_summary_prompt_is_meaningful`、`test_only_transcript_facts_are_used`、`test_substantial_meeting_must_not_be_summarized_too_short`、`test_no_word_limit_and_output_language_follows_the_system_or_transcript`、`test_fresh_install_seeds_the_constant`、`test_fallback_paths_use_the_constant_when_no_admin_prompt_is_set` | 同上 | PASS ×6 |
| F5 | 静态符号/旧模板/语法检查（见「3. F5 复核」） | 静态命令 | PASS |
| F5 | 隔离环境服务端渲染行为（12 项） | 独立脚本，临时 SQLite | PASS 12/12 |
| F5 | 真实浏览器核对（14 项，PC + 窄宽） | Playwright Chromium，临时 SQLite | PASS 14/14 |
| F6 | 红线扫描（feature 文档 + 改动源码/测试/fixture + 证据 PNG） | 脚本扫描 + 人工复核命中 | PASS（见第 5 节） |
| F7 | `test_default_summary_prompt.py::test_fallback_paths_use_the_constant_when_no_admin_prompt_is_set` | 目标 5 文件复跑 | PASS |
| — | AC-2 / AC-4 / AC-6a 相关：`test_incognito_text_paths.py`、`test_prefix_cache_prompts.py`、`test_transcription_prompts.py`、`test_llm_messages_unchanged.py` 其余用例 | 目标 5 文件复跑 | PASS（共 53 passed） |

### 3. F5 复核（静态 + 行为 + 真实浏览器）

**静态检查**（命令与输出原文见第 7 节）：
- `grep -n "originalDefaultPrompt\|adminDefaultSummaryPrompt" ...`：
  - `static/js/admin/main.js:1396: const originalDefaultPrompt = pageData.adminDefaultSummaryPrompt || '';`
  - `static/js/admin/main.js:2947: defaultSummaryPrompt.value = (promptSetting && promptSetting.value) || originalDefaultPrompt;`
  - `static/js/admin/main.js:3053: defaultSummaryPrompt.value = originalDefaultPrompt;`
  - `templates/admin.html:76: 'adminDefaultSummaryPrompt': admin_default_summary_prompt,`
  - `templates/admin.html:1939: <span v-if="defaultSummaryPrompt || originalDefaultPrompt" v-html="formatPromptPreview(defaultSummaryPrompt || originalDefaultPrompt)"></span>`
  - `src/api/admin.py:83`（局部导入 `DEFAULT_SUMMARY_PROMPT`）、`:91`（传入模板 `admin_default_summary_prompt=DEFAULT_SUMMARY_PROMPT`）
- `grep -n -E "Key Issues Discussed|Generate a comprehensive summary|generate a comprehensive summary"` 于 `static/js/admin/main.js`、`templates/admin.html`、`src/api/admin.py`：`NO_OLD_TEMPLATE_HITS`（0 命中）。
- 旧硬编码模板已从 `static/js/admin/main.js` 移除（不再含旧 `Generate a comprehensive summary ... Key Issues Discussed ...` 模板）；`pageData` 由 `#admin-bootstrap` JSON 解析（`main.js:15`），新增键已被读取。
- `node --check static/js/admin/main.js` → `NODE_CHECK_OK`；`.venv/Scripts/python.exe -m py_compile src/api/admin.py` → `PY_COMPILE_OK`。

**隔离环境行为校验**（临时 SQLite + 临时 uploads/config，经根 `conftest.py` 指向临时目录，不碰工作区数据；独立脚本运行，临时目录已清理）：**12/12 OK**：
- `/admin` 200；`#admin-bootstrap` 存在且可解析；`adminDefaultSummaryPrompt` 字段存在；其值 `== DEFAULT_SUMMARY_PROMPT`；bootstrap 与整页 HTML 均不含 `Key Issues Discussed` / `Generate a comprehensive summary`。
- 保存覆盖值场景：写入哨兵值后 `GET /admin/settings` 200 且对应条目 `value` 为哨兵值（未被默认覆盖）；按前端逻辑 `(promptSetting && promptSetting.value) || originalDefaultPrompt` 得哨兵值；无保存值时回退常量。
- `main.js` 无旧模板、含 `pageData.adminDefaultSummaryPrompt`。

**真实浏览器核对**（Playwright Chromium，隔离临时 SQLite，经真实 `/login` 表单登录；本机回环临时端口，不记录具体端口；临时脚本用完已删）：**14/14 OK**：
- 进入 `/admin` → 点击「Default Prompts」标签；bootstrap 值 == 常量。
- 场景 A（保存值置空串）：文本域值自动回退为 `DEFAULT_SUMMARY_PROMPT`（新七节提示词），无旧模板字符串；展开「View full LLM prompt structure」后预览显示新默认（含 `Summarize this meeting in Markdown.`），无旧模板字符串。
- 场景 B（写入哨兵保存值并刷新）：文本域显示哨兵值（保存覆盖值保留，未被默认覆盖）；点击「Reset to default」后文本域变为 `DEFAULT_SUMMARY_PROMPT`（新默认，非旧模板），无旧模板字符串。
- 窄宽度 375×812：重置后文本域仍可见；PC 1280×900 与 375×812 截图已存 `docs/devflow/summary-prompt-redesign/05-evidence/`：`f5-admin-default-prompt-pc.png`、`f5-admin-default-prompt-375.png`。
- 浏览器控制台错误 0 条；HTTP 4xx/5xx 响应 0 条。
- 说明：`templates/admin.html:1918` 系统提示词静态说明预览与 `static/js/account/main.js:386` 的旧 `generates comprehensive summaries` 措辞仍在——属 `06-review-fixes.md`「已知残留（不修）」，仅说明性预览、不影响实际生成；不属本轮 F5 缺陷。

### 4. 回归结果

| 范围（文件数） | 结果 | 失败归类 |
|---|---|---|
| 目标 5 文件（`test_default_summary_prompt`、`test_prefix_cache_prompts`、`test_incognito_text_paths`、`test_transcription_prompts`、`test_llm_messages_unchanged`） | **53 passed** | 无 |
| 摘要提示词解析/重生成 7 文件（`test_summary_prompt_used`、`test_regenerate_summary_prompt`、`test_prompt_resolution`、`test_prompt_variables`、`test_prompt_variables_integration`、`test_title_prompt`、`test_summary_notes`） | **111 passed** | 无 |
| 受影响面 13 文件（`test_localization`、`test_system_settings_owner`、`test_config_authz`、`test_admin_hotwords_and_bugfixes`、`test_folder_settings_off`、`test_incognito_log_privacy`、`test_local_dates_in_text`、`test_tag_apply_paths`、`test_summary_job_after_transcript`、`test_summary_skip_status`、`test_empty_summary_reply`、`test_events_without_summary`、`test_gap_system_settings`） | **319 passed, 1 failed** | 失败=既有 Windows 基线 `test_localization::test_no_local_file_size_formatter` |
| admin 面 3 文件（`test_cov_admin`、`test_admin_template_nesting`、`test_page_assets`） | **213 passed, 2 failed** | 失败=Windows 路径分隔符既有基线 `test_page_assets::test_format_detection_is_declared_once_in_the_include_of_every_page`、`test_page_assets::test_one_apply_theme_definition_is_shared_by_every_page`（`os.path.relpath` 在 Windows 返回反斜杠；已在 HEAD 隔离 worktree 复现同样 2 条失败 `FF`，与本 feature 无关） |
| 既有基线确认（`test_secret_env`、`test_cov_recordings_read`） | **149 passed, 7 failed** | 7 条均既有 Windows 基线（`fcntl` 子进程缺失 5 条 + 音频临时文件占用 2 条） |

结论：**无因本 feature（F1–F5）改动引起的测试失败**；所有失败均为 Windows 环境既有基线（3 类：反斜杠路径断言 3 条含 localization 1 + page_assets 2、子进程/入口 5 条、文件占用 2 条；其中 page_assets 2 条为本轮首次跑全 `test_page_assets.py` 新查明，已 HEAD 复现确认）。

### 5. F6 红线扫描

- 扫描范围：
  - feature 全部文本文档 8 个：`00-requirement.md`、`01-spec.md`、`04-impl/T01-notes.md`、`05-tests.md`、`06-review-fixes.md`、`06-review-logic.json`、`06-review-spec.json`、`STATE.md`（本 L 档无 02/03 目录）。
  - 本轮全部改动源码/测试/fixture 9 个：`src/config/prompts.py`、`src/transcription_prompts.py`、`src/api/admin.py`、`templates/admin.html`、`static/js/admin/main.js`、`tests/test_default_summary_prompt.py`、`tests/test_prefix_cache_prompts.py`、`tests/test_transcription_prompts.py`、`tests/fixtures/llm_messages/prefix_cache_layout.json`。
  - 证据截图 2 张（PNG 字节内检索本机用户名/`Users`/仓库名/回环地址/`localhost`：0 命中）。
- 扫描模式：盘符/UNC 路径、`/Users/`、`/home/`、本机用户名、仓库账号/仓库名、URL、IPv4、localhost/`0.0.0.0`、端口写法、桶名/云端点（`oss-`、`s3://`、`gs://`、`bucket`、`aliyuncs`、`amazonaws`、`myhuaweicloud`、`oss://`、`.oss.`）、密钥模式（`sk-`、`AKIA`、`LTAI`、`ghp_`、`AIza`、私钥头）、凭据赋值、邮箱。
- 结果：**PASS（无红线命中）**
  - 盘符/UNC 路径：**0 命中**（文档与 9 个改动文件均为 0）；本机用户名/仓库账号：**0 命中**；密钥模式：**0 命中**。
  - 命中并复核为合法既有内容：
    - URL 共 8 处：`05-tests.md` 2 处为扫描模式/占位说明；`templates/admin.html:53,60` 为既有内联 SVG 的 `http://www.w3.org/2000/svg` 命名空间；`templates/admin.html:1600` 为既有公开文档链接；`templates/admin.html:2426` 与 `static/js/admin/main.js:913` 为既有公开默认占位 `https://openrouter.ai/api/v1`；`tests/test_prefix_cache_prompts.py:290` 为既有测试占位 `https://openrouter.example/api/v1`。
    - 凭据赋值仅占位：`tests/test_default_summary_prompt.py:255` `password='x'`；`tests/test_prefix_cache_prompts.py:46` `user.password = "unused"`、`:290` `api_key="test-only"`；文档仅引用这些占位说明。
    - 邮箱仅既有测试占位 `prefix_cache_test@local.test`（`tests/test_prefix_cache_prompts.py:45`）与 `*@local.test`。
    - IPv4 正则命中 1 处为 `templates/admin.html:2443` SVG path 数字片段（非地址）；`localhost`/桶名/端口在文档中的命中仅出现在既有的「扫描模式」说明文字内，非环境标识。
  - `00-requirement.md:42` 已为「本地仓库根目录」；本段新增文字未写入任何本机临时路径/用户名/端口/回环地址。

### 6. 豁免核对与行数

```
$ git diff --numstat -- src/api/admin.py templates/admin.html static/js/admin/main.js
2	0	src/api/admin.py
1	0	templates/admin.html
4	7	static/js/admin/main.js
$ wc -l src/config/prompts.py src/transcription_prompts.py src/api/admin.py templates/admin.html static/js/admin/main.js
   79 src/config/prompts.py
  295 src/transcription_prompts.py
 3063 src/api/admin.py
 3306 templates/admin.html
 3891 static/js/admin/main.js
```
- F5 三文件合计 +7/-7，属用户 2026-12-28 05:41「批准」的代码约束豁免（记录于 `01-spec.md` 改动方案与 `06-review-fixes.md` F5 行）：仅限删除旧 `originalDefaultPrompt` 硬编码、bootstrap 注入常量、空值回退与重置/预览取新默认；未改其它逻辑、未新增控制流块（`src/api/admin.py` 仅局部 import + 关键字实参；`templates/admin.html` 仅 JSON 一行；`static/js/admin/main.js` 删旧模板字符串、简化 `loadDefaultPrompt` 分支）。
- `src/config/prompts.py` 79 行、`src/transcription_prompts.py` 295 行（均 ≤500）；改动仅为常量/字符串与注释，未新增控制流嵌套、未新增配置项/env。
- ③ 本轮只改 `tests/fixtures/llm_messages/prefix_cache_layout.json` 与本文件（及新增 `05-evidence/` 截图）；未触碰实现文件。

### 7. 执行命令与关键输出（实际执行原文摘要）

环境：Windows 11 + Git Bash；`<venv-python>` = 工作区 `.venv` Python 3.12.8（pytest 9.2.0）；`<repo-outside-shim>` = 仓库外临时目录中的内存 POSIX shim（注入 `fcntl.flock`/`os.geteuid`/`os.O_NOFOLLOW` 后 `pytest.main`，不落盘、不改 `conftest.py`/`pytest.ini`）；`PYTHONUTF8=1 PYTHONIOENCODING=utf-8`。临时脚本/临时工作树已清理。

```
# 1) fixture 重生成
$ CAPTURE_LLM_MESSAGES=1 <venv-python> <repo-outside-shim> tests/test_llm_messages_unchanged.py -q --tb=short -p no:warnings -rs
s.                                                                       [100%]
SKIPPED [1] tests\test_llm_messages_unchanged.py:202: fixture written
1 passed, 1 skipped in 7.04s
PYTEST_RC=0

# 2) 目标 5 文件
$ <venv-python> <repo-outside-shim> tests/test_default_summary_prompt.py tests/test_prefix_cache_prompts.py tests/test_incognito_text_paths.py tests/test_transcription_prompts.py tests/test_llm_messages_unchanged.py -q --tb=short -p no:warnings
.....................................................                    [100%]
53 passed in 8.66s
PYTEST_RC=0

# 3) 摘要解析/重生成 7 文件
$ <venv-python> <repo-outside-shim> tests/test_summary_prompt_used.py tests/test_regenerate_summary_prompt.py tests/test_prompt_resolution.py tests/test_prompt_variables.py tests/test_prompt_variables_integration.py tests/test_title_prompt.py tests/test_summary_notes.py -q --tb=short -p no:warnings
........................................................................ [ 64%]
.......................................                                  [100%]
111 passed in 15.92s
PYTEST_RC=0

# 4) 受影响面 13 文件
$ <venv-python> <repo-outside-shim> tests/test_localization.py tests/test_system_settings_owner.py tests/test_config_authz.py tests/test_admin_hotwords_and_bugfixes.py tests/test_folder_settings_off.py tests/test_incognito_log_privacy.py tests/test_local_dates_in_text.py tests/test_tag_apply_paths.py tests/test_summary_job_after_transcript.py tests/test_summary_skip_status.py tests/test_empty_summary_reply.py tests/test_events_without_summary.py tests/test_gap_system_settings.py -q --tb=short -p no:warnings
.................................................................F...... [ 22%]
...（中间全点）...
FAILED tests/test_localization.py::test_no_local_file_size_formatter - Assert...
1 failed, 319 passed in 47.53s
PYTEST_RC=1

# 5) admin 面 3 文件
$ <venv-python> <repo-outside-shim> tests/test_cov_admin.py tests/test_admin_template_nesting.py tests/test_page_assets.py -q --tb=short -p no:warnings
...（213 点 + 2 失败）...
FAILED tests/test_page_assets.py::test_format_detection_is_declared_once_in_the_include_of_every_page
FAILED tests/test_page_assets.py::test_one_apply_theme_definition_is_shared_by_every_page
2 failed, 213 passed in 14.56s
PYTEST_RC=1

# 5b) HEAD 隔离 worktree 复现上述 2 条（确认既有基线）
$ git worktree add --detach <temp>/head_tree HEAD
$ <venv-python> <repo-outside-shim> tests/test_page_assets.py::test_format_detection_is_declared_once_in_the_include_of_every_page tests/test_page_assets.py::test_one_apply_theme_definition_is_shared_by_every_page -q --tb=line -p no:warnings
FF                                                                       [100%]
2 failed in 11.00s   （同为按反斜杠路径断言；worktree 已清理）

# 6) 既有基线确认
$ <venv-python> <repo-outside-shim> tests/test_secret_env.py tests/test_cov_recordings_read.py -q --tb=line -p no:warnings
...（失败摘要：子进程缺 fcntl / bash 条目环境；WinError 32 临时 mp3 占用）...
FAILED tests/test_secret_env.py::test_the_secrets_read_at_import_time_come_from_their_files
FAILED tests/test_secret_env.py::test_the_entrypoint_creates_the_admin_with_a_password_file_too[extra0-True]
FAILED tests/test_secret_env.py::test_the_entrypoint_creates_the_admin_with_a_password_file_too[extra1-True]
FAILED tests/test_secret_env.py::test_the_entrypoint_creates_the_admin_with_a_password_file_too[extra2-False]
FAILED tests/test_secret_env.py::test_a_real_start_with_a_missing_key_file_exits_without_a_traceback
FAILED tests/test_cov_recordings_read.py::test_audio_local_send_file
FAILED tests/test_cov_recordings_read.py::test_audio_download_secure_filename
7 failed, 149 passed in 18.69s
PYTEST_RC=1

# 7) F5 静态
$ grep -n "originalDefaultPrompt\|adminDefaultSummaryPrompt" static/js/admin/main.js templates/admin.html src/api/admin.py
static/js/admin/main.js:1396:                const originalDefaultPrompt = pageData.adminDefaultSummaryPrompt || '';
static/js/admin/main.js:2947:                        defaultSummaryPrompt.value = (promptSetting && promptSetting.value) || originalDefaultPrompt;
static/js/admin/main.js:3053:                    defaultSummaryPrompt.value = originalDefaultPrompt;
templates/admin.html:76:        'adminDefaultSummaryPrompt': admin_default_summary_prompt,
templates/admin.html:1939:... defaultPromptPreview... defaultSummaryPrompt || originalDefaultPrompt ...
$ grep -n -E "Key Issues Discussed|Generate a comprehensive summary|generate a comprehensive summary" static/js/admin/main.js templates/admin.html src/api/admin.py
NO_OLD_TEMPLATE_HITS
$ node --check static/js/admin/main.js
NODE_CHECK_OK
$ <venv-python> -m py_compile src/api/admin.py
PY_COMPILE_OK

# 8) F5 行为（隔离临时 SQLite；输出脱敏，无本机路径）
OK   admin_page_status_200 / bootstrap_found / bootstrap_has_key / bootstrap_value_equals_constant
OK   bootstrap_has_no_old_template / whole_admin_html_has_no_old_template
OK   admin_settings_status_200 / admin_settings_returns_saved_value
OK   frontend_prefers_saved_override / frontend_falls_back_to_default_when_empty
OK   main_js_has_no_old_template / main_js_uses_page_data_default
ALL_F5_CHECKS_OK= True

# 9) F5 真实浏览器（Playwright Chromium；隔离临时 SQLite；真实 /login）
OK   prompts_tab_found / bootstrap_value_equals_constant
OK   textarea_falls_back_to_default_when_saved_empty / textarea_has_no_old_template
OK   preview_expander_found / preview_shows_new_default / preview_has_no_old_template
OK   textarea_shows_saved_override / reset_button_found / reset_sets_new_default / reset_has_no_old_template
OK   narrow_textarea_visible / no_console_errors / no_bad_responses
ALL_BROWSER_CHECKS_OK= True   （console_errors=0，bad_responses=0）

# 10) fixture 差异统计
$ git diff --numstat -- tests/fixtures/llm_messages/prefix_cache_layout.json
4	4	tests/fixtures/llm_messages/prefix_cache_layout.json
（结构 diff 相对重生成前快照：4 个叶子，全部位于 summary 消息；脚本断言 ALL_INVARIANTS_OK）
```

### 8. FAIL 记录

- **本 feature 改动产生的 FAIL：无**（0 FAIL / 0 BLOCKED）。
- 既有 Windows 基线（与本 feature 无关，已在任务口径内）：`test_localization::test_no_local_file_size_formatter` 1 条、`test_secret_env` 5 条（子进程 `ModuleNotFoundError: No module named 'fcntl'` / bash 条目环境）、`test_cov_recordings_read` 音频 2 条（`PermissionError: [WinError 32]` 临时音频占用）。
- 本轮新增查明 Windows 既有基线 2 条：`tests/test_page_assets.py::test_format_detection_is_declared_once_in_the_include_of_every_page`、`tests/test_page_assets.py::test_one_apply_theme_definition_is_shared_by_every_page`——期望 `['includes/theme_account.html']`，实际 `['includes\\theme_account.html']`（`os.path.relpath` 在 Windows 返回反斜杠）；已在 HEAD 隔离 worktree 复现同样 `FF`，与本次改动无关，记作既有基线；若队长/④要求严格按「其它失败」口径处理，请按这 2 条单列，非实现缺陷。
- BLOCKED：无。
- 已知残留（按 `06-review-fixes.md`「已知残留（不修）」）：`templates/admin.html:1918` 与 `static/js/account/main.js:386` 的静态系统消息说明预览仍为旧 comprehensive 措辞；不影响实际生成，另行开票。

### 9. 人工 E2E 清单（用户/队长执行；AC-7 另需用户明确同意）

1. **长会议（录音 2）**：用新默认提示词重新生成后，检查输出按顺序为七节（中文输出时标题固定为「会议时间 / 会议主题 / 要点 / 结论 / 下一步 / 建议 / 发言人」；其他语言为英文标题）；内容多时要点/结论/下一步/建议足够详细（覆盖背景目标、每个要点关键事实/数据），不过度简短；未因长度截断导致摘要失败（确认 `SUMMARY_MAX_TOKENS=32000` 已生效（容器级环境变量改后重建生效））。
2. **短录音（录音 3）**：输出允许整篇一句话或两句带过，不硬凑成长篇/编造内容。
3. **会议时间**：OSS 导入录音（录音 3）显示其 `meeting_date`（来自 OSS 文件名日期的北京时间 `<YYYY-MM-DD HH:MM>`，此处不写具体值）；手动上传且无会议时间的录音（录音 2）显示会议时间未给出/未指定（接受自然翻译措辞，不要求字面量「未注明」），不拿上传/创建时间冒充。
4. **不编造**：发言人来自转写中的真实标签/姓名；无凭空的人名、负责人、任务、日期。
5. **语言**：用户配置了输出语言时正文跟随该语言，分节标题按固定规则（中文输出中文标题、其他语言英文标题）不翻译；未配置时正文跟随转写语言。
6. **运行中设置更新（AC-7）**：正式环境 `system_setting.admin_default_summary_prompt` 已显式更新为新提示词（已有库 `init_db` 不会自动更新）；`SUMMARY_MAX_TOKENS` 设为 32000（容器级环境变量改后重建生效）。重生成前保留旧摘要文本给用户确认。
7. **OSS 摘要更新（AC-7）**：录音 2 重生成后，用户在页面再点一次录音 2 的纸飞机，确认 OSS 上摘要 md 内容变为新摘要；不动其他录音/OSS 文件。
8. **后台/账户页**：管理后台「默认提示词」页文本域应显示新七节提示词（空值回退已由本轮浏览器核对实证）；点「Reset to default」回到新默认；展开「View full LLM prompt structure」预览显示新默认（非旧模板）；账户页「默认提示词」显示新七节提示词（回退值来自常量，`/account` 页面含常量全文已由单测断言）。静态系统消息说明预览仍是旧 comprehensive 措辞属已知残留，不影响生成。

### notes（给队长/用户）

1. **fixture 重生成**：本轮再次以 `CAPTURE_LLM_MESSAGES=1` 重生成 `tests/fixtures/llm_messages/prefix_cache_layout.json`；相对重建前仅 4 个摘要消息叶子变化（追加 F1 标题规则说明），标题/翻译/说话人识别/共享前缀（`SHARED_LLM_SYSTEM_MSG` 与 `shared_user_prefix`）字节与 HEAD 完全一致；相对 HEAD `--numstat` 仍为 4/4。未手改夹具。
2. **F5 复核方式**：除静态与隔离环境服务端渲染外，用 `.venv` 已安装的 Playwright + 本机已装 Chromium 做了真实浏览器核对（临时 SQLite + 真实登录表单，未碰生产/工作区数据）；截图存 `docs/devflow/summary-prompt-redesign/05-evidence/`（新增 2 个 PNG，属证据文件）。临时运行脚本与 HEAD 隔离 worktree 已清理，无临时文件入库。
3. **新增查明的既有基线**：`test_page_assets.py` 2 条 Windows 路径分隔符断言在 HEAD 上同样失败（已用隔离 worktree 复现），与本 feature 无关；列入「FAIL 记录」说明供队长/④知悉，不记为本 feature FAIL。未改动这两条测试（超出本票范围）。
4. **已知残留确认**：F5 后 `static/js/admin/main.js` 与 `templates/admin.html` 的 bootstrap/模板中已无旧 `Generate a comprehensive summary ... Key Issues Discussed` 模板；`templates/admin.html:1918` 与 `static/js/account/main.js:386` 的静态系统消息说明预览仍为旧 comprehensive 措辞（按 `06-review-fixes.md` 已知残留不修，建议另开票）。
5. **AC-7 仍未执行**：本机未更新正式环境任何运行设置、未改 `.env`、未重生成录音 2/3、未触碰 OSS；需队长另行取得用户明确同意后执行。重生成前保留旧摘要；OSS 摘要需用户再点录音 2 纸飞机。
6. **红线**：本轮重新扫描 feature 全部文档 + 9 个改动源码/测试/fixture + 2 张证据 PNG，无盘符/家目录/本机用户名/密钥/真实地址/端口/桶名命中；本段与 05-tests 未写入本机临时路径、用户名或具体端口。
7. **无 commit/push/部署**；未触碰 `STATE.md`、`QUEUE.md`、`docs/devflow/delivery-platform-sync/*`、`.venv/`；未改任何实现文件。

## CP3 修复段 2（fix_round=2，cp3_test_double_fix）

- 任务：`dispatch: {active_role: tester, ticket: T01, round: 2, task: cp3_test_double_fix}`（`fix_round=2`，CP3 R1 复审 2 条 `fix_owner=implementer` finding 的先行测试侧）
- 任务正本：`docs/devflow/summary-prompt-redesign/06-review-spec-R1.json`（R1-F1 high `wrong_impl`、R1-F2 medium `blast_radius`）与 `docs/devflow/summary-prompt-redesign/06-review-logic-R1.json`（R1-F2 同点 medium，`suggestion_code` 两个选项）
- 范围：只改测试断言；**未改任何生产文件**（`src/**`、`static/**`、`templates/**`）；**未改 `tests/fixtures/llm_messages/prefix_cache_layout.json`**（本轮不重生成，留待 ② 改完后由 ③ `cp3_verify` 统一重生成）；未改 `tests/test_default_summary_prompt.py`、`tests/test_prefix_cache_prompts.py`（锚点断言已适用）；未碰 STATE/QUEUE/06-review-fixes/01-spec/06-review-*-R1.json 与无关脏文件；未 commit/push/部署/改生产。
- 测试口径：非前端 UI 类（后端提示词构造函数的语言指令与标题规则说明的字符串断言；无布局/样式/前端交互/权限/可见性/数据保存/竞态改动）。

### 本轮要锁定的 R1 期望

| finding | 期望 | 测试文件/用例 |
|---|---|---|
| R1-F1（high，非前缀缓存 user `language_directive` 的 `entire response` 与标题规则冲突） | `build_summary_prompt(..., DEFAULT_SUMMARY_PROMPT, 'French', prefix_cache_optimized=False)`：语言指令要求用 French 写摘要/正文，但不得要求 `entire response/entire summary` 全篇用 French；同时标题按规则不翻译的说明仍在（system+user 合并文本） | `tests/test_transcription_prompts.py::test_upstream_language_requirement_keeps_headings_fixed`、`_assert_body_language_directive` |
| R1-F1（high，incognito system 的 `entire summary in {lang}`） | `build_incognito_summary_prompt(..., DEFAULT_SUMMARY_PROMPT, 'French')`：system 不得再有无标题豁免的 `entire summary in French`；user 语言指令保留标题豁免；`generate_incognito_summary` 端到端 German 路径同样不出现无豁免 `entire summary in German` | `tests/test_transcription_prompts.py::test_incognito_language_directive_keeps_headings_fixed`、`test_incognito_summary_keeps_the_upstream_layout`；`tests/test_incognito_text_paths.py::test_the_summary_is_asked_in_the_users_output_language_when_one_is_set[German-True]` |
| R1-F1（前缀缓存开分支保持） | `build_summary_prompt(..., DEFAULT_SUMMARY_PROMPT, 'French', True)`：user 后缀语言指令同样满足「正文 French + 标题豁免」且无 `entire` 强制；共享前缀 `SHARED_LLM_SYSTEM_MSG`/`shared_user_prefix` 字节一致测试继续通过 | `tests/test_transcription_prompts.py::test_prefix_cached_language_requirement_keeps_headings_fixed`、`test_title_and_summary_share_system_message_and_prefix`、`test_flag_on_shares_system_and_transcript_prefix`、`test_flag_on_with_summary_timestamps_keeps_shared_prefix` |
| R1-F2（medium，`_HEADING_RULE_NOTE` 强加给自定义提示词） | 自定义提示词 `'List the decisions only.'`（非 `DEFAULT_SUMMARY_PROMPT`）：三条路径（前缀缓存开/关、incognito）语言指令不得出现 `Chinese headings` / 七节翻译标题（`Meeting Time` / `会议时间` 等）；只允许条件式标题说明（如 `If the instructions ... fixed section headings ...`） | `tests/test_transcription_prompts.py::test_prefix_cached_custom_prompt_does_not_get_default_heading_rule`、`test_upstream_custom_prompt_does_not_get_default_heading_rule`、`test_incognito_custom_prompt_does_not_get_default_heading_rule`、`_assert_custom_prompt_not_given_default_headings` |
| R1-F2（默认提示词保留标题规则说明） | `DEFAULT_SUMMARY_PROMPT`：前缀缓存开/关与 incognito 三处语言指令仍保留标题规则说明（具体中文/英文标题规则或条件式均可，兼容 ② 的选项 A/B） | `tests/test_transcription_prompts.py::test_default_prompt_keeps_heading_rule_concrete_or_conditional` 及上述 default 用例 |
| 兼容 ② 措辞选择 | 正则不逐字锁死：`_assert_heading_rule_note` 接受具体标题规则（`Section headings follow the heading rule in the prompt (Chinese headings for Chinese, English headings for any other language) and are not translated.`）或条件式措辞（`If the instructions above define fixed section headings, keep them exactly as specified and do not translate them.`）或等价变体；`_assert_body_language_directive` 接受 `summary/body/content` + `in French` 或 `provide/write/generate ... in French`，只禁止 `(entire/whole/full) (response/summary) (must/should/needs to) be in French` 等无豁免全篇强制 | `tests/test_transcription_prompts.py` 顶部三个 helper |

### 本轮改动（测试侧）

| 文件 | 改动 | 对应 |
|---|---|---|
| `tests/test_transcription_prompts.py` | 新增 `DEFAULT_SUMMARY_PROMPT` 导入、`CUSTOM_INSTRUCTIONS`、`CONTEXT_SECTION`；重写 `_assert_heading_rule_note`（兼容具体/条件式标题规则）；新增 `_assert_body_language_directive`（要求 body/summary 用输出语言 + 禁止无豁免 `entire response/summary`）与 `_assert_custom_prompt_not_given_default_headings`（禁止未加条件的默认七节/中英文标题规则，允许条件式）；`test_prefix_cached_language_requirement_keeps_headings_fixed` / `test_upstream_language_requirement_keeps_headings_fixed` / `test_incognito_language_directive_keeps_headings_fixed` 改用 `DEFAULT_SUMMARY_PROMPT` 并加 `_assert_body_language_directive` 与 off/incognito 的 `entire response/summary` 缺席断言；新增 3 条自定义提示词用例（前缀缓存开/关、incognito）与 1 条默认提示词标题规则保留用例；`test_incognito_summary_keeps_the_upstream_layout` 改用 `DEFAULT_SUMMARY_PROMPT`、移除旧的 `entire summary in French` 正断言并改为无豁免 `entire summary` 缺席断言 | R1-F1 / R1-F2 |
| `tests/test_incognito_text_paths.py` | `test_the_summary_is_asked_in_the_users_output_language_when_one_is_set`：told=True 时断言 system 无无豁免 `entire summary in German`、user 语言指令含 `heading` | R1-F1 |
| `tests/fixtures/llm_messages/prefix_cache_layout.json` | **本轮未改**（fixture 仍为旧措辞，`test_llm_messages_unchanged.py` 当前仍通过；② 改完生产后由 ③ `cp3_verify` 用 `CAPTURE_LLM_MESSAGES=1` 重生成） | 待 cp3_verify |
| `tests/test_default_summary_prompt.py`、`tests/test_prefix_cache_prompts.py` | 未改（本轮无需改；既有断言均通过） | — |

### 修前红（② 实现前，③ 真实执行）

执行：工作区 `.venv/Scripts/python.exe`（Python 3.12.8）+ 内存 POSIX shim（`fcntl`、`os.geteuid`、`os.O_NOFOLLOW`，不落盘、不改 conftest/pytest.ini），`PYTHONUTF8=1 PYTHONIOENCODING=utf-8`，`pytest.main([...])`。

```
$ <venv-python> - <<'PY'  # 内存 shim；pytest.main([
    'tests/test_transcription_prompts.py',
    'tests/test_prefix_cache_prompts.py',
    'tests/test_incognito_text_paths.py',
    'tests/test_default_summary_prompt.py',
    'tests/test_llm_messages_unchanged.py',
    '-q', '--tb=line', '-p', 'no:warnings'])
7 failed, 50 passed in 8.37s
PYTEST_RC= 1
```

失败项（全部为「R1 修订后期望未满足」，非环境问题；② 尚未改生产代码）：

| 失败用例 | 关键断言与实际输出（修前） |
|---|---|
| `tests/test_transcription_prompts.py::test_incognito_summary_keeps_the_upstream_layout` | `AssertionError: assert not <re.Match ... match='entire summary in French'>`（`src/transcription_prompts.py:226` system 仍为 `You MUST generate the entire summary in French.`，R1-F1） |
| `tests/test_transcription_prompts.py::test_upstream_language_requirement_keeps_headings_fixed` | `AssertionError: the directive must not demand the 'entire response/summary' in the output language (that conflicts with the fixed section headings)`——合并文本含 `IMPORTANT: You MUST provide the summary in French. The entire response must be in French.`（`src/transcription_prompts.py:245`，R1-F1） |
| `tests/test_transcription_prompts.py::test_incognito_language_directive_keeps_headings_fixed` | `AssertionError: assert 'entire summary' not in 'you are an ...'`（incognito system 含 `entire summary in French`，R1-F1） |
| `tests/test_transcription_prompts.py::test_prefix_cached_custom_prompt_does_not_get_default_heading_rule` | `AssertionError: the default heading rule must not be imposed on a custom summary prompt`——`assert 'chinese headings' not in ...` 失败（自定义指令 `List the decisions only.` 被追加 `(Chinese headings for Chinese, English headings for any other language)`，R1-F2） |
| `tests/test_transcription_prompts.py::test_upstream_custom_prompt_does_not_get_default_heading_rule` | 同上（前缀缓存关 system 仍无条件追加默认七节标题规则说明，R1-F2） |
| `tests/test_transcription_prompts.py::test_incognito_custom_prompt_does_not_get_default_heading_rule` | 同上（incognito user 语言指令仍无条件追加默认七节标题规则说明，R1-F2） |
| `tests/test_incognito_text_paths.py::test_the_summary_is_asked_in_the_users_output_language_when_one_is_set[German-True]` | `AssertionError: the system message must not demand the entire summary without a heading exception`——system 为 `... You MUST generate the entire summary in German.`（R1-F1） |

其余 50 项通过，包括：`test_default_summary_prompt.py` 全部（9 项）、`test_prefix_cache_prompts.py` 全部（7 项，共享前缀/breakpoints 字节一致性）、`test_transcription_prompts.py` 其余 13 项（含 `test_prefix_cached_language_requirement_keeps_headings_fixed`、`test_default_prompt_keeps_heading_rule_concrete_or_conditional`）、`test_llm_messages_unchanged.py` 2 项（fixture 未动且与当前生产一致）、`test_incognito_text_paths.py` 其余项。

### 待 ② 实现项（cp3_fix，供参考，以 R1 finding 原文为准）

1. **R1-F1（high）**：
   - `src/transcription_prompts.py::build_summary_prompt` 非前缀缓存分支 `language_directive`（第 245 行，进入第 293 行 user 消息）：去掉 `The entire response must be in {lang}` 这类无标题豁免措辞，改为「用输出语言写摘要/正文 + 标题按提示词标题规则不翻译」（复用 `_HEADING_RULE_NOTE` 或等价说明），保持 system 的 `Language Requirement` 仍有标题说明。
   - `build_incognito_summary_prompt` 第 226 行 system 的 `You MUST generate the entire summary in {lang}.`：删除或改为含标题例外的措辞；user 语言指令保留标题豁免。
   - 前缀缓存开分支保持 `Language Requirement` + 标题规则说明，且不新增 `entire` 强制；`SHARED_LLM_SYSTEM_MSG` / `shared_user_prefix` / `build_title_prompt` 字节不变（共享前缀测试须继续通过）。
2. **R1-F2（medium）**：
   - `_HEADING_RULE_NOTE` 仅在 `summarization_instructions == DEFAULT_SUMMARY_PROMPT` 时追加（逻辑轴建议选项 B），或改为条件式措辞（选项 A，如「If the instructions above define fixed section headings, keep them exactly as specified and do not translate them.」）——两种均可通过本轮测试（具体规则或条件式均被接受，但自定义提示词下不得出现 `Chinese headings`/七节标题名，默认提示词下标题说明必须保留）。
   - 注意：`tests/test_default_summary_prompt.py::test_no_word_limit_and_output_language_follows_the_system_or_transcript` 断言 `"Language Requirement" not in DEFAULT_SUMMARY_PROMPT`，提示词常量本身未被本测试要求改动；若 ② 同步 01-spec/注释，保持该常量与草案一致。
3. **docs 同步**：按 06-review-spec-R1.json suggestion，`01-spec.md` AC-4/AC-1 与 `04-impl/T01-notes.md` 如需同步由 ②/队长处理（③ 不碰 01-spec、06-review-fixes.md；本轮未改）。
4. **fixture**：本轮不动 `tests/fixtures/llm_messages/prefix_cache_layout.json`；② 改完 `src/transcription_prompts.py` 后，由 ③ `cp3_verify` 用 `CAPTURE_LLM_MESSAGES=1` 重生成（预期变化：`off` / `breakpoints_without_prefix_cache` 的 summary user 语言指令去掉 `entire response` 并加标题豁免；`prefix_cache` / `prefix_cache_with_breakpoints` suffix 及 incognito 不在 fixture 覆盖内；标题/翻译/说话人识别/共享前缀字节必须不变）。

### 待 ③ cp3_verify 收尾项（② 完成后）

- 重生成 `tests/fixtures/llm_messages/prefix_cache_layout.json` 并核对仅摘要相关消息变化、共享前缀（`SHARED_LLM_SYSTEM_MSG`、`shared_user_prefix`）与标题/翻译/说话人识别字节不变。
- 复跑目标 5 文件（本段 7 条修前红须转绿）、摘要解析/重生成 7 文件与受影响面回归；核对 `src/transcription_prompts.py` 行数 ≤500、控制流嵌套 ≤3、无新增配置/env。
- 核对 `_HEADING_RULE_NOTE` 在自定义提示词路径不再出现（含 `test_incognito_text_paths.py` 中自定义提示词 `List the decisions only.` 用例的输出语言路径，如有需要可由 ③ 在 verify 阶段补充断言；本轮已覆盖三条构造路径与 incognito 端到端 German 路径）。
- **兼容性提示（R1-F1 / R1-F2 措辞选择）**：② 若删除 incognito system 的 `entire summary` 句，`tests/test_transcription_prompts.py::test_upstream_language_requirement_keeps_headings_fixed` 的 `assert "entire response" not in ...` 与 `test_incognito_text_paths.py` 的既有 `"You MUST generate the entire summary in German." in call["system"]` 正断言在 ② 改后需核对是否与新文本一致；本轮不改该既有正断言，留给 cp3_verify。

### notes（给队长/用户）

1. **修前红为 7 条**（全部 R1-F1/R1-F2 相关，均为修订后期望未满足），其余 50 项通过；无 BLOCKED。
2. 本轮只改 `tests/test_transcription_prompts.py` 与 `tests/test_incognito_text_paths.py`；`tests/fixtures/llm_messages/prefix_cache_layout.json` 未动（等 ② 改完由 ③ cp3_verify 重生成），因此 `test_llm_messages_unchanged.py` 当前仍通过，属预期中间态。
3. 断言正则兼容 ② 的措辞选择（逻辑轴建议选项 A 条件式措辞或选项 B 仅默认提示词附加），不逐字锁死；若 ② 选择其它等价措辞且语义满足 R1，请在 cp3_verify 复核断言是否需微调（只按 AC 改测试，不迁就实现）。
4. **R1-F1 跨文件提醒**：`tests/test_incognito_text_paths.py` 已有既有断言 `"You MUST generate the entire summary in German." in call["system"]` 需与 ② 改动保持一致——本轮已在该用例追加「无豁免 entire summary 不得出现」断言；若 ② 删除或改写 incognito system 的 entire 句，该既有正断言可能需在 cp3_verify 再核对（本轮修前红已体现为 German-True 失败）。
5. 未改任何生产文件、未改 `STATE.md`/`QUEUE.md`/`06-review-fixes.md`/`01-spec.md`/`06-review-*-R1.json`；未 commit/push/部署。

## CP3 R1 修复最终复验（cp3_verify，fix_round=2）

- 任务：`dispatch: {active_role: tester, ticket: T01, round: 2, task: cp3_verify}`（`fix_round=2`）
- 任务正本：`06-review-fixes.md`「fix_round=2（R1 复审后）」节（R1-F1/F2/F3/F4/F6/F7/F8/F9）
- 范围：fixture 重生成与 diff 核对；R1-F7 Speakers 断言、R1-F9 Key Points 断言；`tests/test_incognito_text_paths.py:131` 旧正断言修订；F5/R1-F4 复核；回归（目标 5 文件、摘要解析/重生成 7 文件、受影响面、admin 面、基线）；红线扫描；人工 E2E 清单保持 AC-7 本机未实证。
- 改动边界：只改 `tests/` 与本文件；未碰任何 `src/**`、`static/**`、`templates/**`；未改 STATE/QUEUE/06-review-fixes.md/01-spec；未 commit/push/部署/改生产数据库/碰 OSS；未动无关脏文件与 `.venv/`。
- 测试口径：非前端 UI 类（后端提示词常量/构造函数字符串断言 + fixture 捕获；F5/R1-F4 复核为静态+行数+语法检查，无新增 UI 改动）。

### 覆盖摘要（逐条）

| 项 | 状态 | 证据指针 |
|---|---|---|
| **R1-F1（high）** 非前缀缓存分支 `language_directive` 与 incognito system 去掉 `entire response/summary`、改为正文语言 + 标题条件说明；前缀缓存分支一致；共享前缀字节不变 | **已实证 PASS** | 代码：`src/transcription_prompts.py:44-48` `_HEADING_RULE_NOTE`（条件式）、`:216-230` incognito user/system、`:248-252` off user directive、`:273-279` 前缀缓存后缀、`:285-289` off system；full diff 见「命令与输出原文」`# A`。用例：`tests/test_incognito_text_paths.py:125-146`（`[German-True]` 断言 system `summary body in German`、无 `entire summary`、标题说明存在）；`tests/test_transcription_prompts.py::test_incognito_summary_keeps_the_upstream_layout`、`_test_upstream_language_requirement_keeps_headings_fixed`、`_test_incognito_language_directive_keeps_headings_fixed`、`_test_prefix_cached_language_requirement_keeps_headings_fixed` PASS；目标 5 文件 59 passed。共享前缀：`SHARED_LLM_SYS_SHA` 与 HEAD 对比 `598c9fc97c8b5b65` 一致、`shared_user_prefix` 对比 True；fixture 共享前缀字节与 HEAD 一致（`ALL_INVARIANTS_OK`） |
| **R1-F2（medium）** `_HEADING_RULE_NOTE` 条件式不强加默认七节标题给自定义提示词；默认提示词仍受保护 | **已实证 PASS** | 代码：`src/transcription_prompts.py:44-48` 条件式短语 `If the summarization instructions define fixed section headings, keep them exactly as specified and do not translate them; otherwise translate headings with the summary.`；用例：`test_prefix_cached_custom_prompt_does_not_get_default_heading_rule`、`test_upstream_custom_prompt_does_not_get_default_heading_rule`、`test_incognito_custom_prompt_does_not_get_default_heading_rule`、`test_default_prompt_keeps_heading_rule_concrete_or_conditional` PASS；默认提示词标题规则保留（`test_chinese_and_english_headings_are_pinned` PASS） |
| **R1-F3（test_sync + fixture）** fixture 重生成，仅摘要相关变化、标题/翻译/说话人识别/共享前缀字节不变 | **已实证 PASS** | `CAPTURE_LLM_MESSAGES=1` 重生成：`1 passed, 1 skipped`；相对重生成前快照 diff 6 个叶子全部在 summary 消息（`/off/summary[0]/content`、`/off/summary[1]/content`、`/breakpoints_without_prefix_cache/summary[0]/content`、`/breakpoints_without_prefix_cache/summary[1]/content`、`/prefix_cache/summary[1]/content`、`/prefix_cache_with_breakpoints/summary[1]/content[1]/text`）；`NON_SUMMARY_CALLS_BYTES_IDENTICAL_TO_HEAD=True`、`SHARED_SYSTEM_AND_PREFIX_BYTES_IDENTICAL_TO_HEAD=True`、`ALL_INVARIANTS_OK`；`git diff --numstat` 为 6/6；`tests/test_llm_messages_unchanged.py` 2 项 PASS（正常模式逐字节一致 + 夹具自检） |
| **R1-F4（low）** `static/js/admin/main.js:1396` 无 `|| ''` 回落；豁免行数记录 | **已实证 PASS** | `grep`: `static/js/admin/main.js:1396: const originalDefaultPrompt = pageData.adminDefaultSummaryPrompt;`（无 `|| ''`）；`templates/admin.html:76` bootstrap 注入键、`src/api/admin.py:83,91` 注入常量仍在；`node --check static/js/admin/main.js` OK、`py_compile` OK；`git diff --numstat`: `src/api/admin.py +2/-0`、`templates/admin.html +1/-0`、`static/js/admin/main.js +4/-7`；行数 3063 / 3306 / 3891（>500，属已批准 F5 + R1-F4 豁免）；`src/config/prompts.py` 84、`src/transcription_prompts.py` 302（≤500） |
| **R1-F6（用户新要求）** Speakers 名单 + 每人一两句 | **已实证 PASS** | `src/config/prompts.py:56`（`List each speaker ... Then, under each speaker, briefly summarize in one or two sentences what that speaker mainly said or argued. Keep each speaker short; do not expand on details.`）；与 01-spec 草案逐字一致 |
| **R1-F7（test_sync）** Speakers 断言 | **已实证 PASS** | 新增 `tests/test_default_summary_prompt.py::test_speakers_lists_each_speaker_with_a_brief_summary`（`list each speaker`、`names if known ... otherwise labels`、`under each speaker / each speaker ... summar`、`one or two sentences`、`what ... speaker ... said/argued`、`briefly/short`）PASS；旧单句不再是全部定义；`test_default_summary_prompt.py` 11 passed |
| **R1-F8（用户新要求）** Key Points 短段落写法 | **已实证 PASS** | `src/config/prompts.py:44`（`Write the main points of the meeting as short paragraphs, one per point. Start each point with a sentence that states it, then use two or three sentences for the background, key facts, figures or disagreements. Use as many points and as much length as the content needs; do not compress the points into short bullet phrases.`）；无 `short bullets` 残留；Rules 保留内容多不得太短 |
| **R1-F9（test_sync）** Key Points 断言 | **已实证 PASS** | 新增 `tests/test_default_summary_prompt.py::test_key_points_are_short_paragraphs_not_bullets`（`short paragraphs`、`one per point`、`two or three sentences`、`background`、`key facts/figures`、`disagreements`、`start each point with a sentence`、条数按内容、无 `short bullets`/`as short bullets`、无字数下限、Rules 保留 `do not make the summary too short`）PASS |
| `tests/test_incognito_text_paths.py:131` 旧正断言修订（AC-4 / R1-F1） | **已实证 PASS** | 原 `"You MUST generate the entire summary in German." in call["system"]` 改为断言 `summary body in German` 出现（told 时）、`entire summary` 不出现、`heading` 说明出现；按修订后文本，未迁就旧文案；`tests/test_incognito_text_paths.py` 21 passed |
| 回归：目标 5 文件 | **已实证 PASS** | 59 passed（`test_default_summary_prompt` 11、`test_prefix_cache_prompts` 7、`test_incognito_text_paths` 21、`test_transcription_prompts` 18、`test_llm_messages_unchanged` 2），0 failed |
| 回归：摘要解析/重生成 7 文件 | **已实证 PASS** | 111 passed，0 failed |
| 回归：受影响面 13 文件 | **已实证 PASS（1 既有基线）** | 319 passed, 1 failed（`test_localization::test_no_local_file_size_formatter`，既有 Windows 基线） |
| 回归：admin 面 3 文件 | **已实证 PASS（2 既有基线）** | 213 passed, 2 failed（`test_page_assets` 两条路径分隔符既有基线，已前轮在 HEAD 隔离 worktree 复现） |
| 回归：既有基线确认 2 文件 | **既有基线，非本 feature** | 149 passed, 7 failed（`test_secret_env` 5 + `test_cov_recordings_read` 音频 2） |
| 红线 C1/C2 扫描（feature 全部文档 + 本轮改动源码/测试/fixture + 证据 PNG） | **已实证 PASS** | 21 文件扫描，无盘符路径/家目录路径/本机用户名/仓库账号/密钥模式/bucket 命中；命中均为既有占位/公共默认/SVG 命名空间/文档扫描模式说明，详见「红线扫描」 |
| 人工 E2E / AC-7 正式环境动作（更新运行中提示词、重生成录音 2/3、点纸飞机更新 OSS） | **本机未实证** | 按边界未执行；保持前段人工 E2E 清单与「AC-7 另行征得用户同意」口径 |
| 数据形态覆盖 | **已实证（提示词文本层面）** | 短录音（`test_short_recording_allows_one_or_two_sentences`）、长会议（`test_substantial_meeting_must_not_be_summarized_too_short`）、Key Points 短段落（`test_key_points_are_short_paragraphs_not_bullets`）、Speakers 每人总结（`test_speakers_lists_each_speaker_with_a_brief_summary`）、会议时间有/无（`test_meeting_time_comes_from_context_and_is_never_invented`）、fixture 4 模式（off/breakpoints/prefix_cache/prefix_cache+breakpoints）；本 feature 不涉数据迁移/破坏性删除，无回滚演练；真实模型输出待用户 E2E |

### fixture diff 摘要

- 方式：`CAPTURE_LLM_MESSAGES=1` 运行 `tests/test_llm_messages_unchanged.py`，写出成功（`1 passed, 1 skipped`，skip 原因 `fixture written`）。
- 相对重生成前快照：**6 个叶子变化，全部在 summary 消息**（均由 R1-F1/F2 语言指令 + 标题条件说明造成）：
  - `/off/summary[0]/content`：system 语言句 `generate the entire summary in French` + 旧固定标题规则说明 → `generate the summary body in French` + 条件式标题说明
  - `/breakpoints_without_prefix_cache/summary[0]/content`：同上（两条 off 模式仍完全一致）
  - `/off/summary[1]/content`：user 语言句 `The entire response must be in French.` → `If the summarization instructions define fixed section headings, keep them exactly as specified and do not translate them; otherwise translate headings with the summary.`
  - `/breakpoints_without_prefix_cache/summary[1]/content`：同上
  - `/prefix_cache/summary[1]/content`：`write the entire summary in French` + 旧固定标题规则说明 → `write the summary body in French` + 条件式标题说明
  - `/prefix_cache_with_breakpoints/summary[1]/content[1]/text`：同上（cache_control 之后的文本段）
- 字节不变核对（脚本对 HEAD 与重建前快照逐项断言，`ALL_INVARIANTS_OK`）：
  - 4 种模式下 `title`、`translation_segments`、`translation_plain_text`、`speaker_identification_contextual`、`speaker_identification_manual` 与 HEAD **完全一致**；
  - prefix_cache 两模式：`title[0]` / `summary[0]` 系统消息 == `SHARED_LLM_SYSTEM_MSG`（SHA 前缀 `598c9fc97c8b5b65`，与 HEAD 一致）；`title`/`summary` 共享 user 前缀（到 `"""\n\n`）字节一致且与 HEAD 一致；fixture 前缀等于 `shared_user_prefix(transcript)`；
  - off 两模式：summary user 消息中语言指令前的内容（转写块 + Summarization Instructions）与 HEAD 完全一致；
  - `git diff --numstat -- tests/fixtures/llm_messages/prefix_cache_layout.json` → `6 6`（相对 HEAD 含前轮 AC-6a 变化 + 本轮 R1 语言指令变化；相对重生成前快照为 6 个摘要叶子）。
- 未手改 fixture 内容。

### F5 / R1-F4 复核

```
$ grep -n "originalDefaultPrompt\|adminDefaultSummaryPrompt" static/js/admin/main.js templates/admin.html src/api/admin.py
static/js/admin/main.js:1396:                const originalDefaultPrompt = pageData.adminDefaultSummaryPrompt;
static/js/admin/main.js:2947:                        defaultSummaryPrompt.value = (promptSetting && promptSetting.value) || originalDefaultPrompt;
static/js/admin/main.js:3053:                    defaultSummaryPrompt.value = originalDefaultPrompt;
static/js/admin/main.js:3693:                    originalDefaultPrompt,
templates/admin.html:76:        'adminDefaultSummaryPrompt': admin_default_summary_prompt,
templates/admin.html:1939:<span v-if="defaultSummaryPrompt || originalDefaultPrompt" v-html="formatPromptPreview(defaultSummaryPrompt || originalDefaultPrompt)"></span>
（src/api/admin.py:83,91 局部注入 DEFAULT_SUMMARY_PROMPT；grep 未列出因不匹配上述两个变量名，已在 diff 中确认）
$ grep -n -E "Key Issues Discussed|Generate a comprehensive summary" static/js/admin/main.js templates/admin.html src/api/admin.py
（0 命中，旧硬编码模板已移除）
$ node --check static/js/admin/main.js
NODE_CHECK_OK
$ .venv/Scripts/python.exe -m py_compile src/api/admin.py src/config/prompts.py src/transcription_prompts.py
PY_COMPILE_OK
```

- R1-F4：`main.js:1396` 已无 `|| ''`（`pageData.adminDefaultSummaryPrompt` 直接取值，依赖模板注入）；`:2947` 合法边界回落保留（keep）。
- 豁免行数：`git diff --numstat`: `src/api/admin.py 2 0`、`templates/admin.html 1 0`、`static/js/admin/main.js 4 7`（F5 为 +7/-7，R1-F4 为 -1，合并为 +7/-8；文件行数 3063 / 3306 / 3891，属用户已批准 F5 + R1-F4 豁免）。
- `src/config/prompts.py` 84 行、`src/transcription_prompts.py` 302 行（≤500）；两文件 diff 仅注释/字符串字面量，无新增控制流嵌套/配置项/env。
- F5 页面行为与真实浏览器核对沿用前轮「CP3 最终复验（cp3_verify）」段结论（本轮 R1-F4 仅删除一个不可达回落，未改页面结构/交互；本轮未重复启动浏览器）。

### 红线扫描

- 扫描范围（21 文件）：feature 目录全部 10 个文本文件（`00-requirement.md`、`01-spec.md`、`04-impl/T01-notes.md`、`05-tests.md`、`06-review-fixes.md`、`06-review-logic.json`、`06-review-logic-R1.json`、`06-review-spec.json`、`06-review-spec-R1.json`、`STATE.md`）+ 本轮涉及源码/测试/fixture 11 个（`src/config/prompts.py`、`src/transcription_prompts.py`、`src/api/admin.py`、`templates/admin.html`、`static/js/admin/main.js`、`tests/test_default_summary_prompt.py`、`tests/test_prefix_cache_prompts.py`、`tests/test_transcription_prompts.py`、`tests/test_incognito_text_paths.py`、`tests/test_llm_messages_unchanged.py`、`tests/fixtures/llm_messages/prefix_cache_layout.json`）+ 证据 PNG 2 张（字节检索：0 命中）。
- 扫描模式：盘符路径、UNC 路径、家目录（`/Users/`、`/home/`、`Users\`）、本机用户名/仓库账号、URL、IPv4、localhost/`0.0.0.0`、端口写法、桶名/云端点（`oss-`、`s3://`、`gs://`、`bucket`、`aliyuncs`、`amazonaws`、`myhuaweicloud`、`oss://`、`.oss.`）、密钥模式（`sk-`、`AKIA`、`LTAI`、`ghp_`、`AIza`、私钥头）、邮箱。
- 结果：**PASS（无红线命中）**
  - 盘符/UNC 路径：文档/代码/测试 0 命中（仅扫描脚本正则自身与文档说明文字未写入）；本机用户名/仓库账号：0 命中；密钥模式：0 命中；端口/IPv4 真实地址：0 命中。
  - 命中并复核为合法既有内容：
    - URL：`templates/admin.html:53,60` 既有内联 SVG `http://www.w3.org/2000/svg` 命名空间；`templates/admin.html:1600` 既有公开文档链接；`templates/admin.html:2426`、`static/js/admin/main.js:913` 既有公开默认占位 `https://openrouter.ai/api/v1`；`tests/test_prefix_cache_prompts.py:290` 既有测试占位 `https://openrouter.example/api/v1`；`05-tests.md` 命中为扫描模式说明文字。
    - 邮箱仅既有测试占位 `prefix_cache_test@local.test` 与 `*@local.test`。
    - `docs/devflow/summary-prompt-redesign/STATE.md:26` 的 `oss-import-speedup` 为待办名称，非桶名。
    - 文档中 `/Users/`、`/home/`、localhost、桶名、密钥模式的命中均在既有「扫描模式」说明文字内（`05-tests.md:340,471,472` 等），非环境标识。
  - 本段未写入任何本机路径、用户名、端口或临时目录；临时脚本在系统临时目录运行，未入库。

### 命令与输出原文

环境：Windows 11 + Git Bash；`<venv-python>` = `.venv/Scripts/python.exe`（Python 3.12）；仓库外临时目录内存 POSIX shim（`fcntl.flock`/`os.geteuid`/`os.O_NOFOLLOW`，不落盘、不改 conftest/pytest.ini，用完已删）；`PYTHONUTF8=1 PYTHONIOENCODING=utf-8`。

```
# 0) 改动前目标 5 文件（确认 ③ 上一轮遗留 2 条计划内红）
$ <venv-python> <temp-shim> tests/test_default_summary_prompt.py tests/test_prefix_cache_prompts.py tests/test_incognito_text_paths.py tests/test_transcription_prompts.py tests/test_llm_messages_unchanged.py -q --tb=line -p no:warnings
FAILED tests/test_incognito_text_paths.py::test_the_summary_is_asked_in_the_users_output_language_when_one_is_set[German-True]
FAILED tests/test_llm_messages_unchanged.py::test_llm_messages_are_identical_to_the_capture_from_master
2 failed, 55 passed in 7.85s

# 1) fixture 重生成
$ CAPTURE_LLM_MESSAGES=1 <venv-python> <temp-shim> tests/test_llm_messages_unchanged.py -q --tb=short -p no:warnings -rs
s.                                                                       [100%]
SKIPPED [1] tests\test_llm_messages_unchanged.py:202: fixture written
1 passed, 1 skipped in 5.87s

# 2) fixture 不变式脚本（HEAD/重建前快照/重生成后对比）
BEFORE_VS_AFTER_DIFF ['/breakpoints_without_prefix_cache/summary[0]/content', '/breakpoints_without_prefix_cache/summary[1]/content', '/off/summary[0]/content', '/off/summary[1]/content', '/prefix_cache/summary[1]/content', '/prefix_cache_with_breakpoints/summary[1]/content[1]/text']
HEAD_VS_AFTER_DIFF [同上 6 个叶子]
ALL_CHANGED_IN_SUMMARY= True
NON_SUMMARY_CALLS_BYTES_IDENTICAL_TO_HEAD= True
SHARED_SYSTEM_AND_PREFIX_BYTES_IDENTICAL_TO_HEAD= True
FIXTURE_PREFIX_EQUALS_shared_user_prefix= True
OFF_USER_SUMMARY_ONLY_LANGUAGE_TAIL_CHANGED= True
LANGUAGE_DIRECTIVES_NEW_AND_NO_ENTIRE= True
SHARED_SYS_SHA= 598c9fc97c8b5b65
ALL_INVARIANTS_OK
$ git diff --numstat -- tests/fixtures/llm_messages/prefix_cache_layout.json
6	6	tests/fixtures/llm_messages/prefix_cache_layout.json

# 3) 共享前缀字节对比 HEAD
$ <venv-python> -c "...load HEAD copy of transcription_prompts.py vs current..."
HEAD_SYS_SHA 598c9fc97c8b5b65
CUR_SYS_SHA  598c9fc97c8b5b65
SYS_EQ True
PREFIX_EQ_T1 True
PREFIX_EQ_T2 True

# 4) 目标 5 文件（修订完成后）
$ <venv-python> <temp-shim> tests/test_default_summary_prompt.py tests/test_prefix_cache_prompts.py tests/test_incognito_text_paths.py tests/test_transcription_prompts.py tests/test_llm_messages_unchanged.py -q --tb=short -p no:warnings
...........................................................              [100%]
59 passed in 9.89s

# 5) 摘要解析/重生成 7 文件
$ <venv-python> <temp-shim> tests/test_summary_prompt_used.py tests/test_regenerate_summary_prompt.py tests/test_prompt_resolution.py tests/test_prompt_variables.py tests/test_prompt_variables_integration.py tests/test_title_prompt.py tests/test_summary_notes.py -q --tb=short -p no:warnings
........................................................................ [ 64%]
.......................................                                  [100%]
111 passed in 11.61s

# 6) 受影响面 13 文件
$ <venv-python> <temp-shim> tests/test_localization.py tests/test_system_settings_owner.py tests/test_config_authz.py tests/test_admin_hotwords_and_bugfixes.py tests/test_folder_settings_off.py tests/test_incognito_log_privacy.py tests/test_local_dates_in_text.py tests/test_tag_apply_paths.py tests/test_summary_job_after_transcript.py tests/test_summary_skip_status.py tests/test_empty_summary_reply.py tests/test_events_without_summary.py tests/test_gap_system_settings.py -q --tb=line -p no:warnings
FAILED tests/test_localization.py::test_no_local_file_size_formatter - Assert...
1 failed, 319 passed in 45.21s

# 7) admin 面 3 文件
$ <venv-python> <temp-shim> tests/test_cov_admin.py tests/test_admin_template_nesting.py tests/test_page_assets.py -q --tb=line -p no:warnings
FAILED tests/test_page_assets.py::test_format_detection_is_declared_once_in_the_include_of_every_page
FAILED tests/test_page_assets.py::test_one_apply_theme_definition_is_shared_by_every_page
2 failed, 213 passed in 14.47s

# 8) 既有基线确认 2 文件
$ <venv-python> <temp-shim> tests/test_secret_env.py tests/test_cov_recordings_read.py -q --tb=line -p no:warnings
FAILED tests/test_secret_env.py::test_the_secrets_read_at_import_time_come_from_their_files
FAILED tests/test_secret_env.py::test_the_entrypoint_creates_the_admin_with_a_password_file_too[extra0-True]
FAILED tests/test_secret_env.py::test_the_entrypoint_creates_the_admin_with_a_password_file_too[extra1-True]
FAILED tests/test_secret_env.py::test_the_entrypoint_creates_the_admin_with_a_password_file_too[extra2-False]
FAILED tests/test_secret_env.py::test_a_real_start_with_a_missing_key_file_exits_without_a_traceback
FAILED tests/test_cov_recordings_read.py::test_audio_local_send_file - Permis...
FAILED tests/test_cov_recordings_read.py::test_audio_download_secure_filename
7 failed, 149 passed in 23.65s

# 9) F5/R1-F4 静态与语法
（见「F5 / R1-F4 复核」：grep 无旧模板、main.js:1396 无 || ''、NODE_CHECK_OK、PY_COMPILE_OK、numstat 2/0 + 1/0 + 4/7、wc 84/302/3063/3306/3891）
```

### 本轮测试改动（仅测试与本文件）

| 文件 | 改动 | 对应 |
|---|---|---|
| `tests/test_default_summary_prompt.py` | 新增 `test_speakers_lists_each_speaker_with_a_brief_summary`（名单 + 每人一两句 + brief） | R1-F7 |
| `tests/test_default_summary_prompt.py` | 新增 `test_key_points_are_short_paragraphs_not_bullets`（short paragraphs、one per point、two or three sentences、background/key facts/figures/disagreements、起句点题、按内容伸缩、无 `short bullets`/`as short bullets`、无字数下限、Rules 保留 `do not make the summary too short`） | R1-F9 |
| `tests/test_incognito_text_paths.py` | `:131` 旧正断言 `You MUST generate the entire summary in German.` 改为 `summary body in German` + 无 `entire summary` + `heading` 说明存在（保留原有 R1-F1 断言） | R1-F1 / AC-4 |
| `tests/fixtures/llm_messages/prefix_cache_layout.json` | 以 `CAPTURE_LLM_MESSAGES=1` 重生成（仅 summary 6 叶变化） | R1-F3 |
| `docs/devflow/summary-prompt-redesign/05-tests.md` | 追加本段 | — |

### FAIL 记录

- **本 feature 改动产生的 FAIL：无**（0 FAIL / 0 BLOCKED）。
- 既有 Windows 基线（与本 feature 无关，同前段口径）：`test_localization::test_no_local_file_size_formatter` 1 条、`test_page_assets` 路径分隔符 2 条（前轮 HEAD 已复现）、`test_secret_env` 5 条、`test_cov_recordings_read` 音频 2 条。
- BLOCKED：无。

### 人工 E2E 清单

保持前段「CP3 最终复验（cp3_verify）」的人工 E2E 清单（AC-7 本机未实证），并补充本轮 R1 新口径：
- 长会议（录音 2）重新生成后：要点（Key Points）为短段落写法（每条一句点题 + 两三句背景/关键事实/数据），不是短语式 bullet；发言人为名单 + 每人一两句总结；内容多时不过短。
- 短录音（录音 3）：整篇一两句带过，不写分节标题、不凑内容。
- 其它（会议时间、不编造、语言与标题固定规则、运行中设置更新、OSS 纸飞机更新、后台/账户页）同前段清单；AC-7 动作执行前需用户明确同意。

### notes（给队长/用户）

1. **fixture 重生成**：已执行 `CAPTURE_LLM_MESSAGES=1`；相对重生成前快照仅 6 个 summary 叶子变化（R1-F1/F2 语言指令与标题条件说明），非摘要消息（标题/翻译/说话人识别）与共享前缀与 HEAD 字节一致；未手改 fixture。
2. **③ 本轮只改测试与本文件**：`tests/test_default_summary_prompt.py`、`tests/test_incognito_text_paths.py`、`tests/fixtures/llm_messages/prefix_cache_layout.json`、`05-tests.md`；未改 `src/**`、`static/**`、`templates/**`、STATE/QUEUE/06-review-fixes/01-spec/06-review-*-R1.json；未 commit/push/部署/改生产数据库/碰 OSS；未动无关脏文件与 `.venv/`。
3. **R1-F1 复核**：`src/transcription_prompts.py` 三路径（off user、incognito system/user、前缀缓存后缀）已无 `entire response/summary`，均用正文语言 + 条件式标题说明；共享前缀与标题提示词字节未变。incognito 系统消息现为 `You MUST write the summary body in {lang}. {_HEADING_RULE_NOTE}`，`tests/test_incognito_text_paths.py:131` 已按新文本与 AC-4 修订，未迁就旧文案。
4. **R1-F2 复核**：`_HEADING_RULE_NOTE` 为条件式，默认提示词自身标题规则不变（仍受保护），自定义提示词不被强加七节标题；三条构造路径用例全绿。
5. **R1-F4 复核**：`main.js:1396` 无 `|| ''`；豁免行数与 `node --check`/`py_compile` 已记录；F5 浏览器核对沿用前轮证据（本轮未重复启动浏览器）。
6. **R1-F6/F8 为新用户要求**：Speakers 名单+每人一两句、Key Points 短段落，代码与 01-spec 草案逐字一致；对应测试断言 R1-F7/F9 已新增并 PASS；旧 `short bullets` 不再出现，Rules 保留内容多不得太短。
7. **既有 Windows 基线**保持同前段口径（`test_localization` 1、`test_page_assets` 2、`test_secret_env` 5、`test_cov_recordings_read` 2），无新增 FAIL；临时 shim 与脚本已清理。
8. **AC-7 仍未执行**（正式环境提示词更新、录音 2/3 重生成、OSS 摘要点纸飞机更新），需队长另行征得用户同意；本机未调用真实模型。

---

## 文档红线脱敏修正（2026-12-28，R2 critical/high 之后，用户裁决方案 A）

> 背景：CP3 R2 逻辑轴 critical / 业务轴 high：`STATE.md:25`（08:07:58 history）写入了真实容器名、宿主机挂载路径、容器编排目录 .env 备份文件名等部署标识（违反 C1/C2）；05-tests 的红线扫描模式未覆盖这些类别导致假 PASS。用户选方案 A：原地脱敏 + 追加脱敏记录。

- 已脱敏：`STATE.md:25` 敏感字样改为通用占位，并在该条末尾注明「[2026-12-28 10:30 按 C1/C2 脱敏改写 …]」；`01-spec.md` AC-7 的容器内配置文件路径改为通用说法；`06-review-logic-R2.json` / `06-review-spec-R2.json` 中引用原 finding 的同类字样也替换为通用占位（JSON 仍合法）；本文件 5 处 `SUMMARY_MAX_TOKENS` 旧值 8000 已同步为 32000（R2 low）。
- **红线扫描模式补全**：新增类别——容器名（正式环境应用容器名）、容器编排/部署路径与备份文件名（宿主机挂载路径、compose 目录备份文件、容器内 `.env` 路径等部署编排过程字样）。
- **重扫结果**：本 feature 目录下全部文档/JSON/代码/测试/fixture 再扫：C1/C2 敏感类别 0 命中（其余 feature 目录既有遗留不在本轮范围，按现状保留）。扫描输出不抄录具体值。

### 2026-12-29 再次脱敏（监工巡检发现 STATE 部署记录）

- `STATE.md` 2026-12-29 01:20 的部署记录原写入容器内路径/进程信息（违反 C1/C2），已改为通用占位；同时对 feature 目录全部文档/JSON 用扩展后的红线模式重扫（容器名、容器内路径、进程名、挂载路径、备份文件名、docker 字样）：0 命中。
- 无代码/测试改动。
