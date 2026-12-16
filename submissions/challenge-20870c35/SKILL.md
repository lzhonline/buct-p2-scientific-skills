---
name: evidence-mapped-academic-slides
description: 学术汇报内容组织（学术 PPT 方向，Harbor Skill-Authoring）。当任务要求把论文/研究材料组织成结构清楚、证据可追溯、可编辑且符合模板的学术汇报 PPT（含讲稿备注与问答备答）时使用。提供 scripts/slidetool.py：模板/起稿检查、按模板生成或原位改编 PPTX、页级证据映射与讲稿查重、LibreOffice 渲染预览。
---

# 循证学术汇报 PPT Skill

目标不是"把论文压成幻灯片"，而是交付一份**能直接上台**的汇报：每一页只有一个主张，主张能在源材料里找到位置（页级证据映射），叙事顺序服从指定听众与时长，讲稿备注不重复页面文字，模板/母版保持可编辑，并被渲染检查过。

## 运行环境（Harbor 契约）

- Skill 安装于 `/skills/weekly-skill`；输入为 `/input/case.json`、`/input/task.md` 及 `/input` 下的论文/材料、模板 `.pptx`（可能还有起始稿）。
- 工作目录 `/app/work`；最终产物写 `/app/output`（含 `result.json`，保留 `case_id` 与全部 `output_contract` 字段、`status`、`sources`、`uncertainty`、`change_records`）。
- 预算：64 次模型请求 / 900 秒 / 每回复 16384 tokens；先保存诚实中间产物再增量完善。
- 提交资源：≤50 个 UTF-8 文本文件、单文件 ≤500 KB、总量 ≤2 MB、无符号链接。**提交包只放 Skill 文本；运行时产物（.pptx/.pdf/.png）放 `/app/output`，二进制的 `.pptx` 不得放进提交包。**

## 标准流程

1. **读题、读模板、读材料**
   ```bash
   cat /input/task.md; cat /input/case.json
   python /skills/weekly-skill/scripts/verify_contract.py --print-fields --case /input/case.json
   python /skills/weekly-skill/scripts/finalize_result.py --case /input/case.json --out /app/output --init
   python /skills/weekly-skill/scripts/slidetool.py inspect --pptx /input/<template>.pptx
   ```
   记下：听众、时长、页数上限、模板 layout 名称与占位符、是否给定起始稿（需在其上改编）、必引用的论文图表、不确定/缺失项。

2. **写 `/app/work/plan.json`**（结构见 README）：
   - `meta`：`title`、`audience`、`duration_min`、`slide_count`（= `slides` 数量）；
   - `slides[]`：每页 `type`（`title`/`content`/`closing`）、`layout`（模板中的名称）、`title`（结论式，一句话）、`bullets`（每条 ≤ ~20 字，层级 `level`）、`claim`（页级主张）、`evidence[]`（`source` + `locator`，如 `p.4 Fig.2`）、`figure`（路径+图注，可选）、`notes`（**口语化讲稿，不要复述页面文字**）；
   - `qa[]`：预判问题的 `question`、`answer`、`evidence`（将生成隐藏备答页）。
   页数与时长匹配：一般 1 页 / 1–2 分钟；每页取舍都要能回答"为什么这页必须在、为什么这页可以砍"。

3. **生成或改编 PPTX**（模板母版/主题保持可编辑）
   ```bash
   # 从模板新建（保留模板 layouts）
   python /skills/weekly-skill/scripts/slidetool.py build --plan /app/work/plan.json \
     --template /input/<template>.pptx --out /app/output/deck.pptx
   # 若 task.md 给了起始稿，需在其上改编（保留原图形/图片，只替换文字与备注）
   python /skills/weekly-skill/scripts/slidetool.py adapt --start /input/<start>.pptx \
     --plan /app/work/plan.json --out /app/output/deck.pptx
   ```

4. **审计**（必填受众/时长/页数、标题/正文/讲稿与计划一致、单页主张、备注不复读、证据定位实际可见、指定图片哈希、隐藏备答数、节奏、静态溢出风险）
   ```bash
   python /skills/weekly-skill/scripts/slidetool.py audit --pptx /app/output/deck.pptx \
     --plan /app/work/plan.json --out /app/output/audit.json
   ```
   退出码 0 才表示无 error；警告（如备注与页面文字 Jaccard ≥ 0.55、静态估算可能溢出）应修改 `plan.json` 后重跑或渲染复核。静态检查不能测量 PowerPoint/LibreOffice 的真实排版，不能代替视觉验收。

5. **渲染检查**（需要 LibreOffice + pdftoppm；不可用时如实标注）
   ```bash
   python /skills/weekly-skill/scripts/slidetool.py render --pptx /app/output/deck.pptx --outdir /app/output/previews --dpi 110
   ```
   若 `render` 返回非 0：在 `uncertainty` 中写明"未渲染预览，需在具备 LibreOffice 的环境复核"。不要伪造预览文件。

6. **组装 `result.json` 并复核**：写 `/app/work/results_bundle.json`（见 README），再执行：
   ```bash
   python /skills/weekly-skill/scripts/finalize_result.py --case /input/case.json --out /app/output --bundle /app/work/results_bundle.json
   ```
   之后清理 `__pycache__`，确认 `/app/output` 中无凭据。

## 脚本参考

```text
slidetool.py
  inspect --pptx FILE [--out JSON]
  build   --plan JSON --template PPTX --out PPTX [--keep-template-slides]
  adapt   --start PPTX --plan JSON --out PPTX
  audit   --pptx PPTX --plan JSON [--out JSON]
  render  --pptx PPTX --outdir DIR [--dpi 110]
  --self-test
verify_contract.py --case FILE --result FILE [--out-dir DIR] | --print-fields --case FILE | --self-test
finalize_result.py --case FILE --out DIR (--bundle JSON | --init) [--check-only]
```

## 内容组织要点

- **页级证据**：每页 `evidence[].locator` 必须指向真实来源（图号/页/表/章节）；找不到依据的表述不要写成事实，改为 `uncertainty` 条目或删除。
- **讲稿不复读**：`notes` 写"这页要让听众记住什么、承接下一页、哪里要停顿/指向图表"；审计用 Jaccard ≥ 0.55 提示复读。
- **结论强度**：与源材料一致；"直接可读 / 推断 / 无法确定"不要混写。
- **版式**：标题占位符 + 正文占位符 + 图片自动等比缩放；指定 layout 按名称精确匹配，缺失时报错而非暗中换版。正文与图片同页时分为左右栏，避免覆盖；正文过多时精简条目而非缩字号到看不清；模板自带的配色/字体/母版不被覆盖。
- **备答页**：`qa` 生成的页面设为隐藏（`show="0"`），不占正式页数，可用作答辩备用页。

## 异常与边界

| 情况 | 行为 |
|---|---|
| 模板缺失或无法打开 | `build` 报错退出，不造模板；在 `result.json` 标 `failed`/`partial` |
| 起始稿不可用但给了模板 | 退回 `build`（记录 change record） |
| 论文缺图 / 图分辨率不足 | 文字描述 + `uncertainty` 标注，不用生成图冒充原图 |
| 模板与内容冲突 | 以模板版式为准精简内容；冲突记入 `change_records` |
| 无 LibreOffice | `render` 返回 2 并列出尝试；`result.json` 的 `uncertainty` 说明未渲染 |
| 字体缺失 | 记录字体回退；建议用模板/系统字体，中文用可用 CJK 字体 |

## 自检

```bash
python /skills/weekly-skill/scripts/slidetool.py --self-test
python /skills/weekly-skill/scripts/verify_contract.py --self-test
```
