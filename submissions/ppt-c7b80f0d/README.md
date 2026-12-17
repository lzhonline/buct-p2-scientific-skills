# 论文转学术 PPT Skill（ppt-c7b80f0d）

以“论文主线重构”为核心：不是把论文各节压缩为页面，而是从研究问题、证据链和听众目标反推页面。每个页面主张都附可回到论文页码、章节、图表或数据文件的证据映射。

## 包内容

```text
ppt-c7b80f0d/
├── SKILL.md
├── README.md
├── SUBMISSION.md
├── examples/minimal_example.md
└── scripts/
    ├── evidence_map.py       # 新增：计划级证据/版本/讲稿检查与 evidence_map.json
    ├── slidetool.py          # 保留：inspect / build / adapt / audit / render
    ├── verify_contract.py    # 保留：输出契约守卫
    └── finalize_result.py    # 保留：诚实 partial 初始化与最终组装
```

`slidetool.py` 负责可编辑演示稿构建与审计，`evidence_map.py` 负责论文页级证据检查；契约助手与 `agent-6aefb2fd` 一致。依赖 Python ≥3.9、python-pptx、Pillow；原生 chart/workbook 逐值核验另需 openpyxl，真实预览需 LibreOffice 和 pdftoppm，接触表需 Pillow。`evidence_map.py` 只用标准库。

## 推荐流水线

```bash
python -B scripts/evidence_map.py validate --plan plan.json --root /input --out evidence_map.json
python -B scripts/slidetool.py build --plan plan.json --template template.pptx --out deck.pptx
python -B scripts/slidetool.py audit --pptx deck.pptx --plan plan.json --out audit.json
python -B scripts/slidetool.py render --pptx deck.pptx --outdir previews --dpi 110
```

若输入含起始稿，以 `adapt --start start.pptx --plan plan.json --out deck.pptx` 替代 `build`。流程仍是 **slide plan → evidence validate → build/adapt → audit → render**；证据验证不通过先修计划，不应带着错定位生成“已通过”的科学汇报。

## plan.json：本包约定

```json
{
  "meta": {
    "title": "论文题目的汇报版",
    "audience": "答辩委员会",
    "duration_min": 10,
    "slide_count": 2,
    "max_slides": 3,
    "version": "v1.0"
  },
  "change_records": [
    {"version": "v1.0", "action": "restructure", "detail": "按问题—证据—边界重排，而非照搬论文目录"}
  ],
  "slides": [
    {
      "id": "s01-question",
      "type": "content",
      "layout": "Title and Content",
      "title": "既有方法在低信号条件下缺少可靠判别",
      "bullets": [{"text": "缺口：低信号条件", "level": 0}],
      "claim": "论文解决的是低信号条件下的判别缺口",
      "sources": [
        {"source": "paper.pdf", "locator": "PDF p.2, Introduction, Fig.1", "quote": "原文短句"}
      ],
      "evidence": [
        {"source": "paper.pdf", "locator": "PDF p.2, Introduction, Fig.1", "quote": "原文短句"}
      ],
      "figure": {"path": "fig1.png", "origin": "paper_figure", "caption": "论文 Fig.1：低信号示例"},
      "notes": "先指向低信号区域，再解释为什么这个问题值得用后面的方法解决；不逐字读要点。"
    },
    {
      "id": "s02-boundary",
      "type": "closing",
      "layout": "Title and Content",
      "title": "结论仅适用于论文覆盖的样本范围",
      "bullets": ["外部样本尚未验证"],
      "claim": "当前证据不足以支持外推",
      "sources": [{"source": "paper.pdf", "locator": "PDF p.9, Discussion, Section 4"}],
      "evidence": [{"source": "paper.pdf", "locator": "PDF p.9, Discussion, Section 4"}],
      "notes": "把限制转化为评审可追问的下一步实验，留出演示问答时间。"
    }
  ],
  "qa": []
}
```

兼容规则：每页可用 `slide_id` 替代 `id`，source 文件名可写在 `source`、`file` 或 `path`，版本也可放顶层 `version`。`evidence_map` 可将原 slidetool 的 `evidence` 归一化为 `sources`；但原 slidetool 只读取 `evidence` 来生成页脚和审计。因此，**进入 build/adapt/audit 的 plan 必须同时携带内容完全相同的 `sources` 与 `evidence`**，如上方示例所示。两别名同时存在但漂移时验证失败；只做证据预检时可单用任一字段。

## evidence_map 检查契约

```bash
python -B scripts/evidence_map.py validate --plan /app/work/plan.json \
  --root /input --out /app/output/evidence_map.json
```

- `id`/`slide_id` 必须非空且全册唯一；数组下标不算稳定 ID。
- 每页必须有 `claim` 与非空 `sources` 数组（`evidence` 为兼容别名）。每条 source 必须有文件名和 `locator`；定位至少能识别为页码、图号、表号、章节或数据文件之一。两个别名同时出现时内容必须一致。
- 同一页相同 `source + locator` 重复、空 locator、无法识别的 locator 均失败；不同页引用同一论文位置是正常论证复用，不按重复处理。
- 给出 `--root` 时，本地 source 和 figure 路径必须存在；URL 不做本地存在性判断。不给 root 时输出 `exists: null`，绝不声称文件已验证。
- figure 必须有路径。论文/实验图需要图号来源；重绘/数据图需要数据文件或原图定位；示意图 caption 必须显式标“示意/概念/schematic”等，防止与实验结果混淆。
- notes 与页面正文在归一化空白后完全相等时失败。更高层次的近似复读仍由 `slidetool audit` 的 Jaccard 检查提示。
- 必须有 `meta.version` 或顶层 `version`；若提供 `change_records`/`versions`，必须是对象数组。`meta.slide_count` 必须等于页数；`max_slides`/`max_slide_count`/`page_limit` 等硬上限不得超出，Q&A 隐藏备答页不计入。
- 退出码：0 为结构检查全通过，1 为存在检查错误，2 为 CLI/JSON/root 错误。输出包含逐页 claim、source 定位、文件存在性、分类 checks、错误列表及 `all_pass`。

**边界：`scientific_content_verified` 永远为 `false`。all_pass 不验证引文确实支持 claim，不核验数值和因果，不证明渲染无溢出。科学核查与渲染核查必须由后续步骤完成。**

## 论文重构检查表

1. 一句话总论点能否串起所有正文页，是否删除了“论文里有但本次不必讲”的内容。
2. 每页标题是否表达结论，而不是只写“结果 1”“方法介绍”。
3. 图、表、数字、比较组、样本范围是否与 claim 同页对应。
4. 论文原图、据数据重绘图和解释性示意图是否明确标注。
5. 讲稿是否补充读图顺序、因果边界与转场，而非复述页面。
6. 结论强度是否不超过原论文，不确定性是否进入页面或 `result.json`。

## 原生图表、接触表与渲染审计

`audit` 新增 `native_chart_checks`：直接解析包内 chart XML/rels，逐系列提取 sheet/range 与 `numCache`/`strCache`，验证 externalData 是指向真实 `ppt/embeddings` workbook 的内部关系，并检查 A1 公式、缓存点数和 range 单元格数。openpyxl 同时用 `data_only=True` 与 `data_only=False` 读取 workbook：公式单元格若没有真实 data_only 缓存（None），该引用为 unverified 且整体失败，不能与空 `numCache` 的 None 伪匹配；有缓存则逐值比较，普通非公式空白单元格可与空缓存匹配，日期按 Excel epoch 解释。缓存或 workbook 篡改均失败。缺 openpyxl 为 `unexecuted` 且 audit 不通过，无原生图表为 `informational`。

`render` 在真实逐页 PNG 后生成带页码、等比缩略图及真实尺寸记录的 `contact_sheet.png`，同时写含 `pptx_sha256` 的 `render.json`。PDF、PNG、接触表齐全且无错误才是 `success`；PDF-only、缺 Pillow 或接触表失败为 `partial`，缺渲染器为 `failed`。render 后再运行一次相同 `audit` 命令，可读取 deck 旁 `previews/render.json`，但 status 非 success、errors 非空、contact_sheet 缺失/不存在、pptx_sha256 缺失或与当前 deck 不符均直接 `fail`，不得仅按 path 接受旧渲染或把 partial 接触表失败转 pass。门控通过后增加 `blank_page`、`edge_ink` 和 ink ratio 指标；未找到渲染记录时为 `rendered_image_checks.status=unexecuted`，不是视觉通过。

## 保留的 slidetool 审计与限制

`audit` 继续核对可见页数、标题、逐条 bullets、notes、layout、证据页脚、指定图片 SHA-256 和隐藏 Q&A；静态估算文本溢出。`render` 只在真实转换成功时报告 PDF/PNG/接触表。缺工具返回非零，必须在结果中标 `partial`/uncertainty，不得伪造预览或把静态通过称为视觉验收。
