# dev-flow 队列看板（索引，正本在各自 STATE.md）

| slug | phase | 状态 | 阻塞/等什么 | 顺序 |
|---|---|---|---|---|
| bailian-funasr | done | done | PR #1 已合并(77a018d)；修复已随 oss-auto-import 部署正式环境一并上线（含 CSP） | — |
| oss-auto-import | done | done | CP3 闭环、done；已部署正式环境，用户 E2E 通过；本地 commit 6b7213c，随 PR #2 合入 master（3ade4d3） | - |
| delivery-platform-sync | review | 返工完成：直写 OSS + 下载命名统一，待平台侧监工复核 | 原 HTTP 版 PR #2 已合并（master 3ade4d3）并部署正式环境；返工在分支 feat/delivery-sync-oss 本地提交（直写对象存储 `recordings-docs/`、下载文件名统一，T03+T04 测试 PASS）；待平台侧监工复核新代码与测试；真实写入仅录音 id=2 两份、须复核通过；push/PR/合并/部署需另行用户同意 | — |
