# 统计分析与结果解读

Challenge `challenge-c0e1e220`。主脚本 `statcheck.py` 使用 Python 标准库即可运行；复用复制的 `analyze.py` 中 t/F/卡方分布、秩、分位数与 Holm 函数，不依赖 SciPy。

## CLI / API

```bash
python scripts/statcheck.py --self-test
python scripts/statcheck.py run --data FILE --plan plan.json --out DIR
```

`plan` 可为 JSON 文件或 inline JSON object。可导入 `run_analysis(data_path, plan, out_dir)` 及 `welch_t`、`student_t`、`paired_t`、`anova`、`mann_whitney`、`kruskal_wallis`、`fisher_exact_2x2`、`chi_square_contingency`、`bootstrap_ci`、`repeated_measures_anova`、`normality_diagnostic`、`variance_diagnostic`。成功退出码 0；partial 或显式输入/plan 错误为 2。

输入支持 CSV/TSV/TXT、XLSX、SQLite，多表必须用 `plan.sheet` 选择。文本表可用 `plan.header`/`header_present` 显式指定 true/false（或 present/absent）；未指定时推断，单列连续数值会保留首个观测。输出 `statistics.json` 与 `report.md`。每条结果保留 1-based 源数据行（不含表头）、缺失/非法排除数、单位和状态；所有非有限中间值序列化为 null。

## plan 示例与字段

```json
{
  "confidence_level": 0.95,
  "units": {"response": "mg/L", "pre": "mg/L", "post": "mg/L"},
  "missing_sentinels": ["未测"],
  "duplicate_keys": ["sample_id"],
  "descriptive": [
    "response",
    {"column": "response", "by": "group"}
  ],
  "tests": [
    {"name": "primary", "type": "welch_t", "outcome": "response", "group": "group", "groups": ["Control", "Treat"],
     "bootstrap": {"statistic": "mean_difference", "B": 2000, "seed": 7, "method": "percentile"}},
    {"name": "paired", "type": "paired_t", "before": "pre", "after": "post"},
    {"name": "omnibus", "type": "anova", "outcome": "response", "group": "group"},
    {"name": "rank", "type": "mann_whitney", "outcome": "response", "group": "group", "groups": ["Control", "Treat"]},
    {"name": "kw", "type": "kruskal_wallis", "outcome": "response", "group": "group", "post_hoc": "dunn_holm"},
    {"name": "fisher", "type": "fisher_exact_2x2", "table": [[1, 9], [11, 3]]},
    {"name": "chi", "type": "chi_square_contingency", "table": [[10, 20], [30, 40]], "yates_correction": false},
    {"name": "rm", "type": "repeated_measures_anova", "subject": "sample_id", "conditions": ["pre", "mid", "post"]}
  ]
}
```

省略 `descriptive` 时仅自动描述推断为数值且非 ID-like 的列；检验绝不自动选择，更不会按显著性挑选方法。`variables.{column}.unit` 也是单位来源。支持 `welch_t`、`student_t`、`paired_t`、`anova`、`mann_whitney`、`kruskal_wallis`、`fisher_exact_2x2`、`chi_square_contingency`、`repeated_measures_anova`。两组检验必须明确两个 groups；ANOVA/KW 至少两组。paired_t 按同一源行完整配对，差值为 after/second 减 before/first。

KW 的 Dunn 必须显式写 `post_hoc:"dunn_holm"`（或 `dunn:true`），其 Holm family 是该 KW 内的全部 Dunn pairs。列联表既可给 `table` 计数矩阵，也可给现有分类列 `row`、`column` 及可选 `row_levels`/`column_levels`；2x2 卡方只有显式 `yates_correction:true` 才做连续性校正。重复测量使用 wide 格式：每行一个 subject，`conditions` 至少两列；任一条件缺失/非法会排除整个受试者并列出原因，重复 subject ID 报 invalid，绝不静默插补。

Welch/Student 可显式附加 `bootstrap`：`statistic` 为 `mean_difference` 或 `hedges_g`，仅支持 `percentile`，整数 `B` 限 `[100,10000]`，`seed` 必须整数；输出记录 B、seed、方法、成功/退化重抽样数。bootstrap 是在各独立组内有放回重抽样，不用于 paired_t，也不会自动选择效应量。

## 统计定义

- 描述：n、均值、样本 SD/方差、SE、中位数、线性插值 Q1/Q3、最小/最大值。
- Welch：不假定方差齐性；Student： pooled variance、等方差假定。均值差均为组1减组2，提供对应 t CI。
- Hedges g：独立组 pooled SD 标准化并做小样本校正；配对结果以差值 SD 标准化并标明 paired dz 口径。
- ANOVA：单因素独立组 F、df 和 `eta_squared = SS_between / SS_total`。
- Mann-Whitney：平均秩处理 ties，U1/U2、tie-corrected 双侧正态近似；`rank_biserial = 2U1/(n1n2)-1`，正值表示组1倾向较大。小样本明确提示非精确 p。
- Kruskal–Wallis：平均秩、`H = H0 / [1-Σ(t³-t)/(N³-N)]`、`df=k-1`、卡方近似 p 和 `epsilon_squared=H/(N-1)`。Dunn 使用同一 pooled ranks 与 tie-corrected 方差，双侧正态近似 p 后做 Dunn 内 Holm；全并列时 H/p 为 null。
- Fisher 2x2：固定边际超几何分布，双侧 p 汇总概率不大于观测表的所有表。报告原始 OR、风险差/风险比（可定义时）；任一零格另对四格各加 0.5（Haldane–Anscombe）计算 corrected OR，修正表透明输出，**该修正不进入 Fisher p**。
- 卡方列联表：Pearson 统计量、期望数、df、近似 p、Cramer's V；期望数 <5/<1 均 warning。空边际、非整数/负数/非有限计数显式 invalid，不伪造 p。
- 单因素重复测量 ANOVA：完整受试者行 × 条件列，报告条件/受试者/误差 SS、F、df、partial eta²；零误差平方和时 F/p 为 null 而非 Infinity。
- Bootstrap CI：独立两组分层非参数 percentile CI，支持均值差和 Hedges g；退化重抽样计数，零方差/小样本/B 超限均明确状态。
- 正态性：偏度、超额峰度，n≥8 时 Jarque-Bera 渐近 p；更小样本标 insufficient。方差：以组中位数绝对偏差做 Brown-Forsythe/Levene。配对另检查差值。
- 样本不足、两组/差值/组内零方差等显式 `insufficient_sample`、`zero_variance` 或 `invalid`，不输出无限 t 或伪造 p。
- 所有可计算 plan 顶层检验 p 构成同一 Holm-Bonferroni family；未定义 p 不进入 m，其 Holm 字段为 null。Dunn p 另在各 KW 内校正，不重复混入顶层 family。`reject_holm_at_0.05` 是决策规则结果，不是真值证明。

## 缺失、重复与解读

缺失和不可解析值按每项分析排除并分别计数；不会均值填补。完全重复与 `duplicate_keys` 的 trim/casefold 重复仅提示，行仍保留，必须结合实验设计判断重复测量是否独立。报告中同时看效应量、区间、n、诊断和 Holm p；p>0.05 不证明“无差异”，p<0.05 不证明因果或实际重要性。

## 契约与测试

`statistics.json`/`report.md` 写 `/app/output` 子目录后，还需以 `sources`、`uncertainty`、`change_records` 和真实 artifacts 组装 `/app/work/results_bundle.json`，先 `--init` 后最终 `--bundle` 生成 `/app/output/result.json`。保留所有契约字段，详见 SKILL.md。

```bash
python -B scripts/statcheck.py --self-test
python -B ../../tests/audit_buct_data.py
```

当前 `statcheck.py --self-test` 输出 12 个 check groups；独立 `audit_buct_data.py` 的 statistics 部分含 13 个 check groups（另含 cleaning 8、visualization 2）。覆盖 KW 手算 tie 校正与 Dunn/Holm、Fisher 精确有理数参考值、卡方期望数、重复测量手算 F、bootstrap 同 seed 完全重现、非有限拒绝，以及既有 t/ANOVA/缺失/来源/JSON 检查；无正式答案或密钥。
