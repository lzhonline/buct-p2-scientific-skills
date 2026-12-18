---
name: scientific-figure-label-bilingual-audit
description: G04 科研图文字修正与中英双语排版。仅从 case/task 给定替换表、中英对照和目标语言生成精确标签计划，指导 Agent 用真实图像编辑模型或 SVG DOM 局部修改；逐标签严格审计数字、符号、上下标、单位、限定语、语言和布局，并实测位图目标蒙版外像素差分或 SVG 非目标规范化 DOM 差分；真实 SVG 必须以 target_element_map 从 edited DOM 提取文字/语言，verify 必须重新调用安全 measure-svg 的真实浏览器测量生成审计框，无浏览器/伪造路径/失败明确失败，不伪造 OCR 或渲染边界。
---

# G04 文字修正与中英双语排版

用于科研图已有明确错字表、术语对照或中英双语要求的局部编辑。`labelcheck.py` **不翻译、不 OCR、不编辑图片**；它把给定文字原样变成计划，并严格审计 Agent 对真实输出的观察。科学文字与画面修改必须来自任务和真实图像工具。

## 环境与结果契约

- 输入统一从 `/input/case.json`、`/input/task.md` 和 `/input` 的真实图稿读取；工作文件在 `/app/work`；最终要求语言版本、`label_plan.json`、`label_observed.json`、`label_audit.json`、`result.json` 在 `/app/output`。
- 先弄清 `output_contract` 的所有字段，尽早写回退 `result.json`，最终用完整 bundle 更新。来源、实际编辑工具、输出和未决不确定性都要记录。
- 只生成任务要求的语言版本：英文任务不额外附中文，中文任务不额外附英文；明确双语时才生成/保留两种要求文字。不得用脚本自行补译。

## 标准流程

### 1. 读契约并尽早初始化

```bash
python /skills/weekly-skill/scripts/verify_contract.py --print-fields --case /input/case.json
python /skills/weekly-skill/scripts/finalize_result.py --case /input/case.json --out /app/output --init
python /skills/weekly-skill/scripts/labelcheck.py plan --case /input --out /app/work/label_plan.json
```

`plan --case` 接受 `/input` 目录、case.json 或 task JSON。它只读取显式 `replacements`、`replacement_table`、`label_replacements`、`text_replacements`、`corrections`、`bilingual_labels`、`translations` 等集合，以及 task.md 中 JSON 代码块或表头明确的 Markdown 替换/中英表；目标语言必须显式给出。找不到表格或语言会失败，不会猜测翻译。

### 2. 先备份，再局部编辑真实图稿

1. 复制源图到 `/app/work`，记录 SHA-256 或来源定位；对照计划建立“标签 id → 原文字 → 目标文字 → 语言”的核对清单。
2. **实际调用图像编辑模型/工具**。位图优先选区、蒙版或局部 inpainting，仅覆盖目标文字区域；提示中列出不可改变的坐标轴、数据、曲线、符号、箭头和其他标签。
3. 若源为 SVG，优先 SVG DOM/文本节点局部编辑，保留原始图形节点、viewBox、图层和非目标样式；不要用一张新位图替换整个 SVG。给每个目标 text/tspan 保持唯一 id，并按计划语言设置真实 `xml:lang`（或可继承 `lang`）。编辑后真实渲染预览。若环境有 Chrome/Edge/Chromium，使用下述 `measure-svg` 对每个 map 目标获取真实 renderer 框和 computed 字号；verify 还会独立重新测量。`data-bbox/bbox` 与 Agent 框可留作过程记录但不参与 SVG 框审计，不得凭文字长度猜框或用手写 JSON 代替浏览器执行。
4. 长标签通过换行、文本框位置、字号在任务允许范围内的适配和增加留白解决，**不删词、不缩写科学限定语、不去掉数字/符号/上下标/单位**。不得因排版方便把 `n = 3` 改成 `n=3`，也不得把 Unicode 下标替换为普通数字。
5. 只输出计划 `target_languages` 对应版本。双语要求按任务规定制作同图双语或两个指定版本，不自行决定额外语言。

### 3. 对真实输出逐标签观察，不伪造 OCR

Agent 必须打开真实编辑结果，逐标签填写 `/app/work/label_observed.json`。`text` 是视觉核对所得的完整文字，`language` 使用 `zh` 或 `en`；`reviewed_output` 指向真实输出，`observation_method` 固定为 `agent_visual_review`。脚本只验证该 provenance 声明与记录一致性，不能独立证明观察真实，也不把 OCR 结果冒充人工核对。

```json
{
  "reviewed_output": "/app/output/figure-en.svg",
  "observation_method": "agent_visual_review",
  "source_svg": "/app/work/source.svg",
  "edited_svg": "/app/output/figure-en.svg",
  "target_element_map": {"title": "title"},
  "target_element_ids": ["title"],
  "labels": [{"id": "title", "text": "H₂O (control; n = 3, 25 °C)", "language": "en"}],
  "extra_labels": [],
  "unrequested_languages": [],
  "layout": {
    "line_breaks": {"checked": true, "issues": [], "details": ["title 在分号后换行"]},
    "overlap": {"checked": true, "issues": []},
    "occlusion": {"checked": true, "issues": []},
    "non_target_changes": {"checked": true, "issues": []}
  }
}
```

四个布局字段都必须显式记录。`issues` 非空、`pass: false`、多余/缺失标签、额外语言、非目标改变都会失败。可接受的主动换行写入 `details`，但仍需确认无重叠、遮挡和非目标变化。

有本机浏览器时，将真实 map 保存为 `/app/work/target_element_map.json` 并执行：

```bash
python /skills/weekly-skill/scripts/labelcheck.py measure-svg \
  --svg /app/output/figure-en.svg --map /app/work/target_element_map.json \
  --out /app/work/renderer_measurement.json
```

也可用 `--plan` 指向含 `target_element_map` 的计划，或用 `--browser` 指定 Chrome/Edge/Chromium。命令自动探测 PATH 和 Windows 常见安装目录，只读 SVG。源 SVG 不可信：工具仅重建目标文字及必要祖先的安全 DOM，删除 script/foreignObject/on*、image/href/src、外部 CSS url/@import 和无关图形；临时 HTML 有严格 CSP（default/connect/img/font/media/object 等限制，script 仅我们 inline 的 hash），并加 disable-background-networking、host-resolver-rules 等，禁止 allow-file-access-from-files。真实 headless DOM 转储调用 `getBoundingClientRect/getBBox/getComputedStyle`，结束清理临时文件。成功 JSON 记录真实框、原始 bbox/client rect、computed 字号/字体、canvas、浏览器路径、user-agent、source SHA-256、sanitization/CSP 和 `renderer_computed=true`。把路径写入 observed 的 `renderer_measurement`（也接受内联对象）可提示浏览器，但 verify 不信任其中框。无浏览器或失败时非零退出，状态为 `unexecuted/failed`，不得编造框或声称测量成功。

上例 map 的键是 **plan label id**，值是 edited SVG 的 text/tspan id；可省略旧 `target_element_ids`，若两者同时给出，元素 id 集合必须一致且无重复。map 必须恰好覆盖所有计划标签，且是真实 SVG 交付的必需证据；缺 map 时 `svg_target_element_map_required` 失败并标为 `unverified_missing_target_element_map`，不得退回旧观察值判通过。使用 map 时，实际文字和 `xml:lang`/`lang` 只从 edited SVG 真实 DOM 取得，`observed.labels` 仅保留为视觉核对记录，伪造其中的 expected 不能掩盖 SVG 错字；隐藏文字、缺失/重复 id、错误语言均失败。显隐、字号和字体记录支持 `<style>` 简单 tag/.class/#id、逗号、specificity、顺序与 `!important`；inline 覆盖普通 class/属性，祖先隐藏继承。该解析不是完整浏览器 CSS 引擎，复杂选择器必须真实渲染复核。

真实产物证据不可省略：位图填 `source_image/edited_image/target_regions`，工具用 Pillow 计算目标矩形外 RGBA 像素差分；容差仅允许 0–64，全画布蒙版失败。SVG 填 `source_svg/edited_svg` 加必需的 `target_element_map`，旧 `target_element_ids` 可兼容保留，工具剔除指定 text/tspan、保留其非目标尾文本后比较规范化 DOM。位图区域越界、尺寸改变、SVG 目标 id 不唯一、非目标 path/属性/尾文本变化均失败。mapped SVG 的审计框只能来自 verify 当次新测量；已有 renderer boxes、`data-bbox/bbox`、Agent `label_boxes` 都仅 informational，均支持非零 viewBox 原点的新测量但没有声明框兜底。

`verify` 必须自己重新调用真实 `measure_svg_text`，对当前 edited SVG 和 map 测量；随后只验证这次新结果的当前 SHA-256、完整 map/label 唯一性、canvas、正尺寸框和 computed 正字号，并用新框检查边界、相互重叠和 `min_font_size`，报告 `executed_by_verify=true`。已有 renderer JSON 只提供浏览器配置/提示，手写正确 hash/map/canvas/分离框也不能替代执行；browser 不存在、伪造路径或执行失败即 fail。主框转换为 root SVG user units，原始 getBBox/client rect 保留。

`data-bbox/bbox`、x/y 锚点和 Agent `label_boxes` 可留作编辑信息，但不会派生 `derived_label_boxes`，也不能掩盖真实重叠或伪造分离通过；不再执行 `svg_data_bbox_anchors` 作为替代通过路径。自动差分、DOM 提取、真实浏览器框与 Agent 视觉核对互相补充，均不能单独证明科学内容正确。

### 4. 严格审计并交付

```bash
python /skills/weekly-skill/scripts/labelcheck.py verify \
  --plan /app/work/label_plan.json --observed /app/work/label_observed.json \
  --out /app/output/label_audit.json
```

`verify` 用 Python 字符串精确相等比较，不做大小写、空白、数字、Unicode 兼容或标点归一化；检查缺失、多余、重复 id、未请求语言、四项布局字段和真实位图/SVG 非目标差分，输出顶层 `pass`、`label_text_source`、`derived_label_boxes` 与 `artifact_checks`。map 模式的 `svg_target_text_dom` 记录真实元素、可见性、语言、有效字体和派生框来源；`renderer_measurement` 独立记录 verify 新执行结果的 hash/map/canvas/box 验证及 `executed_by_verify=true`，框检查标 `source=renderer_measurement`、`renderer_computed=true`。通过退出 0，失败仍写审计并退出 1。审计通过不是 OCR、完整视觉质量或科学正确性证明。

将计划和观察记录复制到 `/app/output`，在 `/app/work/results_bundle.json` 填：

```json
{
  "status": "success",
  "results": {
    "figures": [{"path": "figure-en.svg", "language": "en", "visual_review": "passed"}],
    "validation": {"label_audit_pass": true}
  },
  "sources": [{"file": "真实源图.svg", "locator": "/input/真实源图.svg"}],
  "uncertainty": [],
  "change_records": [{"action": "local-label-edit", "detail": "仅计划标签；非目标改变检查无问题"}],
  "artifacts": ["figure-en.svg", "label_plan.json", "label_observed.json", "label_audit.json"],
  "overrides": {"案例实际字段": "来自真实图稿与审计"}
}
```

最终执行：

```bash
python /skills/weekly-skill/scripts/finalize_result.py --case /input/case.json \
  --out /app/output --bundle /app/work/results_bundle.json
python /skills/weekly-skill/scripts/verify_contract.py --case /input/case.json \
  --result /app/output/result.json --out-dir /app/output
```

若标签未全部核对、工具有限或存在视觉不确定性，使用 `partial` 并如实说明；不得以 `pass` 代替未完成工作。完整原始 `output_contract` 会由共享组装器保留。

## 自检

```bash
python -B /skills/weekly-skill/scripts/labelcheck.py --self-test
python -B /skills/weekly-skill/scripts/verify_contract.py --self-test
```

自检只用合成替换表、有效 SVG 源/输出和人工观察对象，覆盖缺 map、真实 DOM map、inline/简单 CSS 优先级，并用 mock 执行器验证 verify 重测量、提交框 informational 和执行失败拒绝；自检不启动浏览器。仓库 figure audit 当前 **33 项**，另测安全 DOM/CSP/flags、mock dump-dom/临时清理、当前 SVG 变更后重测量、无浏览器和伪造路径失败。harness 强制真实 Edge，使用 loopback HTTP 证明恶意 onload fetch/外部 image/CSS 零请求、本地 file image 被移除且文字测量成功。不执行 OCR、翻译或图像编辑。
