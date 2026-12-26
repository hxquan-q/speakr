# CP3 修复清单（oss-auto-import）

review_base: 77a018d2604ebea26b7de6c4f6c983b2fe1c2acd
review_axis: dual
disposition: 
reason:
放行依据: 用户 2026-12-25 17:53 托管授权（原话「进入托管模式吧 我要睡觉了 白天来验收 双轴审查自动能修的就全修了 除了部署和推远端代码 其他你都自动放行」）；队长据此在 CP3 自动放行并圈定以下修复范围。

来源说明：逻辑轴 06-review-logic.json（mode=delegate，30/30 reviewed，defense_audit=present 6 条）、业务轴 06-review-spec.json（46 候选 41 reviewed 5 skipped，4 findings + 4 open_questions），以及 05-tests.md Round 1 浏览器核对观察项 B1/B2。

| # | 来源 | 出自轴 | severity | 涉及文件 | 修复类型 | fix_owner | 豁免/waiver |
|---|---|---|---|---|---|---|---|
| F1 | finding | logic | high | src/services/job_actions.py, src/services/recording_deletion.py, tests/test_oss_import_ledger.py | behavior | both | no |
| F2 | defense_audit | logic | high | src/services/oss_import.py | defense | implementer | no |
| F3 | finding | spec | high | docs/devflow/bailian-funasr/STATE.md, docs/devflow/oss-auto-import/STATE.md, docs/devflow/oss-auto-import/research/similar-projects.md | internal_doc | captain | 豁免③④（纯文档脱敏，队长核对）；R1 复审仍出 high：队长再次核对并脱敏 STATE.md 5 条 history + 22:25 条目、grep 全目录清零，按纯文档豁免结案（history 记「复审豁免（纯文档）」） |
| F4 | finding | spec | medium | tests/test_oss_import_routes.py | behavior | tester | no（用户 20:35 裁「1 修了吧」放宽 AC-1：代码不改，只补测试） |
| F5 | finding | spec | medium | src/services/oss_import.py | behavior | implementer | no |
| F6 | finding | spec | low | src/services/recording_deletion.py, tests/test_oss_import_ledger.py（回归 external_refs/webhook） | behavior | tester | no（确认波及 + 跑回归；②不额外改逻辑） |
| F7 | observation(B1) | tester | medium | templates/components/phone/list-sheets.html, templates/components/phone/list-head.html（优先小文件；若需 app.modular.js 只允许已批准极小接线）, tests/test_oss_import_routes.py | behavior | both | no（AC-1 手机宽度子句，本票内修） |
| F8 | observation(B2) | tester | low | static/js/modules/composables/oss-import.js | behavior | implementer | no |
| F9 | finding | logic | low | tests/test_oss_import_concurrency.py | test_double | tester | no（增强用例：用独立连接/独立事务验证真实抢占，不削弱现有断言；不属于 double_only） |

修复类型说明：
- behavior：动行为/接口/数据/权限/并发 → 修复后走最终 cp3_verify + ④复审
- defense：删生产不可达回落 → ②改生产 + 最终 cp3_verify + ④复审
- internal_doc：纯文档脱敏，逐行列出文件 → 豁免③④，队长核对
- test_double：仅测试用例补强（F9）→ ③修测试并自查；最终仍统一 cp3_verify

fix_owner 说明与顺序：
- implementer(F2/F5/F8) 与 both(F1/F4/F7) 与 tester(F6/F9) 同属本轮修复段；因多数项需 ② 改生产，顺序：③ 先按 F1/F4/F7 的测试期望补/改测试（cp3_test_double_fix，含 F6 回归运行、F9 补强）→ ② 改生产（cp3_fix）→ ③ 最终 cp3_verify → ④ 复审（R1，委托、新上下文、Azy 新上下文）。
- F3 纯文档（3 个 md 文件）由队长直接核对，不派③④。

## 逐条详情（来源 + finding 原文指针 + 修法要点）

- **F1（logic/high，finding `src/services/job_actions.py:347-364`）**：`job_actions.delete()` 删除失败新上传 job 时直接 `db.session.delete(recording)`，绕过 `recording_deletion.py` 中清理 `OssAutoImportObject.recording_id` 与 `RecordingExternalRef` 的逻辑；SQLite 无 FK 级联 → 悬空 + 残留引用，录音 id 复用会让 `find_existing_recording` 认错。修法：把清理逻辑抽成 `src/services/recording_deletion.py` 的共享 helper（如 `clear_recording_links(recording_id)`：置空台账 recording_id + 删除该录音的 RecordingExternalRef + 其它既有 speaker/voice sample 清引用保持一致），`delete_recording_completely` 与 `job_actions.delete` 两处共用；补用例（走 job_actions delete 路径后引用 0 条、台账置空、id 复用不串）。
- **F2（logic/high，defense_audit double_only，`src/services/oss_import.py:300`）**：`result if isinstance(result, tuple) else (result, getattr(result, 'status_code', 200))` —— `ingest()` 所有返回均为 `(response, status)` 元组，回落不可达 → 按「禁止过度防御」删回落，直接 `response, status = result`；确认测试替身（若 mock ingest 返回单对象，改替身返回元组）、补/现有用例通过测试（不可达分支删除，无需新增测试行）。
- **F3（spec/high，`docs/devflow/bailian-funasr/STATE.md:19` 等）**：工作区 docs 中出现具体主机代号、测试目录名与测试前缀名等真实环境字样，公开仓库禁止。修法（队长直接）：bailian-funasr/STATE.md:19 改写为通用描述并追加脱敏更正；oss-auto-import/STATE.md 中主机代号改为「正式环境」并追加说明；research/similar-projects.md 的主机代号改为「目标部署主机」等通用表述。不改历史语义。
- **F4（spec/medium，`src/api/recordings.py:1216-1219`）**：原 finding 指出 `show_oss_import_button` 在 `/`、`/recordings/<id>`、`/label/<name>` 三路由均渲染，超出 AC-1 原「仅在首页（/）」。**用户 2026-12-25 20:35 原话「1 修了吧」裁定放宽 AC-1（修掉「详情页刷新按钮消失」的副作用）：三路由均显示，代码不改；F4 改为只补/改测试**（管理员三路由显示、普通用户不显示；其他页不显示保留；手机菜单同规则）。读白天清单改为「已裁定：放宽」。
- **F5（spec/medium，`src/services/oss_import.py:298, 362` 附近）**：两处 `logger.error(..., exc_info=True)` 可能把 botocore 异常（endpoint/bucket URL）写入日志，违反 AC-10。修法：去掉 `exc_info=True`（或改为只记 `type(exc).__name__` 与脱敏消息，与同文件其他日志一致）；保留测试日志不泄露断言。
- **F6（spec/low，`src/services/recording_deletion.py:103-108`）**：删除录音时删除全部 system 的 `RecordingExternalRef` 波及 mailr 等既有引用（SQLite 行为变化）。③在最终 cp3_verify 运行 `tests/test_api_v1_external_refs.py`（或对应 external_refs 测试文件）与 webhook include_shared 相关测试，确认通过或如实登记豁免；若能证明必须保留仅删 `oss-import` 才不破坏既有测试，则回报队长转②改。
- **F7（05-tests B1，medium，AC-1 手机宽度子句）**：`<768` 手机布局无入口。修法：在 `templates/components/phone/list-sheets.html` 的手机菜单（`phone_sheet('menu')`）中增加一个 `v-if` 门控的管理员入口（`show_oss_import_button` 已由 index 传入并全局可用？——需核对：目前 `show_oss_import_button` 是 index 传入的模板变量，Vue 模板里可直接 `{% if show_oss_import_button %}` Jinja 渲染）；点击先 `closePhoneSheet()` 再 `openOssImport()`，`data-oss-import-open` 或新 data 属性 `data-phone-oss-import`，`aria-label/title` 同 `nav.ossImport`。也可在 `list-head.html` 顶栏加图标按钮（二选一，优先 menu 项，资源更省）。保持仅首页 + 管理员 + enabled 显示；确认非管理员/关闭时手机菜单没有该项。③补模板断言 + 浏览器 375 复验（按钮在手机菜单可见可点，弹窗可打开）。
- **F8（05-tests B2，low，`static/js/modules/composables/oss-import.js`）**：`runImport` 后 `loadOssImportFiles(false)` 重载列表导致焦点落 body，Esc 不关。修法：重载后若弹窗仍开（`showOssImportModal.value`），`nextTick(() => document.querySelector('[data-oss-import-modal]')?.focus())`（同样在 loadOssImportFiles 末尾/或 runImport finally 里）；保持原 open 聚焦逻辑。
- **F9（logic/low，`tests/test_oss_import_concurrency.py:309-351`）**：事务内失去占位用例的同 session 抢占会被回滚撤销，仅证回滚路径。③增强：用独立连接（如单独 sqlite connect 或在现有测试框架内新开 engine/session）真正将 attempts+1 写入并持久，再断言录音 0、暂存清理、in_progress；现有断言保留。
- 业务轴 open_questions（不代拍板，列进白天清单，见 STATE/交付摘要）：① AC-7 botocore read_timeout 未设、依赖 gunicorn --timeout（部署确认）；② HEAD bailian-funasr/00-requirement.md 存量真实 bucket 名是否脱敏；③ AC-2 总上限未文档化；④ 未实证项（旧库升级演练、真实 OSS/ASR 联调）。

## 备注
- 修复段顺序：③ `cp3_test_double_fix`（F1/F4/F7 测试用例、F6 回归、F9 补强）→ ② `cp3_fix`（F1 抽 helper 共用、F2 删回落、F4 收紧首页、F5 日志、F7 手机入口、F8 焦点）→ ③ `cp3_verify`（全部 OSS 新测试 + 回归 + 浏览器 375/PC 复验 + 旧库升级演练）→ ④ 复审（委托，新上下文，产物 06-review-logic-R1.json / 06-review-spec-R1.json，须含 fix_impact 与 file_verdicts）。
- 复审候选 = fixes.md 文件 ∪ 04-impl notes 本轮文件 ∪ `git diff --name-only --no-renames <review_base>` ∪ 未跟踪文件；排除 .venv/、static/vendor/、static/css/tailwind.css。

## 监工复核补充（2026-12-25 20:33）
- F1 范围已确认（job_actions.delete 真实复现；upload_cancel.py 与 recording_sessions.py 两处直接删录音无需改）。`job_actions.py` 现 480 行，改后必须 ≤500；共享清理 helper 放 `src/services/recording_deletion.py`。
- F4 副作用（列白天清单）：首页打开录音后前端会把地址改成 `/recordings/<id>`；收紧后在该地址刷新页面按钮不再出现，关掉录音也不会回来，需重新进首页。按 AC-1 原文修，不改 AC；是否放宽到同一首页外壳由用户白天决定（F7 手机入口用同一变量同样受影响）。
- open question ① 前提更正：botocore 默认 read_timeout 为 60 秒（本机已核对，s3.py 未改），下载并非只靠 gunicorn 超时；改为提示：大文件下载 >60s 可能触发 botocore read timeout，部署时可确认是否需要调整（列白天清单）。

## Open questions 去向（2026-12-25 20:35 用户裁定后）
- ① AC-7 botocore read_timeout：**更正前提**——botocore 默认 read_timeout 60s（s3.py 未改）；列白天清单（大文件下载 >60s 可能触发 read timeout，部署时确认是否调整）。
- ② 已合并 docs/devflow/bailian-funasr/00-requirement.md 与 PR #1 说明里的真实 bucket 名/地域/前缀：**用户裁定不改（原话「2不改吧」）**，保持原样，不脱敏、不改 PR 说明；仅针对已公开存量；本票未提交新产物仍按 AC-10 执行；④复审不对此存量报 finding。→ 已从白天清单移除。
- ③ AC-2 总上限未文档化：列白天清单（可选文档化）。
- ④ 未实证项（旧库升级演练、真实 OSS/ASR 联调）：旧库升级演练由③在 cp3_verify 补做；真实联调在正式环境部署后 E2E。

## R1 复审后处理（2026-12-25 22:26）
- F3（spec/high，R1 仍出）：队长已改 STATE.md 20:47/20:56/20:58/21:26/22:25 等条目并追加脱敏更正；grep 全目录清零；纯文档 internal_doc 豁免③④。
- 业务轴 R1 medium 新发现：手机宽度详情态 `/recordings/<id>` 无 OSS 入口（F7 只在列表页菜单）。**留用户裁决**（补入口 or 接受现状/改 AC-1），不自行改代码/AC。
- 业务轴 R1 open_q：05-tests.md/T01-notes 本机路径是否统一脱敏 → 留用户决定。
- 逻辑轴 R1：待落盘后核对 file_verdicts/fix_impact/defense_audit，两轴闭环无新 high 才 done+部署。

## R1 medium 用户裁定（2026-12-25 22:28）
- 业务轴 R1 medium「手机详情态 `/recordings/<id>` 无 OSS 入口」：**用户裁定接受现状**（原话「这个web还考虑到移动端嘛 其实我都不准备在移动端使用欸」）——不补入口、不改代码、不改 AC 行为；已做的列表页手机菜单入口（F7）保留不动。medium 不卡 done。
- 05-tests.md / T01-notes 本机路径脱敏：用户未答复，保留待定，不自行改。
