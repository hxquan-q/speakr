# T04 notes（light：Speakr 下载文件名与交付平台命名统一）

本轮范围：原文下载（txt/md，含模板导出）与摘要下载（md/docx）文件名统一为交付平台命名规则。未改测试文件、`conftest.py`、前端测试；未 commit/push/部署；未写入真实存储。

## 改动文件

- `src/services/delivery_sync_documents.py`（226 行，+20/-8）：
  - 将原 `_document_filename` 的取名逻辑抽为 `_document_stem(title, date_str, names, label, recording_id)`（返回不含扩展名的 `<标题>_<日期>_<人物>_<标签>`），`_document_filename` 改为 `_document_stem(...) + '.md'`；平台 `.md` 文件名输出与既有行为逐字符不变（`test_delivery_sync_documents.py` 69 例等全过）。
  - 新增公开 helper `download_filename(recording, kind, ext='md')`：调用 `_document_stem(recording.title, _owner_local_date(recording), _people_names(_participants(recording)), _LABELS[kind], recording.id)` + `f'.{ext}'`。与平台命名同一套字段与规则：标题取 `recording.title`（空/清洗后空兜底 `Recording <id>`）、日期取所有者本地日期、参会人拆分/清洗/省略、超长先压人物加「等」再压标题、`.md` 基准 ≤180 字符；仅扩展名不同（`txt`/`md`/`docx`，docx 最长 182 ≤255）。basename 与平台 `.md` 完全一致。
- `src/api/recordings.py`（既有大文件，依据 02-plan 第 6 节已批准的 `recordings.py` 豁免做极小改动）：
  - 顶部新增 `from src.services.delivery_sync_documents import download_filename`（已验证无循环导入：`src.app`/路由测试正常导入）。
  - `download_transcript_with_template`：删除按模板/`_formatted`/纯文本三套旧取名，统一 `filename = download_filename(recording, 'transcript', ext)`；响应正文、Content-Type、`content_disposition(filename, f'transcript-{recording_id}.{ext}')` 与 fallback 不变。
  - `download_summary_word`：`format=md` 用 `download_filename(recording, 'summary', 'md')`（fallback 仍 `summary-<id>.md`）；docx 用 `download_filename(recording, 'summary', 'docx')`（fallback 仍 `download-<id>.docx`）；正文/响应不变。
  - 未改：`_recording_docx_filename` 及 notes/chat 下载、音频下载、OSS 交付平台 key 命名、模板渲染与链接绝对化逻辑。

## 未改范围确认

- `_recording_docx_filename` 仍供 notes/chat 使用；未改 notes/chat/audio 的下载路由与文件名。
- `delivery_docs_storage`/`delivery_sync_documents.build_payload` 的交付平台 OSS key 与文件名未改。
- `src/api/shares.py` 仅复用 `src/utils/filenames` 与媒体/附件下载辅助，不调用被改的原文/摘要文件名分支，无需修改。
- 未新增依赖、表、列、迁移或配置。

## 验证证据（实际执行）

环境：Windows 下用 stdin 注入 `fcntl`/`os.geteuid`/`os.O_NOFOLLOW` shim 后调用 `pytest.main`（不落盘、不改仓库文件）；`<venv-python>` 为主工作区 venv，cwd 为当前 worktree。

1. `py_compile`：
   - 命令：`"<venv-python>" -m py_compile src/services/delivery_docs_storage.py src/services/delivery_sync_documents.py src/api/recordings.py`
   - 输出：`PY_COMPILE_OK`（退出码 0）。
2. helper 行为自检（stdin 脚本，直接调用 `download_filename`）：
   - 输出示例：
     - `transcript txt 26 会议_2026-12-26_张三、李四_原文.txt`
     - `transcript md 25 会议_2026-12-26_张三、李四_原文.md`
     - `transcript docx 27 会议_2026-12-26_张三、李四_原文.docx`
     - `summary md 25 会议_2026-12-26_张三、李四_摘要.md`
   - 断言通过（`HELPER_CHECKS_OK`）：`md` 与平台 `_document_filename` 结果相等；空标题/全非法字符标题兜底 `Recording 12_...`；无参会人省略人物段；超长标题+40 人 / 超长标题无人物时 txt/md/docx 均 ≤255；同一 base 仅扩展名不同（`.txt`/`.md`/`.docx`）。
3. 交付平台命名不回归与存储/文档测试：
   - `pytest -q tests/test_delivery_sync_documents.py tests/test_delivery_docs_storage.py tests/test_delivery_sync_title_fallback.py tests/test_delivery_sync_summary_errors.py`
   - 输出：`182 passed, 794 warnings in 8.01s`。
4. 下载相关回归：
   - `pytest -q tests/test_cov_recordings_read.py tests/test_merge_export_features.py tests/test_audit_log_recordings.py tests/test_download_extension.py tests/test_api_v1_download_name.py tests/test_export_filename_template.py`
   - 输出：`11 failed, 234 passed, 3158 warnings in 20.79s`。
   - 其中 2 个为 Windows 环境既有失败（音频 `send_file` 文件占用 `PermissionError`：`test_audio_local_send_file`、`test_audio_download_secure_filename`，未改音频下载）；其余 9 个为旧文件名断言，按 T04 规格预期变红，待 ③ 更新（清单见下）。
   - `pytest -q tests/test_word_downloads_unchanged.py tests/test_word_download_helpers.py tests/test_access_paths.py`
   - 输出：`3 failed, 500 passed`；3 个失败均为 summary docx 旧文件名断言（`test_word_downloads_unchanged.py` 中 `ascii-summary`、`japanese-summary`、`test_non_ascii_filename_logs_rfc2231_header_at_debug_only[summary]`），符合 T04 变更，待 ③ 更新。notes/chat 的相同测试仍通过。

## 待 ③ 更新的测试点（本轮未改测试）

`tests/test_cov_recordings_read.py`：
- `test_download_transcript_diarized_no_template_basic_format`（旧断言 `_formatted`）
- `test_download_transcript_diarized_uses_default_template`（旧断言模板名 `DefaultTmpl`）
- `test_download_transcript_ascii_title_plain_filename`（旧断言 `filename="Weekly sync.txt"`；现含 `_日期_原文.txt` 非 ASCII → `filename*=`）
- `test_download_transcript_unicode_title_uses_rfc5987`（旧期望解码后 `"<title>.txt"`；现为 `<title>_<日期>_原文.txt`）
- `test_download_transcript_strips_path_illegal_characters`（旧断言 `filename="abcdefg.txt"`；现为 `<清洗后>_<日期>_原文.txt` 非 ASCII）
- `test_download_summary_markdown`（旧断言 `filename="summary-Weekly sync.md"`；现 `filename*=` 与 `<_title>_<日期>_摘要.md`）
- `test_download_summary_markdown_non_ascii_title`（fallback `summary-<id>.md` 仍通过；旧 `filename*=UTF-8''summary-...` 前缀断言需改）

`tests/test_merge_export_features.py`：
- `test_transcript_download_markdown_format`（旧 `endswith('.md"')`；现含中文标签走 `filename*=` 无结尾引号）
- `test_transcript_download_txt_default_unchanged`（旧 `endswith('.txt"')`；同上）

`tests/test_word_downloads_unchanged.py`：
- `test_word_download_unchanged[ascii-summary]`、`[japanese-summary]`（旧 `summary-...docx` 期望）
- `test_non_ascii_filename_logs_rfc2231_header_at_debug_only[summary]`（旧日志原名 `summary-週次会議.docx`）

另有既有基线失败（与本轮无关）：`tests/test_localization.py::test_no_local_file_size_formatter`（`src/api/api_v1.py:100`）。

## open questions

无。
