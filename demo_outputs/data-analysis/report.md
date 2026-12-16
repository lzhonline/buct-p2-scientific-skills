# 数据分析报告（自动生成，所有数字与 result.json 同源）

## 1. 数据快照

- 输入文件数：3
- `case.json`（doc，0.5 KB，sha256=fd33b04aa302…）
- `concrete_demo.csv`（table，0.8 KB，sha256=3cee42566d32…）
- `task.md`（doc，0.2 KB，sha256=9716a1eec0dc…）

### 表 `concrete_demo`（来源 `concrete_demo.csv`）

- 行数：原始 47 → 空行剔除后 47 → 去重后 46；剔除重复行 1
- 列（4）：id, mix, water_kg, strength_mpa

## 2. 清洗记录（不静默修改数据）

- `concrete_demo`: {"rule": "drop_exact_duplicate_rows", "removed": 1, "row_index_1based": [46], "note": "kept first occurrence; raw snapshot preserved in work/"}
- `concrete_demo`: {"rule": "flag_outliers_iqr1.5", "column": "strength_mpa", "flagged": 1, "action": "flagged, not removed"}

## 3. 描述统计（节选）

| 分组 | 变量 | n | mean | sd | median | min | max |
|---|---|---:|---:|---:|---:|---:|---:|
| ALL | water_kg | 43 | 176.851163 | 8.702965 | 177.2 | 160.0 | 195.6 |
| ALL | strength_mpa | 46 | 33.198261 | 15.556318 | 32.005 | 13.61 | 120.0 |
| mix=A | water_kg | 14 | 176.085714 | 10.386815 | 174.4 | 160.7 | 195.6 |
| mix=A | strength_mpa | 15 | 25.444 | 8.173627 | 23.71 | 13.61 | 42.26 |
| mix=B | water_kg | 13 | 176.338462 | 7.199599 | 177.2 | 163.6 | 190.0 |
| mix=B | strength_mpa | 15 | 32.538667 | 7.798245 | 32.06 | 19.62 | 50.05 |
| mix=C | water_kg | 16 | 177.9375 | 8.664554 | 181.1 | 160.0 | 189.2 |
| mix=C | strength_mpa | 16 | 41.08625 | 21.907815 | 37.15 | 23.3 | 120.0 |

## 4. 组间检验（Holm 校正）

| 分组变量 | 结果变量 | 方法 | 统计量 | 自由度 | p | p(Holm) | 显著(0.05) |
|---|---|---|---:|---|---:|---:|---|
| mix | water_kg | One-way ANOVA | 0.1936 | 2,40 | 0.8247 | 0.8247 | False |
| mix | strength_mpa | One-way ANOVA | 4.5555 | 2,43 | 0.0161 | 0.0321 | True |

## 5. 相关与回归

| var1 | var2 | n | Pearson r | p | Spearman ρ | p |
|---|---|---:|---:|---:|---:|---:|
| water_kg | strength_mpa | 43 | 0.1764 | 0.2579 | 0.7609 | 0.00e+00 |

最相关的 1 对变量的简单 OLS：

- `strength_mpa ~ water_kg`: slope=0.320757, intercept=-23.97084, R²=0.031103, n=43, p=0.2579

## 6. 图表

- `fig1_group_means`：bar（figures/fig1_group_means.svg）
- `fig2_scatter_ols`：scatter（figures/fig2_scatter_ols.svg）
- `fig3_histogram`：histogram（figures/fig3_histogram.svg）

## 7. 局限与不确定项

- 本报告为确定性统计汇总；若题目要求的特定口径（如自定义分组阈值、权重、纳入排除标准）未在 case/task 中给出，结果不应被解读为满足该口径。
