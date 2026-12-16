# 多步骤科研数据分析 Skill — 说明文档

赛题：科研数据分析方向 · 多步骤数据分析 Agent（challenge `agent-6aefb2fd`，2026-12 跨赛道）。

## 目录结构

```text
agent-6aefb2fd/
├── SKILL.md                     # Skill 本体（YAML frontmatter + 执行协议）
├── README.md                    # 本文件：依赖、接口、适用边界
├── SUBMISSION.md                # 提交说明：好任务 / 好作品 / 好效果
├── scripts/
│   ├── analyze.py               # 确定性分析流水线（摄入→画像→清洗→统计→出图→报告）
│   ├── verify_contract.py       # result.json 契约守卫与校验器
│   └── finalize_result.py       # 从结果 bundle 组装并校验 result.json
└── examples/
    └── minimal_example.md       # 最小调用示例（合成数据，示意输出已标注）
```

## 依赖

- 必需：Python ≥ 3.9，标准库（`csv`、`sqlite3`、`math`、`json`、`statistics` 等）。
- 可选增强：`matplotlib`（出图）、`openpyxl`（增强 XLSX 兼容性）、`numpy`。
- 普通 `.xlsx` 可由内置标准库 ZIP/XML 读取器处理，无 `openpyxl` 也能分析；旧式二进制 `.xls` 不在支持范围内，读取失败会如实记录。
- 不需要任何网络服务或 API Key。全部资源均为 UTF-8 文本，无符号链接。

## 接口

```bash
python scripts/analyze.py --input /input --case /input/case.json --out /app/output --work /app/work
python scripts/verify_contract.py --case /input/case.json --result /app/output/result.json --out-dir /app/output
python scripts/analyze.py --self-test
python scripts/verify_contract.py --self-test
```

输出（`/app/output`）：

| 文件 | 内容 |
|---|---|
| `result.json` | `case_id`、`status`、`results`（完整指标字典）、`sources`、`uncertainty`、`change_records`、`output_contract` 原文、`contract_coverage` |
| `report.md` | 自动生成的分析报告（与 result.json 同源） |
| `tables/cleaned_*.csv` | 去重后的清洗表（原始值保留为字符串，不改数值） |
| `tables/descriptive.csv` | 总体与分组描述统计 |
| `tables/group_tests.csv` | Welch t / 单因素 ANOVA + Holm 校正 |
| `tables/correlations.csv` | Pearson 与 Spearman 相关 |
| `tables/regressions.csv` | 最强相关对的简单 OLS |
| `figures/*.png, *.svg` | 柱状图（均值±SD）、散点+OLS、直方图 |

`/app/work/snapshots/input_manifest.json` 保存输入文件清单、大小与 SHA-256。

## 方法要点

- **不静默改数据**：空行、完全重复行（记录原始数据中的 1-based 行号）、IQR 离群点标记、缺失计数全部写入 `cleaning_log`；缺失不填补，离群不删除。`NA`/`N/A`/`NaN`/`null`/`None`/`missing` 及非有限数与空白采用同一缺失口径，清洗表保留原值。
- **摄入边界**：全数值首行，以及 Iris 这类“数值列 + 类别标签”且与后续行类型模式一致的首行，识别为无表头数据并生成 `column_1...`，推断写入清洗日志；表头判断是显式启发式，需结合 task.md/数据字典复核。空行保留到清洗阶段再记账，不规则行的额外单元格生成新列而不丢弃。
- **统计实现**：Welch t 检验（Welch–Satterthwaite 自由度）、单因素 ANOVA、Pearson/Spearman、简单 OLS；p 值用正则不完全 Beta/Gamma 函数计算，不依赖 SciPy。完美 OLS 拟合报告 `slope_se=0`，非零斜率的 `p=0`；其他不可计算统计保持缺失。
- **多表来源**：汇总统计行和图表清单均带 `table`、`source_file`；各表只使用自己的检验与相关结果绘图，避免跨表错配。
- **多重比较**：所有组间检验统一做 Holm-Bonferroni 校正，报告中同时给出原始 p 与校正 p。
- **同源渲染**：`report.md` 中每个数字直接取自 `results` 字典；`result.json` 写入后由 `verify_contract.py` 复核。

## 适用边界

- 输入为表格型数据（CSV/TSV/XLSX/SQLite）；不处理 PDF/图像。
- 不自动选择复杂模型（混合效应、生存分析、加权、复杂抽样）；需要时由 Agent 在 `/app/work` 写补充脚本并在报告中说明。
- 检验前提（正态性、方差齐性）未自动验证；小样本结论已在 `uncertainty` 标注。
- 隐藏的 3 个正式案例由平台提供，本目录不含任何正式答案。

## 自检

```bash
python scripts/verify_contract.py --self-test   # 契约守卫：字段映射、原样保留、密钥扫描
python scripts/analyze.py --self-test           # 合成数据 + 无表头/空行/缺失/常量列/精确 OLS/XLSX 边界
```

开发仓库还可运行 `python -B tests/audit_data_analysis.py`（从 `bohrium/buct-p2` 目录），独立覆盖 CSV、SQLite、XLSX、多表来源与退化统计；该测试不写入提交包。
