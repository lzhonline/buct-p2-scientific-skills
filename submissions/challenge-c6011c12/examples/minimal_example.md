# 最小示例（合成流程，非正式案例答案）

本例只展示接口；没有附带正式图稿，也没有声称脚本已经生成图像。

## 1. 输入与尽早回退结果

假设 `/input/case.json` 含 `case_id="synthetic-series-demo"` 和要求 `figures`、`validation` 的 `output_contract`，`/input/task.md` 要求两张图统一风格并交付 SVG/PNG。先执行：

```bash
python /skills/weekly-skill/scripts/finalize_result.py --case /input/case.json --out /app/output --init
python /skills/weekly-skill/scripts/style_registry.py init --case /input/case.json --work /app/work
```

将真实源图与素材复制到 `/app/work`，填写注册表。不要把下面的合成 id、颜色或节点数当作正式任务内容：

```json
{
  "case_id": "synthetic-series-demo",
  "reference": "reference.svg",
  "global": {
    "palette": {"ink": "#222222", "accent": "#336699"},
    "font": {"family": "DejaVu Sans", "size_pt": 8},
    "stroke": {"color": "#222222", "width_pt": 0.7},
    "icon": {"style": "outline", "color": "#222222"}
  },
  "figures": [{
    "id": "demo-a", "source": "source-a.svg", "orientation": "landscape",
    "preserve_nodes": true, "node_count": 3,
    "objects": [{"id": "demo-object", "asset": "assets/object.svg", "stage": "stage-a", "required": true, "count": 1}],
    "output": [{"path": "demo-a.svg", "generated": false}, {"path": "demo-a.png", "generated": false}]
  }]
}
```

## 2. 真实图像工具与视觉检查

Agent 将该注册表、同一 `reference.svg` 和 `assets/object.svg` 传给环境实际提供的图像生成/编辑工具，逐图执行编辑。SVG 源优先 DOM 局部替换，保持科学内容、3 个声明节点及横向布局；随后真实导出 PNG。只有文件实际存在并逐图检查后，才把 `generated` 改为 `true`，并写：

```json
{
  "case_id": "synthetic-series-demo",
  "mappings": [{"figure_id": "demo-a", "object_id": "demo-object", "asset": "assets/object.svg", "stage": "stage-a", "required": true, "count": 1}],
  "visual_review": [{"figure_id": "demo-a", "scientific_content": "pass", "node_count": "pass", "orientation": "pass", "png_matches_svg": "pass"}]
}
```

此 `asset_to_stage.json` 是 Agent 对真实工作的记录，不能由静态验证器代写。每张图按“r01 生成/编辑 → 真实渲染并查看 → 按失败元素局部修复 → 重新渲染和复检”保留轮次；修复提示必须带真实失败检查和目标 id，不能只写提示却不调用工具。只有最终通过轮次才复制到输出目录。

## 3. 校验与 bundle

把最终使用的源工作副本、资产和输出放到同一验证根（本例 `/app/output`），使所有相对路径可解析，然后：

```bash
python /skills/weekly-skill/scripts/style_registry.py validate \
  --config /app/output/series_style.json --work /app/output
python /skills/weekly-skill/scripts/finalize_result.py --case /input/case.json \
  --out /app/output --bundle /app/work/results_bundle.json
python /skills/weekly-skill/scripts/verify_contract.py --case /input/case.json \
  --result /app/output/result.json --out-dir /app/output
```

`style_validation.json` 的 `series_metrics.svgs` 可核对每图 SVG SHA-256、可见字体/颜色/线宽、源/输出可见文字数及保留 id 几何差数；`assets.missing` 必须为空，`hash_reuse` 用于追踪复用。显隐和字体继承按 CSS 优先级解析，同节点 inline style 的 `display/visibility/opacity/font-size/font-family` 优先于 presentation attribute，不能用属性覆盖反向制造误判。跨图颜色集合不同只是信息，多图 `enforce_svg_style:true` 时则每图可见文字都必须实际声明全局字体。

`results_bundle.json` 的 `results` 填真实 `figures` 和 `validation`，`sources` 指向真实 `/input` 文件，`artifacts` 列出真实 SVG、PNG、两个配置及审计 JSON，`uncertainty` 记录未完成的视觉/工具检查，`overrides` 仅映射实际 `output_contract` 字段。最终 `result.json` 由组装器保留完整契约；示例未提供任何伪造数值或平台效果。
