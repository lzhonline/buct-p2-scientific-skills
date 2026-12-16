---
name: verifiable-scientific-visualization
description: 科研数据可视化。当任务要求根据科研表格选择并生成柱状、折线、散点、箱线或热图，编辑既有 SVG，规范坐标轴、单位、误差线、色盲友好配色、图注和导出，并逐图元验证源数据 manifest 时使用。
---

# 科研数据可视化

主工具为 `scripts/figtool.py`。目标不是仅得到一张图片，而是让图型、数据结构、视觉编码、图注、导出件与 manifest 形成可复核链条。提交包只含文本；运行时图片放 `/app/output`。

## 运行契约

- 先读 `/input/case.json` 和 `/input/task.md`，盘点 `/input` 源数据、既有 SVG、模板与提交规格。中间 spec/ops/bundle 写 `/app/work`，最终文件写 `/app/output`，必须有 `/app/output/result.json`。
- 盘点后尽早建立契约化兜底：
  ```bash
  python /skills/weekly-skill/scripts/finalize_result.py --case /input/case.json --out /app/output --init
  ```
- 最终写 `/app/work/results_bundle.json` 并执行：
  ```bash
  python /skills/weekly-skill/scripts/finalize_result.py --case /input/case.json --out /app/output --bundle /app/work/results_bundle.json
  ```
- 保留全部契约字段、原始 `output_contract` 和 `case_id`；未生成或无法验证的字段为 `null` 并诚实标为 partial/insufficient_evidence/failed。填写真实 `sources`、`uncertainty`、`change_records`、artifacts，不能编造平台分数、导出成功或统计显著性。

## 标准流程

1. **图型与数据结构**：先区分类别比较、连续趋势、两个连续变量关系、分布与矩阵。一行一个观测时保留重复以计算聚合/误差；一行一个组别摘要时不可虚构 SD/SE，必须显式设 `error:"none"` 并披露 n=1；宽表多变量与长表多系列要在 spec 中明确。不要为了视觉效果删除异常或缺失。
2. **写 spec 并生成**：
   ```bash
   python /skills/weekly-skill/scripts/figtool.py inspect --input /input
   python /skills/weekly-skill/scripts/figtool.py plot --data /input/source.csv \
     --spec /app/work/spec.json --out /app/output --formats svg,png,pdf
   ```
   `bar` 适合类别聚合，`line` 适合有序/连续趋势，`scatter` 展示逐点关系，`box` 展示分布，`heatmap` 展示矩阵均值。柱图聚合必须明确 mean/median/sum/min/max/count；误差线只能是 SD、SE 或 none，图注写清定义、n 和聚合口径。
3. **视觉编码**：x/y 的 column、label、unit 明确，坐标尺度与数据范围相符；对数轴只表示正值，不能静默丢弃非正值。使用色盲友好的蓝/橙/绿等默认色，并同时用标签、线型、点型或直接标注承载信息，不只靠红绿差异。标题、图例、轴和显著性标记必须来自源数据或 task。
4. **既有 SVG 修改**：用 `edit-svg` 在原 DOM 上改文字、属性或样式，保留 `<text>/<tspan>` 和 id/style；加 `--manifest` 同步标题、轴与系列。修改数据点或面板结构时按新 spec 重绘，不能伪装成原图小编辑。
5. **导出与图注**：SVG 保持文字可编辑；PNG 按 task 指定 DPI，PDF 使用 TrueType。图注至少说明数据来源、变量/单位、样本量、聚合与误差线定义、缩写及必要的不确定性；图上没有计算依据时不加显著性结论。渲染器不可用时交真实 SVG 并标 partial，不以旧 PNG/PDF 冒充新图。
6. **逐元素验证**：每次生成、编辑和导出后运行：
   ```bash
   python /skills/weekly-skill/scripts/figtool.py validate \
     --manifest /app/output/figures/figure.manifest.json --data /input/source.csv \
     --svg /app/output/figures/figure.svg
   ```
   验证每个图元的源文件、1-based 物理行、列、数值，柱图聚合/n/SD/SE/完整源行，热图逐格，SVG 标题/轴/图例文字和真实导出文件。`validation.ok` 必须为 true；编辑后旧校验过期，需针对 edited SVG 重新导出和验证。
7. **交付**：manifest 与图注/报告纳入结果证据，change_records 记录 spec、编辑、导出与验证。最终 `--bundle`，不得遗漏未映射字段或隐藏警告。

## 自检

```bash
python /skills/weekly-skill/scripts/figtool.py --self-test
python /skills/weekly-skill/scripts/verify_contract.py --self-test
```

合成自检覆盖聚合、误差线、分组、对数轴、SVG 结构编辑、箱线/热图和导出守卫。无正式答案或凭据。
