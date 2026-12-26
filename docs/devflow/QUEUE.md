# dev-flow 队列看板（索引，正本在各自 STATE.md）

| slug | phase | 状态 | 阻塞/等什么 | 顺序 |
|---|---|---|---|---|
| bailian-funasr | done | done | PR #1 已合并(77a018d)；修复已随 oss-auto-import 部署正式环境一并上线（含 CSP） | — |
| oss-auto-import | done | done | CP3 闭环、done；已部署正式环境，用户 E2E 通过；本地 commit 6b7213c，随 PR #2 合入 master（3ade4d3） | - |
| delivery-platform-sync | implementation | T05 实现中（重复上传提示「请勿重复上传」） | 1bba6fa 已部署正式环境且真实写入核验通过（录音 id=2 两份、重复覆盖幂等）；用户新增 T05：检测相同内容不重传并提示；②实现→③测试→需再问用户是否部署；push/PR 待用户另行同意（1bba6fa 仍未 push） | — |
