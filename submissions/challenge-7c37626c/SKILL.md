---
name: formula-structure-and-verification
description: 公式解析与数学推理（科研阅读方向，Harbor Skill-Authoring）。当任务要求把论文公式（MathML/JATS 或文本快照）转成可校验 LaTeX、建立变量表并标回原文位置、对可计算公式做数值与量纲复算，或在缺少公式表示时诚实给出 partial/insufficient_evidence 时使用。
---

# 公式解析与数学推理 Skill

把论文公式读成**结构可校验的 LaTeX + 变量表 + 数值/量纲复算**：符号不丢位、每个符号定义可指回原文、可计算公式能代入复算、缺失的公式不靠记忆补。面向真实 JATS/XML 快照：能拿到什么就核什么，拿不到就明说。

## 运行环境（Harbor 契约）

- Skill 安装于 `/skills/weekly-skill`；输入为 `/input/case.json`、`/input/task.md` 及 `/input` 下材料（常见：`artifacts/publisher-source.xml` 出版商 JATS 原样副本、`artifacts/source-formulas.xml` 公式节点派生子集、PDF/文本）。
- 中间产物写 `/app/work`；最终结果写 `/app/output`（含 `result.json`，保留 `case_id` 与全部 `output_contract` 字段、`status`、`sources`、`uncertainty`、`change_records`）。
- 预算：64 次模型请求 / 900 秒 / 每回复 16384 tokens；先保存诚实中间产物再增量完善。
- 提交资源：≤50 个 UTF-8 文本文件、单文件 ≤500 KB、总量 ≤2 MB、无符号链接。

## 标准流程

1. **盘点输入**
   ```bash
   cat /input/task.md; cat /input/case.json
   python /skills/weekly-skill/scripts/verify_contract.py --print-fields --case /input/case.json
   python /skills/weekly-skill/scripts/finalize_result.py --case /input/case.json --out /app/output --init
   find /input -maxdepth 3 -type f | sort
   ```
   定位 `source-formulas.xml`、`publisher-source.xml` 或文本片段；确认题目要求（公式转 LaTeX / 变量表 / 推导分步 / 数值代入 / 结果复核）。

2. **解析 MathML → LaTeX**
   ```bash
   python /skills/weekly-skill/scripts/formula_tool.py parse \
     --xml /input/artifacts/source-formulas.xml --out /app/output/formulas.json
   ```
   输出 `formulas[]`：`formula_id`、`label`、`latex`、`symbols`、`source{file,locator,element_id}`。
   - 支持 `mrow/mi/mn/mo/mtext/mfrac/msqrt/mroot/msub/msup/msubsup/mfenced/mtable/mover/munder/semantics`；前缀/默认命名空间均按 local name 解析；`mi` 希腊字母转 `\alpha` 等，函数名转 `\mathrm{}`（`log/ln` 保留专用命令）。矩阵按实际列数输出，分段花括号与空定界符会转义保留。
   - **若 `n_formulas == 0`**：不要从记忆补公式。记录已检查的文件，把公式级推导/复算写为 `partial` 或 `insufficient_evidence`，只报告文本中可核对的指标与条件。

3. **变量表（带来源定位）**
   ```bash
   python /skills/weekly-skill/scripts/formula_tool.py symbols \
     --xml /input/artifacts/publisher-source.xml --formulas /app/output/formulas.json \
     --out /app/output/symbols.json [--defs /app/work/defs.json]
   ```
   - 自动从 JATS 段落中找 `where m is …`、`X denotes …`、`其中 X 为 …` 等定义，写入 `provenance=source_defined` 与段落 id/原句；
   - 原文没给定义的符号标 `not_reported`；你从上下文推断或按常识补充的定义写在 `/app/work/defs.json`（`{symbol: {"definition":"…","unit":"…","quote":"…","locator":"…"}}`），合并后标 `agent_supplied`——**必须与原文定义区分**，且不得冒充原文。

4. **数值与量纲复算**（仅对可由现有公式直接计算的量）
   - 把简单代数公式转成表达式：
     ```bash
     python /skills/weekly-skill/scripts/formula_tool.py latex2expr \
       --formula-id <id> --formulas /app/output/formulas.json --out /app/work/expr.txt
     ```
     支持 `\frac`、`\sqrt`、上下标、括号、`\cdot/\times`、常见希腊字母与函数；遇到 `\int/\sum/\partial` 等不支持结构会报错——此时不要强行计算。
   - 写 `/app/work/vars.json`：`{"m": {"value": 1.0, "unit": "kg"}, "c": {"value": 3e8, "unit": "m/s"}}`（单位可省略表示无量纲）。可复制数值的出处写进 `sources`。
     ```bash
     python /skills/weekly-skill/scripts/formula_tool.py numeric --expr /app/work/expr.txt \
       --vars /app/work/vars.json --claimed 9.0e16 --tol 0.02 --out /app/output/numeric_<id>.json
     ```
     输出 `value_SI`、`unit_string_SI`、与 `claimed` 的 `abs_diff/rel_diff/match`；`claimed` 必须是对应的 SI 数值，带前缀单位会先换算再比较。`+/-` 单位不一致、除零、变量缺 `value` 或非法单位会报错，不把缺值当 0。若 `expr` 是 `LHS = RHS`，脚本计算右侧。
   - 推导分步说明由你撰写，每一步只写依据（公式定义/代数变形/近似/边界条件），引用 `formula_id` 与原文位置；无法从材料确认的假设不得写成事实。

5. **组装 `result.json`**
   写 `/app/work/results_bundle.json`：
   - `status`：能完整复核为 `success`；只覆盖部分公式/部分步骤为 `partial`；材料无公式表示或关键对象缺失为 `insufficient_evidence`；运行失败为 `failed`。
   - `results`：`formulas`、`symbols`、`numeric_checks`、`derivation_steps`、`gaps`；`uncertainty` 逐条列缺失/不确定；`overrides` 填契约叙述字段；`artifacts` 列产物相对路径。
   ```bash
   python /skills/weekly-skill/scripts/finalize_result.py --case /input/case.json --out /app/output --bundle /app/work/results_bundle.json
   ```

## 诚实与边界规则

- **缺失分支**：若快照没有公式表示、没有逐条预测或可复算原始数据，写明 `status=insufficient_evidence`/`partial` 与"缺什么"，不反推公式、不把未知填 0、不冒充满分。
- **来源三分**：`source_defined`（原文直接定义）/ `agent_supplied`（你的补充，需标注）/ `not_reported`（原文未给）。单位、取值范围同理。
- **算得回**：数值复核必须记录输入值、表达式、结果、单位与比较基准；无法确定的量不做数值结论。
- **精度**：报告值与输入有效数字/不确定度匹配，不输出超出依据的位数。

## 脚本参考

```text
formula_tool.py
  parse      --xml FILE --out JSON [--source NAME]
  symbols    --xml FILE --formulas JSON --out JSON [--defs JSON]
  latex2expr --formula-id ID --formulas JSON [--out TXT]
  numeric    --expr "EXPR|@file" [--vars JSON] [--claimed X] [--tol 1e-6] [--out JSON]
  --self-test
verify_contract.py --case FILE --result FILE [--out-dir DIR] | --print-fields --case FILE | --self-test
finalize_result.py --case FILE --out DIR (--bundle JSON | --init) [--check-only]
```

## 异常处理

| 情况 | 行为 |
|---|---|
| XML 无 `<math>` / 无公式表示 | `parse` 返回 `n_formulas=0` 与 note；结果标 `insufficient_evidence`/`partial`，列缺口 |
| 公式含 `\int/\sum/\partial` 等 | `latex2expr` 报错；不强行数值化，推导只做文字说明并标 `uncertainty` |
| 未知单位 / 量纲不一致 | `numeric` 报错并指出维度；回到原文核对单位后再算 |
| 符号无定义 | `not_reported`；可用 `--defs` 补充但必须标 `agent_supplied` |
| XML 截断/编码异常 | 保留原始文件位置与错误；报告可解析的部分，不编造缺失节点 |

## 自检

```bash
python /skills/weekly-skill/scripts/formula_tool.py --self-test
python /skills/weekly-skill/scripts/verify_contract.py --self-test
```
