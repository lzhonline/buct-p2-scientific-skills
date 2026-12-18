---
name: master-native-academic-slide-adaptation
description: 学术 PPT 模板与格式适配（ppt-710fbc72）。基于真实 master/layout/placeholder 继承构建或改编全册，统一字体、主题颜色、版式和图像几何，批量检查文字溢出与页面漂移，并通过真实导出渲染验收；保留证据、版本和诚实 partial。
---

# 模板原生继承与全册格式适配

## 目标与边界

模板适配不是把每页截图贴进新 deck，也不是逐页手工涂成相似颜色。必须保留真实 slide master、layout、theme 和 placeholder 的继承关系，使标题、正文、页脚等仍可在 PowerPoint 中编辑。单页好看不够，还要全册批量一致并完成真实导出渲染。

## 1. 盘点模板与全册内容

```bash
python /skills/weekly-skill/scripts/verify_contract.py --print-fields --case /input/case.json
python /skills/weekly-skill/scripts/finalize_result.py --case /input/case.json --out /app/output --init
python /skills/weekly-skill/scripts/slidetool.py inspect --pptx /input/template.pptx --out /app/work/template_inspect.json
# 若有起始稿，也 inspect start.pptx
```

建立 `/app/work/format_inventory.json`：

- 每个 master/layout 的真实名称、所属关系、placeholder idx/type/name、继承位置与尺寸；
- theme 字体/颜色方案、页面尺寸、页脚和编号规则；
- 每页稳定 id、layout、placeholder 映射、直接格式覆盖、图片宽高、文本量和图表类型；
- 任务要求保留的 logo、页眉页脚、特定布局与禁止改动项。

layout 名称必须精确匹配（忽略大小写），缺失时停止或标 partial，不静默换成“差不多”的布局。仅复制某页背景图片不算继承模板。

## 2. 先写全册 plan 和格式映射

每页在 `plan.json` 中写唯一 `id`、页级 `claim`、非空 `sources`、目标 `layout`、正文与 notes；`meta.version` 标识本轮模板适配版本，`meta.max_slides` 限制正文页数。可用 `slide_id`/单用 `evidence` 兼容旧计划。实际 build/adapt/audit 计划还须带与 sources 完全相同的 evidence 镜像，供原 slidetool 生成来源页脚；镜像漂移会验证失败。

模板适配不得丢掉内容锚点。正式论文转 PPT 必须声明 `evidence_requirements.source_content=required`，为 claim/source 写 `page`、`evidence_quote`、必要的显式 `claim_quote`、合法的 `expected_numbers` 和 figure/table 标识；只有路径和页码的旧计划为 `legacy_structure_only`，不能冒充正式内容验收。

另写 `/app/work/layout_map.json`：每页 id → master/layout → title/body/picture/footer placeholder idx。不能让正文落到页脚 placeholder，也不能因某页内容多就任意缩小字号。内容过多优先删减、分页（上限允许时）或改选模板中真实存在的 layout。

```bash
python /skills/weekly-skill/scripts/evidence_map.py validate \
  --plan /app/work/plan.json --root /input --out /app/output/evidence_map.json
```

该步骤直接读取 TXT/MD/JSON，PDF 用环境 `pdftotext` 按 form-feed 页边界核对；quote 在空白归一化后精确包含。expected_numbers 仅接受无逗号或合法千分位分组，可带符号/小数/指数；非法期望报 `invalid_number_syntax`，`1,2`、`12,34`、`1,234,56` 不拆成子串误配。`page_mismatch`、`quote_not_found`、`expected_numbers_missing`、`source_unsupported` 独立报告。pdftotext 缺失是 `unexecuted`，claim 为 `unverified`；required evidence 下不能 pass。

锚点全过仅为 `anchors_verified`；完整规范化 claim 必须出现在同页 evidence quote 或显式 claim_quote 才是 `textually_supported`。paraphrase/数字相关但未证明文字包含为 `anchors_verified_semantics_unverified`，部分来源文字支持为 `partially_textually_supported`，其余为 unsupported/unverified；现代可选计划也不能凭无关锚点取得 all_pass=true。improves 对 did not improve 报 `negation_mismatch`。报告及每页显式 `semantic_entailment=unverified`；即使 `textual_support_verified=true` 也不证明语义、科学真实性、master 继承、字体替换、视觉一致或渲染正确。可选 `narrative_checks.page_map` 检查 problem/method/results/limitations/conclusion 的显式页面覆盖和跨页重复 notes，无证据为 partial，不靠标题关键词机械判断叙事。

## 3. 在真实模板上 build/adapt

```bash
python /skills/weekly-skill/scripts/slidetool.py build \
  --plan /app/work/plan.json --template /input/template.pptx --out /app/output/deck.pptx --root /input
# 对给定起始稿原位适配：
python /skills/weekly-skill/scripts/slidetool.py adapt \
  --start /input/start.pptx --plan /app/work/plan.json --out /app/output/deck.pptx --root /input
```

- `build` 从模板保留 masters/layouts/theme，按 layout 新建可编辑页面；默认删除模板示例页。
- `adapt` 保留起始稿非占位符对象并替换已规划占位符；完整 plan 必须包含需保留的文本，避免旧内容被意外清空。
- 标题/正文优先使用继承样式。确需局部覆盖字体、字号或颜色时记入 format change record，不得意外覆盖全册 theme。
- 图片使用原始像素宽高比缩放到目标框，居中且不拉伸；图文同页保留独立栏位。裁切若会去掉坐标、误差线、logo 或署名则禁止。相对路径在 evidence_map、build/adapt、audit 中使用同一 `--root`，不按进程 CWD 猜测。
- 示意图、论文原图、数据重绘图在 plan 中分别标 origin/caption；格式统一不能把示意图伪装成实验结果。

## 4. 全册批量一致性检查

逐页输出 `/app/work/format_audit.json`，至少比较：

1. 页面尺寸、master/layout 名称、placeholder idx/type 与 layout_map 一致；
2. 标题、正文、页脚的实际字体字号和颜色是否来自预期继承或白名单覆盖，中文/拉丁字体回退是否可见；
3. 主题色是否来自 theme，不使用一页一个近似色；logo、页码和页脚位置是否全册一致；
4. 所有图片显示宽高比是否与源图一致，图文框是否相交，对象是否越出页面；
5. 每页文本框垂直/水平溢出风险、异常小字号、空标题、遗留模板示例文字；
6. 同类页面的标题层级、留白、图注和来源位置是否一致。

`slidetool audit` 提供计划漂移、文本边界/行高的静态估算和图片哈希检查；它不是完整 PowerPoint 排版引擎，也不能自动证明所有继承关系正确。需结合 inspect、OOXML/对象模型核对和导出预览。

若保留或新增原生 chart，`native_chart_checks` 会验证每个系列的 sheet/range、缓存点数及 externalData → `ppt/embeddings` workbook 关系，并用 openpyxl 逐项比较缓存数值/字符串与 workbook（日期按 Excel epoch 解释）。缓存或 workbook 任一篡改均失败；缺 openpyxl 为 `unexecuted`，不能标绑定通过；无原生 chart 是 `informational`。图例、轴、字体和配色仍需渲染复核。

## 5. 审计、真实导出与视觉验收

```bash
python /skills/weekly-skill/scripts/slidetool.py audit \
  --pptx /app/output/deck.pptx --plan /app/work/plan.json --out /app/output/audit.json --root /input
python /skills/weekly-skill/scripts/slidetool.py render \
  --pptx /app/output/deck.pptx --outdir /app/output/previews --dpi 110
# render 后重跑 audit，以读取对应 render.json/PNG：
python /skills/weekly-skill/scripts/slidetool.py audit \
  --pptx /app/output/deck.pptx --plan /app/work/plan.json --out /app/output/audit.json --root /input
```

逐页查看导出 PNG/PDF，重点检查：字体缺失或替换、CJK 断行、公式乱码、颜色偏差、图片拉伸、元素遮挡、文本裁切、页脚碰撞和不同 layout 间跳版。发现后修改 plan/格式映射并重新 build/adapt、audit、render。

`contact_sheet.png` 用真实逐页 PNG 生成，含页码、合理列数和等比缩略图；`render.json` 记录源图/缩略图/接触表真实宽高、状态和错误。PDF+PNG+接触表齐全才是 `success`，PDF-only 或 Pillow/接触表失败为 `partial`，无渲染器为 `failed`。最终 audit 的 `blank_page`/`edge_ink` 是辅助启发式，空白页失败、边缘墨迹需人工检查；没有 render.json 时为 `unexecuted`，并非视觉通过。

没有 LibreOffice 或 pdftoppm 时 `render` 返回非零；将状态保留为 `partial`，uncertainty 写明“未完成真实导出视觉验收”。不得生成空白 PNG、把静态检查称作渲染，或声称在 PowerPoint 中验证过。

## 6. 交付与版本

results bundle 列出 deck、evidence_map、audit、format_audit、真实预览和字体/格式回退记录，再执行：

```bash
python /skills/weekly-skill/scripts/finalize_result.py --case /input/case.json \
  --out /app/output --bundle /app/work/results_bundle.json
```

模板无法读取、指定 layout 不存在、关键字体不可用或部分页面未适配时，记录已完成/未完成页面，不宣称全册 success。清理 `__pycache__`；提交包保持纯文本，所有二进制只放运行时输出。
