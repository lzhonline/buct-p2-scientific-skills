#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Offline regression tests for ppt-710fbc72/scripts/slidetool.py.

All decks and images are synthetic test fixtures, not formal challenge cases.
"""
from __future__ import annotations

import argparse
import copy
import datetime
import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock
import xml.etree.ElementTree as ET
import zipfile

import openpyxl
from PIL import Image, ImageDraw
from pptx import Presentation
from pptx.chart.data import ChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.util import Inches, Pt


ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "submissions" / "ppt-710fbc72" / "scripts" / "slidetool.py"
SPEC = importlib.util.spec_from_file_location("ppt_710fbc72_slidetool", MODULE_PATH)
slidetool = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(slidetool)


def rewrite_zip_parts(source, destination, replacements):
    with zipfile.ZipFile(source, "r") as original, zipfile.ZipFile(destination, "w") as changed:
        for item in original.infolist():
            changed.writestr(item, replacements.get(item.filename, original.read(item.filename)))


def chart_fixture(path):
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = "Synthetic native chart"
    data = ChartData()
    data.categories = ["A", "B"]
    data.add_series("Series 1", (1.5, 2.5))
    slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(1), Inches(1.8),
                           Inches(9), Inches(4.5), data)
    slide.notes_slide.notes_text_frame.text = "Explain the synthetic chart and its two values without reading the title."
    prs.save(path)
    return {
        "meta": {"title": "Native chart audit", "audience": "test", "duration_min": 2, "slide_count": 1},
        "slides": [{"type": "content", "layout": "Title and Content", "title": "Synthetic native chart",
                    "bullets": [], "claim": "Synthetic chart values", "evidence": [],
                    "notes": "Explain the synthetic chart and its two values without reading the title."}],
        "qa": [],
    }


def workbook_with_formula_caches(workbook_bytes, formulas, cached_values):
    """Create real XLSX formula cells and independently control their cached <v> values."""
    workbook = openpyxl.load_workbook(io.BytesIO(workbook_bytes), data_only=False)
    sheet = workbook["Sheet1"]
    for address, formula in formulas.items():
        sheet[address] = formula
    saved = io.BytesIO()
    workbook.save(saved)
    workbook.close()
    worksheet_name = "xl/worksheets/sheet1.xml"
    with zipfile.ZipFile(io.BytesIO(saved.getvalue())) as package:
        root = ET.fromstring(package.read(worksheet_name))
    ns = {"x": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    for address, cached in cached_values.items():
        cell = root.find(".//x:c[@r='%s']" % address, ns)
        if cell is None or cell.find("x:f", ns) is None:
            raise AssertionError("formula fixture cell was not written: " + address)
        value = cell.find("x:v", ns)
        if value is None:
            value = ET.SubElement(cell, "{%s}v" % ns["x"])
        value.text = cached
    changed = io.BytesIO()
    rewrite_zip_parts(io.BytesIO(saved.getvalue()), changed, {
        worksheet_name: ET.tostring(root, encoding="utf-8", xml_declaration=True)})
    return changed.getvalue()


class SlideToolAuditTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="audit_slidetool_")
        self.work = Path(self.temp.name)
        self.template = self.work / "template.pptx"
        prs = Presentation()
        prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
        prs.save(self.template)
        self.figure = self.work / "figure.png"
        self.other_figure = self.work / "other.png"
        Image.new("RGB", (640, 400), "white").save(self.figure)
        Image.new("RGB", (32, 32), "red").save(self.other_figure)
        self.plan = {
            "meta": {"title": "Synthetic audit", "audience": "test audience",
                     "duration_min": 4, "slide_count": 2},
            "slides": [
                {"type": "title", "layout": "Title Slide", "title": "Synthetic title",
                 "subtitle": "Not a formal case", "claim": "", "evidence": [],
                 "notes": "只说明测试目标，不复读标题。"},
                {"type": "content", "layout": "Title and Content", "title": "Synthetic result",
                 "bullets": [{"text": "Short point", "level": 0}], "claim": "测试主张",
                 "evidence": [{"source": "synthetic.csv", "locator": "Table T1"}],
                 "figure": {"path": str(self.figure), "caption": "Synthetic figure"},
                 "notes": "口头指出测试图的位置，然后说明审计边界。"},
            ],
            "qa": [{"question": "Synthetic question?", "answer": "Synthetic answer.",
                    "evidence": "Table T1"}],
        }
        self.plan_path = self.work / "plan.json"
        self.write_plan(self.plan)

    def tearDown(self):
        self.temp.cleanup()

    def write_plan(self, plan):
        self.plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")

    def build(self, name="deck.pptx"):
        out = self.work / name
        rc = slidetool.cmd_build(argparse.Namespace(
            plan=str(self.plan_path), template=str(self.template), out=str(out),
            start=None, keep_template_slides=False))
        self.assertEqual(rc, 0)
        return out

    def test_build_layout_figure_geometry_and_hidden_qa(self):
        deck = self.build()
        report = slidetool.audit_deck(str(deck), self.plan)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["stats"]["visible_slides"], 2)
        self.assertEqual(report["stats"]["backup_slides"], 1)
        prs = Presentation(deck)
        body = slidetool._placeholder_by_type(
            prs.slides[1], (slidetool._pptx()[4].BODY, slidetool._pptx()[4].OBJECT))
        figure = next(shape for shape in prs.slides[1].shapes if shape.name == "Evidence Figure")
        self.assertGreater(body.height, 0)
        self.assertLessEqual(body.left + body.width, figure.left)
        self.assertEqual(prs.slides[2]._element.get("show"), "0")

        bad_plan = copy.deepcopy(self.plan)
        bad_plan["slides"][1]["layout"] = "No Such Layout"
        self.write_plan(bad_plan)
        with self.assertRaisesRegex(ValueError, "No Such Layout"):
            self.build("bad-layout.pptx")

        missing_plan = copy.deepcopy(self.plan)
        missing_plan["slides"][1]["figure"]["path"] = str(self.work / "missing.png")
        self.write_plan(missing_plan)
        with self.assertRaisesRegex(FileNotFoundError, "missing.png"):
            self.build("missing-figure.pptx")

    def test_relative_figure_root_is_shared_by_build_and_audit(self):
        relative_plan = copy.deepcopy(self.plan)
        relative_plan["slides"][1]["figure"]["path"] = "figure.png"
        self.write_plan(relative_plan)
        other_cwd = self.work / "different-cwd"
        other_cwd.mkdir()
        previous = os.getcwd()
        try:
            os.chdir(other_cwd)
            out = self.work / "relative-root.pptx"
            rc = slidetool.cmd_build(argparse.Namespace(
                plan=str(self.plan_path), template=str(self.template), out=str(out),
                start=None, keep_template_slides=False, root=str(self.work)))
            self.assertEqual(rc, 0)
            audit_out = self.work / "relative-audit.json"
            rc = slidetool.cmd_audit(argparse.Namespace(
                pptx=str(out), plan=str(self.plan_path), out=str(audit_out), root=str(self.work)))
            self.assertEqual(rc, 0)
        finally:
            os.chdir(previous)
        report = json.loads(audit_out.read_text(encoding="utf-8"))
        self.assertTrue(report["ok"], report)
        self.assertTrue(any(shape.name == "Evidence Figure" for shape in Presentation(out).slides[1].shapes))

    def test_adapt_clears_starter_text_and_preserves_picture(self):
        start = Presentation()
        title_slide = start.slides.add_slide(slidetool._pick_layout(start, "Title Slide"))
        title_slide.shapes.title.text = "Old title"
        subtitle = slidetool._placeholder_by_type(title_slide, (slidetool._pptx()[4].SUBTITLE,))
        subtitle.text_frame.text = "Old subtitle"
        content_slide = start.slides.add_slide(slidetool._pick_layout(start, "Title and Content"))
        content_slide.shapes.title.text = "Old content"
        body = slidetool._placeholder_by_type(
            content_slide, (slidetool._pptx()[4].BODY, slidetool._pptx()[4].OBJECT))
        body.text_frame.text = "Stale body"
        content_slide.shapes.add_picture(str(self.other_figure), Inches(8), Inches(1), width=Inches(1))
        start_path = self.work / "start.pptx"
        start.save(start_path)

        adapt_plan = copy.deepcopy(self.plan)
        adapt_plan["slides"][0].pop("subtitle")
        adapt_plan["slides"][1]["bullets"] = []
        adapt_plan["slides"][1].pop("figure")
        adapt_plan["qa"] = []
        self.write_plan(adapt_plan)
        out = self.work / "adapted.pptx"
        rc = slidetool.cmd_adapt(argparse.Namespace(
            start=str(start_path), plan=str(self.plan_path), out=str(out)))
        self.assertEqual(rc, 0)
        adapted = Presentation(out)
        subtitle = slidetool._placeholder_by_type(adapted.slides[0], (slidetool._pptx()[4].SUBTITLE,))
        body = slidetool._placeholder_by_type(
            adapted.slides[1], (slidetool._pptx()[4].BODY, slidetool._pptx()[4].OBJECT))
        self.assertEqual(subtitle.text_frame.text, "")
        self.assertEqual(body.text_frame.text, "")
        self.assertEqual(sum(1 for shape in adapted.slides[1].shapes if shape.shape_type == 13), 1)

    def test_audit_rejects_plan_drift_wrong_picture_and_overflow(self):
        deck = self.build()
        prs = Presentation(deck)
        target = prs.slides[1]
        target.shapes.title.text = "Tampered title"
        for shape in list(target.shapes):
            if shape.name in ("Evidence Locator Footer", "Evidence Figure"):
                shape._element.getparent().remove(shape._element)
        target.shapes.add_picture(str(self.other_figure), Inches(8), Inches(2), width=Inches(1))
        body = slidetool._placeholder_by_type(
            target, (slidetool._pptx()[4].BODY, slidetool._pptx()[4].OBJECT))
        slidetool._set_bullets(body.text_frame, ["overflow " * 250], font_size=Pt(16))
        tampered = self.work / "tampered.pptx"
        prs.save(tampered)
        report = slidetool.audit_deck(str(tampered), self.plan)
        messages = "\n".join(report["errors"] + report["warnings"])
        self.assertFalse(report["ok"])
        self.assertIn("title does not match plan", messages)
        self.assertIn("evidence locator is not visible", messages)
        self.assertIn("specified figure is not embedded", messages)
        self.assertIn("planned bullet is not visible", messages)
        self.assertIn("may overflow vertically", messages)
        self.assertIn("static heuristic", report["layout_check"])

    def test_render_pdf_without_png_returns_nonzero(self):
        partial = {"pdf": "deck.pdf", "pngs": [], "contact_sheet": None,
                   "status": "partial", "errors": ["pdftoppm not found; PDF only"]}
        with mock.patch.object(slidetool, "render_deck", return_value=partial):
            rc = slidetool.cmd_render(argparse.Namespace(pptx="deck.pptx", outdir="previews", dpi=110))
        self.assertNotEqual(rc, 0)
        complete = {"pdf": "deck.pdf", "pngs": ["slide-1.png"],
                    "contact_sheet": "contact_sheet.png", "status": "success", "errors": []}
        with mock.patch.object(slidetool, "render_deck", return_value=complete):
            rc = slidetool.cmd_render(argparse.Namespace(pptx="deck.pptx", outdir="previews", dpi=110))
        self.assertEqual(rc, 0)

    def test_render_without_soffice_is_honest_failure(self):
        deck = self.build()
        with mock.patch.object(slidetool, "_find_soffice", return_value=None):
            result = slidetool.render_deck(str(deck), str(self.work / "previews"))
        self.assertIsNone(result["pdf"])
        self.assertEqual(result["pngs"], [])
        self.assertEqual(result["status"], "failed")
        self.assertIsNone(result["contact_sheet"])
        self.assertTrue(result["errors"])
        self.assertFalse(list((self.work / "previews").glob("*.png")))
        recorded = json.loads(Path(result["render_json"]).read_text(encoding="utf-8"))
        self.assertEqual(recorded["status"], "failed")
        self.assertEqual(recorded["pngs"], [])

    def test_native_chart_valid_and_cache_or_workbook_tampering(self):
        chart_path = self.work / "native-chart.pptx"
        plan = chart_fixture(chart_path)
        valid = slidetool.audit_deck(str(chart_path), plan)
        self.assertTrue(valid["ok"], valid)
        self.assertEqual(valid["native_chart_checks"]["status"], "pass")
        self.assertEqual(valid["native_chart_checks"]["chart_count"], 1)
        references = valid["native_chart_checks"]["charts"][0]["series"][0]["references"]
        self.assertEqual({ref["comparison_status"] for ref in references}, {"executed"})
        self.assertTrue(all(item["match"] for ref in references for item in ref["comparisons"]))

        chart_xml_name = "ppt/charts/chart1.xml"
        with zipfile.ZipFile(chart_path) as package:
            chart_xml = package.read(chart_xml_name)
        root = ET.fromstring(chart_xml)
        ns = {"c": "http://schemas.openxmlformats.org/drawingml/2006/chart"}
        first_value = root.find(".//c:val/c:numRef/c:numCache/c:pt/c:v", ns)
        self.assertIsNotNone(first_value)
        first_value.text = "99.5"
        cache_bad = self.work / "cache-tampered.pptx"
        rewrite_zip_parts(chart_path, cache_bad, {chart_xml_name: ET.tostring(root, encoding="utf-8", xml_declaration=True)})
        cache_report = slidetool.audit_deck(str(cache_bad), plan)
        self.assertFalse(cache_report["ok"])
        self.assertEqual(cache_report["native_chart_checks"]["status"], "fail")
        self.assertIn("cache/workbook value mismatches", "\n".join(cache_report["native_chart_checks"]["errors"]))

        with zipfile.ZipFile(chart_path) as package:
            workbook_name = next(name for name in package.namelist() if name.startswith("ppt/embeddings/") and name.endswith(".xlsx"))
            workbook_bytes = package.read(workbook_name)
        workbook = openpyxl.load_workbook(io.BytesIO(workbook_bytes))
        workbook["Sheet1"]["B2"] = 88.5
        changed_workbook = io.BytesIO()
        workbook.save(changed_workbook)
        workbook.close()
        workbook_bad = self.work / "workbook-tampered.pptx"
        rewrite_zip_parts(chart_path, workbook_bad, {workbook_name: changed_workbook.getvalue()})
        workbook_report = slidetool.audit_deck(str(workbook_bad), plan)
        self.assertFalse(workbook_report["ok"])
        self.assertIn("B2", "\n".join(workbook_report["native_chart_checks"]["errors"]))

        with mock.patch.object(slidetool, "_openpyxl_module", return_value=None):
            unavailable = slidetool.audit_deck(str(chart_path), plan)
        self.assertFalse(unavailable["ok"])
        self.assertEqual(unavailable["native_chart_checks"]["status"], "unexecuted")
        self.assertEqual(unavailable["native_chart_checks"]["workbook_comparison"], "unexecuted")
        self.assertIn("openpyxl", unavailable["native_chart_checks"]["message"])

        no_chart = slidetool.audit_deck(str(self.build("no-chart.pptx")), self.plan)
        self.assertTrue(no_chart["ok"], no_chart)
        self.assertEqual(no_chart["native_chart_checks"]["status"], "informational")
        self.assertEqual(no_chart["rendered_image_checks"]["status"], "unexecuted")
        self.assertFalse(no_chart["visual_review_passed"])

    def test_native_chart_formula_cells_require_and_compare_real_cached_values(self):
        chart_path = self.work / "formula-chart-source.pptx"
        chart_fixture(chart_path)
        chart_xml_name = "ppt/charts/chart1.xml"
        with zipfile.ZipFile(chart_path) as package:
            chart_xml = package.read(chart_xml_name)
            workbook_name = next(name for name in package.namelist()
                                 if name.startswith("ppt/embeddings/") and name.endswith(".xlsx"))
            workbook_bytes = package.read(workbook_name)
        ns = {"c": "http://schemas.openxmlformats.org/drawingml/2006/chart"}
        formulas = {"B2": "=1+1", "B3": "=2+1"}

        # Regression: two formula cells without cached values used to compare equal to
        # two empty numeric chart-cache points (None == None), producing a false pass.
        uncached_workbook = workbook_with_formula_caches(workbook_bytes, formulas, {})
        empty_cache_root = ET.fromstring(chart_xml)
        value_nodes = empty_cache_root.findall(".//c:val/c:numRef/c:numCache/c:pt/c:v", ns)
        self.assertEqual(len(value_nodes), 2)
        for value in value_nodes:
            value.text = None
        uncached_path = self.work / "formula-cache-unavailable.pptx"
        rewrite_zip_parts(chart_path, uncached_path, {
            chart_xml_name: ET.tostring(empty_cache_root, encoding="utf-8", xml_declaration=True),
            workbook_name: uncached_workbook})
        uncached = slidetool.native_chart_checks(str(uncached_path))
        self.assertEqual(uncached["status"], "fail", uncached)
        value_reference = next(ref for ref in uncached["charts"][0]["series"][0]["references"]
                               if ref.get("reference_type") == "numRef")
        self.assertEqual(value_reference["comparison_status"], "unverified_formula_cached_value_missing")
        self.assertTrue(all(item["is_formula"] and not item["match"]
                            for item in value_reference["comparisons"]))
        self.assertIn("empty chart cache is not a verified match", "\n".join(uncached["errors"]))

        # Real formula caches are compared normally: matching values pass, drift fails.
        cached_workbook = workbook_with_formula_caches(
            workbook_bytes, formulas, {"B2": "1.5", "B3": "2.5"})
        cached_path = self.work / "formula-cache-valid.pptx"
        rewrite_zip_parts(chart_path, cached_path, {workbook_name: cached_workbook})
        cached = slidetool.native_chart_checks(str(cached_path))
        self.assertEqual(cached["status"], "pass", cached)
        value_reference = next(ref for ref in cached["charts"][0]["series"][0]["references"]
                               if ref.get("reference_type") == "numRef")
        self.assertEqual(value_reference["comparison_status"], "executed")
        self.assertTrue(all(item["is_formula"] and item["match"]
                            for item in value_reference["comparisons"]))

        drifted_workbook = workbook_with_formula_caches(
            workbook_bytes, formulas, {"B2": "99.5", "B3": "2.5"})
        drifted_path = self.work / "formula-cache-drifted.pptx"
        rewrite_zip_parts(chart_path, drifted_path, {workbook_name: drifted_workbook})
        drifted = slidetool.native_chart_checks(str(drifted_path))
        self.assertEqual(drifted["status"], "fail")
        self.assertIn("B2", "\n".join(drifted["errors"]))

        # Truly blank, non-formula workbook cells remain valid matches for empty caches.
        blank_workbook = openpyxl.load_workbook(io.BytesIO(workbook_bytes))
        blank_workbook["Sheet1"]["B2"] = None
        blank_workbook["Sheet1"]["B3"] = None
        blank_bytes = io.BytesIO()
        blank_workbook.save(blank_bytes)
        blank_workbook.close()
        blank_path = self.work / "ordinary-blank-cells.pptx"
        rewrite_zip_parts(chart_path, blank_path, {
            chart_xml_name: ET.tostring(empty_cache_root, encoding="utf-8", xml_declaration=True),
            workbook_name: blank_bytes.getvalue()})
        blank = slidetool.native_chart_checks(str(blank_path))
        self.assertEqual(blank["status"], "pass", blank)
        value_reference = next(ref for ref in blank["charts"][0]["series"][0]["references"]
                               if ref.get("reference_type") == "numRef")
        self.assertTrue(all(not item["is_formula"] and item["match"]
                            for item in value_reference["comparisons"]))

    def test_native_chart_excel_dates_are_compared_as_serial_values(self):
        path = self.work / "date-chart.pptx"
        prs = Presentation()
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        data = ChartData()
        data.categories = [datetime.date(2024, 1, 1), datetime.date(2024, 1, 2)]
        data.add_series("Dates", (1.0, 2.0))
        slide.shapes.add_chart(XL_CHART_TYPE.LINE, Inches(1), Inches(1), Inches(8), Inches(4), data)
        prs.save(path)
        report = slidetool.native_chart_checks(str(path))
        self.assertEqual(report["status"], "pass", report)
        references = report["charts"][0]["series"][0]["references"]
        date_reference = next(ref for ref in references if ref["range"] == "$A$2:$A$3")
        self.assertEqual(date_reference["workbook_values"], [45292.0, 45293.0])
        self.assertTrue(all(item["match"] for item in date_reference["comparisons"]))

    def test_native_chart_formula_cache_count_and_relationship_failures(self):
        chart_path = self.work / "native-chart-structure.pptx"
        plan = chart_fixture(chart_path)
        chart_xml_name = "ppt/charts/chart1.xml"
        rels_name = "ppt/charts/_rels/chart1.xml.rels"
        ns = {"c": "http://schemas.openxmlformats.org/drawingml/2006/chart"}
        with zipfile.ZipFile(chart_path) as package:
            original_xml = package.read(chart_xml_name)
            original_rels = package.read(rels_name)

        invalid_formula = ET.fromstring(original_xml)
        invalid_formula.find(".//c:ser/c:tx/c:strRef/c:f", ns).text = "not-a-range"
        invalid_formula_path = self.work / "invalid-formula.pptx"
        rewrite_zip_parts(chart_path, invalid_formula_path, {
            chart_xml_name: ET.tostring(invalid_formula, encoding="utf-8", xml_declaration=True)})
        report = slidetool.audit_deck(str(invalid_formula_path), plan)
        self.assertFalse(report["ok"])
        self.assertIn("formula must contain", "\n".join(report["native_chart_checks"]["errors"]))

        bad_count = ET.fromstring(original_xml)
        bad_count.find(".//c:val/c:numRef/c:numCache/c:ptCount", ns).set("val", "3")
        bad_count_path = self.work / "bad-cache-count.pptx"
        rewrite_zip_parts(chart_path, bad_count_path, {
            chart_xml_name: ET.tostring(bad_count, encoding="utf-8", xml_declaration=True)})
        report = slidetool.audit_deck(str(bad_count_path), plan)
        self.assertFalse(report["ok"])
        self.assertIn("cache point count mismatch", "\n".join(report["native_chart_checks"]["errors"]))

        missing_workbook = original_rels.replace(b"../embeddings/Microsoft_Excel_Sheet1.xlsx",
                                                 b"../embeddings/Missing.xlsx")
        self.assertNotEqual(missing_workbook, original_rels)
        missing_workbook_path = self.work / "missing-workbook.pptx"
        rewrite_zip_parts(chart_path, missing_workbook_path, {rels_name: missing_workbook})
        report = slidetool.audit_deck(str(missing_workbook_path), plan)
        self.assertFalse(report["ok"])
        self.assertIn("does not exist", "\n".join(report["native_chart_checks"]["errors"]))

        # Existing native charts survive adapt, while newly added charts are audited by the same package-level path.
        plan_path = self.work / "chart-plan.json"
        plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
        adapted = self.work / "chart-adapted.pptx"
        self.assertEqual(slidetool.cmd_adapt(argparse.Namespace(
            start=str(chart_path), plan=str(plan_path), out=str(adapted))), 0)
        adapted_report = slidetool.audit_deck(str(adapted), plan)
        self.assertTrue(adapted_report["ok"], adapted_report)
        self.assertEqual(adapted_report["native_chart_checks"]["chart_count"], 1)

    def test_rendered_image_checks_reject_incomplete_stale_or_unhashed_renders(self):
        deck = self.build("render-identity.pptx")
        previews = self.work / "identity-previews"
        previews.mkdir()
        page = Image.new("RGB", (320, 180), "white")
        ImageDraw.Draw(page).rectangle((40, 30, 280, 140), fill="navy")
        page.save(previews / "slide-1.png")
        page.save(previews / "contact_sheet.png")
        import hashlib
        deck_hash = hashlib.sha256(deck.read_bytes()).hexdigest()
        valid_record = {
            "pptx": str(deck), "pptx_abs": str(deck), "pptx_sha256": deck_hash,
            "status": "success", "errors": [], "pngs": ["slide-1.png"],
            "contact_sheet": "contact_sheet.png",
        }
        render_json = previews / "render.json"
        render_json.write_text(json.dumps(valid_record), encoding="utf-8")
        with mock.patch.object(slidetool, "_render_json_candidates", return_value=[str(render_json)]):
            valid = slidetool.rendered_image_checks(str(deck), expected_pages=1)
        self.assertEqual(valid["status"], "pass", valid)
        self.assertEqual(valid["pptx_sha256"], deck_hash)
        self.assertEqual(valid["recorded_pptx_sha256"], deck_hash)
        self.assertTrue(Path(valid["contact_sheet"]).is_file())

        cases = []
        partial = copy.deepcopy(valid_record)
        partial["status"] = "partial"
        cases.append(("partial-status", partial, "not 'success'"))
        recorded_errors = copy.deepcopy(valid_record)
        recorded_errors["errors"] = ["contact sheet not generated: synthetic failure"]
        cases.append(("recorded-errors", recorded_errors, "recorded errors"))
        missing_contact = copy.deepcopy(valid_record)
        missing_contact.pop("contact_sheet")
        cases.append(("missing-contact", missing_contact, "no contact_sheet"))
        absent_contact = copy.deepcopy(valid_record)
        absent_contact["contact_sheet"] = "absent-contact-sheet.png"
        cases.append(("absent-contact", absent_contact, "does not exist"))
        missing_hash = copy.deepcopy(valid_record)
        missing_hash.pop("pptx_sha256")
        cases.append(("missing-hash", missing_hash, "no pptx_sha256"))
        stale_hash = copy.deepcopy(valid_record)
        stale_hash["pptx_sha256"] = "0" * 64
        cases.append(("stale-hash", stale_hash, "pptx_sha256 mismatch"))

        for name, record, expected_error in cases:
            with self.subTest(case=name):
                case_json = previews / (name + ".json")
                case_json.write_text(json.dumps(record), encoding="utf-8")
                with mock.patch.object(slidetool, "_render_json_candidates", return_value=[str(case_json)]):
                    report = slidetool.rendered_image_checks(str(deck), expected_pages=1)
                self.assertEqual(report["status"], "fail", report)
                self.assertIn(expected_error, "\n".join(report["errors"]))
                self.assertEqual(report["pages"], [])

    def test_render_contact_sheet_and_audit_png_metrics_with_mock_renderer(self):
        deck = self.build("mock-render.pptx")
        previews = self.work / "previews"

        def fake_run(command, **kwargs):
            if "--convert-to" in command:
                output_dir = Path(command[command.index("--outdir") + 1])
                (output_dir / (Path(command[-1]).stem + ".pdf")).write_bytes(b"%PDF-1.4\nsynthetic mock\n")
            else:
                prefix = Path(command[-1])
                for page in range(1, 4):
                    image = Image.new("RGB", (640, 360), "white")
                    draw = ImageDraw.Draw(image)
                    if page == 1:
                        draw.rectangle((100, 80, 500, 250), fill="navy")
                    elif page == 3:
                        draw.rectangle((180, 354, 460, 359), fill="black")
                    image.save(prefix.parent / (prefix.name + "-%d.png" % page))
            return None

        with mock.patch.object(slidetool, "_find_soffice", return_value="mock-soffice"), \
                mock.patch.object(slidetool.shutil, "which", side_effect=lambda name: "mock-pdftoppm" if name == "pdftoppm" else None), \
                mock.patch.object(slidetool.subprocess, "run", side_effect=fake_run):
            result = slidetool.render_deck(str(deck), str(previews))
        self.assertEqual(result["status"], "success", result)
        self.assertTrue(Path(result["contact_sheet"]).is_file())
        self.assertTrue(Path(result["render_json"]).is_file())
        info = result["contact_sheet_info"]
        with Image.open(result["contact_sheet"]) as contact:
            self.assertEqual(contact.size, (info["width"], info["height"]))
        self.assertEqual(info["thumbnail_count"], 3)
        self.assertEqual(info["columns"], 2)
        for thumbnail in info["thumbnails"]:
            self.assertAlmostEqual(thumbnail["source_width"] / thumbnail["source_height"],
                                   thumbnail["thumbnail_width"] / thumbnail["thumbnail_height"], places=2)
        recorded = json.loads(Path(result["render_json"]).read_text(encoding="utf-8"))
        self.assertEqual(recorded["contact_sheet"], result["contact_sheet"])
        self.assertEqual(recorded["status"], "success")

        audited = slidetool.audit_deck(str(deck), self.plan)
        self.assertEqual(audited["rendered_image_checks"]["status"], "fail")
        self.assertFalse(audited["rendered_image_checks"]["pages"][0]["blank_page"])
        self.assertTrue(audited["rendered_image_checks"]["pages"][1]["blank_page"])
        self.assertTrue(audited["rendered_image_checks"]["pages"][2]["edge_ink"])
        self.assertFalse(audited["ok"])

        # A real PDF/PNG result without a contact sheet is explicitly partial, never success.
        with mock.patch.object(slidetool, "_find_soffice", return_value="mock-soffice"), \
                mock.patch.object(slidetool.shutil, "which", side_effect=lambda name: "mock-pdftoppm" if name == "pdftoppm" else None), \
                mock.patch.object(slidetool.subprocess, "run", side_effect=fake_run), \
                mock.patch.object(slidetool, "create_contact_sheet", side_effect=RuntimeError("Pillow unavailable")):
            partial = slidetool.render_deck(str(deck), str(self.work / "partial-previews"))
        self.assertEqual(partial["status"], "partial")
        self.assertIsNone(partial["contact_sheet"])
        self.assertIn("Pillow unavailable", "\n".join(partial["errors"]))
        # Even though page PNGs exist, a partial contact-sheet failure must not
        # be converted into a successful rendered_image_checks result.
        with mock.patch.object(slidetool, "_render_json_candidates", return_value=[partial["render_json"]]):
            partial_audit = slidetool.rendered_image_checks(str(deck), expected_pages=3)
        self.assertEqual(partial_audit["status"], "fail", partial_audit)
        self.assertIn("not 'success'", "\n".join(partial_audit["errors"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
