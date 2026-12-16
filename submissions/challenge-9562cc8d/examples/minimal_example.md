# 最小合成示例

虚构 `/app/work/figure.csv`：

```csv
group,response
Control,1.0
Control,1.4
Treat,1.8
Treat,2.2
```

写 `/app/work/spec.json`：

```json
{
  "name": "synthetic_response",
  "chart": "bar",
  "title": "Synthetic response by group",
  "x": {"column": "group", "label": "Group"},
  "y": [{"column": "response", "label": "Response", "unit": "mg/L"}],
  "aggregate": "mean",
  "error": "sd",
  "formats": "svg,png",
  "style": {"dpi": 300, "font_size": 10}
}
```

生成并独立复核：

```bash
python scripts/figtool.py plot --data /app/work/figure.csv \
  --spec /app/work/spec.json --out /app/output --formats svg,png
python scripts/figtool.py validate \
  --manifest /app/output/figures/synthetic_response.manifest.json \
  --data /app/work/figure.csv --svg /app/output/figures/synthetic_response.svg
```

每组两根来源行、聚合 mean、误差线为样本 SD，轴单位 mg/L。图注可写：“虚构数据；柱为组均值，误差线为样本 SD，每组 n=2；颜色同时由类别文字区分。”真实任务的 n 和数值必须从 manifest 重算，不沿用本例。

确认 `validation.ok=true` 后，将 SVG/PNG/manifest 登记为 artifacts。先 `finalize_result.py --init`，最终 `--bundle`；本例不是正式答案，也不代表平台结果。
