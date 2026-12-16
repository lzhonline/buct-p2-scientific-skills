# 最小调用示例（合成公式，非正式案例）

> 以下 XML、公式、数值均为**示意**，不是任何正式论文或正式案例的结果。

## 1. 合成输入

`/input/artifacts/source-formulas.xml`

```xml
<article xmlns:m="http://www.w3.org/1998/Math/MathML">
  <disp-formula id="eq1"><label>(1)</label>
    <m:math id="f1">
      <m:mi>E</m:mi><m:mo>=</m:mo><m:mi>m</m:mi><m:msup><m:mi>c</m:mi><m:mn>2</m:mn></m:msup>
    </m:math>
  </disp-formula>
</article>
```

`/input/artifacts/publisher-source.xml`（节选）

```xml
<article><body><sec><p id="p1">The rest energy is given by Eq. (1), where m is the rest mass in kilograms and c is the speed of light.</p></sec></body></article>
```

## 2. 调用

```bash
python /skills/weekly-skill/scripts/formula_tool.py parse \
  --xml /input/artifacts/source-formulas.xml --out /app/output/formulas.json
python /skills/weekly-skill/scripts/formula_tool.py symbols \
  --xml /input/artifacts/publisher-source.xml --formulas /app/output/formulas.json --out /app/output/symbols.json
python /skills/weekly-skill/scripts/formula_tool.py latex2expr \
  --formula-id f1 --formulas /app/output/formulas.json --out /app/work/expr.txt
```

示意输出：

```json
{"n_formulas": 1, "formulas": [{"formula_id": "f1", "label": "(1)", "latex": "E = m{c}^{2}", "symbols": ["E", "m", "c"]}]}
{"n_symbols": 3, "defined": 2, "not_reported": 1}
```

`/app/work/vars.json`

```json
{"m": {"value": 1.0, "unit": "kg"}, "c": {"value": 299792458, "unit": "m/s"}}
```

```bash
python /skills/weekly-skill/scripts/formula_tool.py numeric --expr /app/work/expr.txt \
  --vars /app/work/vars.json --claimed 8.98755e16 --tol 0.001 --out /app/output/numeric_f1.json
```

示意结果：`value_SI ≈ 8.98755e16`，`unit_string_SI = kg*m^2*s^-2`（即 J），`match = true`。

## 3. 组装 `result.json`（示意）

```json
{
  "status": "success",
  "results": {
    "formulas": [{"formula_id": "f1", "latex": "E = m{c}^{2}"}],
    "symbols": [{"symbol": "m", "definition": "the rest mass in kilograms", "provenance": "source_defined"}],
    "numeric_checks": [{"formula_id": "f1", "expr": "m *((c)**(2))", "value_SI": 8.98755e16, "unit": "kg*m^2*s^-2", "match": true}]
  },
  "sources": [{"file": "artifacts/source-formulas.xml", "locator": "math[1]"},
              {"file": "artifacts/publisher-source.xml", "locator": "p[1]"}],
  "uncertainty": ["E 未在原文给出文字定义（not_reported），含义由公式上下文判断。"],
  "change_records": [{"action": "parse", "detail": "1 MathML formula -> LaTeX"},
                     {"action": "numeric", "detail": "E = m c^2 checked with m=1 kg, c=299792458 m/s"}],
  "artifacts": ["formulas.json", "symbols.json", "numeric_f1.json"],
  "overrides": {"summary": "示意：1 条公式解析与 1 次数值/量纲复核完成。"}
}
```

## 4. 缺失分支示例

若 `parse` 输出 `{"n_formulas": 0, "note": "no MathML formula found ..."}`：

```json
{
  "status": "insufficient_evidence",
  "results": {"formulas": [], "gaps": ["输入快照不含公式表示，无法给出公式级推导或数值复算"]},
  "uncertainty": ["仅报告文本中明确给出的指标与条件；未反推公式、未把未知填 0。"],
  "overrides": {"summary": "原始快照无公式表示，公式级任务为 insufficient_evidence。"}
}
```
