# SUBMISSION — 科研数据清洗与处理

## 好任务

科研清洗的真正难点是区分“缺失、零、非法值、真实极端值和重复观测”，而不是把表格快速变得无空值。本题要求以数据字典和明确规则为准，保留原始证据、避免擅自填补/删除，并使每个字段变化、每行来源与质量计数可复核。它覆盖 CSV/XLSX/SQLite 摄入、单位语义、主键冲突与结果契约，能检验科学数据处理中的审慎性。

## 好作品

`clean_data.py` 提供 `clean --data FILE --rules JSON --out DIR` 和 `--self-test`，复用 analyze 的表读取与数值函数。三份 analyze 共享文件保持 byte-identical，其新增显式多变量 OLS 不参与清洗、不改变清洗结果。默认缺失只标记，0 不当缺失，任何模式均不做均值/模型/邻行/重复行填补；类型安全转换失败保留原值。单位换算必须显式声明且属于已注册同量纲换算，未知单位不猜测。物理范围/IQR 只标记真实异常。

完全重复和按真实 key 规范化重复均记录；仅明确 merge 规则保留 first，缺失 key 不合并且冲突默认保留并降级。输出 cleaned.csv、cleaning_log.json、quality_report.json、quality_report.md，包含原始 SHA-256、逐字段 before/after 动作、合并行、行级 lineage 和画像。工具重读实际 CSV 重算 after 数量，并验证行数平衡、lineage 和缺失计数；JSON 禁止 NaN。共享 finalizer 保留全部 output_contract 字段、诚实状态、sources、uncertainty 和 change_records。

## 好效果

本地自测与独立 `tests/audit_buct_data.py` 使用临时合成数据，当前 cleaning 部分为 **8 个 check groups**（完整 audit 另有 statistics 13、visualization 2），覆盖零与缺失区别、ug/L→mg/L 与 mg/L→ug/mL、精确/key 重复、key 冲突、未知单位、全缺失、无 imputation 和实际报告一致性。所有测试可离线重复，失败返回非零。提交目录仅含 UTF-8 文本和通用方法，不含正式答案、平台生成结果或密钥；**未声称任何平台分数或正式案例通过效果**。
