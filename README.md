# 玻尔科学空间 × 北京化工大学分站 · Period 2 Skills

本仓库按北化分站官网的 **10 个正式 challenge ID** 组织提交包：数据分析 4 题、科研绘图 3 题、学术 PPT 3 题。10 个包均已完成本地实现、独立合成回归、主脚本自检、资源合规和文档/CLI 一致性检查。

公开仓库：<https://github.com/lzhonline/buct-p2-scientific-skills>

**当前没有向比赛平台提交，没有运行正式隐藏案例，也没有平台分数或 baseline 对照结果。**

官方总页：<https://play.bohrium.com/station/buct/p2>

## 1. 官方题目与本地提交包

| 官方 challenge | 题目 | 本地主脚本 | 主要交付能力 |
|---|---|---|---|
| `challenge-a0e888fa` | [科研数据清洗与处理](https://play.bohrium.com/challenge/challenge-a0e888fa/guide) | `clean_data.py` | 数据字典规则、非填补清洗、单位转换、异常/重复检测、行级 lineage、质量报告一致性 |
| `challenge-c0e1e220` | [统计分析与结果解读](https://play.bohrium.com/challenge/challenge-c0e1e220/guide) | `statcheck.py` | 描述统计、参数/非参数检验、效应量、置信区间、假设诊断、Holm 校正和审慎解释 |
| `challenge-9562cc8d` | [科研数据可视化](https://play.bohrium.com/challenge/challenge-9562cc8d/guide) | `figtool.py` | 图型与编码规范、聚合/误差线、对数轴、SVG 编辑、manifest 逐图元回溯源数据 |
| `agent-6aefb2fd` | [多步骤数据分析 Agent](https://play.bohrium.com/challenge/agent-6aefb2fd/guide) | `analyze.py` | CSV/XLSX/SQLite、多表来源、清洗、统计、图形和报告的多步编排 |
| `challenge-c6011c12` | [G01 系列图素材与风格统一](https://play.bohrium.com/challenge/challenge-c6011c12/guide) | `style_registry.py` | 共享 reference、asset→stage 映射、系列样式注册、节点/方向保留和真实图稿交付流程 |
| `challenge-f2630d48` | [G04 文字修正与中英双语排版](https://play.bohrium.com/challenge/challenge-f2630d48/guide) | `labelcheck.py` | 精确替换计划、目标语言约束、局部图像编辑流程、逐标签与非目标区域审计 |
| `challenge-aa714625` | [S06 规范导出与文件检查](https://play.bohrium.com/challenge/challenge-aa714625/guide) | `export_artwork.py` | 从 `make_figure()` 真实导出 TIFF/PDF/EPS，实测格式、尺寸、DPI、色彩/压缩并生成 `preflight.json` |
| `ppt-c7b80f0d` | [论文转学术 PPT](https://play.bohrium.com/challenge/ppt-c7b80f0d/guide) | `slidetool.py` + `evidence_map.py` | 论文主线重构、页级 claim、论文图表/页码定位、讲稿与页面分离、可编辑演示稿 |
| `ppt-6ad93034` | [学术 PPT 生成与编辑](https://play.bohrium.com/challenge/ppt-6ad93034/guide) | `slidetool.py` + `evidence_map.py` | 局部编辑、图表证据绑定、逐轮 diff、版本记录、回退点和渲染检查 |
| `ppt-710fbc72` | [学术 PPT 模板与格式适配](https://play.bohrium.com/challenge/ppt-710fbc72/guide) | `slidetool.py` + `evidence_map.py` | 真实 master/layout/placeholder 继承、全册一致性、等比图片、溢出和导出审计 |

此前误放入仓库的其他赛事 ID 已从当前 `submissions/` 移除；Git 历史仍保留其代码，不计入北化 10 题。

## 2. 提交包结构

每包含 8–9 个 UTF-8 文本文件：

```text
submissions/<official_challenge_id>/
├── SKILL.md                     # name/description frontmatter + 运行契约 + 标准流程 + 异常处理
├── README.md                    # 接口、输入输出、依赖、适用边界和自查
├── SUBMISSION.md                # 好任务 / 好作品 / 好效果（仅写真实本地验证）
├── GITHUB_URL.txt               # 本仓库真实公开地址
├── examples/minimal_example.md  # 合成输入的最小调用示例
└── scripts/
    ├── <tool>.py                # 题目专用工具，提供 --self-test
    ├── verify_contract.py       # 契约、产物、状态和疑似密钥检查
    └── finalize_result.py       # 初始 partial 回退与最终原子化 result.json 组装
```

PPT 包另有 `evidence_map.py`；清洗和统计包各保留一份自包含 `analyze.py`。每包均可独立复制到 `/app/submission`，不依赖仓库外个人路径。

## 3. 官方运行契约

每个 `SKILL.md` 均要求：

1. 读取 `/input/case.json`、`/input/task.md` 和实际材料，先列出 `output_contract` 字段。
2. 中间文件写 `/app/work`，实际结果和可编辑产物写 `/app/output`。
3. 启动即运行 `finalize_result.py --init`，生成字段完整的 `status=partial` 回退结果。
4. 执行题目专用流程，保留来源定位、规则、日志、版本和不确定性；没有完成的工作不得写成成功。
5. 最终用 `finalize_result.py --bundle` 原子更新 `/app/output/result.json`，保留 `case_id` 和全部原始契约字段。
6. `success` 存在未映射字段时由守卫拒绝；缺失软件、视觉验收或科学依据时使用 `partial` 或 `insufficient_evidence`。

通用骨架：

```bash
python /skills/weekly-skill/scripts/verify_contract.py --print-fields --case /input/case.json
python /skills/weekly-skill/scripts/finalize_result.py \
  --case /input/case.json --out /app/output --init
# 按对应 SKILL.md 完成真实任务
python /skills/weekly-skill/scripts/finalize_result.py \
  --case /input/case.json --out /app/output --bundle /app/work/results_bundle.json
```

S06 使用官方指定位置参数接口：

```bash
python /skills/weekly-skill/scripts/export_artwork.py \
  /input/requirements.json /input/figure_script.py /app/output
```

## 4. 本地验证

安装开发依赖并运行：

```bash
python -m pip install -r requirements-dev.txt
python -B tests/run_all_tests.py
```

若默认 Python 没有 `python-pptx`，可显式指定：

```bash
python -B tests/run_all_tests.py --slides-python "D:\path\to\python.exe"
```

当前 **22/22 检查通过**：

- 10 套回归审计：通用多步数据分析、可视化引擎、PPT 引擎、契约、新数据题、新绘图题、新 PPT 题、真实渲染/色彩/字形预检、模型对照基准框架，以及 1207 个用例的确定性故障压力测试。
- 9 个主脚本自检：`analyze`、`clean_data`、`statcheck`、`figtool`、`style_registry`、`labelcheck`、`export_artwork`、`slidetool`、`verify_contract`。
- 3 个全局检查：10 个官方 ID 与提交资源合规、文档参数与实际 CLI 一致、10 题隔离端到端 Harness。

`tests/harness_smoke.py` 为每题建立独立临时 `input/`、`app/work`、`app/output` 和 `skills/weekly-skill`，真实执行契约初始化、题目主 CLI、bundle 和契约验证；也可单独运行 `python -B tests/harness_smoke.py`。PPT 在 Harness 中不调用外部渲染器，因此按设计保持 `partial`，不会伪造视觉完成。

`tests/model_benchmark.py` 支持用户显式提供基础 Agent 与 Skill Agent 命令，按条件隔离运行 1–3 次并用参考字段或外部 scorer 计分。`python -B tests/model_benchmark.py --help` 查看 schema。CLI 框架自身仍只以 mock/framework_fixture 回归；另行完成的 12 次真实子 Agent 探索性合成对照见 [BENCHMARKS.md](BENCHMARKS.md)，不作为官方成绩或显著提升证据。

新增回归重点包括：

- 清洗：0 与缺失区分、禁止源值填补、单位量纲、真实 key 冲突、重复合并、行级 lineage、报告重算一致。
- 统计：Welch/Student/配对检验、ANOVA、Mann–Whitney、Kruskal–Wallis/Dunn–Holm、Fisher/卡方、重复测量、可复现 bootstrap、效应量与区间、零方差和缺失排除。
- 多步分析：显式配置的多变量 OLS，包含中心化/尺度化稳定求解、标准化系数、调整 $R^2$、VIF、残差诊断和训练折内预处理的确定性 K 折交叉验证。
- G01/G04：实测科学拓扑与全部可见图形几何、系列字体/颜色/线宽和资产哈希；G04 从真实 DOM 核对文字，并由 `verify` 重新驱动安全 headless 浏览器测量当前 SVG，手工测量 JSON 不能覆盖新测量。
- S06：真实 TIFF/PDF/EPS 导出与实测，PDF 首页真实渲染、空白图拒绝、RGB/CMYK 内容流检测、字体 cmap 字形覆盖及工具缺失时的诚实失败。
- PPT：原生 chart 的 externalData、sheet/range、缓存点数及 workbook 逐格一致性；真实渲染后生成联系表并检查空白页、边缘墨迹和陈旧渲染；论文来源按页核对引文和数字，未证明的语义蕴含保持未验证。

全部测试均为合成输入。测试通过不代表正式案例科学结论、图像视觉质量或平台对照得分。G01/G04 的实际生图、PPT 的外部渲染和 S06 的外部印前软件兼容性必须在有相应工具的环境中另行验收。

## 5. 提交资源合规

`tests/validate_submissions.py` 固定校验上述 10 个 ID，缺失或出现额外目录都会失败。当前结果：

- **10/10 包通过，85 个文本文件，总计约 1495 KiB**。
- 单包 8–9 个文件；单文件低于 500 KB、单包低于 2 MB。
- 无二进制、符号链接、缓存、占位符或疑似凭据。
- `SKILL.md` frontmatter、`README.md`、`SUBMISSION.md`、最小示例和必需主脚本齐全。
- 所有脚本 `--help` 返回 0；10 份共享契约助手逐字节一致。

正式提交时只选择对应 `submissions/<challenge_id>/`，不要把整个仓库、测试输入或演示产物作为 Skill 包上传。每包根目录的 `GITHUB_URL.txt` 均指向上述真实公开仓库。

## 6. 目录地图

```text
bohrium/buct-p2/
├── submissions/              # 官网 10 个 challenge 的独立提交包
├── tests/                    # 合成回归、CLI/契约/资源检查、演示输入生成
├── demo_outputs/             # 早期通用引擎的合成端到端演示，不是正式答案
├── requirements-dev.txt      # 本地测试依赖
├── .github/workflows/        # 推送后运行的合成测试 CI
└── README.md
```

比赛提交仍需单独授权和操作；本仓库不会自动向比赛平台提交。
