#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Focused synthetic regressions for challenge-f35e4ca5/scripts/chartparse.py.

These are not formal competition cases and make no platform-score claim.
Run: python tests/audit_chartparse.py
"""
import argparse
import csv
import importlib.util
import json
import os
import tempfile
import unittest

import numpy as np
from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "submissions", "challenge-f35e4ca5", "scripts", "chartparse.py")
spec = importlib.util.spec_from_file_location("chartparse_under_audit", SCRIPT)
cp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cp)


class ChartparseAudit(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="audit_chartparse_")

    def tearDown(self):
        self.tmp.cleanup()

    def path(self, name):
        return os.path.join(self.tmp.name, name)

    def write_json(self, name, value):
        path = self.path(name)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(value, f, allow_nan=False)
        return path

    def calibration(self, name="calib.json", x_scale="linear"):
        if x_scale == "log10":
            xrefs = [{"pix": 10, "value": 1}, {"pix": 110, "value": 100}]
        else:
            xrefs = [{"pix": 10, "value": 0}, {"pix": 110, "value": 100}]
        return self.write_json(name, {
            "plot_box_xyxy": [10, 10, 110, 90],
            "axes": {
                "x": cp._fit(x_scale, xrefs),
                "y": cp._fit("linear", [{"pix": 90, "value": 0}, {"pix": 10, "value": 100}]),
            },
        })

    def digitize(self, image, calibration, series, name="series.json", out="out"):
        image_path = self.path(name + ".png")
        image.save(image_path)
        series_path = self.write_json(name, series)
        out_dir = self.path(out)
        rc = cp.cmd_digitize(argparse.Namespace(image=image_path, calib=calibration,
                                                series=series_path, out=out_dir, overlay=False))
        self.assertEqual(rc, 0)
        with open(os.path.join(out_dir, "digitized.json"), encoding="utf-8") as f:
            return json.load(f)

    def test_calibration_rejects_bad_axes_and_reports_data_residuals(self):
        fit = cp._fit("log10", [{"pix": 0, "value": 1},
                                {"pix": 50, "value": 12},
                                {"pix": 100, "value": 100}])
        self.assertGreater(fit["max_abs_residual"], 0)
        self.assertEqual(fit["max_abs_residual"], max(abs(v) for v in fit["value_residual"]))
        self.assertAlmostEqual(cp.apply_calib(cp._fit("log10", [
            {"pix": 0, "value": 100}, {"pix": 100, "value": 1}]), 50), 10)
        with self.assertRaisesRegex(ValueError, "scale"):
            cp._fit("log", [{"pix": 0, "value": 1}, {"pix": 1, "value": 10}])
        with self.assertRaisesRegex(ValueError, "finite"):
            cp._fit("linear", [{"pix": 0, "value": 1}, {"pix": 1, "value": float("nan")}])
        with self.assertRaisesRegex(ValueError, "positive"):
            cp._fit("log10", [{"pix": 0, "value": 0}, {"pix": 1, "value": 10}])

    def test_log_line_invalid_and_outside_x_are_not_crashes_or_values(self):
        cal = self.calibration(x_scale="log10")
        im = Image.new("RGB", (120, 100), "white")
        d = ImageDraw.Draw(im)
        d.line((60, 40, 60, 60), fill="#ff0000", width=1)
        result = self.digitize(im, cal, {"mode": "line", "series": [{
            "name": "logline", "color": "#ff0000", "tol": 20,
            "target_x": [0, 10, 1000], "window_px": 0,
        }]})
        points = result["series"][0]["points"]
        self.assertEqual([p["status"] for p in points],
                         ["invalid_target_x", "ok", "out_of_plot_box"])
        self.assertIsNone(points[0]["value"])
        self.assertAlmostEqual(points[1]["value"], 50)
        self.assertGreater(points[1]["value_uncertainty"], 0)
        self.assertIsNone(points[2]["value"])

    def test_overlapping_series_colours_have_one_owner_and_ties_are_unread(self):
        cal = self.calibration()
        im = Image.new("RGB", (120, 100), "white")
        d = ImageDraw.Draw(im)
        for x, colour in [(40, "#ff0000"), (55, "#c00040"), (65, "#4000c0"),
                          (70, "#800080"), (80, "#0000ff")]:
            d.line((x, 40, x, 60), fill=colour, width=1)
        target_x = [cp.apply_calib(cp.vk.read_json(cal)["axes"]["x"], x)
                    for x in (40, 55, 65, 70, 80)]
        result = self.digitize(im, cal, {"mode": "line", "series": [
            {"name": "red", "color": "#ff0000", "tol": 200,
             "target_x": target_x, "window_px": 0},
            {"name": "blue", "color": "#0000ff", "tol": 200,
             "target_x": target_x, "window_px": 0},
        ]})
        red, blue = result["series"]
        self.assertEqual([p["status"] for p in red["points"]],
                         ["ok", "ok", "no_pixel_match", "no_pixel_match", "no_pixel_match"])
        self.assertEqual([p["status"] for p in blue["points"]],
                         ["no_pixel_match", "no_pixel_match", "ok", "no_pixel_match", "ok"])
        self.assertGreater(red["color_overlap"]["overlap_pixels"], 0)
        self.assertGreater(red["color_overlap"]["ambiguous_pixels"], 0)

    def test_scatter_boundary_and_bar_emit_pixel_evidence_and_uncertainty(self):
        cal = self.calibration()
        scatter = Image.new("RGB", (120, 100), "white")
        d = ImageDraw.Draw(scatter)
        d.rectangle((10, 49, 12, 51), fill="#ff0000")
        d.rectangle((39, 39, 41, 41), fill="#ff0000")
        result = self.digitize(scatter, cal, {"mode": "scatter", "series": [{
            "name": "points", "color": "#ff0000", "tol": 20, "min_size": 3,
        }]}, name="scatter.json", out="scatter_out")
        points = result["series"][0]["points"]
        self.assertEqual(len(points), 2)
        boundary = min(points, key=lambda p: p["x_pix"])
        self.assertAlmostEqual(boundary["x_pix"], 11)  # full visible 3x3 marker centroid
        self.assertTrue(boundary["on_axis_boundary"])
        self.assertTrue(all(p["value_uncertainty"] > 0 for p in points))
        self.assertTrue(all("y_spread_px" in p for p in points))

        bars = Image.new("RGB", (120, 100), "white")
        d = ImageDraw.Draw(bars)
        d.rectangle((30, 40, 49, 88), fill="#ff0000")
        result = self.digitize(bars, cal, {"mode": "bar", "series": [{
            "name": "bars", "color": "#ff0000", "tol": 20, "gap_tol_px": 0,
        }]}, name="bar.json", out="bar_out")
        point = result["series"][0]["points"][0]
        self.assertAlmostEqual(point["value"], 62.5)
        self.assertAlmostEqual(point["value_uncertainty"], 0.625)
        self.assertEqual(point["n_pixels"], 20 * 49)
        csv_path = os.path.join(self.path("bar_out"), "series_bars.csv")
        with open(csv_path, encoding="utf-8", newline="") as f:
            row = next(csv.DictReader(f))
        self.assertTrue(row["x_pix_center"])
        self.assertTrue(row["y_pix_bottom"])
        self.assertTrue(row["width_px"])

    def test_bar_error_stem_is_separated_and_flagged(self):
        cal = self.calibration()
        bars = Image.new("RGB", (120, 100), "white")
        d = ImageDraw.Draw(bars)
        d.rectangle((30, 40, 49, 88), fill="#ff0000")
        d.line((39, 30, 39, 39), fill="#ff0000", width=1)
        d.line((35, 30, 44, 30), fill="#ff0000", width=1)
        result = self.digitize(bars, cal, {"mode": "bar", "series": [{
            "name": "with error bar", "color": "#ff0000", "tol": 20, "gap_tol_px": 0,
        }]}, name="bar_error.json", out="bar_error_out")
        point = result["series"][0]["points"][0]
        self.assertEqual(point["y_pix_top"], 40.0)
        self.assertAlmostEqual(point["value"], 62.5)
        self.assertAlmostEqual(point["value_alt_topmost"], 75.0)
        self.assertEqual(point["status"], "ok_with_above_bar_features")
        self.assertGreater(point["above_bar_pixels"], 0)
        self.assertAlmostEqual(point["value_uncertainty"], 12.5)

    def test_sanitised_series_names_do_not_collide(self):
        cal = self.calibration()
        im = Image.new("RGB", (120, 100), "white")
        d = ImageDraw.Draw(im)
        d.line((40, 40, 40, 60), fill="#ff0000", width=1)
        d.line((80, 40, 80, 60), fill="#0000ff", width=1)
        xcal = cp.vk.read_json(cal)["axes"]["x"]
        result = self.digitize(im, cal, {"mode": "line", "series": [
            {"name": "Group A", "color": "#ff0000", "tol": 20,
             "target_x": [cp.apply_calib(xcal, 40)], "window_px": 0},
            {"name": "Group-A", "color": "#0000ff", "tol": 20,
             "target_x": [cp.apply_calib(xcal, 80)], "window_px": 0},
        ]}, name="collision.json", out="collision_out")
        paths = [s["csv"] for s in result["series"]]
        self.assertEqual(len(set(paths)), 2)
        for rel in paths:
            self.assertTrue(os.path.exists(os.path.join(self.path("collision_out"), rel)))
        self.assertEqual(result["series"][0]["n_ok"], 1)
        self.assertEqual(result["series"][1]["n_ok"], 1)

    def test_xcheck_requires_x_tolerance_is_one_to_one_and_handles_zero(self):
        digitized = self.path("digitized.csv")
        table = self.path("table.csv")
        with open(digitized, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f); w.writerow(["x", "value", "status"])
            w.writerows([[0, 2, "ok"], [0, 3, "ok"], [50, 4, "ok"],
                         ["", "", "no_pixel_match"], [0, "nan", "ok"]])
        with open(table, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f); w.writerow(["time", "signal"])
            w.writerows([[0, 0], [0.1, 4], ["bad", 8]])

        def run(tol, output):
            rc = cp.cmd_xcheck(argparse.Namespace(digitized=digitized, table=table,
                                                  xcol="time", ycol="signal",
                                                  out=self.path(output), x_tol=tol))
            self.assertEqual(rc, 0)
            with open(self.path(output), encoding="utf-8") as f:
                return json.load(f)

        strict = run(None, "strict.json")
        self.assertEqual(strict["n_pairs"], 1)
        self.assertEqual(strict["n_unmatched_digitized"], 2)
        self.assertEqual(strict["n_unused_table_rows"], 1)
        self.assertEqual(strict["n_skipped_digitized_rows"], 2)
        self.assertEqual(strict["n_skipped_table_rows"], 1)
        self.assertIsNone(strict["pairs"][0]["rel_diff"])
        self.assertEqual(strict["pairs"][0]["rel_diff_status"], "undefined_table_zero")
        self.assertIsNone(strict["max_rel_diff"])
        self.assertEqual(strict["n_rel_pairs"], 0)

        tolerant = run(0.2, "tolerant.json")
        self.assertEqual(tolerant["n_pairs"], 2)
        self.assertEqual(tolerant["n_unmatched_digitized"], 1)
        self.assertEqual(tolerant["n_rel_pairs"], 1)
        self.assertEqual(len({p["table_row"] for p in tolerant["pairs"]}), 2)
        self.assertAlmostEqual(tolerant["pairs"][1]["x_abs_diff"], 0.1)
        with self.assertRaisesRegex(ValueError, "x_tol"):
            run(-0.1, "negative.json")


if __name__ == "__main__":
    unittest.main(verbosity=2)
