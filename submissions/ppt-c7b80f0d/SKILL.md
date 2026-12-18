---
name: paper-to-claim-evidence-slides
description: 论文转学术 PPT（ppt-c7b80f0d）。面向组会、答辩与评审，把论文重构为听众可跟随的主张主线；逐页绑定论文页码、章节、图表或数据定位，区分论文原图、重绘图与示意图，写不复读页面的讲稿，并完成模板构建、审计和真实渲染。
---

# 论文主线重构与循证学术 PPT

## 交付目标

不是按论文摘要、方法、结果顺序逐段搬运，而是先回答“这位听众在这段时间后应相信什么、为什么”。最终每页只有一个可辩护的 `claim`，页内标题、要点、图表与口头讲解共同支持它；每个事实性主张都可回到论文的精确位置。

## 环境与诚实交付

- 输入位于 `/input`，工作文件位于 `/app/work`，交付位于 `/app/output`；先读 `task.md`、`case.json` 和全部论文/补充材料。
- 立即用 `finalize_result.py --init` 写契约形状的 `partial`。论文缺页、图不可读、证据不足、渲染工具缺失时保留 `partial` 或 `insufficient_evidence`，在 `uncertainty` 说明，不能将缺失内容补成事实。
- 提交包仅含文本。PPTX、PDF、预览图均为运行时产物，只写 `/app/output`。

## 执行流程

### 1. 建论文定位索引

```bash
python /skills/weekly-skill/scripts/verify_contract.py --print-fields --case /input/case.json
python /skills/weekly-skill/scripts/finalize_result.py --case /input/case.json --out /app/output --init
python /skills/weekly-skill/scripts/slidetool.py inspect --pptx /input/template.pptx --out /app/work/template.json
```

通读论文后，在 `/app/work/paper_index.md` 记录：研究问题、缺口、方法因果链、关键结果、反例/限制；每个条目附 PDF 页码、论文章节、图/表号和必要的原文短句。PDF 文件页序与印刷页码不同，要同时写清，例如 `PDF p.7 / printed p.5, Fig.3a`。补充材料标为 `Supplementary`，不能含糊写成主文图。

### 2. 先写论证主线，再分页

在 `/app/work/storyline.md` 写出一句话结论和 3–6 个必要论证步骤，按听众与时长重排：

- 组会优先方法决策、异常结果和可讨论的问题；
- 答辩优先问题—方法—证据—贡献—边界；
- 评审优先缺口、相对优势、可复现证据与风险。

随后写 `plan.json`。每页必须有稳定且唯一的 `id`、结论式标题、单一 `claim`、非空 `sources`、不复读正文的 `notes`；`meta.version` 记录计划版本，`meta.max_slides` 记录硬上限。为让原 slidetool 生成来源页脚，运行 build/adapt/audit 的计划还须把同一数组镜像到 `evidence`；两字段同时存在但内容不同会被 evidence_map 拒绝。仅做计划预检时可单用 `sources` 或旧字段 `evidence`。

正式论文转 PPT 还必须声明 `"evidence_requirements": {"source_content": "required"}`，并给每个 claim 提供真实内容锚点：`page`（或 locator 中的 PDF 页码）、逐字 `evidence_quote`/`quote`、必要的显式 `claim_quote`、合法的 `expected_numbers` 以及 `figure`/`table` 标识。只有页码或文件路径不构成内容支持；旧合成计划可保留 `legacy_structure_only` 警告，但不能作为正式论文证据验收。

### 3. 验证页级证据映射

```bash
python /skills/weekly-skill/scripts/evidence_map.py validate \
  --plan /app/work/plan.json --root /input --out /app/output/evidence_map.json
```

脚本直接读取 TXT/MD/JSON；PDF 用环境 `pdftotext` 的 form-feed 页边界逐页核对。引文在规范化空白后必须精确包含；expected_numbers 仅接受无逗号或合法千分位分组（可带符号/小数/指数），非法期望报 `invalid_number_syntax`，`1,2`、`12,34`、`1,234,56` 不拆成子串误配。`page_mismatch`、`quote_not_found`、`expected_numbers_missing` 与 `source_unsupported` 分开报告。缺少 pdftotext 时状态为 `unexecuted`、claim 为 `unverified`；required evidence 因此令 `all_pass=false`，可选验证则为 honest `partial`，都不能声称内容通过。

所有锚点通过仅为 `anchors_verified`；完整规范化 claim 必须出现在同页 evidence quote 或显式 claim_quote 中才为 `textually_supported`。paraphrase/数字相关但未证明文字包含为 `anchors_verified_semantics_unverified`，部分来源文字支持为 `partially_textually_supported`，其余为 unsupported/unverified。显式 improves 对 did not improve 报 `negation_mismatch` 并失败。required 及现代可选计划均不能凭无关锚点取得 all_pass=true。可选 `narrative_checks.page_map` 必须显式映射 problem/method/results/limitations/conclusion；同时检查跨页重复 notes。标题关键词不会自动算叙事覆盖，无已验证证据时叙事为 `partial`。

逐页人工核对脚本无法判断的事项：

1. 文本锚点虽存在，完整 `claim` 是否被原文公平支持，相关是否被误写为因果；
2. 数值单位、样本量、比较组、误差线与语义是否符合原文；
3. 引用是否只截取有利片段，是否漏掉反例；
4. 每页是否能回答“若删掉此页，主线哪里断裂”。

`source_content_verified=true` 只证明声明锚点通过，`textual_support_verified=true` 只证明同页文字包含。报告和每页显式 `semantic_entailment=unverified`，`scientific_content_verified` 永远为 `false`；证据验证不证明语义蕴含、科学结论真实性或渲染质量。

### 4. 图像来源与示意图边界

- `origin: paper_figure`：论文原图，`sources[].locator` 必须含原图号；不裁掉会改变含义的坐标、误差线或对照。
- `origin: replotted`：依据论文表格或数据文件重绘，保留数据文件定位与变换记录，caption 写“据…重绘”。
- `origin: schematic`：解释机制/流程的示意图，path 必须真实存在，caption 明确含“示意图”；不得使用论文实验图的视觉风格让读者误以为它是实验结果。
- 找不到原图或原始数据时，用文字陈述限制或标 `partial`；不得生成一张“看起来合理”的实验结果图替代。

### 5. 构建、审计、渲染

```bash
python /skills/weekly-skill/scripts/slidetool.py build --plan /app/work/plan.json \
  --template /input/template.pptx --out /app/output/deck.pptx --root /input
# 若题目提供必须修改的起始稿，则改用 adapt：
python /skills/weekly-skill/scripts/slidetool.py adapt --start /input/start.pptx \
  --plan /app/work/plan.json --out /app/output/deck.pptx --root /input
python /skills/weekly-skill/scripts/slidetool.py audit --pptx /app/output/deck.pptx \
  --plan /app/work/plan.json --out /app/output/audit.json --root /input
python /skills/weekly-skill/scripts/slidetool.py render --pptx /app/output/deck.pptx \
  --outdir /app/output/previews --dpi 110
```

按渲染图复核图轴、引用、公式、字体与遮挡。相对图片路径在 evidence_map、build/adapt 和 audit 中使用同一个 `--root`；未传时 slidetool 按 plan 所在目录解析，不依赖进程 CWD。`audit` 的静态溢出估计和 `evidence_map` 均不能替代视觉或科学审阅；无 LibreOffice 时明确记录“未渲染预览”。

若 deck 含原生数据图，查看 `audit.json.native_chart_checks`：每个 `c:ser` 的 sheet/range、缓存点数、externalData 内嵌 workbook 关系都必须有效，openpyxl 逐值比较必须全部 match。只改缓存或只改 workbook 会失败；缺 openpyxl 为 `unexecuted`，不能写成数据绑定通过；无原生图表是 `informational`，不影响其他检查。

真实 render 还会输出带页码和等比缩略图的 `contact_sheet.png` 及 `render.json`，记录源 PNG/缩略图/接触表真实尺寸。PDF+PNG+接触表齐全才是 `success`，PDF-only 或 Pillow 失败为 `partial`，无渲染器为 `failed`。render 后重跑 audit 可记录对应 PNG 的 `blank_page` 与 `edge_ink`；没有 render.json 时图像检查为 `unexecuted`，`visual_review_passed=false`。

### 6. 讲稿与交付

讲稿写论证连接：先指图中哪里、解释比较为何成立、强调哪个边界、如何接到下一页。不要把标题和 bullets 换成口语再读一遍；`evidence_map` 查完全重复，`slidetool audit` 再查高重合。

在 `results_bundle.json` 列出 deck、audit、evidence_map、真实预览和未解决事项，再执行：

```bash
python /skills/weekly-skill/scripts/finalize_result.py --case /input/case.json \
  --out /app/output --bundle /app/work/results_bundle.json
```

只有计划、证据、deck、审计和渲染均完成且契约字段无空缺时才用 `success`。清理 `__pycache__`，不伪造预览、引文或平台成绩。

## 脚本接口

```text
evidence_map.py validate --plan JSON --out JSON [--root DIR]
evidence_map.py --self-test
slidetool.py inspect|build|adapt|audit|render ...
slidetool.py --self-test
verify_contract.py --case FILE --result FILE [--out-dir DIR]
finalize_result.py --case FILE --out DIR (--bundle JSON | --init) [--check-only]
```
