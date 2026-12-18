# SUBMISSION — G01 系列图素材与风格统一

## 好任务

系列科研图常见的问题不是单张“不好看”，而是同一机制在不同图中的图标、颜色、字重、线宽和素材语义各自漂移；若直接整图重绘，又容易改节点数、箭头关系、布局方向和科学限定语。本任务把风格统一与科学保真同时列为验收对象，并要求可编辑图稿和可复核的素材映射，而不是只交一张不可追踪的位图。

## 好作品

本提交提供 `series_style.json` 工作流和 `scripts/style_registry.py`。注册表集中管理来源、输出、方向、节点保留、对象资产/阶段/数量及全局 palette/font/stroke/icon。除路径、计数和冲突检查外，验证器对生成 SVG 实测 XML/DOM、方向、可编辑图形、文本可编辑性、整幅 base64 栅格冒充，以及可选 id/精确文本/字体/填充/描边约束。`preserve_nodes:true` 时 `scientific_topology` 强制比较所有可见图形（含无 id 节点）的顺序、id、tag、几何 SHA-256、可见 text 数和 marker-start/mid/end 方位；defs/use 实例按明确规则计数，纯样式变化允许，无 id path 删除、无 marker 同 id 移动/替换、顺序交换、端点或 marker 方向反转失败。报告 actual XML 实例数但不强行与声明 node_count 相等。`series_checks`/`series_metrics` 逐图汇总 SVG SHA-256、可见字体/颜色/线宽、源/输出可见文字数、actual 实例与 connector 数、保留 id 几何差数，并汇总资产 hash 复用/缺失；多图强制样式时逐可见文字核实全局字体，跨图数据颜色差异只报告不误杀。Skill 明确要求 Agent 调用实际图像生成/编辑工具，执行可复核的分轮生成、真实渲染、按失败 id 局部修复和复检；脚本没有也不声称有图像生成能力。

## 好效果

本地真实验证仅覆盖合成边界：`style_registry.py --self-test` 的有效注册表与 inline 优先案例通过，缺失素材、路径逃逸、非法数量、非法颜色、重复 stage、空生成输出、inline 错误字体、inline 隐藏和无 id 节点删除等 9 类篡改被拒绝。仓库级 `python -B tests/audit_buct_figures.py` 与另两题共同运行 **33 项测试并通过**；本包覆盖非法 SVG/命名空间、超画布栅格冒充、隐藏占位文字、几何或保留 id 改变、响应式 viewBox、渐变 stop-color、线宽和仅通用字体等边界，并新增无 id path 删除、marker-end/start 方向改变、connector 端点反转拒绝，以及每个可见图形的顺序/id/tag/几何签名比较（无 marker 同 id path/rect 移动或替换也失败）、合法纯样式通过、简单 CSS 逗号/重要级联和 class 隐藏组删除不误报。还验证系列真实汇总、声明 node_count 不等同 XML 实例数、允许颜色差异不误杀、资产 hash 复用、隐藏全局字体声明不能代替可见文字，以及 display/visibility/opacity/font-size/font-family 的 inline style 与 presentation attribute 双向 CSS 优先级。`python -B tests/harness_smoke.py` 的 10 个隔离包流程均通过。未在本地生成正式案例图稿，未声称完成正式案例视觉评分，未预填与基础 Agent 的对照分数；这些需平台用真实案例和图像工具验证。
