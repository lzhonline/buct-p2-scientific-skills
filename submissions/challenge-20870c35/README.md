# 循证学术汇报 PPT Skill — 说明文档

赛题：学术 PPT 方向 · 学术汇报内容组织（challenge `challenge-20870c35`，2026-12 跨赛道）。

## 目录结构

```text
challenge-20870c35/
├── SKILL.md
├── README.md
├── SUBMISSION.md
├── scripts/
│   ├── slidetool.py          # inspect / build / adapt / audit / render
│   ├── verify_contract.py    # result.json 契约守卫
│   └── finalize_result.py    # 由 results_bundle.json 组装并校验 result.json
└── examples/
    └── minimal_example.md
```

## 依赖

- Python ≥ 3.9；`python-pptx`（构建/改编/审计 PPTX）；`Pillow`（读图片尺寸，python-pptx 依赖）。
- 预览渲染（可选）：LibreOffice `soffice`（PPTX→PDF）+ `pdftoppm`（PDF→PNG）。`soffice` 缺失时 `render` 返回 2，不生成假预览；`pdftoppm` 缺失时保留真实 PDF 并记录“PDF only”错误。
- 无网络、无 API Key。

## 接口

```bash
python scripts/slidetool.py inspect --pptx template.pptx --out /app/work/template_info.json
python scripts/slidetool.py build  --plan /app/work/plan.json --template template.pptx --out /app/output/deck.pptx
python scripts/slidetool.py adapt  --start start.pptx --plan /app/work/plan.json --out /app/output/deck.pptx
python scripts/slidetool.py audit  --pptx /app/output/deck.pptx --plan /app/work/plan.json --out /app/output/audit.json
python scripts/slidetool.py render --pptx /app/output/deck.pptx --outdir /app/output/previews --dpi 110
python scripts/slidetool.py --self-test
```

## plan.json 结构

```json
{
  "meta": {"title": "...", "audience": "组会/答辩/评审", "duration_min": 10, "slide_count": 8, "font": "可选字体名"},
  "slides": [
    {"type": "title", "layout": "Title Slide", "title": "报告题目", "subtitle": "姓名/单位/日期",
     "claim": "", "evidence": [], "notes": "开场讲稿"},
    {"type": "content", "layout": "Title and Content", "title": "结论式标题（一句话主张）",
     "bullets": [{"text": "...", "level": 0}, {"text": "...", "level": 1}],
     "claim": "页级主张", "evidence": [{"source": "paper.pdf", "locator": "Fig. 2, p.4", "quote": "原文短句"}],
     "figure": {"path": "/input/fig2.png", "caption": "图注（含出处）"},
     "notes": "口语讲稿：指出图里该看的地方、承接下一页；不要复述 bullet"},
    {"type": "closing", "layout": "Title and Content", "title": "局限与下一步", "bullets": ["..."],
     "claim": "...", "evidence": [{"source": "paper.pdf", "locator": "Discussion p.9"}], "notes": "..."}
  ],
  "qa": [{"question": "可能被追问的问题", "answer": "回答要点", "evidence": "对应页/图"}]
}
```

## 审计规则（audit）

1. `meta.title`、`meta.audience`、`meta.duration_min`、`meta.slide_count` 必填；可见页数 == `meta.slide_count` == `plan.slides` 数量；隐藏备答页数量 == `plan.qa` 数量，均不计入正文。
2. 每页有标题且与计划标题一致，计划 bullets 逐条出现在页面可见文本中，讲稿备注与计划一致（缺备注为 warning，漂移为 error）；计划 layout 与实际 layout 不一致会警告（`adapt` 允许保留起始稿 layout）。备注与页面文字按英文单词/中文二字片段计算 token Jaccard，≥ 0.55 报 warning。
3. 非首页/非结尾页若 `evidence` 为空报 warning；每条证据定位还必须出现在该页可见文本中，否则 error。指定图片源文件可用时按 SHA-256 核对实际嵌入图片，不能用同页无关图片冒充；源文件不可用时明确降级为 warning。
4. 对文本框做静态边界与行高/字宽估算，可能的越界或纵向溢出写入 `layout_risks` 和 warning。该检查不是真实排版测量，不能替代渲染预览；`audit.ok` 仅表示无 error。
5. 节奏：`visible_slides / duration_min` 建议在 0.25–2.0 页/分钟。
6. 输出 `audit.json`；退出码 0 表示无 error，warning 仍应修改计划或在具备渲染环境时复核。

## 设计取舍

- **模板优先**：`build` 用模板的 layouts/母版/主题；默认先清空模板里自带的示例页（`--keep-template-slides` 可保留）。指定 layout 必须按名称精确匹配（忽略大小写），不存在时直接报错，不静默换版式；有标题的页面要求 layout 提供标题占位符。
- **原位改编**：`adapt` 在起始稿上替换标题、正文、讲稿及可选新图；计划未提供或为空的旧占位符文字会清空，避免残留，原有图片/图形等非占位符对象保留。计划页数少于起始稿时删除多余尾页并记录。
- **图文几何**：同时有正文和图片时缩窄正文占位符并保留其原高度，图片放在右栏，避免叠字；兼容 `python-pptx 1.0.x` 对继承占位符只写 `width` 会把高度实体化为 0 的行为。图片路径缺失或读取失败会报错，不再静默跳过。
- **隐藏备答页**：`qa` 生成使用 `Title and Content` layout 的页面并设 `show="0"`。
- **页脚来源**：每页底部自动加一行小字"源: locator"，让页级证据在放映/审阅时可见。

## 适用边界

- 不负责论文精读结论本身、不负责科研绘图素材生产；只做"从已有材料到可讲页面"的组织与交付。
- 内容正确性由 Agent 对源材料的引用保证；脚本只做结构与一致性审计，不能替代科学判断。
- 隐藏的 3 个正式案例由平台提供，本目录不含任何正式答案。

## 自检

```bash
python scripts/slidetool.py --self-test
# 从 buct-p2 根目录运行独立回归测试（合成数据）：
python tests/audit_slidetool.py
```

自检会：用 python-pptx 生成模板与起始稿 → `build` 4 页 + 1 隐藏备答页 → `audit` 通过 → `adapt` 改编并检查旧正文清理与原图保留 → 验证未知布局拒绝、正文/图片几何不重叠、标题/证据/图片篡改可被审计发现、长文本产生静态溢出警告。无 LibreOffice 时还检查 render 不产生伪造 PDF/PNG。独立测试文件为 `tests/audit_slidetool.py`，全部使用临时合成材料，不是正式案例或平台成绩。
