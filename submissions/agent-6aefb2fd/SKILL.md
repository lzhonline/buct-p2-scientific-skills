---
name: multistep-data-analysis
description: 多步骤科研数据分析（科研数据分析方向，Harbor Skill-Authoring）。当任务要求读取原始表格或 SQLite 数据库，完成字段对齐、清洗、描述统计、组间检验、相关/回归、出图并产出可复核报告时使用。提供确定性流水线 scripts/analyze.py 与契约校验 scripts/verify_contract.py，所有数字同源写入 result.json 与 report.md。
---

# 多步骤科研数据分析 Skill

把一批原始表格 / SQLite 数据库推进到"可交回、可复核"的分析结果：快照 → 字典 → 清洗 → 统计 → 图表 → 报告 → `result.json`。分析核心只用 Python 标准库，内置 ZIP/XML 路径可读取普通 XLSX；`matplotlib`/`openpyxl` 存在时自动增强（出图、XLSX 兼容性），不存在时诚实降级。

## 运行环境（Harbor 契约）

- Skill 安装于 `/skills/weekly-skill`；原始输入为 `/input/case.json`、`/input/task.md` 及 `/input` 下的材料文件。
- 中间产物写 `/app/work`；最终结果写 `/app/output`，必须包含 `/app/output/result.json`（保留 `case_id` 与全部原始 `output_contract` 字段、`status`、`sources`、`uncertainty`、`change_records`）。
- 预算：64 次模型请求 / 900 秒 / 每回复 16384 tokens。先落盘诚实中间产物，再逐步完善；不要伪造数据或软件状态。
- 提交资源：≤50 个 UTF-8 文本文件、单文件 ≤500 KB、总量 ≤2 MB、无符号链接。

## 标准流程

1. **读输入**（不凭标签猜数据）
   ```bash
   cat /input/case.json; cat /input/task.md
   python /skills/weekly-skill/scripts/verify_contract.py --print-fields --case /input/case.json
   python /skills/weekly-skill/scripts/finalize_result.py --case /input/case.json --out /app/output --init
   ```
   弄清：`case_id`、`output_contract` 需要哪些字段、任务问题是什么、数据字典/列语义/单位/纳入排除标准（若 task.md 有自定义口径，以 task.md 为准）。

2. **跑确定性流水线**（约 5–30 秒，取决于文件大小）
   ```bash
   python /skills/weekly-skill/scripts/analyze.py \
     --input /input --case /input/case.json \
     --out /app/output --work /app/work --max-figures 3
   ```
   产出：`/app/output/result.json`、`report.md`、`tables/cleaned_*.csv`、`tables/descriptive.csv`、`tables/group_tests.csv`、`tables/correlations.csv`、`tables/regressions.csv`、`figures/*.png|svg`；若 case 显式配置多变量模型，另有 `tables/multivariate_regressions.csv`；`/app/work/snapshots/input_manifest.json`。

3. **把 task.md 的问题映射到证据**
   - 对每个问题，从 `result.json["results"]`（`tables`、`descriptive_statistics`、`group_tests`、`correlations`、`regressions`、显式配置时的 `multivariate_regressions`、`figures`）取数作答；报告中引用的每个数字必须逐字来自 `result.json` 或 `tables/*.csv`。多变量模型必须在 case 写清 outcome/predictors/table，不能根据结果好坏改列或自动选显著模型。
   - 契约要求的叙述性字段（如 `summary`、`answer`、`report`）由你撰写后写入一个 JSON（如 `/app/work/overrides.json`），再重跑流水线带上 `--overrides`，让 `result.json` 同时携带契约字段与计算结果：
     ```bash
     python /skills/weekly-skill/scripts/analyze.py --input /input --case /input/case.json \
       --out /app/output --work /app/work --overrides /app/work/overrides.json
     ```
   - 若 task.md 要求自定义口径（特定分组、阈值、排除规则、SQL 查询），用 `python` 在 `/app/work` 写补充脚本完成，把结果表放进 `/app/output/tables/`，并在 `overrides.json` / `change_records` 中说明；不要把未给出的口径说成已满足。

4. **核对契约与交付**
   ```bash
   python /skills/weekly-skill/scripts/verify_contract.py \
     --case /input/case.json --result /app/output/result.json --out-dir /app/output
   ```
   退出码 0 才算通过；`contract_coverage.fields_unmapped` 中列出的字段要么用 `--overrides` 补上，要么在 `uncertainty` 中说明原因。禁止把 Token、Cookie、API Key 写入任何产物。

5. **清理**：确认 `/app/output` 中没有 `__pycache__`、`.secrets` 或不必要的临时文件。

## 脚本参考

```text
analyze.py
  --input DIR      输入目录（默认 /input）
  --case FILE      case.json 路径（默认 /input/case.json）
  --out DIR        输出目录（默认 /app/output）
  --work DIR       工作目录（默认 /app/work）
  --max-figures N  最多生成图表数（默认 3）
  --no-figures     跳过绘图
  --overrides FILE 可选：契约字段覆盖 JSON（叙述性字段由 Agent 撰写）
  --self-test      合成数据自检
verify_contract.py
  --case FILE --result FILE [--out-dir DIR]   校验 result.json 是否满足契约
  --print-fields --case FILE                  打印推断出的契约字段
  --self-test
```

## 流水线做了什么

- **摄入**：CSV/TSV（UTF-8/GB18030 解码，自动分隔符）、XLSX（标准库 ZIP/XML 兜底，openpyxl 可用时增强）、SQLite（只读打开，枚举表/视图）。逐文件记录 SHA-256。全数值首行，以及 Iris 这类“数值列 + 类别标签”且与后续行类型模式一致的首行，按无表头数据处理，生成 `column_1...` 并记录启发式推断；多余单元格不丢弃。表头判断不确定时必须结合 task.md/数据字典复核。
- **字段画像**：每列缺失数/缺失率、唯一值、数值可解析比例、dtype 推断；数值列给出 min/max/mean/median。空白、常见文本缺失标记（`NA`/`N/A`/`NaN`/`null` 等）及非有限数统一计为缺失，原值仍保留在清洗表。
- **清洗（不静默改动）**：空行剔除；完全重复行只保留首条并记录原始数据中的 1-based 行号；缺失值不填补（计数写入 `missingness` 与清洗日志）；数值列 IQR(1.5) 离群点只**标记**不删除；清洗表单独输出为 `cleaned_*.csv`。
- **统计**：总体/分组描述统计；数值×分类做 Welch t 检验或单因素 ANOVA，并做 Holm-Bonferroni 校正；数值两两做 Pearson 与 Spearman 相关；对最强的 5 对做简单 OLS。每条跨表汇总记录携带 `table` 与 `source_file`，常量列等不可计算情形保留为缺失而不中断。
- **显式多变量 OLS**：仅 `case.multivariate_ols` 明确 outcome/predictors 时运行，多表须指定 table。数值 complete-case 不插补，最终 `n>p+2`；高缺失/非数值/常量/共线 exclusion 全记录。NumPy 用 `lstsq`，stdlib 用带尺度部分主元高斯消元；报告系数/SE、标准化系数、调整 R²、RMSE、VIF、残差诊断和 deterministic K 折 CV（seed、每折与 pooled R²/RMSE），单独写多变量表，不改变简单 OLS。
- **图表**：优先用 matplotlib 生成柱状图（均值±SD）、散点+OLS、直方图，同时输出 PNG 与可编辑 SVG（`svg.fonttype=none`）；无 matplotlib 时用内置 SVG 柱状图兜底。多表输入按表选择统计和变量，图清单标明来源；`--max-figures` 仍限制总数。
- **报告**：`report.md` 与 `result.json` 由同一个 metrics 字典渲染，保证正文数字与结果同源。

## 异常与诚实降级

| 情况 | 行为 |
|---|---|
| 目录里没有表/库 | `status=failed` 或 `partial`，`uncertainty` 说明，不编造数据 |
| 某文件解码/读取失败 | 记录到 `warnings` 与 `tables`，继续处理其余文件，`status=partial` |
| 空表 / 全空行 | 记录 `row_counts`，不产出统计结论 |
| 样本量不足（<2 组或 n<3） | 跳过相应检验，并在报告"局限"中说明 |
| task 要求的变量不存在 / 口径未给出 | 明确写入 `uncertainty`，不得用相似列冒充 |
| 脚本未捕获异常 | 仍写出 `status=failed` 的 `result.json`（含 error 与 traceback） |

## 自检

```bash
python /skills/weekly-skill/scripts/verify_contract.py --self-test
python /skills/weekly-skill/scripts/analyze.py --self-test
```

`analyze.py --self-test` 同时覆盖无表头 CSV、内部空行、文本/非有限缺失、常量列、完美 OLS、无 openpyxl 的最小 XLSX，以及精确多变量系数、共线排除、VIF 和 seeded CV；这些边界不应导致静默丢数据或全流程异常。仓库 `tests/audit_data_analysis.py` 当前为 12/12 独立测试。

## 适用边界与限制

- 面向表格型数据分析（CSV/XLSX/SQLite）；不做图像/PDF 解析，不替用户选择统计方法是否科学（只给常规方法与前提提示）。
- 统计检验假设（正态性、方差齐性）未自动检验；小样本 p 值仅供参考，报告中已注明。
- 流水线内多变量方法仅限显式配置的常规 OLS，不做自动变量选择；混合效应、生存分析、加权、复杂抽样等仍需 Agent 在 `/app/work` 编写补充脚本并保留复算路径。CV/残差诊断不证明模型正确或因果。
- 不包含任何正式案例答案；正式 3 个案例由评测平台提供并在评测容器内运行。
