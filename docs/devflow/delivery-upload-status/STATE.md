feature: delivery-upload-status
tier: standard
phase: requirements
gate: open
gate_status: released
dispatch: {active_role: none, ticket: none, round: 0, task: none}
history:
  - {time: "2026-12-29T02:43:01+08:00", role: captain, action: "初始化新 feature（用户 2026-12-29 提出两个功能：① 文件名要带上人物（有命名就带，没命名就不带；spark 与 OSS 名字一致不用改）；② 左侧列表显示已上传 OSS 标签 + 内容变化后显示过期提示）；已新建 slug delivery-upload-status，写 00-requirement（含用户澄清问答与现状排查：文件名规则本身已支持人物段、participants 随 update_speakers 自动更新、当前正式环境录音 participants 均空所以没人物段；已上传状态目前无本地台账只有审计事件）；待回答用户关于现有审计日志的问题、核实正式环境说话人命名可行性，写 01-spec 卡 CP1"}
  - {time: "2026-12-29T06:55:00+08:00", role: captain, action: "用户 2026-12-29 提出更优先的定时任务需求（scheduled-oss-autosummary），并确认「定时任务优先，两个分开」：本 feature 暂缓（waiting），phase 保持 requirements、gate open，等 scheduled-oss-autosummary 完成后再启动；00-requirement 保留（功能 1 人物段 + 功能 2 已上传标签/过期提示的口径与勘查），未写 01-spec"}
