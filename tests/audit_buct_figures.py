#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Synthetic boundary regressions for the three BUCT figure Skills.

No official case content or prebuilt answer is used.  Run from the repository root:
    python -B tests/audit_buct_figures.py
The final stdout object contains {"ok": true, ...} only when all tests pass.
"""
from __future__ import annotations

import copy
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_module(name, relative):
    path = os.path.join(ROOT, relative)
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


style = load_module("buct_style_registry_audit", "submissions/challenge-c6011c12/scripts/style_registry.py")
label = load_module("buct_labelcheck_audit", "submissions/challenge-f2630d48/scripts/labelcheck.py")
export = load_module("buct_export_artwork_audit", "submissions/challenge-aa714625/scripts/export_artwork.py")


class TempCase(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="audit_buct_figures_")
        self.tmp = self.temporary.name

    def tearDown(self):
        self.temporary.cleanup()

    def path(self, name):
        return os.path.join(self.tmp, name)

    def write_json(self, name, value):
        path = self.path(name)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(value, handle, ensure_ascii=False, allow_nan=False)
        return path


class StyleRegistryAudit(TempCase):
    def good_config(self):
        source = ("<svg xmlns='http://www.w3.org/2000/svg' width='200' height='300' viewBox='0 0 200 300'>"
                  "<path id='node' d='M0 0L10 10' fill='#010203' stroke='#010203' stroke-width='0.6'/>"
                  "<text id='title' font-family='DejaVu Sans' fill='#010203'>H₂O</text></svg>")
        for name in ("source.svg", "out.svg"):
            with open(self.path(name), "w", encoding="utf-8") as handle:
                handle.write(source)
        with open(self.path("asset.svg"), "w", encoding="utf-8") as handle:
            handle.write("<svg xmlns='http://www.w3.org/2000/svg'><path d='M0 0L1 1'/></svg>")
        with open(self.path("out.png"), "w", encoding="utf-8") as handle:
            handle.write("synthetic non-empty non-SVG output for path tests\n")
        return {
            "case_id": "synthetic-style-audit",
            "reference": "source.svg",
            "global": {
                "palette": ["#010203", "#A0B0C0DD"],
                "font": {"family": "DejaVu Sans"},
                "stroke": {"color": "#010203", "width_pt": 0.6},
                "icon": {"style": "outline"},
            },
            "figures": [{
                "id": "one", "source": "source.svg", "orientation": "portrait",
                "preserve_nodes": True, "node_count": 2,
                "preserve_ids": ["node", "title"], "preserve_text": True, "enforce_svg_style": True,
                "output": [{"path": "out.svg", "generated": True}, {"path": "out.png", "generated": True}],
                "objects": [{"id": "node", "path": "asset.svg", "stage": "stage-a", "required": True, "count": 2,
                             "observed_count": 2}],
            }],
        }

    def test_valid_registry_and_path_file_count_checks(self):
        config = self.good_config()
        path = self.write_json("style.json", config)
        self.assertTrue(style.validate_registry(path, self.tmp)["all_pass"])
        case_path = self.write_json("style-case.json", {"case_id": "style-cli"})
        cli_work = self.path("style-cli-work")
        script_path = os.path.join(ROOT, "submissions/challenge-c6011c12/scripts/style_registry.py")
        process = subprocess.run([sys.executable, "-B", script_path, "init", "--case", case_path, "--work", cli_work],
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        self.assertTrue(os.path.isfile(os.path.join(cli_work, "series_style.json")))
        process = subprocess.run([sys.executable, "-B", script_path, "validate", "--config", path, "--work", self.tmp],
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        self.assertTrue(os.path.isfile(self.path("style_validation.json")))
        config["figures"][0]["objects"][0]["observed_count"] = 1
        self.write_json("style.json", config)
        self.assertFalse(style.validate_registry(path, self.tmp)["all_pass"])

    def test_real_svg_artifact_audit_boundaries(self):
        config = self.good_config()
        path = self.write_json("real-svg-good.json", config)
        report = style.validate_registry(path, self.tmp)
        self.assertTrue(report["all_pass"], json.dumps(report, ensure_ascii=False))
        self.assertEqual(len(report["asset_sha256"]["source.svg"]), 64)
        artifact = report["figures"][0]["artifacts"][0]
        self.assertTrue(artifact["all_pass"])
        self.assertEqual(len(artifact["sha256"]), 64)
        actual_checks = {check["name"] for check in artifact["checks"]}
        self.assertTrue({"valid_svg_xml", "editable_graphics", "text_remains_editable",
                         "preserve_ids", "preserve_text", "svg_fill_palette"} <= actual_checks)

        common_start = "<svg xmlns='http://www.w3.org/2000/svg' width='200' height='300' viewBox='0 0 200 300'>"
        variants = [
            ("invalid", "<svg", "valid_svg_xml"),
            ("raster", common_start + "<image width='200' height='300' href='data:image/png;base64,iVBORw0KGgo='/></svg>",
             "no_full_canvas_base64_raster"),
            ("orientation", "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 300 200'>"
             "<path id='node' d='M0 0' fill='#010203'/><text id='title' font-family='DejaVu Sans'>H₂O</text></svg>",
             "svg_orientation"),
            ("preserve-id", common_start + "<path id='renamed' d='M0 0L10 10' fill='#010203' stroke='#010203'/>"
             "<text id='title' font-family='DejaVu Sans' fill='#010203'>H₂O</text></svg>", "preserve_ids"),
            ("preserve-text", common_start + "<path id='node' d='M0 0L10 10' fill='#010203' stroke='#010203' stroke-width='0.6'/>"
             "<text id='title' font-family='DejaVu Sans' fill='#010203'>changed</text></svg>", "preserve_text"),
            ("text-to-path", common_start + "<path id='node' d='M0 0L10 10' fill='#010203' stroke='#010203' stroke-width='0.6'/>"
             "<path id='title' d='M1 1L2 2' fill='#010203'/></svg>", "text_remains_editable"),
            ("style", common_start + "<path id='node' d='M0 0L10 10' fill='#FF0000' stroke='#010203'/>"
             "<text id='title' font-family='DejaVu Sans' fill='#010203'>H₂O</text></svg>", "svg_fill_palette"),
        ]
        for name, svg, failed_check in variants:
            with self.subTest(name=name):
                candidate = self.good_config()
                with open(self.path("out.svg"), "w", encoding="utf-8") as handle:
                    handle.write(svg)
                candidate_path = self.write_json("real-svg-%s.json" % name, candidate)
                result = style.validate_registry(candidate_path, self.tmp)
                self.assertFalse(result["all_pass"])
                self.assertTrue(any(check["name"] == failed_check and not check["pass"]
                                    for check in result["figures"][0]["artifacts"][0]["checks"]),
                                json.dumps(result, ensure_ascii=False))

    def test_svg_adversarial_bypasses_and_responsive_layout(self):
        config = self.good_config()
        base_path = "<path id='node' d='M0 0L10 10' fill='#010203' stroke='#010203' stroke-width='0.6'/>"
        title = "<text id='title' font-family='DejaVu Sans' fill='#010203'>H₂O</text>"
        start = "<svg xmlns='http://www.w3.org/2000/svg' width='200' height='300' viewBox='0 0 200 300'>"
        variants = [
            ("oversized-raster", start + base_path + title +
             "<image x='-1' y='-1' width='202' height='302' href='data:image/png;base64,iVBORw0KGgo='/></svg>",
             "no_full_canvas_base64_raster"),
            ("geometry", start +
             "<path id='node' d='M190 90L0 90' fill='#010203' stroke='#010203' stroke-width='0.6'/>" + title + "</svg>",
             "preserve_ids"),
            ("gradient", start + "<defs><linearGradient id='g'><stop offset='0' stop-color='#FF0000'/></linearGradient></defs>" +
             "<path id='node' d='M0 0L10 10' fill='url(#g)' stroke='#010203' stroke-width='99'/>" + title + "</svg>",
             "svg_paint_servers"),
            ("generic-font-only", start + base_path +
             "<text id='title' font-family='sans-serif' fill='#010203'>H₂O</text></svg>", "svg_font_family"),
            ("generic-font-empty-global", start + base_path +
             "<text id='title' font-family='sans-serif' fill='#010203'>H₂O</text><text font-family='DejaVu Sans'></text></svg>",
             "svg_font_family"),
            ("scaled-raster", start + base_path + title +
             "<image width='1' height='1' transform='scale(200 300)' href='data:image/png;base64,iVBORw0KGgo='/></svg>",
             "no_full_canvas_base64_raster"),
            ("css-geometry", start +
             "<path id='node' d='M0 0L10 10' fill='#010203' stroke='#010203' stroke-width='0.6' style='transform:translate(100px,100px)'/>" + title + "</svg>",
             "preserve_ids"),
        ]
        for name, svg, failed_check in variants:
            with self.subTest(name=name):
                with open(self.path("out.svg"), "w", encoding="utf-8") as handle:
                    handle.write(svg)
                result = style.validate_registry(self.write_json(name + ".json", config), self.tmp)
                self.assertFalse(result["all_pass"])
                self.assertTrue(any(check["name"] == failed_check and not check["pass"]
                                    for check in result["figures"][0]["artifacts"][0]["checks"]),
                                json.dumps(result, ensure_ascii=False))
        hidden = self.good_config()
        hidden["figures"][0]["preserve_ids"] = False
        hidden["figures"][0]["preserve_text"] = False
        with open(self.path("out.svg"), "w", encoding="utf-8") as handle:
            handle.write(start + base_path + "<path d='M1 1L2 2'/><text opacity='0'>.</text></svg>")
        result = style.validate_registry(self.write_json("hidden-text.json", hidden), self.tmp)
        self.assertFalse(result["all_pass"])
        self.assertTrue(any(check["name"] == "text_remains_editable" and not check["pass"]
                            for check in result["figures"][0]["artifacts"][0]["checks"]))
        namespace_config = self.good_config()
        with open(self.path("out.svg"), "w", encoding="utf-8") as handle:
            handle.write("<svg xmlns='urn:not-svg' viewBox='0 0 200 300'>" + base_path + title + "</svg>")
        result = style.validate_registry(self.write_json("namespace.json", namespace_config), self.tmp)
        self.assertFalse(result["all_pass"])
        hidden_original = self.good_config()
        with open(self.path("out.svg"), "w", encoding="utf-8") as handle:
            handle.write(start + base_path +
                         "<text id='title' opacity='0' font-family='DejaVu Sans' fill='#010203'>H₂O</text></svg>")
        result = style.validate_registry(self.write_json("hidden-original.json", hidden_original), self.tmp)
        self.assertFalse(result["all_pass"])
        self.assertTrue(any(check["name"] == "text_remains_editable" and not check["pass"]
                            for check in result["figures"][0]["artifacts"][0]["checks"]))
        foreign_config = self.good_config()
        with open(self.path("out.svg"), "w", encoding="utf-8") as handle:
            handle.write(start + base_path +
                         "<text xmlns='urn:not-svg' id='title' font-family='DejaVu Sans' fill='#010203'>H₂O</text></svg>")
        result = style.validate_registry(self.write_json("foreign-text.json", foreign_config), self.tmp)
        self.assertFalse(result["all_pass"])
        responsive_config = self.good_config()
        with open(self.path("out.svg"), "w", encoding="utf-8") as handle:
            handle.write("<svg xmlns='http://www.w3.org/2000/svg' width='100%' height='100%' viewBox='0 0 200 300'>" + base_path + title + "</svg>")
        result = style.validate_registry(self.write_json("responsive.json", responsive_config), self.tmp)
        self.assertTrue(result["all_pass"], json.dumps(result, ensure_ascii=False))

    def test_inline_style_precedence_for_visibility_and_inherited_fonts(self):
        config = self.good_config()
        start = "<svg xmlns='http://www.w3.org/2000/svg' width='200' height='300' viewBox='0 0 200 300'>"
        path = "<path id='node' d='M0 0L10 10' fill='#010203' stroke='#010203' stroke-width='0.6'/>"
        inline = (start + path + "<text id='title' display='none' visibility='hidden' opacity='0' "
                  "font-size='0' font-family='Wrong Font' style='display:inline;visibility:visible;"
                  "opacity:1;font-size:10;font-family:DejaVu Sans' fill='#010203'>H₂O</text></svg>")
        for name in ("source.svg", "out.svg"):
            with open(self.path(name), "w", encoding="utf-8") as handle:
                handle.write(inline)
        report = style.validate_registry(self.write_json("inline-wins.json", config), self.tmp)
        self.assertTrue(report["all_pass"], json.dumps(report, ensure_ascii=False))
        self.assertEqual(report["series_metrics"]["svgs"][0]["visible_fonts"], ["dejavu sans"])

        visible_attributes = (inline.replace("display='none'", "display='inline'")
                              .replace("visibility='hidden'", "visibility='visible'")
                              .replace("opacity='0'", "opacity='1'")
                              .replace("font-size='0'", "font-size='10'")
                              .replace("font-family='Wrong Font'", "font-family='DejaVu Sans'"))
        with open(self.path("source.svg"), "w", encoding="utf-8") as handle:
            handle.write(visible_attributes)
        for style_name, bad_value in (("display", "none"), ("visibility", "hidden"),
                                      ("opacity", "0"), ("font-size", "0")):
            with self.subTest(inline_hidden=style_name):
                good_value = {"display": "inline", "visibility": "visible",
                              "opacity": "1", "font-size": "10"}[style_name]
                hidden = visible_attributes.replace("%s:%s" % (style_name, good_value),
                                                    "%s:%s" % (style_name, bad_value))
                with open(self.path("out.svg"), "w", encoding="utf-8") as handle:
                    handle.write(hidden)
                report = style.validate_registry(self.write_json("inline-hidden-%s.json" % style_name, config), self.tmp)
                self.assertFalse(report["all_pass"])
                self.assertTrue(any(check["name"] == "text_remains_editable" and not check["pass"]
                                    for check in report["figures"][0]["artifacts"][0]["checks"]),
                                json.dumps(report, ensure_ascii=False))
        wrong_inline_font = visible_attributes.replace("font-family:DejaVu Sans", "font-family:Wrong Font")
        with open(self.path("out.svg"), "w", encoding="utf-8") as handle:
            handle.write(wrong_inline_font)
        report = style.validate_registry(self.write_json("inline-wrong-font.json", config), self.tmp)
        self.assertFalse(report["all_pass"])
        self.assertTrue(any(check["name"] == "svg_font_family" and not check["pass"]
                            for check in report["figures"][0]["artifacts"][0]["checks"]))

    def test_series_real_metrics_font_enforcement_and_asset_hash_summary(self):
        config = self.good_config()
        second = copy.deepcopy(config["figures"][0])
        second.update({"id": "two", "source": "source-two.svg",
                       "output": [{"path": "out-two.svg", "generated": True}]})
        config["figures"].append(second)
        start = "<svg xmlns='http://www.w3.org/2000/svg' width='200' height='300' viewBox='0 0 200 300'>"
        source_two = start + "<path id='node' d='M0 0L10 10' fill='#A0B0C0DD' stroke='#010203' stroke-width='0.6'/>" + \
                     "<text id='title' font-family='DejaVu Sans' fill='#010203'>H₂O</text></svg>"
        for name in ("source-two.svg", "out-two.svg"):
            with open(self.path(name), "w", encoding="utf-8") as handle:
                handle.write(source_two)
        report = style.validate_registry(self.write_json("series-good.json", config), self.tmp)
        self.assertTrue(report["all_pass"], json.dumps(report, ensure_ascii=False))
        self.assertIn("series_checks", report)
        self.assertEqual(report["series_metrics"]["svg_count"], 2)
        for metric in report["series_metrics"]["svgs"]:
            self.assertEqual(len(metric["svg_sha256"]), 64)
            self.assertEqual(metric["visible_fonts"], ["dejavu sans"])
            self.assertIn("#010203", metric["colors"])
            self.assertEqual(metric["stroke_widths"], ["0.6"])
            self.assertEqual(metric["source_visible_text_count"], 1)
            self.assertEqual(metric["output_visible_text_count"], 1)
            self.assertEqual(metric["preserve_id_geometry_difference_count"], 0)
        differences = report["series_metrics"]["cross_figure_declared_set_differences"]
        self.assertTrue(differences["colors"]["different"])
        self.assertFalse(differences["visible_fonts"]["different"])
        self.assertEqual(report["series_metrics"]["assets"]["missing"], [])
        self.assertGreater(report["series_metrics"]["assets"]["reused_hash_count"], 0)
        self.assertTrue(next(check for check in report["series_checks"]
                             if check["name"] == "series_cross_figure_declared_sets")["pass"])

        # A hidden global-font declaration must not satisfy a second enforced figure
        # whose real visible title has no direct/inherited global family.
        bypass = start + "<path id='node' d='M0 0L10 10' fill='#A0B0C0DD' stroke='#010203' stroke-width='0.6'/>" + \
                 "<text id='title' fill='#010203'>H₂O</text>" + \
                 "<text opacity='0' font-family='DejaVu Sans'>spoof</text></svg>"
        with open(self.path("out-two.svg"), "w", encoding="utf-8") as handle:
            handle.write(bypass)
        report = style.validate_registry(self.write_json("series-font-bypass.json", config), self.tmp)
        self.assertFalse(report["all_pass"])
        font_check = next(check for check in report["series_checks"]
                          if check["name"] == "series_enforced_global_font")
        self.assertFalse(font_check["pass"])
        self.assertTrue(font_check["measured"]["failures"])

    def test_escape_missing_bad_hex_duplicate_stage_and_empty_output_fail(self):
        mutations = []
        item = self.good_config(); item["figures"][0]["source"] = "../source.svg"; mutations.append(item)
        item = self.good_config(); item["figures"][0]["objects"][0]["path"] = "absent.svg"; mutations.append(item)
        item = self.good_config(); item["global"]["palette"] = ["red"]; mutations.append(item)
        item = self.good_config(); item["figures"][0]["objects"].append(
            {"id": "other", "asset": "asset.svg", "stage": "stage-a", "required": False, "count": 1}); mutations.append(item)
        item = self.good_config(); item["figures"][0]["node_count"] = 0; mutations.append(item)
        for index, candidate in enumerate(mutations):
            path = self.write_json("bad-%d.json" % index, candidate)
            report = style.validate_registry(path, self.tmp)
            self.assertFalse(report["all_pass"])
            if index == 1:
                self.assertGreater(report["series_metrics"]["assets"]["missing_count"], 0)
                self.assertEqual(report["series_metrics"]["assets"]["missing"][0]["path"], "absent.svg")
        candidate = self.good_config()
        with open(self.path("out.png"), "w", encoding="utf-8"):
            pass
        path = self.write_json("empty.json", candidate)
        report = style.validate_registry(path, self.tmp)
        self.assertFalse(report["all_pass"])
        self.assertTrue(any("empty" in error for error in report["errors"]))


class LabelcheckAudit(TempCase):
    def make_plan(self):
        case = {
            "case_id": "synthetic-label-audit", "target_languages": ["en"],
            "replacement_table": {"old title": "H₂O (control; n = 3, 25 °C)"},
        }
        plan = label.build_plan(self.write_json("case.json", case))
        with open(self.path("source-label.svg"), "w", encoding="utf-8") as handle:
            handle.write("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 200 100'>"
                         "<path id='curve' d='M0 0L10 10'/><text id='title'>old title</text></svg>")
        with open(self.path("edited-label.svg"), "w", encoding="utf-8") as handle:
            handle.write("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 200 100'>"
                         "<path id='curve' d='M0 0L10 10'/><text id='title' xml:lang='en'>H₂O (control; n = 3, 25 °C)</text></svg>")
        return plan

    def observed(self, plan):
        return {
            "reviewed_output": self.path("edited-label.svg"), "observation_method": "agent_visual_review",
            "source_svg": self.path("source-label.svg"), "edited_svg": self.path("edited-label.svg"),
            "target_element_ids": ["title"],
            "labels": [{"id": row["id"], "text": row["expected"], "language": "en"} for row in plan["labels"]],
            "extra_labels": [], "unrequested_languages": [],
            "layout": {key: {"checked": True, "issues": []} for key in
                       ("line_breaks", "overlap", "occlusion", "non_target_changes")},
        }

    def test_exact_text_language_extra_and_layout_boundaries(self):
        from PIL import Image
        plan = self.make_plan()
        observed = self.observed(plan)
        # Legacy observed.labels remain valid for bitmap delivery, where no SVG map exists.
        Image.new("RGBA", (40, 20), "white").save(self.path("source.png"))
        Image.new("RGBA", (40, 20), "white").save(self.path("edited.png"))
        for key in ("source_svg", "edited_svg", "target_element_ids"):
            del observed[key]
        observed.update({"source_image": self.path("source.png"), "edited_image": self.path("edited.png"),
                         "reviewed_output": self.path("edited.png"),
                         "target_regions": [{"x": 0, "y": 0, "width": 10, "height": 10}]})
        self.assertTrue(label.verify_plan(plan, observed)["pass"])
        script_path = os.path.join(ROOT, "submissions/challenge-f2630d48/scripts/labelcheck.py")
        observed_path = self.write_json("observed.json", observed)
        process = subprocess.run([sys.executable, "-B", script_path, "plan", "--case", self.path("case.json"),
                                  "--out", self.path("cli-plan.json")], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 text=True, encoding="utf-8", errors="replace")
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        process = subprocess.run([sys.executable, "-B", script_path, "verify", "--plan", self.path("cli-plan.json"),
                                  "--observed", observed_path, "--out", self.path("label_audit.json")],
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        self.assertTrue(json.loads(process.stdout)["pass"])
        variants = []
        item = copy.deepcopy(observed); item["labels"][0]["text"] = "H2O (control; n = 3, 25 °C)"; variants.append(item)
        item = copy.deepcopy(observed); item["labels"][0]["language"] = "zh"; variants.append(item)
        item = copy.deepcopy(observed); item["extra_labels"] = ["old title"]; variants.append(item)
        item = copy.deepcopy(observed); item["labels"] = []; variants.append(item)
        item = copy.deepcopy(observed); del item["layout"]["occlusion"]; variants.append(item)
        item = copy.deepcopy(observed); item["layout"]["overlap"] = {"checked": True, "issues": ["x axis"]}; variants.append(item)
        for candidate in variants:
            self.assertFalse(label.verify_plan(plan, candidate)["pass"])

    def test_real_svg_without_target_map_is_explicitly_unverified(self):
        plan = self.make_plan()
        observed = self.observed(plan)
        report = label.verify_plan(plan, observed)
        self.assertFalse(report["pass"], json.dumps(report, ensure_ascii=False))
        self.assertEqual(report["label_text_source"], "unverified_missing_target_element_map")
        required = next(check for check in report["artifact_checks"]
                        if check["name"] == "svg_target_element_map_required")
        self.assertFalse(required["pass"])
        self.assertEqual(required["measured"]["status"], "unverified")
        self.assertTrue(required["measured"]["legacy_target_element_ids_retained"])
        self.assertTrue(required["measured"]["legacy_observed_labels_retained"])
        # Perfect legacy labels and a clean non-target DOM still cannot replace the map.
        self.assertTrue(next(check for check in report["checks"] if check["name"] == "exact_label_text")["pass"])
        self.assertTrue(next(check for check in report["artifact_checks"]
                             if check["name"] == "svg_non_target_dom_diff")["pass"])
        observed["target_element_map"] = {plan["labels"][0]["id"]: "title"}
        self.assertTrue(label.verify_plan(plan, observed)["pass"])

    def test_mapped_svg_inline_style_precedence_and_font_family_measurement(self):
        plan = self.make_plan()
        expected = plan["labels"][0]["expected"]
        observed = self.observed(plan)
        observed["target_element_map"] = {plan["labels"][0]["id"]: "title"}
        start = "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 200 100'><path id='curve' d='M0 0L10 10'/>"
        inline = (start + "<text id='title' xml:lang='en' x='10' y='20' display='none' "
                  "visibility='hidden' opacity='0' font-size='0' font-family='Wrong Font' "
                  "style='display:inline;visibility:visible;opacity:1;font-size:10;"
                  "font-family:DejaVu Sans'>" + expected + "</text></svg>")
        with open(self.path("edited-label.svg"), "w", encoding="utf-8") as handle:
            handle.write(inline)
        report = label.verify_plan(plan, observed)
        self.assertTrue(report["pass"], json.dumps(report, ensure_ascii=False))
        dom = next(check for check in report["artifact_checks"] if check["name"] == "svg_target_text_dom")
        self.assertEqual(dom["measured"]["labels"][0]["font_family"], "DejaVu Sans")

        visible_attributes = (inline.replace("display='none'", "display='inline'")
                              .replace("visibility='hidden'", "visibility='visible'")
                              .replace("opacity='0'", "opacity='1'")
                              .replace("font-size='0'", "font-size='10'"))
        for style_name, bad_value in (("display", "none"), ("visibility", "hidden"),
                                      ("opacity", "0"), ("font-size", "0")):
            with self.subTest(inline_hidden=style_name):
                good_value = {"display": "inline", "visibility": "visible",
                              "opacity": "1", "font-size": "10"}[style_name]
                hidden = visible_attributes.replace("%s:%s" % (style_name, good_value),
                                                    "%s:%s" % (style_name, bad_value))
                with open(self.path("edited-label.svg"), "w", encoding="utf-8") as handle:
                    handle.write(hidden)
                report = label.verify_plan(plan, observed)
                self.assertFalse(report["pass"])
                self.assertFalse(next(check for check in report["artifact_checks"]
                                      if check["name"] == "svg_target_text_dom")["pass"])
        with open(self.path("edited-label.svg"), "w", encoding="utf-8") as handle:
            handle.write(visible_attributes.replace("font-family:DejaVu Sans", "font-family:Wrong Font"))
        report = label.verify_plan(plan, observed)
        self.assertTrue(report["pass"], json.dumps(report, ensure_ascii=False))
        dom = next(check for check in report["artifact_checks"] if check["name"] == "svg_target_text_dom")
        self.assertEqual(dom["measured"]["labels"][0]["font_family"], "Wrong Font")

    def test_bitmap_mask_inside_passes_and_outside_change_fails(self):
        from PIL import Image
        plan = self.make_plan()
        source = Image.new("RGBA", (40, 20), "white")
        edited = source.copy()
        edited.putpixel((2, 2), (0, 0, 0, 255))
        edited.putpixel((3, 2), (0, 0, 0, 255))
        source.save(self.path("source.png"))
        edited.save(self.path("edited.png"))
        observed = self.observed(plan)
        for key in ("source_svg", "edited_svg", "target_element_ids"):
            del observed[key]
        observed.update({"source_image": self.path("source.png"), "edited_image": self.path("edited.png"),
                         "target_regions": [{"x": 0, "y": 0, "width": 10, "height": 10}], "tolerance": 0})
        report = label.verify_plan(plan, observed)
        self.assertTrue(report["pass"], json.dumps(report, ensure_ascii=False))
        diff = next(check for check in report["artifact_checks"] if check["name"] == "bitmap_non_target_diff")
        self.assertEqual(diff["measured"]["non_target_different_pixels"], 0)
        edited.putpixel((20, 5), (0, 0, 0, 255))
        edited.save(self.path("edited.png"))
        report = label.verify_plan(plan, observed)
        self.assertFalse(report["pass"])
        diff = next(check for check in report["artifact_checks"] if check["name"] == "bitmap_non_target_diff")
        self.assertEqual(diff["measured"]["non_target_different_pixels"], 1)
        self.assertGreater(diff["measured"]["non_target_different_ratio"], 0)
        bad_region = copy.deepcopy(observed)
        bad_region["target_regions"] = [{"x": 35, "y": 0, "width": 10, "height": 10}]
        self.assertFalse(label.verify_plan(plan, bad_region)["pass"])
        missing = copy.deepcopy(observed)
        missing["edited_image"] = self.path("missing.png")
        self.assertFalse(label.verify_plan(plan, missing)["pass"])
        full_mask = copy.deepcopy(observed)
        full_mask["target_regions"] = [{"x": 0, "y": 0, "width": 40, "height": 20}]
        self.assertFalse(label.verify_plan(plan, full_mask)["pass"])
        excessive_tolerance = copy.deepcopy(observed)
        excessive_tolerance["tolerance"] = 255
        self.assertFalse(label.verify_plan(plan, excessive_tolerance)["pass"])

    def test_svg_target_text_passes_and_non_target_path_fails(self):
        plan = self.make_plan()
        observed = self.observed(plan)
        observed["target_element_map"] = {plan["labels"][0]["id"]: "title"}
        report = label.verify_plan(plan, observed)
        self.assertTrue(report["pass"], json.dumps(report, ensure_ascii=False))
        diff = next(check for check in report["artifact_checks"] if check["name"] == "svg_non_target_dom_diff")
        self.assertTrue(diff["pass"])
        self.assertFalse(diff["measured"]["non_target_changed"])
        with open(self.path("edited-label.svg"), "w", encoding="utf-8") as handle:
            handle.write("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 200 100'>"
                         "<path id='curve' d='M0 0L20 20'/><text id='title'>H₂O (control; n = 3, 25 °C)</text></svg>")
        report = label.verify_plan(plan, observed)
        self.assertFalse(report["pass"])
        diff = next(check for check in report["artifact_checks"] if check["name"] == "svg_non_target_dom_diff")
        self.assertTrue(diff["measured"]["non_target_changed"])
        declarations_only = self.observed(plan)
        for key in ("source_svg", "edited_svg", "target_element_ids"):
            del declarations_only[key]
        report = label.verify_plan(plan, declarations_only)
        self.assertFalse(report["pass"])
        self.assertTrue(any(check["name"] == "artifact_evidence" and not check["pass"]
                            for check in report["artifact_checks"]))

    def test_tspan_tail_is_non_target_and_empty_boxes_fail(self):
        plan = self.make_plan()
        with open(self.path("source-label.svg"), "w", encoding="utf-8") as handle:
            handle.write("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 200 100'>"
                         "<text id='fixed'>A<tspan id='target'>Old</tspan>UNCHANGED</text></svg>")
        with open(self.path("edited-label.svg"), "w", encoding="utf-8") as handle:
            handle.write("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 200 100'>"
                         "<text id='fixed'>A<tspan id='target'>New</tspan>CHANGED</text></svg>")
        observed = self.observed(plan)
        observed["target_element_ids"] = ["target"]
        observed["target_element_map"] = {plan["labels"][0]["id"]: "target"}
        report = label.verify_plan(plan, observed)
        self.assertFalse(report["pass"])
        diff = next(check for check in report["artifact_checks"] if check["name"] == "svg_non_target_dom_diff")
        self.assertTrue(diff["measured"]["non_target_changed"])
        clean = self.observed(self.make_plan())
        clean["target_element_map"] = {plan["labels"][0]["id"]: "title"}
        clean["label_boxes"] = []
        report = label.verify_plan(plan, clean)
        self.assertFalse(report["pass"])
        self.assertTrue(any(check["name"] == "label_box_bounds" and not check["pass"]
                            for check in report["artifact_checks"]))

    def test_nonzero_viewbox_origin_is_respected(self):
        plan = self.make_plan()
        for path, text in ((self.path("source-label.svg"), "old title"),
                           (self.path("edited-label.svg"), "H₂O (control; n = 3, 25 °C)")):
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("<svg xmlns='http://www.w3.org/2000/svg' viewBox='100 100 200 100'>"
                             "<path id='curve' d='M100 100L110 110'/><text id='title' xml:lang='en'>" + text + "</text></svg>")
        observed = self.observed(plan)
        observed["target_element_map"] = {plan["labels"][0]["id"]: "title"}
        observed["label_boxes"] = [{"id": "title", "x": 100, "y": 100, "width": 50, "height": 20, "font_size": 12}]
        report = label.verify_plan(plan, observed)
        self.assertTrue(report["pass"], json.dumps(report, ensure_ascii=False))

    def test_label_boxes_overlap_and_canvas_checks(self):
        plan = self.make_plan()
        observed = self.observed(plan)
        observed["target_element_map"] = {plan["labels"][0]["id"]: "title"}
        observed["min_font_size"] = 8
        observed["label_boxes"] = [
            {"id": "title", "x": 5, "y": 5, "width": 80, "height": 15, "font_size": 10},
            {"id": "axis", "x": 100, "y": 60, "width": 50, "height": 15, "font_size": 9},
        ]
        self.assertTrue(label.verify_plan(plan, observed)["pass"])
        observed["label_boxes"][1].update({"x": 75, "y": 10})
        report = label.verify_plan(plan, observed)
        self.assertFalse(report["pass"])
        overlap = next(check for check in report["artifact_checks"] if check["name"] == "label_box_overlap")
        self.assertFalse(overlap["pass"])
        self.assertEqual(overlap["measured"]["overlap_pairs"][0]["ids"], ["title", "axis"])

    def test_target_element_map_real_dom_adversaries_and_data_bbox_overlap(self):
        plan = self.make_plan()
        expected = plan["labels"][0]["expected"]
        source = "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 200 100'><path id='curve' d='M0 0L10 10'/><text id='title-node'>old title</text></svg>"
        edited = "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 200 100'><path id='curve' d='M0 0L10 10'/><text id='title-node' xml:lang='en'>" + expected + "</text></svg>"
        with open(self.path("source-label.svg"), "w", encoding="utf-8") as handle:
            handle.write(source)
        with open(self.path("edited-label.svg"), "w", encoding="utf-8") as handle:
            handle.write(edited)
        mapped = self.observed(plan)
        mapped["target_element_map"] = {plan["labels"][0]["id"]: "title-node"}
        mapped["target_element_ids"] = ["title-node"]
        report = label.verify_plan(plan, mapped)
        self.assertTrue(report["pass"], json.dumps(report, ensure_ascii=False))
        self.assertEqual(report["label_text_source"], "edited_svg_real_dom")
        without_observed_labels = copy.deepcopy(mapped)
        del without_observed_labels["labels"]
        del without_observed_labels["target_element_ids"]
        self.assertTrue(label.verify_plan(plan, without_observed_labels)["pass"])

        # The forged observation says expected, but the real edited DOM is wrong.
        with open(self.path("edited-label.svg"), "w", encoding="utf-8") as handle:
            handle.write(edited.replace(expected, "SVG ACTUAL TEXT IS WRONG"))
        forged = label.verify_plan(plan, mapped)
        self.assertFalse(forged["pass"])
        self.assertFalse(next(check for check in forged["checks"] if check["name"] == "exact_label_text")["pass"])
        with open(self.path("edited-label.svg"), "w", encoding="utf-8") as handle:
            handle.write(edited.replace("xml:lang='en'", "xml:lang='zh'"))
        wrong_language = label.verify_plan(plan, mapped)
        self.assertFalse(wrong_language["pass"])
        self.assertFalse(next(check for check in wrong_language["checks"] if check["name"] == "requested_languages_only")["pass"])
        for name, mutated_svg in (
            ("hidden", edited.replace("xml:lang='en'", "xml:lang='en' display='none'")),
            ("duplicate", edited.replace("</svg>", "<text id='title-node' xml:lang='en'>" + expected + "</text></svg>")),
        ):
            with self.subTest(name=name):
                with open(self.path("edited-label.svg"), "w", encoding="utf-8") as handle:
                    handle.write(mutated_svg)
                report = label.verify_plan(plan, mapped)
                self.assertFalse(report["pass"])
                self.assertFalse(next(check for check in report["artifact_checks"]
                                      if check["name"] == "svg_target_text_dom")["pass"])
        missing_map = copy.deepcopy(mapped)
        missing_map["target_element_map"] = {}
        self.assertFalse(label.verify_plan(plan, missing_map)["pass"])
        inconsistent = copy.deepcopy(mapped)
        inconsistent["target_element_ids"] = ["another-node"]
        self.assertFalse(label.verify_plan(plan, inconsistent)["pass"])

        # Two mapped labels with explicit SVG declarations drive real overlap checks.
        two_case = {
            "case_id": "two-label-map", "target_language": "en",
            "replacements": [
                {"id": "title-plan", "from": "old title", "to": "New title"},
                {"id": "axis-plan", "from": "old axis", "to": "Axis label"},
            ],
        }
        two_plan = label.build_plan(self.write_json("two-map-case.json", two_case))
        two_source = "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 200 100'><path id='curve' d='M0 0L10 10'/><text id='title-node'>old title</text><text id='axis-node'>old axis</text></svg>"
        with open(self.path("source-label.svg"), "w", encoding="utf-8") as handle:
            handle.write(two_source)
        two_observed = self.observed(two_plan)
        two_observed["target_element_map"] = {"title-plan": "title-node", "axis-plan": "axis-node"}
        two_observed["target_element_ids"] = ["title-node", "axis-node"]
        # Deliberately false Agent boxes cannot supersede the explicit SVG declarations.
        two_observed["label_boxes"] = [
            {"id": "title-node", "x": 10, "y": 10, "width": 40, "height": 15, "font_size": 10},
            {"id": "axis-node", "x": 100, "y": 60, "width": 40, "height": 15, "font_size": 10},
        ]
        two_edited = "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 200 100'><path id='curve' d='M0 0L10 10'/><text id='title-node' xml:lang='en' x='15' y='15' font-size='10' data-bbox='10,10,50,20'>New title</text><text id='axis-node' xml:lang='en' x='45' y='20' font-size='10' bbox='40 15 50 20'>Axis label</text></svg>"
        with open(self.path("edited-label.svg"), "w", encoding="utf-8") as handle:
            handle.write(two_edited)
        overlap = label.verify_plan(two_plan, two_observed)
        self.assertFalse(overlap["pass"], json.dumps(overlap, ensure_ascii=False))
        box_overlap = next(check for check in overlap["artifact_checks"] if check["name"] == "label_box_overlap")
        self.assertEqual(box_overlap["measured"]["source"], "svg_data_bbox")
        self.assertEqual(box_overlap["measured"]["overlap_pairs"][0]["ids"], ["title-node", "axis-node"])
        self.assertTrue(all(box["source"] == "svg_data_bbox" for box in overlap["derived_label_boxes"]))
        with open(self.path("edited-label.svg"), "w", encoding="utf-8") as handle:
            handle.write(two_edited.replace("x='45' y='20'", "x='105' y='65'")
                                    .replace("40 15 50 20", "100 60 50 20"))
        clean = label.verify_plan(two_plan, two_observed)
        self.assertTrue(clean["pass"], json.dumps(clean, ensure_ascii=False))
        anchors = next(check for check in clean["artifact_checks"] if check["name"] == "svg_data_bbox_anchors")
        self.assertTrue(anchors["pass"])
        self.assertFalse(anchors["measured"]["renderer_computed"])
        self.assertEqual(anchors["measured"]["duplicate_anchor_pairs"], [])

    def test_data_bbox_requires_parseable_anchor_inside_declaration(self):
        plan = self.make_plan()
        expected = plan["labels"][0]["expected"]
        observed = self.observed(plan)
        observed["target_element_map"] = {plan["labels"][0]["id"]: "title"}
        template = ("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 200 100'>"
                    "<path id='curve' d='M0 0L10 10'/><text id='title' xml:lang='en' %s "
                    "font-size='10' data-bbox='10,10,50,20'>" + expected + "</text></svg>")
        for name, anchor in (("outside", "x='90' y='20'"), ("missing", ""),
                             ("malformed", "x='not-a-number' y='20'")):
            with self.subTest(anchor=name):
                with open(self.path("edited-label.svg"), "w", encoding="utf-8") as handle:
                    handle.write(template % anchor)
                report = label.verify_plan(plan, observed)
                self.assertFalse(report["pass"], json.dumps(report, ensure_ascii=False))
                check = next(check for check in report["artifact_checks"]
                             if check["name"] == "svg_data_bbox_anchors")
                self.assertFalse(check["pass"])
                self.assertTrue(check["measured"]["failures"])
                self.assertFalse(check["measured"]["renderer_computed"])
        with open(self.path("edited-label.svg"), "w", encoding="utf-8") as handle:
            handle.write(template % "x='15' y='20'")
        report = label.verify_plan(plan, observed)
        self.assertTrue(report["pass"], json.dumps(report, ensure_ascii=False))
        check = next(check for check in report["artifact_checks"] if check["name"] == "svg_data_bbox_anchors")
        self.assertTrue(check["measured"]["anchors"][0]["inside_declared_bbox"])

    def test_coincident_direct_text_anchors_fail_despite_separate_boxes(self):
        case = {"case_id": "same-anchor-text", "target_language": "en", "replacements": [
            {"id": "title-plan", "from": "old title", "to": "New title"},
            {"id": "axis-plan", "from": "old axis", "to": "Axis label"},
        ]}
        plan = label.build_plan(self.write_json("same-anchor-text-case.json", case))
        observed = self.observed(plan)
        observed["target_element_map"] = {"title-plan": "title-node", "axis-plan": "axis-node"}
        observed["target_element_ids"] = ["title-node", "axis-node"]
        source = ("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 200 100'>"
                  "<text id='title-node' x='20' y='20'>old title</text>"
                  "<text id='axis-node' x='20' y='20'>old axis</text></svg>")
        edited = ("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 200 100'>"
                  "<text id='title-node' xml:lang='en' x='20' y='20' font-size='10' data-bbox='0,0,20,20'>New title</text>"
                  "<text id='axis-node' xml:lang='en' x='20' y='20' font-size='10' data-bbox='20,20,40,20'>Axis label</text></svg>")
        for path, content in ((self.path("source-label.svg"), source), (self.path("edited-label.svg"), edited)):
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(content)
        report = label.verify_plan(plan, observed)
        self.assertFalse(report["pass"], json.dumps(report, ensure_ascii=False))
        overlap = next(check for check in report["artifact_checks"] if check["name"] == "label_box_overlap")
        self.assertTrue(overlap["pass"], json.dumps(overlap, ensure_ascii=False))
        anchors = next(check for check in report["artifact_checks"] if check["name"] == "svg_data_bbox_anchors")
        self.assertFalse(anchors["pass"])
        self.assertEqual(len(anchors["measured"]["duplicate_anchor_pairs"]), 1)
        self.assertTrue(all(item["inside_declared_bbox"] for item in anchors["measured"]["anchors"]))

    def test_coincident_tspan_parent_text_anchors_fail_despite_separate_boxes(self):
        case = {"case_id": "same-anchor-tspan", "target_language": "en", "replacements": [
            {"id": "title-plan", "from": "old title", "to": "New title"},
            {"id": "axis-plan", "from": "old axis", "to": "Axis label"},
        ]}
        plan = label.build_plan(self.write_json("same-anchor-tspan-case.json", case))
        observed = self.observed(plan)
        observed["target_element_map"] = {"title-plan": "title-node", "axis-plan": "axis-node"}
        observed["target_element_ids"] = ["title-node", "axis-node"]
        source = ("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 200 100'>"
                  "<text id='title-parent' x='20' y='20' font-size='10'><tspan id='title-node'>old title</tspan></text>"
                  "<text id='axis-parent' x='20' y='20' font-size='10'><tspan id='axis-node'>old axis</tspan></text></svg>")
        edited = ("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 200 100'>"
                  "<text id='title-parent' x='20' y='20' font-size='10'><tspan id='title-node' xml:lang='en' data-bbox='0,0,20,20'>New title</tspan></text>"
                  "<text id='axis-parent' x='20' y='20' font-size='10'><tspan id='axis-node' xml:lang='en' bbox='20 20 40 20'>Axis label</tspan></text></svg>")
        for path, content in ((self.path("source-label.svg"), source), (self.path("edited-label.svg"), edited)):
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(content)
        report = label.verify_plan(plan, observed)
        self.assertFalse(report["pass"], json.dumps(report, ensure_ascii=False))
        overlap = next(check for check in report["artifact_checks"] if check["name"] == "label_box_overlap")
        self.assertTrue(overlap["pass"], json.dumps(overlap, ensure_ascii=False))
        anchors = next(check for check in report["artifact_checks"] if check["name"] == "svg_data_bbox_anchors")
        self.assertFalse(anchors["pass"])
        self.assertEqual(len(anchors["measured"]["duplicate_anchor_pairs"]), 1)
        self.assertTrue(all(item["inside_declared_bbox"] for item in anchors["measured"]["anchors"]))
        self.assertEqual([(item["x_source_element_id"], item["y_source_element_id"])
                          for item in anchors["measured"]["anchors"]],
                         [("title-parent", "title-parent"), ("axis-parent", "axis-parent")])

    def test_invalid_plan_schema_cannot_be_ignored(self):
        plan = self.make_plan()
        observed = self.observed(plan)
        invalid = [
            [{"expected": "Required label", "language": "en"}],
            ["not-an-object"],
            [{"id": "missing-expected", "language": "en"}],
            [{"id": "wrong-language", "expected": "标签", "language": "zh"}],
        ]
        for labels in invalid:
            candidate = copy.deepcopy(plan)
            candidate["labels"] = labels
            observed["labels"] = []
            report = label.verify_plan(candidate, observed)
            self.assertFalse(report["pass"], json.dumps(report, ensure_ascii=False))
            self.assertTrue(any(check["name"] == "plan_label_schema" and not check["pass"]
                                for check in report["checks"]))

    def test_bilingual_plan_copies_text_and_refuses_missing_source_table(self):
        case = {
            "case_id": "bilingual-synthetic", "target_language": "中英双语",
            "bilingual_labels": [{"id": "dose", "zh": "剂量 (mg·kg⁻¹)", "en": "Dose (mg·kg⁻¹)"}],
        }
        plan = label.build_plan(self.write_json("bilingual.json", case))
        self.assertEqual(plan["target_languages"], ["zh", "en"])
        self.assertEqual([row["expected"] for row in plan["labels"]], ["剂量 (mg·kg⁻¹)", "Dose (mg·kg⁻¹)"])
        markdown_dir = self.path("markdown-input")
        os.makedirs(markdown_dir)
        self.write_json("markdown-input/case.json", {"case_id": "markdown-synthetic"})
        with open(os.path.join(markdown_dir, "task.md"), "w", encoding="utf-8") as handle:
            handle.write("Target language: Chinese and English\n\n"
                         "| ID | 中文 | English |\n|---|---|---|\n"
                         "| dose | 剂量 (mg) | Dose (mg) |\n")
        markdown_plan = label.build_plan(markdown_dir)
        self.assertEqual([row["expected"] for row in markdown_plan["labels"]], ["剂量 (mg)", "Dose (mg)"])
        with self.assertRaises(ValueError):
            label.build_plan(self.write_json("empty.json", {"case_id": "none", "target_language": "en"}))


class ExportArtworkAudit(TempCase):
    def setUp(self):
        super().setUp()
        self.source = self.path("figure_source.py")
        with open(self.source, "w", encoding="utf-8") as handle:
            handle.write(
                "import matplotlib.pyplot as plt\n"
                "def make_figure():\n"
                "    fig, ax = plt.subplots(figsize=(1.6, 1.2))\n"
                "    ax.plot([0, 1], [1, 0])\n"
                "    ax.set_title('synthetic')\n"
                "    return fig\n")

    def run_export(self, config, name):
        config_path = self.write_json(name + ".json", config)
        out = self.path(name + "-out")
        report = export.export_artwork(config_path, self.source, out)
        self.assertTrue(os.path.isfile(os.path.join(out, "preflight.json")))
        return report, out

    def test_exact_positional_cli_and_three_real_formats(self):
        configurations = {
            "tiff": {"file_name": "audit.tif", "format": "tif", "width_mm": 40.64, "height_mm": 30.48,
                     "dpi": 100, "color_mode": "grayscale", "compression": "deflate", "max_file_size_bytes": 1000000},
            "pdf": {"file_name": "audit.pdf", "format": "pdf", "figsize": [1.6, 1.2], "require_embedded_fonts": True},
            "eps": {"file_name": "audit.eps", "format": "eps", "size": [1.6, 1.2]},
        }
        for fmt, config in configurations.items():
            with self.subTest(fmt=fmt):
                report, out = self.run_export(config, fmt)
                self.assertTrue(report["all_pass"], json.dumps(report, ensure_ascii=False))
                self.assertTrue(all("required" in check and "measured" in check and "pass" in check
                                    for check in report["checks"]))
                self.assertTrue(all(not item["executed"] and item["pass"] is None for item in report["unexecuted_checks"]))
                self.assertGreater(os.path.getsize(os.path.join(out, config["file_name"])), 0)
        # Exercise the required three-positional-argument command, not only the Python function.
        config_path = self.write_json("cli.json", {"file_name": "cli.pdf", "format": "pdf", "figsize": [1.6, 1.2]})
        out = self.path("cli-out")
        process = subprocess.run([sys.executable, "-B",
                                  os.path.join(ROOT, "submissions/challenge-aa714625/scripts/export_artwork.py"),
                                  config_path, self.source, out], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 text=True, encoding="utf-8", errors="replace")
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        self.assertTrue(json.loads(process.stdout)["all_pass"])

    def test_failure_still_writes_preflight_and_nonzero_cli(self):
        bad, out = self.run_export({"file_name": "bad.eps", "format": "eps", "figsize": [1, 1], "transparent": True}, "bad-eps")
        self.assertFalse(bad["all_pass"])
        self.assertTrue(bad["errors"])
        cli_out = self.path("bad-cli-out")
        process = subprocess.run([sys.executable, "-B",
                                  os.path.join(ROOT, "submissions/challenge-aa714625/scripts/export_artwork.py"),
                                  self.path("bad-eps.json"), self.source, cli_out],
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 text=True, encoding="utf-8", errors="replace")
        self.assertNotEqual(process.returncode, 0, process.stdout + process.stderr)
        self.assertFalse(json.loads(process.stdout)["all_pass"])
        self.assertTrue(os.path.isfile(os.path.join(cli_out, "preflight.json")))
        traversal, out = self.run_export({"file_name": "../escape.pdf", "format": "pdf", "figsize": [1, 1]}, "escape")
        self.assertFalse(traversal["all_pass"])
        too_small, out = self.run_export({"file_name": "small.tiff", "format": "tiff", "figsize": [1, 1],
                                          "dpi": 50, "max_bytes": 10}, "small")
        self.assertFalse(too_small["all_pass"])
        self.assertTrue(any(check["name"] == "maximum_file_bytes" and check["pass"] is False for check in too_small["checks"]),
                        json.dumps(too_small, ensure_ascii=True))
        # A missing requested font must fail instead of silently exporting with a fallback.
        missing_font, out = self.run_export({
            "file_name": "missing-font.pdf", "format": "pdf", "figsize": [1.6, 1.2],
            "font_family": "Definitely_No_Such_BUCT_Font_12345", "require_embedded_fonts": True,
        }, "missing-font")
        self.assertFalse(missing_font["all_pass"])
        self.assertTrue(missing_font["errors"])
        self.assertIn("font_family is unavailable", missing_font["errors"][0]["message"])
        valid_font, out = self.run_export({
            "file_name": "valid-font.pdf", "format": "pdf", "figsize": [1.6, 1.2],
            "font_family": "DejaVu Sans", "require_embedded_fonts": True,
        }, "valid-font")
        self.assertTrue(valid_font["all_pass"], json.dumps(valid_font, ensure_ascii=False))
        self.assertTrue(any(check["name"] == "pdf_requested_font_identity" and check["pass"]
                            for check in valid_font["checks"]))
        wrong_source = self.path("wrong.py")
        with open(wrong_source, "w", encoding="utf-8") as handle:
            handle.write("def make_figure():\n    return None\n")
        config = self.write_json("wrong.json", {"file_name": "wrong.pdf", "format": "pdf", "figsize": [1, 1]})
        report = export.export_artwork(config, wrong_source, self.path("wrong-out"))
        self.assertFalse(report["all_pass"])
        self.assertIn("Figure", report["errors"][0]["message"])


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    stream = io.StringIO()
    result = unittest.TextTestRunner(stream=stream, verbosity=2).run(suite)
    details = [stream.getvalue()] if not result.wasSuccessful() else []
    print(json.dumps({"ok": result.wasSuccessful(), "tests_run": result.testsRun,
                      "failures": len(result.failures), "errors": len(result.errors),
                      "details": details}, ensure_ascii=True, indent=2))
    sys.exit(0 if result.wasSuccessful() else 1)
