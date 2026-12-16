# SUBMISSION — 统计分析与结果解读

## 好任务

统计题不应只比较 p 与 0.05。好的任务要求辨认独立/配对结构，选择 Welch、Student、ANOVA 或秩方法，同时报告效应量、区间、样本量、假设诊断与缺失排除；还应避免重复记录伪造独立样本、多次检验膨胀和“p 不显著即无效应”等误读。本题把这些环节变成可复算 plan 和带来源行的证据。

## 好作品

`statcheck.py` 支持描述统计、Welch/Student 两组 t、配对 t、单因素 ANOVA 与 Mann-Whitney，无 SciPy 也可运行。效应量覆盖均值差、带小样本校正的 Hedges g、eta² 和 rank-biserial；独立/配对均值差有 t CI。提供偏度/峰度、Jarque-Bera（n≥8）和 Brown-Forsythe/Levene 诊断，对样本不足、零方差、非法列显式标状态。

缺失/非法按分析排除并记录 n，源行和单位贯穿输出；精确/key 重复只提示不自动删除。所有可计算 plan p 统一做 Holm 校正，未定义 p 不参与 m。statistics.json 与 report.md 同源，不序列化 NaN，并明确 p 值不是证明。结果可经 finalizer 保留全部契约字段及真实 sources、uncertainty、change_records。

## 好效果

脚本自测和独立 audit 使用已知简单数据核验 Welch/Student 数值与 CI、配对差值、ANOVA eta²、Mann-Whitney 秩效应，独立重算 Holm，并覆盖零方差、缺失排除、重复提示、单位/来源行和 JSON 无 NaN。测试均临时生成合成数据、离线执行、失败非零。**这些只证明本地实现行为，不是平台成绩；未编造任何平台分数或正式案例结果。**
