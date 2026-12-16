# 最小调用示例（合成图，非正式案例）

> 合成图表与数值仅为**示意**，不是任何正式案例的结果。

## 1. 合成输入

- `/input/demo_line.png`：x∈[0,10]，y=2x+1 的折线图（蓝色 `#1f77b4`），x 轴 Time (h)，y 轴 Signal (mV)。
- `/input/demo_table.csv`：`time,signal` 原表。

## 2. 盘点图像

```bash
python /skills/weekly-skill/scripts/chartparse.py info --image /input/demo_line.png
```

示意输出（节选）：

```json
{"width": 900, "height": 600, "is_effectively_grayscale": false,
 "auto_plot_box_xyxy": [112, 72, 810, 534]}
```

## 3. 标定（`/app/work/calib_spec.json`）

```json
{
  "image": "/input/demo_line.png", "plot_box": [112, 72, 810, 534],
  "x": {"scale": "linear", "label": "Time", "unit": "h",
        "refs": [{"pix": 144.2, "value": 0}, {"pix": 778.3, "value": 10}]},
  "y": {"scale": "linear", "label": "Signal", "unit": "mV",
        "refs": [{"pix": 534.0, "value": 0}, {"pix": 72.0, "value": 22}]}
}
```

```bash
python /skills/weekly-skill/scripts/chartparse.py calibrate --spec /app/work/calib_spec.json --out /app/work/calib.json
```

## 4. 数字化（`/app/work/series.json`）

```json
{"mode": "line", "series": [{"name": "demo", "color": "#1f77b4", "tol": 70, "target_x": [0, 2, 4, 6, 8, 10]}]}
```

```bash
python /skills/weekly-skill/scripts/chartparse.py digitize --image /input/demo_line.png \
  --calib /app/work/calib.json --series /app/work/series.json --out /app/output/digitized --overlay
```

示意 `series_demo.csv`（合成示例）：

```csv
x,value,value_uncertainty,status,x_pix,y_pix,y_spread_px,n_pixels
0,0.976,0.024,ok,144,524,2.0,5
2,4.976,0.024,ok,270,451,2.0,5
...
10,21.02,0.024,ok,778,84,2.0,5
```

## 5. 与原表核对

```bash
python /skills/weekly-skill/scripts/chartparse.py xcheck \
  --digitized /app/output/digitized/series_demo.csv --table /input/demo_table.csv \
  --xcol time --ycol signal --out /app/output/digitized/xcheck_demo.json
```

示意汇总：`{"n_pairs": 6, "max_abs_diff": 0.05, "max_rel_diff": 0.05, "mean_rel_diff": 0.011}`。

## 6. 组装 `result.json`

`/app/work/results_bundle.json`（示意）：

```json
{
  "status": "success",
  "results": {
    "axes": {"x": {"label": "Time", "unit": "h", "scale": "linear"}, "y": {"label": "Signal", "unit": "mV", "scale": "linear"}},
    "series": [{"name": "demo", "mode": "line", "n_points": 6, "csv": "digitized/series_demo.csv"}],
    "crosscheck": {"n_pairs": 6, "max_abs_diff": 0.05, "max_rel_diff": 0.05}
  },
  "sources": [{"file": "demo_line.png", "locator": "input/demo_line.png"},
              {"file": "demo_table.csv", "locator": "input/demo_table.csv"}],
  "uncertainty": ["合成示例：数值为像素数字化结果，不确定度约 ±0.024 mV（±0.5 px）。"],
  "change_records": [{"action": "digitize", "detail": "line mode, 6 target x, tol=70, overlay saved"}],
  "artifacts": ["digitized/digitized.json", "digitized/series_demo.csv", "digitized/overlay_matches.png", "digitized/xcheck_demo.json"],
  "overrides": {"summary": "示意：6 个点全部提取，与原表最大绝对差 0.05。"}
}
```

```bash
python /skills/weekly-skill/scripts/finalize_result.py \
  --case /input/case.json --out /app/output --bundle /app/work/results_bundle.json
```
