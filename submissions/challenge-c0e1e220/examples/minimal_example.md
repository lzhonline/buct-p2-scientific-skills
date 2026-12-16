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

这只是计算接口示例，不是正式答案。真实任务需在 sources/uncertainty 中说明来源和前提，将 statistics.json/report.md 加入 artifacts，并以 finalizer 先 init、最终 bundle 保留全部契约字段。
