# SUBMISSION — 公式解析与数学推理 Skill

## 好任务

读论文公式时，基础模型常见的失败是"看起来像 LaTeX，但结构错了"：上下标与括号层级错位、希腊字母与单位丢失、变量定义靠常识猜、数值代入算错或量纲不匹配；更糟的是在原始快照根本没有公式表示时，凭记忆补出公式。本题要求公式解析、变量解释、推导前提与数值复核都可追溯，并在材料不足时诚实降级。

## 好作品

`formula_tool.py` 提供四段确定性能力：

- **parse**：把 JATS 中的 MathML（`mfrac/msqrt/msub/msup/mfenced/mtable/…`）转为 LaTeX，保留 `formula_id` 与来源定位；`n_formulas=0` 时返回 note，提示走 `insufficient_evidence` 分支。
- **symbols**：从 JATS 段落抽取 `where X is …` / `X denotes …` / `其中 X 为 …` 定义，逐符号记录 `provenance`（`source_defined` / `agent_supplied` / `not_reported`）与原文段落 id、原句。
- **latex2expr + numeric**：把简单代数 LaTeX（含组合上下标、根式、相邻单字母与 MathML invisible times）转为 Python 表达式，按 `{value, unit}` 变量求值并追踪 SI 量纲（含 N/J/Pa/W/V 等导出单位与常见前缀），检测量纲不一致、未知单位、除零，并与 `claimed` 的 SI 值比较（`signed_diff`、非负 `abs_diff`、`rel_diff`、`match`）。
- **finalize_result.py**：按 `output_contract` 组装 `result.json`，未匹配字段以 `null` 保留键位并列入 `contract_coverage`，绝不编造。

适用条件：含 MathML 的 JATS/XML 或可粘贴的公式片段；不适用于符号微积分与方程求解，遇到 `\int/\sum/\partial` 会显式报错。

## 好效果

本地自检（`--self-test`）已验证：`E = m c^2` 的解析与 9e16 J 复算；默认 MathML 命名空间、两列分段矩阵、组合上下标、n 次根与对数；`1 cm + 1 m` 按 1.01 m 输出并与 SI claimed 比较；量纲不一致、缺变量值与非法单位显式失败；段落定义区分 `source_defined` 与 `not_reported`；无 `<math>` 的输入返回 0 条公式并附 note。仓库根目录的 `tests/audit_formula_tool.py` 提供独立合成回归审计。**与基础 Agent 的平台对照结果需由官方在固定案例上运行产生，本提交不预填分数。**
