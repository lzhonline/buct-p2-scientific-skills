# 最小示例：从论文证据链而非目录生成汇报

> 以下论文、图和数据全部是合成 fixture，仅演示接口，不是正式案例，也不构成科学结论。

## 输入与重构决定

`/input/paper.pdf`（合成论文）、`/input/results.json`（含逐字文本与数值的合成数据）、`/input/fig2.png`（从论文提取的合成原图）、`/input/template.pptx`。任务为“面向答辩委员，6 分钟，最多 3 页正文”。论文目录是背景—方法—结果—讨论；汇报主线重排为“判别缺口 → 关键证据 → 适用边界”，删去与核心论证无关的文献罗列。以下引文必须真实存在于对应合成文件；这里展示的是接口而非可运行二进制 fixture。

`/app/work/plan.json`（`sources` 供证据映射，`evidence` 是原 slidetool 生成页脚所需的内容相同镜像）：

```json
{
  "meta": {"title": "Synthetic paper talk", "audience": "defense panel",
           "duration_min": 6, "slide_count": 3, "max_slides": 3, "version": "v1.0"},
  "evidence_requirements": {"source_content": "required"},
  "change_records": [{"version": "v1.0", "action": "restructure",
                      "detail": "按缺口、证据、边界重排，删除文献清单"}],
  "slides": [
    {"id": "gap", "type": "content", "layout": "Title and Content",
     "title": "低信号样本是本文针对的判别缺口",
     "bullets": ["研究对象：低信号样本"],
     "claim": "低信号样本仍缺少可靠判别。",
     "sources": [{"source": "paper.pdf", "page": 2, "locator": "PDF p.2, Introduction, Section 1", "evidence_quote": "低信号样本仍缺少可靠判别。"}],
     "evidence": [{"source": "paper.pdf", "page": 2, "locator": "PDF p.2, Introduction, Section 1", "evidence_quote": "低信号样本仍缺少可靠判别。"}],
     "notes": "先界定低信号，再说明为何沿用既有判别流程会留下这个问题。"},
    {"id": "evidence", "type": "content", "layout": "Title and Content",
     "title": "合成实验中方法 B 的响应更高",
     "bullets": ["B：20.2；A：12.0（合成数值）"],
     "claim": "在合成实验范围内，B 的响应高于 A。",
     "sources": [{"source": "paper.pdf", "page": 4, "locator": "PDF p.4, Results, Fig.2", "evidence_quote": "在合成实验范围内，B 的响应高于 A。B 为 20.2，A 为 12.0。", "expected_numbers": [20.2, 12.0], "figure": "Fig.2"},
                 {"source": "results.json", "page": 1, "locator": "results.json#group=B", "evidence_quote": "在合成实验范围内，B 的响应高于 A。group B response 20.2", "expected_numbers": [20.2]}],
     "evidence": [{"source": "paper.pdf", "page": 4, "locator": "PDF p.4, Results, Fig.2", "evidence_quote": "在合成实验范围内，B 的响应高于 A。B 为 20.2，A 为 12.0。", "expected_numbers": [20.2, 12.0], "figure": "Fig.2"},
                  {"source": "results.json", "page": 1, "locator": "results.json#group=B", "evidence_quote": "在合成实验范围内，B 的响应高于 A。group B response 20.2", "expected_numbers": [20.2]}],
     "figure": {"path": "fig2.png", "origin": "paper_figure",
                "caption": "合成论文 Fig.2（实验结果，非示意图）"},
     "notes": "先指两组误差线，再报比较方向；强调结论只覆盖本实验设置，然后转到外推边界。"},
    {"id": "boundary", "type": "closing", "layout": "Title and Content",
     "title": "当前结果不能外推到未测样本",
     "bullets": ["外部样本尚未验证"],
     "claim": "外部样本尚未验证。",
     "sources": [{"source": "paper.pdf", "page": 8, "locator": "PDF p.8, Discussion, Section 4", "evidence_quote": "外部样本尚未验证。"}],
     "evidence": [{"source": "paper.pdf", "page": 8, "locator": "PDF p.8, Discussion, Section 4", "evidence_quote": "外部样本尚未验证。"}],
     "notes": "将限制说成下一步验证设计，而不是用更强的结论掩盖样本范围。"}
  ],
  "qa": [{"question": "为何不做外部推断？", "answer": "合成材料没有外部样本。",
           "evidence": "Discussion Section 4"}]
}
```

若另加机制解释图，必须写：

```json
{"path": "mechanism.png", "origin": "schematic",
 "caption": "机制示意图：用于解释流程，不是实验结果"}
```

其来源可定位到论文 Methods 章节；不能把示意图 `caption` 写成“实验表明”。

## 运行

```bash
python -B /skills/weekly-skill/scripts/evidence_map.py validate \
  --plan /app/work/plan.json --root /input --out /app/output/evidence_map.json
python -B /skills/weekly-skill/scripts/slidetool.py build \
  --plan /app/work/plan.json --template /input/template.pptx --out /app/output/deck.pptx
python -B /skills/weekly-skill/scripts/slidetool.py audit \
  --pptx /app/output/deck.pptx --plan /app/work/plan.json --out /app/output/audit.json
python -B /skills/weekly-skill/scripts/slidetool.py render \
  --pptx /app/output/deck.pptx --outdir /app/output/previews --dpi 110
# 可选但推荐：渲染后重跑，以纳入真实 PNG 指标
python -B /skills/weekly-skill/scripts/slidetool.py audit \
  --pptx /app/output/deck.pptx --plan /app/work/plan.json --out /app/output/audit.json
```

`render.json` 记录真实 `status`、逐页 PNG、`contact_sheet.png` 及源图/缩略图/接触表尺寸。只有 PDF、PNG、接触表均生成才是 `success`；无渲染器为 `failed`，PDF-only 或 Pillow/接触表失败为 `partial`。最终 audit 的 `rendered_image_checks` 可包含 `blank_page` 和 `edge_ink`；未渲染则明确 `unexecuted`，不能据此声称视觉通过。

若将结果页改成原生 chart，`native_chart_checks` 还会逐系列比较 chart 缓存和嵌入 workbook：有效文件为 `pass`，单独篡改缓存或 workbook 为 `fail`，缺 openpyxl 为 `unexecuted`。本例若只有图片而无原生 chart，则该项为 `informational`，不因此失败。

`evidence_map.json` 的关键形状如下（省略完整 checks）：

```json
{
  "all_pass": true,
  "validation_status": "pass",
  "source_content_verified": true,
  "anchors_verified": true,
  "textual_support_verified": true,
  "semantic_entailment": "unverified",
  "slides": [
    {"id": "gap", "claim": "低信号样本仍缺少可靠判别。", "claim_status": "textually_supported",
     "sources": [{"source": "paper.pdf", "locator": "PDF p.2, Introduction, Section 1",
                   "locator_kinds": ["page", "section"], "exists": true}]}
  ],
  "scientific_content_verified": false
}
```

`evidence_map` 已用 pdftotext 核对 PDF 页码、逐字引文、expected_numbers 与 Fig.2，并直读 results.json。所有锚点通过仅为 `anchors_verified`；上例每条同页 quote 还完整包含规范化 claim，才得到 `textually_supported` 和 `all_pass=true`。若 claim 只是 paraphrase 或数字相关，状态为 `anchors_verified_semantics_unverified`（部分来源为 `partially_textually_supported`），required 下不能 pass；improves 对 did not improve 报 `negation_mismatch`。即使文字包含，`semantic_entailment=unverified` 和 `scientific_content_verified=false` 不变，仍须人工判断语义与科学真实性并检查真实预览。pdftotext 缺失时 required evidence 直接失败；可选验证只可为 `partial`/`unverified`。若 fig2.png 缺失、论文只有摘要或 soffice 不可用，应在 bundle 中保留 uncertainty；无法完成核心证据链时使用 `partial` 或 `insufficient_evidence`，不能删除限制后宣称 success。

数字仅接受无逗号或合法千分位分组，可带符号/小数/指数；合法 `1,234` 可匹配 `1234`。`1,2`、`12,34`、`1,234,56` 等非法期望显式报 `invalid_number_syntax`，非法来源 token 不得拆成 `12` 等子串误配。若使用显式 `claim_quote`，它本身也必须逐字存在于同一声明页。

若启用叙事检查，还须在五类页面实际齐备后增加显式映射，例如 `narrative_checks: {"paper_to_ppt": true, "page_map": {"problem": ["gap"], "method": ["method"], "results": ["evidence"], "limitations": ["boundary"], "conclusion": ["conclusion"]}}`。当前三页简例没有 method/conclusion 独立页面，因此不应伪报叙事 pass；标题含关键词也不能替代页面映射和内容证据。旧无锚点 fixture 仅输出 `legacy_structure_only` 警告，不适用于正式论文转 PPT。
