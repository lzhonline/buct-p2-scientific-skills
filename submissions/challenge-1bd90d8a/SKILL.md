---
name: scientific-data-figure-studio
description: 科研数据图表生成与编辑（科研绘图方向，Harbor Skill-Authoring）。当任务要求从源数据生成柱状/折线/散点/箱线/热图，或对既有 SVG 图稿做保留结构的改图，并交付可编辑源文件（SVG）+导出件（PNG/PDF）+源数据↔图元映射时使用。提供 scripts/figtool.py 与契约守卫。
---

# 科研数据图表生成与编辑 Skill

交付的不是"一张好看的图"，而是：**图上每个图元能回到源数据字段**、**标注与图例和数据一致**、**源文件可继续编辑**、**导出件符合投稿要求**、**改动有记录**。

## 运行环境（Harbor 契约）

- Skill 安装于 `/skills/weekly-skill`；输入为 `/input/case.json`、`/input/task.md` 及 `/input` 下的源数据（CSV/TSV）、既有 SVG/图片、模板说明等。
- 工作目录 `/app/work`；最终产物写 `/app/output`（含 `result.json`，保留 `case_id` 与全部 `output_contract` 字段、`status`、`sources`、`uncertainty`、`change_records`）。
- 预算：64 次模型请求 / 900 秒 / 每回复 16384 tokens；先保存诚实中间产物，再增量完善。
- 资源限制：≤50 个 UTF-8 文本文件、单文件 ≤500 KB、总量 ≤2 MB、无符号链接。**提交包是纯文本，不放二进制图；二进制预览是运行时产物，放 `/app/output`。**

## 标准流程

1. **读题与盘点**（不猜文件内容）
   ```bash
   cat /input/task.md; cat /input/case.json
   python /skills/weekly-skill/scripts/verify_contract.py --print-fields --case /input/case.json
   python /skills/weekly-skill/scripts/finalize_result.py --case /input/case.json --out /app/output --init
   python /skills/weekly-skill/scripts/figtool.py inspect --input /input
   ```
   找出：绘图工单（如 `source_value_chart`）/ 图型与面板要求 / 要用的源数据列与单位 / 是否给定起始 SVG 或模板 / 字体与导出规范。

2. **从源数据生成图**：按工单写 `/app/work/spec.json`（示例见 `examples/minimal_example.md`），调用：
   ```bash
   python /skills/weekly-skill/scripts/figtool.py plot \
     --data /input/<source>.csv --spec /app/work/spec.json --out /app/output --formats svg,png,pdf
   ```
   产出 `figures/<name>.svg|png|pdf` + `figures/<name>.manifest.json`（逐图元记录源文件 / 1-based 物理行号 / 列 / 数值；柱状图按 x 聚合，记录 n、聚合值、误差线、分组横向位置与逐行源值）。多系列柱状图共享类别顺序并并排显示；`plot` 结束时会自动重算数据、检查 SVG 文字和实际导出文件。

3. **对既有 SVG 改图（保留来源与结构）**：根据 task.md 写 `/app/work/ops.json`，在原 SVG 的 DOM 上原地改，不重绘、不转曲：
   ```bash
   python /skills/weekly-skill/scripts/figtool.py edit-svg \
     --svg /input/<figure>.svg --ops /app/work/ops.json --out /app/output/figures/<name>.edited.svg \
     --preview-dir /app/output/previews \
     [--manifest /app/output/figures/<name>.manifest.json]
   ```
   支持 `set_text`（精确/包含）、`replace_text_all`、`set_attr`（按 `id` 改 fill/stroke 等）、`set_style`、`remove`；每个操作记录 `applied` 次数与实例前/后值，未匹配会显式给出 warning。文字替换保留 `<text>`/`<tspan>` 节点及其 id、style、位置属性，跨 `tspan` 匹配也不清空 DOM。加 `--manifest` 可同步 `title`、x/y 轴显示文字与系列名，并把记录追加到 `edit_history`；未加则需手动同步，否则 `validate` 会报文字缺失。

4. **导出与检查（改图后必须针对 edited SVG）**
   ```bash
   python /skills/weekly-skill/scripts/figtool.py export \
     --svg /app/output/figures/<name>.edited.svg --out /app/output/figures \
     --formats png,pdf --manifest /app/output/figures/<name>.manifest.json
   python /skills/weekly-skill/scripts/figtool.py validate \
     --manifest /app/output/figures/<name>.manifest.json --data /input/<source>.csv \
     --svg /app/output/figures/<name>.edited.svg
   ```
   `edit-svg --manifest` 会把 `formats.svg` 切到 edited SVG、把旧 PNG/PDF 置空并将旧校验标为过期；`export --manifest` 只登记本次真实生成的导出件；`validate` 将最新报告写回 manifest。若渲染器不可用，交付 edited SVG 并把结果标为 `partial`，不得拿编辑前 PNG/PDF 冒充。
   校验：manifest 数值/聚合方式/误差线与 CSV 重算一致，并核对聚合元素的完整 x 分组源行与 n；热图逐单元格重算均值（全缺失单元格须为 `null`）。编辑后 SVG 中仍存在 `<text>`，新标题/轴标签及实际应有的系列或列文字都在；箱线图/热图不会被误要求出现不存在的图例。PNG/PDF 还检查存在性、非空与文件头。若图上要标注单位、显著性、样本量，必须来自源数据或 task.md，不得自行编造。

5. **组装 `result.json` 并复核**：写 `/app/work/results_bundle.json`（见 README），然后：
   ```bash
   python /skills/weekly-skill/scripts/finalize_result.py --case /input/case.json --out /app/output --bundle /app/work/results_bundle.json
   ```
   契约中的叙述字段（如 `summary`）放进 bundle 的 `overrides`。退出码 0 才算交付完成。

6. **清理**：删除 `__pycache__`、临时文件；确保 `/app/output` 无账号凭据或 API Key。

## 脚本参考

```text
figtool.py
  inspect  --input DIR
  plot     --data CSV --spec JSON --out DIR [--formats svg,png,pdf]
  edit-svg --svg IN --ops JSON --out OUT [--preview-dir DIR] [--manifest JSON]
  export   --svg IN --out DIR [--formats png,pdf] [--manifest JSON]
  validate --manifest JSON [--data CSV] [--svg FILE]
  --self-test
verify_contract.py --case FILE --result FILE [--out-dir DIR] | --print-fields --case FILE | --self-test
finalize_result.py --case FILE --out DIR (--bundle JSON | --init) [--check-only]
```

## spec.json（plot）字段

| 字段 | 说明 |
|---|---|
| `chart` | `bar`（按 x 聚合，带 SD/SE 误差线）、`line`、`scatter`、`box`、`heatmap` |
| `x` | 列名，或 `{column,label,unit}` |
| `y` | 一个或多个 `{column,label,unit}`（`bar/line/scatter` 每个是一系列；`box/heatmap` 用多列） |
| `title` | 图题（写结论式标题时也必须与数据一致） |
| `aggregate` | bar 的聚合方式：`mean`（默认）/`median`/`sum`/`min`/`max`/`count`；未知值会报错，不再回退为均值 |
| `error` | `sd`（默认）/`se`/`none`；按组内原始重复值计算样本 SD，SE=SD/√n |
| `x_scale` / `y_scale` | `linear`（默认）/`log`（别名 `xscale`/`yscale`）；log x 仅用于 line/scatter |
| `y_label` | 可选 y 轴显示文字（别名 `ylabel`）；默认由首个 y 系列的 label/unit 组成 |
| `style` | `font`、`font_size`、`figsize`、`palette`、`dpi`、`x_rotation`、`grid` |
| `formats` | `svg,png,pdf` |

## 图表规范与限制

- **可编辑**：SVG 使用 `svg.fonttype='none'`（文字保留 `<text>`）；PDF 使用 TrueType 嵌入（`pdf.fonttype=42`）。
- **中文标注**：按配置字体 → DejaVu Sans → Noto Sans CJK SC → 文泉驿 → 微软雅黑 → SimHei 的回退顺序选择；若环境无中文字体，`validate` 会通过文字存在性检查，但你应在 `uncertainty` 中说明预览可能显示方块，必要时改用英文标注并把中文放图注。
- **显示支持**：不依赖绘图库之外的服务；`matplotlib` 缺失时 `plot` 返回失败并给出原因（不要让 Agent 编造图片）。
- **对数轴**：line/scatter 的 x/y 及 bar/box 的 y 数据必须可由正数表示；非正 y 值会明确报错。误差线下端跨零时保留源误差值，在 manifest `warnings` 记录预览裁切，不伪造数据。
- **改图边界**：`edit-svg` 只做 DOM 级文字/属性/样式/删除操作，不生成新几何；若任务要求重排面板或改数据点，应先用 `plot` 按新规格重绘并保留 manifest。
- **不负责**：统计方法本身是否成立（由数据分析方向负责）、实验设计。显著性标注只能照 task.md 给定结果写入。

## 自检

```bash
python /skills/weekly-skill/scripts/figtool.py --self-test
python /skills/weekly-skill/scripts/verify_contract.py --self-test
```
