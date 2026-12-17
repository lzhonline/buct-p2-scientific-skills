#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Real-render, vector-color and glyph-coverage audits for artwork export.

Run from the repository root without creating bytecode caches:
    python -B tests/audit_export_render.py
Renderer/fontTools-dependent cases skip only when the optional dependency is absent.
"""
from __future__ import annotations

import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zlib
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXPORT_SCRIPT = os.path.join(ROOT, "submissions/challenge-aa714625/scripts/export_artwork.py")
spec = importlib.util.spec_from_file_location("buct_export_render_audit", EXPORT_SCRIPT)
export = importlib.util.module_from_spec(spec)
spec.loader.exec_module(export)


class ExportRenderAudit(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="audit_export_render_")
        self.tmp = self.temporary.name
        self.source = self.write_source("figure.py", (
            "import matplotlib.pyplot as plt\n"
            "def make_figure():\n"
            "    fig, ax = plt.subplots(figsize=(1.6, 1.2))\n"
            "    ax.plot([0, 1, 2], [0, 1, 0], color='#2255AA')\n"
            "    ax.set_title('synthetic')\n"
            "    ax.set_xlabel('x')\n"
            "    return fig\n"))

    def tearDown(self):
        self.temporary.cleanup()

    def path(self, name):
        return os.path.join(self.tmp, name)

    def write_source(self, name, content):
        path = self.path(name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(content)
        return path

    def run_export(self, config, name, source=None):
        config_path = self.path(name + ".json")
        with open(config_path, "w", encoding="utf-8") as handle:
            json.dump(config, handle, ensure_ascii=False, allow_nan=False)
        output = self.path(name + "-out")
        report = export.export_artwork(config_path, source or self.source, output)
        self.assertTrue(os.path.isfile(os.path.join(output, "preflight.json")))
        return report, output

    def check(self, report, name):
        matches = [item for item in report["checks"] if item["name"] == name]
        self.assertEqual(len(matches), 1, json.dumps(report, ensure_ascii=False))
        self.assertIn("required", matches[0])
        self.assertIn("measured", matches[0])
        self.assertIn("pass", matches[0])
        return matches[0]

    def test_pdf_pdftoppm_really_renders_first_page(self):
        if not export.find_pdftoppm():
            self.skipTest("pdftoppm is not installed")
        report, output = self.run_export(
            {"file_name": "render.pdf", "format": "pdf", "figsize": [1.6, 1.2]}, "render")
        self.assertTrue(report["all_pass"], json.dumps(report, ensure_ascii=False))
        rendered = self.check(report, "pdf_render")
        self.assertTrue(rendered["pass"])
        self.assertEqual(rendered["measured"]["renderer"], "pdftoppm")
        self.assertEqual(rendered["measured"]["returncode"], 0)
        self.assertTrue(rendered["measured"]["pillow_readable"])
        self.assertTrue(rendered["measured"]["nonblank"])
        self.assertIsNotNone(rendered["measured"]["content_bbox"])
        self.assertIn("edge_ink_fraction", rendered["measured"])
        edge = self.check(report, "pdf_render_edge_ink")
        self.assertFalse(edge["required"])
        self.assertIsNone(edge["pass"], "No default edge threshold may reject artwork")
        self.assertEqual(set(os.listdir(output)), {"render.pdf", "preflight.json"})

    def test_blank_figure_fails_real_render(self):
        if not (export.find_pdftoppm() or export.find_ghostscript()):
            self.skipTest("No PDF renderer is installed")
        blank = self.write_source("blank.py", (
            "import matplotlib.pyplot as plt\n"
            "def make_figure():\n"
            "    return plt.figure(figsize=(1.6, 1.2))\n"))
        report, _ = self.run_export(
            {"file_name": "blank.pdf", "format": "pdf", "figsize": [1.6, 1.2]}, "blank", blank)
        rendered = self.check(report, "pdf_render")
        self.assertTrue(rendered["measured"]["executed"])
        self.assertFalse(rendered["pass"])
        self.assertFalse(rendered["measured"]["nonblank"])
        self.assertIsNone(rendered["measured"]["content_bbox"])
        self.assertFalse(report["all_pass"])

    def test_pdf_rgb_measured_and_cmyk_without_converter_fails(self):
        rgb, _ = self.run_export(
            {"file_name": "rgb.pdf", "format": "pdf", "figsize": [1.6, 1.2], "color_mode": "RGB"}, "rgb")
        rgb_check = self.check(rgb, "pdf_color_mode")
        self.assertIn("DeviceRGB", rgb_check["measured"]["spaces"])
        self.assertTrue(rgb_check["pass"], json.dumps(rgb, ensure_ascii=False))
        self.assertTrue(rgb["all_pass"], json.dumps(rgb, ensure_ascii=False))
        with mock.patch.object(export, "find_ghostscript", return_value=None):
            cmyk, _ = self.run_export(
                {"file_name": "cmyk.pdf", "format": "pdf", "figsize": [1.6, 1.2], "color_mode": "CMYK"}, "cmyk")
        cmyk_check = self.check(cmyk, "pdf_color_mode")
        self.assertIn("DeviceRGB", cmyk_check["measured"]["spaces"])
        self.assertNotIn("DeviceCMYK", cmyk_check["measured"]["spaces"])
        self.assertFalse(cmyk_check["pass"])
        self.assertFalse(cmyk["all_pass"])
        self.assertTrue(any(item["name"] == "pdf_color_conversion" and not item["executed"]
                            for item in cmyk["unexecuted_checks"]))

    def test_require_render_with_missing_tools_fails_and_is_unexecuted(self):
        with mock.patch.object(export, "find_pdftoppm", return_value=None), \
                mock.patch.object(export, "find_ghostscript", return_value=None):
            report, _ = self.run_export(
                {"file_name": "required.pdf", "format": "pdf", "figsize": [1.6, 1.2],
                 "require_render": True}, "required-render")
        rendered = self.check(report, "pdf_render")
        self.assertTrue(rendered["required"])
        self.assertFalse(rendered["pass"])
        self.assertFalse(rendered["measured"]["executed"])
        self.assertFalse(report["all_pass"])
        self.assertTrue(any(item["name"] == "pdf_render" and item["pass"] is None and not item["executed"]
                            for item in report["unexecuted_checks"]))

    def test_requested_font_missing_glyph_fails(self):
        if importlib.util.find_spec("fontTools") is None:
            self.skipTest("fontTools is not installed")
        source = self.write_source("glyph.py", (
            "import matplotlib.pyplot as plt\n"
            "def make_figure():\n"
            "    fig, ax = plt.subplots(figsize=(1.6, 1.2))\n"
            "    ax.plot([0, 1], [0, 1])\n"
            "    ax.text(0.2, 0.8, '世界BUCT')\n"
            "    return fig\n"))
        report, _ = self.run_export(
            {"file_name": "glyph.pdf", "format": "pdf", "figsize": [1.6, 1.2],
             "font_family": "DejaVu Sans"}, "glyph", source)
        coverage = self.check(report, "font_glyph_coverage")
        self.assertTrue(coverage["required"])
        self.assertTrue(coverage["measured"]["executed"])
        self.assertFalse(coverage["pass"])
        missing = {row["character"] for row in coverage["measured"]["missing_characters"]}
        self.assertIn("世", missing)
        self.assertIn("界", missing)
        self.assertFalse(report["all_pass"])
        self.assertTrue(self.check(report, "pdf_requested_font_identity")["pass"],
                        "Existing BaseFont identity checking must remain in place")

    def test_pdf_scanner_ignores_font_payloads_and_literal_text(self):
        def stream_object(number, body, extra=b""):
            compressed = zlib.compress(body)
            return (str(number).encode() + b" 0 obj << /Length " + str(len(compressed)).encode() +
                    b" /Filter /FlateDecode " + extra + b" >> stream\n" + compressed + b"\nendstream endobj\n")
        data = (b"%PDF-1.4\n" + stream_object(1, b"0.1 0.2 0.3 rg") +
                stream_object(2, b"/DeviceCMYK 0 k", b"/Length1 123") + b"%%EOF")
        measured = export.vector_color_measurements(data, "pdf")
        self.assertEqual(measured["spaces"], ["DeviceRGB"], measured)
        self.assertTrue(export.requested_color_matches("RGB", measured))
        text_only = b"%PDF-1.4\n" + stream_object(3, b"0 g\nBT /F1 12 Tf (rg) Tj ET") + b"%%EOF"
        measured_text = export.vector_color_measurements(text_only, "pdf")
        self.assertEqual(measured_text["spaces"], ["DeviceGray"], measured_text)
        self.assertFalse(export.requested_color_matches("RGB", measured_text))
        actual_rgb = b"%PDF-1.4\n" + stream_object(4, b"0 g\nBT /F1 12 Tf (rg) Tj ET\n1 0 0 RG") + b"%%EOF"
        self.assertTrue(export.requested_color_matches("RGB", export.vector_color_measurements(actual_rgb, "pdf")))
        resource_name = b"%PDF-1.4\n" + stream_object(5, b"BT /rg 12 Tf (x) Tj ET") + b"%%EOF"
        measured_resource = export.vector_color_measurements(resource_name, "pdf")
        self.assertEqual(measured_resource["spaces"], [], measured_resource)
        self.assertFalse(export.requested_color_matches("RGB", measured_resource))

    def test_legacy_three_formats_and_positional_cli_do_not_regress(self):
        configurations = {
            "tiff": {"file_name": "legacy.tiff", "format": "tiff", "figsize": [1.6, 1.2],
                     "dpi": 100, "color_mode": "RGB", "compression": "lzw"},
            "pdf": {"file_name": "legacy.pdf", "format": "pdf", "figsize": [1.6, 1.2]},
            "eps": {"file_name": "legacy.eps", "format": "eps", "figsize": [1.6, 1.2]},
        }
        for fmt, config in configurations.items():
            with self.subTest(fmt=fmt):
                report, output = self.run_export(config, "legacy-" + fmt)
                self.assertTrue(report["all_pass"], json.dumps(report, ensure_ascii=False))
                self.assertEqual(set(os.listdir(output)), {config["file_name"], "preflight.json"})
                self.assertTrue(all("required" in item and "measured" in item and "pass" in item
                                    for item in report["checks"]))
        config_path = self.path("legacy-cli.json")
        with open(config_path, "w", encoding="utf-8") as handle:
            json.dump({"file_name": "cli.pdf", "format": "pdf", "figsize": [1.6, 1.2]}, handle)
        output = self.path("legacy-cli-out")
        process = subprocess.run([sys.executable, "-B", EXPORT_SCRIPT, config_path, self.source, output],
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                 encoding="utf-8", errors="replace")
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        self.assertTrue(json.loads(process.stdout)["all_pass"])


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    stream = io.StringIO()
    result = unittest.TextTestRunner(stream=stream, verbosity=2).run(suite)
    details = [stream.getvalue()] if not result.wasSuccessful() else []
    print(json.dumps({"ok": result.wasSuccessful(), "tests_run": result.testsRun,
                      "failures": len(result.failures), "errors": len(result.errors),
                      "skipped": len(result.skipped), "details": details}, ensure_ascii=True, indent=2))
    sys.exit(0 if result.wasSuccessful() else 1)
