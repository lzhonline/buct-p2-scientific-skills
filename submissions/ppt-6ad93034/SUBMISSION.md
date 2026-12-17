# SUBMISSION — 指令约束的学术 PPT 生成与编辑（ppt-6ad93034）

## 好任务

真实学术汇报不是一次生成后结束，而是“改这一页结论”“替换第二组数据”“保留其余页面”“撤销上一轮”的连续协作。常见失败是局部指令触发整册重建、图表外观更新但内嵌数据未变，以及没有 before/after 记录导致无法判断或撤销意外修改。本题要求把编辑约束到明确对象，并让每轮变化可核对、可恢复。

## 好作品

- 以 slide id + shape/placeholder/chart 标识建立 inventory，把自然语言转为 scoped operation 和 expected_diff。
- 每轮保存 before/after 快照、plan、operation、actual diff、evidence map 和 audit；未授权变化回到 before 重做。
- 图表更新核对原生 chart 的 workbook/sheet/range、系列公式、缓存和图例，不只改标题或贴图。`native_chart_checks` 用 OOXML 与 openpyxl 逐单元格比较缓存和真实内嵌 workbook，缺 openpyxl 明确 `unexecuted`；无图表为 `informational`。数据定位进入 sources，无法保留可编辑性时明确降级。
- `meta.version`、parent_version 和 change_records 串起版本历史；回退从真实快照生成新版本，不抹除失败记录。
- 新增 `evidence_map.py` 检查稳定 ID、claim、来源定位、文件/图片、notes 复读、版本和页数；保留 `build/adapt → audit → render` 与诚实 partial。

## 好效果

最终可说明每条指令在哪一轮、哪个页面/形状上完成，提供前后文本或数据范围及哈希，能指出未发生变化的对象，并可用快照精确回退。证据地图和 deck 审计分别覆盖计划来源与实际页面漂移，真实渲染可用时再覆盖视觉结果。

`render` 只有在 PDF、逐页 PNG 和带页码/真实尺寸的 `contact_sheet.png` 均生成时才记 `success`，并写 `render.json`；audit 对可获得页图检查 `blank_page`/`edge_ink`，没有渲染则明确 `unexecuted`。回归测试以合成有效/无效计划直接加载三包 evidence_map，并检查 CLI 与共享脚本哈希；另用 python-pptx 生成 chart+workbook，验证正常通过、缓存/workbook 篡改失败及无图表不失败，用 mock PNG 覆盖接触表而不依赖 LibreOffice。测试不构造正式案例成绩，也不把 `all_pass` 解释为科学内容或视觉已自动验证。未完成的编辑项必须留在 remaining_operations/uncertainty，状态保持 partial。
