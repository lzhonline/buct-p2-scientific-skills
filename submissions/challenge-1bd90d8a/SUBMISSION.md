# SUBMISSION — 科研数据图表生成与编辑 Skill

## 好任务

科研图最常见的失败不是"画不出来"，而是"画得像但不准"：柱高与源表对不上、图例与系列错配、坐标轴单位写错、导出后文字转曲无法再改、改图后与原始来源失联。本题要求交付一张能进论文/报告、且每个图元都能回溯到源数据的可编辑图稿。

## 好作品

`figtool.py` 把绘图拆成四段可核验的动作：

- **生成**：`plot` 从 CSV + `spec.json` 生成 `bar`/`line`/`scatter`/`box`/`heatmap`，输出 SVG（文字保留 `<text>`）、PNG、PDF，并写 `manifest.json`——记录源文件、1-based 物理行号、列、数值、误差线与样本量。柱状图支持 mean/median/sum/min/max/count，多系列柱并排显示，line/scatter 支持双对数轴且拒绝静默丢弃非正坐标。
- **校验**：`validate` 用源 CSV 按声明聚合方式重算数值/误差线，核对完整 x 分组源行、n 与热图单元格；同时检查标题、轴文字和各图型实际应有的图例或列标签。导出件须真实存在、非空，PNG/PDF 还检查文件头。
- **改图**：`edit-svg` 在原始 SVG 的 DOM 上执行 `set_text` / `replace_text_all` / `set_attr` / `set_style` / `remove`，逐条记录 applied 次数与实例前后值；跨 `<tspan>` 替换保留节点、id、style 和位置属性，`--manifest` 同步标题、轴文字、系列名与编辑历史。
- **导出**：`export` 用 cairosvg/rsvg-convert/inkscape/ImageMagick 分别生成真实 PNG/PDF；不可用时诚实报告，SVG 仍可交付。改图后 `formats.svg` 指向 edited SVG，旧导出件置空、旧校验标为过期；只有重新导出并针对 edited SVG 校验后，才把最新报告写回 manifest。

适用条件：表格驱动的数据图表与对既有 SVG 的保留结构改图；机制示意图、统计方法正确性不在本 Skill 范围。`finalize_result.py` 负责把产物按 `output_contract` 组装为 `result.json` 并校验。

## 好效果

本地 `--self-test` 使用合成数据覆盖：3 组 × 4 重复的均值 ± SD 柱图与真实 SVG/PNG/PDF，双系列中位数 ± SE 分组柱及 log y，跨 `<tspan>` 文字替换的属性和 manifest 同步，自定义标签箱线图、热图逐格重算/篡改检测，以及缺失导出件检测。仓库级 `tests/audit_figtool.py` 另外覆盖双系列双对数折线、空白行物理行号、全缺失热图 `null` 单元格与聚合源行篡改检测。**这些均非正式案例；平台结果需由官方运行产生，本提交不预填任何分数。**
