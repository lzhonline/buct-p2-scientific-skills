---
name: transparent-statistical-interpretation
description: 统计分析与结果解读。当任务需要描述统计、独立或配对 t 检验、独立/重复测量单因素 ANOVA、Mann-Whitney、Kruskal–Wallis/Dunn、Fisher/卡方列联表、bootstrap CI、效应量、诊断、多重比较及可追溯报告时使用；无 SciPy 也可运行。
---

# 统计分析与结果解读

主脚本 `scripts/statcheck.py` 按显式 plan 计算，不把 p 值当作证明，也不替实验设计背书。复用 `analyze.py` 的表格读取、分布函数、秩和 Holm 核心；输出不含 NaN/Infinity 的合法 JSON。

## 运行契约

- 输入位于 `/input/case.json`、`/input/task.md` 及材料文件；先读研究问题、变量角色、单位、配对/独立结构、重复测量和输出契约。
- 中间 plan 与 bundle 写 `/app/work`；最终 artifacts 写 `/app/output`，必须有 `/app/output/result.json`。
- 输入盘点后**尽早**执行：
  ```bash
  python /skills/weekly-skill/scripts/finalize_result.py --case /input/case.json --out /app/output --init
  ```
  最终写 `/app/work/results_bundle.json` 后必须执行：
  ```bash
  python /skills/weekly-skill/scripts/finalize_result.py --case /input/case.json --out /app/output --bundle /app/work/results_bundle.json
  ```
- 保留全部原始契约字段、`case_id` 与 `output_contract`；未知值保留 `null` 并诚实降级。`status` 反映实际可计算程度；`sources` 给出输入文件和 SHA-256，`uncertainty` 写明假设与限制，`change_records` 记录 load/analyze/adjust 及人工解读。不得删字段或编造平台结果。

## 标准流程

1. **先设计分析计划**：按 task.md 写 `/app/work/stat_plan.json`。描述统计可指定 `by` 分组；每个 test 明确 `type`、outcome/group、配对两列、列联表或重复测量条件列。两组独立 t 要明确 Welch 或 Student；前后同体两条件用 paired_t，两个以上条件用 repeated_measures_anova，不能误用独立检验。KW/Dunn、bootstrap、Yates 均由 plan 显式启用，不自动挑显著性最高的方法。多表输入设置 `sheet`。
2. **执行**：
   ```bash
   python /skills/weekly-skill/scripts/statcheck.py run \
     --data /input/source.csv --plan /app/work/stat_plan.json --out /app/output/statistics
   ```
   CSV/TSV/TXT、XLSX、SQLite 可读。退出码 0 为 success，2 为已输出 partial 或显式错误；读取 `statistics.json` 的每项 status。
3. **解释证据**：报告 n、效应方向、Hedges g、eta²/epsilon²/partial eta²、rank-biserial、OR/风险或 Cramer's V、CI 与 Holm p。Welch/Student 效应方向为组1减组2，配对为第二列减第一列。KW 给 tie-corrected H、df、卡方近似 p；Dunn 只在显式请求时给 pooled-rank pairwise z 和内部 Holm。Fisher 零格的 +0.5 仅用于另报 corrected OR，不改 exact p；卡方必须看期望数 warning。区间反映估计精度，p 不证明原假设、备择假设、无效或因果。
4. **检查前提与限制**：查看偏度/峰度、n≥8 时 Jarque-Bera 渐近诊断、Brown-Forsythe/Levene 方差诊断及配对差值诊断。诊断不是分布证明。样本不足、零方差/全并列、空边际、非法/非有限输入均显式状态；Mann-Whitney、KW/Dunn 小样本是近似而非精确 p。Bootstrap 记录 seed、B（100–10000）、percentile 方法和退化重抽样，不把重抽样当作新增信息。
5. **核对排除与来源**：每条结果记录缺失和非法排除数、单位及 1-based 源数据行；重复测量排除整个不完整 subject 并列出，不插补。精确/指定 key 重复只提示，不自动删除，评估独立性后再解释 n。所有可计算顶层 plan p 构成同一 Holm family，未定义 p 不进入 m；Dunn 在各 KW 内单独校正。
6. **交付**：将 `statistics.json` 和 `report.md` 加入 artifacts；任何 task 指定但数据不支持的问题列入 uncertainty，而非补造数值。完成 bundle 后用 `verify_contract.py` 校验。

## 自检

```bash
python /skills/weekly-skill/scripts/statcheck.py --self-test
python /skills/weekly-skill/scripts/verify_contract.py --self-test
```

当前自检含 12 个 check groups，覆盖 Welch/Student、配对、Holm、零方差、KW tie/Dunn、Fisher/卡方、重复测量、bootstrap 重现、非有限拒绝、缺失和 JSON 有限数；独立 BUCT audit 的 statistics 部分为 13 个 check groups。提交包只有文本与合成示例，无正式答案或密钥。
