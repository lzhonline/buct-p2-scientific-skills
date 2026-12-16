#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Create SYNTHETIC demo cases that mimic the Harbor runtime layout (/input, case.json, task.md).
Nothing here is a formal case or an answer; all data are made up for local smoke tests.
Run with the runtime Python that has python-pptx + Pillow (e.g. DSH bundled python).
"""
import csv
import json
import os
import random
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
CASES = os.path.join(ROOT, "demo_cases")


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def wjson(path, obj):
    write(path, json.dumps(obj, ensure_ascii=False, indent=2) + "\n")


# --------------------------------------------------------------------- 1. data analysis
def make_data_analysis():
    d = os.path.join(CASES, "data_analysis", "input")
    os.makedirs(d, exist_ok=True)
    rng = random.Random(11)
    rows = [["id", "mix", "water_kg", "strength_mpa"]]
    for i in range(1, 46):
        mix = ["A", "B", "C"][i % 3]
        water = round(rng.gauss(175, 8), 1)
        strength = 20 + {"A": 0, "B": 5, "C": 9}[mix] + 0.8 * (water - 170) + rng.gauss(0, 1.5)
        w = "" if i in (7, 19, 33) else water
        rows.append([i, mix, w, round(strength, 2)])
    rows.append(rows[1])            # exact duplicate
    rows.append([46, "C", 160.0, 120.0])  # make one outlier
    with open(os.path.join(d, "concrete_demo.csv"), "w", encoding="utf-8", newline="") as f:
        csv.writer(f).writerows(rows)
    wjson(os.path.join(d, "case.json"), {
        "case_id": "demo-data-001", "title": "Synthetic concrete-like mix demo",
        "output_contract": {"fields": {
            "summary": {"type": "string"}, "n_rows": {"type": "integer"},
            "group_tests": {"type": "array"}, "correlations": {"type": "array"},
            "figures": {"type": "array"}, "report": {"type": "string"}}}})
    write(os.path.join(d, "task.md"),
          "# 合成演示任务（非正式案例）\n\n比较 A/B/C 三种配比的 strength_mpa 是否有差异；报告 water_kg 与 strength_mpa 的相关与简单回归；给出清洗记录与图表。\n")


# --------------------------------------------------------------------- 2. figures
def make_figures():
    d = os.path.join(CASES, "figures", "input")
    os.makedirs(d, exist_ok=True)
    rng = random.Random(3)
    groups = [("0 mg", 10.0), ("10 mg", 15.0), ("50 mg", 21.0)]
    with open(os.path.join(d, "dose_response.csv"), "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["dose", "replicate", "response_au"])
        for g, base in groups:
            for r in range(1, 5):
                w.writerow([g, r, round(base + rng.gauss(0, 1.2), 2)])
    wjson(os.path.join(d, "case.json"), {
        "case_id": "demo-fig-001", "title": "Synthetic dose-response figure demo",
        "output_contract": {"fields": {"summary": {"type": "string"}, "figures": {"type": "array"},
                                       "validation": {"type": "object"}}}})
    write(os.path.join(d, "task.md"),
          "# 合成演示任务（非正式案例）\n\n从 dose_response.csv 生成一张按 dose 分组的响应柱状图（均值 ± SD），交付可编辑 SVG、PNG、PDF 与源数据映射；再把标题改为 “Demo: edited dose-response title”，并把 y 轴单位标注改为 “Response (a.u., edited)”。\n")
    wjson(os.path.join(ROOT, "demo_cases", "figures", "spec.json"), {
        "name": "demo_dose_bar", "chart": "bar", "title": "Demo: dose-response (mean ± SD)",
        "x": {"column": "dose", "label": "Dose"}, "y": [{"column": "response_au", "label": "Response", "unit": "a.u."}],
        "error": "sd", "formats": "svg,png,pdf", "style": {"font_size": 10}})
    wjson(os.path.join(ROOT, "demo_cases", "figures", "ops.json"), [
        {"op": "set_text", "match": "Demo: dose-response (mean ± SD)", "replace": "Demo: edited dose-response title"},
        {"op": "replace_text_all", "from": "Response (a.u.)", "to": "Response (a.u., edited)"}])


# --------------------------------------------------------------------- 3. chart parsing (PIL-drawn)
def make_chart_parsing():
    from PIL import Image, ImageDraw, ImageFont
    d = os.path.join(CASES, "chart_parsing", "input")
    os.makedirs(d, exist_ok=True)
    W, H = 800, 620
    x0, y0, x1, y1 = 110, 70, 720, 520   # plot box: left, top, right, bottom (pixels)
    im = Image.new("RGB", (W, H), "white")
    dr = ImageDraw.Draw(im)
    try:
        font = ImageFont.truetype("arial.ttf", 16)
        small = ImageFont.truetype("arial.ttf", 13)
    except Exception:
        font = ImageFont.load_default(); small = font
    # axes frame
    dr.rectangle([x0, y0, x1, y1], outline=(20, 20, 20), width=2)
    # ticks and labels: x 0..10 step 1 ; y 0..20 step 5
    def xpix(v): return x0 + (v / 10.0) * (x1 - x0)
    def ypix(v): return y1 - (v / 20.0) * (y1 - y0)
    for v in range(0, 11):
        px = xpix(v)
        dr.line([px, y1, px, y1 + 6], fill=(20, 20, 20), width=1)
        dr.text((px - 4, y1 + 9), str(v), fill=(20, 20, 20), font=small)
    for v in range(0, 21, 5):
        py = ypix(v)
        dr.line([x0 - 6, py, x0, py], fill=(20, 20, 20), width=1)
        dr.text((x0 - 34, py - 8), str(v), fill=(20, 20, 20), font=small)
    dr.text((x0 + 240, y1 + 36), "Time (h)", fill=(20, 20, 20), font=font)
    dr.text((18, y0 - 2), "Signal", fill=(20, 20, 20), font=font)
    # series: y = 1.5 x + 2, x = 0..10
    pts = [(xpix(x), ypix(1.5 * x + 2.0)) for x in range(0, 11)]
    dr.line(pts, fill=(31, 119, 180), width=3)
    for p in pts:
        dr.ellipse([p[0] - 3, p[1] - 3, p[0] + 3, p[1] + 3], fill=(31, 119, 180))
    im.save(os.path.join(d, "demo_line.png"))
    with open(os.path.join(d, "demo_table.csv"), "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f); w.writerow(["time_h", "signal_mv"])
        for x in range(0, 11):
            w.writerow([x, 1.5 * x + 2.0])
    wjson(os.path.join(d, "case.json"), {
        "case_id": "demo-chart-001",
        "output_contract": {"fields": {"summary": {"type": "string"}, "series": {"type": "array"},
                                       "crosscheck": {"type": "object"}}}})
    write(os.path.join(d, "task.md"),
          "# 合成演示任务（非正式案例）\n\n读取 demo_line.png 中 Time (h) vs Signal 的折线，提取 x=0..10 的数值并与 demo_table.csv 核对。坐标轴为线性；y 轴显示 0..20。\n")
    wjson(os.path.join(ROOT, "demo_cases", "chart_parsing", "calib_spec.json"), {
        "image": os.path.join(d, "demo_line.png"), "plot_box": [x0, y0, x1, y1],
        "x": {"scale": "linear", "label": "Time", "unit": "h",
              "refs": [{"pix": x0, "value": 0}, {"pix": x1, "value": 10}]},
        "y": {"scale": "linear", "label": "Signal", "unit": "mV",
              "refs": [{"pix": y1, "value": 0}, {"pix": y0, "value": 20}]}})
    wjson(os.path.join(ROOT, "demo_cases", "chart_parsing", "series.json"), {
        "mode": "line",
        "series": [{"name": "demo", "color": "#1f77b4", "tol": 70, "target_x": list(range(0, 11))}]})


# --------------------------------------------------------------------- 4. formula
def make_formula():
    d = os.path.join(CASES, "formula", "input")
    write(os.path.join(d, "artifacts", "source-formulas.xml"), """<?xml version="1.0" encoding="UTF-8"?>
<article xmlns:m="http://www.w3.org/1998/Math/MathML">
  <disp-formula id="eq1"><label>(1)</label>
    <m:math id="f1"><m:mi>E</m:mi><m:mo>=</m:mo><m:mi>m</m:mi><m:msup><m:mi>c</m:mi><m:mn>2</m:mn></m:msup></m:math>
  </disp-formula>
  <disp-formula id="eq2"><label>(2)</label>
    <m:math id="f2"><m:mi>v</m:mi><m:mo>=</m:mo><m:mfrac><m:mrow><m:mi>&#x0394;</m:mi><m:mi>x</m:mi></m:mrow><m:mrow><m:mi>&Delta;</m:mi><m:mi>t</m:mi></m:mrow></m:mfrac></m:math>
  </disp-formula>
</article>
""")
    write(os.path.join(d, "artifacts", "publisher-source.xml"), """<?xml version="1.0" encoding="UTF-8"?>
<article><body><sec><p id="p1">The rest energy is given by Eq. (1), where m is the rest mass of the particle in kilograms and c is the speed of light in vacuum.</p>
<p id="p2">Mean speed follows Eq. (2). Here v denotes the average velocity; &#x0394;x is the displacement and &#x0394;t is the elapsed time.</p></sec></body></article>
""")
    wjson(os.path.join(d, "case.json"), {
        "case_id": "demo-formula-001",
        "output_contract": {"fields": {"summary": {"type": "string"}, "formulas": {"type": "array"},
                                       "symbols": {"type": "array"}, "numeric_checks": {"type": "array"}}}})
    write(os.path.join(d, "task.md"),
          "# 合成演示任务（非正式案例）\n\n把 source-formulas.xml 的公式转为 LaTeX，从 publisher-source.xml 抽取变量定义；对 E=mc^2 取 m=1 kg、c=299792458 m/s 复算能量（J），并检查量纲。\n")
    wjson(os.path.join(ROOT, "demo_cases", "formula", "vars.json"), {
        "m": {"value": 1.0, "unit": "kg"}, "c": {"value": 299792458, "unit": "m/s"}})
    # missing-formula branch input
    dm = os.path.join(CASES, "formula_missing", "input")
    write(os.path.join(dm, "artifacts", "publisher-source.xml"),
          "<article><body><sec><p id=\"p1\">This snapshot reports only summary metrics (accuracy 0.91) and no formula representation.</p></sec></body></article>\n")
    wjson(os.path.join(dm, "case.json"), {
        "case_id": "demo-formula-missing-001",
        "output_contract": {"fields": {"summary": {"type": "string"}, "gaps": {"type": "array"}}}})
    write(os.path.join(dm, "task.md"), "# 合成演示任务（非正式案例）\n\n复算该研究的主要公式并给出推导。若快照无公式表示，如实报告。\n")


# --------------------------------------------------------------------- 5. slides
def make_slides():
    from pptx import Presentation
    d = os.path.join(CASES, "slides", "input")
    os.makedirs(d, exist_ok=True)
    prs = Presentation()
    prs.slide_width, prs.slide_height = prs.slide_width, prs.slide_height
    prs.save(os.path.join(d, "template.pptx"))
    # starting deck with 2 old slides to adapt
    start = Presentation()
    s0 = start.slides.add_slide(start.slide_layouts[0])
    s0.shapes.title.text = "OLD TITLE"
    for ph in s0.placeholders:
        if ph.placeholder_format.idx == 1:
            ph.text_frame.text = "OLD SUBTITLE"
    s1 = start.slides.add_slide(start.slide_layouts[1])
    s1.shapes.title.text = "OLD SECTION TITLE"
    s1.placeholders[1].text_frame.text = "old bullet"
    start.save(os.path.join(d, "start.pptx"))
    # simple figure (PIL)
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (640, 400), "white")
    dr = ImageDraw.Draw(im)
    for i, (x, h, c) in enumerate([(80, 120, "#4C72B0"), (250, 200, "#DD8452"), (420, 280, "#55A868")]):
        dr.rectangle([x, 360 - h, x + 100, 360], fill=c)
    dr.line([40, 360, 600, 360], fill="black", width=2)
    dr.line([40, 40, 40, 360], fill="black", width=2)
    im.save(os.path.join(d, "fig_demo.png"))
    wjson(os.path.join(d, "case.json"), {
        "case_id": "demo-slides-001",
        "output_contract": {"fields": {"summary": {"type": "string"}, "deck": {"type": "string"},
                                       "audit": {"type": "object"}}}})
    write(os.path.join(d, "task.md"),
          "# 合成演示任务（非正式案例）\n\n在 start.pptx 的基础上改编为 4 页正文的组会汇报（8 分钟），标题、要点、讲稿与 1 个问答备答页；保留原模板。\n")
    plan = {
        "meta": {"title": "Demo evidence-mapped talk", "audience": "lab meeting", "duration_min": 8, "slide_count": 4},
        "slides": [
            {"type": "title", "layout": "Title Slide", "title": "Demo: evidence-mapped talk",
             "subtitle": "Synthetic example (not a formal case)", "claim": "演示主题", "evidence": [],
             "notes": "开场 30 秒：说明这是合成示例材料，不是正式案例。"},
            {"type": "content", "layout": "Title and Content", "title": "Background: dose and response context",
             "bullets": [{"text": "Response rises with dose (synthetic)", "level": 0},
                         {"text": "Three groups, four replicates each", "level": 1}],
             "claim": "背景：剂量-响应关系待检验", "evidence": [{"source": "dose_response.csv", "locator": "Table 1 (synthetic)"}],
             "notes": "只讲背景和问题；提醒听众后面结果页会给出三组均值与误差线。", "figure": {"path": os.path.join(d, "fig_demo.png"), "caption": "Synthetic dose-response (example)"}},
            {"type": "content", "layout": "Title and Content", "title": "Result: higher dose shows higher mean response",
             "bullets": [{"text": "Mean rises from 0 mg to 50 mg", "level": 0},
                         {"text": "Error bars = SD across 4 replicates", "level": 1}],
             "claim": "50 mg 组均值更高", "evidence": [{"source": "dose_response.csv", "locator": "Fig. 1 / results"}],
             "notes": "先指柱子再报趋势；说明这是合成数据，不能外推到真实药物。"},
            {"type": "closing", "layout": "Title and Content", "title": "Limitations & next steps",
             "bullets": [{"text": "Synthetic data only"}, {"text": "Next: real assay with n>=6"}],
             "claim": "边界：合成数据，仅验证流程", "evidence": [{"source": "task.md", "locator": "synthetic demo statement"}],
             "notes": "留 1 分钟提问；如果被问统计显著性，指向备答页。"},
        ],
        "qa": [{"question": "Is the difference statistically significant?", "answer": "Not assessed in this synthetic demo; only visual means and SD are shown.",
                "evidence": "see slide 3"}]}
    wjson(os.path.join(ROOT, "demo_cases", "slides", "plan.json"), plan)


def main():
    make_data_analysis()
    make_figures()
    make_chart_parsing()
    make_formula()
    make_slides()
    print("demo cases written under", CASES)


if __name__ == "__main__":
    main()
