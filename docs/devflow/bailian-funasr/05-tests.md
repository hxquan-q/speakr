# 05 测试报告（bailian-funasr）

## 本轮任务与范围
- 任务：**T01 整体回归（light 档唯一票，同时覆盖 AC-1..4）** + 补齐 AC-4 要求的自动化测试
- 票号：T01（普通票，非 TDD；01-spec「改动方案」`tdd: false`）
- 相位：`testing`，`dispatch: {active_role: tester, ticket: T01, round: 0, task: none}`
- 测试口径：**非前端 UI 类**（后端 2 文件：FunASR 连接器 headers、S3 预签名参数；无前端/UI 改动），按普通口径写自动化测试。
- 范围：01-spec 全部 AC（AC-1..4）+ 共享模块回归（`s3.py`、`alibaba_funasr.py` 相关既有测试）。无项目级 `CONSTRAINTS.md`（红线：无）。
- 改动边界：只改 `tests/test_funasr_connector_http.py`、`tests/test_cov_storage_s3.py`、本文件；未碰任何 `src/` 文件。

## 顶部覆盖摘要

| AC / 风险项 | 状态 | 证据指针 |
|---|---|---|
| AC-1 轮询不带异步头（提交仍带 `X-DashScope-Async: enable`，轮询仅带 `Authorization`） | **已实证 PASS** | 用例 `test_poll_requests_only_carry_the_authorization_header_never_the_async_header`、`test_a_gateway_that_refuses_async_headers_on_polls_accepts_the_whole_run`（真实模拟网关：带异步头 403）；原有 `test_a_recording_is_submitted_...` 复跑 PASS |
| AC-2 阿里云 OSS 预签名不带 `response-content-type`，保留 `ResponseContentDisposition`，非阿里云不变（含 `endpoint_url` 覆盖） | **已实证 PASS** | 用例 `test_presign_get_url_aliyun_oss_omits_response_content_type`、`..._endpoint_override_to_aliyun_oss_omits_...`、`..._endpoint_override_away_from_aliyun_oss_keeps_...`、`test_presign_get_url_non_aliyun_endpoints_keep_response_content_type[aws_s3_default|aws_s3_explicit|minio|tencent_cos]`、`test_presign_get_url_aliyun_oss_without_disposition_only_bucket_and_key`；现有 `test_presign_get_url_with_response_overrides`、`test_presign_get_url_endpoint_override_signs_the_target_host` 复跑 PASS |
| AC-3 既有行为不回归（页面下载/其他后端预签名、`prepare_funasr_file_url`、现有 FunASR/storage 测试） | **已实证 PASS** | 目标文件 106 passed；相关回归 12 文件 337 passed（另 schema 文件 UTF-8 模式 51 passed）；`test_funasr.py` 全通过（含 `prepare_funasr_file_url` 不传 `response_content_type` 的断言） |
| AC-4 测试覆盖（AC-1、AC-2 自动化断言） | **已实证 PASS** | 新增 2 个 AC-1 用例 + 8 个 AC-2 用例（含 4 参数化），均真实执行 PASS；变异探针验证新用例能咬住旧行为（见下） |
| 风险项：共享模块（`s3.py`、`alibaba_funasr.py`） | **已实证 PASS** | 上表两组用例 + 回归矩阵 |
| 全局约束：`alibaba_funasr.py` 705 行（>500；改动前 702 行，本轮 +3） | **已登记事实，不评判** | 见 notes；`s3.py` 228 行，未超 |
| 红线：项目 `CONSTRAINTS.md` 不存在 | n/a | 无项目级红线，无需建红线用例 |

**数据形态覆盖**：本 feature 不涉数据迁移/破坏性删除（01-spec 风险标记均为「无」）。实际涉及形态：
- **response 空/非空**：已实证 —— 空 `results=[]`、`no_valid_fragment`、FAILED/PENDING/RUNNING/SUCCEEDED 既有用例 PASS；阿里云 OSS 不带 disposition/既无 content-type 也无 disposition 仅 `Bucket/Key` 已实证（`test_presign_get_url_aliyun_oss_without_disposition_only_bucket_and_key`）。
- **`endpoint_url` 参数覆盖 `self.endpoint_url`**：已实证 —— 两个方向（非阿里云→阿里云、阿里云→非阿里云）用例 PASS。
- **非阿里云端点**：已实证 —— AWS 默认、AWS 显式、MinIO、腾讯 COS 四参 PASS，`ResponseContentType` 仍保留。
- **阿里云 OSS 真实端点形态**：端点为公网 `oss-cn-shenzhen.aliyuncs.com`、内网 `oss-cn-shanghai-internal.aliyuncs.com`、`https://oss-cn-shanghai.aliyuncs.com` 均覆盖（`*.aliyuncs.com` 判定）；`http://minio:9000`、裸 `None` 不计入。
- **未实证类别**：真实网络/OSS/FunASR 网关调用（离线单测，不访问 `aliyuncs.com`、`qianwenaiapi.com`）；多租户/软删/其他租户数据（本 feature 不读取/写入数据库行）；重跑/断点续跑（无写操作，不适用）。以上由 183 部署后用户 E2E 验证。

## 用例矩阵（AC → 用例 → 结果）

### AC-1 轮询不带异步头

| 用例（`tests/test_funasr_connector_http.py`） | 前置/步骤 | 期望 | 结果 |
|---|---|---|---|
| `test_poll_requests_only_carry_the_authorization_header_never_the_async_header`（新增） | MockTransport 记录请求；PENDING→RUNNING→SUCCEEDED 三轮轮询 | 提交 POST 带 `x-dashscope-async: enable` 与 `authorization: Bearer dash-secret`；每个轮询 GET 带 `authorization` 且 headers 中不存在 `x-dashscope-async`（大小写不敏感） | PASS |
| `test_a_gateway_that_refuses_async_headers_on_polls_accepts_the_whole_run`（新增，happy path） | 模拟网关：提交缺 `enable`→400；轮询带 `x-dashscope-async`→403 `AccessDenied`；无该头→200（PENDING→SUCCEEDED）；结果下载 200 | 整个 `transcribe()` 成功，轮询 2 次，sleep 1 次，产出 `[SPEAKER_1]: Good morning.\n[SPEAKER_0]: Hello.` | PASS |
| `test_a_recording_is_submitted_by_its_url_polled_until_it_ends_and_its_transcript_downloaded`（既有） | 原有 submit/poll/download 路径 | 提交带异步头、轮询 `authorization` 正确、下载不带 key、segments 正确 | PASS |
| 其余既有 FunASR HTTP 用例（提交失败/超时、任务失败、下载失败、重试、超时） | 复跑 | 全部通过 | PASS（29 passed） |

### AC-2 阿里云 OSS 预签名

| 用例（`tests/test_cov_storage_s3.py`） | 前置/步骤 | 期望 | 结果 |
|---|---|---|---|
| `test_presign_get_url_aliyun_oss_omits_response_content_type`（新增） | endpoint `https://oss-cn-shenzhen.aliyuncs.com`；传 `response_content_type` + `response_content_disposition` | `Params` 只含 `Bucket/Key/ResponseContentDisposition`，无 `ResponseContentType` | PASS |
| `test_presign_get_url_endpoint_override_to_aliyun_oss_omits_response_content_type`（新增） | 后端 `http://minio:9000`，调用 `endpoint_url='https://oss-cn-shenzhen.aliyuncs.com'` 覆盖 | 目标为阿里云 → 无 `ResponseContentType`，保留 disposition；ExpiresIn 600 | PASS |
| `test_presign_get_url_endpoint_override_away_from_aliyun_oss_keeps_response_content_type`（新增） | 后端阿里云，调用 `endpoint_url='http://minio:9000'` 覆盖 | 目标非阿里云 → 保留 `ResponseContentType` + disposition | PASS |
| `test_presign_get_url_non_aliyun_endpoints_keep_response_content_type`（新增，4 参：`None`/显式 AWS/`http://minio:9000`/`cos.ap-guangzhou.myqcloud.com`） | 非阿里云端点 + 两个 override | 均保留 `ResponseContentType` 与 disposition | PASS ×4 |
| `test_presign_get_url_aliyun_oss_without_disposition_only_bucket_and_key`（新增） | 阿里云 OSS + 只传 content_type（无 disposition，response 空形态） | `Params == {'Bucket','Key'}` | PASS |
| `test_presign_get_url_with_response_overrides` / `_basic` / `_endpoint_override_signs_the_target_host`（既有） | 复跑；后者使用真实 boto3/botocore 签 URL | 行为不变；双 endpoint 签名 host 与签名不同 | PASS |
| `test_upload_local_file_aliyun_uses_single_put`、`exists/stat/materialize/delete` 等既有用例 | 复跑 | 全部通过 | PASS |

### AC-3 既有行为不回归（回归范围与结果）

见「执行命令与关键输出」。

### AC-4 测试覆盖 + 变异探针

- 新增 10 个用例（2 AC-1 + 8 AC-2，其中 AC-2 含 4 参数化）。
- 变异探针（不改源码，内存 monkeypatch 模拟旧行为验证新用例能失败）：
  - MUT_A：轮询改回带 `X-DashScope-Async: enable` → AC-1 两个新用例 **2 failed**（`assert 'x-dashscope-async' not in Headers(...)`）。
  - MUT_B：`_is_aliyun_oss_endpoint` 恒 False（模拟旧 `presign_get_url`）→ AC-2 阿里云新用例 **3 failed**（`test_presign_get_url_aliyun_oss_omits_...`、`..._override_to_aliyun_oss_...`、`..._without_disposition...`）。
  - 证明新断言不是空断言。

## 执行命令与关键输出（实际执行原文）

环境：Windows 11，`.venv/Scripts/python.exe`（Python 3.12.8，pytest 9.2.0，httpx 0.29.0）。直接 `pytest` 会在 `tests/conftest.py` 导入期因 POSIX-only `fcntl` / `os.geteuid` / `os.O_NOFOLLOW` 失败（与 ② notes 一致）；**未修改 conftest.py / pytest.ini**，仅在命令行注入内存 shim 后运行同一组测试（与 ② 同法）。

### 1. 目标三文件

```
$ .venv/Scripts/python.exe -c "
import sys, types, os
m = types.ModuleType('fcntl'); m.flock = lambda *a, **k: None; m.LOCK_EX=2; m.LOCK_NB=4; m.LOCK_UN=8
sys.modules['fcntl']=m; os.geteuid=lambda:0; os.O_NOFOLLOW=0
import pytest
rc = pytest.main(['tests/test_funasr_connector_http.py', 'tests/test_cov_storage_s3.py', 'tests/test_funasr.py', '-q', '--tb=short', '-p', 'no:warnings'])
print('PYTEST_RC=', rc)
"
........................................................................ [ 67%]
..................................                                       [100%]
106 passed in 13.82s
PYTEST_RC= 0
```

（改动前基线 96 passed，新增 10 个用例后 106 passed。）

### 2. 新用例逐条 verbose

```
tests/test_funasr_connector_http.py -k poll  → 17 passed, 12 deselected in 10.64s  RC 0
  其中 PASSED: test_poll_requests_only_carry_the_authorization_header_never_the_async_header
               test_a_gateway_that_refuses_async_headers_on_polls_accepts_the_whole_run
tests/test_cov_storage_s3.py -k presign          → 11 passed, 47 deselected in 1.39s  RC 0
  其中 PASSED: test_presign_get_url_aliyun_oss_omits_response_content_type
               test_presign_get_url_endpoint_override_to_aliyun_oss_omits_response_content_type
               test_presign_get_url_endpoint_override_away_from_aliyun_oss_keeps_response_content_type
               test_presign_get_url_non_aliyun_endpoints_keep_response_content_type[aws_s3_default|aws_s3_explicit|minio|tencent_cos]
               test_presign_get_url_aliyun_oss_without_disposition_only_bucket_and_key
```

### 3. 相关回归（storage / transcription / audio / download）

```
$ .venv/Scripts/python.exe -c "...shim...; pytest.main([files, '-q', '--tb=short', '-p', 'no:warnings'])"
FILES: test_cov_storage_locator.py, test_storage_quota.py, test_gap_storage_quota.py, test_tencent_asr.py,
       test_api_v1_download_name.py, test_download_extension.py, test_s3_download_failure_paths.py,
       test_transcription_job_connector.py, test_response_download.py, test_transcription_connector_schema.py,
       test_transcription_connectors_http.py, test_asr_endpoint_connector_http.py
4 failed, 341 passed in 52.21s   PYTEST_RC= 1
FAILED tests/test_transcription_connector_schema.py::test_schema_covers_constructor_keys[azure_openai_transcribe|mistral|vibevoice|openasr]
  tests\test_transcription_connector_schema.py:54: text = path.read_text()
  UnicodeDecodeError: 'gbk' codec can't decode byte ...: illegal multibyte sequence
```

失败原因判定：本机 Windows 默认 locale 为 GBK，该测试用未显式 `encoding='utf-8'` 的 `Path.read_text()` 读仓库 UTF-8 源文件，属环境 locale 问题，**与本轮改动无关**（文件未改、失败的是 azure_openai_transcribe/mistral/vibevoice/openasr 连接器源码读取，不涉及 funasr/s3）。以 UTF-8 模式复跑：

```
$ PYTHONUTF8=1 .venv/Scripts/python.exe -c "...shim...; pytest.main(['tests/test_transcription_connector_schema.py','-q','--tb=short','-p','no:warnings'])"
...................................................                      [100%]
51 passed in 11.05s   PYTEST_RC= 0
```

其余 11 个回归文件 290 passed 全绿（341 total - 51 schema = 290 passed + 0 failed）。

### 4. 变异探针

```
MUT_A（轮询注入 {'Authorization': ..., 'X-DashScope-Async': 'enable'}）：2 failed, 27 deselected in 5.00s  MUT_A_RC 1
MUT_B（_is_aliyun_oss_endpoint 恒 False）：3 failed, 55 deselected in 0.60s  MUT_B_RC 1
```

### 5. 改动文件与行数事实

```
$ git diff --stat
 src/services/storage/s3.py                              |   3 +-
 src/services/transcription/connectors/alibaba_funasr.py |   5 +-
 tests/test_cov_storage_s3.py                             | 139 +++++++++++++++++++++
 tests/test_funasr_connector_http.py                     |  45 +++++++
 4 files changed, 190 insertions(+), 2 deletions(-)
行数：src/services/storage/s3.py 228；src/services/transcription/connectors/alibaba_funasr.py 705（改动前 702）；
      tests/test_funasr_connector_http.py 308；tests/test_cov_storage_s3.py 823。
```

### 6. 限制与说明

- 本机 Windows 无 POSIX `fcntl`/`geteuid`/`O_NOFOLLOW`，pytest 必须经内存 shim 运行；未改仓库 conftest/配置，shim 仅影响 conftest 导入期用到的 POSIX 锁/权限调用，目标用例本身不依赖这些调用，未见额外行为差异（106 + 290 + 51 全绿，与 ② 基线一致）。
- 单测用 MockTransport / mocked boto3，未访问真实 OSS/网关；真实 183 部署后的 `/audio/<id>` 播放与 FunASR 轮询结果需用户 E2E 确认（01-spec 本身无用户可见 UI 类改动，无需浏览器核对；不过 183 浏览器验 `/audio/<id>` 可作人工 E2E 项）。
- 新用例未使用 `pytest.raises` 掩盖断言；AC-2 的 `Params` 精确相等断言同时验证「命中参数」与「排除参数」（无 `ResponseContentType` 且 `ResponseContentDisposition` 仍在）。

## 结论

**PASS**（AC-1、AC-2、AC-3、AC-4 全数实证通过；无 FAIL 项；未覆盖的仅为真实网络调用，属离线单测性质，需用户 183 E2E 确认）。

## notes（给队长/用户）

1. **T01-notes open question（行数）**：`src/services/transcription/connectors/alibaba_funasr.py` 当前 705 行（改动前 702 行，本轮 +3），超过全局约束「修改后文件 ≤500 行」；属既有超限，本轮 01-spec「改动方案」未申请豁免也未记用户批准。③ 只登记事实，不评判、不改代码，请队长按流程交用户裁定（拆文件或补记豁免）。
2. 回归中 `tests/test_transcription_connector_schema.py` 4 例失败是 Windows GBK `read_text()` 环境问题，`PYTHONUTF8=1` 下 51 passed，与本 feature 无关；供队长参考是否后续另开环境兼容票。
3. 新增测试文件物理行数：`test_cov_storage_s3.py` 823 行（改动前 684 行），属测试文件（超出 500 行约束的排除清单不含测试文件本身？严格说排除清单写「测试 fixture」而非测试文件，此处如实登记，测试文件体量主要由既有用例构成，本轮 +139 行）。
4. 建议 183 部署后用户 E2E：`/audio/<id>` 播放正常（阿里云 OSS 预签名链接不含 `response-content-type`）；录音 id=3 重新转写 FunASR 轮询返回 200 并出文字。
