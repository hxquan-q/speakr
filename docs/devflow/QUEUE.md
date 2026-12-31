# dev-flow 队列看板（索引，正本在各自 STATE.md）

| slug | phase | 状态 | 阻塞/等什么 | 顺序 |
|---|---|---|---|---|
| bailian-funasr | done | done | PR #1 已合并(77a018d)；修复已随 oss-auto-import 部署正式环境一并上线（含 CSP） | — |
| oss-auto-import | done | done | CP3 闭环、done；已部署正式环境，用户 E2E 通过；本地 commit 6b7213c，随 PR #2 合入 master（3ade4d3） | - |
| delivery-platform-sync | done | 已收口（PR #3 合并、正式环境已部署），交接新队长 | T03/T04/T05 按用户「从简」直接收口（未做④双轴复审，见 STATE）；真实写入核验与合并部署完成；待办：翻译两问题、OSS 导入已删录音重导、T05 页面确认+录音2参会人（优先级待用户确认）；后续 commit/push/部署/生产改动需用户在新会话重新授权 | — |
| summary-prompt-redesign | done | done（PR #4 已合并入 master d2395d5；正式环境已部署） | CP3 R2 后按用户裁决完成文档脱敏（方案 A）；代码/测试修复已闭环；用户 2026-12-29 指示「先开pr合并了吧」：本地 commit cd138f9、push、PR #4、合并 merge d2395d5；重生成录音由用户在前端自选 | — |
| delivery-upload-status | requirements | waiting | 暂缓（用户：定时任务优先、两个分开）；00-requirement 已写（功能 1 人物段 + 功能 2 已上传标签/过期）；待 scheduled-oss-autosummary 完成后再启动 | — |
| scheduled-oss-autosummary | done | done | T01–T04 完成；整体回归 PASS；CP3 双轴初审 + R1/R2 复审闭环；**已部署正式环境（2026-12-31，开关未开）**；未 commit/push；等用户决定是否开开关/提交 | — |
| oss-import-speedup | requirements | waiting | 监工转达用户新需求（同桶服务端复制 + 多选并行导入）；待 scheduled-oss-autosummary 完成后再启动 | — |
