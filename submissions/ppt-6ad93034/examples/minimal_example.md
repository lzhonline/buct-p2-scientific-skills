# 最小示例：局部更新图表并可回退

> 所有文件、数字和修改记录均为合成示例，不是正式案例。

## 指令与版本范围

起始稿 `/input/start.pptx`，数据 `/input/results.xlsx`，任务原话：

> 只更新 result 页 chart-7 的第二组数据，使用 results.xlsx 的 Sheet1!B2:C8；标题改成“更新后的比较结论”。其他页面、母版、备注不动。

保存 `/app/work/versions/v0/start.pptx`。`operation.json`：

```json
{
  "version": "v1",
  "parent_version": "v0",
  "instruction": "只更新 result 页 chart-7 与标题，其他不动",
  "targets": [{"slide_id": "result", "shape": "chart-7"},
              {"slide_id": "result", "shape": "title"}],
  "preserve": ["all_other_slides", "masters", "layouts", "notes", "non_target_shapes"],
  "expected_diff": [{"slide_id": "result", "shape": "chart-7"},
                    {"slide_id": "result", "shape": "title"}]
}
```

本轮 plan（若原 deck 还有其他页，必须完整保留它们的 id、正文与 notes，不能只贴这一页后直接 adapt；`evidence` 是供原 slidetool 使用的 `sources` 等值镜像）：

```json
{
  "meta": {"title": "Synthetic edit", "audience": "lab", "duration_min": 2,
           "slide_count": 1, "max_slides": 1, "version": "v1"},
  "change_records": [{"version": "v1", "parent_version": "v0",
                       "action": "update_chart_data_and_title",
                       "target": "result/chart-7,result/title"}],
  "slides": [{
    "id": "result", "type": "content", "layout": "Title and Content",
    "title": "更新后的比较结论",
    "bullets": ["第二组：仅使用指定区间的合成数据"],
    "claim": "本页比较来自指定工作表区间",
    "sources": [{"source": "results.xlsx", "locator": "results.xlsx#Sheet1!B2:C8"}],
    "evidence": [{"source": "results.xlsx", "locator": "results.xlsx#Sheet1!B2:C8"}],
    "notes": "保持原备注：口头解释数据口径，此轮不允许修改。"
  }],
  "qa": []
}
```

### 内容锚点与旧计划边界

上述 XLSX 片段只演示旧结构/数据定位，因此会输出 `legacy_structure_only` warning，不能声称来源内容通过。若本轮还引用论文结论，可在 sources/evidence 镜像中同时加入如下真实 PDF 锚点（引文必须存在于合成 PDF 第 6 页）：

```json
{"source": "paper.pdf", "page": 6, "locator": "PDF p.6, Results, Table 2",
 "evidence_quote": "第二组响应更新为 12.5。", "claim_quote": "本页比较来自指定工作表区间",
 "expected_numbers": [12.5], "table": "Table 2"}
```

TXT/MD/JSON 由 `evidence_map` 直读，PDF 由环境 pdftotext 按页提取；引文空白归一化后精确包含。expected_numbers 只接受无逗号或合法千分位分组（可带符号/小数/指数），来源 token 同样处理；合法 `1,234` 可匹配 `1234`，`1,2`、`12,34`、`1,234,56` 等非法期望报 `invalid_number_syntax`，不得拆成 `12` 等子串误配。若声明 `"evidence_requirements": {"source_content": "required"}`，未读、错页、错数字、缺引文或不支持来源均不能总体 pass；pdftotext 缺失明确 `unexecuted`/`unverified`。XLSX 的真实数据绑定仍由 `native_chart_checks` 负责，不能把这个只有 workbook 的旧示例写成 required 文本证据已通过。

所有锚点通过仅为 `anchors_verified`；本例显式 `claim_quote` 也必须真实存在于 PDF 第 6 页，且完整规范化 claim 要包含在该 quote 中，才可 `textually_supported`。只有 paraphrase/数字相关时为 `anchors_verified_semantics_unverified`，部分来源文字支持为 `partially_textually_supported`，required 下均不能 `all_pass=true`。claim improves 对 quote did not improve 报 `negation_mismatch`。即使文本包含，输出仍显式 `semantic_entailment=unverified`，不证明语义蕴含或科学真实性。

若启用 `narrative_checks`，局部编辑还须保留 problem/method/results/limitations/conclusion 的显式 page_map 及各自内容证据；缺证据为 partial，重复 notes 会失败，标题关键词不算覆盖。每页 claim_status 也可能是 unsupported 或 unverified。

## 验证与受控编辑

```bash
python -B /skills/weekly-skill/scripts/evidence_map.py validate \
  --plan /app/work/versions/v1/plan.json --root /input \
  --out /app/work/versions/v1/evidence_map.json
```

随后对 chart-7 做受控局部编辑，更新内嵌 workbook、chart 系列公式与缓存，保留系列顺序和样式；只改指定标题。若采用 `adapt`，使用包含所有保留文字的完整 plan：

```bash
python -B /skills/weekly-skill/scripts/slidetool.py adapt \
  --start /app/work/versions/v0/start.pptx \
  --plan /app/work/versions/v1/plan.json --out /app/work/versions/v1/after.pptx
```

`adapt` 不会自动完成任意内嵌 chart 数据绑定，所以仍须检查 chart XML 与 workbook。结构验证通过不能替代这一步。

## diff、回退与最终审计

```json
{
  "version": "v1",
  "parent_version": "v0",
  "before_sha256": "合成示例哈希-A",
  "after_sha256": "合成示例哈希-B",
  "actual_diff": [
    {"slide_id": "result", "shape": "title", "before": "旧标题", "after": "更新后的比较结论"},
    {"slide_id": "result", "shape": "chart-7", "range_before": "Sheet1!B2:C5",
     "range_after": "Sheet1!B2:C8", "workbook_updated": true, "cache_checked": true}
  ],
  "unintended_changes": [],
  "rollback_snapshot": "versions/v0/start.pptx"
}
```

若 actual diff 还包含 notes 或其他页，则本轮失败，从 v0 快照重做。用户随后要求撤销时，创建 v2：`parent_version=v1`、`rollback_to=v0`，复制真实 v0 文件为 v2 工作稿，并重新执行 audit/render；不删除 v1。

```bash
python -B /skills/weekly-skill/scripts/slidetool.py audit \
  --pptx /app/work/versions/v1/after.pptx --plan /app/work/versions/v1/plan.json \
  --out /app/work/versions/v1/audit.json
python -B /skills/weekly-skill/scripts/slidetool.py render \
  --pptx /app/work/versions/v1/after.pptx --outdir /app/work/versions/v1/previews --dpi 110
# 将 render.json 对应的 PNG 指标写入最终 audit：
python -B /skills/weekly-skill/scripts/slidetool.py audit \
  --pptx /app/work/versions/v1/after.pptx --plan /app/work/versions/v1/plan.json \
  --out /app/work/versions/v1/audit.json
```

本例有效 chart 应在 `audit.json.native_chart_checks` 中显示 `status=pass`、`workbook_comparison=executed`，且每个 series 引用的 comparisons 全为 true。把缓存 B2 或 workbook B2 单独改为其他值后必须失败；缺 openpyxl 时是 `unexecuted` 而非通过。没有原生 chart 的 deck 为 `informational`。

渲染目录应含 `contact_sheet.png` 和 `render.json`，后者记录逐页 PNG、页码缩略图及源图/接触表真实尺寸。缺 LibreOffice/pdftoppm 为 `failed`，只有 PDF 或 Pillow/接触表失败为 `partial`，均不能用静态 audit 掩饰。最终 audit 会检查对应 PNG 的 `blank_page` 和 `edge_ink`；找不到渲染记录时为 `unexecuted`，仍需人工视觉复核。

无法更新内嵌 workbook、缓存或渲染时，结果标 `partial` 并列出剩余事项；不能用 evidence_map 的 `all_pass` 填补这些未完成验证。
