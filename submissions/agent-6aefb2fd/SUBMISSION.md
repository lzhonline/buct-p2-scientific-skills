# SUBMISSION — 多步骤科研数据分析 Skill

## 好任务

科研人员交给 Agent 的往往是一批原始表格加一句需求。真实失败不在"代码写不出来"，而在链条断裂：字段读错、清洗静默丢行、统计口径与正文数字不一致、结果只剩一张截图无法复算。本题要求把"读数据字典 → 清洗 → 统计 → 出图 → 报告"做成可复核的多步骤分析能力。

## 好作品

`multistep-data-analysis` Skill 提供一条确定性的分析流水线（`scripts/analyze.py`）和契约守卫（`scripts/verify_contract.py`）：

- **输入**：`/input/case.json`、`/input/task.md` 及 CSV/TSV/XLSX/SQLite 数据。
- **流程**：输入快照（SHA-256）→ 字段画像与 dtype 推断 → 非破坏清洗（空行/完全重复行/IQR 标记/缺失计数，全部记账）→ 描述统计 → 组间检验（Welch t / 单因素 ANOVA + Holm 校正）→ Pearson/Spearman 与既有简单 OLS → 图表（PNG + 可编辑 SVG）→ `report.md` 与 `result.json`。另仅按 `case.multivariate_ols` 的显式 outcome/predictors 配置运行多变量 OLS，不按显著性选模。
- **多变量证据**：数值 complete-case、最终 `n>p+2`，高缺失/常量/共线 exclusion 透明；NumPy `lstsq` 或明确的 stdlib 高斯消元。提供系数/SE/标准化系数、调整 R²、RMSE、VIF、残差诊断和 seeded K 折 CV 的 R²/RMSE，写独立 CSV/报告表并保留 table/source_file；不改变既有单变量结果。
- **输出**：`result.json` 保留 `case_id` 与 `output_contract` 原文并回填可匹配字段；未匹配字段以 `null` 保留键位，同时列入 `contract_coverage.fields_unmapped`，绝不编造。所有报告数字与 `result.json` 同源。
- **适用条件**：表格型科研数据的常规清洗与统计分析；复杂模型、非表格材料不在范围内，会在 `uncertainty` 中说明。

## 好效果

当前版本的本地自检与独立回归（均为合成数据）覆盖 CSV、只读 SQLite、无 openpyxl 时的标准库 XLSX 读取、单列/多列无表头、空行/不规则行、缺失与非有限值、多表来源、常量列和完美 OLS 退化情形；**12/12 独立测试通过**。新增测试精确核验 `y=1+2*x1+3*x2`、共线/常量/高缺失排除、complete-case、VIF、NumPy/stdlib solver、CV 同 seed 重现与多变量报告来源。重复行与缺失计数、分组检验、相关/回归、图表和契约校验均可复算。启动时可用 `finalize_result.py --init` 先保存字段完整的 `partial` 结果，降低中途失败导致无交付物的风险。**与基础 Agent 的对照结果需由平台在固定案例上运行产生，本提交不预填任何分数或对比结论。**
