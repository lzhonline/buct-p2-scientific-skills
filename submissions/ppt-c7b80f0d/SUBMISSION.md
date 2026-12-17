# SUBMISSION — 论文主线重构学术 PPT（ppt-c7b80f0d）

## 好任务

论文的章节顺序服务于完整记录，口头汇报的顺序服务于有限时间内建立可信论证。直接摘要搬运常出现三类失败：结果页没有明确主张；主张与图表脱节，无法回到原文；讲稿把页面再读一遍。更危险的是把生成的机制图放进结果叙事，使听众误认为它是实验数据。本题要求按听众和时长重构论文主线，并让每一页的证据定位与素材性质可检查。

## 好作品

本包保留成熟的 `slide plan → build/adapt → audit → render` 工具链，并新增计划级 `evidence_map.py`：

- 先建立论文索引与 storyline，再写每页稳定 ID、单一 claim、sources 和口头转场。
- `evidence_map.py validate` 检查空/重复定位、定位类型、源文件和图片存在性、图号来源、示意图标签、讲稿完全复读、版本与页数上限，输出逐页证据地图。
- 论文原图、数据重绘图、示意图分别标注 origin/caption；缺原图或数据时保留限制，不制造实验结果。
- `slidetool` 继续负责模板生成/原位改编、实际 deck 与 plan 漂移、图片哈希、备注近似复读及静态溢出检查；`native_chart_checks` 逐系列核对 chart 公式、缓存和真实内嵌 workbook，openpyxl 缺失明确 `unexecuted`。
- 真实渲染输出带页码/真实尺寸的 `contact_sheet.png` 和 `render.json`，audit 可对对应 PNG 增加 `blank_page`/`edge_ink`；无渲染不冒充通过，工具或 Pillow 缺失时诚实 `failed`/`partial`。
- `finalize_result --init` 保证中断时仍有契约形状的 partial；结构检查通过绝不写成“科学内容已证实”。

## 好效果

可交付物包括可编辑 PPTX、逐页 `evidence_map.json`、deck 一致性 `audit.json`、真实可用时的 PDF/PNG 预览及契约化 `result.json`。评审能从任一结论页回到论文页码/章节/图表，能区分实验结果与解释性示意，也能看到未解决的证据和渲染限制。

开发验证只使用合成计划和临时素材，不读取或预填正式案例答案；三包证据脚本由 `tests/audit_buct_ppt.py` 做有效/无效计划和 CLI 回归，另验证继承脚本哈希未漂移。`tests/audit_slidetool.py` 用 python-pptx 生成含 chart+workbook 的有效 PPTX，验证缓存/workbook 篡改失败、无图表 informational，并用 mock PNG 测接触表和图像指标，不依赖 LibreOffice。与基础 Agent 的效果比较须由平台固定案例产生，本提交不声称平台分数或科学正确性自动通过。
