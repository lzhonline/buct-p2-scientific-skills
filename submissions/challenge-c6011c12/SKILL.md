---
name: unified-scientific-figure-series
description: G01 系列科研图素材与风格统一。用 series_style.json 锁定同一 reference、素材到阶段映射、palette/font/stroke/icon 规则，指导 Agent 调用真实图像生成或编辑工具逐图重制并视觉核对；对生成 SVG 实测 XML、方向、可编辑元素、文字保留、整幅栅格冒充及可选 id/文本/样式约束，交付可编辑 SVG、案例要求 PNG、asset_to_stage.json 与真实校验记录；脚本不冒充图像生成。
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
5. **逐图视觉核对**：并排查看 source、共同 reference、编辑后 SVG 渲染和 PNG；逐项确认科学内容、节点数、连接/箭头、布局方向、对象数量、字体与颜色。记录通过项、遗留差异和修复轮次。生成 SVG 在注册表设置 `preserve_ids`、`preserve_text` 和 `enforce_svg_style:true`，由 `validate` 实测 XML/命名空间、方向、可编辑图形、逐条源文字保留、超画布或整幅位图冒充及指定 DOM/样式约束。保留 id 同时要求标签和几何/布局属性不变；样式检查包括全局字体、渐变 stop-color、paint server 引用和线宽。`node_count` 仍只验证声明，不能从像素证明节点数。

### 4. 静态校验与最终交付

将最终配置复制为 `/app/output/series_style.json`；其中相对路径以验证时 `--work` 为根，因此推荐最终图稿、源工作副本和素材都在 `/app/output`，执行：

```bash
python /skills/weekly-skill/scripts/style_registry.py validate \
  --config /app/output/series_style.json --work /app/output
```

它写 `/app/output/style_validation.json`，检查文件存在、路径不逃逸、必需对象/数量声明、HEX、重复 stage、已声明生成输出非空。`all_pass=true` 不等于视觉或科学验收通过。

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

自检使用临时合成有效/无效 SVG，验证注册表、路径边界和真实 XML/DOM 检查，不代表正式图稿生成或视觉效果。
