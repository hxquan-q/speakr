# 00 原始需求（bailian-funasr）

## 原始需求（第一轮，已作废的「无 OSS 临时上传」方向）
- 「使用阿里云百炼的 key 去语音转文字需要修改什么代码，尽量用最小的改动」「严格按照 dev-flow 走」。
- 曾考虑在无 OSS 时改走百炼临时上传；后用户接入自有 OSS，该方向作废。

## 需求变更（2026-12-24，第二轮，当前有效范围）
- 183 部署已切换 `FILE_STORAGE_BACKEND=s3` 到自有阿里云 OSS（bucket `allstar`，`oss-cn-shenzhen`，前缀 `meeting-minutes`）。
- 用户把后台 FunASR 模型名从误填的 `fun-asr-realtime` 改为 `fun-asr` 后，重新处理录音 id=3 得到新错误：
  `FunASR task query rejected, status 403`（此前为 `FunASR request failed, status 400: url error, please check url！`）。
- 另据 Codex 浏览器取证：`/audio/3` 302 到公网 OSS 的预签名 URL 带 `response-content-type=audio/mpeg`，OSS 返回 400
  `InvalidRequest: Can not override response header on content-type`（错误码 0017-00000902）。

## 已核实事实（2026-12-24，用用户提供的百炼 Key 实测 `https://cn-beijing.maas.qianwenaiapi.com/api/v1`）
1. 提交 `POST /api/v1/services/audio/asr/transcription`（带 `Authorization`、`Content-Type`、`X-DashScope-Async: enable`）→ 200，返回 `task_id`。
2. 轮询 `GET /api/v1/tasks/{task_id}` 若携带 `X-DashScope-Async: enable` → **403** `{"code":"AccessDenied","message":"current user api does not support asynchronous calls"}`。
3. 轮询同 URL 只带 `Authorization`（或 `Authorization`+`Content-Type`）→ **200**，`task_status: SUCCEEDED`。
   → 403 根因：`AlibabaFunASRConnector.transcribe()` 把提交用的 headers 字典原样传给 `_poll_task_result()`，轮询 GET 也带了 `X-DashScope-Async: enable`。
4. 阿里云 OSS 官方错误码 0017-00000902：出于安全考虑，GET 预签名请求不支持 `response-content-type`；`StorageService.get_audio_delivery()`
   → `S3StorageBackend.presign_get_url()` 传了 `response_content_type=mime_type`，导致 `/audio/<id>` 播放/下载链接被 OSS 400 拒绝。
   FunASR 自己的预签名 URL（`prepare_funasr_file_url`）未传 `response_content_type`，不受此项影响。

## 澄清问答
- 模型：`fun-asr`（不是 `fun-asr-realtime`）。
- 范围：仅语音转文字（不动文本模型）。
- 决策：改代码修上面两个缺陷；不改 OSS 配置、不新增环境变量。
- 开发基线：远程分支 `feat/bailian-funasr`（从 `master` 切出）。
