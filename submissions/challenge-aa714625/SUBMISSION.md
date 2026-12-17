# SUBMISSION — S06 规范导出与文件检查

## 好任务

“脚本跑过且有文件”不等于可交付科研图：扩展名可能与内容不符，像素/DPI 可能推不出要求物理尺寸，PDF 可能缺 EOF 或字体嵌入标记，EPS 也可能不接受透明要求。本题要求从真实 `make_figure()` 导出，并把每项要求的实测值、失败和未执行检查透明呈现。

## 好作品

`export_artwork.py` 提供精确三位置参数接口，importlib 加载真实脚本并 `fig.savefig`。TIFF 由 Pillow 编码和实测；PDF/EPS 检查结构、物理尺寸、实际字体声明与矢量色彩空间，色彩不符时仅接受 Ghostscript 转换后复测合格的文件。可用 pdftoppm/Ghostscript 真实渲染并检查可读、非空白和边缘，用 fontTools 对 Figure 实际文字核对请求字体 cmap。工具缺失进入未执行项，强制要求时失败。每项含 required/measured/pass，失败仍写 preflight 并非零退出；视觉、LibreOffice 和 Acrobat 检查不伪造。

## 好效果

本地 `python -B export_artwork.py --self-test` 已用动态合成 `make_figure()` 真实通过 TIFF、PDF、EPS，并验证失败配置仍写 preflight。`python -B tests/audit_buct_figures.py` 现共 22 项测试；另增 `python -B tests/audit_export_render.py` 7 项，覆盖 pdftoppm 真实首页渲染、空白图拒绝、PDF RGB 实测、字体流/文本字符串颜色误报排除、无转换器时 CMYK 失败、缺渲染器且 `require_render` 失败、普通 `ax.text()` 缺中文字形及旧 CLI 回归。本机这 7 项均实际执行、无 skip。仍未调用 LibreOffice 或 Acrobat，未做正式图稿视觉/期刊验收，未预填平台对照分数。
