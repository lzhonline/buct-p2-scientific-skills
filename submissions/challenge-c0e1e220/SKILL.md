---
name: transparent-statistical-interpretation
description: 统计分析与结果解读。当任务需要描述统计、独立或配对 t 检验、单因素 ANOVA、Mann-Whitney、效应量、置信区间、前提诊断、多重比较校正及可追溯统计报告时使用；无 SciPy 也可运行。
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

1. **先设计分析计划**：按 task.md 写 `/app/work/stat_plan.json`。描述统计可指定 `by` 分组；每个 test 明确 `type`、outcome/group 或配对两列。两组独立 t 要明确 Welch 或 Student；前后同体测量用 paired_t，不能误用独立检验。多表输入设置 `sheet`。
2. **执行**：
   ```bash
   python /skills/weekly-skill/scripts/statcheck.py run \
     --data /input/source.csv --plan /app/work/stat_plan.json --out /app/output/statistics
   ```
   CSV/TSV/TXT、XLSX、SQLite 可读。退出码 0 为 success，2 为已输出 partial 或显式错误；读取 `statistics.json` 的每项 status。
3. **解释证据**：报告 n、均值差方向、Hedges g、eta²、rank-biserial、均值差 t CI 和 Holm p。Welch/Student 效应方向为组1减组2，配对为第二列减第一列，rank-biserial 正值表示组1倾向较大。区间反映估计精度，p 不证明原假设、备择假设、无效或因果。
4. **检查前提与限制**：查看偏度/峰度、n≥8 时 Jarque-Bera 渐近诊断、Brown-Forsythe/Levene 方差诊断及配对差值诊断。诊断不是分布证明。样本不足、零方差、非法列显式状态；Mann-Whitney 小样本是 tie-corrected 正态近似而非精确 p。
5. **核对排除与来源**：每条结果记录缺失和非法排除数、单位及 1-based 源数据行；精确/指定 key 重复只提示，不自动删除，评估独立性后再解释 n。所有可计算 plan p 构成同一 Holm family，未定义 p 不进入 m。
6. **交付**：将 `statistics.json` 和 `report.md` 加入 artifacts；任何 task 指定但数据不支持的问题列入 uncertainty，而非补造数值。完成 bundle 后用 `verify_contract.py` 校验。

## 自检

```bash
python /skills/weekly-skill/scripts/statcheck.py --self-test
python /skills/weekly-skill/scripts/verify_contract.py --self-test
```

自检使用已知简单数据，覆盖 Welch/Student、配对、Holm、零方差、缺失、秩效应和 JSON 有限数。提交包只有文本与合成示例，无正式答案或密钥。
