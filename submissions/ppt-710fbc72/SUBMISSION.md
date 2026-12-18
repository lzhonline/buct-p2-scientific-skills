# SUBMISSION — 学术 PPT 模板与格式适配（ppt-710fbc72）

## 好任务

学术 PPT 套模板常见“看起来接近、实际不可维护”：母版被背景截图替代，标题不再是标题占位符，各页字体和颜色靠手工覆盖，图片被拉伸，文字在编辑器和导出 PDF 中呈现不同。单页检查还会漏掉全册页脚、图注和 layout 跳变。本题要求保留真实继承，并对整套 deck 做一致性与导出验收。

## 好作品

- `inspect` 盘点真实 master/layout/theme/placeholder，以 slide id 建立 layout_map 和全册格式 inventory；指定 layout 不存在时拒绝静默替换。
- `build/adapt` 保留模板继承或起始稿对象，标题/正文继续可编辑；直接字体/颜色覆盖必须记录。
- 全册检查同类 layout、字体字号、主题色、页脚/logo、图注和来源位置；图片按源像素等比放置，溢出用对象模型初筛、真实渲染复核。
- `evidence_map.py` 统一检查页级定位、图片、版本和页数，并验证真实 source content：TXT/MD/JSON 直读，PDF 用 pdftotext 分页，核对 evidence_quote、显式 claim_quote、expected_numbers 数值 token 和 figure/table。数字仅接受无逗号或合法千分位分组（可带符号/小数/指数），非法期望报 `invalid_number_syntax`，非法来源 token 不拆成子串；错页/缺引文/缺数字/不支持来源分别报告，缺工具为 unexecuted。
- 锚点全过仅为 `anchors_verified`；完整规范化 claim 出现在同页 quote/claim_quote 才为 `textually_supported`。paraphrase 或数字相关但未证明文字包含为 `anchors_verified_semantics_unverified`，部分来源文字支持为 `partially_textually_supported`，其余为 unsupported/unverified；required 严格门控 all_pass。improves 对 did not improve 报 `negation_mismatch`。
- 报告和每页显式 `semantic_entailment=unverified`，文本包含不证明语义或科学真实性。旧 fixture 只保留 legacy_structure_only 警告。可选 narrative_checks 检查五类显式页面映射与重复 notes，无证据为 partial，避免格式适配时丢掉证据。
- 保留 `audit → render → audit` 的边界：静态风险不冒充排版测量；`native_chart_checks` 核对 chart 公式、缓存和内嵌 workbook，openpyxl 缺失明确 `unexecuted`，无图表 informational。
- 真实 render 生成带页码、等比缩略图和真实尺寸记录的 `contact_sheet.png` 与 `render.json`；最终 audit 增加 `blank_page`/`edge_ink`，无 LibreOffice/Pillow 不伪造预览，状态明确 `failed`/`partial`。

## 好效果

交付 deck 的页面仍使用模板真实 master/layout/placeholder，后续在 PowerPoint 中可编辑；格式报告能说明哪些属性继承、哪些是白名单覆盖、哪些字体发生回退。全册图片比例、页脚与文本框经静态检查，工具可用时再经 PDF/PNG 逐页视觉验收。

合成回归 `tests/audit_buct_ppt.py` 共 **22 个测试方法**，覆盖三包有效/无效计划、CLI、TXT/MD/JSON 内容、严格同页 claim 文本支持、claim_quote、negation_mismatch、千分位与非法数字、Matplotlib 真实两页 PDF+pdftotext 的正确/错页/错数字/缺引文、缺失工具 mock、required/legacy 和叙事检查，并强制三份 evidence_map byte-identical；python-pptx chart+workbook 与 mock PNG 测试继续独立运行。不伪造正式案例或视觉成绩。文本锚点通过仅证明文本支持，不能证明科学真实性或完整语义，也不能证明母版继承或渲染正确；这些验证在各自报告中单独呈现。
