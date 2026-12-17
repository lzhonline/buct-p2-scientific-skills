# SUBMISSION — 学术 PPT 模板与格式适配（ppt-710fbc72）

## 好任务

学术 PPT 套模板常见“看起来接近、实际不可维护”：母版被背景截图替代，标题不再是标题占位符，各页字体和颜色靠手工覆盖，图片被拉伸，文字在编辑器和导出 PDF 中呈现不同。单页检查还会漏掉全册页脚、图注和 layout 跳变。本题要求保留真实继承，并对整套 deck 做一致性与导出验收。

## 好作品

- `inspect` 盘点真实 master/layout/theme/placeholder，以 slide id 建立 layout_map 和全册格式 inventory；指定 layout 不存在时拒绝静默替换。
- `build/adapt` 保留模板继承或起始稿对象，标题/正文继续可编辑；直接字体/颜色覆盖必须记录。
- 全册检查同类 layout、字体字号、主题色、页脚/logo、图注和来源位置；图片按源像素等比放置，溢出用对象模型初筛、真实渲染复核。
- 新增 `evidence_map.py` 统一检查页级 claim/source 定位、图片路径与图号、版本、讲稿复读和页数，避免格式适配时丢掉证据。
- 保留 `audit → render → audit` 的边界：静态风险不冒充排版测量；`native_chart_checks` 核对 chart 公式、缓存和内嵌 workbook，openpyxl 缺失明确 `unexecuted`，无图表 informational。
- 真实 render 生成带页码、等比缩略图和真实尺寸记录的 `contact_sheet.png` 与 `render.json`；最终 audit 增加 `blank_page`/`edge_ink`，无 LibreOffice/Pillow 不伪造预览，状态明确 `failed`/`partial`。

## 好效果

交付 deck 的页面仍使用模板真实 master/layout/placeholder，后续在 PowerPoint 中可编辑；格式报告能说明哪些属性继承、哪些是白名单覆盖、哪些字体发生回退。全册图片比例、页脚与文本框经静态检查，工具可用时再经 PDF/PNG 逐页视觉验收。

合成回归覆盖三包证据验证器的有效/无效计划、CLI 与共享脚本哈希一致性；python-pptx chart+workbook fixture 验证正常通过与缓存/workbook 篡改失败，mock PNG 验证接触表及图像指标而不依赖 LibreOffice。不伪造正式案例或视觉成绩。`all_pass` 仅指证据计划结构通过，不能证明科学内容、母版继承或渲染正确；这些验证在各自报告中单独呈现。
