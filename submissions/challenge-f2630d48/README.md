# G04 科研图文字修正与中英双语排版 Skill

提交包：`challenge-f2630d48`。提供“显式文字表 → 精确计划 → 真实局部编辑 → Agent 逐标签观察 → 严格审计”的可复核链路。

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
- **真实产物证据二选一**：位图提供 `source_image`、`edited_image`、`target_regions`（像素矩形，可选 `tolerance`）；SVG 提供 `source_svg`、`edited_svg`、`target_element_ids`（目标 text/tspan 的唯一 id）。两组不能混用，缺少真实文件或只写观察声明均失败；
- 可选 `label_boxes=[{id,x,y,width,height,font_size}]` 实测画面边界、标签重叠与最小字号，`min_font_size` 默认 6，可按任务显式调整。

位图检查逐像素比较 RGBA，目标蒙版外任何超过容差的变化都会失败；`tolerance` 限 0–64，目标区域不得覆盖整张位图。SVG 删除目标文本节点时保留其非目标尾文本，再比较规范化 DOM，非目标属性、图形或尾文本变化都会失败；viewBox 非零原点会纳入标签框边界判断。观察文件仍须由 Agent 对真实输出填写。工具不会把 JSON 自动变成真实视觉证据，也不声称执行 OCR。

## 编辑与排版原则

实际调用图像编辑模型，位图优先局部选区/蒙版；SVG 优先 DOM 文本节点编辑，避免整图重绘。长标签通过换行、位置和留白适配，不删词。只生成任务指定语言版本，双语仅在明确要求时生成。完成后逐图检查非目标曲线、轴、箭头、图例和其他标签未改变。

## 契约交付

所有路径统一遵循 `/input`、`/app/work`、`/app/output`。尽早 `finalize_result.py --init`，最终用真实图稿、计划、观察、审计、来源和不确定性构造 bundle 并 `--bundle`。`result.json` 必须原样保留完整 `output_contract`；用 `verify_contract.py --out-dir /app/output` 验证所有 artifacts。

仓库合成回归：`python -B tests/audit_buct_figures.py`。
