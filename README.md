# 玻尔科学空间 × 北京化工大学分站 · Period 2 备赛目录（本地完成，未提交）

**状态**：5 个 Skill 提交包已在本地建好并通过自检、独立回归与契约校验；已建立本地 Git 仓库。**没有向比赛平台提交任何内容**。按你的选择，GitHub 授权与远端创建暂缓，因此当前没有真实 `GITHUB_URL.txt`，也不编造链接。

## 1. Period 2 与 challenge 的对应关系

官方指南写 Period 2 方向为「科研数据分析、科研绘图、学术 PPT」，时间 2026-12-14–12-20；在公开渠道（Playground 挑战页、报名页）能查到的 12 月跨赛道 challenge 共 5 个，我按这 5 个各做了一个 Skill：

| challenge | 方向 | Skill 名 | 主脚本 | 本地自检 |
|---|---|---|---|---|
| `agent-6aefb2fd` | 多步骤数据分析（含 Excel 等表格） | `multistep-data-analysis` | `scripts/analyze.py` | 通过 |
| `challenge-1bd90d8a` | 科研数据图表生成与编辑（SVG/PNG/PDF） | `scientific-data-figure-studio` | `scripts/figtool.py` | 通过 |
| `challenge-20870c35` | 学术汇报内容组织（模板/讲稿/问答页） | `evidence-mapped-academic-slides` | `scripts/slidetool.py` | 通过（需 `python-pptx`；渲染需 LibreOffice） |
| `challenge-f35e4ca5` | 科研图表解析（原图 + 全部原表） | `scientific-chart-parsing` | `scripts/chartparse.py` | 通过 |
| `challenge-7c37626c` | 公式解析与数学推理（JATS/MathML） | `formula-structure-and-verification` | `scripts/formula_tool.py` | 通过 |

> 这是基于公开信息的对应假设：Playground 的 Period 2 列表是客户端渲染的，我没能完整抓取；请以你登录后页面上实际列出的 challenge 为准。若有新增或改名，可按同一结构补一个包。

## 2. 每个提交包里有什么（各 7 个文本文件，共约 70–100 KiB）

```text
submissions/<challenge_id>/
├── SKILL.md                     # YAML frontmatter(name/description) + 运行契约 + 标准流程 + 异常规则
├── README.md                    # 脚本接口、输入规格、输出结构、适用边界
├── SUBMISSION.md                # 好任务 / 好作品 / 好效果
├── examples/minimal_example.md  # 最小调用示例（合成数据，非正式案例）
└── scripts/
    ├── <tool>.py                # 确定性工具 + --self-test
    ├── verify_contract.py       # result.json 契约守卫（保留 output_contract 字段、列未映射字段、查疑似密钥）
    └── finalize_result.py       # 由 results_bundle.json 组装 result.json 并校验
```

共同设计：只依赖 Python 标准库（`analyze.py`/`figtool.py` 用 numpy/Pillow/matplotlib；`slidetool.py` 需 python-pptx）；不联网；保留 `case_id` 与全部 `output_contract` 字段；没有依据的字段以 `null` 保留键位并列入 `fields_unmapped`，而不是编造；`status` 允许 `partial` / `insufficient_evidence`。

## 3. 在官方运行环境中的用法（每个 Skill 相同骨架）

```bash
cat /input/task.md; cat /input/case.json
python /skills/weekly-skill/scripts/verify_contract.py --print-fields --case /input/case.json
# 启动即保存一个 status=partial、字段完整的保底结果，避免超时后无产物
python /skills/weekly-skill/scripts/finalize_result.py --case /input/case.json --out /app/output --init
# 按 SKILL.md 的“标准流程”运行对应工具，中间产物写 /app/work，最终产物写 /app/output
python /skills/weekly-skill/scripts/finalize_result.py \
  --case /input/case.json --out /app/output --bundle /app/work/results_bundle.json
```

## 4. 本地验证（`tests/` 与 `demo_outputs/`）

一键复现（全部为合成测试，不访问正式案例）：

```bash
python -m pip install -r requirements-dev.txt
python tests/run_all_tests.py
```

当前全量结果为 **14/14 通过**：6 套独立回归审计、5 个 Skill 自检、契约守卫自检、提交资源合规检查和文档/CLI 一致性检查。CI 配置见 `.github/workflows/tests.yml`。独立回归覆盖：

- 数据分析：CSV/SQLite/XLSX、全数值及 Iris 式混合类型无表头、缺失与非有限值、多表来源、常量列、精确 OLS、$F=0$ 的 ANOVA 右尾概率（8 项）。
- 科研绘图：聚合/SE、多系列与对数轴、跨 `tspan` 结构保留编辑、箱线/热图和篡改检测（4 组）。
- 学术汇报：布局拒绝、图片几何、adapt 清旧留图、计划漂移/错图/溢出检测、PDF 有而 PNG 缺失时非零退出、无渲染器诚实失败（5 项）。
- 图表解析：非法轴、log 目标、颜色重叠、边界点、实心柱与同色误差线分离、系列文件名防碰撞、一对一容差匹配与零分母（7 项）。
- 公式解析：命名空间、分段矩阵、组合上下标、根式/对数、相邻标识符与 invisible times、SI 换算、非负绝对差和异常输入（6 项）。
- 契约交付：启动 `--init` 先生成 `partial` 结果；所有契约字段保留，未知字段为 `null`；`success` 存在未映射字段时拒绝通过；最终 bundle 替换；五包共享脚本哈希一致（4 项）。

原有端到端自检与演示结果：
  - `chartparse`：合成曲线 `y=2x+1` 标定残差 ≈1e-14、6/6 点提取，最大误差 0.048 数据单位，与原表核对一致；PIL 手绘折线演示 11/11 点、最大绝对差 0.0333 mV。
  - `figtool`：3 根聚合柱（12 行源数据）>manifest 元素与源行一一对应；SVG 编辑 2/2 操作生效；`validate` 0 mismatch。
  - `formula_tool`：`E = m c²` 解析并复算为 8.9876e16（量纲 `kg*m^2*s^-2`）；`m + s` 量纲不一致被报错；无 `<math>` 的快照返回 `n_formulas=0` 与提示；符号定义区分 `source_defined`/`not_reported`。
  - `slidetool`：4 页正文 + 1 页隐藏问答备答；从 2 页起始稿改编并通过 `audit`（0 error / 0 warning）；本机无 LibreOffice 时 `render` 诚实返回 2。
- **端到端演示**（`demo_outputs/`，全部为合成案例，`result.json` 均通过 `verify_contract`）：
  - `data-analysis`：`success`（46 行清洗后；ANOVA p=0.0161/Holm 0.0321；报告+3 图+表）；
  - `figures`：`partial`（编辑后的 SVG 与 manifest 已交付；本机无 SVG 渲染器，edited PNG/PDF 未生成，旧导出件没有冒充编辑结果；源数据直出版本的 SVG/PNG/PDF 由自检覆盖）；
  - `chart-parsing`：`success`（11/11 点；与表最大差 0.0333）；
  - `formula-analysis`：`success`；`formula-missing`：`insufficient_evidence`（无公式表示时不补写）；
  - `presentations`：`partial`（deck 与 audit 完成；缺 PDF/PNG 预览，需装有 LibreOffice 的评测环境渲染）。
- **提交合规检查**（`tests/validate_submissions.py`）：5 个包均 `ok=True`——每个 7 个 UTF-8 文本文件、单文件 <500 KB、总量 <2 MB、无符号链接、无二进制、frontmatter 合法、无占位符，各脚本 `--help` 均返回 0；合计 35 个文件、约 412 KiB。校验和文档检查使用 `python -B`，不会自行生成 `__pycache__`。
- **文档与 CLI 一致性**（`tests/check_doc_flags.py`）：5 个包的 `SKILL.md` / `README.md` 中出现的所有 `--flag` 均能在对应脚本（含子命令）的 `--help` 中找到，`ok=True`。
- 复现演示：`tests/make_demo_cases.py`（生成合成输入，需带 python-pptx/Pillow 的 Python）→ 按 `demo_outputs/*/result.json` 对应命令运行（`demo_outputs` 里保留了 bundle 文件）。测试脚本只作本地验证，不属于提交包。

## 5. 尚未完成 / 需要你决定

1. **提交**：没有使用任何 Playground token，也没有安装 Playground CLI；提交需要你的账号登录。确认后我可以把某一或多个包交给你（或按你的环境补 `GITHUB_URL.txt` 的仓库地址）。
2. **真实隐藏案例**：3 个正式案例只在评测时可见；所有验证都来自合成数据与自检。`SUBMISSION.md` 只写本地自检结果，没有平台分数或对照结论。
3. **配对 challenge**：请以 Playground 上 Period 2 实际列出的 challenge 为准核对上面的 5 个 ID；若官方页面把多个方向合并或另有任务，目录结构和脚本可复用，只需改 `SKILL.md` 的流程与 `output_contract` 适配。
4. **打包注意**：提交时只取 `submissions/<challenge_id>/` 下 7 个文本文件；不要带 `.selftest_tmp`、`__pycache__`（本地已清空，但再次运行自检会重新生成 `scripts/__pycache__`，打包前删掉）。
5. **第三方教程提醒**：附件里的第三方 playbook 让把 API Key 粘贴给 Agent 并自动提交；官方指南把这类内容标为历史参考，且提示不要在提示词/截图/仓库中暴露密钥。
6. **GitHub 远端**：已按 `buct-p2-scientific-skills`、公开 Public 准备本地材料；你选择暂缓授权，因此未创建远端仓库、未推送，也未写 `GITHUB_URL.txt`。本地仓库可先提交并打包，之后完成授权再推送。

## 6. 目录地图

```text
bohrium/buct-p2/
├── README.md                 # 本文件
├── submissions/              # 5 个可提交的 Skill 包（每包 7 个文本文件）
├── tests/                    # 合成输入生成、合规检查、文档/CLI 一致性检查（不提交）
└── demo_outputs/             # 合成端到端运行产物（含 result.json）
```
