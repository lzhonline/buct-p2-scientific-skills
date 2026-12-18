# SUBMISSION — 指令约束的学术 PPT 生成与编辑（ppt-6ad93034）

## 好任务

真实学术汇报不是一次生成后结束，而是“改这一页结论”“替换第二组数据”“保留其余页面”“撤销上一轮”的连续协作。常见失败是局部指令触发整册重建、图表外观更新但内嵌数据未变，以及没有 before/after 记录导致无法判断或撤销意外修改。本题要求把编辑约束到明确对象，并让每轮变化可核对、可恢复。

## 好作品

- 以 slide id + shape/placeholder/chart 标识建立 inventory，把自然语言转为 scoped operation 和 expected_diff。
- 每轮保存 before/after 快照、plan、operation、actual diff、evidence map 和 audit；未授权变化回到 before 重做。
- 图表更新核对原生 chart 的 workbook/sheet/range、系列公式、缓存和图例，不只改标题或贴图。`native_chart_checks` 用 OOXML 与 openpyxl 逐单元格比较缓存和真实内嵌 workbook，缺 openpyxl 明确 `unexecuted`；无图表为 `informational`。数据定位进入 sources，无法保留可编辑性时明确降级。
- `meta.version`、parent_version 和 change_records 串起版本历史；回退从真实快照生成新版本，不抹除失败记录。
- `evidence_map.py` 除稳定 ID、路径、版本和页数外，还核对 source 的 `page`/`evidence_quote`/显式 `claim_quote`/`expected_numbers`/figure/table：TXT/MD/JSON 直读，PDF 用 pdftotext 分页；错页、缺引文、缺数字和不支持来源分别报告。数字仅接受无逗号或合法千分位分组（可带符号/小数/指数），非法期望报 `invalid_number_syntax`，非法来源千分位不拆成子串；工具缺失为 `unexecuted`，旧合成 fixture 仅标 `legacy_structure_only`。
- 锚点全过仅为 `anchors_verified`；完整规范化 claim 出现在同页 quote/claim_quote 才为 `textually_supported`。paraphrase 或数字相关但未证明文字包含为 `anchors_verified_semantics_unverified`，部分来源文字支持为 `partially_textually_supported`，其余为 unsupported/unverified；required 严格门控 `all_pass`。improves 对 did not improve 报 `negation_mismatch`。
- 每页及报告显式 `semantic_entailment=unverified`；文字包含不证明语义或科学真实性。可选 `narrative_checks` 显式检查 problem/method/results/limitations/conclusion 页映射与重复 notes，无证据为 partial。保留 `build/adapt → audit → render` 与诚实 partial。

## 好效果

最终可说明每条指令在哪一轮、哪个页面/形状上完成，提供前后文本或数据范围及哈希，能指出未发生变化的对象，并可用快照精确回退。证据地图和 deck 审计分别覆盖计划来源与实际页面漂移，真实渲染可用时再覆盖视觉结果。

`render` 只有在 PDF、逐页 PNG 和带页码/真实尺寸的 `contact_sheet.png` 均生成时才记 `success`，并写 `render.json`；audit 对可获得页图检查 `blank_page`/`edge_ink`，没有渲染则明确 `unexecuted`。`tests/audit_buct_ppt.py` 有 **22 个测试方法**，包括三包 CLI/结构、TXT/MD/JSON 内容、严格同页 claim 文本支持、claim_quote、negation_mismatch、千分位与非法数字、Matplotlib 真实两页 PDF+pdftotext 的正确/错页/错数字/缺引文、提取器缺失 mock、required/legacy 和叙事检查；另做三包脚本 byte-identity。python-pptx chart+workbook 与 mock PNG 测试仍不依赖 LibreOffice。测试不构造正式案例成绩；文本支持不证明科学真实性或完整语义，也不证明视觉通过。未完成的编辑项必须留在 remaining_operations/uncertainty，状态保持 partial。
