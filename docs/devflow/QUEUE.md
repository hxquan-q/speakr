# dev-flow 队列看板（索引，正本在各自 STATE.md）

| slug | phase | 状态 | 阻塞/等什么 | 顺序 |
|---|---|---|---|---|
| bailian-funasr | done | done | PR #1 已合并(77a018d)；修复已随 oss-auto-import 部署正式环境一并上线（含 CSP） | — |
| oss-auto-import | done | done | CP3 闭环、done；已部署正式环境，用户 E2E 通过；本地 commit 6b7213c，随 PR #2 合入 master（3ade4d3） | - |
| delivery-platform-sync | review | T05 已部署正式环境（用户授权），待用户页面复核「请勿重复上传」 | 返工分支 feat/delivery-sync-oss 本地提交 1bba6fa（直写 OSS + 下载命名统一）+ 5cd6b9b（T05 重复上传检测）均未 push；正式环境已部署 5cd6b9b，测试 PASS（feature 306/0，回归基线 6）；待用户刷新后重点录音 id=2 验证；真实写入已核验 2 份幂等；push/PR 需另行用户同意 | — |
