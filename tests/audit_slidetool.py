#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Offline regression tests for ppt-710fbc72/scripts/slidetool.py.

All decks and images are synthetic test fixtures, not formal challenge cases.
"""
from __future__ import annotations

import argparse
import copy
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from PIL import Image
from pptx import Presentation
from pptx.util import Inches, Pt


ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "submissions" / "ppt-710fbc72" / "scripts" / "slidetool.py"
SPEC = importlib.util.spec_from_file_location("ppt_710fbc72_slidetool", MODULE_PATH)
slidetool = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(slidetool)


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
        partial = {"pdf": "deck.pdf", "pngs": [], "errors": ["pdftoppm not found; PDF only"]}
        with mock.patch.object(slidetool, "render_deck", return_value=partial):
            rc = slidetool.cmd_render(argparse.Namespace(pptx="deck.pptx", outdir="previews", dpi=110))
        self.assertNotEqual(rc, 0)
        complete = {"pdf": "deck.pdf", "pngs": ["slide-1.png"], "errors": []}
        with mock.patch.object(slidetool, "render_deck", return_value=complete):
            rc = slidetool.cmd_render(argparse.Namespace(pptx="deck.pptx", outdir="previews", dpi=110))
        self.assertEqual(rc, 0)

    def test_render_without_soffice_is_honest_failure(self):
        deck = self.build()
        with mock.patch.object(slidetool, "_find_soffice", return_value=None):
            result = slidetool.render_deck(str(deck), str(self.work / "previews"))
        self.assertIsNone(result["pdf"])
        self.assertEqual(result["pngs"], [])
        self.assertTrue(result["errors"])
        self.assertFalse(list((self.work / "previews").glob("*.png")))


if __name__ == "__main__":
    unittest.main(verbosity=2)
