# DEFERRED（scheduled-oss-autosummary）

- **自动人名也建说话人档案 / 训练声纹**（用户 2026-12-29 原话「先按照1来 以后可以做2 这个2记者」）：本轮自动人名只写转写 speaker 字段与 participants，不建档/不训声纹/不更新 speaker usage（调研共识：误判名字进声纹会污染后续录音）。后续如需「自动也建档/训声纹」，另行开票。
- 补摘要失败路径 completed_at 保留原值、`queue_catch_up_summary` 入队前 `is_processing` 检查：T02 遗留小项，**CP3 之前必须修完**（随 T03 一起派 ②，并由 ③ 复验；若 T02 验收因 completed_at 报 FAIL 属已知问题，按正常失败回派计 round）。
- 「需要标注说话人」筛选对占位名「发言人N」的可见性：本轮不改（见 02-plan §2.7 已知影响）。
- （SPR-20261230-04）自动摘要/补摘要经 `generate_summary_only_task` 的 DEBUG 日志仍输出 prompt 全文（含转写正文、用户资料、录音笔记）——AC-9 日志红线范围包括定时自动导入后的首次自动摘要与 catch_up 补摘要；待随 SPR 三条修复单一起处理（改动尽量小、超豁免行数先问用户），③ 验收时检查；T03 识别函数的 quiet_speaker_logs PASS 不等于整个定时流程 AC-9 PASS。
