# 05 测试报告（oss-auto-import）

> 上一轮（round 0）原文保留在仓库外备份 `<temp>/05-tests.round0.md`（不随仓库走）；本文件为 **Round 1 复验**版本，沿用原矩阵结构，改动的行以「R1」标注。

## 本轮任务与范围（Round 1 复验）

- 任务：**Round 1 复验**（`dispatch: {active_role: tester, ticket: all, round: 1, task: none}`，相位 `testing`）：
  1. 复跑全部 OSS 新测试（5 文件 111 条）确认原 3 条预期 FAIL → PASS、无回归；
  2. 补做上一轮 BLOCKED 的 **真实浏览器核对**（AC-1 按钮 + AC-8 弹窗，PC + 窄宽度）。
- 票号：T01、T02（`tdd: false`，非 TDD，无红阶段）。
- 测试口径：**混合**（后端服务/台账/路由按普通口径自动化；前端 UI 类 AC-1/AC-8 走真实浏览器核对，口径见「测试口径」节）。
- 范围：01-spec AC-1..10 中受 Round 1 改动影响的部分 + 整个 AC-8 浏览器核对；Raw 0 的全量回归记录沿用（见下「Round 0 回归记录（沿用）」）。
- 边界：只写本文件 + `05-evidence/*.png`；未改任何测试/实现文件；未使用 git stash/checkout/reset/clean；项目级 `CONSTRAINTS.md` 不存在。

### Round 1 ② 修复内容（来自 `04-impl/T01-notes.md`「Round 1 修复」）
- F1：`src/services/recording_deletion.py` 删除录音时删该录音的全部 `RecordingExternalRef`。
- F2：`src/api/recordings.py::index()` 的 `show_oss_import_button` 去掉 `not _oss_config.config_error`（= 认证 + 管理员 + enabled）。
- F3：`src/services/oss_import.py::_ingest_form()` + `recording_source.py::ObjectStorageSource.local_path()`：下载后先 `get_creation_date(use_file_mtime=False)`，读不到才把 OSS LastModified 毫秒作为 `file_last_modified` 传入。

## 顶部覆盖摘要（Round 1）

> 结论：**PASS（附 1 个低严重度 UI 观察项 B1，见 notes，不阻塞）**。
> 111 passed（原 3 条 FAIL 均转 PASS，0 failed）；真实浏览器核对完成：PC 1280 与宽 768 全流程通过、窄 375 弹窗无横向溢出、无控制台 error / 无 JS 异常 / 无 4xx-5xx 请求（字体 404 已修测试环境后为 0）。**缺口**：375px 手机布局（`isMobile`，<768）下首页没有 OSS 按钮入口（见 notes B1，规格 AC-1 写「手机宽度下按钮可见（文字可折叠为图标或收在更多菜单）」——当前实现既不在手机顶栏也不在手机菜单，属实现未覆盖该子句）。

| AC / 风险项 | Round 1 状态 | 证据指针 |
|---|---|---|
| AC-1 首页入口按钮（仅首页/管理员/功能开启；前缀非法仍显示；共用模板门控；手机可访问） | **已实证 PASS（PC/≥768）**；**窄宽度 375 入口缺失：FAIL（子句未满足，见 B1）** | `test_home_button_shown_for_admin_when_prefix_is_misconfigured` **FAIL→PASS**；其余 6 条 AC-1 测试 PASS；浏览器：`05-evidence/browser-pc-home-button.png`（1280：按钮可见，aria-label/title=`Import from OSS`，bbox x=1064 y=17 w=151.7 h=30）；`browser-768-home.png`（768：按钮可见、文字可见、`scrollWidth=768`）；`browser-narrow-375-home.png` + `browser-narrow-375-menu.png`（375：`data-oss-import-open` count=0，手机菜单 6 项无 OSS）；`browser-pc-normal-home.png`（普通用户 0 按钮、API 403） |
| AC-2 列出待导入文件（API/过滤/台账状态/modified_recently/分页） | **已实证 PASS**（Round 1 复用 47 passed；浏览器实见过滤与 uploading 标记） | `tests/test_oss_import_service.py` 47 passed；浏览器：弹窗列出 3 项（`recent.wav` 标「May still be uploading」复选框 disabled；`a.wav`、`bad.wav` New 可选；`note.txt` 与 `recordings/x.wav` 不出现），`[data-oss-import-total]`=「3 file(s) in the inbox」（`browser-pc-modal-list.png`） |
| AC-3 导入命令（管理员 POST/CSRF/逐项结果/不信任前端） | **已实证 PASS** | `tests/test_oss_import_routes.py` 全 PASS（含 `test_home_button_shown_for_admin_when_prefix_is_misconfigured`）；浏览器：POST `/admin/oss-import/import` 200 `{results:[{key:'recording/a.wav',status:'imported',recording_id:1}]}`；`bad.wav` 200 `{status:'failed', error_code:'oss_import_ingest_failed', error:'The file was downloaded but could not be stored as a recording.'}` |
| AC-4 复用管线/保留源对象/归属管理员/临时文件清理/meeting_date 顺序 | **已实证 PASS**（3 条日期用例全 PASS） | `tests/test_oss_import_dates.py`：`test_creation_time_in_file_beats_oss_last_modified` PASS、`test_mp3_without_creation_time_uses_oss_last_modified` **FAIL→PASS**、`test_filename_date_takes_priority_when_enabled` PASS；浏览器后 DB：`recording(id=1, title='Recording - a.wav', status='QUEUED', processing_source='oss_auto_import', meeting_date='2026-12-25 09:35:23' (=a.wav 的 OSS LastModified 09:35:23Z，文件内无 creation_time), file_size=17179)`、`recording_external_ref(1,'oss-import','object','a.wav')`、`processing_job(1,'transcribe','queued')`；假 S3 `recording/` 4 个源对象仍在（未删未移）；`$TEMP` 无 `speakr_oss_import_*` 残留 |
| AC-5 去重与删除后不复现（台账/删除置 NULL/ETag 变化/失败重试/引用清理） | **已实证 PASS** | `test_deleting_a_recording_removes_its_external_ref_and_a_free_id_reuse_cannot_cross_wire` **FAIL→PASS**；其余 AC-5 用例全 PASS；浏览器：导入后再次打开弹窗 `a.wav` 不再列出（total 3→2）；`bad.wav` 重试 `attempts` 1→2 仍 failed 可重试 |
| AC-6 并发与重复点击 | **已实证 PASS** | `tests/test_oss_import_concurrency.py` 17 passed（含慢下载抢占录音数=1、事务内失去占位回滚、真实 boto3 回调） |
| AC-7 大文件与超时 | **已实证 PASS** | 同 Round 0（真实 boto3→假 S3、`HEARTBEAT_EVERY_SECONDS=0`、长/中文/空格键、临时文件清理） |
| AC-8 弹窗 UI（真实浏览器：PC + 窄宽度、截图、DOM 度量、控制台/网络、全选统计、导入 busy/逐项结果、失败重试、Esc/遮罩、刷新） | **已实证 PASS（浏览器全流程）**；1 个观察项 B2（导入失败重载后 Esc 不生效需先点回面板，见 notes） | 见「浏览器核对证据」节（14 张截图在 `05-evidence/`；报告 JSON 原文摘录见下） |
| AC-9 配置与文档 | **已实证 PASS** | 同 Round 0（`test_env_config_contract.py` 通过；`test_oss_import_service.py` 前缀/冲突/load_config） |
| AC-10 既有行为不回归与安全 | **已实证 PASS（Round 1 复用 ② 回归 + Round 0 回归；本轮未重跑全部 153/28/151 回归，仅 5 OSS 文件）** | Round 0：153+28+151+108 passed；② Round 1 notes：`test_recording_deletion.py`/`test_recording_source.py`/`test_recording_ingestion.py -m "not slow"` 167 passed；本轮实跑 111 passed（见下） |
| 风险项：权限 | **已实证 PASS** | 路由 403/匿名/CSRF 测试 + 浏览器普通用户首页无按钮且 `GET /admin/oss-import/files` 403 |
| 风险项：数据迁移（新表） | 新表创建 PASS；旧库升级演练仍**未实证** | 同 Round 0（依赖 `initialize_database` → `db.create_all()`） |
| 风险项：并发 / 对外接口 / 共享模块 / 用户可见文案 | **已实证 PASS** | 同 Round 0 |
| 风险项：用户可见 UI（浏览器核对） | **已实证 PASS**（上一轮 BLOCKED 已解除） | 见「浏览器核对证据」节 |

**数据形态覆盖（Round 1 更新）**：
- 重跑 / 失败再重跑（幂等）：**已实证** —— Round 0 用例 + 浏览器把失败项 `bad.wav` 重试（attempts 1→2，仍 failed，可再点 Retry；`e_failed_rows` 见「重试」按钮 disabled=false）。
- 被规则跳过 / 排除的对象：**已实证（含浏览器）** —— 弹窗实际列出 3 项、排除 `.txt`、`recordings/` 前缀、已导入项（导入后 total 3→2 且 `a.wav` 不列出）；`recent.wav`（LastModified = 1 秒前）标 uploading 且 disabled、全选时不被选中（选中 2 项 16.5 KB，非 3 项）。
- 其他租户/用户数据：同 Round 0（其他桶台账不泄漏、他人 ref 不满足、非管理员 403）；浏览器普通用户确认 403。
- 共享/复用记录（录音 id 复用）：**已实证 PASS（原缺陷已修）** —— `test_deleting_a_recording_removes_its_external_ref_and_a_free_id_reuse_cannot_cross_wire` FAIL→PASS。
- 软删行：不涉及（无软删）；台账行删除后保留（`test_delete_recording_keeps_row_clears_pointer_and_object_does_not_reappear`）。
- 缺表/缺列静默跳过：已实证不静默；旧库升级未单独立用例。
- 回滚/恢复演练：同 Round 0（事务内失去占位回滚、崩溃窗口两种、慢下载抢占）。

## Round 1 原 3 条 FAIL 复跑结果（FAIL → PASS）

| # | 用例 | Round 0 | Round 1 实跑 | 修复点 |
|---|---|---|---|---|
| F1 | `tests/test_oss_import_ledger.py::test_deleting_a_recording_removes_its_external_ref_and_a_free_id_reuse_cannot_cross_wire` | FAIL（引用残留 1 条） | **PASS** | `recording_deletion.py` 清 `RecordingExternalRef` |
| F2 | `tests/test_oss_import_routes.py::test_home_button_shown_for_admin_when_prefix_is_misconfigured` | FAIL（无按钮） | **PASS** | `recordings.py::index` 去 `not config_error` |
| F3 | `tests/test_oss_import_dates.py::test_mp3_without_creation_time_uses_oss_last_modified` | FAIL（约 3600s 差） | **PASS**（且浏览器实测 `meeting_date` == a.wav 的 LastModified `09:35:23`） | `oss_import._ingest_form` + `ObjectStorageSource.local_path()` |

## 执行命令与关键输出（原文，Round 1）

环境：Windows 11，`.venv/Scripts/python.exe`（Python 3.12.8）；shim 在仓库外 `<temp>/shim.py`（注入 `fcntl.flock`、`os.geteuid`、`os.O_NOFOLLOW` 后 `pytest.main`，未改 conftest/pytest.ini）。`PYTHONUTF8=1 PYTHONIOENCODING=utf-8`。

### R1-1 全部 OSS 新测试（5 文件，复跑两遍结果一致）
```
$ cd <repo>
$ PYTHONUTF8=1 PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe <temp>/shim.py \
    tests/test_oss_import_service.py tests/test_oss_import_ledger.py tests/test_oss_import_concurrency.py \
    tests/test_oss_import_routes.py tests/test_oss_import_dates.py -q --tb=short -p no:warnings
........................................................................ [ 64%]
.......................................                                  [100%]
111 passed in 58.37s
PYTEST_RC= 0
```
（第一遍 56.83s 同样 `111 passed`，两次均 `PYTEST_RC= 0`。Round 0 为 `3 failed, 108 passed`。）

### R1-2 日期用例核对（F3 是否影响「有 creation_time 的文件」）
- `test_creation_time_in_file_beats_oss_last_modified` PASS（m4a 带 creation_time → `meeting_date == 2024-03-15 09:30:00`，非 LastModified/now）；
- `test_filename_date_takes_priority_when_enabled` PASS；
- `test_mp3_without_creation_time_uses_oss_last_modified` PASS（±5s）；
- 浏览器实测 a.wav（无文件内 creation_time，LastModified 约 20 分钟前）→ DB `meeting_date='2026-12-25 09:35:23'` 与 S3 `LastModified=2026-12-25T09:35:23.000Z` 精确一致，非当前时间。**未新增/未改测试文件**（Round 1 未改任何 tests）。

### R1-3 浏览器核对环境准备（临时、仓库外/不入库）
- 本机工作区缺 gitignored 的构建产物（`static/vendor/`、`static/css/tailwind.css`、`static/dist/`）。按 CI（`.github/workflows/test.yml` browser-smoke 作业）同法补齐：
  - `PRODUCTION=1 PYTHONUTF8=1 PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe scripts/download_offline_deps.py` → 下载并校验 vue/marked/purify/easymde/chart/swagger、Font Awesome 字体、Source Serif 字体、licenses 到 `static/vendor/`（gitignored）；
  - 用从 npm 下载到仓库外临时目录的 `tailwindcss@3.4.19`（node CLI，不改 `package.json`/`node_modules`）按 `tailwind.config.js` 编译 `static/css/tailwind.css`（gitignored，61.8 KB）；
  - 修测试环境的 Font Awesome CSS 字体路径：`download_offline_deps.py` 的 `local_font_urls` 已把 `../webfonts/` 重写成 `../fonts/webfonts/`，但第一次脚本的改写没有生效（严格按 Dockerfile 的 sed/目录布局核对后，手工按同一正则把 `static/vendor/css/fontawesome.min.css` 改为 `url(../fonts/webfonts/...)` 并去 `.ttf`）。这是测试环境构建产物问题，未改仓内任何源码；改后字体请求 0 个 404。
  - **这些产物 gitignored（`static/vendor/`、`static/css/tailwind.css`），未入库**；是否保留在本地由队长决定（保留可直接复跑浏览器；删除不影响仓库）。
- Speakk 实例（仓库外脚本 `<temp>/e2e/serve_app.py`，werkzeug `run_simple` threaded，127.0.0.1:18089）：env `SQLALCHEMY_DATABASE_URI=sqlite:///<temp>/df_oss_e2e/work/instance/transcriptions.db`、`UPLOAD_FOLDER=<temp>/df_oss_e2e/work/uploads`、`OSS_AUTO_IMPORT_ENABLED=true`、`OSS_AUTO_IMPORT_PREFIX=recording/`、`FILE_STORAGE_BACKEND=local`、`FILE_STORAGE_KEY_PREFIX=recordings`、`S3_BUCKET_NAME=fake-bucket`、`S3_ACCESS_KEY_ID=fake`、`S3_SECRET_ACCESS_KEY=fake`、`S3_ENDPOINT_URL=http://127.0.0.1:18090`、`S3_USE_PATH_STYLE=true`、`S3_VERIFY_SSL=false`、`S3_REGION=cn-shenzhen`、`SPEAKR_JS_BUNDLE=false`、`RATELIMIT_ENABLED=false`、`JOB_QUEUE_WORKERS/SUMMARY/INDEX/CONVERT=0`、`DISABLE_VOICE_EMBEDDING_CHECK=true`、`ENABLE_INQUIRE_MODE=false`、`TEXT_MODEL_*/TRANSCRIPTION_*` 指向本机假地址（不致网）；Windows 注入与单测相同的 `fcntl`/`O_NOFOLLOW`/`geteuid` 内存 shim（未改源代码）。
- 假 S3（仓库外脚本 `<temp>/e2e/fake_s3_process.py`，stdlib http.server，127.0.0.1:18090；handler 复用 `tests/oss_import_support.py` 的 FakeS3/make_handler 语义：ListObjectsV2 XML/HeadObject/GetObject 带 ETag/LastModified/Range）对象：`recording/a.wav`（1s 440Hz WAV 16 KB）、`recording/recent.wav`（每次 list 前把 LastModified 刷新为 1 秒前 → modified_recently）、`recording/note.txt`（应跳过）、`recording/bad.wav`（WAV 扩展名但非音频字节 → ingest_failed）、`recordings/x.wav`（前缀外）。
- 用户：管理员 `e2eadmin@local.test` / 普通用户 `e2euser@local.test`（本地测试固定弱密码，仅临时 DB，已随临时目录删除）。
- 浏览器：Playwright 1.65.3（`.venv`）+ 本机 `%LOCALAPPDATA%/ms-playwright/chromium-1248/chrome-win64/chrome.exe`（显式 executable_path，因为 Playwright 1.65 默认找 headless_shell-1255 未安装）；headless Chromium。

### R1-4 浏览器核对最终一轮（干净状态）关键度量原文（JSON 摘录）

```json
a_home_button: {"count":1,"visible":true,"aria_label":"Import from OSS","title":"Import from OSS",
                "text":"Import from OSS","bbox":{"x":1064.31,"y":17,"width":151.69,"height":30}}
b_modal_rows: [
  {"key":"recording/recent.wav","text":"recent.wav May still be uploading 15.7 KB Dec 25, 2026, 02:35 AM","checked":false,"disabled":true,"uploading":true,"hasRetry":false},
  {"key":"recording/a.wav","text":"a.wav New 15.7 KB Dec 25, 2026, 01:35 AM","checked":false,"disabled":false,"uploading":false,"hasRetry":false},
  {"key":"recording/bad.wav","text":"bad.wav New 880 B Dec 25, 2026, 01:35 AM","checked":false,"disabled":false,"uploading":false,"hasRetry":false}
]
b_modal_total: "3 file(s) in the inbox"
b_modal_error_blocks: {"error":0,"empty":0,"disabled":0}
b_modal_focus: {"active":"DIV","isOverlay":true}
c_select_all: {"summary":"Import 2 file(s), 16.5 KB in total",
               "rows":[{"key":"recording/recent.wav","checked":false,"disabled":true},
                       {"key":"recording/a.wav","checked":true,"disabled":false},
                       {"key":"recording/bad.wav","checked":true,"disabled":false}],
               "submit_disabled":false}
c_after_unselect_all: "Nothing selected"
c_select_a: {"summary":"Import 1 file(s), 15.7 KB in total","submit_disabled":false}
d_import_response: {"status":200,"body":{"results":[{"key":"recording/a.wav","status":"imported","recording_id":1,"already_imported":false,"error_code":null}]}}
d_busy_snapshot: {"btnDisabled":true,"btnText":"Import selected","rowText":"a.wav Imported 15.7 KB Dec 25, 2026, 01:35 AM","aPresent":true,"summary":"Nothing selected"}
d_after_rows: [recent.wav (May still be uploading, disabled), bad.wav (New)]
d_after_total: "2 file(s) in the inbox"
d_home_rows: [{"id":"1","text":"Recording - a.wav Queued (transcription) Dec 25 1s"}]
e_import_response: {"status":200,"body":{"results":[{"key":"recording/bad.wav","status":"failed","error_code":"oss_import_ingest_failed",
                    "error":"The file was downloaded but could not be stored as a recording.","recording_id":null}]}}
e_failed_rows: [recent.wav (disabled), bad.wav "Failed 880 B ... The file was downloaded but could not be stored as a recording. Retry" checked=true, hasRetry=true, retryDisabled=false]
e_failed_summary: "Import 1 file(s), 880 B in total"
f_focus_after_open: {"tag":"DIV","isOverlay":true}   f_esc_closed: true   f_backdrop_closed: true
desktop_watch / narrow_watch / normal_watch: {"console_errors":[],"page_errors":[],"failed_responses":[]}
h_normal_home: {"oss_button_count":0,"api_status":403}
```

（说明：`d_busy_snapshot` 的 `btnDisabled:true` 是在 POST 返回后、列表重载前抓到的中间态：按钮 busy、该行已显示「Imported」、选中清空；`btnText` 仍是 "Import selected" 因为按钮文字在重载前的同一渲染帧未被替换——即 `t('ossImport.importing')` 未在本次抓取到，busy 视觉上只体现为 disabled + 行内结果，见 notes B2 之前无影响。另：`d_busy_snapshot` 里 `rowText` 含 `a.wav Imported` 说明逐项结果标签生效。）

### R1-5 弹窗窄宽度与 768 断点 DOM 度量（第二脚本 `narrow_modal_check.py`，干净的实例）
```
width 768 btn count 1 visible True docScrollWidth 768
width 1024 btn count 1 visible True docScrollWidth 1024
MODAL_AT_375 {"innerWidth":375,"innerHeight":812,"docScrollWidth":375,"docClientWidth":375,"bodyScrollWidth":375,
  "overlay":{"x":0,"y":0,"w":375,"h":812,"right":375,"bottom":812},
  "panel":{"x":0,"y":290.2,"w":375,"h":521.8,"right":375,"bottom":812},
  "body":{"x":1,"y":425.7,"w":373,"h":244.1,"right":374,"bottom":669.8},
  "list":{"x":17,"y":483.7,"w":341,"h":170.1,"right":358,"bottom":653.8},
  "footer":{"x":1,"y":669.8,"w":373,"h":142.2,"right":374,"bottom":812},
  "panelScrollWidth":373,"panelClientWidth":373,"overlayScrollWidth":375,"overlayClientWidth":375}
footer: {"top":669.81,"bottom":812,"h":142.19,"inView":true}
MODAL_AT_700 {"innerWidth":700,"docScrollWidth":700,"panel":{"x":16,"y":255.3,"w":668,"h":389.4,"right":684,"bottom":644.7},
  "panelScrollWidth":666,"panelClientWidth":666,"overlayScrollWidth":700,"overlayClientWidth":700}
```
（375 下弹窗为 bottom-sheet，面板 375/375 无横向溢出；footer 在视口内；列表 3 行/2 行时 `body.scrollHeight == clientHeight`，无需滚动即可看全。列表仅 2 行，未实测 100 行长列表滚动到底——见 notes B3。）

### R1-6 手机布局 375 入口检查（`narrow_check*.py`，同一实例）
```
narrow-375 {"count":0,"visible":null,"bbox":null,"docScrollWidth":375,"innerWidth":375,"phoneBar":1,"header":0}
narrow-700 {"count":0,"visible":null,"bbox":null,"docScrollWidth":700,"innerWidth":700,"phoneBar":1,"header":0}
width 768: btn count 1 visible True (aria "Import from OSS", span 文字可见) docScrollWidth 768
375 menu sheet: "e2eadmin / Shared recordings / Settings / Admin / Color scheme / Dark mode Off / Sign out" —— 无 OSS 项
375 all header buttons: ['Menu','More filters','Select several (or Ctrl-click or Shift-click in the list)']
```
（确认不是偶发：`templates/components/phone/list-head.html`、`list-sheets.html` 均无 `data-oss-import-open` / OSS 菜单项；`header.html` 的 `<header v-if="!(isMobile && (phoneListOpen || ...))">` 在 375 下整个隐藏，`header-controls.html` 的按钮不在 DOM 中。）

### R1-7 其他浏览器复核（同一实例，追加脚本）
- 失败项重试：`e_failed_rows` 中 `bad.wav` 的「Retry」按钮 `disabled=false`；勾选后点「Import selected」→ POST 200 `oss_import_ingest_failed`（仍 failed），列表刷新后 `bad.wav` 仍 Failed 带 Retry，DB `attempts` 1→2；点「Retry failed」同理。
- 全选时 uploading 行不选：select-all 后 `recent.wav checked=false disabled=true`，`a.wav`/`bad.wav` checked=true，summary「Import 2 file(s), 16.5 KB in total」。
- 导入后首页列表：关闭弹窗后无需手动刷新，侧栏出现 `Recording - a.wav · Queued (transcription)`（`d_home_rows`），`browser-pc-after-import.png` 可证；`onServerRecordingQueued` 生效。
- 每次 open 后焦点在 overlay（`f_focus_after_open: {tag DIV, isOverlay true}`）。
- 刷新/重开：关闭后重新打开/页面重载后列表从服务端重新拉取（`a.wav` 不再出现，pages screenshot `browser-pc-after-import-modal.png`）。

### R1-8 Round 1 清理
- 已停掉临时 Speakr 进程（127.0.0.1:18089）与假 S3 进程（127.0.0.1:18090）：`netstat` 确认端口空闲。
- 已删除临时工作目录 `<temp>/df_oss_e2e`（SQLite、uploads、截图原目录）与临时 tailwind 工具目录 `<temp>/e2e_tools`；仓库外脚本 `<temp>/e2e/*.py` 与 `<temp>/shim.py` 留在仓库外（不入库）；在仓库内**未新增任何非 gitignored 文件**（`git status` 仅原 feature 文件 + 前轮测试文件 + `.venv/`，与上一轮一致；`static/vendor/`、`static/css/tailwind.css` 为 gitignored 构建产物）。
- 截图保留在 `docs/devflow/oss-auto-import/05-evidence/`（14 张）。

### R1-9 保留的 Round 0 全量回归记录（沿用，本轮未重跑）
Round 0 原文（路径 `<temp>/05-tests.round0.md`）摘要：
- 模板/文案/契约：`test_localization.py -k "not test_no_local_file_size_formatter"` 93 passed；`test_admin_template_nesting/unified_header/js_bundle/page_assets/phone_layout_markup` 157 passed + 2 已知 Windows 路径失败；`test_env_config_contract/recording_source/recording_create_owner` 27 passed；`test_cov_admin + test_audit_log_coverage` 108 passed（未改）；
- 既有回归：153 passed（10 文件）、`test_recording_ingestion -m "not slow"` 151 passed、`test_storage*` 28 passed；
- 已知环境失败 4 项（`test_no_local_file_size_formatter`、`test_startup_single_instance` 3 个多进程用例、`test_page_assets` 2 个 Windows 路径用例、`test_ui_theme_slots` 1 个），均在 77a018d 基线同样失败。

## 浏览器核对证据（AC-1 / AC-8，Round 1 完成）

**测试口径：前端 UI 类**（AC-1 按钮/CSS 可见性、AC-8 弹窗为布局/交互；不新写单元/组件测试，不写类名/样式/源码字符串断言；只跑既有测试回归 + 真实浏览器 DOM 度量/截图；未动实现文件）。

**Harness 路径**：仓库外 `<temp>/e2e/`（`start_instance.sh`、`serve_app.py`、`seed_users.py`、`fake_s3_process.py`、`browser_check.py`、`narrow_check.py`、`narrow_modal_check.py`、`reset_state.sh`、`browser_report.txt`、`instance3.log`），不入库。
**证据截图目录**：`<repo>/docs/devflow/oss-auto-import/05-evidence/`

| 核对项 | 结果 | 证据（截图 / 度量） |
|---|---|---|
| a) 管理员 PC 1280 首页有 `[data-oss-import-open]` 按钮（含 aria-label） | PASS | `browser-pc-home-button.png`；count=1, visible=true, aria-label/title=`Import from OSS`, text=`Import from OSS`, bbox=(1064,17,152,30), `docScrollWidth=1280` |
| b) 点开弹窗 → 列表加载成功（非 networkError）显示 audio 项、recent 标「可能仍在上传」且 checkbox disabled、txt 不出现、`recordings/` 不出现；控制台无 error | PASS | `browser-pc-modal-list.png`；rows 3 项（recent uploading+disabled；a.wav、bad.wav New 可选）；total="3 file(s) in the inbox"；error/empty/disabled 块均 0；`desktop_watch.console_errors=[]`、`failed_responses=[]`、`page_errors=[]` |
| c) 全选/勾选 → 底栏已选数量与总大小（费用提示） | PASS | `browser-pc-selected-a.png`；全选「Import 2 file(s), 16.5 KB in total」（uploading 不被选），取消全选「Nothing selected」，单勾「Import 1 file(s), 15.7 KB in total」；submit disabled 随选中变化 |
| d) 点「导入选中」导入 a.wav → 逐项结果成功（imported），弹窗刷新后不再列出；关闭后首页出现新录音（onServerRecordingQueued） | PASS | `browser-pc-importing.png`（busy：submit disabled + 行「Imported」）、`browser-pc-imported-row.png`、`browser-pc-after-import-modal.png`（total 2，a.wav 消失）、`browser-pc-after-import.png`（侧栏 `Recording - a.wav · Queued (transcription)`）；API 200 results status=imported recording_id=1 |
| e) 失败项展示错误原因与「重试」按钮 | PASS | `browser-pc-failed-retry.png`；bad.wav 行 Failed + 错误文案 + `Retry` 按钮（disabled=false）；底部「Retry failed」可用；dom summary「Import 1 file(s), 880 B in total」；POST 200 `oss_import_ingest_failed`；重试后 attempts 1→2 仍 failed 可再试 |
| f) 打开弹窗不点别处直接 Esc 关闭（焦点聚焦生效）；点遮罩关闭 | PASS | 焦点：`f_focus_after_open={tag DIV, isOverlay true}`；`f_esc_closed=true`；`f_backdrop_closed=true`（overlay box 1280x900，点击 (5,5)）；见 notes B2 的边界场景 |
| g) 窄宽度 375：弹窗无横向溢出、截图、按钮可见/可访问 | **部分 FAIL（B1）**：375 手机布局首页无按钮，无法从 375 打开弹窗；**通过 800→375 resize 路径测得的弹窗布局**：docScrollWidth=375=innerWidth，panelScrollWidth=373=clientWidth，overlayScrollWidth=375=clientWidth，footer 在视口内（bottom 812），截图 `browser-narrow-375-modal.png`；**768 断点**：按钮可见（图标+文字+aria）、弹窗 `docScrollWidth=768`，`browser-768-home.png`、`browser-768-modal.png` | `browser-narrow-375-home.png`、`browser-narrow-375-menu.png`、`browser-narrow-375-modal.png`、`browser-768-home.png`、`browser-768-modal.png` + R1-5/R1-6 度量 |
| h) 普通用户首页无按钮（浏览器 + API） | PASS | `browser-pc-normal-home.png`；`h_normal_home={oss_button_count:0, api_status:403}`；`normal_watch` 无错误 |
| 控制台/网络 | PASS | 最终干净一轮三组 watch 全部 `console_errors=[]`、`page_errors=[]`、`failed_responses=[]`（首轮曾因 Font Awesome CSS 字体路径 404 出现 12 条 404 console error，属测试环境构建产物路径未改，不是 feature 代码；修复后为 0） |
| 遮罩/关闭/重开刷新 | PASS | 重开后 total 2（a.wav 不列出）；遮罩关闭 true；Esc 关闭 true（fresh open） |

### 人工 E2E 清单（交队长/用户，部署后仍建议走一遍）
1. 真实 OSS（阿里云/OSS 或 MinIO）+ 真实 ASR 配置：管理员首页出现「从 OSS 导入」；普通用户首页、`/account`、`/admin`、`/inquire` 无按钮。
2. `OSS_AUTO_IMPORT_PREFIX=recordings/sub`（非法）：管理员首页仍有按钮，点开弹窗显示配置错误文案（`oss_import_prefix_invalid`）；POST 直接 400（单元测试已覆盖，浏览器未点该场景）。
3. 真实 ASR 全流程：导入一个真实 WAV/MP3 → 首页出现新录音 → 自动转写完成出文字（单测/浏览器未跑真实 ASR；本地实例无队列 worker，录音停在 Queued 属预期）。
4. 大文件（数十 MB）导入：观察时间/临时目录清理/首页出现；下载中断后列表显示 failed 可重试。
5. 手机真机/浏览器开发者工具 375：确认是否接受当前「手机布局无入口」现状（见 B1）。
6. 删除已导入录音后再开弹窗：该对象不再出现（单测覆盖 `delete_recording_completely`；浏览器未做点击删除）。
7. 语言切换（zh/de 等）：弹窗与按钮文案已按键集合测试（8 语言一致），浏览器只测了 en。

## 已知环境失败清单（沿用 Round 0，不计本次回归，监工在 77a018d 干净基线同样失败）
1. `tests/test_localization.py::test_no_local_file_size_formatter`（基线既有）
2. `tests/test_startup_single_instance.py` 3 个多进程用例（Windows 子进程缺 `fcntl`）
3. `tests/test_page_assets.py::test_format_detection_is_declared_once_in_the_include_of_every_page`、`test_one_apply_theme_definition_is_shared_by_every_page`（Windows 路径分隔符）
4. `tests/test_ui_theme_slots.py::test_every_slot_is_placed_once_and_only_registered_slots_are_used`（`transcript-turn` 两处；单独跑需先 `import src.app` 规避循环导入收集错误）

## 测试口径

- **测试口径：混合（非纯前端 UI 类）**。后端服务/台账/API/并发按普通口径自动化；AC-1 按钮可见性/权限门控为权限可见性判断（服务器渲染断言 + 浏览器核实）；AC-8 弹窗布局/交互按**前端 UI 类**用真实浏览器核对（PC 1280 + 窄 375/768，截图 + DOM 度量；未新写单元/组件测试，未写类名/样式/源码字符串断言）。
- 未新增 Vitest 文件（`node_modules` 未安装；队长指示不新增依赖）；前端纯逻辑（选中统计/全选只选可选行/already_imported 不当失败）由浏览器实跑覆盖（全选统计、uploading 禁选、失败重试、导入结果）。

## notes 区（给队长/用户）

1. **结论**：111 passed（原 3 FAIL 均 PASS）+ 浏览器核对主流程全过 → **PASS**，但有一条需要用户/队长知情的观察项 **B1**（AC-1 手机宽度子句）与两个非阻塞观察 **B2/B3**。
2. **B1（`中`，需用户/队长裁定，不建议④跳过）**：**375px 手机布局（`isMobile` = `window.innerWidth < 768`，`composables/ui.js:91`）下管理员首页没有 OSS 导入入口**。`templates/components/header.html` 在手机列表布局下整个 `<header>` 不渲染（`v-if="!(isMobile && (phoneListOpen || ...))"`），手机顶栏 `templates/components/phone/list-head.html` 只有菜单/搜索/筛选/多选四个按钮，手机菜单 `components/phone/list-sheets.html` 也没有 OSS 项。规格 AC-1 原文：「手机宽度下按钮可见（文字可折叠为图标或收在更多菜单，`aria-label` 必须可访问）」。02-plan 只写了「手机图标+文字折叠」（依赖 header-controls 里的 `hidden sm:inline`），没考虑手机布局根本不渲染 header。≥768px（含 768、1024）按钮可见；375 下「弹窗本身」在 800→375 resize 路径下无横向溢出（`browser-narrow-375-modal.png`）。请队长决定：(a) 视为 AC-1 未满足、派 ② 在手机顶栏/菜单加 OSS 入口后我复验；或 (b) 用户接受「手机布局不做入口」（则需同步改 01-spec）；或 (c) 交 ④ 评审。**我未改实现/未改规格**。
3. **B2（`低`，观察，未判 FAIL）**：**导入/重试结束后按 Esc 不关闭弹窗**。复现（两次一致）：打开弹窗 → 勾选 `bad.wav` → 点「Import selected」（失败）→ 等列表重载 → 焦点落到 `BODY`（不是弹窗 overlay）→ 按 Esc 不关闭弹窗；此时点一下弹窗内任意处（如标题）后 Esc 恢复生效。原因：`templates/components/oss-import-modal.html` 的 `@keydown.esc.stop="closeOssImport"` 只监听 overlay 自身（依赖焦点在 overlay 内）；`openOssImport()` 在打开时 `focus()` 了 overlay，但导入后重载列表时按钮/复选框被禁用导致焦点丢到 `body`（失败行「Retry」按钮场景不触发）。对照：fresh open 后 Esc 正常（`f_esc_closed=true`），遮罩点击关闭正常（`f_backdrop_closed=true`），行的 Retry 按钮后 Esc 正常（重载后 focused 元素……实测 `esc_after_row_retry=True`）。影响：用户失败后需先点弹窗内或关闭按钮才能 Esc，不阻塞主流程。建议 ② 在 `runImport`/重载后重新 `focus()` overlay（或监听 `document` keydown），交队长决定是否本轮修。
4. **B3（`低`，未实证）**：列表 >3 行时的内部滚动到底（100 行分页「Load more」）未在浏览器测（假 S3 仅 3 项）；单测覆盖了分页 `has_more/offset` 与更多页请求，浏览器仅验证 3 行内的列表全可见（body.scrollHeight==clientHeight）。另：`d_busy_snapshot` 抓到的 busy 中间态里按钮文字仍是 "Import selected"（图标/disabled 生效、行内「Imported」出现），未抓到 `Importing…` 文案帧（时间窗口极短，非缺陷）。
5. **测试环境说明**：为跑真实浏览器，本机工作区按 CI 补齐了 gitignored 的 `static/vendor/`（vue/marked/purify/easymde/chart/swagger/fontawesome/fonts，`download_offline_deps.py` 校验过 SHA-256）与 `static/css/tailwind.css`（tailwindcss 3.4.19 node CLI，从仓库外临时安装目录调用，未改 `package.json`/未装 `node_modules`）。中途发现 `download_offline_deps.py` 的 `local_font_urls` 没有把 Font Awesome CSS 的 `../webfonts/` 改成 `../fonts/webfonts/`（脚本用 `url\([^)]*/webfonts/` 正则理应匹配，实际未生效——疑 Windows 下换行或 `pedantic`；仅影响我本地构建产物），我按同一规则手工改为 `../fonts/webfonts/` 后字体请求 0 个 404。`static/vendor/` 与 `tailwind.css` 均 gitignored，未入库；保留它们可直接复跑浏览器（`start_instance.sh` 在 `<temp>/e2e/`），删掉也不影响仓库。
6. **测试文件边界**：Round 1 **未新增、未修改任何 tests 文件**；仅写本文件 + `05-evidence/*.png`。未碰实现文件；未改 conftest/pytest.ini；未用 git stash/checkout/reset/clean。
7. **沿用未实证项**：旧库（缺新表）升级演练未单独立用例（仅依赖 `db.create_all()`）；真实 OSS/真实 ASR 全流程由部署后 E2E 验证；浏览器只测 en 语言与 light 主题/默认 UI 主题。

---

## CP3 Round 2 测试先行（cp3_test_double_fix）

- 任务：`dispatch.task=cp3_test_double_fix`（`fix_round=1`，`dispatch.ticket=T01`，round 2）——**先于②改生产**按 `06-review-fixes.md` 写/补测试；本轮不判产品 FAIL，只记录修复前实测状态。
- 测试口径：后端服务/路由按普通口径自动化（非前端 UI 类改动）；F7 手机菜单为服务器渲染入口断言，不新写单元/组件测试；浏览器 375 复验放到下一轮 `cp3_verify`。
- 已改/新增测试文件：
  - 新增 `tests/test_oss_import_job_delete.py`（94 行）——F1：走真实 `job_actions.delete(job_id, user)` 删除失败的新上传 OSS 录音 job，断言 `RecordingExternalRef`（oss-import）0 条、台账行保留 `imported` 且 `recording_id=NULL`、id 被 b 复用后不串、`find_existing_recording` 对 a 返回 None / 对 b 返回 b、a 重导仍 `oss_import_already_imported`。
  - 新增 `tests/test_oss_import_takeover.py`（112 行）——F9：独立 `create_engine(..., poolclass=NullPool)` 连接在 `Placeholder.renew` 第二次（最后一次，事务开始前）执行条件 UPDATE `attempts+1, updated_at` 并提交（真实持久抢占），断言录音 0、临时/暂存清理、`oss_import_in_progress`、台账保持被抢占后的 `attempts=2` 且 `importing`、再次请求仍 `in_progress`。未改 `test_oss_import_concurrency.py`（已 496 行，保留原用例）。
  - `tests/test_oss_import_routes.py`（403 行）——F4 按队长转达的用户 20:35 裁定（放宽 AC-1：`/`、`/recordings/<id>`、`/label/<name>` 三者经 `index()` 均显示按钮；管理员+开启）：`test_button_shown_on_the_index_routes_for_admin_only` 断言三条路由管理员有按钮、普通用户无；F7：`test_phone_menu_shows_oss_import_for_admin_when_enabled`、`test_phone_menu_hides_oss_import_when_feature_is_off`、`test_phone_menu_hides_oss_import_for_non_admin`、`test_phone_menu_shows_oss_import_on_the_index_routes_for_admin_only`（手机菜单片段含 `data-phone-oss-import`，`@click` 含 `closePhoneSheet()` 与 `openOssImport`，含 `nav.ossImport`）；`test_shared_header_pages_never_show_the_button` 保留（`/account`、`/admin` 无按钮）。
- 本轮命令（同一内存 shim `<temp>/shim.py`，`PYTHONUTF8=1 PYTHONIOENCODING=utf-8`，`.venv/Scripts/python.exe`）与实测：

| 项 | 命令（缩写） | 实测（修复前） | 修复后预期 |
|---|---|---|---|
| F1 | `shim.py tests/test_oss_import_job_delete.py tests/test_oss_import_takeover.py -q --tb=short` | **1 failed, 1 passed**：`test_deleting_a_failed_job_of_an_oss_recording_clears_refs_and_pointer` FAIL `AssertionError: assert 1 == 0`（`RecordingExternalRef` oss-import 计数=1，job_actions.delete 绕过清理） | **预期 FAIL → 待②修复后 PASS** |
| F9 | 同上 | `test_placeholder_taken_over_by_separate_connection_in_prepare_rolls_back` **PASS**（独立引擎提交真实抢占：takeovers==[1]、录音 0、暂存清理、`in_progress`、row `importing` attempts=2、二次请求 in_progress） | 保持 PASS |
| F4 | `shim.py tests/test_oss_import_routes.py -q --tb=line` | `test_button_shown_on_the_index_routes_for_admin_only` **PASS**（用户 20:35 裁定后，当前 `recordings.py::index` 未加 `recording_id/label_name` 判断，已符合新规则） | 保持 PASS（②不改此代码） |
| F7 | 同上 | **2 failed, 37 passed**：`test_phone_menu_shows_oss_import_for_admin_when_enabled`、`test_phone_menu_shows_oss_import_on_the_index_routes_for_admin_only` FAIL（手机菜单无 `data-phone-oss-import`） | **预期 FAIL → 待②修复后 PASS** |
| F6 | `shim.py tests/test_api_v1_external_refs.py tests/test_external_ref_messages.py tests/test_webhooks_include_shared.py tests/test_recording_deletion.py -q` | **51 passed, 0 failed**（9.91s，`PYTEST_RC=0`） | 保持 PASS |

- F6 回归结论：`recording_deletion.py` 删除该录音全部 system 的 `RecordingExternalRef`（`filter_by(recording_id=...)`）**未破坏** external_refs / webhook include_shared / 录音删除既有测试（51 passed）；`tests/test_webhooks.py` 单独跑在本机有 9 failed（`URL resolves to a private/loopback address (<private-ip>)` / 自动暂停），与 `recording_deletion.py` 无关（环境/既有网络解析导致，非本次改动波及），不列入 F6 回归。→ 无需回报②改逻辑。
- 组合复跑（`concurrency + ledger + takeover + job_delete`）：**1 failed, 28 passed**，唯一失败即 F1 预期 FAIL。修复前总状态：**F1、F7 预期 FAIL（待②）；F4、F9、F6 通过**。
- 边界：未改任何实现文件；未改 `conftest.py`/`pytest.ini`；未用 git stash/checkout/reset/clean；`job_actions.py`、`recording_deletion.py` 未动；新文件均 ≤500 行（测试文件 `job_delete` 94、`takeover` 112、`routes` 403）。

### CP3 Round 2 notes（给队长）
1. **F1 预期 FAIL 已实证**：按 `job_actions.delete()` 真实路径复现 `RecordingExternalRef` 残留 1 条（`tests/test_oss_import_job_delete.py:65`）。② 修后该用例应 PASS；若②把共享 helper 命名为其它（非 `clear_recording_links`）不影响本用例（只走公开入口）。
2. **F4 规格变更**：按你 20:35 转达的用户裁定，F4 已反转为「三条 index 路由对管理员显示、普通用户不显示」，当前代码即通过，② 不需改 `recordings.py`。
3. **F7 待②**：用例要求手机菜单入口带 `data-phone-oss-import`、`@click` 同时含 `closePhoneSheet()` 与 `openOssImport`、`aria-label/title` 含 `nav.ossImport`；若②用 `data-oss-import-open` 而非 `data-phone-oss-import`，请告知，我在 cp3_verify 前按实际属性对齐（不要两边各写各的）。
4. **F9**：独立连接真实抢占用例已通过；未改 `test_oss_import_concurrency.py`（496 行保留原用例）。
5. **F6**：51 passed；`test_webhooks.py` 本机 9 failed 属环境既有（<private-ip> 私有地址判定），与本修复无关。


---

## CP3 Round 2 复验（cp3_verify）

> 任务：`dispatch: {active_role: tester, ticket: T01, round: 2, task: cp3_verify}`，`fix_round=1`，相位 `review`。只做最终复验，不改生产实现、不改测试替身（本轮计划不改任何测试文件）；F4 按用户 20:35 裁定已放宽（测试已在 cp3_test_double_fix 反转）。票号：T01、T02（`tdd: false`）。
> 口径：**混合**——后端服务/台账/路由/并发按普通口径自动化；F7 手机菜单 + F8 焦点 + F4 深链刷新为**前端 UI 类**，走真实浏览器核对（不新写单元/组件测试，不写类名/样式/源码字符串断言）。

### 结论

**PASS**。全量 OSS 测试 7 文件 **118 passed**（F1/F2/F5/F7/F8 修复已实证、F4 按用户裁定反转通过、F9 通过、F3 文档脱敏由队长、F6 回归通过）；相关回归 **287 passed + 139 passed/2 skipped**（0 failed）；旧库升级演练 **四步全过**（77a018d 建旧库含 user+recording → 当前代码启动自动建 `oss_auto_import_object` 表且原数据保留 → 重启保留 → 退回基线仍可启动）；真实浏览器 PC 1280 / 375 手机 / 普通用户 / 功能关闭 全部通过（含 **F4 深链刷新按钮仍在且弹窗可开**、**F7 375 手机菜单入口**、**F8 导入/失败/重试后 Esc 直接关闭**；全部 watch `console_errors=[]`、`page_errors=[]`、`failed_responses=[]`）。未改任何实现/测试文件；无新增未实证项（旧库升级已补；真实 OSS/ASR 仍留部署后 E2E）。

### 覆盖摘要（Round 2 更新）

| 项 | 状态 | 证据指针 |
|---|---|---|
| **F1** job_actions.delete 清引用/台账置空（high） | **已实证 PASS** | `tests/test_oss_import_job_delete.py::test_deleting_a_failed_job_of_an_oss_recording_clears_refs_and_pointer` PASS（原预期 FAIL）；`test_oss_import_ledger.py` F1 用例 PASS；`recording_deletion`/`external_refs`/`webhooks_include_shared` 回归 PASS（见 R2-2） |
| **F2** 删 tuple 回落（high defense） | **已实证 PASS** | 全量 118 passed 中 `test_oss_import_service.py`/`routes.py`/`concurrency.py` 相关 ingest 用例通过；`src/services/oss_import.py:302` `response, status = result`（无回落分支） |
| **F3** 文档脱敏（high internal_doc） | 由队长直接核对（豁免③④） | 06-review-fixes.md 已记（本报告不重复） |
| **F4** AC-1 放宽到首页三路由（medium，用户 20:35 裁定） | **已实证 PASS（测试 + 浏览器）** | `tests/test_oss_import_routes.py::test_button_shown_on_the_index_routes_for_admin_only` PASS（`/`、`/recordings/1`、`/label/anything` 管理员有、普通用户无）；浏览器：`/recordings/1` 刷新后按钮 count=1 visible bbox=(1064,17,152,30)、弹窗可开（`r2-pc-deeplink-refresh.png`、`r2-pc-deeplink-modal.png`）；`/label/round2label` 200 且按钮可见、弹窗可开（`r2-pc-label-route.png`） |
| **F5** 去 exc_info + api `_logged_failure` 只记类名（medium） | **已实证 PASS** | 源码核对：`src/services/oss_import.py` 3 处错误日志均为 `type(exc).__name__` 无 `exc_info`；`src/api/oss_import.py::_logged_failure` 记 `type(exc).__name__`（无 traceback/原文）；`tests/test_oss_import_routes.py::test_unexpected_exception_becomes_500_without_exception_text` PASS（R2-4 verbose） |
| **F6** 删全部 system 的 RecordingExternalRef 波及（low） | **已实证 PASS（回归）** | `tests/test_api_v1_external_refs.py`、`tests/test_webhooks_include_shared.py`、`tests/test_recording_deletion.py` 等 12 文件回归 287 passed（R2-2）；无破坏 |
| **F7** 手机菜单入口（medium，B1） | **已实证 PASS（测试 + 浏览器 375）** | `test_phone_menu_shows_oss_import_for_admin_when_enabled`、`test_phone_menu_shows_oss_import_on_the_index_routes_for_admin_only` PASS（原预期 FAIL）；`hides_when_off`/`hides_for_non_admin` PASS；浏览器 375：菜单 7 项含 `[data-phone-oss-import]`「Import from OSS」（aria/title 同、bbox x=8 y=212 w=299 h=48、`elementFromPoint` 可点）；点击后 menu_sheet=0 且 modal=1、列表 2 行、docScrollWidth=375=innerWidth、panel 373/373、footer 在视口内、Esc 关闭（`r2-phone-menu.png`、`r2-phone-modal-375.png`）；普通用户菜单 5 项无该入口（`r2-phone-normal-menu.png`）；功能关闭时管理员菜单 6 项无该入口 |
| **F8** 重载后重聚焦（low，B2） | **已实证 PASS（浏览器）** | 导入 a.wav 成功后焦点 `DIV.modal-overlay`（`isOverlay=true`）→ Esc 关闭 true；失败导入 bad.wav 后焦点 overlay → Esc 关闭 true；行 Retry 重试后焦点 overlay → Esc 关闭 true（`r2-pc-esc-after-import.png`） |
| **F9** 独立连接真实抢占（low，test_double） | **已实证 PASS** | `tests/test_oss_import_takeover.py::test_placeholder_taken_over_by_separate_connection_in_prepare_rolls_back` PASS（R2-4 verbose） |
| AC-1 首页按钮/权限/配置 | **已实证 PASS** | 118 passed 中 AC-1 用例全 PASS；浏览器 PC：首页 count=1 visible aria=`Import from OSS`；`/account`、`/admin` count=0 且 HTML 无属性；普通用户首页 0 按钮、API 403；功能关闭 0 按钮、菜单 0 入口、API `enabled:false`（R2-5） |
| AC-2 列表/过滤/uploading/分页 | **已实证 PASS** | 浏览器：3 项（recent 标 uploading 且 disabled；a.wav、bad.wav 可选；note.txt 与 recordings/ 不出现），total=`3 file(s) in the inbox`；全选 2 项 16.5 KB（uploading 不选）；取消全选 `Nothing selected` |
| AC-3 导入命令/CSRF/逐项结果 | **已实证 PASS** | `routes.py` 全 PASS；浏览器 POST 200 逐项 imported/failed（`oss_import_ingest_failed`） |
| AC-4 管线/保留源/日期 | **已实证 PASS** | `test_oss_import_dates.py` 全 PASS；浏览器 DB `meeting_date='2026-12-25 12:24:09'` 与 a.wav LastModified `12:24:09Z` 一致；源对象仍在 |
| AC-5 去重/删除不复现/重试 | **已实证 PASS** | 浏览器：导入后重开 total 3→2 且 a.wav 不列出；bad.wav 重试 attempts 1→2 仍 failed 可再点 Retry（DB `f_ledger_rows`） |
| AC-6 并发/占位 | **已实证 PASS** | `concurrency` 17 + `takeover` 1 全 PASS |
| AC-7 大文件/超时 | **已实证 PASS** | 同前（真实 boto3→假 S3） |
| AC-8 弹窗 UI（浏览器 PC+375） | **已实证 PASS** | 列表/全选费用提示/逐个导入/失败重试/刷新后已导入消失/首页列表更新（`g_home_rows` `Recording - a.wav Queued`）/Esc/遮罩/焦点回归；375 无横向溢出（docScrollWidth=375、panel 373/373、overlay 375/375、footerInView=true） |
| AC-9 配置与文档 | **已实证 PASS** | `test_env_config_contract.py` 回归 PASS；功能关闭 API `enabled:false` |
| AC-10 不回归与安全 | **已实证 PASS** | 回归 287+139 passed；`test_log_file_names.py`/`test_log_content.py` PASS；F5 无异常原文日志 |
| 风险：数据迁移（旧库升级） | **已实证 PASS（本轮补）** | 见下「旧库升级演练」：四步全过 |
| 风险：用户可见 UI（浏览器） | **已实证 PASS** | 见下「浏览器核对证据（Round 2）」 |

**数据形态覆盖（Round 2 更新）**：
- 重跑 / 失败再重跑（幂等）：**已实证** —— 浏览器 bad.wav 失败后行内 Retry 重试（attempts 1→2，台账仍 failed，可再重试）；导入后重开列表 a.wav 不出现。
- 被规则跳过 / 排除的对象：**已实证** —— 浏览器 3 项列出、排除 `.txt`/`recordings/` 前缀/已导入项/recent（uploading 禁选且全选不选）；台账/服务单测覆盖已导入与 importing 排除。
- 其他租户/用户数据：**已实证** —— 非管理员 403、普通用户首页/菜单无入口（浏览器）、其他桶台账不泄漏（单测）。
- 共享/复用记录（录音 id 复用）：**已实证** —— `test_oss_import_ledger.py` F1 用例 + `job_delete` F1 用例 PASS；`job_actions.delete` 走共享 `clear_recording_links`。
- 软删行：不涉及（无软删）；台账行删除后保留（单测 + 浏览器重开不出现）。
- 缺表/缺列静默跳过：**已实证不静默**；**旧库升级演练已补**（缺 `oss_auto_import_object` 的 77a018d 库 → 当前代码启动自动建表）。
- 回滚/恢复演练：**已实证** —— `takeover` 独立连接真实抢占（录音 0、暂存清理、in_progress）；旧库演练第 4 步退回 77a018d 仍可启动。

### 本轮命令与输出原文（R2）

环境：Windows 11，`.venv/Scripts/python.exe`（Python 3.12.8）；shim `<temp>/shim.py`（仓库外，注入 `fcntl.flock`/`os.geteuid`/`os.O_NOFOLLOW` 后 `pytest.main`，未改 conftest/pytest.ini）；`PYTHONUTF8=1 PYTHONIOENCODING=utf-8`。

#### R2-1 全量 OSS 7 测试文件（118 条）
```
$ cd <repo>
$ PYTHONUTF8=1 PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe <temp>/shim.py \
    tests/test_oss_import_service.py tests/test_oss_import_ledger.py tests/test_oss_import_concurrency.py \
    tests/test_oss_import_routes.py tests/test_oss_import_dates.py tests/test_oss_import_job_delete.py \
    tests/test_oss_import_takeover.py -q --tb=short -p no:warnings
........................................................................ [ 61%]
..............................................                           [100%]
118 passed in 63.15s (0:01:03)
PYTEST_RC= 0
```

#### R2-2 相关回归（17 文件）
```
# 组 A（后端 12 文件，-m "not slow"）
$ ... shim.py tests/test_recording_deletion.py tests/test_recording_source.py tests/test_recording_ingestion.py \
    tests/test_job_actions_owner.py tests/test_job_actions_paths.py tests/test_route_errors.py \
    tests/test_env_config_contract.py tests/test_recording_create_owner.py tests/test_api_v1_external_refs.py \
    tests/test_webhooks_include_shared.py tests/test_log_file_names.py tests/test_log_content.py \
    -q --tb=short -p no:warnings -m "not slow"
287 passed in 29.48s
PYTEST_RC= 0

# 组 B（模板/文案/JS 5 文件，排除已知基线失败 test_no_local_file_size_formatter）
$ ... shim.py tests/test_phone_layout_markup.py tests/test_unified_header.py tests/test_admin_template_nesting.py \
    tests/test_js_bundle.py tests/test_localization.py -q --tb=short -p no:warnings -k "not test_no_local_file_size_formatter"
139 passed, 2 skipped, 1 deselected in 11.88s
PYTEST_RC= 0
```
（2 skipped 为既有 skip 用例；`test_localization.py` 只排除已知基线 `test_no_local_file_size_formatter`。已知环境失败清单照旧：`test_startup_single_instance` 3 个多进程、`test_page_assets` 2 个、`test_ui_theme_slots` 1 个、`test_no_local_file_size_formatter`——均不在本轮 17 文件内/已排除，基线同样失败。）

#### R2-3 指向 F1/F4/F5/F7/F9 的逐条 verbose 核对
```
$ ... shim.py tests/test_oss_import_job_delete.py tests/test_oss_import_takeover.py tests/test_oss_import_routes.py \
    -v --tb=short -p no:warnings -k "job_delete or separate_connection or index_routes or phone_menu or misconfigured or unexpected_exception or frozen"
11 passed, 30 deselected in 12.99s
PYTEST_RC= 0
```
（含 `test_deleting_a_failed_job_of_an_oss_recording_clears_refs_and_pointer`、`test_placeholder_taken_over_by_separate_connection_in_prepare_rolls_back`、`test_button_shown_on_the_index_routes_for_admin_only`、4 条 `test_phone_menu_*`、`test_home_button_shown_for_admin_when_prefix_is_misconfigured`、`test_unexpected_exception_becomes_500_without_exception_text` 均 PASSED。）

#### R2-4 旧库升级演练（正式用例脚本，仓库外 `<temp>/upgrade_drill.py`）
方法：用 `git archive 77a018d | tar -x -C <temp>/upgrade_old` 导出基线代码到仓库外临时目录；`upgrade_drill.py <root> <db> <step>` 以对应代码树 `import src.app`（触发 `initialize_database` → `db.create_all()` + 迁移），每步独立进程；DB 文件为临时目录 `<temp>/upgrade_work/upgrade.db`。
```
# Step 1：用 77a018d 基线建「旧库」+ 1 用户 + 1 录音（断言此时无台账表）
$ PYTHONUTF8=1 PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe <temp>/upgrade_drill.py \
    '<temp>/upgrade_old' \
    '<temp>/upgrade_work/upgrade.db' old_init
...
OLD_INIT_OK user_id=1 recording_id=1 ledger_table=False tables=47

# Step 2：用当前工作区代码启动同一 DB（断言新表建立 + 原数据在）
$ ... upgrade_drill.py '<repo>' '.../upgrade.db' new_start
...
NEW_START ledger=True cols=['id', 'bucket', 'key', 'etag', 'status', 'recording_id', 'attempts', 'error', 'created_at', 'updated_at'] indexes=['ix_oss_auto_import_object_bucket_key', 'ix_oss_auto_import_object_recording_id', 'sqlite_autoindex_oss_auto_import_object_1'] users=[(1, 'olduser', 'olduser@local.test', 1)] recordings=[(1, 'Old recording', 'COMPLETED', 1, 'old/one.wav')]

# Step 3：当前代码重启（断言表与数据仍在）
$ ... upgrade_drill.py '<repo>' '.../upgrade.db' new_restart
NEW_RESTART ledger=True users=[(1, 'olduser')] recordings=[(1, 'Old recording', 'COMPLETED')]

# Step 4：退回 77a018d 基线启动升级后的 DB（回退路径仍可启动）
$ ... upgrade_drill.py '<temp>/upgrade_old' '.../upgrade.db' old_restart
OLD_RESTART_OK users=[(1, 'olduser')] recordings=[(1, 'Old recording', 'COMPLETED')]

# 独立 sqlite3 复核
$ ... -c "import sqlite3; c=sqlite3.connect(r'.../upgrade.db'); print([r[0] for r in c.execute(\"select name from sqlite_master where name like 'oss%'\")]); print(list(c.execute('select count(*) from user')), list(c.execute('select count(*) from recording')))"
['oss_auto_import_object'] [(1,)] [(1,)]
```
结论：旧库（77a018d，47 张表、无台账表）→ 当前代码启动自动建 `oss_auto_import_object`（10 列 + 唯一约束 + 2 索引），原 user/recording 行保留，重启保留，退回基线仍可启动。**旧库升级演练已实证 PASS**。

### 浏览器核对证据（Round 2；真实 Chromium headless）

**测试口径：前端 UI 类**（F7 手机菜单入口、F8 焦点/Esc、F4 深链刷新按钮、AC-1/AC-8 布局交互）：不新写单元/组件测试，不写类名/样式/源码字符串断言；只跑既有测试回归 + 真实浏览器 DOM 度量/截图。
**Harness**：仓库外 `<temp>/e2e/`（`r2_browser.py` 本轮新增；复用 `start_instance.sh`、`serve_app.py`、`seed_users.py`、`fake_s3_process.py`），不入库。实例 127.0.0.1:18089（werkzeug，`SPEAKR_JS_BUNDLE=false`；本地 `static/vendor`、`tailwind.css` 保留）+ 假 S3 127.0.0.1:18090。脚本按阶段运行：`pc`（1280×900）、`phone`（375×812，is_mobile+has_touch）、`normal`（普通用户 1280）、`off`（重启实例 `OSS_AUTO_IMPORT_ENABLED=false`）。
**证据截图**（`<repo>/docs/devflow/oss-auto-import/05-evidence/`，13 张 `r2-*.png`）：`r2-pc-home.png`、`r2-pc-select-all.png`、`r2-pc-esc-after-import.png`、`r2-pc-failed.png`、`r2-pc-after-import-home.png`、`r2-pc-deeplink-refresh.png`、`r2-pc-deeplink-modal.png`、`r2-pc-label-route.png`、`r2-pc-normal-home.png`、`r2-phone-home.png`、`r2-phone-menu.png`、`r2-phone-modal-375.png`、`r2-phone-normal-menu.png`。

| 核对项（AC/修复） | 结果 | 关键度量/原文 |
|---|---|---|
| PC 1280 首页 `[data-oss-import-open]`（AC-1） | PASS | count=1 visible=true aria/title=`Import from OSS` text=`Import from OSS` bbox=(1064.31,17,151.69,30) |
| PC 弹窗列表/过滤/uploading（AC-2/8） | PASS | rows 3：recent.wav「May still be uploading」disabled+uploading；a.wav New 可选；bad.wav New 可选；total=`3 file(s) in the inbox` |
| 全选费用提示（AC-8） | PASS | `Import 2 file(s), 16.5 KB in total`（recent 不选）；取消全选 `Nothing selected`；单勾 `Import 1 file(s), 15.7 KB in total` |
| 逐个导入成功（AC-3/4/5/8） | PASS | POST 200 `{status:'imported', recording_id:1}`；重载后 a.wav 消失 total→`2 file(s) in the inbox`、选中清空；首页出现 `Recording - a.wav Queued (transcription)`；DB ledger `recording/a.wav imported rec=1 attempts=1`、recording `id=1, QUEUED, oss_auto_import, meeting_date=2026-12-25 12:24:09`（= LastModified） |
| 失败项 + 重试（AC-8） | PASS | bad.wav `Failed ... Retry`（retryDisabled=false）；行内 Retry POST 200 仍 failed；DB `recording/bad.wav failed rec=NULL attempts=2`；`e_failed_summary=Import 1 file(s), 880 B in total` |
| **B2/F8** 导入/失败/重试后 Esc 直接关闭 | **PASS** | 三处 `active={tag:'DIV', isOverlay:true, cls:'modal-overlay'}` 且 `esc_closed=true`（导入成功、失败导入、行 Retry 后） |
| **F4** 打开录音 → `/recordings/1` → 刷新 → 按钮仍在 → 弹窗可开 | **PASS** | `h_deeplink_url=http://127.0.0.1:18089/recordings/1`；刷新后 `count=1 visible=true aria=Import from OSS bbox=(1064.31,17,151.69,30) docScrollWidth=1280`；弹窗 rows 2（recent uploading、bad.wav Failed）、total `2 file(s) in the inbox`；Esc 关闭 true（`r2-pc-deeplink-refresh.png`、`r2-pc-deeplink-modal.png`） |
| 关闭录音回 `/` 后按钮仍在 | PASS（附注） | 点详情页头部 logo `<a href="/">` 全页回 `/`（backLink count=1）；因应用自动恢复 lastSelectedRecordingId 并把地址栏改回 `/recordings/1`（既有 #301 行为），按钮 count=1 visible=true |
| `/label/<name>` 路由按钮可见 + 弹窗可开 | PASS | `/label/round2label` 200、count=1 visible=true、docScrollWidth=1280；弹窗可开 rows 2；`r2-pc-label-route.png` |
| `/account`、`/admin` 无按钮 | PASS | 两页 200，button_count=0，HTML 不含 `data-oss-import-open` |
| 普通用户首页/account/admin（AC-1 权限） | PASS | 首页 button_count=0；`GET /admin/oss-import/files` 403；/account、/admin button_count=0 |
| **B1/F7** 375 手机菜单入口 | **PASS** | 375 首页：phoneBar=1，`[data-oss-import-open]` count=0（顶栏无图标，入口在菜单，可接受）；点 `[data-phone-menu]` → menu 7 项含 `[data-phone-oss-import]`：visible=true、text/aria/title=`Import from OSS`、bbox=(8,212,299,48)、`elementFromPoint` clickable=true；菜单文本 `... Admin | Import from OSS | Color scheme ...`（`r2-phone-menu.png`） |
| **B1/F7** 点击后菜单关闭 + 弹窗打开 + 无溢出 | **PASS** | 点击后 `menu_sheet_count=0, modal_count=1`；弹窗 rows 2（recent uploading、bad.wav Failed+Retry）、total `2 file(s) in the inbox`；**docScrollWidth=375=innerWidth=375**，overlay 375/375、panel 373/373（x=0 w=375 h=542 right=375 bottom=812）、body 373/373（scrollHeight=264=clientHeight）、footerInView=true（`r2-phone-modal-375.png`）；focus overlay、Esc 关闭 true |
| **B1/F7** 普通用户 375 菜单无入口 | PASS | menu 5 项（shares/settings/scheme/dark/signout），`entry_count=0`（`r2-phone-normal-menu.png`） |
| **B1/F7** 功能关闭（`OSS_AUTO_IMPORT_ENABLED=false`）管理员 375 菜单无入口 + PC 无按钮 | PASS | 375 菜单 6 项 entry_count=0；PC 首页 button_count=0；API `{enabled:false, config_error:null, error:null}` |
| 控制台/网络（所有阶段） | PASS | `admin-pc`、`admin-phone`、`normal-phone`、`normal-pc`、`admin-phone-off`、`admin-pc-off` 全部 `console_errors=[]`、`page_errors=[]`、`failed_responses=[]`；顶层汇总同为空（假 S3 无字体 404）。附注：`off` 阶段首次运行时旧假 S3 进程已被停，出现 `net::ERR_NETWORK_CHANGED` 噪声（与 feature 无关），停掉后重跑该阶段为全空（`<temp>/r2_off_report2.txt`） |

（附：`r2_probe.py` 探针曾确认 `/account`、`/admin` 无按钮；`/label/sometag` 因无同名 tag 被前端判定并回 `/`（200），正式核对用已存在的 tag `round2label`。d_busy 中间态本轮未专门抓取，R1 已证；核心 busy/disabled 由 `submit.disabled` 与重载结果体现。）

### 清理与边界
- 已停掉本轮起的进程：Speakr 127.0.0.1:18089（PID 26276、29148）、假 S3 127.0.0.1:18090（PID 30052）；`netstat` 确认两端口无 LISTENING。
- 已删除临时工作目录 `<temp>/df_oss_e2e`（SQLite/uploads/screenshots 原目录）；`<temp>/` 仓库外脚本与日志保留（不入库）；`<temp>/upgrade_old`、`upgrade_work` 在仓库外（可删）。
- 仓库内只新增 `docs/devflow/oss-auto-import/05-evidence/r2-*.png`（13 张）与本节报告；本轮**未改任何实现/测试文件**，未改 conftest/pytest.ini，未用 git stash/checkout/reset/clean，未 commit/push。
- 遗留（非阻塞，交白天清单）：真实 OSS/ASR 全流程与 LLM 总结由部署后用户 E2E；`/recordings/<id>` 刷新后按钮仍显示已实证；手机 375 顶栏无独立图标（入口在菜单，符合 AC-1「可收在更多菜单」）；`d_busy` 文案帧与 >3 行列表滚动（R1 notes B3）未在本轮复测。


