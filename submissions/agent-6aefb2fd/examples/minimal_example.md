# 最小调用示例（合成数据，非正式案例）

> 以下数据、字段和输出均为**示意示例**，用于说明接口与流程，不是任何正式案例的结果。

## 1. 准备输入（`/input`）

`case.json`

```json
{
  "case_id": "demo-example-001",
  "output_contract": {
    "fields": {
      "summary": {"type": "string"},
      "n_rows": {"type": "integer"},
      "group_tests": {"type": "array"}
    }
  }
}
```

`data.csv`（节选）

```csv
id,group,x,y
1,A,10.2,27.1
2,B,9.8,24.9
3,A,11.1,29.0
...
```

`task.md`（节选）

> 比较 A、B 两组的 y 是否有差异，并给出 x 与 y 的相关性与简单回归。

## 2. 调用

```bash
python /skills/weekly-skill/scripts/analyze.py \
  --input /input --case /input/case.json --out /app/output --work /app/work
```

## 3. 示意输出（`/app/output`）

- `tables/group_tests.csv`：包含 `group_var=group`、`outcome=y`、`method=Welch two-sample t-test` 一行，给出 statistic、df、p_value、p_value_holm。
- `tables/correlations.csv`：`var1=x`、`var2=y`、`pearson_r`、`spearman_rho` 等。
- `tables/regressions.csv`：`predictor=x`、`outcome=y`、`slope`、`intercept`、`r2`、`n`。
- `figures/fig1_group_means.svg`：两组均值 ± SD 柱状图（可编辑 SVG）。
- `result.json`（字段示意）：

```json
{
  "case_id": "demo-example-001",
  "status": "success",
  "results": {
    "row_counts": {"data": {"raw": 60, "after_empty_drop": 60, "after_dedup": 60, "duplicates_removed": 0}},
    "group_tests": [{"group_var": "group", "outcome": "y", "method": "Welch two-sample t-test", "p_value": 0.0123, "p_value_holm": 0.0123}],
    "correlations": [{"var1": "x", "var2": "y", "pearson_r": 0.91}]
  },
  "sources": [{"file": "data.csv", "locator": "input/data.csv"}],
  "uncertainty": [],
  "change_records": [{"action": "clean", "detail": "empty-row drop, exact dedup, IQR flagging (non-destructive)"}],
  "output_contract": {"fields": {"summary": {"type": "string"}, "n_rows": {"type": "integer"}, "group_tests": {"type": "array"}}},
  "contract_coverage": {"fields_expected": ["summary", "n_rows", "group_tests"], "fields_filled": ["group_tests"], "fields_unmapped": ["summary", "n_rows"]}
}
```

## 4. 补齐契约中的叙述字段

写 `/app/work/overrides.json`：

```json
{"summary": "A 组 y 显著高于 B 组（Welch t 检验，p=0.0123）；x 与 y 强正相关（r=0.91）。", "n_rows": 60}
```

再运行一次并带上 `--overrides /app/work/overrides.json`，然后执行契约校验：

```bash
python /skills/weekly-skill/scripts/verify_contract.py \
  --case /input/case.json --result /app/output/result.json --out-dir /app/output
```

**注意**：`n_rows` 等结果值应以真实运行产生的 `result.json` 为准；上例数值仅用于展示格式。

## 5. 可选：显式多变量 OLS

若任务事先明确要求调整 `x1`、`x2`，把下面对象加入 `case.json`（多表时再指定唯一 `table`）：

```json
{
  "multivariate_ols": {
    "name": "prespecified_model",
    "outcome": "y",
    "predictors": ["x1", "x2"],
    "max_missing_rate": 0.2,
    "cv_folds": 5,
    "cv_seed": 7,
    "solver": "auto"
  }
}
```

重跑同一 `analyze.py` 命令后读取：

- `result.json["results"]["multivariate_regressions"]`：系数/SE、标准化系数、R²/调整 R²、RMSE、VIF、残差诊断、CV 和完整 case 排除；
- `tables/multivariate_regressions.csv`：可交付的扁平汇总及 JSON 明细列；
- `report.md` 的“case 显式配置的多变量 OLS”表，含 table/source_file。

没有该配置就不会自动猜 outcome/predictors。精确合成测试使用 `y=1+2*x1+3*x2` 验证系数，同时验证共线/常量/高缺失排除、VIF、CV 重现和 stdlib solver；这只是测试 fixture，不是上述示意数据的输出。当前独立 audit 为 **12/12**。
