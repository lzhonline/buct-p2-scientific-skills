---
name: publication-artwork-export-preflight
description: S06 科研图规范导出与文件检查。精确支持 export_artwork.py 要求.json 作图脚本.py 输出目录，真实 savefig TIFF/PDF/EPS；实测格式、尺寸、字体身份、矢量色彩空间，可用 pdftoppm/Ghostscript 真实渲染并检查空白/边缘，用 fontTools 检查字形覆盖；失败仍写 preflight.json 并非零退出，不声称未执行的视觉或外部软件验证。
---

# S06 规范导出与文件检查

把提供 `make_figure()` 的 matplotlib 作图脚本按任务要求导出为 TIFF/PDF/EPS，并生成机器可读 `preflight.json`。本工具只声称实际完成的文件与格式检查；科学内容、美学、期刊接受和外部软件兼容性仍需另行验证。

## 环境与交付契约

- `/input/case.json`、`/input/task.md` 和源作图脚本为输入；`/app/work` 放工作副本、要求 JSON 与中间结果；`/app/output` 只放最终图稿、`preflight.json`、必要的真实配置副本和 `result.json`。
- 输入作图脚本必须在真实路径提供可调用的 `make_figure()`，返回 `matplotlib.figure.Figure`。工具用 `importlib.util.spec_from_file_location` 加载该路径，不执行内置替代图，不伪造输出。
- 所有最终来源、配置、导出错误和未执行检查进入结果。完整原始 `output_contract` 不得裁剪，密钥不得进入任何产物。

## 标准流程

### 1. 先读要求并初始化回退结果

```bash
python /skills/weekly-skill/scripts/verify_contract.py --print-fields --case /input/case.json
python /skills/weekly-skill/scripts/finalize_result.py --case /input/case.json --out /app/output --init
```

从 case/task 准确填写 `/app/work/export_requirements.json`。不要猜测期刊尺寸、色彩或压缩；缺失且非工具默认可决定的字段应在不确定性中说明。

### 2. 精确三参数导出

```bash
python /skills/weekly-skill/scripts/export_artwork.py \
  /app/work/export_requirements.json \
  /app/work/figure_script.py \
  /app/output
```

等价单行形式为 `export_artwork.py <要求.json> <作图脚本.py> <输出目录>`。工具设置字体、PDF/PS fonttype、DPI、线宽等 rcParams，强制 Figure 物理尺寸并真实 `fig.savefig`。请求字体先用 `fallback_to_default=False` 验证，找不到直接失败；PDF/EPS 还核对实际字体声明与请求 family。输出文件名只能是安全 basename，不允许绝对路径、分隔符或逃逸；扩展名必须与格式匹配。

TIFF 先由 matplotlib 渲染到临时文件，再由 Pillow 显式编码为目标 mode/DPI/compression，最后打开最终文件实测；CMYK 转换不包含 ICC 打样承诺。EPS 请求 `transparent=true` 会在导出前明确失败。若 matplotlib EPS 末尾只有 `showpage`，工具补标准 `%%EOF` 注释，不改绘图算子或 BoundingBox。

### 3. 阅读 preflight，而非只看退出码

固定输出 `/app/output/preflight.json`。每项 `checks` 都有 `required`、`measured`、`pass`，顶层为 `all_pass`：

- **TIFF**：Pillow 实测 `format`、mode、像素、DPI、compression；由 pixels/DPI 计算物理英寸并与要求尺寸比较；检查最大字节数。
- **PDF**：检查真实 `%PDF-` 头、末尾 `%%EOF`、可解析 MediaBox 的物理尺寸；扫描 `/FontFile`、`/FontFile2`、`/FontFile3` 嵌入标记，并核对实际 BaseFont 是否匹配请求 family。标记扫描不是完整字体审计。显式要求嵌入而未见标记时失败；未要求且无法测量时 `pass=null` 并解释。
- **EPS**：检查 `%!PS-Adobe`/EPSF 头、`%%BoundingBox` 或 `%%HiResBoundingBox`、尺寸和 `%%EOF`；透明要求明确不兼容。
- 所有格式：检查真实非空导出与可选 `max_bytes`。`max_edge_ink_fraction` 可设置最外圈墨水上限，未设置时该指标仅供参考。要求的检查未知/不可测不能写成通过。
- **PDF/EPS 色彩与渲染**：从资源标记和真实绘图内容流测量 DeviceRGB/DeviceCMYK/DeviceGray/ICC；目标主空间必须存在，RGB/CMYK 中允许灰度文字。色彩不符时只有 Ghostscript 矢量转换且复测成功才接受，否则失败。PDF 可用 `pdftoppm`、EPS 可用 Ghostscript 真实渲染，检查可读、非空白和内容边缘；工具未执行时记录 `unexecuted_checks`，`require_render=true` 时失败。
- **字形覆盖**：请求字体且 fontTools 可用时，对 Figure 实际标题、轴文字、刻度和文本逐字符核对 cmap；缺字形失败。`require_glyph_coverage=true` 时工具或字体不可解析也失败。

`errors` 记录真实异常类型、消息和 traceback。即使配置错误、加载失败、保存失败或检查失败，也尽量写 `preflight.json`，CLI 退出非零。`unexecuted_checks` 始终明确视觉检查未执行，LibreOffice 与 Acrobat 未调用、未验证；这些项目不会伪装成 pass。

### 4. Agent 视觉复核与最终 bundle

`all_pass=true` 后仍须打开真实导出图，核对尺寸方向、文字、线宽、裁切、透明背景、色彩和科学内容；若未做，结果中明确写“视觉检查未执行”。外部软件检查只有实际运行并有记录才可另行报告，本脚本从不声称 LibreOffice/Acrobat 验证。

`/app/work/results_bundle.json` 示例：

```json
{
  "status": "success",
  "results": {
    "artwork": {"file": "figure.tiff", "format": "tiff", "all_pass": true},
    "validation": {"preflight": "preflight.json", "visual_review": "agent checked"}
  },
  "sources": [
    {"file": "case.json", "locator": "/input/case.json"},
    {"file": "真实作图脚本.py", "locator": "/input/真实作图脚本.py"}
  ],
  "uncertainty": ["未调用 LibreOffice/Acrobat；兼容性未由外部软件验证。"],
  "change_records": [{"action": "export", "detail": "真实 make_figure + savefig + Pillow 实测"}],
  "artifacts": ["figure.tiff", "preflight.json", "export_requirements.json"],
  "overrides": {"案例实际字段": "来自真实 preflight 和图稿"}
}
```

将实际使用的配置复制到 `/app/output/export_requirements.json`，最后：

```bash
python /skills/weekly-skill/scripts/finalize_result.py --case /input/case.json \
  --out /app/output --bundle /app/work/results_bundle.json
python /skills/weekly-skill/scripts/verify_contract.py --case /input/case.json \
  --result /app/output/result.json --out-dir /app/output
```

任一要求失败时用 `partial` 或 `failed`，在 `uncertainty` 指明失败项；不能删除失败检查来换取成功。清理缓存和临时文件。

## 自检

```bash
python -B /skills/weekly-skill/scripts/export_artwork.py --self-test
python -B /skills/weekly-skill/scripts/verify_contract.py --self-test
```

自检动态创建合成 `make_figure()`，真实导出并检查 TIFF、PDF、EPS，再验证 EPS 透明失败配置仍写 preflight。临时图稿不进入提交包。
