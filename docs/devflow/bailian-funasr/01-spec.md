# 01 规格（bailian-funasr）

> 2026-12-24 第二轮：原「无 OSS 走百炼临时上传」规格作废，本文件为当前有效规格（百炼网关接入修复）。

## 用户故事
作为在 183 上通过自有 OSS + 阿里云百炼 FunASR 做本地录音转写的管理员，我希望 Speakr 的 FunASR 请求和 OSS 播放链接都能被当前网关/OSS 接受，使本地上传的录音能成功转成文字并在网页播放。

## 验收标准
- **AC-1 轮询不带异步头**：FunASR 提交 `POST {base_url}/services/audio/asr/transcription` 仍带 `X-DashScope-Async: enable`；轮询 `GET {base_url}/tasks/{task_id}` 请求只带 `Authorization`（不得携带 `X-DashScope-Async`），使 `cn-beijing.maas.qianwenaiapi.com` 网关下轮询返回 200 而非 403。
- **AC-2 阿里云 OSS 预签名不带 `response-content-type`**：当 S3 endpoint 为阿里云 OSS（`*.aliyuncs.com`）时，`S3StorageBackend.presign_get_url()` 生成的 URL 不包含 `response-content-type` 参数；`response-content-disposition` 行为保留；非阿里云端点（AWS S3/MinIO/COS）行为不变。`/audio/<id>` 跳转的 OSS 链接可正常读取。
- **AC-3 既有行为不回归**：页面下载/其他存储后端的预签名行为不变；FunASR 的 `prepare_funasr_file_url`（无 `response_content_type`）行为不变；现有 FunASR 与 storage 相关测试通过。
- **AC-4 测试覆盖**：新增/更新自动化测试覆盖 AC-1（提交有异步头、轮询无异步头）与 AC-2（阿里云 OSS 省略 content-type override、保留 disposition、非阿里云不变）。

## 风险标记
- 权限：无
- 数据迁移：无
- 破坏性删除：无
- 并发：无
- 对外接口：无新增自有 API
- 共享模块：是（`src/services/storage/s3.py`、`src/services/transcription/connectors/alibaba_funasr.py`）
- 红线：无（`docs/devflow/CONSTRAINTS.md` 不存在）
- 用户可见文案：无
- 用户可见 UI：无

## 改动方案（L 档，全 AC 一票 T01，tdd: false）
- `src/services/transcription/connectors/alibaba_funasr.py`：`transcribe()` 中为轮询构造独立 headers（`{'Authorization': f'Bearer {self.api_key}'}`），`_poll_task_result(task_id, poll_headers)` 使用之；提交 headers 不变。
- `src/services/storage/s3.py`：`presign_get_url()` 在目标 endpoint 为阿里云 OSS（`_is_aliyun_oss_endpoint` 判定，含 `endpoint_url` 覆盖）时跳过 `params['ResponseContentType']`；`ResponseContentDisposition` 保持。
- 测试：`tests/test_funasr_connector_http.py`（轮询 headers 断言）、`tests/test_cov_storage_s3.py`（阿里云/非阿里云 presign 参数断言）。
- 代码约束豁免申请：无（改动 <150 行、单个小函数内，嵌套不增）。
- **代码约束豁免记录（CP3，2026-12-24 用户批准）**：
  - `src/services/transcription/connectors/alibaba_funasr.py`：修改后 705 行（基线 702，本轮 +3，轮询独立 headers）；超过全局约束 500 行上限。存量超限、非本轮引入，本轮不扩大范围拆分；用户于 CP3 明确批准豁免（2026-12-24）。
  - `tests/test_cov_storage_s3.py`：修改后 823 行（基线 684，本轮 +139，新增 AC-2 presign 用例）；用户于 CP3 明确批准豁免（2026-12-24）。「测试文件是否统一适用 500 行约束」后续另定口径，本轮不变更全局约束。
- 不改环境变量、不改前端、不改数据库结构。

## 门禁
CP1：等待用户确认 AC、档位与风险标记。
