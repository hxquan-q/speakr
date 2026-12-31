# T01 实现 notes（定时调度基础 + 配置 + 基准时间 + 迁移列）

工作区：主工作区分支 `feat/scheduled-oss-autosummary`（基线 `c89d7fc`）。未改任何测试文件 / `conftest.py`，未 commit / push / 部署；未动 `docs/devflow/delivery-platform-sync/` 脏文件与 `.venv/`。

## 改动摘要

新增：
- `src/services/scheduled_oss_autosummary.py`（206 行，控制流嵌套最大 2）：
  - `Config` dataclass；`load_config()` 每次现读 env（int 解析失败回落默认；`enabled` 宽松布尔 1/true/yes/on，默认 false）：`OSS_AUTO_IMPORT_SCHEDULED`(false)、`..._INTERVAL_SECONDS`(600)、`..._MAX_AGE_HOURS`(24)、`..._MAX_PER_RUN`(5)、`..._MAX_IMPORT_ATTEMPTS`(3)、`..._MAX_SUMMARIES_PER_RUN`(5)、`..._MAX_SUMMARY_ATTEMPTS`(3)。
  - 基准时间：`SINCE_KEY = 'scheduled_oss_autosummary_since'`；`ensure_since(app=None)`——已存在直接返回（只写一次），缺失时写 `iso_z(datetime.utcnow())`（`%Y-%m-%dT%H:%M:%S.%fZ`）并记日志；`get_since()`/`_parse_since()` 把存储值解析回 naive UTC `datetime`（兼容 `Z` 后缀与带时区偏移），与 `Recording.created_at`（naive UTC）可直接比较；不可解析返回 None。
  - `run_cycle(app=None)`：开关关闭直接返回 `skipped='disabled'`（不写基准）；开启时先 `ensure_since`（测试直接调 `run_cycle` 也会补写），再检查 `oss_import.load_config()` enabled / `config_error` / `_s3_backend()` / `_admin_user()`，任一不满足返回 `skipped=<原因码>`（`oss_import_disabled` / `oss_import_prefix_invalid` / `oss_import_not_configured` / `no_admin`），同一原因只记一次日志（`_last_skip_reason` 状态变化才记；恢复时记一次 resumed；关闭时清标记）；通过后调用占位钩子 `_run_oss_import_cycle(cfg, since)` / `_run_catch_up_summary_cycle(cfg, since)`（本轮返回 0，T02 填）；整轮 `try/except` 只记 `type(exc).__name__` 并 rollback；返回摘要 dict `{enabled, skipped, error, since, imported, summaries}`。不实现自动导入/补摘要/自动人名（T02/T03）。

修改：
- `src/config/startup.py`（567→610 行，+43）：新增 `SCHEDULED_OSS_AUTOSUMMARY_OWNER_LOCK = 'speakr.scheduled_oss_autosummary_owner'` 并入 `SINGLE_INSTANCE_LOCKS`；新增 `initialize_scheduled_oss_autosummary(app)`（开关关或 `interval_seconds <= 0` 记一条日志直接返回；否则**先** `with app.app_context(): ensure_since(app)` 再启动 daemon 线程 `ScheduledOssAutosummary`，先 sleep 后 `run_cycle(app)`，异常只记类名后继续下一轮）；`run_startup_tasks` 在 `start_single_instance` 段注册 `SCHEDULED_OSS_AUTOSUMMARY_OWNER_LOCK`（调用该函数时无论开关都先走选举，函数内部判开关）。
- `src/models/recording.py`（831→836 行，+5）：`auto_summary_attempts = db.Column(db.Integer, default=0)`、`auto_speaker_named_at = db.Column(db.DateTime, nullable=True)`（含注释）。
- `src/init_db.py`（1816→1822 行，+6）：在 `recording, tag, speaker and processing columns` 迁移段 `add_column('recording', 'auto_summary_attempts', 'INTEGER DEFAULT 0')`、`add_column('recording', 'auto_speaker_named_at', 'DATETIME')`（沿用同段 `add_column = partial(add_column_if_not_exists, engine, logger=app.logger)`）。
- `config/env.example`（+28）：`OSS_AUTO_IMPORT_MAX_IMPORT_PER_REQUEST` 后新增 7 个 env 注释块，各带 `# Default: ...` 行；env 名与 `load_config()` 逐字一致。
- `docs/admin-guide/system-settings.md`（+22）：`### Scheduled OSS import and catch-up summaries` 小节，说明定时导入/补摘要/自动人名、开关、基准（只处理启用后新录音）、7 个 env 表格；脱敏（无地址/桶名/密钥/本机路径）。

未改：`src/services/oss_import.py`（T02 再暴露 helper）、`src/tasks/processing.py`、`src/services/job_queue.py`、测试文件、STATE.md、QUEUE.md。

## 基准时间时机（队长补充，已照做）

`initialize_scheduled_oss_autosummary` 在启动线程、`time.sleep` 之前先 `ensure_since(app)`，不依赖 S3/管理员/前缀检查，因此开关开启时线程一启动基准即已存在；`ensure_since` 只写一次不覆盖。`run_cycle` 内仍保留 `ensure_since` 供测试直接调用时补写。

## 验收条件对应

- 开关默认 false 时：不启动线程、不写基准、`run_cycle` 返回 `disabled` 且无日志。
- 前缀无效 / 无 S3 / 无管理员：`run_cycle` 跳过并返回原因码，同一原因只记一次日志（状态改变才再记）。
- 开关开 + 基准不存在：线程启动处即写入 `scheduled_oss_autosummary_since`（首轮前已存在），之后不覆盖；`run_cycle` 直接调用亦补写。
- 新锁名在 `SINGLE_INSTANCE_LOCKS` 且在 `run_startup_tasks` 被注册（`test_startup_single_instance.py` 结构用例通过）。
- 旧库升级：两列经 `add_column`（`add_column_if_not_exists`）自动加列（`test_upgrade_path.py::test_recording_schema_reaches_current_model` 等通过；缺少这两列的旧库由迁移段补齐）。
- `run_cycle` / 线程循环异常不杀线程（外层 try 记 `type(exc).__name__` 后继续）。

## 验证证据（实际执行）

环境：Windows，`.venv/Scripts/python.exe`（Python 3.12.8），`PYTHONUTF8=1 PYTHONIOENCODING=utf-8`；pytest 经仓库外 stdin 注入 `fcntl.flock`/`os.geteuid`/`os.O_NOFOLLOW` shim（不落盘、不改仓库文件）。

1. 编译与行数：
```
$ .venv/Scripts/python.exe -m py_compile src/services/scheduled_oss_autosummary.py src/config/startup.py src/models/recording.py src/init_db.py && echo COMPILE_OK
COMPILE_OK
$ wc -l src/services/scheduled_oss_autosummary.py src/config/startup.py src/models/recording.py src/init_db.py
   206 src/services/scheduled_oss_autosummary.py
   610 src/config/startup.py
   836 src/models/recording.py
  1822 src/init_db.py
```
新模块 AST 统计最大控制流嵌套 2 层（`_env_int`/`_parse_since`/`run_cycle`），其余 ≤1。

2. `tests/test_env_config_contract.py`：
```
10 passed in 7.30s
PYTEST_RC= 0
```

3. `tests/test_startup_single_instance.py`（单进程子集，排除 3 个多进程用例）：
```
6 passed, 3 deselected in 5.79s
PYTEST_RC= 0
```
全量 9 个用例：`3 failed, 6 passed`；3 个失败为多进程子进程在 Windows 下 `ModuleNotFoundError: No module named 'fcntl'`（既有环境限制，非本票改动；上一票 `oss-auto-import` 同样记录）。

4. `tests/test_system_settings_owner.py tests/test_meeting_date_owner.py tests/test_reprocess_owner.py tests/test_recording_changes.py tests/test_audit_log_coverage.py`：
```
50 passed in 23.63s
PYTEST_RC= 0
```

5. `tests/test_migration_compatibility.py tests/test_startup_upload_ceiling.py tests/test_generic_speaker_labels.py tests/test_app_single_load.py tests/test_system_settings_owner.py tests/test_recording_changes.py tests/test_env_config_contract.py` + `tests/test_upgrade_path.py::test_recording_schema_reaches_current_model` + `::test_no_column_is_lost` + `::test_existing_accounts_start_without_transcript_corrections`：
```
247 passed in 25.06s
PYTEST_RC= 0
```

6. `tests/test_upgrade_path.py` 全量：`67 passed, 5 failed`（5 个 `test_second_startup_is_a_no_op` 失败）；已用 `git stash` 在基线 `c89d7fc` 复测同一用例 → 同样 `5 failed, 1 passed`，为既有基线问题（差异在表集合 `sqlite_sequence`/`schema_migrations` 等，与本票无关），非本票引入。

7. `tests/test_oss_import_service.py tests/test_oss_import_routes.py tests/test_oss_import_date_dir.py tests/test_oss_import_ledger.py`：
```
124 passed in 48.72s
PYTEST_RC= 0
```

8. `tests/test_log_content.py tests/test_localization.py`：
```
1 failed, 110 passed
```
唯一失败 `test_localization.py::test_no_local_file_size_formatter` 指向 `src/api/api_v1.py:100`，既有基线问题（HEAD 已存在，本票未触碰）。

9. 仓库外一次性 Python 冒烟（stdin heredoc；独立临时 SQLite + `SPEAKR_SKIP_BACKGROUND_TASKS=true`；不落盘）：
```
CONFIG_DEFAULTS_OK Config(enabled=False, interval_seconds=600, max_age_hours=24, max_per_run=5, max_import_attempts=3, max_summaries_per_run=5, max_summary_attempts=3)
CONFIG_PARSE_OK
SINCE_OK 2026-12-29T10:33:35.689552Z
DISABLED_OK {'enabled': False, 'skipped': 'disabled', 'error': None, 'since': None, 'imported': 0, 'summaries': 0}
HOOKS_OK {'enabled': True, 'skipped': None, 'error': None, 'since': '2026-12-29T10:33:55.293166Z', 'imported': 0, 'summaries': 0}
EXC_ISOLATION_OK {'enabled': True, 'skipped': None, 'error': 'RuntimeError', ...}
LOG_ONCE_OK [('Scheduled OSS auto summary skipped: %s', 'oss_import_disabled')]
DISABLED_SILENT_OK {'enabled': False, 'skipped': 'disabled', ...}
ALL_SMOKE_OK
```
覆盖：默认配置；enabled 解析（`YES`→True、`0`→False）；垃圾 int 回落默认、负数保留；`ensure_since` 只写一次 `...Z` 格式且与 naive UTC 可比较；关闭时不写基准无日志；开启+缺基准→写入；`oss_import_disabled`/`oss_import_prefix_invalid`/`oss_import_not_configured`/`no_admin` 跳过原因与同因日志只记一次；有 S3 后端+管理员时两钩子被调；钩子抛异常→`error='RuntimeError'` 不抛、再跑仍隔离。

10. 启动线程冒烟（同 stdin 方式；替换 `threading.Thread`/`time.sleep` 记录调用）：
```
DISABLED_NO_THREAD_OK
INTERVAL_ZERO_NO_THREAD_OK
BASELINE_BEFORE_THREAD_OK 2026-12-29T10:34:17.308168Z
LOOP_SLEEP_FIRST_AND_CONTINUES_OK 3 [1, 1, 1, 1] [('Scheduled OSS auto summary cycle failed: RuntimeError',)]
```
覆盖：默认关→不启动线程不写基准；`INTERVAL=0`→不启动线程不写基准；开→在 `Thread.start()` 之前基准已写入（自定义 Thread 子类在 start 内查库验证）；线程循环先 sleep 后 `run_cycle`（sleep 秒数=间隔），`run_cycle` 抛异常记日志（含类名）后继续第 2、3 轮。

## Open questions

无（多进程 `test_startup_single_instance` 与 `test_upgrade_path::test_second_startup_is_a_no_op`、`test_no_local_file_size_formatter` 均为 Windows/既有基线问题，非本票引入；T02/T03 待后续票补测试与实现）。
