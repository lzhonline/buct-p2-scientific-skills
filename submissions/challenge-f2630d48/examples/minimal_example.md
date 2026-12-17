# 最小示例（合成文字，非正式案例答案）

以下标签只用于演示精确保留，不是任何正式案例的翻译或答案。

## 1. 合成输入

`/input/case.json`：

```json
{
  "case_id": "synthetic-label-demo",
  "target_language": "en",
  "replacement_table": {
    "旧标题": "H₂O (control; n = 3, 25 °C)"
  },
  "output_contract": {
    "fields": {
      "figures": {"type": "array"},
      "validation": {"type": "object"}
    }
  }
}
```

`/input/task.md` 说明仅修改源图中的目标标题，交付英文 SVG；其他轴、曲线和标签不变。

```bash
python /skills/weekly-skill/scripts/finalize_result.py --case /input/case.json --out /app/output --init
python /skills/weekly-skill/scripts/labelcheck.py plan --case /input --out /app/work/label_plan.json
```

生成的计划保留完整 `H₂O (control; n = 3, 25 °C)`，不会变成 `H2O`、`n=3` 或删去温度。

## 2. 实际编辑和观察

Agent 用环境实际提供的图像编辑工具处理 `/app/work` 中的源图副本；若为 SVG，则只改对应文本 DOM 节点。长标题可在分号后换行并增加留白，但不能删词。打开真实 `/app/output/figure-en.svg` 渲染结果后，填写 `/app/work/label_observed.json`：

```json
{
  "reviewed_output": "/app/output/figure-en.svg",
  "observation_method": "agent_visual_review",
  "source_svg": "/app/work/source.svg",
  "edited_svg": "/app/output/figure-en.svg",
  "target_element_map": {"旧标题": "title"},
  "target_element_ids": ["title"],
  "labels": [{"id": "旧标题", "text": "H₂O (control; n = 3, 25 °C)", "language": "en"}],
  "extra_labels": [],
  "unrequested_languages": [],
  "layout": {
    "line_breaks": {"checked": true, "issues": [], "details": ["分号后换行，文字完整"]},
    "overlap": {"checked": true, "issues": []},
    "occlusion": {"checked": true, "issues": []},
    "non_target_changes": {"checked": true, "issues": []}
  }
}
```

这份记录必须由真实视觉核对产生；不能根据计划复制后就声称看过图。输出 SVG 的 `title` 节点还须有真实 `xml:lang="en"`。map 的键 `旧标题` 是计划 id，值 `title` 是输出元素 id；真实 SVG 必须提供 map，旧 `target_element_ids` 可同时保留，但必须是相同唯一 id 集合，不能代替 map。缺 map 时审计明确报 `unverified_missing_target_element_map` 并失败。`title` 必须在源和输出 SVG 中各出现一次且为可见 text/tspan。审计直接从输出 DOM 取文字和语言，伪造 `observed.labels` 无法覆盖 SVG 错字；随后剔除目标节点并比较其余规范化 DOM，只改标题可通过，轴、曲线、其他标签或属性改变会失败。位图任务则改填 `source_image`、`edited_image` 和覆盖目标文字的 `target_regions`，由 Pillow 实测蒙版外像素差分。

若标题节点有明确 `x="10" y="15" data-bbox="10,10,120,20"`（或其他真实坐标/四数值）和 `font-size="10"`，审计自动派生 `source=svg_data_bbox` 的标签框并做边界/重叠/字号检查，同时用 `svg_data_bbox_anchors` 验证 x/y 锚点落在声明框内。tspan 可从父 text 取得锚点；缺失、非法、越界或多个目标同 x/y 都失败，分离的假 bbox 不能掩盖同位置文字。框与锚点都只是 DOM 声明提取，不是脚本计算的渲染框，也不声称 renderer computed。没有完整可解析 bbox 时，需要框检查就由 Agent 根据真实渲染提供 `label_boxes`，不得猜测。

## 3. 审计与最终 bundle

```bash
python /skills/weekly-skill/scripts/labelcheck.py verify \
  --plan /app/work/label_plan.json --observed /app/work/label_observed.json \
  --out /app/output/label_audit.json
cp /app/work/label_plan.json /app/output/label_plan.json
cp /app/work/label_observed.json /app/output/label_observed.json
```

`/app/work/results_bundle.json` 的 `results` 可含真实 `figures` 与 `validation={"label_audit_pass": true}`，`artifacts` 列英文 SVG 和三份标签 JSON，`sources` 记录真实源图，`change_records` 记录局部编辑，`uncertainty` 记录未执行检查，`overrides` 仅填实际契约的 `figures`、`validation`。然后：

```bash
python /skills/weekly-skill/scripts/finalize_result.py --case /input/case.json \
  --out /app/output --bundle /app/work/results_bundle.json
python /skills/weekly-skill/scripts/verify_contract.py --case /input/case.json \
  --result /app/output/result.json --out-dir /app/output
```

只有真实审计通过且所有契约字段有依据时才用 `status=success`；否则用 `partial` 并说明。示例没有生成任何正式图稿。
