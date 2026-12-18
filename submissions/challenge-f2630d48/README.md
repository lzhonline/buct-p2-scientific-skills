# G04 科研图文字修正与中英双语排版 Skill

提交包：`challenge-f2630d48`。提供“显式文字表 → 精确计划 → 真实局部编辑 → Agent 逐标签观察 → 严格审计”的可复核链路；真实 SVG 交付必须提供 `target_element_map`，直接从真实编辑 DOM 提取文字与语言，防止观察记录伪造覆盖。

## 文件与依赖

```text
challenge-f2630d48/
├── SKILL.md / README.md / SUBMISSION.md
├── examples/minimal_example.md
└── scripts/
    ├── labelcheck.py
    ├── verify_contract.py
    └── finalize_result.py
```

`labelcheck.py` 的 SVG 路径仅需 Python ≥3.9 标准库；位图蒙版外差分需要 Pillow。`measure-svg` 可调用本机 Chrome/Edge/Chromium（自动探测 PATH 和 Windows 常见安装路径，也可显式 `--browser`），不需要第三方 Python 浏览器包；无浏览器或执行失败会非零退出并明确 `unexecuted/failed`，不生成伪框。实际图像编辑模型、SVG DOM 工具和其他渲染器由环境提供；包内没有模型密钥、OCR 引擎、预制正式图稿或翻译答案。

## CLI

```bash
python scripts/labelcheck.py plan --case /input --out /app/work/label_plan.json
python scripts/labelcheck.py measure-svg --svg /app/output/figure-en.svg \
  --plan /app/work/measurement_plan.json --out /app/work/renderer_measurement.json
# 也可用 --map /app/work/target_element_map.json 替代 --plan；--browser 可指定浏览器。
python scripts/labelcheck.py verify --plan /app/work/label_plan.json \
  --observed /app/work/label_observed.json --out /app/output/label_audit.json
python scripts/labelcheck.py --self-test
```

- `plan` 从 case/task 的显式替换表、中英对照和目标语言复制文字；不调用翻译。支持的常见集合名包括 `replacements`、`replacement_table`、`label_replacements`、`text_replacements`、`corrections`、`bilingual_labels`、`translations`、`zh_en`、`en_zh`。
- task.md 可含 JSON 代码块或有明确“原文/修正后/中文/英文”等表头的 Markdown 表。普通自由文本不会被猜成翻译表。
- 目标语言识别 `target_language(s)`、`output_language(s)`，或任务中明确“目标语言：…”行；规范值为 `zh`、`en`，双语为两个目标。缺少语言或标签表会拒绝生成计划。
- `verify` 输出 `label_audit.json`，含 `pass`、`checks`、`errors`；所有检查通过退出 0，否则仍写文件并退出 1。
- `measure-svg` 的 `--plan` 须含 `target_element_map`（或每标签显式 `element_id`/`target_element_id`）；`--map` 接受含该字段的对象或直接 `{plan_id: svg_element_id}`。源 SVG 只读，临时 HTML 和浏览器 profile 自动清理；成功才写 `renderer_computed=true` 的真实测量，失败非零。

## observed 记录要求

每个计划标签按 id 对照 `text` 和 `language`。比较是完全精确的，保留数字、符号、大小写、空白、上下标、单位和科学限定语。以下字段不可省略：

- `reviewed_output` 和 `observation_method: agent_visual_review`；
- `extra_labels: []`、`unrequested_languages: []`；
- `layout.line_breaks`、`layout.overlap`、`layout.occlusion`、`layout.non_target_changes`，每项 `checked: true` 且 `issues: []` 才表示无未决问题；
- **真实产物证据二选一**：位图提供 `source_image`、`edited_image`、`target_regions`（像素矩形，可选 `tolerance`）；SVG 提供 `source_svg`、`edited_svg` 和必需的 `target_element_map`，旧 `target_element_ids` 可同时保留但不能替代 map。两组不能混用，缺少真实文件、缺 map 或只写观察声明均失败；
- 可选 `renderer_measurement` 为 measure-svg 输出的 JSON 路径或内联对象，**仅作为浏览器路径/配置提示**；相对路径以 observed JSON 所在目录解析。`verify` 必须自己重新测量当前 SVG/map，只有新生成框用于边界、重叠和 `min_font_size`（默认 6）审计。提交的 renderer boxes、`data-bbox/bbox` 和 Agent `label_boxes` 均为 informational，不能覆盖新测量，也不能在浏览器不存在、路径伪造或执行失败时兜底通过。

### SVG target_element_map（真实 SVG 必需，优先真实 DOM）

`target_element_map` 是 `{plan_label_id: edited_svg_text_or_tspan_id}` 对象，必须恰好覆盖计划中的每个标签 id，目标元素 id 不得重复。真实 SVG 未提供 map 时，`svg_target_element_map_required` 明确失败，`label_text_source=unverified_missing_target_element_map`；旧 `target_element_ids + observed.labels` 仅保留字段兼容和位图观察路径，不能退回观察值而判 SVG 通过。同时提供 map 和 `target_element_ids` 时，两者必须是同一组唯一元素 id（顺序无关），不一致、缺失键、多余键、重复 id、非 text/tspan 或嵌套目标均失败。

提供 map 后，`verify` 从 `edited_svg` 的真实 DOM 逐计划标签读取 `itertext()` 和 direct/inherited `xml:lang`/`lang`，与 `expected`、`language` 精确比较。`observed.labels` 可继续留作 Agent 视觉记录，但不参与取值，也不能把 SVG 实际错误文字或错误语言覆盖成通过。目标文字为空/被 `display:none`、`visibility:hidden`、零透明度或零字号等显式声明隐藏，以及 edited SVG 中目标 id 缺失或重复，均失败；语言必须来自真实 DOM，不能只靠观察 JSON 声称。显隐、`font-size` 和记录的 `font-family` 支持 `<style>` 简单 tag/.class/#id、逗号、specificity、源码顺序和 `!important`；inline 覆盖普通 class/属性，重要规则按重要性优先，祖先 display:none/opacity:0 隐藏后代，继承采用最近有效声明。**这只是有限静态 CSS 解析，不是完整浏览器引擎**，复杂选择器/at-rule 需真实渲染复核。

### 真实浏览器 renderer_measurement

`measure-svg` 将源 SVG 视为不可信输入：先 XML 解析并**重建仅含目标 text/tspan 及必要祖先的安全 DOM**，删除 script/foreignObject、事件 `on*`、image/href/src、外部 CSS `url()`/`@import` 及无关图形，绝不把整个源 SVG 未过滤塞进 `innerHTML`。临时 HTML 使用严格 CSP（`default-src 'none'`，connect/img/font/media/object 均 none，script 仅我们 inline 的 SHA-256），浏览器启用 `disable-background-networking`、`host-resolver-rules=MAP * ~NOTFOUND` 等，且没有 `allow-file-access-from-files`。随后 headless DOM 转储对 map text/tspan 调用 `getBoundingClientRect()`、`getBBox()` 和 `getComputedStyle()`。输出真实框、原始 bbox/client rect、computed 字号/字体、canvas、浏览器元数据、source SHA-256 和 sanitization/CSP 证据。主框通过 root `getScreenCTM().inverse()` 转为 SVG user units，支持变换和非零 viewBox。没有浏览器、超时/非零退出、目标缺失/重复/非文字或空框均失败；`unexecuted/failed` 均不声称成功。

`verify` 在 mapped SVG 模式下**总是自行调用真实 `measure_svg_text`**，读取当前 edited SVG 字节与当前 map，重新执行浏览器测量，再核验新结果的 SHA-256、map、canvas、标签唯一性、正尺寸和 computed 字号，最后用新框检查越界、重叠和 `min_font_size`。报告 `executed_by_verify=true`。手写 renderer JSON 即使 hash/map/canvas/分离框完全正确，也只可提示 browser_path，不能替代执行；浏览器不存在、伪造路径、浏览器失败或新结果无效均明确失败。

### 提交框与 data-bbox 仅作信息

SVG 中的 `data-bbox/bbox`、x/y 锚点、Agent `label_boxes` 以及已有 renderer JSON 中的 boxes 都不会派生或覆盖审计框。它们可保留为编辑过程信息，但 `derived_label_boxes` 只能来自 verify 当次真实浏览器测量；无浏览器时不能改用声明框通过。位图模式仍按 Agent 提供的真实像素区域/框记录执行相应审计，与 mapped SVG 的强制重测量规则分开。

位图检查逐像素比较 RGBA，目标蒙版外任何超过容差的变化都会失败；`tolerance` 限 0–64，目标区域不得覆盖整张位图。SVG 删除目标文本节点时保留其非目标尾文本，再比较规范化 DOM，非目标属性、图形或尾文本变化都会失败；viewBox 非零原点会纳入标签框边界判断。观察文件仍须由 Agent 对真实输出填写。工具不会把 JSON 自动变成真实视觉证据，也不声称执行 OCR。

## 编辑与排版原则

实际调用图像编辑模型，位图优先局部选区/蒙版；SVG 优先 DOM 文本节点编辑，避免整图重绘。长标签通过换行、位置和留白适配，不删词。只生成任务指定语言版本，双语仅在明确要求时生成。完成后逐图检查非目标曲线、轴、箭头、图例和其他标签未改变。

## 契约交付

所有路径统一遵循 `/input`、`/app/work`、`/app/output`。尽早 `finalize_result.py --init`，最终用真实图稿、计划、观察、审计、来源和不确定性构造 bundle 并 `--bundle`。`result.json` 必须原样保留完整 `output_contract`；用 `verify_contract.py --out-dir /app/output` 验证所有 artifacts。

仓库合成回归：`python -B tests/audit_buct_figures.py`，当前 **33 项测试**。`python -B tests/harness_smoke.py` 使用真实 Edge，除常规 verify 重测量外，还以 loopback HTTP 记录器验证恶意 onload fetch、外部 image、CSS 资源均零请求，本地 file image 被安全 DOM 移除，同时文字测量成功。
