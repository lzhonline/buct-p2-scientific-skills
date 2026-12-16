---
name: scientific-chart-parsing
description: 科研图表解析（科研阅读方向，Harbor Skill-Authoring）。当任务要求从论文图表图片中读取坐标轴类型/刻度/单位、提取曲线/散点/柱状数值、与随附原表交叉核对，并输出带像素证据与不确定度的结构化结果时使用。提供 scripts/chartparse.py（坐标标定、颜色掩膜数字化、原表核对）与契约守卫。
---

# 科研图表解析 Skill

把"一张科研图表"读成**可复核的结构化数据**：先由 Agent 用视觉/OCR 读准坐标轴（线性/对数、刻度、单位、系列颜色），再由脚本做确定性的像素→数据标定与曲线/散点/柱提取，保留每个点的像素位置与不确定度，并与组织方提供的原表做交叉核对。**脚本不猜刻度标签，也不把"图中直接可读""合理推断""无法确定"混为一谈。**

## 运行环境（Harbor 契约）

- Skill 安装于 `/skills/weekly-skill`；输入为 `/input/case.json`、`/input/task.md` 及 `/input` 下的原始图表图片与原始表格（每例至少 1 张原图 + 全部原表；未给像素的其他图注只列为缺口，不构造）。
- 中间产物 `/app/work`；最终结果 `/app/output`（含 `result.json`，保留 `case_id` 与全部 `output_contract` 字段、`status`、`sources`、`uncertainty`、`change_records`）。
- 预算：64 次模型请求 / 900 秒 / 每回复 16384 tokens；先落盘诚实中间产物，再逐步完善。
- 提交资源：≤50 个 UTF-8 文本文件、单文件 ≤500 KB、总量 ≤2 MB、无符号链接。运行时产物（PNG 叠加图等）放 `/app/output`，不进提交包。

## 标准流程

1. **盘点与识图**
   ```bash
   cat /input/task.md; cat /input/case.json
   python /skills/weekly-skill/scripts/verify_contract.py --print-fields --case /input/case.json
   python /skills/weekly-skill/scripts/finalize_result.py --case /input/case.json --out /app/output --init
   python /skills/weekly-skill/scripts/chartparse.py info --image /input/<fig>.png --out /app/work/image_info.json
   ```
   用你的视觉能力（或环境内 OCR 工具）读出：子图编号、坐标轴标签与单位、刻度值、轴类型（linear/log10/双轴）、图例与系列颜色、误差线/显著性标记/比例尺、图注。**只记录你能在图上看到的内容**。

2. **写标定文件并计算像素↔数据映射**
   `/app/work/calib_spec.json`（示意见 README）：
   ```json
   {"image": "/input/fig.png", "plot_box": [x0, y0, x1, y1],
    "x": {"scale": "linear", "label": "Time", "unit": "h", "refs": [{"pix": 144, "value": 0}, {"pix": 778, "value": 10}]},
    "y": {"scale": "linear", "label": "Signal", "unit": "mV", "refs": [{"pix": 534, "value": 0}, {"pix": 72, "value": 22}]}}
   ```
   `pix` 是图像像素坐标（x 向右、y 向下，原点在左上角）；取两个相距较远的刻度点即可，线性轴 `value=a*pix+b`，log10 轴 `value=10^(a*pix+b)`。`plot_box` 可用 `info` 的 `auto_plot_box_xyxy` 候选，但必须目视确认。
   ```bash
   python /skills/weekly-skill/scripts/chartparse.py calibrate --spec /app/work/calib_spec.json --out /app/work/calib.json
   ```
   检查 `max_abs_residual`（原轴数值单位）与 `max_abs_residual_log_or_linear`（log10 轴的拟合空间）是否≈0；不为 0 说明刻度/像素点读错或参考点不共线，重读后再算。`scale` 只接受 `linear`/`log10`，参考值必须有限，log10 参考值必须为正。

3. **数字化**
   `/app/work/series.json`：`mode` 为 `line`（给定 `target_x` 列表，取颜色像素 y 中位数）、`scatter`（连通域找点）或 `bar`（颜色列聚合）；每个 series 给 `name`、`color`（`#rrggbb`）与 `tol`（默认 60）；灰度图可用 `{"mode":"dark","max_lum":120}`。多个 RGB 掩膜重叠时按“距离/tol”唯一归属，完全同分的像素丢弃并记入 `color_overlap`，不得把同一像素复制给多个系列。
   ```bash
   python /skills/weekly-skill/scripts/chartparse.py digitize --image /input/<fig>.png \
     --calib /app/work/calib.json --series /app/work/series.json --out /app/output/digitized --overlay
   ```
   产出 `digitized/digitized.json`、`digitized/series_*.csv`（`x,value,value_uncertainty,status,x_pix,y_pix,...`）、`overlay_matches.png`（标出匹配像素，供人工核对）。`status` 为 `no_pixel_match`/`invalid_target_x`/`out_of_plot_box` 的点不得补值；log10 x 的非正 target 是 `invalid_target_x`。线/散点/柱均给 ±0.5 px 对应的 `value_uncertainty`，log 轴取两侧较大者。实心柱从柱底向上识别连续宽行以分离同色误差线细杆；上方存在额外像素时标 `ok_with_above_bar_features`，保留柱顶与最顶像素两种读数并扩大不确定度，非实心/不规则柱标 `ambiguous_bar_geometry`。清洗后的系列名可能同名，CSV 文件名会自动加序号避免覆盖。

4. **与原表交叉核对**
   ```bash
   python /skills/weekly-skill/scripts/chartparse.py table --table /input/<table>.csv --out /app/work/table_dump.json
   python /skills/weekly-skill/scripts/chartparse.py xcheck --digitized /app/output/digitized/series_<name>.csv \
     --table /input/<table>.csv --xcol <xcol> --ycol <ycol> --out /app/output/digitized/xcheck_<name>.json
   ```
   默认只做精确 x（含浮点尾差）的一对一最近匹配。散点/柱等估计 x 必须按像素标定给出 x 轴单位的 `--x-tol <绝对容差>`；超差点进入 `unmatched`，不能强行配最近行。报告 `x_abs_diff`、`max_abs_diff`、`max_rel_diff`、未匹配/跳过计数与逐点对；原表值为 0 时相对差为 null，不拿 1 当分母。若原表与图中读数不一致，两者都保留并写入 `uncertainty`（不擅自改表或改图）。

5. **组装结果**：写 `/app/work/results_bundle.json`（`results` 放轴信息、各系列数值、交叉核对、缺口；`uncertainty` 分条列"读不准/缺失/冲突"；`overrides` 填契约叙述字段），执行：
   ```bash
   python /skills/weekly-skill/scripts/finalize_result.py --case /input/case.json --out /app/output --bundle /app/work/results_bundle.json
   ```

## 证据与诚实规则

- 每个数值都要带来源定位：`{"file":"fig.png","plot":"Fig.2B","x_pix":...,"y_pix":...,"uncertainty":...}`，或原表的 `{file,row,column}`。
- 三类结论分开写：**图中直接可读**（有像素/刻度依据）、**合理推断**（注明推理链）、**无法确定**（无刻度、被裁剪、图例缺失、过曝、曲线重叠）。
- 坐标轴类型/单位/数量级读错是首要风险：mV≠V、log 轴当线性轴、双轴看错系列；标定残差不为 0 时必须重读。
- 非数据元素（误差线、显著性星号、比例尺、子图编号、图注）不得当成数据点。
- 未给像素的其他图注/子图列为缺口，不构造、不脑补。
- 最终展示的数值精度应与像素不确定度匹配（一般 2–3 位有效数字），并给出 `value_uncertainty`；CSV/JSON 保留原始浮点精度供复核，不把四舍五入当成不确定度。

## 脚本参考

```text
chartparse.py
  info      --image IMG [--out JSON]
  calibrate --spec JSON --out JSON
  digitize  --image IMG --calib JSON --series JSON --out DIR [--overlay]
  table     --table FILE [--out JSON]
  xcheck    --digitized CSV --table FILE --xcol NAME --ycol NAME [--x-tol X] [--out JSON]
  --self-test
verify_contract.py --case FILE --result FILE [--out-dir DIR] | --print-fields --case FILE | --self-test
finalize_result.py --case FILE --out DIR (--bundle JSON | --init) [--check-only]
```

## 异常与边界

| 情况 | 行为 |
|---|---|
| 无坐标刻度 / 图被裁剪 / 单位不明 | 不标定；在 `uncertainty` 写明，相关数值不给或标"无法确定" |
| 图例缺失或颜色难分 | 请任务/原表确认系列；查看 `color_overlap`；完全同分像素不归属，在 `uncertainty` 说明 |
| `calibrate` 残差大 | 提示刻度或像素点读错，重读；不要继续数字化 |
| 曲线重叠 | 记录 `y_spread_px` 大的点并标记低置信；必要时只用可分辨段 |
| 某个 `target_x` 没有匹配像素 | CSV 中 `status=no_pixel_match`，不插值冒充 |
| 柱顶混有同色误差线 / 连通标记相碰 | 实心柱用底部连续宽行分离细杆，标 `ok_with_above_bar_features` 并核对 overlay；空心/不规则柱为 `ambiguous_bar_geometry`，不输出猜测值；相连标记仍不可分则标无法确定 |
| xcheck 没有容差内的 x | 点列入 `unmatched`，不计差异；需要时依据像素标定设置 `--x-tol` |
| 原表与图不一致 | 两者并列 + `uncertainty` 条目 |
| numpy/Pillow 缺失 | `info/digitize` 返回 3 并说明；不要伪造数据 |

## 自检

```bash
python /skills/weekly-skill/scripts/chartparse.py --self-test
python /skills/weekly-skill/scripts/verify_contract.py --self-test
```
