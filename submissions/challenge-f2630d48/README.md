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

`labelcheck.py` 的 SVG 路径仅需 Python ≥3.9 标准库；位图蒙版外差分需要 Pillow。实际图像编辑模型、SVG DOM 工具和渲染器由环境提供；包内没有模型密钥、OCR 引擎、预制正式图稿或翻译答案。

## CLI

```bash
python scripts/labelcheck.py plan --case /input --out /app/work/label_plan.json
python scripts/labelcheck.py verify --plan /app/work/label_plan.json \
  --observed /app/work/label_observed.json --out /app/output/label_audit.json
python scripts/labelcheck.py --self-test
```

- `plan` 从 case/task 的显式替换表、中英对照和目标语言复制文字；不调用翻译。支持的常见集合名包括 `replacements`、`replacement_table`、`label_replacements`、`text_replacements`、`corrections`、`bilingual_labels`、`translations`、`zh_en`、`en_zh`。
- task.md 可含 JSON 代码块或有明确“原文/修正后/中文/英文”等表头的 Markdown 表。普通自由文本不会被猜成翻译表。
- 目标语言识别 `target_language(s)`、`output_language(s)`，或任务中明确“目标语言：…”行；规范值为 `zh`、`en`，双语为两个目标。缺少语言或标签表会拒绝生成计划。
- `verify` 输出 `label_audit.json`，含 `pass`、`checks`、`errors`；所有检查通过退出 0，否则仍写文件并退出 1。

## observed 记录要求

每个计划标签按 id 对照 `text` 和 `language`。比较是完全精确的，保留数字、符号、大小写、空白、上下标、单位和科学限定语。以下字段不可省略：

- `reviewed_output` 和 `observation_method: agent_visual_review`；
- `extra_labels: []`、`unrequested_languages: []`；
- `layout.line_breaks`、`layout.overlap`、`layout.occlusion`、`layout.non_target_changes`，每项 `checked: true` 且 `issues: []` 才表示无未决问题；
- **真实产物证据二选一**：位图提供 `source_image`、`edited_image`、`target_regions`（像素矩形，可选 `tolerance`）；SVG 提供 `source_svg`、`edited_svg` 和必需的 `target_element_map`，旧 `target_element_ids` 可同时保留但不能替代 map。两组不能混用，缺少真实文件、缺 map 或只写观察声明均失败；
- 可选 `label_boxes=[{id,x,y,width,height,font_size}]` 实测画面边界、标签重叠与最小字号，`min_font_size` 默认 6，可按任务显式调整。

### SVG target_element_map（真实 SVG 必需，优先真实 DOM）

`target_element_map` 是 `{plan_label_id: edited_svg_text_or_tspan_id}` 对象，必须恰好覆盖计划中的每个标签 id，目标元素 id 不得重复。真实 SVG 未提供 map 时，`svg_target_element_map_required` 明确失败，`label_text_source=unverified_missing_target_element_map`；旧 `target_element_ids + observed.labels` 仅保留字段兼容和位图观察路径，不能退回观察值而判 SVG 通过。同时提供 map 和 `target_element_ids` 时，两者必须是同一组唯一元素 id（顺序无关），不一致、缺失键、多余键、重复 id、非 text/tspan 或嵌套目标均失败。

提供 map 后，`verify` 从 `edited_svg` 的真实 DOM 逐计划标签读取 `itertext()` 和 direct/inherited `xml:lang`/`lang`，与 `expected`、`language` 精确比较。`observed.labels` 可继续留作 Agent 视觉记录，但不参与取值，也不能把 SVG 实际错误文字或错误语言覆盖成通过。目标文字为空/被 `display:none`、`visibility:hidden`、零透明度或零字号等显式声明隐藏，以及 edited SVG 中目标 id 缺失或重复，均失败；语言必须来自真实 DOM，不能只靠观察 JSON 声称。显隐、`font-size` 和记录的 `font-family` 均按 CSS 优先级解析：同节点 inline `style` 优先于 presentation attribute，继承时采用最近的直接声明；因此 inline 可见声明可覆盖属性隐藏，inline 隐藏也不会被属性“可见”误救。

若每个 mapped 目标 text/tspan 都带可解析的 `data-bbox='x,y,width,height'` 或 `bbox` 属性，验证器自动派生目标 `label_boxes`，每条标 `source=svg_data_bbox` 并优先于 Agent 同名字段，用于画布边界和相互重叠检测；只有目标自身存在显式 `font-size`（含可继承声明）时才派生字号，不会虚构。该 bbox 是**显式 SVG 声明**，不是脚本计算的渲染边界。自动派生时还必须从目标 text/tspan（tspan 可回退到父 text）取得可解析的实际 `x/y` 锚点：`svg_data_bbox_anchors` 要求锚点位于声明 bbox 内，缺失、非法或越界均明确失败；多个目标共享同一 x/y 时，即使伪造的 bbox 彼此分离也失败。锚点和框都不是 renderer computed。没有完整可解析声明时需 Agent 提供 `label_boxes` 才能做相应框检查；部分目标有 bbox 而未提供 Agent 框、声明非法或框重叠都会失败。审计在顶层 `derived_label_boxes`、`svg_target_text_dom` 和 `svg_data_bbox_anchors` 中保留来源与错误。

位图检查逐像素比较 RGBA，目标蒙版外任何超过容差的变化都会失败；`tolerance` 限 0–64，目标区域不得覆盖整张位图。SVG 删除目标文本节点时保留其非目标尾文本，再比较规范化 DOM，非目标属性、图形或尾文本变化都会失败；viewBox 非零原点会纳入标签框边界判断。观察文件仍须由 Agent 对真实输出填写。工具不会把 JSON 自动变成真实视觉证据，也不声称执行 OCR。

## 编辑与排版原则

实际调用图像编辑模型，位图优先局部选区/蒙版；SVG 优先 DOM 文本节点编辑，避免整图重绘。长标签通过换行、位置和留白适配，不删词。只生成任务指定语言版本，双语仅在明确要求时生成。完成后逐图检查非目标曲线、轴、箭头、图例和其他标签未改变。

## 契约交付

所有路径统一遵循 `/input`、`/app/work`、`/app/output`。尽早 `finalize_result.py --init`，最终用真实图稿、计划、观察、审计、来源和不确定性构造 bundle 并 `--bundle`。`result.json` 必须原样保留完整 `output_contract`；用 `verify_contract.py --out-dir /app/output` 验证所有 artifacts。

仓库合成回归：`python -B tests/audit_buct_figures.py`。
