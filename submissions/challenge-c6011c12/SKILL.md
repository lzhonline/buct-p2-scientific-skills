---
name: unified-scientific-figure-series
description: G01 系列科研图素材与风格统一。用 series_style.json 锁定同一 reference、素材到阶段映射、palette/font/stroke/icon 规则，指导 Agent 调用真实图像生成或编辑工具逐图重制并视觉核对；对生成 SVG 实测 XML、方向、可编辑元素、文字保留、整幅栅格冒充及可选 id/文本/样式约束，preserve_nodes 时强制比较所有可见科学图形的顺序/ID/tag/几何签名、无 id 图形和 connector 箭头方向，交付可编辑 SVG、案例要求 PNG、asset_to_stage.json 与真实校验记录；脚本不冒充图像生成。
---

# G01 系列科研图素材与风格统一

适用于已有多张科研示意图、流程图或机制图，需要统一视觉语言但不能改变科学含义的任务。核心原则是：**同一参考与素材映射贯穿全系列，真实图像工具负责画面，注册表负责可复核约束，Agent 负责逐图视觉验收。**

## 环境与交付约束

- 原始任务、契约和素材在 `/input`；先读 `/input/case.json`、`/input/task.md`，登记真实文件，不从文件名猜科学内容。
- 所有中间配置、工作副本、渲染预览在 `/app/work`；最终图稿、`asset_to_stage.json`、`series_style.json`、审计记录和 `result.json` 在 `/app/output`。
- 提交包中的脚本不会生图。必须调用运行环境实际提供的图像生成/编辑工具；若源为 SVG，优先用 SVG DOM/矢量编辑器局部替换，之后真实渲染检查。
- 最终 `result.json` 保留完整原始 `output_contract`，写真实来源、图稿、配置、变更与不确定性。不得写密钥，不得交付预制正式答案。

## 标准流程

### 1. 尽早建立契约回退结果与风格注册表

```bash
python /skills/weekly-skill/scripts/verify_contract.py --print-fields --case /input/case.json
python /skills/weekly-skill/scripts/finalize_result.py --case /input/case.json --out /app/output --init
python /skills/weekly-skill/scripts/style_registry.py init --case /input/case.json --work /app/work
```

把需要的源图、共同 reference 和素材复制到 `/app/work`，在 `/app/work/series_style.json` 填入任务真实信息。`init` 只写未填充模板，不会生成任何图像；不要直接交付模板。

### 2. 先固定系列规范，再动图

注册表全局 `global.palette/font/stroke/icon` 均必填；颜色用 `#RRGGBB` 或 `#RRGGBBAA`。每张图必须填：

- `id`、`source`、`output`/`outputs`、`orientation`（`landscape|portrait|square`）；
- `preserve_nodes: true` 与正整数 `node_count`（也可用节点列表或整数简写）；
- `objects`：每个对象含唯一 `id`，且恰有 `asset`、`path`、`reference` 之一，另有唯一 `stage`、布尔 `required`、正整数 `count`。
- 输出只有真实生成后才标 `generated: true`。此时验证器要求文件存在且非空；未生成也必须给安全工作目录内路径，但不伪装成已交付文件。

同一系列的共同 reference、素材命名和 `asset → stage` 语义不得逐图漂移。同一张图内两个对象使用同一 stage 会作为冲突拒绝；若确需组合，应先组成一个有明确 id 的复合素材，再登记一个 stage，并在变更记录说明。

### 3. 用真实工具逐图生成/编辑

对每张图重复以下闭环，而不是只写提示词或配置：

1. 向实际图像生成/编辑工具提供**相同的 reference + asset map**，同时提供该图源图、布局方向、节点清单和保留要求。位图重绘时明确“只统一视觉语言，不改机制、变量、箭头因果、节点连接与数量”。
2. 源为 SVG 时优先局部 DOM/矢量编辑：替换指定素材、palette、font、stroke、icon，不重排非目标节点；保留文本为文本，交付可编辑 SVG，不把整幅栅格图包进 SVG 冒充可编辑。
3. 按案例要求真实导出 PNG；尺寸、方向与 SVG 一致。可用环境已有渲染器，记录工具、参数和来源；工具不可用时明确失败，不创建空文件充数。
4. 生成 `/app/output/asset_to_stage.json`，记录每个对象的真实资产路径、stage、required、count 和使用图 id。路径应与注册表一致。
5. **逐图视觉核对**：并排查看 source、共同 reference、编辑后 SVG 渲染和 PNG；逐项确认科学内容、节点数、连接/箭头、布局方向、对象数量、字体与颜色。记录通过项、遗留差异和修复轮次。生成 SVG 在注册表设置 `preserve_ids`、`preserve_text` 和 `enforce_svg_style:true`，由 `validate` 实测 XML/命名空间、方向、可编辑图形、逐条源文字保留、超画布或整幅位图冒充及指定 DOM/样式约束。`preserve_nodes:true` 的 `scientific_topology` 另强制比较源/输出**所有可见图形的顺序、id、tag、几何签名**、逐 tag/无 id 计数、可见 text 数和 marker-start/mid/end 方位；无 id path 删除、无 marker 的同 id path/rect 移动、tag/id 替换、顺序交换、端点反转或 marker 方位改变均失败，纯样式变化允许。defs 声明不直接重复计数，可见 use 及其实例按规则计数，隐藏组不计。保留 id 同时要求标签和几何/布局属性不变；样式检查包括全局字体、渐变 stop-color、paint server 引用和线宽。显隐/字体静态解析支持 `<style>` 的简单 tag/.class/#id 选择器、逗号、specificity、源码顺序与 `!important`，inline 覆盖普通 class/属性，祖先 display:none/opacity:0 隐藏后代；这不是完整浏览器 CSS 引擎，复杂选择器必须真实渲染复核。报告 actual node count 是真实 XML 可见实例计数，**不与声明 `node_count` 强行相等**，也不能代替像素/语义视觉验收。

#### 每图必须执行的“生成 → 渲染 → 局部修复 → 复检”轮次

以下提示是交给 **Agent 和环境真实图像工具**的操作指令，不是 `style_registry.py` 的功能；脚本只验证文件和 DOM，不会根据提示生图。每轮在 `/app/work/rounds/{figure_id}/rNN/` 保留输入副本、工具提示、实际输出、渲染图和复检记录，最终只复制通过轮次到 `/app/output`。

1. **r01 生成/编辑**：向真实工具同时附加共同 reference、当前 source 和资产，使用下述提示，变量必须替换为注册表真实值，不可只保存提示而不调用工具：

   ```text
   仅编辑 {source_path}，输出可编辑 SVG 到 {round_svg_path}。
   共同参考：{reference_path}；资产到阶段映射：{asset_map_json}。
   全局字体为 {font_family}，描边为 {stroke_color} / {stroke_width_pt} pt。
   保留这些 id、文字、几何和科学关系：{preserve_contract_json}。
   只允许目标素材与视觉样式变化；不得改变数据、节点数量、箭头因果、坐标轴或非目标布局。
   ```

2. **真实渲染**：用环境已有渲染器把该轮 SVG 渲染为 PNG；例如环境提供 rsvg-convert 时可执行 `rsvg-convert {round_svg_path} > {round_png_path}`，否则使用实际可用的渲染工具。记录完整命令/工具版本、退出状态和输出 hash；渲染失败则本轮失败，不创建空 PNG，也不声称脚本已渲染。打开渲染图，与 source/reference 并排核对并记录问题所对应的元素 id。

3. **先跑审计，再生成 rNN+1 局部修复提示**：每轮更新注册表输出路径到本轮文件并运行 `validate`。将 `style_validation.json` 中真实失败项、上一轮 SVG 和渲染图一起交给编辑工具，禁止用“整张重画”规避局部问题：

   ```text
   在 {previous_round_svg_path} 上只修复 {failed_element_ids}。
   必须消除这些已测问题：{failed_checks_json}。
   字体失败：只给可见 text/tspan 设置或继承 {font_family}，隐藏文字不算。
   id/几何失败：从源恢复对应标签和几何属性，不改其他节点。
   scientific_topology 失败：恢复缺失的无 id/有 id 图形、connector 原几何与 marker-start/mid/end 方位，不只补声明计数。
   保留所有已通过检查；输出 {next_round_svg_path}，不得整图栅格化。
   ```

   `series_cross_figure_declared_sets` 中的数据颜色或线宽集合差异只是报告，不要把允许的数据色强行改成同色；若 `series_enforced_global_font` 失败，则必须逐图修复可见文字的真实 direct/inherited 字体声明。

4. **复检并决定下一轮**：重新渲染 rNN+1，重新执行相同 `validate` 和人工视觉清单；确认旧失败已消失且没有新失败，记录本轮 SVG SHA-256、源/输出可见文字数、actual XML 实例数、marker connector 数、保留 id 几何差数及资产 hash 缺失/复用。未通过就仅针对新失败进入下一轮；达到真实通过后才把 `generated:true` 用于最终输出。工具不可用或轮次耗尽仍有问题时交付 `partial`，列出未决项。

### 4. 静态校验与最终交付

将最终配置复制为 `/app/output/series_style.json`；其中相对路径以验证时 `--work` 为根，因此推荐最终图稿、源工作副本和素材都在 `/app/output`，执行：

```bash
python /skills/weekly-skill/scripts/style_registry.py validate \
  --config /app/output/series_style.json --work /app/output
```

它写 `/app/output/style_validation.json`，检查文件存在、路径不逃逸、必需对象/数量声明、HEX、重复 stage、已声明生成输出非空。`scientific_topology` 的 measured 保留源/输出 actual node counts、逐 tag/无 id 计数、可见文字、connector 与差异明细；`series_checks`/`series_metrics` 还逐 SVG 汇总 SHA-256、可见字体/颜色/线宽集合、源/输出可见文字数、actual 实例数、marker connector 数和保留 id 几何差数，并汇总资产 hash 复用与缺失；多图强制样式时逐图验证可见文字实际声明全局字体。跨图集合差异仅作报告，允许的数据颜色差异不会单独判失败，声明 node_count 不被拿来强行等同 XML 元素数。`all_pass=true` 不等于视觉或科学验收通过。

`/app/work/results_bundle.json` 示例结构：

```json
{
  "status": "success",
  "results": {
    "figures": [{"id": "figure-1", "svg": "figure-1.svg", "png": "figure-1.png", "visual_review": "passed"}],
    "style_validation": {"all_pass": true},
    "asset_to_stage": "asset_to_stage.json"
  },
  "sources": [{"file": "真实源图.svg", "locator": "/input/真实源图.svg"}],
  "uncertainty": [],
  "change_records": [{"action": "style-unify", "detail": "真实局部编辑；节点与方向经逐图视觉核对"}],
  "artifacts": ["figure-1.svg", "figure-1.png", "series_style.json", "asset_to_stage.json", "style_validation.json"],
  "overrides": {"契约中实际存在的字段": "由真实结果填写"}
}
```

`overrides` 只放当前案例 `output_contract` 实际要求的字段；不要用示例字段替代契约。若视觉检查未完成、某图缺失或契约字段未映射，用 `partial`，在 `uncertainty` 明写。最后：

```bash
python /skills/weekly-skill/scripts/finalize_result.py --case /input/case.json \
  --out /app/output --bundle /app/work/results_bundle.json
python /skills/weekly-skill/scripts/verify_contract.py --case /input/case.json \
  --result /app/output/result.json --out-dir /app/output
```

清理 `/app/output` 与提交目录中的缓存、临时预览和无关文件，只交付真实最终结果与必要配置。

## 自检

```bash
python -B /skills/weekly-skill/scripts/style_registry.py --self-test
python -B /skills/weekly-skill/scripts/verify_contract.py --self-test
```

自检使用临时合成有效/无效 SVG，验证注册表、路径边界、真实 XML/DOM、无 id 节点删除的 scientific_topology 拒绝，以及 inline style 对显隐/字体属性的双向优先级。仓库 figure audit 现为 **33 项**，另覆盖所有可见图形的顺序/id/tag/几何签名、无 marker 同 id 移动/替换，以及简单 CSS class 隐藏组删除不误报；不代表正式图稿生成或视觉效果。
