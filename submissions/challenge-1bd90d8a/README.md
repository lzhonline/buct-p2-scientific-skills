# 科研数据图表生成与编辑 Skill — 说明文档

赛题：科研绘图方向 · 科研数据图表生成与编辑（challenge `challenge-1bd90d8a`，2026-12 跨赛道）。

## 目录结构

```text
challenge-1bd90d8a/
├── SKILL.md
├── README.md
├── SUBMISSION.md
├── scripts/
│   ├── figtool.py            # inspect / plot / edit-svg / export / validate
│   ├── verify_contract.py    # result.json 契约守卫
│   └── finalize_result.py    # 由 results_bundle.json 组装并校验 result.json
└── examples/
    └── minimal_example.md
```

## 依赖

- 必需：Python ≥ 3.9 标准库；`matplotlib`（生成 SVG/PNG/PDF 与 manifest）。
- 可选：`cairosvg`、`rsvg-convert`、`inkscape` 或 ImageMagick（用于把既有/改后的 SVG 渲染为真实 PNG/PDF；缺失时 `export` 返回明确说明，不伪造导出件，SVG 本体仍可交付）。
- 无网络、无 API Key、无二进制文件需要。

## 接口与产物

```bash
python scripts/figtool.py inspect --input /input
python scripts/figtool.py plot --data /input/data.csv --spec /app/work/spec.json --out /app/output
python scripts/figtool.py edit-svg --svg /input/fig.svg --ops /app/work/ops.json --out /app/output/figures/fig.edited.svg [--preview-dir DIR] [--manifest /app/output/figures/<name>.manifest.json]
python scripts/figtool.py export --svg /app/output/figures/fig.edited.svg --out /app/output/figures --formats png,pdf --manifest /app/output/figures/<name>.manifest.json
python scripts/figtool.py validate --manifest /app/output/figures/<name>.manifest.json --data /input/data.csv --svg /app/output/figures/<name>.edited.svg
python scripts/figtool.py --self-test
```

| 产物 | 内容 |
|---|---|
| `figures/<name>.svg` | 可编辑矢量图（文字为 `<text>`，非转曲） |
| `figures/<name>.png` / `.pdf` | 预览与投稿导出件 |
| `figures/<name>.manifest.json` | 图元 ↔ 源数据映射（文件、1-based 物理行号、列、数值、误差线、n；分组柱另含 `plot_position`）+ 坐标尺度 + 样式 + 校验结果 |
| `figures/<name>.edited.svg` | 在原 SVG DOM 上原位修改后的文件；ops 变更记录打印到 stdout（可存入 bundle） |
| `result.json` | 契约化结果（由 `finalize_result.py` 组装） |

### manifest 结构（节选）

```json
{
  "name": "demo_bar", "chart": "bar", "title": "…",
  "x": {"column": "group", "label": "Group", "unit": ""},
  "series": [{"name": "Response", "column": "value", "unit": "a.u.", "n": 12}],
  "elements": [
    {"series": "Response", "x": "Control", "value": 12.6, "error": 0.258, "error_kind": "sd", "n": 4,
     "values": [12.0, 12.4, 12.8, 13.2], "source_rows": [2, 3, 4, 5],
     "source": {"file": "demo.csv", "rows_1based": [2, 3, 4, 5], "column": "value", "aggregate": "mean"}}
  ],
  "formats": {"svg": "figures/demo_bar.svg", "png": "figures/demo_bar.png", "pdf": "figures/demo_bar.pdf"},
  "validation": {"ok": true, "errors": [], "warnings": [], "stats": {"elements_checked": 3, "mismatches": 0}}
}
```

## 方法要点

- **数据→图元映射**：柱状图按 x 聚合，支持 `mean`/`median`/`sum`/`min`/`max`/`count`，误差线可设 SD/SE；多系列柱使用共享类别顺序与分组偏移。manifest 保留逐行源值，`validate` 按同一聚合方式重算，并核对完整分组行、n 和热图单元格。
- **坐标尺度**：`x_scale`/`y_scale`（或 `xscale`/`yscale`）支持 `linear`/`log`；log x 用于 line/scatter，log y 用于 bar/line/scatter/box。不可表示的非正显示值会报错，下端跨零的对数误差线会记录 warning。
- **可编辑性与校验**：SVG 文本保留为 `<text>` 并写 `font-family`；标题、含单位的轴文字和实际应有的系列/列文字按完整文本检查。单系列图检查 y 轴文字，多系列值图检查图例，箱线/热图检查列标签，不再要求不存在的图例；PNG/PDF 检查真实文件与格式文件头。
- **原位改图与版本一致性**：`edit-svg` 只改匹配的文本内容/属性，不重排其余节点；跨 `<tspan>` 替换也保留全部节点及 id/style/位置属性。每个操作有 `applied` 与实例前后值；`--manifest` 同步标题、x/y 轴显示文字、系列名和 `edit_history`，同时把 `formats.svg` 切到 edited SVG、旧 PNG/PDF 置空并使旧校验过期。`export --manifest` 登记真实导出路径，`validate` 将最新报告写回 manifest；最终结果必须引用编辑后文件。
- **字体回退**：配置字体 → DejaVu Sans → Noto Sans CJK SC → 文泉驿 → 微软雅黑 → SimHei；无中文字体时在 `uncertainty` 中标注。

## 适用边界

- 不负责统计方法选择与显著性计算（只照 task.md 给定结果标注）；不负责实验设计。
- 复杂机制示意图（非数据驱动）不在 `plot` 能力内；此时应使用 `edit-svg` 对给定源图做保留结构修改，或在 `uncertainty` 中说明能力边界。
- 隐藏的 3 个正式案例由平台提供，本目录不含任何正式答案。

## 自检

```bash
python scripts/figtool.py --self-test        # 合成数据：聚合/分组/log、SVG 结构编辑、box/heatmap、导出守卫
python scripts/verify_contract.py --self-test
# 仓库级集中回归（同样仅用合成数据，不是正式案例）：
python ../../tests/audit_figtool.py
```
