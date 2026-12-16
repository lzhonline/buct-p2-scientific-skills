# Contributing

本仓库用于玻尔科学空间 × 北京化工大学分站 Period 2 的 Skill-Authoring 备赛，所有本地测试输入与演示结果均为合成数据。

## 修改要求

1. 不提交账号凭据、Playground token、GitHub token 或正式隐藏案例。
2. 修改脚本后运行对应 `--self-test`，并执行：
   ```bash
   python tests/validate_submissions.py
   python tests/check_doc_flags.py
   ```
3. `SKILL.md` 与 `README.md` 中的命令行参数必须与脚本实际接口一致。
4. 新增测试输入必须标明合成来源，不得描述为平台正式案例或平台实测成绩。
5. 每个提交包仍需满足：不超过 50 个 UTF-8 文本文件、单文件不超过 500 KB、总量不超过 2 MB、无符号链接。

## 结果表述

平台分数、baseline 增益和正式案例结论只能依据实际评测结果填写。本地合成测试、推断与正式平台结果必须分开表述。
