# 00 原始需求（summary-prompt-redesign）

> 来源：用户在本会话（2026-12-28）反馈正式环境摘要过繁；按 dev-flow 新建 feature，不归入已 done 的 delivery-platform-sync。

## 原始需求（用户原话）

- 「我感觉这个摘要做的有点太繁琐了，我甚至都只说了一句话也能生成大量垃圾，我觉得就是对会议做一个总结概括 ，然后给出一些建议。有什么不明确的事先问我」
- 追问后的澄清（2026-12-28，用户答）：
  - 「会议的主题 要点 结论 下一步 然后发言人有哪些 长度没有限制 按照我前面的分标题 一句话带过 允许 要 更着用户语言走」

## 现状（队长只读排查，2026-12-28）

- 正式环境录音 2（长会议，转写 9894 字符）摘要 4972 字符、录音 3（一句话转写 107 字符）摘要 2013 字符，均按**系统默认摘要提示词**生成：两条录音的 `summary_prompt_source` 均为 `admin`，`summary_prompt_user_id` 为管理员，`summary_prompt_used` 为 663 字符同文。
- 该值来自 `system_setting` 表的 `admin_default_summary_prompt`，内容与代码常量 `src/config/prompts.py::DEFAULT_SUMMARY_PROMPT` 相同——Speakr 自带模板（要求 Minutes / Key Issues Discussed / Key Takeaways / Next Steps (with responsible party) / all important things that I didn't ask for，并要求「Make sure every important nuance is covered」，附示例格式）。模型被要求照该结构硬填，短录音也生成五段加自造内容。
- 提示词解析优先级（`src/tasks/processing.py::resolve_summary_prompt_detail`）：可见标签提示词 > 文件夹提示词 > 用户自己的摘要提示词 > 系统设置 `admin_default_summary_prompt` > 代码 `DEFAULT_SUMMARY_PROMPT`。正式环境只有一个管理员用户，未设个人提示词，也没有标签/文件夹提示词 → 实际生效的是系统默认。
- `admin_default_summary_prompt` 是普通系统设置（非 hot setting，`system_settings` 不接管），可在管理后台「系统设置 → 默认摘要提示词」修改（`POST /admin/settings`，有审计 `setting_changed`），修改后对之后生成的摘要立即生效；接口在 `src/api/admin.py:1662` 起。
- 摘要生成的 system 模板（`src/transcription_prompts.py::build_summary_prompt` / `build_incognito_summary_prompt`）写死了「comprehensive summaries」「My summary is comprehensive;」之类措辞及输出语言指令；instruct 文本本身可独立改写。
- 重新生成摘要的入口：`queue_summary_reprocess(recording, user, ...)`（`src/services/reprocessing.py:286`），不传 custom_prompt 时按上述优先级重新解析提示词。

## 澄清问答（用户已答，2026-12-28）

| # | 问题 | 用户回答 |
|---|---|---|
| 1 | 摘要有哪些部分 | 会议的主题、要点、结论、下一步，然后发言人有哪些 |
| 2 | 长度限制 | 没有限制 |
| 3 | 是否分小标题 | 按前面列的分标题（主题 / 要点 / 结论 / 下一步 / 发言人） |
| 4 | 内容很短的录音 | 允许一句话带过 |
| 5 | 改运行中的默认摘要提示词（系统设置 `admin_default_summary_prompt`） | 要——用户确认「是你说的第五条」= 要改正式环境提示词；同时未要求改代码默认值（只改运行配置） |
| 6 | 已有录音是否重新生成 | 录音 2、录音 3 两条都重新生成 |
| 7 | 语言 | 跟着用户输出语言走（Continue following the user's output language） |

## 待澄清 / 规格阶段待定

- 用户只说「对会议做一个总结概括，然后给出一些建议」+ 列出五个分块；「建议」放在哪一块（建议并进「结论」还是独立「建议」小节）待 CP1 向用户确认。
- 新提示词正文（中英文内容、是否含显式格式示例、是否提醒短录音一句话带过且不编造）由队长起草后送 CP1 逐条确认。
- 此次是否只改运行配置、不改 `src/config/prompts.py::DEFAULT_SUMMARY_PROMPT`（仅影响新装/重置默认）——按用户确认「第 5 条」理解为只改运行配置，CP1 再确认。
- 改正式环境 `admin_default_summary_prompt` 与重新生成录音 2、3 摘要属于生产数据改动，需用户在执行前明确同意（此前授权不延续）。
- 代码默认值如用户 CP1 要求一并改，则涉及 `DEFAULT_SUMMARY_PROMPT` 与 `tests/test_default_summary_prompt.py` 等测试。

## 开发基线

- 主工作区（本地仓库根目录），分支 `master@62028f1`（= origin/master）；本地有 STATE/QUEUE 交接文档未提交、其余 5 个文件为换行符差异勿提交；`.venv/` 未忽略勿 `git add -A`。
- 若后续需要改代码默认值/测试：新建 slug 分支，从最新 master 切，走 CP1 → 实现 → 测试 → 审查；若只改正式环境运行设置则不涉及代码提交（仅 STATE/QUEUE 文档记录）。
