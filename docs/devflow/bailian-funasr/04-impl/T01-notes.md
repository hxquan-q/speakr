# T01 实现者交付 notes（bailian-funasr）

## 改动摘要

按 `01-spec.md`「改动方案」完成 T01 生产代码改动，共 2 个生产文件、6 增 1 删：

1. `src/services/transcription/connectors/alibaba_funasr.py`
   - `AlibabaFunASRConnector.transcribe()`（L341-L344 附近）：为轮询单独构造
     `poll_headers = {'Authorization': f'Bearer {self.api_key}'}`，传给
     `self._poll_task_result(task_id, poll_headers)`；提交 POST 的 `headers`
     （含 `X-DashScope-Async: enable`、`Content-Type`）保持不变。
   - `_poll_task_result(task_id, headers)` 内部仅 L141 一处轮询 GET
     （`client.get(task_url, headers=headers, timeout=30.0)`），不再收到异步头；
     函数体未改动。
   - `prepare_funasr_file_url` / `cleanup_funasr_staging` 等保持不动。

2. `src/services/storage/s3.py`
   - `S3StorageBackend.presign_get_url()`（L219-L221）：新增
     `target_endpoint = endpoint_url or self.endpoint_url`，条件改为
     `if response_content_type and not _is_aliyun_oss_endpoint(target_endpoint)`，
     即目标 endpoint 为阿里云 OSS（含 `endpoint_url` 覆盖 `self.endpoint_url`
     的场景）时不写 `ResponseContentType`。
   - `ResponseContentDisposition` 逻辑不变；非阿里云端点行为不变。

## 涉及文件与行号

| 文件 | 改动行 | 说明 |
|---|---|---|
| `src/services/transcription/connectors/alibaba_funasr.py` | L341-L345（新增 3 行注释+2 行代码，替换原 1 行） | 轮询独立 headers |
| `src/services/storage/s3.py` | L219-L221（新增 1 行，改 1 行） | OSS 跳过 ResponseContentType |

`git diff --stat` 原文：

```
 src/services/storage/s3.py                              | 3 ++-
 src/services/transcription/connectors/alibaba_funasr.py | 5 ++++-
 2 files changed, 6 insertions(+), 2 deletions(-)
```

## 逐条对应 AC

- **AC-1 轮询不带异步头**：`transcribe()` 提交仍用原 `headers`（含
  `X-DashScope-Async: enable`），轮询改用仅含 `Authorization` 的
  `poll_headers`；`_poll_task_result` 内唯一 GET 使用该 `poll_headers`。已满足。
- **AC-2 阿里云 OSS 预签名不带 `response-content-type`**：`presign_get_url()`
  对 `target_endpoint = endpoint_url or self.endpoint_url` 调
  `_is_aliyun_oss_endpoint()`，为真时跳过 `ResponseContentType`；
  `ResponseContentDisposition` 保持；非阿里云端点原行为不变。已满足。
- **AC-3 既有行为不回归**：`git diff` 仅上述两处；现有相关测试全部通过（见下）。
  `prepare_funasr_file_url` 未改动。已确认。
- **AC-4 测试覆盖**：属 ③测试者职责，本轮未改/未加任何测试文件。现有
  `tests/test_funasr_connector_http.py`、`tests/test_cov_storage_s3.py`、
  `tests/test_funasr.py` 在本地为 96 passed（现有断言与改动兼容，但新增行为
  的断言仍需 ③ 按 01-spec 补齐）。

全局约束自查：
- 不过度防御：无新增判空/兜底/可选断言；仅新增 `endpoint_url or self.endpoint_url`
  的 endpoint 选择（与 `_create_client` L66 同一口径）。
- 控制流嵌套：未新增控制流块，嵌套不增（≤3）。
- 文件物理行数：`s3.py` 228 行；`alibaba_funasr.py` 705 行（改动前即 702 行，
  本轮仅加 3 行，见 open questions）。
- 未新增环境变量，未改前端/数据库/测试文件。

## 验证证据（实际执行）

1. 语法编译：

```
$ .venv/Scripts/python.exe -m py_compile src/services/storage/s3.py src/services/transcription/connectors/alibaba_funasr.py && echo COMPILE_OK
COMPILE_OK
```

2. 现有目标测试（本机为 Windows，直接 `pytest` 在 conftest 导入阶段因 POSIX-only
   `fcntl` / `os.geteuid` / `os.O_NOFOLLOW` 报 `ModuleNotFoundError: No module named 'fcntl'`、
   `AttributeError: module 'os' has no attribute 'geteuid'`；未改任何测试/项目文件，
   仅在命令行用内存 shim 注入后再跑同一组测试）：

```
$ .venv/Scripts/python.exe -c "
import sys, types, os
m = types.ModuleType('fcntl'); m.flock = lambda *a, **k: None; m.LOCK_EX=2; m.LOCK_NB=4; m.LOCK_UN=8
sys.modules['fcntl']=m; os.geteuid=lambda:0; os.O_NOFOLLOW=0
import pytest
rc = pytest.main(['tests/test_funasr_connector_http.py', 'tests/test_cov_storage_s3.py', 'tests/test_funasr.py', '-q', '--tb=line', '-p', 'no:warnings'])
print('PYTEST_RC=', rc)
"
........................................................................ [ 75%]
........................                                                 [100%]
96 passed in 12.20s
PYTEST_RC= 0
```

3. 改动内容核对：

```
$ git diff --stat
 src/services/storage/s3.py                              | 3 ++-
 src/services/transcription/connectors/alibaba_funasr.py | 5 ++++-
 2 files changed, 6 insertions(+), 2 deletions(-)

$ git status --short
 M src/services/storage/s3.py
 M src/services/transcription/connectors/alibaba_funasr.py
?? .venv/
?? docs/devflow/
```

## open questions

1. `src/services/transcription/connectors/alibaba_funasr.py` 改动前已有 702 行，
   超过全局约束「≤500 行」（本轮只加 3 行到 705 行）。是否需要在后续票/重构中
   拆分该文件，或为本票补记用户豁免，请队长评估（本轮不扩范围）。
2. 现有测试全部通过且未发现「断言轮询带异步头」的旧断言失败；AC-4 要求的
   新断言（轮询无异步头、OSS 跳过 content-type）留给 ③ 测试者补齐。
3. 本机为 Windows，pytest 需 POSIX shim（`fcntl`/`os.geteuid`/`os.O_NOFOLLOW`）
   才能运行；验证证据中的命令含此 shim，未改动仓库任何测试或配置。
