# CP3 修复清单（bailian-funasr）

review_base: 2b6ac05b1ea0f74d50b446b4838b60cfb1ea8358
review_axis: logic
disposition: all_waived
reason: 两轴初审均未发现代码逻辑缺陷（逻辑轴 1 high + 1 medium、业务轴 1 low，全部为「修改文件超过 dev-flow 全局代码约束 500 行且无豁免记录」的存量/口径问题）。用户在 CP3 明确裁定两项均豁免（2026-12-24「豁免吧」），不改代码、不拆文件，故无实际代码/测试改动，走全豁免零修复结案，不派 cp3_verify 与复审。

| # | 来源 | 出自轴 | severity | 涉及文件 | 修复类型 | fix_owner | 豁免/waiver |
|---|---|---|---|---|---|---|---|
| F1 | finding | logic | high | src/services/transcription/connectors/alibaba_funasr.py | behavior | none | waived_by_user: 用户 CP3 明确要求豁免；该文件改动前即 702 行，本轮仅 +3 行（轮询独立 headers），不新增控制流，本轮不扩大范围拆分；豁免记录已补写进 01-spec「改动方案」并记 history |
| F2 | finding | logic | medium | tests/test_cov_storage_s3.py | test_double | none | waived_by_user: 用户 CP3 明确要求豁免；测试文件由 684 增至 823 行（新增 AC-2 presign 用例覆盖 5 种形态），不适用/不执行 500 行拆分，本轮不拆文件 |
| F3 | finding | spec | low | src/services/transcription/connectors/alibaba_funasr.py | behavior | none | waived_by_user: 同逻辑轴 F1（同一处行数超限）；用户 CP3 明确要求豁免 |

## 备注

- 业务轴 open_questions：
  1. alibaba_funasr.py 705 行豁免/拆分 → 用户选豁免（写入 01-spec「改动方案」+ 本表 F1/F3 + history）。
  2. 测试文件是否适用 500 行约束 → 用户本次豁免 `tests/test_cov_storage_s3.py`；后续票是否统一口径待用户另行决定（本轮不新建 CONSTRAINTS.md，不放松全局约束）。
  3. AC-2 去掉 OSS `ResponseContentType` 后，`/audio/<id>` 302 的 Content-Type 取对象上传时存储的 ContentType、不再经 `served_media_mime()` 纠偏（历史 `text/html` 对象不再被纠偏）→ 非修复项，记为 183 部署后 E2E 观察项（含 id=3 播放响应头）。
- defense_audit（逻辑轴）：`{"status":"none","entries":[]}` —— 无 `double_only` / `unverified` 待闭环项。
- 本次零实际代码/测试改动：按 checkpoints.md「零修复/全豁免出口」，不派 `cp3_verify` / ④复审，直接 phase=done；history 记「CP3 全豁免结案（零实际代码改动）」。
