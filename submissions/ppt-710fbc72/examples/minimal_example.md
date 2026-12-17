# 最小示例：真实模板继承与全册格式适配

> 模板、论文、图片和检查结果均为合成示例；示例中的预期输出不是平台成绩。

## 输入与版式映射

输入 `/input/template.pptx`、`/input/paper.pdf`、`/input/fig3.png`。先执行：

```bash
python -B /skills/weekly-skill/scripts/slidetool.py inspect \
  --pptx /input/template.pptx --out /app/work/template_inspect.json
```

假设 inspect 确认 master 0 含真实 layout `Title and Content`，title placeholder idx=0、body idx=1。`/app/work/layout_map.json`：

```json
{
  "master_index": 0,
  "layouts": {"Title and Content": {"title": 0, "body": 1}},
  "slides": [{"id": "result-01", "layout": "Title and Content",
               "title_idx": 0, "body_idx": 1}],
  "theme": {"inherit_fonts": true, "inherit_colors": true},
  "allowed_direct_overrides": ["9pt source footer"]
}
```

若实际模板没有此 layout，必须选择真实存在的 layout 或停止报告，不可仅把另一个 layout 改名冒充。

## plan 与来源检查

下列 `evidence` 是 `sources` 的等值镜像，供原 slidetool 生成证据页脚；两个字段不可漂移。

```json
{
  "meta": {"title": "Synthetic template adaptation", "audience": "reviewers",
           "duration_min": 4, "slide_count": 2, "max_slides": 2, "version": "format-v1"},
  "change_records": [{"version": "format-v1", "action": "template_adaptation",
                       "detail": "统一两页 layout、主题字体与图注位置"}],
  "slides": [
    {"id": "context", "type": "content", "layout": "Title and Content",
     "title": "研究问题与模板样式分离",
     "bullets": ["内容来自论文", "样式继承模板"],
     "claim": "模板适配不改变研究问题",
     "sources": [{"source": "paper.pdf", "locator": "PDF p.2, Introduction, Section 1"}],
     "evidence": [{"source": "paper.pdf", "locator": "PDF p.2, Introduction, Section 1"}],
     "notes": "先介绍研究问题，再口头说明本例只演示格式适配。"},
    {"id": "result-01", "type": "content", "layout": "Title and Content",
     "title": "结果图保持比例并沿用统一图注",
     "bullets": ["图：论文 Fig.3", "来源：同页页脚"],
     "claim": "结果页保留证据来源和可编辑版式",
     "sources": [{"source": "paper.pdf", "locator": "PDF p.5, Results, Fig.3"}],
     "evidence": [{"source": "paper.pdf", "locator": "PDF p.5, Results, Fig.3"}],
     "figure": {"path": "fig3.png", "origin": "paper_figure",
                "caption": "合成论文 Fig.3；等比缩放，不裁切坐标"},
     "notes": "指向图轴和对照区域，说明导出时重点检查字体和页脚。"}
  ],
  "qa": []
}
```

```bash
python -B /skills/weekly-skill/scripts/evidence_map.py validate \
  --plan /app/work/plan.json --root /input --out /app/output/evidence_map.json
python -B /skills/weekly-skill/scripts/slidetool.py build \
  --plan /app/work/plan.json --template /input/template.pptx --out /app/output/deck.pptx
python -B /skills/weekly-skill/scripts/slidetool.py audit \
  --pptx /app/output/deck.pptx --plan /app/work/plan.json --out /app/output/audit.json
python -B /skills/weekly-skill/scripts/slidetool.py render \
  --pptx /app/output/deck.pptx --outdir /app/output/previews --dpi 110
# 渲染后重跑，以记录对应 PNG 的 blank_page/edge_ink：
python -B /skills/weekly-skill/scripts/slidetool.py audit \
  --pptx /app/output/deck.pptx --plan /app/work/plan.json --out /app/output/audit.json
```

`/app/output/previews/render.json` 应记录真实 `status`、PDF/PNG、`contact_sheet.png` 以及源图、缩略图和接触表宽高；接触表页码对应导出页序，缩略图不拉伸。PDF+PNG+接触表齐全才是 `success`，PDF-only 或 Pillow 失败为 `partial`，无 soffice/pdftoppm 为 `failed`。没有渲染记录时 audit 的图像检查是 `unexecuted`，不能写成视觉通过。

如果结果页使用原生 chart 而非图片，`native_chart_checks.status=pass` 还要求每个 series 的公式/缓存与内嵌 workbook 逐值一致；只改缓存或 workbook 会失败，缺 openpyxl 为 `unexecuted`。本例使用 Fig.3 图片且无原生 chart 时为 `informational`。

## 批量格式记录与视觉验收

`/app/work/format_audit.json` 的示意结构：

```json
{
  "slides": [
    {"id": "context", "master": 0, "layout": "Title and Content",
     "title_placeholder_idx": 0, "theme_font_inherited": true,
     "direct_color_overrides": [], "image_aspect_ratio_preserved": null},
    {"id": "result-01", "master": 0, "layout": "Title and Content",
     "title_placeholder_idx": 0, "theme_font_inherited": true,
     "direct_color_overrides": [], "image_aspect_ratio_preserved": true}
  ],
  "rendered_visual_review": "pending_actual_export"
}
```

逐页查看真实 PNG 后，才能把 pending 改为实际观察结果。若发现 CJK 字体回退、文本裁切或图注碰撞，修正 plan/版式并重跑全流程。没有 soffice 时不生成假 PNG，结果保持 `partial`，写明未做真实导出验收；`evidence_map.all_pass` 和静态 `audit.ok` 都不能替代视觉验收。
