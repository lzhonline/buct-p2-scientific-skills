# SUBMISSION — 论文主线重构学术 PPT（ppt-c7b80f0d）

## 好任务

论文的章节顺序服务于完整记录，口头汇报的顺序服务于有限时间内建立可信论证。直接摘要搬运常出现三类失败：结果页没有明确主张；主张与图表脱节，无法回到原文；讲稿把页面再读一遍。更危险的是把生成的机制图放进结果叙事，使听众误认为它是实验数据。本题要求按听众和时长重构论文主线，并让每一页的证据定位与素材性质可检查。

## 好作品

本包保留成熟的 `slide plan → build/adapt → audit → render` 工具链，并新增计划级 `evidence_map.py`：

- 先建立论文索引与 storyline，再写每页稳定 ID、单一 claim、sources 和口头转场。
- `evidence_map.py validate` 保留空/重复定位、源文件和图片存在性、图号来源、示意图标签、讲稿复读、版本与页数检查，并真实读取 TXT/MD/JSON 或用 `pdftotext` 分页读取 PDF，核对 `evidence_quote`、显式 `claim_quote`、数值 token、`expected_numbers`、figure/table 和页码。数字仅接受无逗号或合法千分位分组（可带符号/小数/指数），非法期望报 `invalid_number_syntax`，非法来源 token 不拆成子串；错误区分错页、缺引文、缺数字与不支持来源，pdftotext 缺失明确 `unexecuted`。
- 锚点全过仅为 `anchors_verified`；完整规范化 claim 出现在同页 quote/claim_quote 才为 `textually_supported`。paraphrase 或数字相关但未证明文字包含为 `anchors_verified_semantics_unverified`，部分来源文字支持为 `partially_textually_supported`，其余为 unsupported/unverified；required 严格门控 `all_pass`。improves 对 did not improve 报 `negation_mismatch`。
- 报告和每页显式 `semantic_entailment=unverified`，文字包含不证明语义或科学真实性。旧合成计划仅以 `legacy_structure_only`+warning 兼容。可选 `narrative_checks` 要求五类论证页面的显式映射并检查重复备注，无内容证据为 `partial`。
- 论文原图、数据重绘图、示意图分别标注 origin/caption；缺原图或数据时保留限制，不制造实验结果。
- `slidetool` 继续负责模板生成/原位改编、实际 deck 与 plan 漂移、图片哈希、备注近似复读及静态溢出检查；`native_chart_checks` 逐系列核对 chart 公式、缓存和真实内嵌 workbook，openpyxl 缺失明确 `unexecuted`。
- 真实渲染输出带页码/真实尺寸的 `contact_sheet.png` 和 `render.json`，audit 可对对应 PNG 增加 `blank_page`/`edge_ink`；无渲染不冒充通过，工具或 Pillow 缺失时诚实 `failed`/`partial`。
- `finalize_result --init` 保证中断时仍有契约形状的 partial；文本锚点通过只表示来源文本支持，`scientific_content_verified` 永远为 false，绝不写成“科学结论已证实”。

## 好效果

可交付物包括可编辑 PPTX、逐页 `evidence_map.json`、deck 一致性 `audit.json`、真实可用时的 PDF/PNG 预览及契约化 `result.json`。评审能从任一结论页回到论文页码/章节/图表，能区分实验结果与解释性示意，也能看到未解决的证据和渲染限制。

开发验证只使用合成计划和临时素材，不读取或预填正式案例答案。`tests/audit_buct_ppt.py` 现有 **22 个 unittest 测试方法**，对三包分别覆盖结构/CLI、TXT/MD/JSON 直读、严格同页 claim 文本支持、claim_quote、negation_mismatch、千分位与非法数字、legacy/required 门控、叙事映射/重复 notes，以及 pdftotext 缺失 mock 的 unverified/unexecuted；真实 PDF 测试由 Matplotlib 生成两页 PDF 并调用环境 pdftotext，覆盖正确锚点、错页、错数字和缺引文，不手写假 PDF 文本。三份 evidence_map 做 SHA-256 等价检查，另验证继承脚本哈希未漂移。`tests/audit_slidetool.py` 继续用 python-pptx 和 mock PNG 测图表/渲染边界。与基础 Agent 的效果比较须由平台固定案例产生，本提交不声称平台分数、完整语义蕴含或科学正确性自动通过。
