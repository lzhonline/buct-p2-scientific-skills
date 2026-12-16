# 统计分析与结果解读

Challenge `challenge-c0e1e220`。主脚本 `statcheck.py` 使用 Python 标准库即可运行；复用复制的 `analyze.py` 中 t/F/卡方分布、秩、分位数与 Holm 函数，不依赖 SciPy。

## CLI / API

```bash
python scripts/statcheck.py --self-test
python scripts/statcheck.py run --data FILE --plan plan.json --out DIR
```

`plan` 可为 JSON 文件或 inline JSON object。可导入 `run_analysis(data_path, plan, out_dir)` 及 `welch_t`、`student_t`、`paired_t`、`anova`、`mann_whitney`、`normality_diagnostic`、`variance_diagnostic`。成功退出码 0；partial 或显式输入/plan 错误为 2。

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
    {"name": "primary", "type": "welch_t", "outcome": "response", "group": "group", "groups": ["Control", "Treat"]},
    {"name": "paired", "type": "paired_t", "before": "pre", "after": "post"},
    {"name": "omnibus", "type": "anova", "outcome": "response", "group": "group"},
    {"name": "rank", "type": "mann_whitney", "outcome": "response", "group": "group", "groups": ["Control", "Treat"]}
  ]
}
```

省略 `descriptive` 时仅自动描述推断为数值且非 ID-like 的列；检验绝不自动选择。`variables.{column}.unit` 也是单位来源。支持 `welch_t`、`student_t`、`paired_t`、`anova`、`mann_whitney`。两组检验必须明确两个 groups；ANOVA 至少两组。paired_t 按同一源行完整配对，差值为 after/second 减 before/first。

## 统计定义

- 描述：n、均值、样本 SD/方差、SE、中位数、线性插值 Q1/Q3、最小/最大值。
- Welch：不假定方差齐性；Student： pooled variance、等方差假定。均值差均为组1减组2，提供对应 t CI。
- Hedges g：独立组 pooled SD 标准化并做小样本校正；配对结果以差值 SD 标准化并标明 paired dz 口径。
- ANOVA：单因素独立组 F、df 和 `eta_squared = SS_between / SS_total`。
- Mann-Whitney：平均秩处理 ties，U1/U2、tie-corrected 双侧正态近似；`rank_biserial = 2U1/(n1n2)-1`，正值表示组1倾向较大。小样本明确提示非精确 p。
- 正态性：偏度、超额峰度，n≥8 时 Jarque-Bera 渐近 p；更小样本标 insufficient。方差：以组中位数绝对偏差做 Brown-Forsythe/Levene。配对另检查差值。
- 样本不足、两组/差值/组内零方差等显式 `insufficient_sample`、`zero_variance` 或 `invalid`，不输出无限 t 或伪造 p。
- 所有可计算 plan p 构成同一 Holm-Bonferroni family；未定义 p 不进入 m，其 Holm 字段为 null。`reject_holm_at_0.05` 是决策规则结果，不是真值证明。

## 缺失、重复与解读

缺失和不可解析值按每项分析排除并分别计数；不会均值填补。完全重复与 `duplicate_keys` 的 trim/casefold 重复仅提示，行仍保留，必须结合实验设计判断重复测量是否独立。报告中同时看效应量、区间、n、诊断和 Holm p；p>0.05 不证明“无差异”，p<0.05 不证明因果或实际重要性。

## 契约与测试

`statistics.json`/`report.md` 写 `/app/output` 子目录后，还需以 `sources`、`uncertainty`、`change_records` 和真实 artifacts 组装 `/app/work/results_bundle.json`，先 `--init` 后最终 `--bundle` 生成 `/app/output/result.json`。保留所有契约字段，详见 SKILL.md。

```bash
python -B scripts/statcheck.py --self-test
python -B ../../tests/audit_buct_data.py
```

测试覆盖已知简单数据、配对、独立重算 Holm、零方差、缺失、单位和来源行；无正式答案或密钥。
