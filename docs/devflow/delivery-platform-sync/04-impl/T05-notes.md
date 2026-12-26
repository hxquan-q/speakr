# T05 实现记录（重复上传检测与「请勿重复上传」提示）

## 改动摘要与涉及文件

- `src/services/delivery_docs_storage.py`（208 → 237 行）
  - 新增 `_head_object(client, backend, key)`：无 `head_object`/不可调用、抛任何异常（含 404）、返回非 dict → `None`；head 失败不单独记日志。
  - 新增 `_is_unchanged(client, backend, key, body)`：`ContentLength` 为非 bool 的 int 且等于 `len(body)`，`ETag` 为 str，去首尾双引号并小写后等于 `hashlib.md5(body).hexdigest()` → 判定相同。
  - `_write_one`：在 kind、重复文件名、key、正文非空/编码、≤1MiB 校验通过后，`put_object` 前先判相同；相同 → 不 put，返回 `'unchanged'`；否则照常 `put_object`（参数/ContentType 不变），成功 `'saved'`，失败仍返回 falsy 并走既有 `_log_exception`。
  - `write_documents`：每项结果 `{'kind': kind, 'status': 'saved'|'unchanged'|'failed'}`；仅当任一项 `failed` 返回 `'delivery_sync_document_failed'`，全部 saved/unchanged 返回 `None`；`_get_client()` 失败与非法 payload/重复文件名/超限等原错误码与逻辑不变。
- `static/js/modules/composables/delivery-sync.js`（227 → 236 行）
  - `applyResult`：`result.ok` 为真且 `result.documents` 为非空数组、每项 `doc && doc.status === 'unchanged'` → 行状态 `duplicate`；否则 `success`；清空 code/message/failedKinds 逻辑同 success。
  - `deliverySyncStatusLabel('duplicate')` → `t('deliverySync.status.duplicate')`；`deliverySyncStatusClass('duplicate')` → `'pill-status--processing'`（信息类，不用成功绿/失败红）。
  - 新增 computed `deliverySyncDuplicateCount`（`status === 'duplicate'` 计数）并 return；success/failed 计数与 `failedKinds`/重试逻辑不动（duplicate 不参与重试）。
- `templates/components/delivery-sync-modal.html`（109 → 116 行）
  - 结果行：`item.status === 'duplicate'` 时显示 `<p class="t-meta mt-1" data-delivery-sync-duplicate-hint v-text="t('deliverySync.duplicateHint')"></p>`（非红色、无 role=alert）。
  - 汇总区：`deliverySyncDuplicateCount > 0` 时显示 `<span class="t-meta" data-delivery-sync-duplicate-count v-text="t('deliverySync.duplicateCount', { count: deliverySyncDuplicateCount })"></span>`。
- 8 个 locale（`static/locales/{de,en,es,fr,lv,pt-BR,ru,zh}.json`）：`deliverySync` 下新增 `status.duplicate`、`duplicateHint`、`duplicateCount`，各语言均有 `{{count}}` 占位符；未改/未删其他键。中文 `status.duplicate` = `请勿重复上传`、`duplicateHint` = `已存在相同内容，未重复写入。`、`duplicateCount` = `已存在相同内容：{{count}}`；英文分别为 `Do not upload again`、`The same content already exists; it was not uploaded again.`、`Already exists: {{count}}`。
- `static/js/app.modular.js` 未改：`...deliverySyncComposable` 已自动带出新 computed。
- 未改任何测试、`conftest.py`、`*.test.js`；未改 `s3.py`/`put_object` 参数；无删除逻辑。

## 实现说明 / 假设

- `duplicateCount` 占位符采用代码库既有 `{{count}}`（`static/js/i18n.js` 的 `interpolate` 只识别 `{{name}}`，相邻 `successCount`/`failedCount` 同样写法）；若写成单花括号 `{count}` 页面会原样显示，不会替换数字。各语言一致。

## 验证证据（实际执行）

1) Python 编译与 JS 语法检查：

```
$ py -3 -m py_compile src/services/delivery_docs_storage.py
PY_COMPILE_OK

$ node --check static/js/modules/composables/delivery-sync.js
NODE_CHECK_OK
```

2) 8 个 locale 解析 + 旧键不变校验（逐个与 `git HEAD` 版本递归比对；检查 3 个新键与 `{{count}}`）：

```
$ python - <<'EOF' (json.load 8 个 locale；与 git show HEAD:static/locales/<f>.json 旧键逐键比对)
en status.duplicate= 'Do not upload again' | hint= 'The same content already exists; it was not uploaded again.' | count= 'Already exists: {{count}}'
de status.duplicate= 'Nicht erneut hochladen' | hint= 'Der gleiche Inhalt existiert bereits; er wurde nicht erneut hochgeladen.' | count= 'Bereits vorhanden: {{count}}'
es status.duplicate= 'No volver a subir' | hint= 'El mismo contenido ya existe; no se volvió a subir.' | count= 'Ya existe: {{count}}'
fr status.duplicate= 'Ne pas envoyer à nouveau' | hint= "Le même contenu existe déjà ; il n'a pas été envoyé à nouveau." | count= 'Déjà présent : {{count}}'
lv status.duplicate= 'Nesūtīt vēlreiz' | hint= 'Tāds pats saturs jau pastāv; tas netika nosūtīts vēlreiz.' | count= 'Jau ir: {{count}}'
pt-BR status.duplicate= 'Não enviar novamente' | hint= 'O mesmo conteúdo já existe; não foi enviado novamente.' | count= 'Já existe: {{count}}'
ru status.duplicate= 'Не отправлять повторно' | hint= 'Такой же контент уже существует; он не был отправлен повторно.' | count= 'Уже есть: {{count}}'
zh status.duplicate= '请勿重复上传' | hint= '已存在相同内容，未重复写入。' | count= '已存在相同内容：{{count}}'
LOCALE_CHECKS_OK
```

3) 后端行为冒烟（项目 Python 环境直接加载 `src/services/delivery_docs_storage.py`，内存假客户端；覆盖首次 saved/第二次两份 unchanged 不 put/内容不同覆盖/部分 unchanged/head 抛错回落 put/无 head_object 回落/同大小不同 ETag 覆盖/非法 payload/重复文件名全 failed 不 put）：

```
Delivery document not written: recording 1, kind transcript
Delivery document not written: recording 1, kind summary
BACKEND_SMOKE_OK
```

（前两行 warning 为重复文件名用例的既有校验日志，不含 key/filename/桶名/正文。）

4) 前端 composable 冒烟（Node ESM 直接 import `static/js/modules/composables/delivery-sync.js`，mock `Vue`/`window.i18n`/`fetch`；覆盖全部 unchanged → duplicate、部分 unchanged → success、空 documents → success、重复计数、标签/样式、retry 不重发 duplicate）：

```
FRONTEND_SMOKE_OK
```

5) 现有 pytest 尝试：本机 Windows Python 环境导入 `src.utils.database` 时报 `ModuleNotFoundError: No module named 'fcntl'`（环境缺 Linux 模块，非本次改动），未能跑 pytest：

```
$ python -m pytest -q tests/test_delivery_docs_storage.py
ERROR tests/test_delivery_docs_storage.py
ModuleNotFoundError: No module named 'fcntl'
!!!!!!!!!!!!!!!!!!! Interrupted: 1 error during collection !!!!!!!!!!!!!!!!!!!!
1 error in 1.65s
```

## 待 ③ 处理的测试点

- `tests/test_delivery_docs_storage_real.py`：真实 boto3 客户端现在每份文档先发 `HEAD` 再 `PUT`。`fake_send` 目前对 HEAD 也返回 200 + `Content-Length: 0` + `ETag: "fake-etag"`（判不同后仍 PUT），捕获列表会多出 HEAD 请求，现有 `len(captured) == 2`、`request['method'] == 'PUT'` 断言会失败；需让 `fake_send` 按 method 分别响应（如 HEAD 返回 404 或按 key 返回正确长度/ETag），并建议补一条真实 boto3 的 unchanged 用例（HEAD 命中同长度+MD5 ETag 时不发 PUT）。
- `tests/delivery_sync_support.py` 的 `FakeDocsClient` 没有 `head_object` → 当前按“不存在”处理，既有用例仍走 PUT。若③给假客户端加 `head_object`（从 `self.objects` 返回 `ContentLength`/`ETag`），需同步更新 `tests/test_delivery_docs_storage.py::test_repeated_sync_overwrites_the_same_key`（当前第二次同步改了一份正文、另一份摘要未改；新行为下摘要应为 `unchanged` 且少一次 PUT、`all(status == 'saved')` 与 `len(calls) == 4` 不再成立）。
- `tests/test_delivery_docs_storage.py` 新增用例：相同内容两次同步（第二次 `unchanged`、code None、不新增 put）、内容不同覆盖 `saved`、head 抛错/不存在回落 put、部分 unchanged + 部分 saved（code None、行状态各自）、全部 unchanged 时 `write_documents` 返回 error_code None、含 failed 时仍 `delivery_sync_document_failed`。
- `static/js/modules/composables/delivery-sync.test.js`：TRANSLATIONS 增加 3 个新键；补 duplicate 行状态（全部 unchanged → duplicate；部分 unchanged/空 documents → success）、`deliverySyncDuplicateCount`、`deliverySyncStatusLabel/Class('duplicate')`、duplicate 不参与 retry 的 Vitest 用例。现有用例预期不受影响。
- locale 相关测试：确认 8 个 locale 的 `deliverySync.status.duplicate`、`deliverySync.duplicateHint`、`deliverySync.duplicateCount` 键一致且 `duplicateCount` 占位符为 `{{count}}`（见上方实现说明）。
- 若其他用例依赖“重复同步全部 saved”（如 service/routes 中复用同一 fake 的第二轮同步），按新行为调整为 unchanged。
- 前端模板新选择器：`[data-delivery-sync-duplicate-hint]`、`[data-delivery-sync-duplicate-count]`。

## open questions

- 无阻塞问题。唯一实现取舍：`duplicateCount` 占位符用代码库既有的 `{{count}}` 而非单花括号 `{count}`（`i18n.js` 只替换 `{{name}}`），已在上方说明，请队长/③确认按此口径验收。
