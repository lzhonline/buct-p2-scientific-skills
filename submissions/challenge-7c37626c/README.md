# 公式解析与数学推理 Skill — 说明文档

赛题：科研阅读方向 · 公式解析与数学推理（challenge `challenge-7c37626c`，2026-12 跨赛道）。

## 目录结构

```text
challenge-7c37626c/
├── SKILL.md
├── README.md
├── SUBMISSION.md
├── scripts/
│   ├── formula_tool.py       # parse / symbols / latex2expr / numeric
│   ├── verify_contract.py    # result.json 契约守卫
│   └── finalize_result.py    # 由 results_bundle.json 组装并校验 result.json
└── examples/
    └── minimal_example.md
```

## 依赖

- 必需：Python ≥ 3.9 标准库（`xml.etree.ElementTree`、`ast`、`math`、`re`）。
- 无第三方包、无网络、无 API Key。

## 接口

```bash
python scripts/formula_tool.py parse --xml artifacts/source-formulas.xml --out formulas.json
python scripts/formula_tool.py symbols --xml artifacts/publisher-source.xml --formulas formulas.json --out symbols.json [--defs defs.json]
python scripts/formula_tool.py latex2expr --formula-id f1 --formulas formulas.json --out expr.txt
python scripts/formula_tool.py numeric --expr expr.txt --vars vars.json --claimed 9e16 --tol 0.02 --out numeric_f1.json
python scripts/formula_tool.py --self-test
```

## 输出结构

| 文件 | 关键字段 |
|---|---|
| `formulas.json` | `n_formulas`；`formulas[]`: `formula_id`、`label`、`latex`、`symbols`、`source{file,locator,element_id}`；无公式时带 `note` |
| `symbols.json` | `symbols[]`: `symbol`、`definition`、`unit`、`provenance`（`source_defined` / `agent_supplied` / `not_reported`）、`evidence[{quote,locator}]` |
| `expr.txt` | 由 LaTeX 转换得到的 Python 表达式（仅用于数值复算） |
| `numeric_<id>.json` | `value_SI`、`unit_string_SI`、`dims`、`claimed`、`signed_diff`、非负 `abs_diff`、`rel_diff`、`match`；claimed 为 0 时 `rel_diff=null` |

### `vars.json`

```json
{"m": {"value": 1.0, "unit": "kg"}, "c": {"value": 299792458, "unit": "m/s"}}
```

- 单位支持：SI 基本单位 `kg, m, s, A, K, mol, cd` 及常用导出单位 `N, J, Pa, W, C, V, ohm, Hz`，前缀 `g, km, cm, mm, um, nm, ms, min, h, L`；可写 `kg*m/s^2`、`N m`、`m s^-1`。无量纲变量 `unit` 可省略。
- 表达式支持：`+ - * / **`、括号、`sqrt, log, log10, exp, sin, cos, tan, abs, min, max`、常量 `pi, e`；`sqrt` 保留量纲的 1/2 次幂，其他函数要求无量纲参数。
- `value_SI` 会先乘上单位换算因子，`claimed`、`abs_diff/rel_diff/match` 均按 SI 值比较；`min/max` 先核对量纲再按 SI 值比较。变量对象缺少 `value`、单位表达式含未消费字符、负数开实数平方根均显式报错，不填 0、不输出静默 `NaN`。

## MathML → LaTeX 覆盖范围

- 支持：`mrow, mi, mn, mo, mtext, mspace, mfrac, msqrt, mroot, msub, msup, msubsup, mfenced, mtable/mtr, mover, munder, munderover, semantics`。
- 希腊字母（α…ω，Γ…Ω）转 `\alpha`…；`sin/cos/…` 转 `\mathrm{sin}`，`log/ln` 分别保留为 `\log/\ln`；运算符 `× · ≤ ≥ ≠ ≈ ± → ∂ ∞ ∑ ∫` 转对应命令。
- 输出保留来源 `formula_id`（`<math id>`，回退到父元素 `id` 或 `math[n]`）与 `<label>`。标签按 local name 识别，前缀与默认 MathML 命名空间均可解析。
- `mtable` 按实际最大列数生成 `array` 列说明；`mfenced` 保留分段常用的左花括号与空右定界符（分别转为 `\left\{`、`\right.`）。
- 不支持的复杂结构在 `latex2expr` 阶段会显式报错（`\int, \sum, \partial` 等），不静默丢弃。

## LaTeX → 表达式覆盖范围

支持简单代数：`\frac{}{}`、`\sqrt[]{}`（含嵌套花括号）、上下标（`^{}`/`^{x}`/`_{}`）及组合形式 `{x}_{i}^{2}`、`\cdot/\times`、MathML invisible times（U+2062）、相邻单字母 `<mi>x</mi><mi>y</mi>`、`\left/\right`、`\mathrm/\text`、希腊字母、隐式乘法（`m c^2` → `m*c**2`，`m((c)**(2))` → `m*((c)**(2))`）。`\log` 转为 `log10`、`\ln` 转为自然对数 `log`，函数调用不会被误插乘号。遇到未知命令或微积分符号会报错，提示不要强行数值化。

## 适用边界

- 不做符号微积分、方程求解、张量/矩阵求逆；复杂推导只给分步文字说明与前提标注。
- 变量定义依赖原文段落模式（`where X is …` / `X denotes …` / `其中 X 为 …`）；未匹配到的标 `not_reported`，由 Agent 通过 `--defs` 补充并标 `agent_supplied`。
- 一个案例的原始快照没有公式表示：应保留该真实缺失分支，报告 `partial`/`insufficient_evidence`，只核明确指标与条件。
- 隐藏的 3 个正式案例由平台提供，本目录不含任何正式答案。

## 自检

```bash
python scripts/formula_tool.py --self-test
# 在 bohrium/buct-p2 仓库根目录运行独立回归审计：
python tests/audit_formula_tool.py
```

自检内容：MathML → LaTeX（分式、组合上下标、根号/n 次根、希腊字母、对数）→ 表达式；默认命名空间下两列分段矩阵的定界符与列说明；`E = m c^2` 代入 1 kg 与 3e8 m/s 得 9e16 J（量纲 `kg*m^2*s^-2`）；`1 cm + 1 m = 1.01 m` 的 SI 输出与 claimed 比较；`min/max` 跨前缀单位比较；`m + s` 量纲不一致必须报错；JATS 段落抽取 `where m is …` 定义并区分 `not_reported`；无 `<math>` 的文件返回 0 条公式并附 note。独立审计另覆盖缺失变量值、非法单位、负数开方与无公式不补写。
