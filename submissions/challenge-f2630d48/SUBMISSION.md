# SUBMISSION — G04 文字修正与中英双语排版

## 好任务

科研图改字不是普通翻译题：数字、上下标、单位、显著性符号和科学限定语都不能丢；长英文标签容易重叠，整图重绘又可能改变数据曲线与非目标内容。任务要求准确使用给定替换/对照表，只交付要求语言版本，并把排版和非目标保留纳入同一验收过程。

## 好作品

`labelcheck.py plan` 只从 case/task 的显式表格构造计划，不自行翻译；`verify` 对真实输出观察做精确字符串比较，并检查缺失、多余、重复、语言漂移及布局记录。位图必须提供源/输出与目标矩形，实测蒙版外 RGBA 像素差分；真实 SVG 必须提供源/输出和 `target_element_map`，将计划标签精确绑定 edited SVG text/tspan，从真实 DOM 取可见文字和 `xml:lang/lang`，使伪造 observed.labels 无法覆盖 SVG 错误。旧 target_element_ids/labels 保留兼容，但缺 map 会明确标记 unverified 并失败；隐藏、缺失、重复和双字段不一致均拒绝，inline style 按 CSS 优先级覆盖 presentation attribute。完整可解析 `data-bbox`/`bbox` 自动派生 `source=svg_data_bbox` 的框并驱动重叠检测，还必须用目标或父 text 的真实 x/y 验证锚点在框内，同位置锚点即使配分离假框也失败；无法解析锚点明确失败，不伪装成 renderer computed。Skill 要求实际调用图像编辑模型，位图局部编辑、SVG 优先 DOM，长标签靠换行/位置/留白适配而不是删词。工具不伪造 OCR，也不把静态审计冒充完整视觉或科学真实性证明。

## 好效果

本地 `--self-test` 已用真实合成 SVG 源/输出通过 map/data-bbox/锚点有效案例，并检出缺 map、数字间空白变化、缺失映射、错误语言、多余标签、缺布局字段、非目标改变、inline 隐藏、锚点越界/缺失/非法/重复等 12 类失败。仓库级 `python -B tests/audit_buct_figures.py` 共 22 项测试通过；本包覆盖中英计划原样复制、非法计划标签、位图蒙版内修改通过与蒙版外变化拒绝、全画布蒙版/过大容差拒绝、SVG 缺 map 即使完美 observed.labels 也明确 unverified/failed、真实 DOM 文字/语言、inline style 与 presentation attribute 双向优先级、隐藏/重复/缺失目标、非零 viewBox 原点及标签框重叠/边界/字号；另有两个同 x/y 但 bbox 分离的直接 text 与 tspan/父 text 对抗回归，以及锚点越界和无法解析拒绝。未运行正式图稿、未调用 OCR 或翻译服务、未声称取得平台视觉效果分数。
