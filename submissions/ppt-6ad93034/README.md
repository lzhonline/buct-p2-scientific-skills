# 学术 PPT 生成与局部编辑 Skill（ppt-6ad93034）

面向“只改第 3 页这张图”“更新第二组数据，其他不动”“撤销上一轮标题修改”等迭代任务。重点是编辑范围、图表数据绑定、逐轮 diff 与版本回退，而不是论文内容压缩或模板美化。

## 文件与复用边界

```text
ppt-6ad93034/
├── SKILL.md / README.md / SUBMISSION.md
├── examples/minimal_example.md
└── scripts/
    ├── evidence_map.py
    ├── slidetool.py
    ├── verify_contract.py
    └── finalize_result.py
```

`slidetool.py` 负责局部生成、编辑和审计，`evidence_map.py` 负责逐页证据与版本约束，两个契约脚本与 `agent-6aefb2fd` 一致。构建/审计依赖 python-pptx 和 Pillow；原生图表与 workbook 的逐值比较还需 openpyxl，真实渲染依赖 LibreOffice + pdftoppm，接触表生成依赖 Pillow。

## 数据模型：plan 是每轮的可审计事实源

```json
{
  "meta": {"title": "Editable seminar", "audience": "research group",
           "duration_min": 8, "slide_count": 1, "max_slides": 4, "version": "v3"},
  "change_records": [
    {"version": "v1", "action": "build", "detail": "初始生成"},
    {"version": "v2", "parent_version": "v1", "target": "result/chart-7",
     "action": "update_chart_data", "data": "results.xlsx#Sheet1!B2:C8"},
    {"version": "v3", "parent_version": "v2", "target": "result/title",
     "action": "replace_text", "detail": "仅按用户指令改结论标题"}
  ],
  "slides": [{
    "id": "result",
    "type": "content",
    "layout": "Title and Content",
    "title": "更新后的比较结论",
    "bullets": ["仅显示已绑定的数据"],
    "claim": "页面结论与当前图表数据一致",
    "sources": [
      {"source": "results.xlsx", "locator": "results.xlsx#Sheet1!B2:C8"},
      {"source": "paper.pdf", "locator": "PDF p.6, Results, Table 2"}
    ],
    "evidence": [
      {"source": "results.xlsx", "locator": "results.xlsx#Sheet1!B2:C8"},
      {"source": "paper.pdf", "locator": "PDF p.6, Results, Table 2"}
    ],
    "notes": "解释本轮数据范围的变化及仍未覆盖的比较，不朗读标题。"
  }]
}
```

每页必须有稳定 ID 和 claim。`sources` 非空，每条有 `source` 与 `locator`。兼容原计划的 `slide_id`、单用的 `evidence`，以及 source 的 `file`/`path` 字段；版本可放顶层 `version`。示例中的 `evidence` 是 `sources` 的等值镜像，供原 slidetool 生成页脚和审计；build/adapt/audit 前必须保留该镜像，两字段不一致会被拒绝。

### 图表定位约定

- Excel：`workbook.xlsx#SheetName!A1:B9`，必要时在 quote/附加记录中说明 series name 和 category/value 列。
- CSV：`data.csv#series=treated`；数据过滤、排序、单位转换写入 operation/diff。
- 论文表格：`paper.pdf` + `PDF p.6, Table 2`，用于交叉核对，不代替实际绘图数据文件。
- 替换原生图表为图片时，记录可编辑性退化，不得仍声称“数据绑定已更新”。

`evidence_map` 验证数据定位的格式与文件存在性，但不打开 PPTX；实际系列公式由 `slidetool audit` 的 `native_chart_checks` 核对。该检查用 ZIP/OOXML 读取每个 `c:ser` 的 sheet/range、`numCache`/`strCache` 和 externalData 关系，要求关系指向包内真实 `ppt/embeddings` workbook，并核对公式语法、缓存点数及 range 单元格数。openpyxl 同时以 `data_only=True`/`data_only=False` 读取缓存和公式：公式单元格的 data_only 值为 None 时必须 `fail`/`unverified`，不得把空 `numCache` 的 None 当作相等；有真实缓存才逐值比较，普通非公式空白仍可合理匹配（Excel 日期转换为可解释序列值）。任何不匹配均失败。缺 openpyxl 时状态为 `unexecuted` 且总 audit 不通过；无原生图表时为 `informational`，不因此失败。

## evidence_map CLI 与输出

```bash
python -B scripts/evidence_map.py validate \
  --plan versions/v3/plan.json --root /input --out versions/v3/evidence_map.json
python -B scripts/evidence_map.py --self-test
```

检查项：

| 类别 | 失败条件 |
|---|---|
| stable_ids | id 缺失或重复；只依赖数组顺序不算稳定 ID |
| claims / sources | claim 为空，sources 缺失/非数组/为空，source 条目缺文件名，或 sources/evidence 镜像漂移 |
| locators | locator 为空、同页 source+locator 重复，或不含页/图/表/章节/数据文件定位 |
| source_files | 指定 root 后，本地 source 文件不存在；URL 不做本地存在性检查 |
| figures | 图片路径缺失/不存在，论文图缺图号来源，数据图缺数据/原图来源，示意图未在 caption 明示 |
| notes | notes 与正文在空白归一化后完全重复 |
| version | 缺版本，或 change_records/versions 不是对象数组 |
| slide_count | slide_count 不一致或超过 max_slides/max_slide_count/page_limit 等上限 |

退出码 0/1/2 分别表示全通过、验证失败、输入或 CLI 错误。JSON 含每页 ID、claim、source/locator/kinds/exists、figure、分类 checks、errors 和 `all_pass`。

### 真实 source content 与局部编辑

- 每条 source 可声明 `page`、逐字 `evidence_quote`（兼容 `quote`/`verbatim_quote`）、可选 `claim_quote`、`expected_numbers`、`figure` 和 `table`；也可放在 `claim: {"text": ...}` 中继承。正式论文转 PPT 或任务声明 required evidence 时，顶层写 `"evidence_requirements": {"source_content": "required"}`。
- TXT/MD/JSON 直接读取，PDF 用环境 `pdftotext` 提取并按 form-feed 分页。引文在空白归一化后精确包含；expected_numbers 只接受无逗号数字或合法千分位分组，可带符号、小数和指数；来源 token 也遵守同一语法。`1` 不匹配 `10`，合法 `1,234` 可匹配 `1234`；`1,2`、`12,34`、`1,234,56` 等非法期望值显式报 `invalid_number_syntax`，非法来源片段不会被拆成 `12` 等子串误配。其他错误码包括 `page_mismatch`、`quote_not_found`、`expected_numbers_missing`、`source_unsupported`。
- 所有 quote/page/number/label 检查通过只得到来源级 `anchors_verified`。只有规范化后的完整 claim 文本出现在**同页** evidence quote 或显式 `claim_quote` 中，才得到 `claim_status=textually_supported`。仅锚点通过、paraphrase 或数字相关但未证明文字包含时为 `anchors_verified_semantics_unverified`；部分来源达到文字包含时为 `partially_textually_supported`；缺证据或不匹配为 `unsupported`/`unverified`。required evidence 非 `textually_supported` 必为 `all_pass=false`，现代可选计划也不能凭无关锚点取得 `all_pass=true`。
- 对显式 `claim improves` 与 quote `did not improve` 的相反极性，报告 `negation_mismatch` 并失败。pdftotext 不可用是 `unexecuted`；无现代锚点的旧 fixture 保留 `legacy_structure_only` 和 warning，不能用于正式论文证据验收。
- 可选 `narrative_checks` 使用显式 `page_map` 覆盖 problem/method/results/limitations/conclusion，并检查跨页重复 notes；缺证据为 `partial`，不从标题关键词机械推断科学叙事。局部修改必须同步保留这些映射与内容锚点。

`source_content_verified`/`anchors_verified` 只表示声明锚点通过，`textual_support_verified` 只表示同页文字包含。报告、每页和每个来源均显式 `semantic_entailment=unverified`，即使文字包含也不证明语义蕴含、科学真实性、图表实际数据或视觉渲染正确；`scientific_content_verified` 固定为 false。图表 workbook 的数据绑定仍由 native_chart_checks 检查。

### 回归数量与边界

`tests/audit_buct_ppt.py` 有 **22 个测试方法**：三包共同跑 TXT/MD/JSON、真实 Matplotlib 两页 PDF+pdftotext、错页/错数字/缺引文、严格 claim 同页文字包含、显式 claim_quote、否定冲突、千分位/非法数字与来源 token、工具缺失 mock、required/legacy 与 narrative_checks；另有三包 slidetool self-test 和脚本哈希检查。真实 PDF 用例不是手写 pdftotext 输出；pdftotext 不可用时该真实集成用例会显式 skip，而缺失分支始终由 mock 覆盖，不能声称未执行的环境集成通过。

## 逐轮 diff 最小结构

```json
{
  "version": "v3",
  "parent_version": "v2",
  "before_sha256": "...",
  "after_sha256": "...",
  "expected_diff": [{"slide_id": "result", "shape": "title"}],
  "actual_diff": [{"slide_id": "result", "shape": "title",
                    "before": "旧标题", "after": "更新后的比较结论"}],
  "unintended_changes": [],
  "chart_bindings": [{"slide_id": "result", "shape": "chart-7",
                       "workbook": "results.xlsx", "range": "Sheet1!B2:C8",
                       "cache_checked": true}],
  "rollback": {"snapshot": "versions/v2/after.pptx", "verified_sha256": "..."}
}
```

实际 diff 超出 expected_diff 时，本轮不合格。回退必须来自真实快照并生成一个新版本节点，保存失败历史，不能改写旧 diff。`slidetool.py` 本身不生成 XML diff 或自动回退；这些记录由 Agent 在 `/app/work/versions` 维护，不能虚构工具能力。

## 渲染记录与图像检查

```bash
python -B scripts/slidetool.py render --pptx after.pptx --outdir previews --dpi 110
python -B scripts/slidetool.py audit --pptx after.pptx --plan plan.json --out audit.json
```

真实逐页 PNG 成功后，`render` 生成带页码、等比缩略图和真实源/缩略尺寸的 `contact_sheet.png`，并把页图、接触表、尺寸、状态、错误和 `pptx_sha256` 写入 `previews/render.json`。`status=success` 要求 PDF、逐页 PNG 和接触表全部真实生成且无错误；只有 PDF、缺 Pillow 或接触表失败为 `partial`，缺渲染器为 `failed`，退出码均非零。audit 会发现 deck 旁 `previews/render.json`（或同目录 render.json），但仅在 status 为 success、errors 为空、contact_sheet 存在且 `pptx_sha256` 等于当前 deck 哈希时才执行页图指标；缺 hash 或任何一项不满足都为 `fail`，path 相同不能挽救旧渲染或 partial 接触表失败。随后对 PNG 执行 `blank_page`、`edge_ink`、ink ratio 和真实尺寸检查；空白页失败、边缘墨迹提示人工复核。没有 render.json 时 `rendered_image_checks.status=unexecuted`，`visual_review_passed=false`，绝不把未渲染当作视觉通过。

## 完整流程与降级

1. inspect + inventory，保存 v0。
2. 写 scoped operation 与新版 plan，运行 evidence_map。
3. 根据范围选择 `build`、完整计划的 `adapt`，或受控局部 python-pptx/XML 编辑。
4. 核对 chart relationships、内嵌 workbook、缓存、图例和页面 claim。
5. 生成 actual diff，越界则回到 before 重做。
6. `slidetool audit`，再 `render` 做真实视觉检查。
7. 输出最终轮与变更摘要，finalize 校验。

缺少目标对象、原始图表数据、可编辑 chart 或渲染器时，按实际完成程度使用 `partial`/`insufficient_evidence`，列出 remaining_operations。`adapt` 会清空计划未保留的旧占位符，不能只给目标标题就调用；缺省字段不等于“保留原值”。
