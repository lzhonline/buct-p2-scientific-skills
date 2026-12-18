# 学术 PPT 模板与格式适配 Skill（ppt-710fbc72）

把论文汇报内容适配到真实模板，而不是只模仿模板外观。交付重点是 master/layout/placeholder 继承、全册批量一致性、字体与主题颜色、等比图片、溢出控制和真实导出渲染。

## 资源与依赖

```text
ppt-710fbc72/
├── SKILL.md
├── README.md
├── SUBMISSION.md
├── examples/minimal_example.md
└── scripts/
    ├── evidence_map.py       # 计划证据与版本检查
    ├── slidetool.py          # 模板 inspect/build/adapt、静态 audit、真实 render
    ├── verify_contract.py
    └── finalize_result.py
```

`slidetool.py` 负责模板继承、构建与渲染审计，`evidence_map.py` 负责页级证据约束，verify/finalize 与 `agent-6aefb2fd` 一致。Python ≥3.9、python-pptx、Pillow；导出预览需 LibreOffice `soffice` 和 pdftoppm，原生 chart/workbook 逐值比较需 openpyxl，接触表生成需 Pillow。证据脚本只用标准库。

## 模板继承约定

`inspect` 输出的 master/layout/placeholder 是格式适配的起点。每页映射必须引用模板真实存在的 layout 名称和 placeholder idx/type：

```json
{
  "slide_id": "result-01",
  "master_index": 0,
  "layout": "Title and Content",
  "placeholders": {"title": {"idx": 0, "type": "TITLE"},
                    "body": {"idx": 1, "type": "BODY"}},
  "style": {"inherit_theme": true, "direct_overrides": []},
  "source_footer": "inherited_footer_or_declared_textbox"
}
```

- 不用背景截图替代 master，不新建与模板重名的假 layout。
- `build` 保留模板母版/主题并删除示例页；`adapt` 在起始稿上编辑，完整 plan 须保留仍需显示的旧占位符内容。
- 字体/颜色默认继承 theme；直接覆盖必须有页面级原因和 change record。全册同类页面不得各自随机设字号和色值。
- 源页脚若不是 placeholder，需要明确其为声明的文本框，不能误报为继承页脚。

## plan 与 evidence_map

```json
{
  "meta": {"title": "Template adaptation", "audience": "reviewers",
           "duration_min": 8, "slide_count": 1, "max_slides": 8, "version": "template-v2"},
  "change_records": [{"version": "template-v2", "action": "format_adaptation",
                       "detail": "结果页统一使用 Title and Content，保留主题字体"}],
  "slides": [{
    "id": "result-01", "type": "content", "layout": "Title and Content",
    "title": "模板不改变结果结论",
    "bullets": ["正文继承主题字体", "图注使用统一样式"],
    "claim": "内容页使用同一真实 layout 并保持来源可见",
    "sources": [{"source": "paper.pdf", "locator": "PDF p.5, Results, Fig.3"}],
    "evidence": [{"source": "paper.pdf", "locator": "PDF p.5, Results, Fig.3"}],
    "figure": {"path": "fig3.png", "origin": "paper_figure",
                "caption": "论文 Fig.3；原始宽高比保持不变"},
    "notes": "口头指出图中比较区域，再说明模板仅改变呈现方式。"
  }]
}
```

每页需稳定唯一 `id`、claim 和非空 sources。兼容 `slide_id`、单用的 `evidence` 以及 source 的 `file`/`path`；版本可放顶层。定位可包含 PDF 页码、Fig./图、Table/表、Section/章节或 CSV/XLSX/JSON 等数据文件。示例的 evidence 是 sources 的等值镜像，供原 slidetool 生成页脚；进入 build/adapt/audit 前必须保留镜像，两个别名内容不同会验证失败。

```bash
python -B scripts/evidence_map.py validate --plan plan.json --root /input --out evidence_map.json
```

验证器检查：ID/claim/sources 完整；sources/evidence 镜像漂移；空或同页重复 source+locator；locator 类型；root 下引用文件存在性；figure 路径与图号/数据来源；示意图 caption；notes 与正文完全重复；版本元数据；slide_count 和页数上限。输出逐页 claim/source 定位、分类 checks、errors 与 all_pass，退出码 0/1/2 对应通过/验证失败/输入错误。

未给 root 时 `exists=null`；给 root 后才检查本地文件。URL 不做本地文件检查。跨页重复引用同一来源是合理的，同页重复条目才报错。

### 内容验证契约（与格式审计独立）

正式论文转 PPT 在顶层声明 `"evidence_requirements": {"source_content": "required"}`。source 或对象形式 claim 可提供 `page`/`locator`、逐字 `evidence_quote`（兼容 quote/verbatim_quote）、显式 `claim_quote`、`expected_numbers`、`figure` 和 `table`。TXT/MD/JSON 直接读取，PDF 调用环境 `pdftotext` 并按 form-feed 分页；引文规范化空白后精确包含。数字仅接受无逗号或合法千分位分组，可带符号/小数/指数；合法 `1,234` 可匹配 `1234`，`1,2`、`12,34`、`1,234,56` 等非法期望报 `invalid_number_syntax`，非法来源 token 不拆成子串误配。

报告分别使用 `page_mismatch`、`quote_not_found`、`expected_numbers_missing`、`source_unsupported`。所有锚点通过只得到 `anchors_verified`；完整规范化 claim 出现在同页 evidence quote 或 claim_quote 才为 `textually_supported`。paraphrase/数字相关但未证明文字包含为 `anchors_verified_semantics_unverified`，部分来源文字支持为 `partially_textually_supported`，缺证据为 unsupported/unverified。required 及现代可选计划均不能凭无关锚点取得 all_pass=true。显式 improves 对 did not improve 报 `negation_mismatch` 并失败。pdftotext 不可用为 `unexecuted`；没有现代锚点的旧合成 fixture 为 `legacy_structure_only`+warning，不适用于正式论文验收。

`narrative_checks` 可显式给出 problem/method/results/limitations/conclusion 的 `page_map`，并检查跨页重复 notes；无来源内容证据为 partial，不仅按页标题关键词推断科学叙事。`source_content_verified`/`anchors_verified` 只说明锚点通过，`textual_support_verified` 只说明同页文字包含。报告和每页显式 `semantic_entailment=unverified`；**all_pass 不证明语义或科学真实性，也不是模板/渲染验证；`scientific_content_verified=false` 是固定边界。**

### 真实回归数量

`tests/audit_buct_ppt.py` 共 **22 个测试方法**，三包分别运行结构/CLI、TXT/MD/JSON、严格同页 claim 文本支持、claim_quote、否定冲突、千分位与非法数字、required/legacy、narrative_checks 和 pdftotext 缺失 mock；真实集成测试用 Matplotlib 生成两页 PDF，再由环境 pdftotext 验证正确锚点及错页/错数字/缺引文失败。三包 evidence_map 必须 byte-identical，slidetool 未改。缺少 pdftotext 时真实集成用例明确 skip，不将 skip 或 unexecuted 记成内容通过。

## 全册格式审计清单

| 维度 | 对象模型/OOXML 检查 | 导出后视觉检查 |
|---|---|---|
| 继承 | master/layout 名称、placeholder idx/type、theme 关系 | 同类页标题/页脚不跳版 |
| 字体 | theme 与直接 run 字体、字号白名单、CJK 字体可用性 | 缺字、乱码、异常替换、断行 |
| 颜色 | theme 色与覆盖色清单、对比度白名单 | 投影/导出后的可读性与偏差 |
| 图片 | 源像素宽高比、显示框几何、图片 SHA-256 | 拉伸、裁切、模糊、图文遮挡 |
| 溢出 | 页面边界、文本框高度、行高/字宽静态估计 | 实际裁切、重叠、页脚碰撞 |
| 一致性 | 同类 layout、图注/来源位置、页码/logo、遗留示例文字 | 全册缩略图与逐页复核 |

`slidetool audit` 只覆盖其中一部分：计划标题/bullets/notes/layout、可见页数、来源页脚、图片哈希和静态文本溢出。完整继承和字体核验需额外 inspect/对象模型检查；最终仍以真实导出图像复核。不要声称脚本自动检查了它未覆盖的格式属性。

对原生 chart，`native_chart_checks` 另行逐系列读取 sheet/range、缓存与 externalData 关系，要求包内 `ppt/embeddings` workbook 真实存在，并用 openpyxl 逐值比对（含 Excel 日期解释）。workbook 同时以 `data_only=True` 和 `data_only=False` 打开：公式单元格若没有真实缓存值（data_only 值为 None），引用标为 `unverified_formula_cached_value_missing` 且检查失败，绝不能与空 `numCache` 的 None 相等；有缓存则正常比较，普通非公式空白单元格仍可匹配空缓存。错误公式、缓存点数不一致、缓存/workbook 漂移均失败；缺 openpyxl 为 `unexecuted`，无原生 chart 为 `informational`。这项检查也不替代图例、轴标题和字体等视觉复核。

## 运行与诚实降级

```bash
python -B scripts/slidetool.py inspect --pptx template.pptx --out template_inspect.json
python -B scripts/slidetool.py build --plan plan.json --template template.pptx --out deck.pptx
python -B scripts/slidetool.py audit --pptx deck.pptx --plan plan.json --out audit.json
python -B scripts/slidetool.py render --pptx deck.pptx --outdir previews --dpi 110
# render 后重跑，发现 previews/render.json 并记录 PNG 指标：
python -B scripts/slidetool.py audit --pptx deck.pptx --plan plan.json --out audit.json
```

真实逐页 PNG 后生成 `contact_sheet.png`：页码清晰、列数随页数合理增长、缩略图等比，并在 `render.json` 记录源 PNG、缩略图和接触表的真实宽高。PDF、PNG、接触表全部存在且无错误才是 `success`；PDF-only、Pillow/接触表失败为 `partial`，无渲染器为 `failed`。最终 audit 只接受 `status=success`、errors 为空、接触表路径存在且文件真实的记录，并强制要求 `pptx_sha256` 与当前 deck 完全相同；缺 hash、hash 漂移、partial/failed 或接触表失败均为 `rendered_image_checks.status=fail`，不能只凭 PPTX path 接受旧渲染。通过门控后才对对应 PNG 记录真实尺寸、`blank_page`、`edge_ink` 和 ink ratio，空白页失败，边缘墨迹提示检查裁切；没有 render.json 时图像检查为 `unexecuted`，`visual_review_passed=false`。

图片按原像素宽高比适配目标区域，不能分别强制 width/height 拉伸。文本过多时优先精简、合理分页或改用真实 layout；不得靠极小字号隐藏溢出。渲染器或字体缺失、页面适配不完整时写 uncertainty 并保持 partial。只有真实生成 PDF/PNG/接触表才列入 artifacts，不能伪造视觉通过记录。
