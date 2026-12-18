# SUBMISSION — 统计分析与结果解读

## 好任务

统计题不应只比较 p 与 0.05。好的任务要求辨认独立/配对/重复测量结构，按设计选择 Welch、Student、ANOVA、KW/Dunn 或精确/列联方法，同时报告效应量、区间、样本量、假设诊断与缺失排除；还应避免重复记录伪造独立样本、多次检验膨胀、零格修正隐瞒和“p 不显著即无效应”等误读。本题把这些环节变成可复算 plan 和带来源行的证据，不自动挑显著性最高的方法。

## 好作品

`statcheck.py` 支持描述统计、Welch/Student 两组 t、配对 t、独立单因素 ANOVA、Mann-Whitney、tie-corrected Kruskal–Wallis（H/df/卡方近似 p/epsilon²）及显式 Dunn+Holm，无 SciPy 也可运行。另有 Fisher 2x2 双侧精确检验、卡方列联表（期望数 warning、Cramer's V、可选 Yates）和完整受试者单因素重复测量 ANOVA。效应量覆盖均值差、Hedges g、eta²、rank-biserial、OR/风险与 partial eta²；独立/配对均值差有 t CI，独立两组可显式请求记录 seed/B/方法的 deterministic bootstrap 均值差或 Hedges g percentile CI（B=100–10000）。

缺失/非法按分析排除并记录 n，源行和单位贯穿输出；重复测量排除整个不完整 subject 而不插补。Fisher 零格 +0.5 仅另报 corrected OR，exact p 保持原计数。所有可计算顶层 plan p 统一做 Holm，Dunn 在各 KW 内另做 Holm，未定义 p 不参与 m。样本不足、零方差/全并列、空边际、非有限输入均显式状态；statistics.json 与 report.md 同源，不序列化 NaN/Infinity。结果可经 finalizer 保留全部契约字段及真实 sources、uncertainty、change_records。

## 好效果

脚本自测的 12 个 check groups 与独立 audit 的 13 个 statistics check groups 使用已知简单数据核验 Welch/Student、配对、ANOVA、KW 手算 tie 校正与 Dunn/Holm、Fisher 精确有理数参考值、卡方期望数、重复测量手算 F=57、bootstrap 同 seed 重现和 B 上限，并覆盖非有限拒绝、零方差、完整受试者排除、单位/来源行和 JSON 无 NaN/Infinity。测试均临时生成合成数据、离线执行、失败非零。**这些只证明本地实现行为，不是平台成绩；未编造任何平台分数或正式案例结果。**
