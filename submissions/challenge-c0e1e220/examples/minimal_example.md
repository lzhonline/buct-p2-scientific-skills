# 最小合成示例

虚构 `/app/work/paired.csv`（仅演示接口）：

```csv
subject,pre,post
S1,1,2
S2,2,4
S3,4,8
S4,NA,5
```

`/app/work/plan.json`：

```json
{
  "units": {"pre": "mg/L", "post": "mg/L"},
  "descriptive": ["pre", "post"],
  "tests": [
    {"name": "within_subject", "type": "paired_t", "before": "pre", "after": "post"}
  ]
}
```

运行：

```bash
python scripts/statcheck.py run --data /app/work/paired.csv \
  --plan /app/work/plan.json --out /app/output/statistics
```

S4 因 pre 缺失而从配对检验排除，`missing_excluded=1`；其余三行保持一一对应，差值方向为 post-pre。报告同时给出均值差、配对 Hedges g、差值 t CI 和诊断；不得只截取 p 值。若差值零方差，p 与 CI 保持 null 且状态明确，不输出无限统计量。

## 其他显式 plan 写法

以下片段只说明字段，不能与上面的三行 paired.csv 直接拼成一次可运行分析；真实列名和计数须替换为任务数据：

```json
{
  "tests": [
    {"name": "kw", "type": "kruskal_wallis", "outcome": "response", "group": "arm", "post_hoc": "dunn_holm"},
    {"name": "fisher", "type": "fisher_exact_2x2", "table": [[1, 9], [11, 3]]},
    {"name": "chi", "type": "chi_square_contingency", "row": "arm", "column": "event"},
    {"name": "within", "type": "repeated_measures_anova", "subject": "subject", "conditions": ["pre", "mid", "post"]},
    {"name": "boot", "type": "welch_t", "outcome": "response", "group": "arm", "groups": ["A", "B"],
     "bootstrap": {"statistic": "hedges_g", "B": 2000, "seed": 7, "method": "percentile"}}
  ]
}
```

KW 的 Dunn/Holm 必须显式请求；重复测量会把缺任一条件的整个 subject 排除并列明，不会均值插补；Fisher 的零格修正只用于另报 OR；bootstrap 结果会记录 B、seed 和退化重抽样数。卡方列联表也可像 Fisher 一样直接给 `table`。小样本、全并列、零误差方差、空边际和非有限输入均保留明确状态，不补造 p。

这只是计算接口示例，不是正式答案。真实任务需在 sources/uncertainty 中说明来源和前提，将 statistics.json/report.md 加入 artifacts，并以 finalizer 先 init、最终 bundle 保留全部契约字段。当前自测有 12 个 check groups；仓库独立 BUCT audit 的 statistics 部分有 13 个 check groups。
