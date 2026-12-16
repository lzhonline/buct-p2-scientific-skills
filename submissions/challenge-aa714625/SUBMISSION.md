# SUBMISSION — S06 规范导出与文件检查

## 好任务

“脚本跑过且有文件”不等于可交付科研图：扩展名可能与内容不符，像素/DPI 可能推不出要求物理尺寸，PDF 可能缺 EOF 或字体嵌入标记，EPS 也可能不接受透明要求。本题要求从真实 `make_figure()` 导出，并把每项要求的实测值、失败和未执行检查透明呈现。

## 好作品

`export_artwork.py` 提供精确三位置参数接口，importlib 加载真实脚本，设置 rcParams 并调用 `fig.savefig`。它限制安全文件名，支持 TIFF/PDF/EPS 与尺寸、DPI、色彩、压缩、字体、透明、线宽、最大字节配置及合理别名。TIFF 由 Pillow 最终编码并实测 format/mode/pixels/dpi/compression/物理尺寸；PDF 检查头、EOF、MediaBox 与字体标记；EPS 检查头、BoundingBox、EOF、尺寸并拒绝透明。每项含 required/measured/pass，顶层 all_pass；失败仍写 preflight 并非零退出。视觉、LibreOffice 和 Acrobat 检查明确标为未执行。

## 好效果

本地 `python -B export_artwork.py --self-test` 已用动态合成 `make_figure()` 真实通过 TIFF、PDF、EPS 三条路径，验证尺寸/格式，并检出 `transparent=true` 的 EPS 失败配置且写出 preflight。独立 `python -B tests/audit_buct_figures.py` 共 7 项测试通过；本包还覆盖 tif/grayscale/deflate 和 mm 等别名、PDF 字体标记与请求字体身份、不存在字体拒绝、精确 CLI、路径逃逸、最大字节失败及非 Figure 返回。未调用 LibreOffice 或 Acrobat，未做正式图稿视觉/期刊验收，未预填平台对照分数。
