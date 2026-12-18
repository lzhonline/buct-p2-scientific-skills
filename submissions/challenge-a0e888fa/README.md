# 科研数据清洗与处理

Challenge `challenge-a0e888fa`。提供非填补、显式规则、可逐行复核的数据清洗工具；不保存正式案例答案。

## 文件与依赖

- `scripts/clean_data.py`：主 CLI 与可导入 API。
- `scripts/analyze.py`：与 `agent-6aefb2fd`、`challenge-c0e1e220` 的对应文件保持 byte-identical，只复用读取/解析/分位数等函数；其中新增的显式 case 多变量 OLS 不改变本清洗 Skill 的规则、输出或默认行为。
- `scripts/verify_contract.py`、`scripts/finalize_result.py`：共享契约工具，原样复制。
- 仅需 Python 标准库；XLSX 可用内置 ZIP/XML 读取，安装 openpyxl 时增强兼容性。无需网络、账号或 SciPy。

## CLI / API

```bash
python scripts/clean_data.py --self-test
python scripts/clean_data.py clean --data FILE --rules rules.json --out DIR
# rules 也可以是命令行中的 JSON object 字符串
```

可导入 `clean_table(data_path, rules, out_dir)`，返回质量报告 dict。成功返回码 0；已生成 partial 报告或显式错误返回码 2。输入支持 CSV/TSV/TXT、XLSX、SQLite；多 sheet/table 必须设置 `rules.sheet`。输出固定为：

| 文件 | 内容 |
|---|---|
| `cleaned.csv` | 保留原列的清洗表，缺失/异常不自动删除 |
| `cleaning_log.json` | 原输入 SHA-256、逐字段动作、重复组、合并行、行级 lineage 与 flags |
| `quality_report.json` | before/after 字段画像、实际输出重算计数、issues 与一致性检查 |
| `quality_report.md` | 从同一报告 dict 渲染的人读摘要 |

源行号为排除表头后的 1-based 数据行；合并行的 `source_rows_1based` 含所有被合并来源。原始输入 SHA-256 对文件字节计算。

## 规则 JSON

```json
{
  "sheet": "optional sheet or SQLite table",
  "header": true,
  "missing_sentinels": ["NA", "N/A", "NULL", "仪器未测"],
  "default_missing_sentinels": true,
  "columns": {
    "sample_id": {"type": "string", "trim": true},
    "concentration": {
      "type": "number",
      "unit_conversion": {"from": "mg/L", "to": "ug/mL"},
      "physical_range": [0, null]
    },
    "replicate": {"type": "integer"},
    "flag": {"type": "boolean"}
  },
  "exact_duplicates": {"action": "detect"},
  "key_duplicates": {
    "keys": ["sample_id"], "action": "detect",
    "normalize": {"sample_id": {"trim": true, "casefold": true}},
    "allow_conflicts": false
  },
  "outliers": {"iqr_multiplier": 1.5, "min_n": 4}
}
```

`header`/`header_present` 可显式设 true/false（或 present/absent），仅用于 CSV/TSV/TXT；未指定时才推断。单列连续数值且后续行同为数值会识别为无表头，首个观测不会被静默变成列名；有歧义时应显式配置。

也可用 `types: {column: type}` 与 `units: {column: {from,to}}` 简写。类型为 `number/float`、`integer/int`、`string/text`、`boolean/bool`。转换失败保留原值并记 `conversion_error`，不会转成空白。缺失哨兵默认与常见 NA/NaN/null/非有限标记合并；`default_missing_sentinels:false` 可仅使用自定义集合。无论规则如何，`0` 都不是缺失。

单位换算必须有明确 from/to；同量纲注册单位按确定因子换算，例如 `1 mg/L = 1 ug/mL`、`1000 ug/L = 1 mg/L`。支持常见质量浓度、质量比、摩尔浓度、时间和长度单位。未知、跨量纲或未声明换算不会猜测，状态为 partial，源值保留。`physical_range` 为含端点 `[min,max]`，null 表示该侧不限；越界只标记。

### 重复与合并

- 默认 exact/key 均只检测。`action` 为 `merge`、`keep_first` 或 `remove_duplicates` 才删除后续重复并保留首条。
- `deduplicate:true` 是 exact merge 的简写；`deduplicate:{exact:{...},keys:[...]}` 也可使用。
- key 规范化只用于比较，源 key 不改写。缺失 key 不参与合并。
- 同 key 但非 key 字段不同为 `primary_key_conflict`，默认全部保留且 partial。仅当显式 `allow_conflicts:true` 且 action=merge 时才合并冲突行；仍保留冲突记录。
- 合并只是保留首行，不把后续行值用于补齐首行；因此不是 imputation。

### 异常与报告一致性

物理范围和 IQR 都只 flag。IQR 默认对安全数值列、至少 4 个最终保留观测计算，也可用 `outliers.columns` 指定。空表、全缺失、未知规则列、未知单位、转换失败、缺失 key 和主键冲突均显式记录。写出后重新读取 CSV，所有 after 数量、行数与 lineage 平衡由实际文件验证；JSON 不允许 NaN/Infinity。

## 契约交付

在 `/app/work/results_bundle.json` 放 `status/results/sources/uncertainty/change_records/artifacts/overrides`，并先 `--init`、最终 `--bundle`。四份清洗产物只是结果证据，不能代替 `/app/output/result.json`。详见 SKILL.md。

## 测试

```bash
python -B scripts/clean_data.py --self-test
python -B ../../tests/audit_buct_data.py
```

均只创建临时合成数据；`-B` 防止 `__pycache__` 进入提交包。当前 `audit_buct_data.py` 含 cleaning 8、statistics 13、visualization 2 个 check groups；本清洗 Skill 的 8 个 cleaning groups 覆盖零/缺失、单位、重复/key 冲突、无填补、lineage、未知单位、全缺失和表头边界。扩展统计测试不改变清洗契约。
