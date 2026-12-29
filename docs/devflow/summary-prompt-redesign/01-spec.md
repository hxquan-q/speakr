# 01 规格（summary-prompt-redesign）

> 档位：**light（L 档，待 CP1 用户确认）**。预估改动 2 个文件（`src/config/prompts.py` 的默认提示词常量 + 对应测试），无新增/变更对外接口、无数据结构迁移、不涉红线新逻辑、一票可完成。L 档跳过 design 与 CP2，方案即下方「改动方案」。

## 用户故事

作为使用 Speakr 的管理员/用户，我希望默认生成的摘要只讲会议本身：会议时间、主题、要点、结论、下一步、建议、发言人；内容少时允许一句话带过，不要硬凑成长篇报告；内容多时摘要要足够详细，不要太短。

## 验收标准（AC）

- **AC-1 新默认摘要提示词**（CP3 修订 F1–F4，R1 修订 R1-F1/R1-F2/R1-F6/R1-F8）：`src/config/prompts.py` 的 `DEFAULT_SUMMARY_PROMPT` 为新文本（见下方「新提示词草案」）。正文跟随输出语言（由系统给出的输出语言要求，未给出时跟随转写语言）；分节标题按规则固定、不随输出语言翻译：中文输出固定用「会议时间 / 会议主题 / 要点 / 结论 / 下一步 / 建议 / 发言人」，其他语言（含英语、法语等）固定用英文标题 Meeting Time / Topic / Key Points / Conclusions / Next Steps / Suggestions / Speakers。要求按顺序输出七个分节：会议时间、会议主题、要点、结论、下一步、建议、发言人。会议时间取自系统上下文里的 `Recording date` / `Recording time (local)` 字段（不是 `Current date`），只有日期时只写日期不写时间，两者都没有时写会议时间未给出/未指定（接受自然翻译，不写死「未注明」）、不得编造日期或时间。只用转写实际内容与上下文、不编造。发言人小节按发言人逐一简单总结其表达的主要内容/观点（每人一两句、不展开太多）。建议（Suggestions）是基于讨论给团队或组织者的实际建议，只是建议，不得写成会议里的事实或决议；讨论内容不足以给建议时写一行说明未提及。录音很短、内容很少时用一两句话代替七个分节（不写分节标题、不凑内容）；**会议内容够多时不得写得太短**，各分节要覆盖足够细节（背景目标、每个要点及关键事实/数据、结论、下一步、建议），不得为简短而删内容；**要点（Key Points）是会议总结的主体，每条用短段落写**：先用一句点题，再用两三句展开背景、关键事实/数据/分歧，条数与篇幅按内容多少自然伸缩（不规定字数下限）；提示词不设字数上限（实际长度仍受 `SUMMARY_MAX_TOKENS` 限制）；提示词正文不硬编码输出语言。
- **AC-2 新文本生效路径一致**：新库初始化的 `admin_default_summary_prompt` 种子、无任何提示词设置时的回退（`resolve_summary_prompt_detail` 的 `default` 分支、incognito 摘要回退）、后台/账户页「默认提示词」展示的回退值均为新文本（同一常量，引用一致）。
- **AC-3 测试同步**：`tests/test_default_summary_prompt.py` 的章节断言改为新分节；既有相关测试（prefix cache、incognito text paths 等）全部通过，无新增失败。
- **AC-4 语言跟随用户输出语言**（CP3 修订 F1，R1 修订 R1-F1/F2）：摘要正文跟随用户输出语言（既有 `Language Requirement` 指令保留；非前缀缓存分支与 incognito 系统消息的语言指令同样只要求正文跟随输出语言）；分节标题按规则固定——中文输出用中文标题、其他语言（含英语、法语等）用英文标题，不在任何语言指令中要求翻译标题（删除「entire response / entire summary」式措辞）；标题规则说明为条件式（`_HEADING_RULE_NOTE`），只保护提示词自行规定的固定标题、不强加给自定义提示词；提示词正文不硬编码中文/英文输出，不改变语言机制。
- **AC-5 优先级与流程不变**：提示词解析优先级（标签 > 文件夹 > 用户个人 > 系统设置 `admin_default_summary_prompt` > 代码默认）不变；重新生成摘要、摘要弹窗、自动摘要流程不变；不引入新配置项/env。
- **AC-6 不回归**：既有测试通过（Windows 既有基线失败除外）；修改文件物理行数 ≤500、控制流嵌套 ≤3 层；不违反 `docs/devflow/CONSTRAINTS.md` C1/C2（文档/代码/提交不含真实地址、端口、桶名、密钥、本机路径）。
- **AC-6a 系统消息措辞（待 CP1 决定）**：`build_summary_prompt` 中非前缀缓存分支的系统消息「generates comprehensive summaries」与前缀缓存分支「produce a comprehensive Markdown summary」与「短录音一句话、不凑长度」措辞冲突；若 CP1 决定顺手改，须同步 `tests/fixtures/llm_messages/prefix_cache_layout.json` 与 `tests/test_prefix_cache_prompts.py` 断言（前缀缓存布局前缀须在标题与摘要两处字节一致，只改摘要后缀文案即可）。若不改，记为「已知残留」不阻断。
- **AC-7 正式环境切换与重新生成（运维动作，执行前需用户明确同意）**：正式环境 `system_setting.admin_default_summary_prompt` 更新为新提示词（已有库 `init_db` 只在缺行时写入，不会自动更新，必须显式更新运行设置）；正式环境 `SUMMARY_MAX_TOKENS` 由 8000 改为 32000（容器级环境变量，需改容器编排配置后重建容器生效，不在应用内配置文件；用户 2026-12-28 确认；2026-12-28 08:10 已改并重建容器生效）；摘要重新生成由用户在前端自行选择录音操作（2026-12-29 用户确认；队长不代点、不指定录音）；重生成后用户如需更新 OSS 上的摘要 md，在页面点对应录音的纸飞机（内容变了会重新写，不算重复）；不动其他录音与数据，不改其他 OSS 文件。执行状态：`admin_default_summary_prompt` 已由用户 2026-12-29 01:27 在管理后台保存为新版（2712 字符，与部署常量一致）；代码已部署正式环境（2026-12-29，未合并，待用户看效果决定）。

## 新提示词草案（写入 `DEFAULT_SUMMARY_PROMPT`，请 CP1 确认文字）

```text
Summarize this meeting in Markdown. Use these sections in this order, unless the recording is very short and has little content (see Rules).

Write the body of every section in the output language required by the system, if one is given; if none is given, use the language of the transcript. The section headings follow this fixed rule and are not translated: when the output language is Chinese, use exactly these headings: 会议时间 / 会议主题 / 要点 / 结论 / 下一步 / 建议 / 发言人; for any other language, use the headings Meeting Time / Topic / Key Points / Conclusions / Next Steps / Suggestions / Speakers.

## Meeting Time
The date and time of the meeting, taken from the Recording date and Recording time (local) fields in the context above. If only the date is given, write only the date without a time. If neither is given, state that the meeting time is not specified. Never invent a date or time, and do not use the Current date instead.

## Topic
What the meeting was about, in one or two sentences.

## Key Points
Write the main points of the meeting as short paragraphs, one per point. Start each point with a sentence that states it, then use two or three sentences for the background, key facts, figures or disagreements. Use as many points and as much length as the content needs; do not compress the points into short bullet phrases.

## Conclusions
What was decided or concluded. If nothing was concluded, say so in one line.

## Next Steps
Actions, owners and follow-ups that were mentioned. If none were mentioned, say so in one line.

## Suggestions
A few practical suggestions for the team or organizer, based on the discussion. These are suggestions only: never present them as facts or decisions made in the meeting. If the discussion gives no basis for suggestions, say so in one line.

## Speakers
List each speaker who appears in the transcript (use their names if known, otherwise their labels). Then, under each speaker, briefly summarize in one or two sentences what that speaker mainly said or argued. Keep each speaker short; do not expand on details.

Rules:
- Use only what the transcript and context say. Never invent details, decisions, owners, tasks or dates.
- If the recording is very short and has little content, write one or two sentences instead of the seven sections, with no section headings, and do not pad the summary.
- If the meeting content is substantial, do not make the summary too short: cover every section with enough detail (goals and background, each main point with its key facts/figures/nuances, conclusions, next steps, suggestions), and do not drop content to keep it brief.
- There is no word limit in this prompt: be as detailed as the content requires, and no more.
```

（本草案为 CP1 确认后经 CP3 F1–F4、R1-F1/F2/F6/F8 修订的当前文本；Speakers 段按用户 2026-12-28 新要求改为名单+每人一两句总结；Key Points 段按 R1-F8 改为短段落、每条先用一句点题再用两三句展开。）

## 改动方案（L 档）

- **模块划分**：`src/config/prompts.py` 只改 `DEFAULT_SUMMARY_PROMPT` 字符串及其上方注释（说明分节与短录音一句话规则）；同步 `tests/test_default_summary_prompt.py` 的章节断言（新章节名），必要时补一条「短录音/不编造/无字数上限」措辞断言。
- **代码约束豁免申请（CP3 修复轮，用户 2026-12-28 05:41 批准）**：F5 需修改 `static/js/admin/main.js`（3894 行）、`templates/admin.html`（3305 行）与 `src/api/admin.py`（3061 行），三文件均超全局 500 行上限；豁免仅限本轮对这三个文件的小改动（删旧 `originalDefaultPrompt` 硬编码、预览/重置回退取服务端新默认，约 ±8 行；不改动其它逻辑、不新增控制流）。用户 2026-12-28 补确认：F5 豁免含 `src/api/admin.py` 的 2 行改动（admin() 传入 `DEFAULT_SUMMARY_PROMPT`）。R1 复审 defense_audit R1-F4（`static/js/admin/main.js:1396` 删 `|| ''` 不可达回落，约 −1 处）已获用户 2026-12-28 09:00 批准扩充豁免：F5 + R1-F4（只删 `|| ''`，不改其它逻辑）。
- **复用的既有机制**：`resolve_summary_prompt_detail` 等解析逻辑不改；`queue_summary_reprocess` 重新生成入口不改；`admin_default_summary_prompt` 后台更新接口不改。
- **不改的内容**：`templates/admin.html` / `static/js/account/main.js` 的模板说明文字不改；`tests/fixtures/llm_messages/prefix_cache_layout.json` 不改（除非 CP1 批准 AC-6a 改系统消息措辞）。

## 风险标记

- 用户可见文案：**是**（摘要正文与分节标题）。
- 共享模块：**是**（`src/config/prompts.py` 被 init_db / processing / auth / summary_prompt 共用）。
- 红线：见 `docs/devflow/CONSTRAINTS.md`（C1/C2）。
- 其余（权限 / 数据迁移 / 破坏性删除 / 并发 / 对外接口 / 用户可见 UI）：无。
- （标准档下因此走 full 初审；L 档同样保留 ③④ 角色分离与 CP3。）

## 待 CP1 确认的取舍

1. 新提示词草案文字与分节名称是否 OK（中文固定标题「会议时间 / 会议主题 / 要点 / 结论 / 下一步 / 建议 / 发言人」，其他语言英文标题）。
2. 档位 L（跳过 design/CP2；一票 T01）。
3. **长度限制的现实边界（用户已同意，后更新为 32000）**：`SUMMARY_MAX_TOKENS` 正式环境原为 8000（容器级 env）；摘要过长被截断会判「摘要生成失败」。**2026-12-28 用户定为 32000**（需改容器环境后重建容器生效），已执行。
4. 是否保留「不编造 / 短录音一句话 / 内容多不写太短」三条规则（推荐保留，分别针对「一句话生成大量垃圾」和「内容多摘要太短」；长度按内容多少自然伸缩）。
5. **系统消息措辞是否顺手改**（AC-6a）：`build_summary_prompt` 的「comprehensive summaries」两处、「produce a comprehensive Markdown summary」一处，与「短录音一句话、不凑长度」冲突；改的话同步 `prefix_cache_layout.json` 与 `test_prefix_cache_prompts.py`。默认不改，记为已知残留。
6. AC-7 的正式环境执行（详见主条 AC-7，已随用户 2026-12-29 确认更新）：`SUMMARY_MAX_TOKENS` 已设 32000；`admin_default_summary_prompt` 已由用户在管理后台保存为新版（2712 字符）；摘要重新生成由用户在前端自行选择录音（队长不代点）；OSS 上的摘要需用户点对应录音纸飞机才更新。
7. **会议时间的来源（用户已确认）**：OSS 导入的录音（如录音 3）`meeting_date` 已由文件名 `20261224140055` 自动解析（`_ingest_form` 只传 `file_last_modified`；`parse_filename_date` 只在用户开启「按文件名解析日期」时生效——正式环境管理员是否开启待核实，但录音 3 的库里值确为主文件名日期）——摘要「会议时间」取系统上下文里的这个会议时间；手动上传的录音（如录音 2）没有 OSS 命名会议时间时写「未给出/未指定」（接受模型自然翻译，不写死「未注明」字面量；以 AC-1 为准），不拿上传时间/创建时间填。长度按内容多少自然伸缩（用户确认）。

## 开发基线

- 分支出：从最新 `master@62028f1` 切 `feat/summary-prompt-redesign`。
- 工作区注意：主工作区有 STATE/QUEUE 交接文档未提交、其余 5 个文件为换行符差异勿提交；`.venv/` 未忽略勿 `git add -A`。
- 提交/推送/合并/部署/生产数据改动均需用户明确同意；不自行提交。
