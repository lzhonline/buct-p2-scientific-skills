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

`slidetool.py` 负责模板继承、构建与渲染审计，`evidence_map.py` 负责页级证据约束，verify/finalize 与 `agent-6aefb2fd` 一致。Python ≥3.9、python-pptx、Pillow；导出预览需 LibreOffice `soffice` 和 pdftoppm。证据脚本只用标准库。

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

**all_pass 不是科学验证，也不是模板/渲染验证。`scientific_content_verified=false` 是固定边界。**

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

## 运行与诚实降级

```bash
python -B scripts/slidetool.py inspect --pptx template.pptx --out template_inspect.json
python -B scripts/slidetool.py build --plan plan.json --template template.pptx --out deck.pptx
python -B scripts/slidetool.py audit --pptx deck.pptx --plan plan.json --out audit.json
python -B scripts/slidetool.py render --pptx deck.pptx --outdir previews --dpi 110
```

图片按原像素宽高比适配目标区域，不能分别强制 width/height 拉伸。文本过多时优先精简、合理分页或改用真实 layout；不得靠极小字号隐藏溢出。渲染器或字体缺失、页面适配不完整时写 uncertainty 并保持 partial。只有真实生成 PDF/PNG 才列入 artifacts，不能伪造视觉通过记录。
