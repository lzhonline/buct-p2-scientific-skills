# G01 系列图素材与风格统一 Skill

提交包：`challenge-c6011c12`。目标是把系列科研图的参考、素材映射与视觉规范变成可检查契约，同时把真正的生成、编辑和逐图视觉核对留给 Agent 的实际图像工具。

## 文件

```text
challenge-c6011c12/
├── SKILL.md
├── README.md
├── SUBMISSION.md
├── examples/minimal_example.md
└── scripts/
    ├── style_registry.py       # init / validate / --self-test
    ├── verify_contract.py      # 原样复制的契约守卫
    └── finalize_result.py      # 原样复制的 result.json 组装器
```

仅含 UTF-8 文本，无密钥、无二进制、无正式案例答案。

## 依赖与接口

`style_registry.py` 只依赖 Python ≥3.9 标准库；它**不生成、编辑、渲染或 OCR 图像**。实际作图工具、SVG 编辑器和 PNG 渲染器由运行环境提供。

```bash
python scripts/style_registry.py init --case /input/case.json --work /app/work
python scripts/style_registry.py validate --config /app/output/series_style.json --work /app/output
python scripts/style_registry.py --self-test
```

- `init` 默认不覆盖已有注册表；确需重建时显式 `--force`。
- `validate` 打印报告并写 `<work>/style_validation.json`；全部通过退出 0，否则 1，调用错误为 2。
- 相对路径以 `--work` 为根，绝对路径也必须位于该根内；拒绝 `..`、目录逃逸、缺文件和空生成输出。

## 注册表最小结构

```json
{
  "case_id": "来自 case.json",
  "reference": "reference.svg",
  "global": {
    "palette": {"ink": "#112233", "accent": "#AABBCC"},
    "font": {"family": "实际使用字体", "size_pt": 8},
    "stroke": {"color": "#112233", "width_pt": 0.7},
    "icon": {"style": "outline", "color": "#112233"}
  },
  "figures": [{
    "id": "fig-a",
    "source": "work-source-a.svg",
    "output": [
      {"path": "fig-a.svg", "generated": true},
      {"path": "fig-a.png", "generated": true}
    ],
    "orientation": "landscape",
    "preserve_nodes": true,
    "node_count": 4,
    "preserve_ids": true,
    "preserve_text": true,
    "enforce_svg_style": true,
    "objects": [
      {"id": "obj-a", "asset": "assets/a.svg", "stage": "stage-1", "required": true, "count": 1}
    ]
  }]
}
```

`output` 也可为字符串或带 `path/generated` 的对象，`outputs` 为等价别名。对象可用 `path` 或 `reference` 替代 `asset`，但三者必须恰有一个。若提供 `observed_count`，必须等于 `count`；若提供 `instances`/`paths` 列表，其长度也必须等于 `count`。

## 验证范围

真实检查包括 JSON 结构、图 id 唯一、源/参考/资产存在及 SHA-256、路径约束、方向、节点保留声明、对象 id/stage/required/count、同图 stage 冲突、palette 与相关颜色 HEX、生成输出非空。`generated:true` 的 SVG 还会解析真实 XML/DOM，验证命名空间、方向、可编辑图形元素、每条源文字精确保留、超画布或整幅位图冒充矢量，以及可选 `preserve_ids`、`preserve_text` 和 `enforce_svg_style`。保留 id 同时比较元素标签和几何/布局属性；样式检查覆盖实际全局字体、填充、描边、渐变 stop-color、paint server 引用及线宽。可见性与字体解析遵循 CSS 优先级：同节点 inline `style` 的 `display/visibility/opacity/font-size/font-family` 优先于 presentation attribute，`visibility/font-size/font-family` 采用最近的直接/继承声明，因此两种方向的覆盖都不会误判。响应式百分比 width/height 在有有效 viewBox 时允许。`extra_colors` 仅用于显式声明额外允许颜色，`allow_raster` 必须明确授权。输出含顶层 `all_pass`、`checks`、`series_checks`、`series_metrics`、`figures`、`errors` 和 `warnings`。

### 系列级真实汇总

`series_metrics.svgs` 对每个实际生成且可进入 SVG 审计的输出记录 `figure_id`、路径、`svg_sha256`、`visible_fonts`、`colors`、`stroke_widths`（另有换算后的 `stroke_widths_pt`）、源/输出可见文字数，以及 `preserve_id_geometry_difference_count`。字体来自可见 text 按 CSS 优先级解析的 direct/inherited DOM 声明（inline 优先于属性），不是渲染器字体替换结果；保留 id 未启用时几何差数为 `null`，不会伪装成已测量。即使 XML 无效，也保留可取得的 SVG SHA-256 和失败状态。

`series_metrics.cross_figure_declared_set_differences` 分别报告可见字体、颜色、线宽集合的 union/intersection、逐图缺失项与独有项。该差异报告是信息性的：**允许的数据颜色或线宽差异本身不会导致失败**。但当多张图启用 `enforce_svg_style:true` 时，`series_enforced_global_font` 要求每图每个可见文字节点都有 direct/inherited 全局字体声明，隐藏节点上的全局字体不能代替可见文字通过。

`series_metrics.assets` 汇总所有声明的资产/源/参考/输出，列出必需但缺失或无法取得 hash 的 `missing`，并按内容 SHA-256 汇总 `hash_reuse`。复用同一资产或同内容资产是可见证据而非错误；缺失仍由原有严格路径检查和 `series_asset_hash_coverage` 拒绝。`series_checks` 与原有 `checks` 一并决定顶层 `all_pass`。

真实边界：这些 DOM 检查能证明文件具有可解析的矢量结构及所声明的保留项，不能判断科学机制是否正确、像素里实际有几个节点、系列图视觉是否真正协调，也不能替代真实渲染和逐图视觉核对。

## 最终结果

统一使用 `/input`、`/app/work`、`/app/output`。尽早 `finalize_result.py --init`，最终 `--bundle`；`result.json` 必须含真实图稿/配置、完整原样 `output_contract`、`sources`、`uncertainty`、`change_records` 和 `artifacts`。再用 `verify_contract.py --out-dir /app/output` 验证。

开发回归：从仓库根目录执行 `python -B tests/audit_buct_figures.py`，全部为临时合成输入，不是平台成绩。
