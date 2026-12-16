---
name: scientific-figure-label-bilingual-audit
description: G04 科研图文字修正与中英双语排版。仅从 case/task 给定替换表、中英对照和目标语言生成精确标签计划，指导 Agent 用真实图像编辑模型或 SVG DOM 做局部修改，保留非目标图形，通过换行/位置/留白容纳长标签；以真实输出逐标签观察记录严格审计数字、符号、上下标、单位、限定语、语言及换行/重叠/遮挡/非目标改变，不伪造 OCR。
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
3. 若源为 SVG，优先 SVG DOM/文本节点局部编辑，保留原始图形节点、viewBox、图层和非目标样式；不要用一张新位图替换整个 SVG。编辑后真实渲染预览。
4. 长标签通过换行、文本框位置、字号在任务允许范围内的适配和增加留白解决，**不删词、不缩写科学限定语、不去掉数字/符号/上下标/单位**。不得因排版方便把 `n = 3` 改成 `n=3`，也不得把 Unicode 下标替换为普通数字。
5. 只输出计划 `target_languages` 对应版本。双语要求按任务规定制作同图双语或两个指定版本，不自行决定额外语言。

### 3. 对真实输出逐标签观察，不伪造 OCR

Agent 必须打开真实编辑结果，逐标签填写 `/app/work/label_observed.json`。`text` 是视觉核对所得的完整文字，`language` 使用 `zh` 或 `en`；`reviewed_output` 指向真实输出，`observation_method` 固定为 `agent_visual_review`。脚本只验证该 provenance 声明与记录一致性，不能独立证明观察真实，也不把 OCR 结果冒充人工核对。

```json
{
  "reviewed_output": "/app/output/figure-en.svg",
  "observation_method": "agent_visual_review",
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

### 4. 严格审计并交付

```bash
python /skills/weekly-skill/scripts/labelcheck.py verify \
  --plan /app/work/label_plan.json --observed /app/work/label_observed.json \
  --out /app/output/label_audit.json
```

`verify` 用 Python 字符串精确相等比较，不做大小写、空白、数字、Unicode 兼容或标点归一化；检查缺失、多余、重复 id、未请求语言和四项布局/非目标字段，输出顶层 `pass`。通过退出 0，失败仍写审计并退出 1。审计通过不是 OCR 或科学正确性证明。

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

自检只用合成替换表和人工观察对象，不执行 OCR、翻译或图像编辑。
