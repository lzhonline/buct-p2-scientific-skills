---
name: auditable-scientific-data-cleaning
description: 科研数据清洗与处理。当任务要求依据数据字典清洗 CSV、XLSX 或 SQLite，处理缺失哨兵、类型、单位、异常和重复，并交付不填补源值、可逐行追溯且数量一致的清洗表与质量报告时使用。
---

# 科研数据清洗与处理

核心原则是**保留源值语义，不为得到整齐数据而填补或删除真实观测**。`scripts/clean_data.py` 是主脚本；`analyze.py` 仅复用其读取、数值解析与分位数函数，不直接沿用其中默认去重流程。三份共享 `analyze.py` 保持 byte-identical；其显式 case 多变量 OLS 功能不是清洗步骤，不改变本 Skill 的非填补与重复处理契约。

## 运行契约

- 先读 `/input/case.json` 与 `/input/task.md`，同时盘点数据字典、规则文件和原始表；不得以列名猜测实验含义。
- 中间文件、规则快照和 `results_bundle.json` 写 `/app/work`；最终交付写 `/app/output`，必须包含 `/app/output/result.json`。
- **盘点后尽早建立诚实兜底结果**：
  ```bash
  python /skills/weekly-skill/scripts/finalize_result.py --case /input/case.json --out /app/output --init
  ```
- 最终必须写 `/app/work/results_bundle.json`，再执行 `--bundle`；不得只交 CSV 而遗漏结果契约：
  ```bash
  python /skills/weekly-skill/scripts/finalize_result.py --case /input/case.json --out /app/output --bundle /app/work/results_bundle.json
  ```
- 保留 `case_id`、原始 `output_contract` 及全部契约字段；未能计算的字段保留 `null` 并列入 `contract_coverage.fields_unmapped`。如实设置 `success`、`partial`、`insufficient_evidence` 或 `failed`，完整记录 `sources`、`uncertainty`、`change_records` 与实际 artifacts。契约叙述字段只能根据证据写入 bundle 的 `overrides`，不得编造。

## 标准流程

1. **理解规则**：从 task 和数据字典确定每列类型、缺失哨兵、真实主键、单位、物理范围、允许保留/合并的重复口径。规则不明确时只检测并报告，不擅自合并；官方具体清洗案例若明确禁止 impute missing/invalid source values，必须严格执行，本工具任何模式都不做均值或模型填补。
2. **写规则**：把 JSON 保存为 `/app/work/cleaning_rules.json`。多工作表/多 SQLite 表必须显式设置 `sheet`，不默认挑第一张。规则字段见 README 与 examples。
3. **执行**：
   ```bash
   python /skills/weekly-skill/scripts/clean_data.py clean \
     --data /input/source.csv --rules /app/work/cleaning_rules.json --out /app/output/cleaning
   ```
   输入可为 CSV/TSV/TXT、XLSX、SQLite；输出始终为 CSV。退出码 0 表示 `success`，2 表示已写出结果但状态为 `partial`，或发生显式规则/输入错误；必须读取 JSON 判断，不可把命令执行完等同于质量通过。
4. **核查四个产物**：`cleaned.csv`、`cleaning_log.json`、`quality_report.json`、`quality_report.md`。核对原始文件 SHA-256、逐字段动作、行级 lineage、重复合并记录和 before/after 报告。质量数量从实际重读的 `cleaned.csv` 重算，不能引用计划值。
5. **解释并交付**：缺失、非法数值、范围/IQR 异常默认保留并标记。只有规则明确 `action: merge` 才保留首条并合并后续重复；从不取重复行其他字段来补首行。主键冲突、空表、全缺失、未知单位和缺失主键显式报告。把四个文件列为 artifacts，把 partial 原因写入 uncertainty，并记录动作到 change_records，最后 `--bundle` 和必要时 `verify_contract.py --check-only`。

## 默认安全行为

- 空白及配置的缺失哨兵只标记；数值 `0` 不是缺失，非法值不以空值、均值或预测值替代。
- 数值/整数/字符串/布尔安全转换失败时保留原值并记录；显式单位换算失败时不猜测换算率。
- 物理范围与 1.5×IQR 均为 flag-only；真实离群观测不自动删除。IQR 基于最终保留行计算。
- 完全重复与规范化真实 key 重复均保留检测记录。key 的 trim/casefold 默认只用于比较，不改写源 key；冲突行默认都保留。
- 原始表不覆盖；所有清洗输出写指定目录。提交包只含文本工具与合成示例，无正式答案、凭据或运行时缓存。

## 自检

```bash
python /skills/weekly-skill/scripts/clean_data.py --self-test
python /skills/weekly-skill/scripts/verify_contract.py --self-test
```

自检仅用临时合成数据，覆盖零值、单位、重复、无填补、报告一致和未知单位。仓库独立审计为 `python -B tests/audit_buct_data.py`，当前 cleaning 部分为 8 个 check groups（完整 audit 另有 statistics 13、visualization 2）。
