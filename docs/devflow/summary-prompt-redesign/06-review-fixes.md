# CP3 修复清单（summary-prompt-redesign）

review_base: 62028f1926cc88e0cba91929aac06b19b2e05374
review_axis: dual

> 用户 2026-12-28 05:25 「放行」圈定：F1–F7 全部本票修。
> open_question 1（无会议时间措辞）：按队长建议**接受自然翻译**——提示词保持英文 "state that it is not specified"，中文输出时模型译成「未说明/未指定」即可，不把「未注明」写死进提示词；01-spec 的 AC-1 与 05-tests 人工 E2E 口径同步改为此说法。
> open_question 2（`templates/admin.html`、`static/js/account/main.js` 的静态系统消息预览仍为旧措辞）：**本轮不改**，记已知残留（仅说明性预览，不影响实际生成；要改另行开票）。
> 排除区（与 feature 无关的脏文件，复审可 skipped+原因）：`docs/devflow/QUEUE.md`、`docs/devflow/delivery-platform-sync/00-requirement.md`（仅换行符差异）、`docs/devflow/delivery-platform-sync/STATE.md`（前 feature 交接更新）、`docs/devflow/delivery-platform-sync/06-review-logic.json`、`06-review-logic-R1.json`、`06-review-spec.json`、`06-review-spec-R1.json`（仅换行符差异）、`.venv/**`（未跟踪虚拟环境）。

| # | 来源 | 出自轴 | severity | 涉及文件 | 修复类型 | fix_owner | 豁免/waiver |
|---|---|---|---|---|---|---|---|
| F1 | finding | logic #1（业务轴无） | medium | src/config/prompts.py | behavior | implementer | no |
| F2 | finding | logic #2 | medium | src/config/prompts.py | behavior | implementer | no |
| F3 | finding | logic #3 | medium | src/config/prompts.py | behavior | implementer | no |
| F4 | finding | logic #4 | medium | src/config/prompts.py | behavior | implementer | no |
| F5 | finding | logic #5 = spec #1（同处） | medium | static/js/admin/main.js, templates/admin.html, src/api/admin.py | behavior | implementer | no（三文件超500行，用户已批准 F5 代码约束豁免） |
| F6 | finding | logic #6 = spec #2（同处） | high | docs/devflow/summary-prompt-redesign/00-requirement.md, docs/devflow/summary-prompt-redesign/05-tests.md（红线扫描口径） | internal_doc | implementer（队长已改 00；05-tests 由③补扫） | no |
| F7 | finding | logic #7 | low | tests/test_default_summary_prompt.py | behavior | tester | no |

## 修复说明

- **F1（逻辑轴 #1）**：非中英语言（如法语）标题冲突。改 `DEFAULT_SUMMARY_PROMPT` 开头：正文用系统输出语言（无则跟随转写语言）；标题按规则固定——中文输出用「会议时间 / 会议主题 / 要点 / 结论 / 下一步 / 建议 / 发言人」，其他语言（含英语、法语等）用英文标题 Meeting Time / Topic / Key Points / Conclusions / Next Steps / Suggestions / Speakers；同时 `build_summary_prompt` / `build_incognito_summary_prompt` 的 `Language Requirement` 语句注明「分节标题按提示词规则（中文标题/英文标题）保留，不翻译」。
- **F2（逻辑轴 #2）**：Meeting Time 段改为：会议时间取自上下文里的 `Recording date` / `Recording time (local)` 字段（不是 `Current date`）；只有日期时只写日期不写时间；两者都没有时写会议时间未给出；不得编造日期或时间。
- **F3（逻辑轴 #3）**：Suggestions 段改为：基于讨论给团队/组织者几条实际建议（只是建议，不要写成会议里的事实或决议）；讨论内容不足以给建议时写一行说明未提及。
- **F4（逻辑轴 #4）**：短录音规则明确：录音很短、内容很少时用一两句话代替七个分节（不写分节标题、不凑内容）；开头改为「按顺序使用这些分节，除非录音很短（见 Rules）」。
- **F1–F4 同步**：`src/config/prompts.py` 注释、`docs/devflow/summary-prompt-redesign/01-spec.md` 的 AC-1 与「新提示词草案」段落、AC-4（语言：正文跟随输出语言；标题按规则固定，不在 `Language Requirement` 强迫翻译）同步更新。提示词保持英文正文。
- **F5（逻辑轴 #5 / 业务轴 #1）**：**代码约束豁免（用户 2026-12-28 05:41「批准」，后补确认含 `src/api/admin.py`）：允许本轮修改 `static/js/admin/main.js`（3894 行）、`templates/admin.html`（3305 行）与 `src/api/admin.py`（3061 行），仅限 F5 小改动（删旧 `originalDefaultPrompt` 硬编码、预览/重置回退取服务端新默认，约 ±8 行，不改其它逻辑；admin.py 为 admin() 注入 `DEFAULT_SUMMARY_PROMPT` 的 2 行改动）。** `static/js/admin/main.js:1394` 的硬编码 `originalDefaultPrompt` 改为从服务端取新默认（页面已有 `GET /admin/settings` 返回 `admin_default_summary_prompt`；当保存值为空/缺失时需取到常量默认值——可让后端在 `admin_get_settings` 对 `admin_default_summary_prompt` 无保存值时返回常量，或由前端用已注入的 `admin_default_summary_prompt`（`src/api/system.py` 已放）填充，由实现者选最小改动方案）。`resetDefaultPrompt` 与 `templates/admin.html:1938` 预览回退均改为用该新默认值，不再有旧 comprehensive 模板。保存的 admin 覆盖值不变。
- **F6（high，两轴同处）**：00-requirement.md:42 本机路径已由队长改为「本地仓库根目录」；05-tests 的红线扫描覆盖范围说明由③补写（覆盖 feature 目录下全部文档 00/01/04-impl/05-tests/STATE 及代码/测试/fixture）。
- **F7（low）**：`tests/test_default_summary_prompt.py` 新增 AC-2 用例改为先 `assert saved is not None`、快照 `saved_value, saved_type` 到局部变量，`finally` 用快照恢复。
- 备注：测试断言（含新提示词文本断言、中文/英文标题、会议时间、建议、短录音代替七节、语言指令豁免标题、prefix_cache fixture 如措辞变化需重生成）由③在本轮一并同步并复跑；`tests/fixtures/llm_messages/prefix_cache_layout.json` 在系统消息/Language 语句变化时需用 `CAPTURE_LLM_MESSAGES=1` 重新生成（只摘要相关消息可变化，共享前缀必须字节不变）。

## 已知残留（不修）

- `templates/admin.html`（系统提示词预览段落）与 `static/js/account/main.js` 的 `SYSTEM_PROMPT_TEMPLATE` 静态说明文字仍为旧「comprehensive」措辞：仅后台/账户页说明性预览文案，不影响实际生成的提示词与摘要；用户同意本轮不改，另行开票。
- AC-7 正式环境动作（更新 `admin_default_summary_prompt`、设 `SUMMARY_MAX_TOKENS=32000`（2026-12-28 用户定为 32000，已改容器环境并重建容器生效）、重新生成录音 2/3、用户点纸飞机更新 OSS 摘要）不在本轮修复范围，CP3 闭环后由队长另行征得用户同意执行。

---

## fix_round=2（R1 复审后）

> 触发：CP3 R1 复审（委托、新上下文）逻辑轴 1 新增 medium（+2 条 defense_audit）、业务轴 1 新增 high + 1 medium。按结案正本「复审出新 critical/high → 按 fix_owner 回②再修，fix_round+1 → 修复段后最终 cp3_verify → 复审」执行，**不因用户「从简」跳过**。
> 来源：`06-review-logic-R1.json`、`06-review-spec-R1.json`（两轴均 `review_base=62028f1926cc88e0cba91929aac06b19b2e05374`）。

| # | 来源 | 出自轴 | severity | 涉及文件 | 修复类型 | fix_owner | 豁免/waiver |
|---|---|---|---|---|---|---|---|
| R1-F1 | finding | spec R1 #1（high, wrong_impl） | high | src/transcription_prompts.py | behavior | implementer | no |
| R1-F2 | finding | logic R1 #1 = spec R1 #2（同处） | medium | src/transcription_prompts.py | behavior | implementer | no |
| R1-F3 | test_sync | 随 R1-F1/F2 | — | tests/test_transcription_prompts.py, tests/test_incognito_text_paths.py, tests/test_default_summary_prompt.py, tests/fixtures/llm_messages/prefix_cache_layout.json | behavior | tester | no |
| R1-F6 | 用户新要求（非 finding；用户 2026-12-28 向监工口头提出、经用户 AskUserQuestion 确认并进本轮） | — | — | src/config/prompts.py（Speakers 小节）、docs/devflow/summary-prompt-redesign/01-spec.md AC-1/草案 | behavior | implementer | no |
| R1-F7 | test_sync | 随 R1-F6 | — | tests/test_default_summary_prompt.py | behavior | tester | no |
| R1-F8 | 用户新要求（非 finding；用户 2026-12-28 向监工口头提出、经用户 AskUserQuestion 确认并进本轮） | — | — | src/config/prompts.py（Key Points 段）、docs/devflow/summary-prompt-redesign/01-spec.md AC-1/草案 | behavior | implementer | no |
| R1-F9 | test_sync | 随 R1-F8 | — | tests/test_default_summary_prompt.py（及 test_transcription_prompts.py 如受 DEFAULT 文本断言影响） | behavior | tester | no |
| R1-F4 | defense_audit | logic R1 DA#1 | low | static/js/admin/main.js:1396 | defense | implementer | 已批准扩充豁免（用户 2026-12-28 09:00 AskUserQuestion「批准扩充豁免」）：F5 豁免扩充覆盖删除 `|| ''`（约 -1 处） |
| R1-F5 | defense_audit | logic R1 DA#2 | low | static/js/admin/main.js:2947 | defense | none | keep（合法边界回落） |

### R1-F1（high）修复说明 —— 固定方案
`src/transcription_prompts.py`：
- 非前缀缓存分支（:245）`language_directive` 由 `IMPORTANT: You MUST provide the summary in {lang}. The entire response must be in {lang}.` 改为**正文用输出语言 + 标题按规则不翻译**的措辞（去掉「entire response」与标题规则冲突的表述），并在该分支也带标题豁免；
- `build_incognito_summary_prompt` system（:226）的 `You MUST generate the entire summary in {lang}.` 同样改为正文语言要求 + 标题豁免；
- 前缀缓存分支（:269-272）已有标题豁免，同步保持一致性；
- **共享前缀 `SHARED_LLM_SYSTEM_MSG` / `shared_user_prefix` 字节不变**。

### R1-F2（medium）修复说明 —— 固定方案（二选一钉死：**条件措辞**）
采用「条件措辞」而非「只在默认提示词附加」：
- `_HEADING_RULE_NOTE` 改为**条件式**：例如 "Keep any section headings exactly as the Summarization Instructions specify them (do not translate them); if the instructions do not fix headings, translate headings as part of the summary."（措辞由②定，但语义必须是条件式、不强加默认七节标题规则）；
- 这样默认提示词（其自身规定了中文/英文标题规则）仍受保护，自定义提示词不被强加七节标题；
- 同步更新 `src/transcription_prompts.py` 顶部注释说明。
（若②认为条件措辞与默认提示词的标题规则保护不足，须在 open questions 写清理由交队长，不得自换方案；未获队长确认前按条件措辞执行。）

### R1-F3（test_sync，tester）
- ③ 先写/改测试期望（修前红）；
- ② 改完后 ③ 在 cp3_verify 阶段用 `CAPTURE_LLM_MESSAGES=1` 重生成 `tests/fixtures/llm_messages/prefix_cache_layout.json`（只允许摘要相关叶子变化，共享前缀/标题/翻译/说话人字节不变），并复跑目标 5 文件 + 受影响面回归；
- 测试断言覆盖：非前缀缓存分支/incognito 不再含「entire response/entire summary」旧措辞且体现标题豁免；自定义提示词不被强加七节标题说明；默认提示词仍保留标题规则保护；共享前缀字节一致。

### R1-F6（用户新要求，不是 finding）—— Speakers 小节
用户原话（经监工转达）：「还有一个就是发言人这一块最好也保留 主要是发言人每个发言人表达的意思是哪些 简单总结一下就行 不要太多」。用户 AskUserQuestion 确认：并进本轮修复；格式=发言人名单（名字/标签）+ 每人一两句说了什么。`DEFAULT_SUMMARY_PROMPT` 的 Speakers 段由「The speakers who appear in the transcript (use their names if known, otherwise their labels).」改为：先列每个发言人（有名字用名字，否则用标签），再在每个发言人下用一两句简单总结他主要说了什么/主张什么，每人保持简短不展开。01-spec AC-1 与「新提示词草案」同步。

### R1-F8（用户新要求，不是 finding）—— Key Points 写成短段落
用户原话（经监工转达）：「没有对会议的总结吗？ 好像七节都是很少的内容？ 或者说是要点就是？ 要点这里我觉得笔墨可以适当多一点 你有什么不明确的事先问我」。用户 AskUserQuestion 确认：① 把「要点」(Key Points) 扩成会议总结的主体多写，不新增「会议总结」小节、主题保持一两句引子；② 每条用短段落：先用一句点题，再用两三句写背景、关键事实/数据/分歧，条数与长度按内容自然伸缩，不再用 short bullets 短语式条目；③ 并进本轮 fix_round=2。

`DEFAULT_SUMMARY_PROMPT` 的 `## Key Points` 段由 `The main points discussed, as short bullets.` 改为（英文正文，与 01-spec「新提示词草案」逐字一致）：
```
## Key Points
Write the main points of the meeting as short paragraphs, one per point. Start each point with a sentence that states it, then use two or three sentences for the background, key facts, figures or disagreements. Use as many points and as much length as the content needs; do not compress the points into short bullet phrases.
```
不设字数/字数下限；Rules 里既有「内容够多不得太短、各分节覆盖足够细节」与新的 Key Points 口径一致（"short bullets" 已去掉，矛盾消除）；Topic 的 "in one or two sentences" 与 Speakers 的一两句不改。

### R1-F4 / R1-F5（defense_audit，low）
- R1-F4 `static/js/admin/main.js:1396`：`pageData.adminDefaultSummaryPrompt || ''` —— 判为不可达回落（模板总会注入该键），删 `|| ''` 回落，直接依赖注入值；`fix_owner: implementer`。**豁免范围说明**：原 F5 豁免措辞仅限 F5 改动、不含 R1-F4；用户 2026-12-28 09:00 答「批准扩充豁免」，01-spec 豁免行改写为「F5 + R1-F4」并记 history；② 可施工（只删 `|| ''`，不改其它逻辑）。
- R1-F5 `static/js/admin/main.js:2947`：`(promptSetting && promptSetting.value) || originalDefaultPrompt` —— 合法边界回落（AC-2 无行/空值回退），keep，不修。

### 本轮派单顺序（串行，同一时刻只有一个会改代码的外勤）
1. ③ `cp3_test_double_fix`（先行：写/改测试期望与修前红；不改生产）
2. ② `cp3_fix`（R1-F1 high、R1-F2 medium、R1-F4 low；不改测试/fixture）
3. ③ `cp3_verify`（重生成 `tests/fixtures/llm_messages/prefix_cache_layout.json`、复核 R1-F3 绿、跑目标 5 文件 + 回归 + 共享前缀字节比对 + 红线扫描）
4. ④ R2 双轴复审（委托、新上下文，`review_axis: dual`；按 fixes.md `review_base=62028f1`）

### 本文件写入后
- `review_base` 沿用 `62028f1926cc88e0cba91929aac06b19b2e05374`（R2 复审同值，不重取 HEAD）。
- `review_axis: dual`（R1 修复动行为/用户可见文案）。
- ② 不碰任何测试文件/夹具；fixture 重生成由 ③ 在 cp3_verify 完成。
