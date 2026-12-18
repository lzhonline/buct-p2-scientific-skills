# 最小合成示例

以下是虚构的最小输入，不是正式案例。假设 `/app/work/synthetic.csv` 为：

```csv
sample_id,concentration,note
A,1,observed
B,0,observed
C,NA,not measured
C,NA,not measured
```

将规则写为 `/app/work/rules.json`：

```json
{
  "columns": {
    "concentration": {
      "type": "number",
      "unit_conversion": {"from": "mg/L", "to": "ug/mL"},
      "physical_range": [0, null]
    }
  },
  "exact_duplicates": {"action": "merge"},
  "outliers": {"iqr_multiplier": 1.5}
}
```

执行：

```bash
python scripts/clean_data.py clean \
  --data /app/work/synthetic.csv --rules /app/work/rules.json --out /app/output/cleaning
```

预期行为而非正式答案：数值 0 保留为非缺失；mg/L 到 ug/mL 因子为 1；NA 仍保留并标记，没有填补；仅第四条作为明确规则下的完全重复合并，其来源行进入首条 lineage。请读取质量报告的实际计数，而不要手抄示例预期数量。

运行时先调用 `finalize_result.py --init`；把四份输出和输入 SHA-256 写入 bundle 的 artifacts/sources，再最终 `--bundle` 生成契约化 result.json。

本例不调用共享 `analyze.py` 的可选多变量 OLS；三份共享脚本虽保持 byte-identical，清洗仍只由上述显式 rules 驱动。当前独立 BUCT audit 的 cleaning 部分为 8 个 check groups，统计数据扩展不增加本例输出，也不代表正式案例成绩。
