# 最小调用示例（合成材料，非正式案例）

> 所有标题、数据、图片均为**示意**，不代表任何正式案例。

## 1. 合成素材

- 模板：`/input/template.pptx`（由 python-pptx 默认模板另存，含 `Title Slide`、`Title and Content` 等 layout）
- 图片：`/input/fig_demo.png`（合成柱状图）

`task.md`（示意）：

> 面向课题组组会，8 分钟，4 页正文；说明背景、方法主线、一个结果与限制；给出讲稿备注与 1 个问答备答。

## 2. 计划文件（`/app/work/plan.json`）

```json
{
  "meta": {"title": "Demo talk", "audience": "lab meeting", "duration_min": 8, "slide_count": 4},
  "slides": [
    {"type": "title", "layout": "Title Slide", "title": "Demo: evidence-mapped talk",
     "subtitle": "Synthetic example", "claim": "演示主题", "evidence": [], "notes": "开场 30 秒，说明这是示意材料。"},
    {"type": "content", "layout": "Title and Content", "title": "Background: one claim per slide",
     "bullets": [{"text": "Point A: 12.5", "level": 0}, {"text": "Point B", "level": 1}],
     "claim": "背景结论", "evidence": [{"source": "paper.pdf", "locator": "Fig. 1, p.2", "quote": "..."}],
     "figure": {"path": "/input/fig_demo.png", "caption": "示意数据图（合成）"},
     "notes": "只讲背景，指出后面方法部分会回应这里的缺口。"},
    {"type": "content", "layout": "Title and Content", "title": "Result: treated group shows higher response",
     "bullets": [{"text": "Mean 20.2 vs 12.0", "level": 0}], "claim": "处理组更高",
     "evidence": [{"source": "demo.csv", "locator": "tables/group_tests.csv"}],
     "notes": "先指柱子再报数字；强调样本量很小。"},
    {"type": "closing", "layout": "Title and Content", "title": "Limitations & next steps",
     "bullets": [{"text": "Small synthetic sample"}, {"text": "Next: real cohort"}],
     "claim": "边界清楚", "evidence": [{"source": "paper.pdf", "locator": "Discussion p.9"}],
     "notes": "留 1 分钟给提问。"}
  ],
  "qa": [{"question": "Why three groups?", "answer": "To show a dose-response pattern; see slide 2.", "evidence": "Fig. 1"}]
}
```

## 3. 调用

```bash
python /skills/weekly-skill/scripts/slidetool.py inspect --pptx /input/template.pptx
python /skills/weekly-skill/scripts/slidetool.py build --plan /app/work/plan.json \
  --template /input/template.pptx --out /app/output/deck.pptx
python /skills/weekly-skill/scripts/slidetool.py audit --pptx /app/output/deck.pptx \
  --plan /app/work/plan.json --out /app/output/audit.json
python /skills/weekly-skill/scripts/slidetool.py render --pptx /app/output/deck.pptx \
  --outdir /app/output/previews --dpi 110
```

示意 audit 输出：

```json
{"ok": true, "errors": [], "warnings": [],
 "stats": {"visible_slides": 4, "backup_slides": 1, "pace_slides_per_min": 0.5,
           "notes_duplicate_slides": 0, "slides_without_evidence": 0}}
```

## 4. 组装 `result.json`

`/app/work/results_bundle.json`：

```json
{
  "status": "success",
  "results": {
    "deck": "deck.pptx", "audit": "audit.json",
    "visible_slides": 4, "backup_slides": 1,
    "previews": ["previews/deck.pdf", "previews/slide-1.png"]
  },
  "sources": [{"file": "paper.pdf", "locator": "input/paper.pdf"}],
  "uncertainty": [],
  "change_records": [{"action": "build", "detail": "4 content slides + 1 hidden Q&A slide from template"}],
  "artifacts": ["deck.pptx", "audit.json", "previews/deck.pdf"],
  "overrides": {"summary": "示意：4 页汇报 + 1 页隐藏问答备答，已通过结构审计。"}
}
```

```bash
python /skills/weekly-skill/scripts/finalize_result.py \
  --case /input/case.json --out /app/output --bundle /app/work/results_bundle.json
```
