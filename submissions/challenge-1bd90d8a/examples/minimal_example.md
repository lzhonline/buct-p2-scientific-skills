# 最小调用示例（合成数据，非正式案例）

> 数据与输出均为**示意**，用于展示接口，不是任何正式案例的结果。

## 1. 合成源数据（`/input/demo.csv`）

```csv
group,value,time
Control,12.0,1
Control,12.4,2
Control,12.8,3
Control,13.2,4
Low dose,15.5,1
Low dose,15.9,2
Low dose,16.3,3
Low dose,16.7,4
High dose,20.2,1
High dose,20.6,2
High dose,21.0,3
High dose,21.4,4
```

## 2. 绘图规格（`/app/work/spec.json`）

```json
{
  "name": "demo_bar",
  "chart": "bar",
  "title": "Demo: response by group",
  "x": {"column": "group", "label": "Group"},
  "y": [{"column": "value", "label": "Response", "unit": "a.u."}],
  "error": "sd",
  "formats": "svg,png,pdf",
  "style": {"font_size": 10}
}
```

## 3. 调用

```bash
python /skills/weekly-skill/scripts/figtool.py plot \
  --data /input/demo.csv --spec /app/work/spec.json --out /app/output --formats svg,png,pdf
```

示意 stdout：

```json
{
  "manifest": "figures/demo_bar.manifest.json",
  "formats": {"svg": "figures/demo_bar.svg", "png": "figures/demo_bar.png", "pdf": "figures/demo_bar.pdf"},
  "validation": {"ok": true, "errors": [], "warnings": [], "stats": {"elements_checked": 3, "mismatches": 0}}
}
```

## 4. 对 SVG 改图（`/app/work/ops.json`）

```json
[
  {"op": "set_text", "match": "Demo: response by group", "replace": "Demo: edited title"},
  {"op": "replace_text_all", "from": "Response (a.u.)", "to": "Response (AU)"},
  {"op": "set_attr", "id": "patch_1", "attr": "facecolor", "value": "#DD8452"}
]
```

```bash
python /skills/weekly-skill/scripts/figtool.py edit-svg \
  --svg /app/output/figures/demo_bar.svg --ops /app/work/ops.json \
  --out /app/output/figures/demo_bar.edited.svg \
  --manifest /app/output/figures/demo_bar.manifest.json
```

> 真实使用时，`id` 请先在 SVG 中查看（`inspect` 会列出样例 id；也可 `grep 'id='` 查找），不要照抄示例 id。

## 5. 导出编辑后的图并重新校验

```bash
python /skills/weekly-skill/scripts/figtool.py export \
  --svg /app/output/figures/demo_bar.edited.svg --out /app/output/figures \
  --formats png,pdf --manifest /app/output/figures/demo_bar.manifest.json
python /skills/weekly-skill/scripts/figtool.py validate \
  --manifest /app/output/figures/demo_bar.manifest.json --data /input/demo.csv \
  --svg /app/output/figures/demo_bar.edited.svg
```

编辑后原 PNG/PDF 会标为过期；若环境无 SVG 渲染器，上述 `export` 会失败，应把最终 `status` 改为 `partial`，只交付 edited SVG 并写明缺失，不得沿用编辑前导出件。

## 6. 组装 `result.json`

`/app/work/results_bundle.json`：

```json
{
  "status": "success",
  "results": {
    "figures": [{"name": "demo_bar", "svg": "figures/demo_bar.edited.svg", "png": "figures/demo_bar.edited.png", "pdf": "figures/demo_bar.edited.pdf", "manifest": "figures/demo_bar.manifest.json"}],
    "validation": {"ok": true, "mismatches": 0}
  },
  "sources": [{"file": "demo.csv", "locator": "input/demo.csv"}],
  "uncertainty": [],
  "change_records": [{"action": "plot", "detail": "bar chart, n=12 rows, aggregated mean±SD"}, {"action": "edit-svg", "detail": "title/unit text edited; edited SVG exported and revalidated"}],
  "artifacts": ["figures/demo_bar.edited.svg", "figures/demo_bar.edited.png", "figures/demo_bar.edited.pdf", "figures/demo_bar.manifest.json"],
  "overrides": {"summary": "示意：三组响应均值依次升高（合成示例，非正式结果）。"}
}
```

```bash
python /skills/weekly-skill/scripts/finalize_result.py \
  --case /input/case.json --out /app/output --bundle /app/work/results_bundle.json
```
