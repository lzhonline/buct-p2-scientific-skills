# 最小示例（合成作图，非正式案例答案）

## 1. 准备真实输入与回退结果

`/input/case.json` 含 `case_id="synthetic-export-demo"` 以及要求 `artwork`、`validation` 的 `output_contract`。先执行：

```bash
python /skills/weekly-skill/scripts/finalize_result.py --case /input/case.json --out /app/output --init
```

将真实源脚本复制为 `/app/work/figure_script.py`。以下仅是合成接口示例：

```python
import matplotlib.pyplot as plt

def make_figure():
    fig, ax = plt.subplots(figsize=(2.0, 1.5))
    ax.plot([0, 1, 2], [0, 1, 0], color="#2255AA")
    ax.set_xlabel("x (a.u.)")
    return fig
```

根据任务要求写 `/app/work/export_requirements.json`：

```json
{
  "file_name": "synthetic.tiff",
  "format": "tiff",
  "width": 50.8,
  "height": 38.1,
  "units": "mm",
  "dpi": 120,
  "color_mode": "RGB",
  "compression": "lzw",
  "font": {"family": "DejaVu Sans", "size": 8},
  "line_width": 0.8,
  "transparent": false,
  "max_bytes": 2000000,
  "require_render": true,
  "require_glyph_coverage": true
}
```

## 2. 精确导出命令

```bash
python /skills/weekly-skill/scripts/export_artwork.py \
  /app/work/export_requirements.json \
  /app/work/figure_script.py \
  /app/output
```

真实成功后存在 `/app/output/synthetic.tiff` 和 `/app/output/preflight.json`。本例 2×1.5 英寸、120 DPI 应对应约 240×180 像素；以 preflight 的实际测量为准。`all_pass` 只有在导出、TIFF 格式、RGB、物理尺寸、DPI、LZW 和最大字节检查均真实通过时才为 true。

若把格式改为 `eps` 且 `transparent=true`，工具会明确失败、写 `preflight.json` 并非零退出，不会假称透明 EPS 合规。

## 3. 视觉核对与最终 bundle

Agent 另行打开真实 TIFF，检查文字、线宽、裁切和科学内容。随后将实际要求配置复制到 `/app/output/export_requirements.json`，在 `/app/work/results_bundle.json` 填：

```json
{
  "status": "success",
  "results": {
    "artwork": {"file": "synthetic.tiff", "format": "tiff", "all_pass": true},
    "validation": {"preflight": "preflight.json", "visual_review": "agent checked"}
  },
  "sources": [{"file": "figure_script.py", "locator": "/input/figure_script.py"}],
  "uncertainty": ["LibreOffice/Acrobat 未执行；外部软件兼容性未知。"],
  "change_records": [{"action": "export", "detail": "真实 savefig 与 Pillow 重编码/实测"}],
  "artifacts": ["synthetic.tiff", "preflight.json", "export_requirements.json"],
  "overrides": {
    "artwork": {"file": "synthetic.tiff", "format": "tiff"},
    "validation": {"all_pass": true, "visual_review": "agent checked"}
  }
}
```

最后运行：

```bash
python /skills/weekly-skill/scripts/finalize_result.py --case /input/case.json \
  --out /app/output --bundle /app/work/results_bundle.json
python /skills/weekly-skill/scripts/verify_contract.py --case /input/case.json \
  --result /app/output/result.json --out-dir /app/output
```

示例 bundle 仅说明字段连接，不能代替实际运行。若未导出或未视觉核对，状态应为 `partial`/`failed` 并如实记录，不得复制示例成功声明。
