# 01 规格（oss-auto-import，第三轮：手动 OSS 导入）

> 2026-12-25 13:40 用户改为**手动导入**（「不要做定时任务……按钮做在开始页面就能看到」），前一轮（后台定时轮询）规格作废；本文件整份替换为当前有效规格。
> slug 保留 `oss-auto-import`（历史名），实际语义为「OSS 手动导入」（00-requirement 已注明）。

## 用户故事
作为管理员，我希望在 Speakr 首页顶部看到「从 OSS 导入」按钮，点开弹窗列出 OSS 收件箱前缀（默认 `recording/`）下尚未导入的音频文件，勾选后一键导入到 Speakr 并自动转文字（走现有 FunASR 队列，文件存入 Speakr 自己的存储、源对象保留在 OSS），这样同事只需把录音传到 OSS 的 `recording/`，我在 Speakr 里点几下就能转写，不用再去服务器上搬文件。

## 术语
- **收件箱前缀**：环境变量 `OSS_AUTO_IMPORT_PREFIX`（默认 `recording/`）。规范化时**必须补齐结尾 `/`** 再比较（存储前缀默认 `recordings/`，若不带 `/` 比较，`recordings/…` 会误匹配 `recording`）。必须非空、不得为桶根，且规范化后不得与 Speakr 存储前缀（`FILE_STORAGE_KEY_PREFIX`，默认 `recordings/`）相同或互为前缀（包含关系均禁止）。不合法 → 功能视为未启用，接口返回明确配置错误（不含密钥/端点）。
- **对象标识**：`(bucket, key, etag)`；bucket = 当前 S3 存储配置的 `S3_BUCKET_NAME`，复用同一套 S3 凭据/端点（不新增凭据变量）。
- **导入台账**：新表 `oss_auto_import_object`（按 `(bucket, key, etag)` 唯一）。行在被关联录音删除后**保留**（`recording_id` ON DELETE SET NULL），防止删除录音后被重新列出/导入。状态：`importing`（占位中）/ `imported` / `failed`。
- **处理来源**：`processing_source = 'oss_auto_import'`（加入 `src/services/recording_create.py` 的 `SOURCES`）。

## 验收标准
- **AC-1 首页入口按钮（仅首页、仅管理员、功能开启时）**：首页顶部导航「新建录音」按钮旁新增「从 OSS 导入」按钮（`data-oss-import-open`）。在**首页这个页面**渲染——包括 `/`、`/recordings/<id>`、`/label/<name>`（三者均由 `index()` 渲染；前端打开录音或点标签会自动改成后两个地址；2026-12-25 20:35 用户原话「1 修了吧」裁定放宽，此前只在 `/` 的限定作废）——且当前用户为管理员、且 `OSS_AUTO_IMPORT_ENABLED=true` 时显示——**前缀配置非法时按钮仍显示**，点开弹窗后展示后端返回的配置错误原因（`ossImportDisabledMessage`，如 `oss_import_prefix_invalid`）；`components/header-controls.html` 被 account/admin/group-admin/inquire 等页共用，因此不得无条件加入该共用模板——须使用仅在首页为真的上下文变量（如 `show_oss_import_button`，由 `index()` 传入）控制；`page-header.html`/`inquire.html` 的包含处不应显示该按钮。手机宽度下按钮可见（文字可折叠为图标或收在更多菜单，`aria-label` 必须可访问）。非管理员不显示。（2026-12-25 用户裁定按 02-plan 更新本条，原「配置合法才显示」作废；同日 20:35 用户再裁定放宽路由到首页外壳三路由。）
- **AC-2 列出待导入文件（管理 API）**：`GET /admin/oss-import/files`（`login_required`，非管理员 403；配置非法时 200 返回 `{"enabled": false, "error": ...}` 或等效明确错误；CSRF 保护下 GET 无需 token）。返回收件箱前缀下的对象，**仅音频/视频扩展名**（沿用现有自动处理白名单，大小写不敏感；`/` 结尾的目录占位忽略）。已导入（台账 imported）的不返回；`failed` 的在返回列表中标出并可重试；正在导入（importing 且未过期）的不返回或标「导入中」。返回字段至少：`key`、`filename`（对象名最后一段）、`size`、`last_modified`、`status`（`new`/`failed`/`importing`）、总数量与（分页时）`next_cursor` 或 offset/limit；**分页或上限**（如每页 100，默认按 `last_modified` 倒序；最大可列出数量有明确上限并说明后续如何取完）。每项含 `modified_recently` 标记：`last_modified` 距当前小于 `OSS_AUTO_IMPORT_STABILITY_SECONDS`（默认 30 秒）的标为 `true`（前端提示「可能仍在上传」并默认禁止勾选，后端导入时也拒绝/跳过并在错误中说明）。仅返回前缀内对象，不泄露 bucket 凭据/端点。
- **AC-3 导入命令（管理员 POST，不信任前端）**：`POST /admin/oss-import/import`（`login_required`，非管理员 403；走现有 CSRF 保护，需要 `X-CSRFToken`）。接收 `keys` 列表（1..N，如最多 50 个/请求；超限 400）。后端**逐个**处理，每个 key 重新校验：属于收件箱前缀（防路径穿越/任意 key）、扩展名允许、不在导入中/已导入；重新 HEAD/GET 对象取当前 ETag 与大小（不信任前端传来的大小/ETag）。返回每个 key 的结果（导入成功 → recording id；失败 → 状态码 + 错误码/消息；不含密钥/端点）。任一 key 非法只影响该项，不使其他项失败。**失败可在列表里重试**（重试走同一个导入接口，或支持 `retry` 标记；台账 failed 行允许再次进入导入）。
- **AC-4 导入复用现有管线、保留源对象、归属管理员**：对通过校验的对象，用新增的 `RecordingSource` 适配器（对象存储下载源）下载到 Speakr 临时区并走 `ingest_uploaded_recording(...)`：owner = 管理员用户（`is_admin=True` 首个；无管理员则报错），`processing_source='oss_auto_import'`，`enforce_upload_limits=False`（非 HTTP 上传）、`replay_duplicates=False`；文件按现有 `build_recording_key` 规则存入当前 `FILE_STORAGE_KEY_PREFIX` 下，转写走现有队列（FunASR）。**源对象不删除、不移动**；导入失败不改源对象。临时下载文件在成功/失败后都要清理（不残留）。
  - **录音日期（2026-12-25 用户裁定补入）**：OSS 导入的录音 `meeting_date` 不得记为导入当天，优先级：文件名日期（用户开启按文件名解析时，由 ingest 处理）→ 文件自带录制时间（下载后的临时文件用 `get_creation_date(path, use_file_mtime=False)` 读取）→ OSS 对象 `LastModified`（仅当文件内无录制时间时，作为 `form['file_last_modified']` 毫秒传入，因 ingest 中该字段优先级高于文件自带时间，不得无条件传）→ 当前时间。
- **AC-5 去重与删除后不复现（台账）**：同一 `(bucket, key, etag)` 只能入库一次：导入前先插入/占用台账行（唯一约束保证并发只有一个成功；第二个请求得到 `already_imported`/`in_progress` 而不重复入库）。已导入的录音被删除后，该对象仍不出现在待导入列表、也不能再导（台账行保留，`recording_id` 置 NULL）。同一 key 的 ETag 变了 = 新对象（新台账行，允许导入）。导入失败：台账行保留为 `failed`（记录错误摘要/时间/尝试次数，错误不含凭据），可在列表重试并再次进入导入。
- **AC-6 并发与重复点击**：两个浏览器标签或连点两次对同一 key 发起导入，只有一个成功创建录音，另一个得到「已导入/导入中」结果，不出现重复录音。`importing` 状态是占位锁：行存在且未过期时拒绝第二请求；若进程在导入中崩溃，`importing` 行在超时（`OSS_AUTO_IMPORT_IMPORTING_TIMEOUT_SECONDS`，默认 600 秒）后视为失效，下一轮列表重新显示为 `failed`/可重试（记录要能恢复，不能永远消失）。若「已入库但台账未写」窗口发生（事务失败/崩溃），用对象 key 关联（`RecordingExternalRef` system=`oss-import`, kind=`object`, ref=f"{bucket}/{key}"，在 prepare 回调里写入）或台账导入前占位，重建台账为 `imported` 不产生第二份录音/重复入库。
- **AC-7 大文件与超时**：导入在 POST 请求内逐个同步执行（用户选中文件数量有限、可逐个返回结果；每个文件有明确超时/受 gunicorn 超时约束），**页面关闭不影响已提交请求**；导入后转写在后台任务队列执行，与页面无关。若实现选择后台任务异步导入（POST 立即返回「已排队」），也须满足 AC-3/4/5/6 并明确说明；本规格默认同步逐个导入并返回每项结果。临时下载文件在成功/失败/异常后必须删除；下载中断不留孤儿。
- **AC-8 弹窗 UI（真实浏览器核对）**：点首页「从 OSS 导入」打开弹窗（新增独立模板/JS 模块，不改超 500 行的旧文件除非在 02-plan 申请豁免）：加载时显示 loading / 空状态 / 错误态；列表显示 文件名、大小、时间、状态（可能仍在上传的提示并禁用勾选；失败可重试）；支持单选/多选/全选；**全选前显示将导入数量与总大小（费用提示）**；点「导入选中」后按钮进入 busy（禁止重复提交），逐项显示结果（成功/失败原因）；失败项可重试；关闭弹窗重新打开会刷新列表。移动端（窄宽度）与桌面（PC 宽度）可用、无横向溢出、无控制台错误；Esc/遮罩可关闭。所有新增用户可见文案进入 `static/locales/*.json` 全部 8 个语言文件（键集合与 en.json 一致，`tests/test_localization.py` 通过）。
- **AC-9 配置与文档**：新增 env：`OSS_AUTO_IMPORT_ENABLED`（默认 false，开才启用按钮与 API 行为；关闭时 API 返回 enabled=false、按钮不显示）、`OSS_AUTO_IMPORT_PREFIX`（默认 `recording/`）、`OSS_AUTO_IMPORT_STABILITY_SECONDS`（默认 30）、`OSS_AUTO_IMPORT_IMPORTING_TIMEOUT_SECONDS`（默认 600）；可选 `OSS_AUTO_IMPORT_MAX_IMPORT_PER_REQUEST`（默认 50）。全部写入 `config/env.example` 带 Default 说明（`tests/test_env_config_contract.py` 通过），不新增凭据 env；不再需要 `CHECK_INTERVAL`/`MAX_PER_SCAN`（定时方案已废弃）。前缀合法性校验（接口/服务层，含补齐 `/`）有单元测试。
- **AC-10 既有行为不回归与安全**：不改变本地 watch 目录（`file_monitor`）、上传/转写/存储既有流程与上一票 FunASR/S3 预签名改动；新 `processing_source` 进入 `SOURCES`（`test_recording_create_owner.py` 通过）；不新起后台线程（无 `start_single_instance` 变更）；凭据/真实 bucket 名/服务器地址不得出现在代码、文档、日志、错误消息；新增表兼容全新安装与现有库升级（`db.create_all()` 建表，旧库升级路径可用）。

## 明确不做（范围边界）
- 不做定时轮询/后台自动扫描（已废弃），不做稳定性观察轮次（改为 `modified_recently` 标记 + 默认禁止导入）。
- 不删除/不移动源对象。
- 不做多用户归属（仅管理员导入、归管理员）。
- 不做后台启停开关（仅 env 配置）。
- 不做「已导入可手动重导」（删除录音后不复现；ETag 变化才算新对象）。
- 不改上一票的 FunASR 连接器 / S3 预签名逻辑。

## 风险标记
- 权限：**是**（新增管理员 API，非管理员 403；按钮仅管理员可见；CSRF）
- 数据迁移：**是**（新增台账表 `oss_auto_import_object`；兼容新装与旧库升级）
- 破坏性删除：无（源对象保留；台账行不删）
- 并发：**是**（重复点击/多标签/多 worker 同一对象只能入库一次；`importing` 占位与崩溃恢复）
- 对外接口：**是**（新 admin API GET/POST、新 env 变量、新 `processing_source`）
- 共享模块：**是**（`src/app.py` context processor、`src/services/recording_create.py`、`src/services/recording_source.py`、`config/env.example`+模板、`templates/components/header-controls.html`、`templates/components/header.html`、`static/js/app.modular.js`、`src/api/admin.py`、`static/locales/*.json`）
- 红线：无（`docs/devflow/CONSTRAINTS.md` 不存在）
- 用户可见文案：**是**（按钮/弹窗文案，8 个语言文件）
- 用户可见 UI：**是**（首页按钮 + 弹窗；真实浏览器核对必做：PC + 窄宽度、截图、控制台/网络错误）

## 参考与取舍（调研全文见 research/similar-projects.md）
- paperless-ngx（49,660★）：轮询/稳定延迟/忽略模式/重复处理思路；本方案改为手动触发后，只借鉴「扩展名/忽略规则、重复处理需显式机制、文件名特殊字符处理」。
- amazon-bedrock-audio-summarizer（132★）：收件箱/输出前缀分离、扩展名白名单、状态 JSON 落盘；本方案借鉴前缀分离与状态记录，弃用其事件驱动。
- s3-lambda-transcribe-audio-to-text-s3（95★）：输入桶/输出桶分离与扩展名白名单。
- awslabs/aws-video-transcriber（179★，已归档）：分阶段流水线与状态展示。
- 复用：Speakr `RecordingSource`/`ingest_uploaded_recording`、`S3StorageBackend`、任务队列、`build_recording_key`、admin API 模式（`/admin/inquire/status`）、i18n 机制、admin 设置页 UI 模式。
- 自研：手动列表/导入 API（前缀校验、分页、modified_recently 标记）、持久台账与并发占位/崩溃恢复、首页入口按钮（仅首页）、弹窗 UI/JS 模块。

## 门禁
CP1：等用户逐条确认 AC、范围边界、风险标记与 standard 档位。确认后进入 design（02-plan + 03-tickets + CP2）。
