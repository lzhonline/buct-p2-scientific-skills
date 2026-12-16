# 科研图表解析 Skill — 说明文档

赛题：科研阅读方向 · 科研图表解析（challenge `challenge-f35e4ca5`，2026-12 跨赛道）。

## 目录结构

```text
challenge-f35e4ca5/
├── SKILL.md
├── README.md
├── SUBMISSION.md
├── scripts/
│   ├── chartparse.py         # info / calibrate / digitize / table / xcheck
│   ├── verify_contract.py    # result.json 契约守卫
│   └── finalize_result.py    # 由 results_bundle.json 组装并校验 result.json
└── examples/
    └── minimal_example.md
```

## 依赖

- Python ≥ 3.9；`numpy`、`Pillow`（`info` / `digitize` 需要）。
- 可选：`matplotlib`（仅 `--self-test` 生成合成图用）；`openpyxl`（读 `.xlsx` 原表）。
- 无网络、无 API Key。

## 接口

```bash
python scripts/chartparse.py info --image fig.png --out image_info.json
python scripts/chartparse.py calibrate --spec calib_spec.json --out calib.json
python scripts/chartparse.py digitize --image fig.png --calib calib.json --series series.json --out out_dir --overlay
python scripts/chartparse.py table --table table.csv --out table_dump.json
python scripts/chartparse.py xcheck --digitized out_dir/series_demo.csv --table table.csv --xcol time --ycol signal --out xcheck.json
# 散点等 x 为像素估计值时，按 x 轴单位显式给容差，例如 --x-tol 0.05
python scripts/chartparse.py --self-test
```

## 标定规格（calib_spec.json）

```json
{
  "image": "/input/fig.png",
  "plot_box": [112, 72, 810, 534],
  "x": {"scale": "linear", "label": "Time", "unit": "h",
        "refs": [{"pix": 144.2, "value": 0}, {"pix": 778.3, "value": 10}]},
  "y": {"scale": "linear", "label": "Signal", "unit": "mV",
        "refs": [{"pix": 534, "value": 0}, {"pix": 72, "value": 22}]}
}
```

- `scale`：仅接受 `linear` 或 `log10`（拼写错误会报错，不再静默当线性轴）。`refs` 至少 2 组（像素坐标 ↔ 刻度值），像素和值必须有限，log10 的刻度值必须为正。
- 像素坐标以图像左上角为原点，x 向右、y 向下。
- `plot_box` 是数据区域（坐标轴框）`[x0,y0,x1,y1]`，可先用 `info` 的 `auto_plot_box_xyxy` 候选再目视校正。
- `max_abs_residual_log_or_linear` 是拟合空间残差（log10 轴为 log10 单位）；`max_abs_residual` / `value_residual` 是原轴数值单位残差。两者都应核查，不能只检查前者。

## 数字化规格（series.json）

```json
{
  "mode": "line",
  "series": [
    {"name": "Control", "color": "#1f77b4", "tol": 60, "target_x": [0, 2, 4, 6, 8, 10]},
    {"name": "Treated", "color": "#dd8452", "tol": 60, "target_x": [0, 2, 4, 6, 8, 10]}
  ]
}
```

- `mode`：`line`（按 `target_x` 逐列取颜色像素 y 中位数）、`scatter`（8 连通域质心）、`bar`（颜色列聚合为柱；实心柱从底部连续宽行确定柱顶，上方同色细线/标记会标 `ok_with_above_bar_features` 并扩大不确定度，空心或不规则柱标 `ambiguous_bar_geometry`）。
- 灰度图：把 `color` 换成 `{"mode":"dark","max_lum":120}` 对象。
- 可选参数：`window_px`（默认 1）、`min_size`（scatter 连通域最小像素）、`gap_tol_px`、`min_bar_width_px`、`inset_px`（默认 1，避开坐标框线）。
- 多个 RGB 系列的容差掩膜重叠时，像素只分给“RGB 距离 / 各自 tol”最小的系列；完全同分则丢弃，避免同一像素变成多个系列的假证据。每系列 `color_overlap` 记录重叠、归属和歧义像素数。`dark` 不参与 RGB 竞争。
- log10 x 的 `target_x <= 0`、非有限值会得到 `status=invalid_target_x`；图外点为 `out_of_plot_box`，均不造数。RGB 散点连通域若有内部像素，会用完整连通域恢复压在边界上的标记质心，并标 `on_axis_boundary`；`dark` 散点保持 inset，避免标记与坐标轴相连。

## 输出

| 文件 | 内容 |
|---|---|
| `digitized.json` | 图像、plot_box、各系列的 mode/颜色规格/颜色重叠审计/点数/逐点结果（含像素坐标、不确定度、status） |
| `series_<name>.csv` | 逐点表：`x,value,value_uncertainty,status,x_pix,x_pix_target,x_pix_center,y_pix,y_pix_top,y_pix_bottom,width_px,y_spread_px,n_pixels,on_axis_boundary,bar_top_method,above_bar_pixels,value_alt_topmost`（按模式留空）；名称清洗后碰撞会自动加序号 |
| `overlay_matches.png` | 在原图上标出匹配像素/柱框，供人工核对（`--overlay`） |
| `xcheck_*.json` | 与原表的逐点差异（abs/rel）、x 差、未匹配/跳过计数与汇总 |

## 方法的可核验点

- **标定可检验**：`calibrate` 同时输出拟合空间与原数值单位的参考点残差；残差应接近 0，否则刻度/像素点读错。
- **像素级证据**：线/散点/柱的成功点均有 `value_uncertainty`，即 ±0.5 px 对应数据量的保守对称界（log 轴取两侧较大者）；另保留适用的像素坐标、像素数、y 跨度与柱顶/柱底。机器可读 CSV/JSON 保留原始浮点精度，最终展示再按不确定度保留有效位，不能用格式化掩盖误差。
- **交叉核对**：`xcheck` 只在 x 容差内做一对一最近匹配。默认仅接受精确值及 `1e-9*max(1,abs(x),abs(table_x))` 浮点误差；散点等估计 x 必须依据像素标定显式设置 `--x-tol`（x 轴单位）。超差点列入 `unmatched`，不会强行配最近行，也不会复用同一原表行。
- **相对误差诚实**：原表值为 0 时 `rel_diff=null`、`rel_diff_status=undefined_table_zero`，不进入相对误差汇总；非法/非有限单元格与非 ok 数字化行被跳过并计数。
- **合成自检**：`--self-test` 验证已知曲线 `y=2x+1`、log10 标定、颜色重叠/同分、log 非法 x、一对一 x 容差及零分母；线提取最大误差断言 < 0.6 数据单位。

## 适用边界

- 脚本不识别文字/刻度值/单位/图例——这些必须由 Agent 从图上读出后写入规格文件；残差和原表核对只能发现部分错误，两个错误参考点也可能自洽，轴型/单位仍须视觉复核。
- 适用于干净或中等质量的矢量导出图/截图（线图、散点、柱状、光谱类曲线）；严重过曝、透视畸变、手绘不适用，应在 `uncertainty` 说明。
- 同色/同分重叠、被遮挡或相连成同一连通域的标记不能自动拆分；实心柱可分离常见的同色误差线细杆并标记上方特征，空心柱、复杂网格线和连通标记仍需人工核对 overlay，必要时缩小区域或诚实标为不可读。
- 不负责判断图中科学结论是否成立；只做"读准 + 提全 + 可回查"。
- 隐藏的 3 个正式案例由平台提供，本目录不含任何正式答案。

## 自检

```bash
python scripts/chartparse.py --self-test
# 在 buct-p2 仓库根目录另运行聚焦回归（合成输入，非正式案例）
python tests/audit_chartparse.py
```
