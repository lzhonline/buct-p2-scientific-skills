---
name: instruction-bound-slide-editing
description: 学术 PPT 生成与局部编辑（ppt-6ad93034）。把每轮自然语言指令约束到指定页、形状、图表和文字，保持未指名内容不变；绑定图表数据与工作表/系列，保存逐轮 before/after diff、版本快照和可执行回退，并完成证据、审计与渲染检查。
---

# 指令约束的学术 PPT 生成与编辑

## 核心原则

编辑任务的最小交付不是“新 deck 看起来更好”，而是**指名的变化发生、未指名的内容保持不变、每轮可解释且可撤销**。禁止借局部改字机会重排全册、替换模板或重写无关讲稿。图表换数必须同时维护数据绑定与视觉呈现，不能只改图表标题中的数字。

## 初始化与输入清单

```bash
python /skills/weekly-skill/scripts/verify_contract.py --print-fields --case /input/case.json
python /skills/weekly-skill/scripts/finalize_result.py --case /input/case.json --out /app/output --init
python /skills/weekly-skill/scripts/slidetool.py inspect --pptx /input/start.pptx --out /app/work/start_inspect.json
```

先写 `/app/work/inventory.json`：每页稳定 `id`、原标题、layout、placeholder idx、形状 name/id/type、图表关系、图片哈希、备注哈希。记录任务给出的目标页/对象、允许改动范围、必须保留项和页数上限。输入只有模板时用 `build`；有起始稿且要求编辑时以 `adapt` 或受控的 python-pptx 局部编辑保留原对象。

立即保留初始副本 `/app/work/versions/v0/start.pptx`。版本快照、计划和 diff 均为工作产物，最终只交付题目要求与真实生成的文件。

## 每轮编辑协议

### 1. 将指令变成 scoped operation

在写文件前记录 `/app/work/versions/vN/operation.json`：

- `instruction`：本轮用户原话；
- `targets`：稳定 slide id + shape id/name/placeholder idx 或 chart series；
- `action`：replace_text / replace_figure / update_chart_data / change_layout / add_slide 等；
- `preserve`：未指名页面、非目标形状、母版、动画、备注等；
- `expected_diff`：允许变化的 XML 部件/页面清单。

目标不明确时不能猜测扩张范围。若输入和指令不足以安全执行，保留 `partial` 并在 uncertainty 指出缺失对象或数据。

### 2. 同步更新 slide plan 与证据

`plan.json` 每页使用唯一 `id`、`claim`、非空 `sources`、`notes`，`meta.version` 每轮递增。版本历史记录 `version`、`parent_version`、目标与变更理由；保留 `change_records`。验证器兼容旧计划的 `slide_id` 和 `evidence`。实际交给 slidetool 的计划必须另带与 `sources` 完全相同的 `evidence` 镜像，否则原工具不会生成证据页脚；两字段漂移会验证失败。

若任务声明 required evidence，或本轮涉及正式论文转 PPT，设置 `evidence_requirements.source_content=required`，并在局部编辑前后都保留 `page`、`evidence_quote`、必要的显式 `claim_quote`、合法的 `expected_numbers` 与 figure/table 锚点。不能只更新标题数字而不核对来源；无锚点的旧合成计划只会标 `legacy_structure_only`。

```bash
python /skills/weekly-skill/scripts/evidence_map.py validate \
  --plan /app/work/versions/vN/plan.json --root /input \
  --out /app/work/versions/vN/evidence_map.json
```

图表更新至少提供一个数据文件定位，如 `results.xlsx#Sheet1!B2:C8` 或 `series.csv#series=treated`。若同时引用论文原图，保留图号。内容验证直读 TXT/MD/JSON，PDF 用环境 `pdftotext` 按 form-feed 页边界核对；其他格式声明内容锚点时明确 `source_unsupported`。引文按规范化空白精确包含，数字按完整数值 token 比较。数字仅允许无逗号或合法千分位分组，可带符号/小数/指数；非法期望报 `invalid_number_syntax`，`1,2`、`12,34`、`1,234,56` 不得拆成子串匹配。工具缺失为 `unexecuted`/`unverified`，required evidence 不得 pass。

所有锚点通过只得到 `anchors_verified`；完整规范化 claim 必须包含在同页 evidence quote 或显式 `claim_quote` 中才是 `textually_supported`。paraphrase/仅数字相关为 `anchors_verified_semantics_unverified`，部分来源达到文字包含为 `partially_textually_supported`，其余为 `unsupported`/`unverified`。显式 improves 与 did not improve 冲突报 `negation_mismatch` 并失败。required 及现代可选计划都不能凭无关锚点取得 `all_pass=true`。

报告及每页显式 `semantic_entailment=unverified`；`all_pass`、`source_content_verified` 或 `textual_support_verified` 均不证明语义蕴含、科学结论或图表实际绑定正确。可选 `narrative_checks.page_map` 对 problem/method/results/limitations/conclusion 做显式页面覆盖检查，并检查跨页重复 notes；局部编辑要保留未指名映射，无内容证据为 `partial`，不能靠标题关键词判定叙事质量。

### 3. 执行局部 build/adapt/edit

```bash
python /skills/weekly-skill/scripts/slidetool.py adapt --start /app/work/versions/vN/before.pptx \
  --plan /app/work/versions/vN/plan.json --out /app/work/versions/vN/after.pptx --root /input
```

`adapt` 会按完整 plan 重写已覆盖页面的标题、正文、备注和可选图，并清空计划未提供的旧占位符文字。相对图片路径与 evidence_map 使用同一个 `--root`；未传时按 plan 目录解析。因此局部编辑时 plan 必须包含所有需要保留的占位符内容；它不是任意单形状补丁器。只改一个图表或内部形状时，使用受控 python-pptx/XML 编辑并保持其他部件不动，再将实际结果回写 plan。不得为了套工具而重建整页。

图表数据绑定要同时核对：

1. chart plot 中各系列的 category/value 公式指向预期 workbook、sheet、range；
2. 内嵌 workbook 对应单元格已更新，缓存值与显示一致；
3. 系列顺序、颜色、图例和轴标题未因数据替换错位；
4. 数据文件定位、图表数值与页面 claim 一致。

只改缓存、只改嵌入工作簿或只放一张新截图都不是完整的数据绑定更新。无法编辑原生图表时可明确降级为图片，但必须记录可编辑性损失并标 `partial`，不能隐瞒。

`slidetool audit` 的 `native_chart_checks` 会逐个 chart/series 输出 `c:f` 的 sheet/range、缓存值和逐单元格 comparison。externalData 必须是内部 package 关系并解析到真实 `ppt/embeddings/*.xlsx|xlsm`；公式必须是有效 A1 引用，缓存 `ptCount`、实际点数和 range 单元格数必须一致。openpyxl 负责比较数值/字符串，日期按 Excel epoch 转换；缓存或 workbook 任一方被篡改都会失败。若未安装 openpyxl，结构和缓存检查仍执行，但 workbook comparison 标 `unexecuted`，audit 返回非零；无原生图表仅为 `informational`。

### 4. 生成逐轮 diff 与回退点

每轮保存：

```text
versions/vN/
├── before.pptx
├── after.pptx
├── plan.json
├── operation.json
├── evidence_map.json
├── diff.json
└── audit.json
```

`diff.json` 至少列出 before/after SHA-256、实际变化页和形状、文本 before/after、图表数据范围、图片哈希、notes/layout/master 是否变化。将 `actual_diff` 与 `expected_diff` 对比；任何未授权变化都回退到 `before.pptx`，修正操作后重跑，而不是修改 diff 描述掩盖。

回退时复制目标版本的真实快照为新的工作版本，例如 `v5` 回退到 `v2`，其 `parent_version: v4`、`rollback_to: v2`，保留中间历史。不要删除失败版本，也不要把“重新生成相似稿”冒充精确回退。

### 5. 审计与渲染每一轮

```bash
python /skills/weekly-skill/scripts/slidetool.py audit \
  --pptx /app/work/versions/vN/after.pptx --plan /app/work/versions/vN/plan.json \
  --out /app/work/versions/vN/audit.json --root /input
python /skills/weekly-skill/scripts/slidetool.py render \
  --pptx /app/work/versions/vN/after.pptx --outdir /app/work/versions/vN/previews --dpi 110
# render 后再 audit，可把对应 render.json/PNG 指标纳入报告：
python /skills/weekly-skill/scripts/slidetool.py audit \
  --pptx /app/work/versions/vN/after.pptx --plan /app/work/versions/vN/plan.json \
  --out /app/work/versions/vN/audit.json --root /input
```

渲染成功产物包含逐页 PNG、带页码和等比缩略图的 `contact_sheet.png` 以及记录真实尺寸/状态/错误的 `render.json`。只有三者齐全才是 `success`；PDF-only 或 Pillow/接触表失败为 `partial`，无 LibreOffice/pdftoppm 为 `failed`。audit 对可获得的对应 PNG 记录 `blank_page`、`edge_ink` 和 ink ratio；空白页失败，边缘墨迹需人工复核。没有渲染记录时是 `rendered_image_checks.status=unexecuted`，不是视觉通过。

最终轮通过后才复制为 `/app/output/deck.pptx` 和对应报告。渲染不可用、图表缓存无法核验、局部编辑工具不支持某对象时均如实记录；静态 audit 通过不等于视觉验收或数据绑定已证实。

## 最终交付

在 results bundle 附 `deck`、`evidence_map`、最终 `audit`、逐轮 `change_records`/diff 摘要和真实预览，执行：

```bash
python /skills/weekly-skill/scripts/finalize_result.py --case /input/case.json \
  --out /app/output --bundle /app/work/results_bundle.json
```

保留初始 `--init` 的诚实 partial 语义；若只完成部分指令，results 明确列出 completed_operations 和 remaining_operations，不用 `success` 覆盖未做事项。清理缓存，不提交任何 PPTX 二进制到 Skill 包。
