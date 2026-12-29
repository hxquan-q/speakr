# T01 实现说明（summary-prompt-redesign）

## 1. 改动摘要与涉及文件

按 01-spec「新提示词草案」与 AC-6a（CP1 已批准）修改两个生产文件，未触碰任何测试文件、模板、前端或其它源码。

| 文件 | 行数变化 | 改动 |
|---|---|---|
| `src/config/prompts.py` | 54 → 72 | `DEFAULT_SUMMARY_PROMPT` 整段替换为 01-spec 草案全文（七节：Meeting Time / Topic / Key Points / Conclusions / Next Steps / Suggestions / Speakers；输出语言为中文时标题固定为「会议时间 / 会议主题 / 要点 / 结论 / 下一步 / 建议 / 发言人」，其他语言用英文标题；Meeting Time 取上下文中的会议时间，未给出写 not specified、不得编造；Rules 四条：只用转写与上下文不编造、短录音一两句带过、内容够多不得太短且各节覆盖足够细节、提示词不设字数上限）。同步更新常量上方注释，说明七节顺序、中文固定标题、会议时间来源、短/长录音规则与 `SUMMARY_MAX_TOKENS` 边界。 |
| `src/transcription_prompts.py` | 280 → 280 | AC-6a 措辞中性化三处：① 非前缀缓存分支系统消息 `You are an AI assistant that generates comprehensive summaries for meeting transcripts. ...` → `You are an AI assistant that summarizes meeting transcripts. ...`（其余后缀原样保留）；② 前缀缓存分支摘要后缀 `Task: produce a comprehensive Markdown summary of the transcript above. ...` → `Task: produce a Markdown summary of the transcript above following the Summarization Instructions exactly. ...`；③ `build_incognito_summary_prompt` 系统消息 `generates comprehensive summaries` → `summarizes meeting transcripts`（语言后缀原样保留）。**共享前缀 `SHARED_LLM_SYSTEM_MSG` 与 `shared_user_prefix` 字节未变**，仅改摘要任务后缀/系统消息。 |

说明：
- AC-2 生效路径（init_db 种子、`resolve_summary_prompt_detail` 默认分支、incognito 回退、后台/账户页回退）均引用同一常量，自动生效，未改这些文件。
- 未改 `templates/admin.html`、`static/js/account/main.js`（AC-5/改动方案要求不改）。
- 两文件物理行数均 ≤500；未新增控制流，嵌套深度不变；无需豁免。
- 提示词正文保留英文原文（含中文固定标题字面量），输出语言机制由既有 `Language Requirement` 指令负责（AC-4），未新增加配置项/env（AC-5）。
- 未 commit / push / 部署 / 改生产数据；未动主工作区其它未提交文档与 `.venv/`。

## 2. 验证证据（实际执行命令与输出原文）

环境：Windows 11，仓库根目录，`<venv-python>`（Python 3.12）；pytest 经仓库外内存 shim（不落盘、不改 conftest/pytest.ini）注入 `fcntl` / `os.geteuid` / `os.O_NOFOLLOW` 后调用 `pytest.main`；命令环境 `PYTHONUTF8=1 PYTHONIOENCODING=utf-8`。以下输出已按要求脱敏（日志中的本机临时路径未抄录）。

### 2.1 编译检查

```
$ <venv-python> -m py_compile src/config/prompts.py src/transcription_prompts.py
COMPILE_OK
```

### 2.2 指定测试集

```
$ <venv-python> -c "<内联 shim; pytest.main(['tests/test_default_summary_prompt.py', 'tests/test_prefix_cache_prompts.py', 'tests/test_incognito_text_paths.py', '-q', '--tb=short', '-p', 'no:warnings'])"
F...F........................                                            [100%]
...
FAILED tests/test_default_summary_prompt.py::test_default_summary_prompt_is_meaningful
FAILED tests/test_prefix_cache_prompts.py::test_flag_off_keeps_upstream_prompts
2 failed, 27 passed in 10.74s
PYTEST_RC= 1
```

失败原因均为 ③ 待同步的测试断言（不是实现缺陷，③ 会改测试，本票按红线未改测试文件迁就）：
- `test_default_summary_prompt.py::test_default_summary_prompt_is_meaningful`：仍断言旧章节 `Minutes` / `Key Issues Discussed` / `responsible party`，新默认提示词已无这些章节（`AssertionError: missing expected section: Minutes`）。
- `test_prefix_cache_prompts.py::test_flag_off_keeps_upstream_prompts`：仍断言旧系统消息前缀 `You are an AI assistant that generates comprehensive summaries for meeting transcripts.`，新文案已改为 `...that summarizes meeting transcripts.`。

其余 27 项通过，包括：
- `test_default_summary_prompt.py::test_fresh_install_seeds_the_constant`（新库种子与新常量一致）；
- `test_prefix_cache_prompts.py` 中前缀缓存共享（`test_flag_on_shares_system_and_transcript_prefix`、时间戳镜像、breakpoints 等）全部通过，说明 `SHARED_LLM_SYSTEM_MSG` 与共享前缀字节一致性未被破坏；
- `test_incognito_text_paths.py` 全部通过（含系统消息语言后缀断言）。

### 2.3 LLM 消息夹具测试（额外自查，AC-6a 影响范围记录）

```
$ <venv-python> -c "<内联 shim; pytest.main(['tests/test_llm_messages_unchanged.py', '-q', '--tb=line', '-p', 'no:warnings'])"
F.                                                                       [100%]
...
FAILED tests/test_llm_messages_unchanged.py::test_llm_messages_are_identical_to_the_capture_from_master
1 failed, 1 passed in 7.07s
PYTEST_RC= 1
```

`AssertionError: summary messages changed with off`：`tests/fixtures/llm_messages/prefix_cache_layout.json` 仍记录旧系统消息与旧摘要后缀。属 AC-6a 计划内、由 ③ 在审阅后以 `CAPTURE_LLM_MESSAGES=1` 重写夹具同步（本票未改测试/fixture）。

### 2.4 差异与行数

```
$ git diff --stat
 src/config/prompts.py                        | 44 ++++++++++++++++++++--------
 src/transcription_prompts.py                 | 12 ++++----
（另有队长维护的 docs/devflow/QUEUE.md、docs/devflow/delivery-platform-sync/STATE.md 为工作区既有未提交改动，本票未碰）

$ wc -l src/config/prompts.py src/transcription_prompts.py
   72 src/config/prompts.py
  280 src/transcription_prompts.py
```

## 3. open questions

无。

## 4. CP3 修复段（cp3_fix，fix_round=1）

### 4.1 本轮改动摘要与涉及文件

任务正本：`06-review-fixes.md`（F1–F7；本轮只做 `fix_owner=implementer` 行，即 F1–F5 的生产/文档侧）。

| 文件 | 行数变化 | 本轮改动 | 对应 |
|---|---|---|---|
| `src/config/prompts.py` | 72 → 79 行 | `DEFAULT_SUMMARY_PROMPT` 修订：① 开头改为「按顺序使用这些分节，除非录音很短（见 Rules）」，正文跟随输出语言、标题按规则固定不翻译（中文固定标题 / 其他语言英文标题）；② Meeting Time 取上下文 `Recording date` / `Recording time (local)`（明确不用 `Current date`），仅日期时只写日期不带时间，都没有时写会议时间未给出/未指定（不写死「未注明」），不编造日期时间；③ Suggestions 明确是基于讨论给团队/组织者的建议、不得写成会议事实或决议、无依据时一行说明；④ 短录音规则改为用一两句代替七个分节（不写分节标题、不凑内容）。同步更新常量上方注释。提示词正文保留英文，未含 HTML 转义敏感字符（避免账户页转义后无法与常量逐字节匹配）。 | F1/F2/F3/F4 |
| `src/transcription_prompts.py` | 280 → 295 行 | 新增 `_HEADING_RULE_NOTE`（分节标题按提示词标题规则固定、不翻译）；`build_summary_prompt` 前缀缓存开（user 后缀 `Language Requirement`）、前缀缓存关（system `Language Requirement`）与 `build_incognito_summary_prompt`（user `language_directive`）三处输出语言语句追加该说明。**`SHARED_LLM_SYSTEM_MSG` 与 `shared_user_prefix` 字节未变**；标题提示词未改。 | F1 |
| `docs/devflow/summary-prompt-redesign/01-spec.md` | 同步 | AC-1 改为修订后口径（标题固定规则、会议时间来源与「未给出/未指定（接受自然翻译）」、建议非事实/无内容一行说明、短录音代替七节）；AC-4 改为「正文跟随输出语言；标题按规则固定，不在 Language Requirement 强迫翻译」；「新提示词草案」代码块与 `DEFAULT_SUMMARY_PROMPT` 逐字同步。 | F1–F4 文档同步 |
| `docs/devflow/summary-prompt-redesign/04-impl/T01-notes.md` | 追加本段 | CP3 修复记录与验证证据 | — |

未改动（本轮）：
- 未改任何测试文件与 fixture（`tests/test_default_summary_prompt.py`、`tests/test_transcription_prompts.py` 等测试修改为 ③ 先行改动；`tests/fixtures/llm_messages/prefix_cache_layout.json` 待 ③ `cp3_verify` 重生成）。
- **F5 未施工（BLOCKED / open question，见 4.3）**：未改 `static/js/admin/main.js`、`templates/admin.html` 或 `src/api/admin.py`。
- 未动 `templates/admin.html` 系统提示词静态预览段落、`static/js/account/main.js`（已知残留，按 06-review-fixes 本轮不改）。
- 未 commit/push/部署/改生产；未动 STATE/QUEUE、`docs/devflow/delivery-platform-sync/*`、`.venv/`。
- 两改动代码文件均 ≤500 行（79 / 295），仅字符串/常量与注释变更，未新增控制流（嵌套深度不变），未新增配置/env，无 C1/C2 违规。

### 4.2 验证证据（实际执行命令与输出原文）

环境：Windows 11 + Git Bash；`<venv-python>` = 工作区 `.venv` Python 3.12；pytest 经仓库外内存 POSIX shim（只注入 `fcntl.flock` / `os.geteuid` / `os.O_NOFOLLOW`，不落盘、不改 conftest/pytest.ini），`PYTHONUTF8=1`；日志中的本机临时路径未抄录。

```
$ <venv-python> -m py_compile src/config/prompts.py src/transcription_prompts.py
COMPILE_OK

$ wc -l src/config/prompts.py src/transcription_prompts.py
   79 src/config/prompts.py
  295 src/transcription_prompts.py

$ node --check static/js/admin/main.js
NODE_CHECK_OK
```

目标 5 文件（③ 修前红 7 条的复跑）：

```
$ PYTHONUTF8=1 PYTHONIOENCODING=utf-8 <venv-python> -c "<内存 POSIX shim; pytest.main([
    'tests/test_default_summary_prompt.py',
    'tests/test_prefix_cache_prompts.py',
    'tests/test_incognito_text_paths.py',
    'tests/test_transcription_prompts.py',
    'tests/test_llm_messages_unchanged.py',
    '-q', '--tb=line', '-p', 'no:warnings'])>"
...................................................F.                    [100%]
=================================== FAILURES ===================================
E   AssertionError: summary messages changed with off
    assert [{'role': 'sy... in French.'}] == [{'content': ...ole': 'user'}]
...
tests\test_llm_messages_unchanged.py:210: AssertionError: summary messages changed with off
=========================== short test summary info ============================
FAILED tests/test_llm_messages_unchanged.py::test_llm_messages_are_identical_to_the_capture_from_master
1 failed, 52 passed in 8.25s
PYTEST_RC=1
```

结论：
- ③ 的 7 条修前红全部转绿：`test_chinese_and_english_headings_are_pinned`、`test_meeting_time_comes_from_context_and_is_never_invented`、`test_suggestions_are_advice_not_meeting_facts`、`test_short_recording_allows_one_or_two_sentences`、`test_prefix_cached_language_requirement_keeps_headings_fixed`、`test_upstream_language_requirement_keeps_headings_fixed`、`test_incognito_language_directive_keeps_headings_fixed`。
- `test_llm_messages_unchanged.py::test_llm_messages_are_identical_to_the_capture_from_master` 唯一失败，原因唯一：`build_summary_prompt` 的语言指令追加了 `_HEADING_RULE_NOTE`（系统消息/后缀按预期变化），而 `tests/fixtures/llm_messages/prefix_cache_layout.json` 仍为旧文案；按 05-tests「待 ③ cp3_verify 重生成夹具」属计划内中间态，本轮按红线未改 fixture。
- 共享前缀相关用例（`test_title_and_summary_share_system_message_and_prefix`、`test_flag_on_shares_system_and_transcript_prefix`、`test_flag_on_with_summary_timestamps_keeps_shared_prefix`、breakpoints 两例）全部 PASS；`src/transcription_prompts.py` 的共享前缀/系统消息常量字节未变。
- 其余 `test_default_summary_prompt.py`（含 AC-2 回退路径）、`test_prefix_cache_prompts.py`、`test_incognito_text_paths.py`、`test_transcription_prompts.py` 全部 PASS。

### 4.3 open questions / BLOCKED（F5）

**F5 未交付，原因：目标文件体量超全局代码约束且 01-spec/票内未记录用户批准的豁免。**

- 拟改动文件现有物理行数（实测）：`static/js/admin/main.js` **3894 行**、`templates/admin.html` **3305 行**；备选后端方案还需改 `src/api/admin.py` **3061 行**（若只改 `src/api/system.py` 为 495 行可行，但 `static/js/admin/main.js` 仍必须修改，无法绕过）。
- F5 的语义要求（移除 `static/js/admin/main.js:1394` 硬编码旧模板、`resetDefaultPrompt`/预览回退取服务端新默认）必须修改 `static/js/admin/main.js` 才能完成，因此只要施工就会产生「本轮修改后的代码文件 >500 行且无已记录豁免」的违规。
- 按角色约束「预判破线 → 不写违规代码；只有票/01-spec 已记录用户批准豁免才可照批施工」，本轮未改上述文件，**交队长请用户裁决并补记豁免**。
- 如获豁免，建议的最小改法（待批准后执行；届时需同步更新本 notes 与验证）：
  1. `src/api/admin.py::admin()` 向 `admin.html` 传入 `DEFAULT_SUMMARY_PROMPT`（import 自 `src.config.prompts`）；`templates/admin.html` 的 `admin-bootstrap` 增加 `'adminDefaultSummaryPrompt': admin_default_summary_prompt`（+1 行，不动系统提示词静态预览段落）。
  2. `static/js/admin/main.js`：删除 1394–1397 的旧 `originalDefaultPrompt` 模板（-4 行），改为 `const originalDefaultPrompt = pageData.adminDefaultSummaryPrompt || '';`（+2 行含注释）；`loadDefaultPrompt` 的 `defaultSummaryPrompt.value = promptSetting.value || originalDefaultPrompt;`（+1 处小改）。`resetDefaultPrompt` 与 `templates/admin.html:1938` 的 `defaultSummaryPrompt || originalDefaultPrompt` 即自动落到新默认；保存的 admin 覆盖值不变。
  3. 备选：也可由 `src/api/admin.py::admin_get_settings` 在无保存值/空值时返回常量，但前端仍需修改 `static/js/admin/main.js`（同样需豁免），且无法消除硬编码旧模板，不如上述方案直接。

- 另一已知事项（非 open question，供 ③ 记录）：`tests/fixtures/llm_messages/prefix_cache_layout.json` 需在 cp3_verify 用 `CAPTURE_LLM_MESSAGES=1` 重生成；除摘要语言语句变化外，标题/翻译/说话人识别与共享前缀应保持字节不变。

## 5. CP3 修复段（cp3_fix 续，仅 F5）

### 5.1 改动摘要与涉及文件

任务正本：`06-review-fixes.md` F5；用户 2026-12-28 05:41「批准」代码约束豁免（记录于 `01-spec.md` 改动方案与 `06-review-fixes.md` F5 行）：允许本轮修改 `static/js/admin/main.js`、`templates/admin.html`，并因后端注入需要同时小改 `src/api/admin.py`，仅限 F5 的最小改动（不改其它逻辑、不新增控制流块）。

| 文件 | 行数变化 | 本轮改动 |
|---|---|---|
| `src/api/admin.py` | 3061 → 3063 行 | `admin()` 内新增 `from src.config.prompts import DEFAULT_SUMMARY_PROMPT`（第 83 行），`render_template('admin.html', ...)` 传入 `admin_default_summary_prompt=DEFAULT_SUMMARY_PROMPT`（第 91 行）。局部导入，便于测试 patch 常量时取当前值。豁免：文件 >500 行，属用户批准的 F5 范围。 |
| `templates/admin.html` | 3305 → 3306 行 | `admin-bootstrap` JSON 增加 `'adminDefaultSummaryPrompt': admin_default_summary_prompt`（第 76 行）。未改 1917–1938 的系统提示词静态预览段落；第 1938 行 `defaultSummaryPrompt || originalDefaultPrompt` 逻辑保持不变（`originalDefaultPrompt` 已为新默认）。豁免：文件 >500 行，属用户批准的 F5 范围。 |
| `static/js/admin/main.js` | 3894 → 3891 行 | ① 删除第 1394–1397 硬编码旧模板（旧 comprehensive 章节字符串），改为 `const originalDefaultPrompt = pageData.adminDefaultSummaryPrompt || '';`（第 1394–1396 行，含 2 行注释）；② `loadDefaultPrompt` 中 `defaultSummaryPrompt.value = (promptSetting && promptSetting.value) || originalDefaultPrompt;`（第 2947 行，去掉原来的 `if (promptSetting)` 块：减少一个控制流块，未新增）。`resetDefaultPrompt`（第 3053 行）与预览回退自动使用新默认；保存的 admin 覆盖值语义不变（有保存值显示保存值；点保存仍 POST 用户输入）。豁免：文件 >500 行，属用户批准的 F5 范围。 |

说明：
- 未改任何测试文件与 fixture。
- 未改 `templates/admin.html` 系统提示词静态说明段落、`static/js/account/main.js`（已知残留，按 `06-review-fixes.md` 本轮不改）。
- 未改 `src/api/admin.py` 其它逻辑；三文件合计 7 insertions / 7 deletions，无新增控制流嵌套。
- 未动 STATE/QUEUE、`docs/devflow/delivery-platform-sync/*`、`.venv/`；未 commit/push/部署/改生产。

### 5.2 验证证据（实际执行命令与输出原文）

环境：Windows 11 + Git Bash；`<venv-python>` = 工作区 `.venv` Python 3.12；pytest 经仓库外内存 POSIX shim（只注入 `fcntl.flock` / `os.geteuid` / `os.O_NOFOLLOW`，不落盘、不改 conftest/pytest.ini），`PYTHONUTF8=1`；日志中的本机临时路径未抄录。

```
$ node --check static/js/admin/main.js
NODE_CHECK_OK

$ <venv-python> -m py_compile src/api/admin.py
PY_COMPILE_OK

$ grep -c -E "Key Issues Discussed|Generate a comprehensive summary" static/js/admin/main.js
0

$ grep -n "adminDefaultSummaryPrompt" templates/admin.html static/js/admin/main.js src/api/admin.py
templates/admin.html:76:        'adminDefaultSummaryPrompt': admin_default_summary_prompt,
static/js/admin/main.js:1396:                const originalDefaultPrompt = pageData.adminDefaultSummaryPrompt || '';

$ wc -l src/api/admin.py templates/admin.html static/js/admin/main.js
  3063 src/api/admin.py
  3306 templates/admin.html
  3891 static/js/admin/main.js
```

相关既有测试（4 文件，16 passed）：

```
$ PYTHONUTF8=1 PYTHONIOENCODING=utf-8 <venv-python> -c "<内存 POSIX shim; pytest.main([
    'tests/test_admin_hotwords_and_bugfixes.py',
    'tests/test_config_authz.py',
    'tests/test_system_settings_owner.py',
    'tests/test_admin_template_nesting.py',
    '-q', '--tb=short', '-p', 'no:warnings'])>"
................                                                         [100%]
16 passed in 16.96s
PYTEST_RC= 0
```

页面资产/bootstrap 与 /admin 相关测试：

```
$ PYTHONUTF8=1 PYTHONIOENCODING=utf-8 <venv-python> -c "<内存 POSIX shim; pytest.main(['tests/test_page_assets.py', '-k', 'admin or bootstrap', '-q', '--tb=short', '-p', 'no:warnings'])>"
..................................                                       [100%]
34 passed, 80 deselected in 8.64s
PYTEST_RC= 0

$ PYTHONUTF8=1 PYTHONIOENCODING=utf-8 <venv-python> -c "<内存 POSIX shim; pytest.main([
    'tests/test_cov_admin.py',
    'tests/test_default_summary_prompt.py',
    '-q', '--tb=short', '-p', 'no:warnings'])>"
........................................................................ [ 66%]
....................................                                     [100%]
108 passed in 11.22s
PYTEST_RC= 0
```

端到端渲染校验（隔离临时 SQLite，不碰工作区数据；脚本跑完已清理临时目录）：

```
$ <venv-python> - <<'PY'  # 系统临时目录建库、initialize_database(app)、make_user(is_admin=True)、login_client(...).get('/admin')
STATUS= 200
HAS_KEY= True
MATCHES_CONSTANT= True
HAS_OLD_IN_BOOTSTRAP= False
HAS_OLD_ANYWHERE= False
```

结论：
- `/admin` 渲染的 `admin-bootstrap` JSON 含 `adminDefaultSummaryPrompt`，值与 `src.config.prompts.DEFAULT_SUMMARY_PROMPT` 完全一致；
- `static/js/admin/main.js` 已无旧 comprehensive 模板字符串（0 命中）；
- `test_page_assets.py` 的 `/admin` bootstrap JSON 解析与字段校验（无未渲染 Jinja 标记）通过；
- 无测试失败，未改任何测试/fixture。

### 5.3 open questions

无。

## 6. CP3 R1 修复段（cp3_fix，fix_round=2）

### 6.1 改动摘要与涉及文件

任务正本：`06-review-fixes.md`「fix_round=2（R1 复审后）」节（R1-F1 high、R1-F2 medium、R1-F4 low；另按队长同轮追加指令并入用户新要求 R1-F6 Speakers 段、R1-F8 Key Points 段）。只做 `fix_owner=implementer` 项；R1-F5 keep 不动。**未改任何测试文件与 fixture**（③ 待同步/重生成）。

| 文件 | 行数 | 本轮改动 | 对应 |
|---|---|---|---|
| `src/transcription_prompts.py` | 295 → 302 行 | ① `_HEADING_RULE_NOTE` 改为**条件式**（钉死的选项 A）措辞：`If the summarization instructions define fixed section headings, keep them exactly as specified and do not translate them; otherwise translate headings with the summary.`；不再无条件强加默认七节/中英标题规则给自定义提示词；同步更新其上方注释。② 非前缀缓存分支 `build_summary_prompt` 的 user `language_directive` 去掉 `The entire response must be in {lang}.`，改为 `IMPORTANT: You MUST provide the summary in {lang}.` + `_HEADING_RULE_NOTE`（复用同一条件说明）。③ `build_incognito_summary_prompt` system 的 `You MUST generate the entire summary in {lang}.` 改为 `You MUST write the summary body in {lang}.` + `_HEADING_RULE_NOTE`（不再有无豁免 entire 措辞，与 user 语言指令一致）。④ 前缀缓存开分支的 `Language Requirement` 与 system 的 `Language Requirement` 同步去掉 `entire summary` 改 `summary body`，仍带 `_HEADING_RULE_NOTE`。**`SHARED_LLM_SYSTEM_MSG`、`shared_user_prefix`、`build_title_prompt` 未改，字节未变**（仅文件内新增注释/字符串，无新增控制流/嵌套，无新配置项/env）。 | R1-F1 / R1-F2 |
| `src/config/prompts.py` | 79 → 84 行 | `DEFAULT_SUMMARY_PROMPT` 两段按用户新要求更新并与 01-spec「新提示词草案」逐字一致：① `## Key Points` 改为短段落写法（每条先用一句点题，再用两三句展开背景/关键事实/数据/分歧，条数按内容自然伸缩，不压成短 bullet 短语）；② `## Speakers` 改为先列每个发言人（有名字用名字，否则说话人标签），再在每人下用一两句简单总结其主要所说/主张，保持简短不展开。同步更新顶部注释（Key Points 口径 + Speakers 说明）。未新增字数下限；Topic/Speakers 的「一两句」保留；Rules 内既有「内容够多不得太短、各节覆盖细节」与新 Key Points 口径一致，无 short bullets 残留。未改常量外其它符号。 | R1-F6 / R1-F8 |
| `static/js/admin/main.js` | 3891 行（-1 处） | 第 1396 行 `const originalDefaultPrompt = pageData.adminDefaultSummaryPrompt || '';` 删去不可达回落 `|| ''`，改为 `const originalDefaultPrompt = pageData.adminDefaultSummaryPrompt;`（用户 2026-12-28 09:00 批准扩充 F5 豁免的范围）。R1-F5 的 `:2947` 合法边界回落 keep 不变；未改其它逻辑、未新增控制流。豁免：文件 >500 行属 F5 + R1-F4 用户批准豁免。 | R1-F4 |
| `docs/devflow/summary-prompt-redesign/01-spec.md` | 同步 | AC-1 标注 R1-F1/R1-F2/R1-F6/R1-F8 修订；草案尾注补 R1-F8；1-spec 起草时的 AC-4 已是 R1 修订版，无需再改。 | 文档同步 |

未改动：除上述 3 个代码/前端文件与 01-spec、本 notes 外未碰任何文件；**未改测试/fixture**（`tests/test_transcription_prompts.py`、`tests/test_incognito_text_paths.py`、`tests/test_default_summary_prompt.py` 等及 `tests/fixtures/llm_messages/prefix_cache_layout.json` 均保持 ③ 当前状态，待 ③ `cp3_verify` 同步与重生成）；未改 STATE/QUEUE、`docs/devflow/delivery-platform-sync/*`、`.venv/`；未 commit/push/部署/改生产。

### 6.2 验证证据（实际执行命令与输出原文）

环境：Windows 11 + Git Bash；`<venv-python>` = 工作区 `.venv` Python 3.12；pytest 经仓库外内存 POSIX shim（只注入 `fcntl.flock`/`LOCK_EX`/`LOCK_SH`/`LOCK_UN`/`LOCK_NB`、`os.geteuid`、`os.O_NOFOLLOW`，不落盘、不改 conftest/pytest.ini），`PYTHONUTF8=1 PYTHONIOENCODING=utf-8`；临时 shim 已删。

```
$ <venv-python> -m py_compile src/transcription_prompts.py src/config/prompts.py
PY_COMPILE_OK
$ node --check static/js/admin/main.js
NODE_CHECK_OK
$ wc -l src/transcription_prompts.py src/config/prompts.py static/js/admin/main.js
   302 src/transcription_prompts.py
    84 src/config/prompts.py
  3891 static/js/admin/main.js
```

目标 5 文件（③ R1 修前红 7 条 + 全量目标集）：

```
$ PYTHONUTF8=1 PYTHONIOENCODING=utf-8 <venv-python> -c "<内存 shim; pytest.main([
    'tests/test_transcription_prompts.py',
    'tests/test_prefix_cache_prompts.py',
    'tests/test_incognito_text_paths.py',
    'tests/test_default_summary_prompt.py',
    'tests/test_llm_messages_unchanged.py',
    '-q', '--tb=line', '-p', 'no:warnings'])>"
...........................F...........................F.                [100%]
FAILED tests/test_incognito_text_paths.py::test_the_summary_is_asked_in_the_users_output_language_when_one_is_set[German-True]
  E   AssertionError: assert ('You MUST generate the entire summary in German.' in 'You are an AI assistant that summarizes meeting transcripts. ... You MUST write the summary body in German. If the summarization instructions define fixed section headings, ...') == True
FAILED tests/test_llm_messages_unchanged.py::test_llm_messages_are_identical_to_the_capture_from_master
  E   AssertionError: summary messages changed with off
2 failed, 55 passed in 10.54s
PYTEST_RC=1
```

分文件结果：

```
tests/test_transcription_prompts.py     18 passed
tests/test_prefix_cache_prompts.py       6 passed
tests/test_default_summary_prompt.py    10 passed
tests/test_incognito_text_paths.py       1 failed, 20 passed（仅 German-True 的旧正断言，见下）
tests/test_llm_messages_unchanged.py     1 failed, 1 passed（夹具未重生成，计划内）
```

结论与解释：
- **③ 的 R1 修前红 7 条中，6 条已转绿**：`test_transcription_prompts.py` 全 18 passed（含 `test_upstream_language_requirement_keeps_headings_fixed`、`test_incognito_language_directive_keeps_headings_fixed`、3 条 `*_custom_prompt_does_not_get_default_heading_rule`、`test_default_prompt_keeps_heading_rule_concrete_or_conditional`、`test_incognito_summary_keeps_the_upstream_layout`）；`test_prefix_cache_prompts.py`、`test_default_summary_prompt.py` 全绿。
- **1 条计划内待 ③ 处理**：`tests/test_incognito_text_paths.py::test_the_summary_is_asked_in_the_users_output_language_when_one_is_set[German-True]` 失败于既有正断言 `assert ("You MUST generate the entire summary in German." in call["system"]) == told`（该行不在 ③ 本轮修改范围内，05-tests 文末「兼容性提示」已记：② 删/改 incognito system 的 entire 句后，该既有正断言需 ③ 在 cp3_verify 按新文本同步）。实际 system 已为 `... You MUST write the summary body in German. If the summarization instructions define fixed section headings, ...`，符合 R1-F1 与新增的「不得无豁免 entire summary」断言（同一用例的 R1-F1 断言未触发失败）。
- `tests/test_llm_messages_unchanged.py::test_llm_messages_are_identical_to_the_capture_from_master` 失败属计划内：`tests/fixtures/llm_messages/prefix_cache_layout.json` 仍为旧文案（fixture 由 ③ 在 `cp3_verify` 用 `CAPTURE_LLM_MESSAGES=1` 重生成）；off 模式 summary system 已见新 `Language Requirement: You MUST generate the summary body in French. If the summarization instructions define fixed section headings, ...`。
- 共享前缀相关用例（`test_title_and_summary_share_system_message_and_prefix`、`test_flag_on_shares_system_and_transcript_prefix`、`test_flag_on_with_summary_timestamps_keeps_shared_prefix`、breakpoints 两例）全绿；`SHARED_LLM_SYSTEM_MSG` 与 `shared_user_prefix` 字节未改（`build_title_prompt` 未改）。

辅助核对（临时脚本输出，脚本已删）：

```
DRAFT_MATCH= True LEN= 2712
SHARED_SYS_SHA= 598c9fc97c8b5b65
PREFIX_SHA= 828882e7f7002418
CUSTOM_OK          # 自定义提示词 'List the decisions only.' 三条路径均通过 _assert_custom_prompt_not_given_default_headings 与 _assert_heading_rule_note
NO_ENTIRE_OK       # off/on/incognito 三路径均无 entire response/entire summary
```

`DEFAULT_SUMMARY_PROMPT` 与 `01-spec.md`「新提示词草案」代码块逐字一致（2712 字符）；Key Points 与 Speakers 段文本按 06-review-fixes R1-F6/R1-F8 与 01-spec 草案逐字落盘；常量内无 `short bullets`/`bullets` 旧口号残留。

### 6.3 open questions

无。

（说明：R1-F1 追加的 R1-F6/R1-F8 为用户新要求，已按 06-review-fixes.md 与 01-spec 草案逐字施工；③ 需在 cp3_verify 同步 `tests/test_default_summary_prompt.py` 的 Speakers/Key Points 断言、修正 `tests/test_incognito_text_paths.py:131` 与 `test_transcription_prompts.py` 中旧 `entire summary` 正断言（如有），并重生成 `tests/fixtures/llm_messages/prefix_cache_layout.json`。）
