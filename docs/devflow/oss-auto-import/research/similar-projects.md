# 调研：从对象存储（OSS/S3）自动发现并导入录音

调研日期：2026-12-25（用户全局 CLAUDE.md「新项目先调研」要求；只读调研，零改动）
配套规格：`docs/devflow/oss-auto-import/01-spec.md`

## 结论先行

高 star 同类实现分两类，每类取代表：

1. **云事件驱动**（AWS Transcribe 生态，Python/JS）：S3 事件通知 → Lambda → Transcribe → 结果写回 S3。代表：[aws-samples/amazon-bedrock-audio-summarizer](https://github.com/aws-samples/amazon-bedrock-audio-summarizer)（132★，Python）、[simalexan/s3-lambda-transcribe-audio-to-text-s3](https://github.com/simalexan/s3-lambda-transcribe-audio-to-text-s3)（95★，JS）、[awslabs/aws-video-transcriber](https://github.com/awslabs/aws-video-transcriber)（179★，JS，**仓库已归档 archived**）。
2. **目录轮询消费**（可自托管，体积大、社区活跃）：[paperless-ngx/paperless-ngx](https://github.com/paperless-ngx/paperless-ngx)（49,660★，Python）的 consumption directory / consumer：轮询间隔、文件稳定等待、忽略规则、重复处理策略。

Speakr 是常驻 Flask 单体 + SQLite/Postgres + 现有 ingestion 管道/任务队列，部署在**无云事件/无服务器能力**的主机上，因此：
- 复用 **目录轮询消费** 的设计（间隔、稳定性、ignore、去重）——paperless-ngx 的配置口径可直接对照；
- 复用 Speakr 自己的 `RecordingSource` 适配器 + `ingest_uploaded_recording` 管线 + `start_single_instance` 单实例选主；
- 不能直接复用 Lambda/EventBridge/S3 Event Notification 方案（目标部署主机上不存在），自研「轮询 list_objects_v2 → 台账去重 → 下载导入」。

## 参考仓库（按 star 数）

| 仓库 | star | 技术栈 | 架构 / 模块划分 | 解决同类问题用的成熟方案 | 被反复吐槽的坑（issue/README） |
|---|---|---|---|---|---|
| [paperless-ngx/paperless-ngx](https://github.com/paperless-ngx/paperless-ngx) | 49,660 | Python (Django)、自托管 | `documents/management/commands/document_consumer.py`（consumption dir 消费：稳定追踪 `FileStabilityTracker`、重复检测 `exists` 按 checksum、按 tag/subdir 归类、忽略模式、失败隔离 `.failed` 等）；`paperless/settings` 读环境变量 | **`PAPERLESS_CONSUMER_POLLING_INTERVAL`**（原生监听，NFS/SMB 不可靠时用轮询，秒级）、**`PAPERLESS_CONSUMER_STABILITY_DELAY`**（文件大小+mtime 在一段时间内不变才消费，默认 5s，应对慢存储/写一半）、`PAPERLESS_CONSUMER_RECURSIVE`、`PAPERLESS_CONSUMER_IGNORE_PATTERNS`（文件名正则忽略）、`PAPERLESS_CONSUMER_DELETE_DUPLICATES`（3.0 默认允许重复；开启则按 hash 跳过并删除源） | 「文件还没写完就被消费」→ 用 stability delay 解决；重复文档默认不再去重（会反复导入）→ 需显式开关；NFS/SMB 原生事件不可靠 → 轮询 |
| [aws-samples/amazon-bedrock-audio-summarizer](https://github.com/aws-samples/amazon-bedrock-audio-summarizer) | 132 | Python + AWS CDK + Lambda + Transcribe + Bedrock | S3 `source/` 前缀 → S3 事件通知触发 Lambda `s3_trigger_transcribe` → Transcribe 输出 `transcription/` → EventBridge 监听 COMPLETED/FAILED → 总结 → `processed/`；CDK stack 划权限（S3 all actions） | **收件箱/输出/已处理三分前缀**；事件回调得知 job 终态；状态 JSON 落盘 | 事件链易碎（issue："Event Bridge - not being triggered properly"）；**文件名含空格/特殊字符会失败**（README 自述 bug）；IAM 权限过宽 |
| [simalexan/s3-lambda-transcribe-audio-to-text-s3](https://github.com/simalexan/s3-lambda-transcribe-audio-to-text-s3) | 95 | Node.js + Serverless Framework + Lambda + Transcribe | 输入桶（MP3/MP4/WAV/FLAC）→ Lambda 调 Transcribe → JSON 写输出桶 | 输入/输出桶分离；**扩展名白名单** | 2018–2020 年旧项目、未维护；无去重/重试；部署报错 issue |
| [awslabs/aws-video-transcriber](https://github.com/awslabs/aws-video-transcriber) | 179（**archived 已归档**） | JS + CDK/CloudFormation + Lambda + MediaConvert + Transcribe | S3 放视频 → Step Functions/Lambda 编排 → MediaConvert 抽音轨 → Transcribe → 字幕写回 S3；Web UI 按状态分标签 | 流水线分阶段、状态展示 | 部署/模板问题多（"Unable to build from CloudFormation Template"）；语言选择 issue；强依赖 AWS |
| [aws-samples/amazon-s3-auto-transcriber-sentiment-analyzer](https://github.com/aws-samples/amazon-s3-auto-transcriber-sentiment-analyzer) | 12 | Python SAR app | S3 事件自动转写 + 情感分析 | 同事件驱动范式 | star 低，仅佐证范式 |

说明：star 数值在 2026-12-25 通过 GitHub API 实查；`aws-video-transcriber` 已归档（MIT 保留但不再维护）。OSS（阿里云）侧无同量级开源「自动导入转写」项目，多为应用内单文件 API 调用（Speakr 已支持）。

## 参考后的取舍（复用 vs 自研）

**直接复用现成轮子**
- Speakr 既有统一入库管线：`src/services/recording_source.py` 的 `RecordingSource` 协议（`filename / seek / tell / save / save_and_hash`），已有 `PathSource`、`FileStorageSource`；新增 `ObjectStorageSource` 适配器接入 `ingest_uploaded_recording(...)`（复用探测/转码/去重/入库/入队/OSS 写入），不另起导入逻辑。
- 既有存储抽象 `S3StorageBackend`（`list_objects_v2` paginator 用法见 `src/services/unreferenced_files.py:329`；`download_file`/`materialize` 见 `src/services/storage/s3.py`）。底层 boto3/botocore 现成。
- 既有后台任务单实例选主：`start_single_instance` + `SINGLE_INSTANCE_LOCKS`（`src/config/startup.py`；测试 `tests/test_startup_single_instance.py` 强制每个后台线程都注册选主）。
- 既有用户归属：`admin_only` 取 `User.query.filter_by(is_admin=True).first()`；扩展名白名单沿用 `file_monitor.py` 的 `potential_audio_extensions`。
- 既有转写队列/重试（`src/services/job_queue.py`）——导入后自动转写走 FunASR，无需新写。

**必须自研（参考仓库不解决/不适用）**
- **轮询式对象发现**：`list_objects_v2` 分页扫描配置前缀（替代 S3 Event Notification / Lambda）。
- **持久去重台账（新表）**：按 `(bucket, key, etag)` 唯一记录「已导入」，**`recording_id` 外键设 `ON DELETE SET NULL` 且台账行保留**，解决：同一对象重复扫描不重复入库；用户删除录音后不会重新导入；同 key 内容更新（ETag 变）视为新对象。不能复用 `RecordingExternalRef`（对 `recording_id` 是 CASCADE，删录音记录也没了，且无跨录音唯一约束，不符合要求）。
- **保留源文件**：导入即复制到 Speakr 存储 key；源对象不动；同 key 同 ETag 靠台账跳过。
- **文件稳定判定**：至少隔一个扫描周期两次 HEAD/List 的 ETag+Size 一致才导入（对应 paperless 的 STABILITY_DELAY；异步 `LastModified` 也可用）。
- **每轮导入上限 + 失败隔离/重试**（指数退避；永久失败记 failed 且不反复刷日志），参照 file_monitor 的 set-aside 思路。
- **崩溃恢复**：已入库但台账未记录的窗口 → 用对象 key 查是否已有录音（台账/`file_hash`/外部标识），幂等收敛。
- **环境变量文档**：`config/env.example`（契约测试 `tests/test_env_config_contract.py` 要求每个读取的 env 都被记录）；`config/env.transcription.example` 等模板同步规则。
- **只读状态页**：管理员「管理 → 系统设置」下只读面板 + admin 状态 API（参照 `/admin/inquire/status` 的写法与 `templates/admin.html` 的面板样式）。

## 坑清单（来自 issue/README 与 Speakr 现状）

1. 文件名空格/特殊字符处理（bedrock summarizer 已知 bug）→ 入库时保留原名，存储 key 安全化（`build_recording_key` 已有处理）。
2. 事件驱动基础设施重（aws-video-transcriber、bedrock summarizer 的 issue）→ 本方案用轮询避开。
3. **收件箱前缀不能落在 Speakr 存储前缀（`FILE_STORAGE_KEY_PREFIX`（运行时值））下**：那里有已入库录音、附件、分片暂存，且 `scripts/clean_unreferenced_files.py` 会把该前缀下无数据库引用的对象列为可删（48h）。拆分管线：收件箱 `recording/` 与存储 `FILE_STORAGE_KEY_PREFIX`（运行时值） 分离。
4. 多 worker 重复扫描 → `start_single_instance` 选主（锁名进 `SINGLE_INSTANCE_LOCKS`，否则 `test_startup_single_instance.py` 失败）。
5. 首次开启会一次性导入前缀下已有全部对象（用户已确认接受）；建议每轮上限（如 10）平滑。
6. `file_monitor.py`（~628 行）/`recording_ingestion.py`（~2067 行）已超 500 行 → 新逻辑放**新模块**（如 `src/services/oss_auto_import.py`），不改旧大文件；必须改时在 02-plan 申请豁免。
7. `src/services/recording_create.py` 的 `SOURCES` 需要加新来源（如 `oss_auto_import`），`tests/test_recording_create_owner.py::test_every_ingest_source_is_a_recording_source` 会检查；`admin_stats` 按 `processing_source` 聚合需接受新值。
8. 公开仓库：文档/代码/日志不得出现 bucket 名、服务器地址、真实密钥。

## 2026-12-25 更新：方案已改为手动导入（第三轮）

用户改为**手动导入**（不做定时轮询）：首页按钮 → 弹窗勾选 OSS 收件箱前缀下的音频 → 逐个导入。上文「轮询消费」相关结论（polling interval、stability delay 观察轮次）不再作为实现依据；保留的可借鉴点：扩展名/忽略规则、重复处理需显式机制（台账）、前缀分离、文件名特殊字符处理、状态记录。稳定性改为「modified_recently 标记 + 默认禁止导入」，并改为 `IfMatch`/ETag 校验防覆盖竞态。详见 01-spec（第三轮）与 02-plan。
