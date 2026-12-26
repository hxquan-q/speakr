# CP3 修复清单

review_base: 6b7213ce4eab6fc94995f5223f3acde5e8c27989
review_axis: dual
scope_by: 监工按用户授权圈定（用户原话「cp3监管觉得没问题你就自动放行修复」；CP3 修复轮）

| # | 来源 | 出自轴 | severity | 涉及文件 | 修复类型 | fix_owner | 豁免/waiver |
|---|---|---|---|---|---|---|---|
| F1 | finding | spec (misread_ac) | high | `src/services/delivery_sync_documents.py`、`tests/test_delivery_sync_documents.py`、`docs/.../01-spec.md`/`02-plan.md`/`03-tickets/T01.md`（口径同步） | behavior | both | no |
| F2 | finding | spec (blast_radius) + logic (maintainability) | medium | `src/services/delivery_platform_client.py`、`tests/`（日志作用域与不泄露用例） | behavior | both | no |
| F3 | finding | logic (test) | medium | `tests/delivery_sync_support.py` | test_double | tester | no |
| F4 | finding | logic (test) + spec 备注 | low | `docs/devflow/delivery-platform-sync/05-tests.md`（cp3_verify 浏览器补 PC 1280 溢出度量） | internal_doc | tester | no |
| F5 | finding | logic (bug) | low | `src/services/delivery_platform_client.py`、`tests/` | behavior | both | no |
| F6 | finding | logic (bug) | low | 不改代码；`01-spec.md` AC-3 已注明现状 | behavior | none | waived_by_user: 监工按用户授权圈定只登记不修（标题 ≥161 字符时人物段被整段丢弃；标题上限 200 字符、极少触发且不丢数据，正文元数据仍含参会人） |

## 修复要求

### F1 文件名空标题兜底不一致（behavior, both）
- 现状：`build_payload` 把 `recording.title` 原样传给 `_document`；标题为空时文件名兜底 `recording_<id>`，而 payload `title` 与正文 heading 用 `Recording <id>`；标题全为非法字符清洗为空也落 `recording_<id>`。
- 要求：会议名为空**或清洗后为空**时，文件名用 `Recording <id>`（如 `Recording 12`），与 payload `title` 一致。②改代码（传已解析标题/统一兜底）；③更新 `test_empty_title_fallback`、`test_filename_illegal_only_title_falls_back_to_recording_id` 的期望（必要时改名），并覆盖「标题全非法字符 → `Recording <id>`」。
- 文档口径：`02-plan.md`、`T01.md` 中 `recording_<id>` 已同步改为 `Recording <id>`（本清单落盘时已改）；01-spec 已写明。

### F2 全局压制 httpx/httpcore 日志（behavior, both）
- 现状：模块 import 时 `logging.getLogger('httpx'/'httpcore').setLevel(WARNING)`，全局影响 FunASR/LLM/admin 等既有 httpx 调用，且模块级副作用随 `src/app.py` 导入即生效。
- 要求：**不能只删两行**——现有 `NoQueryString` 只去查询串，httpx INFO 会输出完整平台地址，直接放开会违反 AC-5/C1。
  - 去掉全局 `setLevel`；改为**仅 `send_documents` 执行期间**压制本次请求的 httpx/httpcore 日志：用 `ContextVar` 标记 + `logging.Filter`（不改 logger 级别，避免多线程互相影响）。
  - Filter 只挂一次（幂等，避免重复叠加）；挂在 `httpx`、`httpcore` 以及 httpcore 实际使用的子 logger（如 `httpcore.connection`、`httpcore.http11` 等——logger 上的 filter 不自动作用于子 logger，需逐个挂）。
  - 要求：DEBUG 级别下，发送期间日志不出现平台主机名、路径、key；非发送期间其他 httpx 调用的 INFO 日志照常输出（`tests/test_log_content.py` 相关约定保持）。
  - ③补两条用例（可新建日志测试文件，避免超 500 行）：① DEBUG 下执行一次 `send_documents`（成功/失败各一或至少一种），caplog/日志捕获断言不含平台 host、path、token/key；② 导入本模块并完成一次发送后，另一个 httpx 调用的 INFO 记录仍正常输出。

### F3 测试夹具污染热设置（test_double, tester）
- `tests/delivery_sync_support.py` 的 `ds_world` 还原 `src.app.ENABLE_INTERNAL_SHARING` 时，按审查建议：记录 teardown 前 `__dict__` 是否有该属性，原本没有则 `pop`/`delattr`，不留下普通属性遮蔽 `module_attributes.__getattr__`；`SyncWorld()` 构造抛错时也要还原。

### F4 测试证据修正（internal_doc, tester）
- 更正 `05-tests.md` 中 09/10 两张 375 截图说明互换；在 `cp3_verify` 浏览器复验时顺便记录 PC 1280 的 `scrollWidth/clientWidth` 溢出度量写入 05-tests。

### F5 base URL 校验放过非法 URL（behavior, both）
- `_normalized_base_url` 改用 `httpx.URL` 解析校验；保留现有空白/控制字符检查；非法地址返回 `delivery_sync_not_configured`（不得在发送时抛 `InvalidURL` 落成 `failed`/泄露 URL）。
- ③补两例：`http://[::1]bad`、host 含 NBSP（如 `http://exa\u00a0mple.test`）→ `not_configured`。

### F6 只登记不修
- 见上表 waiver；01-spec AC-3 已注明现状。

## 顺序
③ `cp3_test_double_fix`（改/补测试：F1 期望、F2 日志用例、F3 夹具、F4 文档、F5 非法 URL）→ ② `cp3_fix`（F1/F2/F5 实现）→ ③ `cp3_verify`（本 feature 测试 + `tests/test_log_content.py` + `tests/test_shares_authz.py` 同进程验证 F3 + 浏览器主流程/PC 溢出度量）→ ④双轴 R1 复审。
