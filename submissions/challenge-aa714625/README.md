# S06 科研图规范导出与文件检查 Skill

提交包：`challenge-aa714625`。用真实 matplotlib Figure 导出 TIFF/PDF/EPS，并把可测文件属性与未执行检查分开报告。

## 文件与依赖

```text
challenge-aa714625/
├── SKILL.md / README.md / SUBMISSION.md
├── examples/minimal_example.md
└── scripts/
    ├── export_artwork.py
    ├── verify_contract.py
    └── finalize_result.py
```

必需：Python ≥3.9、matplotlib、Pillow。可选增强：`pdftoppm` 或 Ghostscript 用于 PDF/EPS 真实渲染，Ghostscript 用于矢量色彩转换，fontTools 用于请求字体 cmap 字形覆盖检查。工具缺失会进入 `unexecuted_checks`；对应 `require_*` 为 true 时失败。无网络、无密钥、无 LibreOffice/Acrobat 依赖，也不声称使用它们验证。包内仅文本，无预制正式图稿。

## 精确接口

```bash
python scripts/export_artwork.py <要求.json> <作图脚本.py> <输出目录>
python scripts/export_artwork.py --self-test
```

作图脚本：

```python
import matplotlib.pyplot as plt

def make_figure():
    fig, ax = plt.subplots()
    ax.plot([0, 1], [0, 1])
    return fig
```

通过真实路径 importlib 加载；缺文件、缺 `make_figure()` 或返回非 Figure 都失败。输出目录收到指定图稿和 `preflight.json`。失败仍尽量写 preflight，退出码非零；成功且所有 required checks 通过才退出 0。

## 要求字段与合理别名

| 语义 | 主字段 | 兼容形式 |
|---|---|---|
| 文件名 | `file_name` | `filename`、`output_file`、`name`；仅安全 basename |
| 格式 | `format` | `file_format`、`output_format`；`tiff/tif/pdf/eps` |
| 尺寸 | `figsize` | `[宽,高]` 英寸；或 `size=[宽,高]`；或 `width`+`height`+`units` |
| 尺寸对象 | `size` | `{width,height,units}`；单位 in/mm/cm/pt |
| 显式尺寸 | `width_in/height_in` | 另有 `_mm`、`_cm` 成对字段 |
| 分辨率 | `dpi` | `resolution`、`resolution_dpi` |
| 色彩 | `color_mode` | `colour_mode`、`mode`；RGB/RGBA/CMYK/L/1 及 grayscale 等 |
| TIFF 压缩 | `compression` | `tiff_compression`；none/lzw/deflate/packbits 等 |
| 字体 | `font` | 字符串 family，或 `{family,size,embed}`；另有 `font_family/font_size` |
| 字体嵌入 | `require_embedded_fonts` | `embed_fonts`、`font.embed` |
| 透明 | `transparent` | `transparency`；EPS 的 true 明确失败 |
| 线宽 | `line_width` | `line_width_pt`、`linewidth` |
| 最大字节 | `max_bytes` | `max_file_size_bytes`、`max_size_bytes`、`maximum_bytes` |
| 强制真实渲染 | `require_render` | `render_required`；默认 false，正式交付建议 true |
| 边缘墨水上限 | `max_edge_ink_fraction` | 0–1；未设置时只报告，不据此拒绝 |
| 强制字形覆盖 | `require_glyph_coverage` | `glyph_coverage_required`；需可解析请求字体及 fontTools |

`export`、`output`、`figure`、`requirements` 下的一层同名字段也可读取。文件名无扩展名时按格式补全，扩展名与格式冲突时失败。DPI 默认 300，尺寸无默认值；未声明的配置不会伪造任务要求。

## 实测与边界

- TIFF 用 Pillow 读取最终文件的 format/mode/pixels/dpi/compression，并计算 `physical_inches = pixels / dpi`；像素取整采用容差。Pillow 重编码确保所声明压缩与色彩模式真实落盘。
- 导出前用 `fallback_to_default=False` 验证请求字体真实可用，不存在时失败，不能静默换成默认字体。
- PDF 检查 `%PDF-`、`%%EOF`、MediaBox 和物理尺寸；扫描 FontFile 嵌入标记，并核对实际 BaseFont 与请求 family（子集前缀归一化）。EPS 同样核对实际字体声明。显式要求嵌入但无标记为 false，未要求且未知可为 null 并附说明。
- PDF/EPS 从实际资源标记与绘图内容流测量 RGB/CMYK/Gray/ICC 等色彩空间；RGB 或 CMYK 中允许灰度文字，但目标主色彩空间必须存在且不得混入竞争主空间。若已测色彩不符，Ghostscript 可用时通过 pdfwrite/eps2write 做矢量转换，仅在新文件复测通过后替换；不可用或转换失败则原文件保留且检查失败，不能只改标签。
- TIFF 由 Pillow 实际打开；PDF 优先用 `pdftoppm` 渲染首页，EPS 用 Ghostscript。渲染执行时检查返回码、PNG 可读、非空白、内容包围盒和最外圈像素墨水比例。`max_edge_ink_fraction` 未设置时边缘指标仅供参考；`require_render=true` 且无可用工具时明确失败。
- 请求字体且 fontTools 可用时，通过 `figure.findobj(Text)` 收集标题、轴标签、刻度、普通 `ax.text()`、注释、图例和表格等全部 Text artist，逐字符核对字体 cmap；缺字形为 required failure。fontTools 不可用则列为未执行，`require_glyph_coverage=true` 时失败。
- EPS 检查 EPSF 头、BoundingBox/HiResBoundingBox、EOF 和尺寸；透明与 EPS 不兼容。透明 TIFF 若同时要求非 RGBA 模式也会明确失败。
- `max_bytes` 按最终文件真实字节数检查。所有 check 均含 `required/measured/pass`，顶层 `all_pass` 不由文字描述替代。

`unexecuted_checks` 明确列出视觉、LibreOffice、Acrobat 未执行。物理文件合规不等于视觉、科学或出版验收通过；Agent 必须另看真实图稿。

## 统一结果契约

使用 `/input`、`/app/work`、`/app/output`。尽早 `finalize_result.py --init`，最终 bundle 包含真实图稿、配置、preflight、来源、错误/不确定性、变更与完整 `output_contract` 映射，再 `--bundle` 并用 `verify_contract.py` 检查。

开发回归：`python -B tests/audit_buct_figures.py` 与 `python -B tests/audit_export_render.py`。使用合成输入测试真实三格式、别名、尺寸、失败配置、大小限制、精确 CLI、PDF 真实渲染、空白图拒绝、RGB/CMYK 测量和字体字形覆盖；可选工具缺失的测试会明确 skip，不声称已执行。
