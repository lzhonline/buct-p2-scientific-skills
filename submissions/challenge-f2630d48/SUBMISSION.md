# SUBMISSION — G04 文字修正与中英双语排版

## 好任务

科研图改字不是普通翻译题：数字、上下标、单位、显著性符号和科学限定语都不能丢；长英文标签容易重叠，整图重绘又可能改变数据曲线与非目标内容。任务要求准确使用给定替换/对照表，只交付要求语言版本，并把排版和非目标保留纳入同一验收过程。

## 好作品

`labelcheck.py plan` 只从 case/task 的显式表格构造计划，不自行翻译；`verify` 对真实输出观察做精确字符串比较，并检查缺失、多余、重复、语言漂移及布局记录。位图必须提供源/输出与目标矩形，实测蒙版外 RGBA 像素差分；真实 SVG 必须提供源/输出和 `target_element_map`，将计划标签精确绑定 edited SVG text/tspan，从真实 DOM 取可见文字和 `xml:lang/lang`，使伪造 observed.labels 无法覆盖 SVG 错误。旧 target_element_ids/labels 保留兼容，但缺 map 会明确标记 unverified 并失败；隐藏、缺失、重复和双字段不一致均拒绝；静态显隐/字体解析支持 inline、简单 tag/.class/#id、逗号、specificity、源码顺序、!important 与祖先隐藏，复杂选择器仍需真实渲染。

`measure-svg --svg --plan/--map --out [--browser]` 自动探测 Chrome/Edge/Chromium（含 Windows 常见路径），将不可信 SVG 重建为目标文字安全 DOM，移除 script/foreignObject/on*、image/href/src、外部 CSS url/@import 与无关节点；严格 CSP、浏览器网络锁定的临时 HTML/headless dump-dom 执行 `getBoundingClientRect/getBBox/getComputedStyle`，不使用 allow-file-access-from-files。输出真实 renderer boxes、canvas、浏览器元数据、source SHA-256、computed 字号及 sanitization/CSP 证据；源只读、临时目录清理，无浏览器/失败非零。mapped SVG 的 `verify` 总是重新调用真实 `measure_svg_text` 测量当前 SVG/map，报告 `executed_by_verify=true`；已有 renderer JSON 仅作浏览器提示，所有提交框/data-bbox 仅 informational，不能覆盖新框或兜底。缺浏览器、伪造路径、执行失败均拒绝。Skill 要求实际图像编辑和视觉核对，不伪造 OCR、翻译或科学真实性证明。

## 好效果

本地 `--self-test` 以合成 SVG 和 mock 执行器通过 map/DOM、inline 优先级、verify 重测量与提交框 informational 案例，并检出缺 map、精确文字/语言变化、缺失映射、多余标签、缺布局、非目标改变、inline 隐藏和强制浏览器执行失败。仓库级 `python -B tests/audit_buct_figures.py` 当前 **33 项测试通过**；本包另覆盖安全 DOM/CSP/flags、恶意 script/foreignObject/on*/外部与本地资源移除、mock 浏览器 dump-dom、临时目录清理、源只读、当前 SVG 改变后重测量、无浏览器/伪造路径/执行失败拒绝，以及手写正确 hash/map/canvas/分离框不能替代执行、简单 CSS 逗号/specificity/!important/祖先隐藏。

本机存在 Edge，2026-12-17 使用 `C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe` 对临时合成 SVG 真实执行 measure-svg，并由 verify 再次真实测量当前 SVG/map，审计 `executed_by_verify=true`。`python -B tests/harness_smoke.py` 的 **10 个隔离包流程均通过**；G04 额外以 loopback HTTP 记录器执行恶意 SVG 红队，onload fetch、外部 image、CSS 资源请求均为 **0**，本地 file image 与主动内容被移除，同时两个文字目标得到正尺寸真实框。未运行正式图稿、未调用 OCR 或翻译服务、未声称取得平台视觉效果分数。
