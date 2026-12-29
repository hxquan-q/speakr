feature: scheduled-oss-autosummary
tier: standard
phase: requirements
gate: open
gate_status: released
dispatch: {active_role: none, ticket: none, round: 0, task: none}
history:
  - {time: "2026-12-29T06:54:54+08:00", role: captain, action: "初始化新 feature（用户 2026-12-29 提出最优先：每 10 分钟定时任务——自动从 OSS 收件箱取录音导入 + 补生成缺失摘要（上传交付平台仍手动）；新录音自动 LLM 推断说话人姓名，推断不出用占位名「发言人1/发言人2…」，只管理员账号、只新录音；用户确认定时导入只 24h 内新文件、每轮≤5、加开关默认关）。新建 slug scheduled-oss-autosummary，写 00-requirement；delivery-upload-status 暂停等本 feature；待写 01-spec 卡 CP1"}
