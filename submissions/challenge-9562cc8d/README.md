# 科研数据可视化

Challenge `challenge-9562cc8d`。以自包含 `figtool.py` 为主，提供生成、SVG 保留结构编辑、导出和 manifest 逐元素验证。

## 依赖与接口

必需 Python 标准库与 matplotlib；既有 SVG 转 PNG/PDF 可依次使用 cairosvg、rsvg-convert、Inkscape 或 ImageMagick。无渲染器时必须诚实 partial，不能伪造导出件。

```bash
python scripts/figtool.py inspect --input /input
python scripts/figtool.py plot --data CSV --spec spec.json --out DIR --formats svg,png,pdf
python scripts/figtool.py edit-svg --svg IN --ops ops.json --out OUT [--preview-dir DIR] [--manifest JSON]
python scripts/figtool.py export --svg IN --out DIR --formats png,pdf [--manifest JSON]
python scripts/figtool.py validate --manifest JSON [--data CSV] [--svg FILE]
python scripts/figtool.py --self-test
```

`plot` 输出 `figures/<name>.svg|png|pdf` 与 `<name>.manifest.json`，并自动重算验证。SVG 文字保留 `<text>`，PDF 使用 TrueType；manifest 记录源文件、1-based 物理行、列、图元值、聚合、n、误差线、坐标、样式和导出文件。

## 图型与数据先决条件

| 问题 | 合适图型 | 必要检查 |
|---|---|---|
| 类别间聚合比较 | `bar` | x 为类别，y 为数值；重复观测可聚合，摘要行无原始重复时不虚构误差 |
| 有序时间/剂量趋势 | `line` | x 顺序、尺度和单位明确；同 x 多系列须区分 |
| 两连续变量关系 | `scatter` | 展示源点，避免仅以拟合线替代数据；相关不称因果 |
| 分布与离群 | `box` | 各组数值与 n 足够；保留真实离群点 |
| 类别×数值矩阵 | `heatmap` | 每格按组均值，全缺失格为 null；色标单位在图注说明 |

`bar/line/scatter` 的 y 数组是一列一个系列；`box/heatmap` 可用多个数值列。长表与宽表转换属于数据准备，必须在 change_records 记录，不能把缺失类别补成 0。figtool 会排除无法解析的 y 数值，最终解释需检查 n 与缺失情况。

## spec 核心

```json
{
  "name": "response_by_group",
  "chart": "bar",
  "title": "Synthetic response by group",
  "x": {"column": "group", "label": "Group"},
  "y": [{"column": "response", "label": "Response", "unit": "mg/L"}],
  "aggregate": "mean",
  "error": "sd",
  "x_scale": "linear",
  "y_scale": "linear",
  "formats": "svg,png,pdf",
  "style": {"font_size": 10, "dpi": 300, "figsize": [6.4, 4.2]}
}
```

聚合为 mean/median/sum/min/max/count；误差为 `sd`、`se` 或 `none`，样本 SD 使用 n-1，SE=SD/√n。样本 SD/SE 在 n=1 时未定义，工具会拒绝把它写成 0；单观测组必须显式设 `error:"none"` 并在图注披露 n。`y_label` 可显式设置；轴单位来自 x/y spec。log x 仅 line/scatter，log y 要求可显示正值；误差下端跨零会在 manifest 警告，不能改写数据。

## 可读性、色盲友好与图注

- 默认蓝/橙/绿/红/紫等调色板，不把红绿作为唯一分类编码；用直接标签、图例文字、线型/点型等冗余编码。字体、字号、对比度和尺寸按输出媒介检查。
- 轴写变量与单位，尺度/截距不得误导；标题、显著性和样本量只能来自数据或 task。图注说明来源、n、聚合、误差线、单位、缩写、缺失处理与局限。
- 导出规格以 task 为准：SVG 可编辑、PNG 指定 DPI/尺寸、PDF 字体嵌入。文件名与 manifest formats 一致，旧导出不能在编辑后继续充当当前版本。

## manifest 验证与 SVG 编辑

`validate` 逐元素回查 CSV：折线/散点核对行/列/x/y，柱图按声明聚合并核对完整源行、n 和 SD/SE，热图逐格重算；同时核对 SVG 标题、含单位轴文字和实际系列/列标签，检查 PNG/PDF 文件存在与文件头。任何 `validation.ok:false` 都需修正或标 partial。

`edit-svg` 支持 set_text、replace_text_all、set_attr、set_style、remove，保留 DOM 节点与属性并记录每个 op。加 `--manifest` 同步文本角色与 edit_history，旧 PNG/PDF 置空且校验过期；随后必须 export edited SVG 并重新 validate。改数据几何时用 plot 重绘而非 DOM 伪装。

## 契约交付与测试

所有 spec/ops 与 bundle 写 `/app/work`，图和 manifest 写 `/app/output`。先 `finalize_result.py --init`，最终用真实 sources、uncertainty、change_records、artifacts 和 `--bundle` 生成 `/app/output/result.json`，保留全部契约字段。

```bash
python -B scripts/figtool.py --self-test
python -B ../../tests/audit_buct_data.py
```

本包纯文本，不含正式图稿答案、密钥或缓存。
