#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Independent regression tests for the agent-6aefb2fd analysis package.

Run from bohrium/buct-p2:
  python -B tests/audit_data_analysis.py

Only stdlib is required. Matplotlib is optional; assertions accept its honest
fallback behaviour. NumPy/stdlib parity is asserted whenever NumPy is installed.
The 15 unittest cases include large-offset, mixed-scale and fold-local-CV OLS.
No test writes into the submission package.
"""
from __future__ import annotations

import importlib.util
import json
import math
import os
import sqlite3
import sys
import tempfile
import unittest
import zipfile

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(TESTS_DIR)
SCRIPTS = os.path.join(ROOT, "submissions", "agent-6aefb2fd", "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)
SPEC = importlib.util.spec_from_file_location("audit_agent_6aefb2fd_analyze", os.path.join(SCRIPTS, "analyze.py"))
analyze = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = analyze
SPEC.loader.exec_module(analyze)


def write_json(path, value):
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(value, handle, ensure_ascii=False)


def make_input(base, case_id):
    input_dir = os.path.join(base, "input")
    os.makedirs(input_dir)
    case_path = os.path.join(input_dir, "case.json")
    write_json(case_path, {"case_id": case_id, "output_contract": {"fields": {"figures": {"type": "array"}}}})
    return input_dir, case_path


def write_minimal_xlsx(path):
    """Six-row, two-group workbook with shared and inline strings."""
    rows = ['<row r="1"><c r="A1" t="inlineStr"><is><t>group</t></is></c>'
            '<c r="B1" t="inlineStr"><is><t>x</t></is></c>'
            '<c r="C1" t="inlineStr"><is><t>y</t></is></c></row>']
    for index in range(1, 7):
        shared = 0 if index <= 3 else 1
        excel_row = index + 1
        rows.append(
            '<row r="{row}"><c r="A{row}" t="s"><v>{shared}</v></c>'
            '<c r="B{row}"><v>{x}</v></c><c r="C{row}"><v>{y}</v></c></row>'.format(
                row=excel_row, shared=shared, x=index, y=2 * index + 1))
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(
            "[Content_Types].xml",
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            '<Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>'
            '</Types>')
        archive.writestr(
            "_rels/.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
            'Target="xl/workbook.xml"/></Relationships>')
        archive.writestr(
            "xl/workbook.xml",
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<sheets><sheet name="Data" sheetId="1" r:id="rId1"/></sheets></workbook>')
        archive.writestr(
            "xl/_rels/workbook.xml.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
            'Target="worksheets/sheet1.xml"/></Relationships>')
        archive.writestr(
            "xl/sharedStrings.xml",
            '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<si><t>A</t></si><si><r><t>B</t></r></si></sst>')
        archive.writestr(
            "xl/worksheets/sheet1.xml",
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<sheetData>' + "".join(rows) + '</sheetData></worksheet>')


class AnalysisAuditTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="audit_data_analysis_")
        self.base = self.temp.name

    def tearDown(self):
        self.temp.cleanup()

    def test_headerless_blank_duplicate_and_extra_cells(self):
        path = os.path.join(self.base, "wine_like.csv")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("1,2\n3,4\n\n3,4\n5,6\n")
        table = analyze.load_csv_like(path)
        self.assertFalse(table["header_present"])
        self.assertEqual(table["columns"], ["column_1", "column_2"])
        self.assertEqual(table["raw_row_count"], 5)
        cleaned = analyze.clean_table(table)
        self.assertEqual(cleaned["row_counts"], {
            "raw": 5, "after_empty_drop": 4, "after_dedup": 3, "duplicates_removed": 1})
        duplicate = next(entry for entry in cleaned["cleaning_log"] if entry["rule"] == "drop_exact_duplicate_rows")
        self.assertEqual(duplicate["row_index_1based"], [4])
        self.assertTrue(any(entry["rule"] == "infer_headerless_table" for entry in cleaned["cleaning_log"]))

        ragged_path = os.path.join(self.base, "ragged.csv")
        with open(ragged_path, "w", encoding="utf-8") as handle:
            handle.write("a,b\n1,2,3\n")
        ragged = analyze.load_csv_like(ragged_path)
        self.assertEqual(ragged["columns"], ["a", "b", "column_3"])
        self.assertEqual(ragged["rows"][0]["column_3"], "3")

    def test_single_numeric_column_preserves_first_observation_and_explicit_header(self):
        path = os.path.join(self.base, "single_numeric.csv")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("10\n20\n30\n")
        table = analyze.load_csv_like(path)
        self.assertFalse(table["header_present"])
        self.assertEqual(table["raw_row_count"], 3)
        self.assertEqual([row["column_1"] for row in table["rows"]], ["10", "20", "30"])
        headed = analyze.load_csv_like(path, header=True)
        self.assertTrue(headed["header_present"])
        self.assertEqual(headed["columns"], ["10"])
        self.assertEqual(headed["raw_row_count"], 2)
        explicit = analyze.load_csv_like(path, header=False)
        self.assertEqual(explicit["raw_row_count"], 3)

    def test_mixed_iris_like_headerless_and_explicit_header(self):
        headerless = os.path.join(self.base, "iris_headerless.csv")
        with open(headerless, "w", encoding="utf-8") as handle:
            handle.write("5.1,3.5,1.4,0.2,Iris-setosa\n"
                         "4.9,3.0,1.4,0.2,Iris-setosa\n"
                         "6.2,3.4,5.4,2.3,Iris-virginica\n")
        table = analyze.load_csv_like(headerless)
        self.assertFalse(table["header_present"])
        self.assertEqual(table["raw_row_count"], 3)
        self.assertEqual(table["rows"][0]["column_5"], "Iris-setosa")

        headed = os.path.join(self.base, "iris_headed.csv")
        with open(headed, "w", encoding="utf-8") as handle:
            handle.write("sepal_length,sepal_width,petal_length,petal_width,class\n"
                         "5.1,3.5,1.4,0.2,Iris-setosa\n"
                         "4.9,3.0,1.4,0.2,Iris-setosa\n")
        table = analyze.load_csv_like(headed)
        self.assertTrue(table["header_present"])
        self.assertEqual(table["raw_row_count"], 2)
        self.assertEqual(table["columns"][-1], "class")

    def test_missing_sentinels_and_nonfinite_are_counted_not_rewritten(self):
        table = {"columns": ["id", "y"],
                 "rows": [{"id": index, "y": value} for index, value in enumerate(("NA", "", "3", "nan", "inf"), 1)]}
        cleaned = analyze.clean_table(table)
        profile = analyze.column_profile(cleaned["rows"], "y")
        self.assertEqual(profile["missing"], 4)
        self.assertEqual(profile["unique"], 1)
        self.assertEqual(cleaned["missingness"], [{"column": "y", "missing": 4, "rate": 0.8}])
        self.assertEqual(cleaned["rows"][0]["y"], "NA")
        self.assertTrue(any(entry["rule"] == "count_missing_values" for entry in cleaned["cleaning_log"]))
        self.assertIsNone(analyze.parse_number(float("nan")))
        self.assertIsNone(analyze.parse_number("-infinity"))

    def test_constant_columns_do_not_abort_pipeline(self):
        input_dir, case_path = make_input(self.base, "constant")
        with open(os.path.join(input_dir, "constant.csv"), "w", encoding="utf-8") as handle:
            handle.write("group,x,y\nA,1,1\nA,1,1\nB,1,1\nB,1,1\n")
        out_dir = os.path.join(self.base, "out")
        result = analyze.run_pipeline(input_dir, case_path, out_dir, os.path.join(self.base, "work"), max_figures=3)
        self.assertEqual(result["status"], "success", json.dumps(result, ensure_ascii=True))
        self.assertFalse(any(fig["chart"] in ("bar", "bar(fallback-svg)", "scatter")
                             for fig in result["results"]["figures"]))
        self.assertTrue(os.path.exists(os.path.join(out_dir, "result.json")))

    def test_multitable_results_and_figures_keep_provenance(self):
        input_dir, case_path = make_input(self.base, "multi")
        with open(os.path.join(input_dir, "a.csv"), "w", encoding="utf-8") as handle:
            handle.write("group,x,y\nA,1,2\nA,2,4\nA,3,5\nB,4,9\nB,5,10\nB,6,13\n")
        with open(os.path.join(input_dir, "b.csv"), "w", encoding="utf-8") as handle:
            handle.write("group,water,strength\nA,1,4\nA,2,5\nA,3,7\nB,4,8\nB,5,11\nB,6,12\n")
        result = analyze.run_pipeline(input_dir, case_path, os.path.join(self.base, "out"),
                                      os.path.join(self.base, "work"), max_figures=6)
        correlations = result["results"]["correlations"]
        self.assertEqual({(row["source_file"], row["var1"], row["var2"]) for row in correlations},
                         {("a.csv", "x", "y"), ("b.csv", "water", "strength")})
        figure_tables = {fig["table"] for fig in result["results"]["figures"]}
        self.assertEqual(figure_tables, {"a", "b"})
        self.assertTrue(all(fig["source_file"] == fig["table"] + ".csv" for fig in result["results"]["figures"]))

    def test_stdlib_xlsx_and_exact_ols(self):
        xlsx_path = os.path.join(self.base, "concrete_like.xlsx")
        write_minimal_xlsx(xlsx_path)
        direct = analyze._load_xlsx_stdlib(xlsx_path)
        self.assertEqual(direct[0]["reader"], "stdlib-zip-xml")
        self.assertEqual(direct[0]["raw_row_count"], 6)
        self.assertEqual(direct[0]["rows"][3]["group"], "B")

        input_dir, case_path = make_input(self.base, "xlsx")
        os.replace(xlsx_path, os.path.join(input_dir, "concrete_like.xlsx"))
        result = analyze.run_pipeline(input_dir, case_path, os.path.join(self.base, "out"),
                                      os.path.join(self.base, "work"), no_figures=True)
        self.assertEqual(result["status"], "success", json.dumps(result, ensure_ascii=True))
        self.assertEqual(result["results"]["row_counts"]["concrete_like:Data"]["after_dedup"], 6)
        fit = result["results"]["regressions"][0]
        self.assertEqual((fit["slope"], fit["intercept"], fit["r2"], fit["slope_se"], fit["p_value"]),
                         (2.0, 1.0, 1.0, 0.0, 0.0))

    def test_multivariate_exact_coefficients_vif_and_deterministic_cv(self):
        rows = []
        for i in range(36):
            x1, x2 = float(i % 6), float((i * 2) % 7)
            rows.append({"y": 1.0 + 2.0 * x1 + 3.0 * x2, "x1": x1, "x2": x2})
        cleaned = {"columns": ["y", "x1", "x2"], "rows": rows}
        fit = analyze.multivariate_ols(cleaned, "y", ["x1", "x2"], cv_folds=6, cv_seed=23)
        self.assertEqual(fit["status"], "ok", json.dumps(fit, ensure_ascii=True))
        estimates = {row["term"]: row["estimate"] for row in fit["coefficients"]}
        self.assertAlmostEqual(estimates["(Intercept)"], 1.0, places=9)
        self.assertAlmostEqual(estimates["x1"], 2.0, places=9)
        self.assertAlmostEqual(estimates["x2"], 3.0, places=9)
        self.assertAlmostEqual(fit["r2"], 1.0, places=12)
        self.assertAlmostEqual(fit["adjusted_r2"], 1.0, places=12)
        self.assertLess(fit["rmse"], 1e-9)
        self.assertAlmostEqual(fit["cross_validation"]["r2"], 1.0, places=9)
        self.assertLess(fit["cross_validation"]["rmse"], 1e-9)
        self.assertEqual(fit["cross_validation"]["k"], 6)
        self.assertEqual(fit["cross_validation"]["seed"], 23)
        repeated = analyze.multivariate_ols(cleaned, "y", ["x1", "x2"], cv_folds=6, cv_seed=23)
        self.assertEqual(fit["cross_validation"], repeated["cross_validation"])
        correlation, _p, _n = analyze.pearson([row["x1"] for row in rows], [row["x2"] for row in rows])
        expected_vif = 1.0 / (1.0 - correlation ** 2)
        for name in ("x1", "x2"):
            self.assertAlmostEqual(fit["vif"][name], expected_vif, places=8)
            expected_standardized = estimates[name] * analyze.sd([row[name] for row in rows]) / analyze.sd([row["y"] for row in rows])
            self.assertAlmostEqual(fit["standardized_coefficients"][name], expected_standardized, places=10)
        stdlib = analyze.multivariate_ols(cleaned, "y", ["x1", "x2"], cv_folds=6, cv_seed=23, solver="stdlib")
        self.assertTrue(stdlib["solver"].startswith("stdlib Gaussian"))
        stdlib_estimates = {row["term"]: row["estimate"] for row in stdlib["coefficients"]}
        for term in estimates:
            self.assertAlmostEqual(stdlib_estimates[term], estimates[term], places=8)

    def test_multivariate_excludes_collinear_constant_sparse_and_incomplete_rows(self):
        rows = []
        for i in range(40):
            x1, x2 = float(i % 8), float((i * 3) % 11)
            rows.append({"y": 1.0 + 2.0 * x1 + 3.0 * x2, "x1": x1, "x2": x2,
                         "x_copy": 2.0 * x1, "constant": 4, "sparse": "NA", "note": "row"})
        rows[7]["x2"] = "NA"
        for i in range(4):
            rows[i]["sparse"] = i + 1
        cleaned = {"columns": ["y", "x1", "x2", "x_copy", "constant", "sparse"], "rows": rows}
        fit = analyze.multivariate_ols(cleaned, "y", ["x1", "x2", "x_copy", "constant", "sparse"],
                                       cv_folds=5, cv_seed=7, solver="stdlib")
        self.assertEqual(fit["status"], "ok", json.dumps(fit, ensure_ascii=True))
        self.assertEqual(fit["predictors"], ["x1", "x2"])
        reasons = {row["predictor"]: row["reason"] for row in fit["excluded_predictors"]}
        self.assertEqual(reasons["x_copy"], "collinear_with_earlier_predictors")
        self.assertEqual(reasons["constant"], "constant_on_complete_cases")
        self.assertEqual(reasons["sparse"], "high_missing_or_unusable")
        self.assertEqual(fit["complete_case_exclusion"]["rows_excluded"], 1)
        self.assertEqual(fit["complete_case_exclusion"]["excluded_source_rows_1based"], [8])
        self.assertEqual(fit["n"], 39)
        small_rows = []
        for i, x2 in enumerate((0.0, 3.0, 2.0, 1.0)):
            x1 = float(i)
            small_rows.append({"y": 1.0 + 2.0 * x1 + 3.0 * x2, "x1": x1, "x2": x2})
        too_small = analyze.multivariate_ols({"columns": ["y", "x1", "x2"], "rows": small_rows},
                                             "y", ["x1", "x2"], cv_folds=0)
        self.assertEqual(too_small["status"], "insufficient_complete_cases")
        nonfinite_rows = [dict(row) for row in rows[:10]]
        nonfinite_rows[0]["x1"] = "inf"
        nonfinite = analyze.multivariate_ols({"columns": ["y", "x1", "x2"], "rows": nonfinite_rows},
                                             "y", ["x1", "x2"], cv_folds=0)
        self.assertIn(1, nonfinite["complete_case_exclusion"]["excluded_source_rows_1based"])

    def test_multivariate_pipeline_requires_case_config_and_keeps_provenance(self):
        input_dir, case_path = make_input(self.base, "multivariate")
        with open(os.path.join(input_dir, "data.csv"), "w", encoding="utf-8") as handle:
            handle.write("y,x1,x2\n")
            for i in range(36):
                x1, x2 = float(i % 6), float((i * 2) % 7)
                handle.write("%s,%s,%s\n" % (1.0 + 2.0 * x1 + 3.0 * x2, x1, x2))
        cleaned = analyze.clean_table(analyze.load_csv_like(os.path.join(input_dir, "data.csv")))
        self.assertEqual(analyze.configured_multivariate_ols([cleaned], {}), [])
        with open(case_path, encoding="utf-8") as handle:
            case = json.load(handle)
        case["multivariate_ols"] = {"name": "exact_fixture", "outcome": "y", "predictors": ["x1", "x2"],
                                     "cv_folds": 6, "cv_seed": 11}
        write_json(case_path, case)
        result = analyze.run_pipeline(input_dir, case_path, os.path.join(self.base, "out"),
                                      os.path.join(self.base, "work"), no_figures=True)
        models = result["results"]["multivariate_regressions"]
        self.assertEqual(len(models), 1)
        self.assertEqual(models[0]["status"], "ok", json.dumps(models[0], ensure_ascii=True))
        self.assertEqual((models[0]["table"], models[0]["source_file"]), ("data", "data.csv"))
        self.assertEqual(models[0]["source"]["columns"], ["y", "x1", "x2"])
        self.assertTrue(os.path.isfile(os.path.join(self.base, "out", "tables", "multivariate_regressions.csv")))
        self.assertTrue(any(item["path"] == "tables/multivariate_regressions.csv" for item in result["artifacts"]))
        with open(os.path.join(self.base, "out", "report.md",), encoding="utf-8") as handle:
            report = handle.read()
        self.assertIn("case 显式配置的多变量 OLS", report)
        self.assertIn("data.csv", report)
        # Existing univariate output remains the original simple-OLS schema.
        self.assertTrue(all("predictor" in row and "slope" in row for row in result["results"]["regressions"]))

    def test_large_offset_ols_is_stable_in_stdlib_and_numpy(self):
        x = [1e8 + i for i in range(10)]
        y = [1 + 3 * i + 0.1 * (i % 2) for i in range(10)]
        simple = analyze.ols(x, y)
        self.assertAlmostEqual(simple["slope"], 3.003030303030303, places=12)
        self.assertAlmostEqual(simple["r2"], 0.9999674171913008, places=14)
        self.assertAlmostEqual(simple["intercept"], -300303029.26666665, delta=1e-4)
        self.assertAlmostEqual(simple["slope_se"], 0.00606060606060606, places=12)

        cleaned = {"columns": ["y", "x"], "rows": [{"x": a, "y": b} for a, b in zip(x, y)]}
        solvers = ["stdlib"] + (["numpy"] if importlib.util.find_spec("numpy") else [])
        fits = {}
        for solver in solvers:
            with self.subTest(solver=solver):
                fit = analyze.multivariate_ols(cleaned, "y", ["x"], cv_folds=0, solver=solver)
                self.assertEqual(fit["status"], "ok", json.dumps(fit, ensure_ascii=True))
                coefficients = {row["term"]: row for row in fit["coefficients"]}
                self.assertAlmostEqual(coefficients["x"]["estimate"], 3.003030303030303, places=11)
                self.assertAlmostEqual(coefficients["(Intercept)"]["estimate"], -300303029.26666665, delta=1e-4)
                self.assertAlmostEqual(coefficients["x"]["std_error"], simple["slope_se"], places=11)
                self.assertAlmostEqual(fit["r2"], 0.9999674171913008, places=14)
                self.assertAlmostEqual(fit["residual_standard_error"], 0.0550481882563186, places=12)
                self.assertEqual(fit["selection"]["rank_tolerance"], 1e-12)
                covariance = fit["coefficient_covariance"]
                self.assertEqual(covariance["terms"], ["(Intercept)", "x"])
                self.assertAlmostEqual(covariance["matrix"][1][1], coefficients["x"]["std_error"] ** 2, places=20)
                fits[solver] = fit
        if len(fits) == 2:
            numpy_rows = {row["term"]: row for row in fits["numpy"]["coefficients"]}
            stdlib_rows = {row["term"]: row for row in fits["stdlib"]["coefficients"]}
            for term in ("(Intercept)", "x"):
                self.assertAlmostEqual(numpy_rows[term]["estimate"], stdlib_rows[term]["estimate"], delta=1e-4)
                self.assertAlmostEqual(numpy_rows[term]["std_error"], stdlib_rows[term]["std_error"], delta=1e-4)
                self.assertAlmostEqual(numpy_rows[term]["p_value"], stdlib_rows[term]["p_value"], delta=1e-25)
            self.assertAlmostEqual(fits["numpy"]["r2"], fits["stdlib"]["r2"], places=14)

    def test_mixed_scale_coefficient_se_and_covariance_unit_reversal(self):
        reference_rows, shifted_rows = [], []
        for i in range(45):
            count = float((i * 3) % 11)
            noise = 0.07 * ((i % 5) - 2)
            y = 1.25 + 2.5 * i - 4.0 * count + noise
            reference_rows.append({"y": y, "x": float(i), "count": count})
            shifted_rows.append({"y": y, "big_x": 1e8 + i, "tiny_count": 1e-6 * count})
        reference_clean = {"columns": ["y", "x", "count"], "rows": reference_rows}
        shifted_clean = {"columns": ["y", "big_x", "tiny_count"], "rows": shifted_rows}
        solvers = ["stdlib"] + (["numpy"] if importlib.util.find_spec("numpy") else [])
        for solver in solvers:
            with self.subTest(solver=solver):
                reference = analyze.multivariate_ols(reference_clean, "y", ["x", "count"], cv_folds=0, solver=solver)
                shifted = analyze.multivariate_ols(shifted_clean, "y", ["big_x", "tiny_count"], cv_folds=0, solver=solver)
                self.assertEqual(reference["status"], "ok")
                self.assertEqual(shifted["status"], "ok", json.dumps(shifted, ensure_ascii=True))
                ref = {row["term"]: row for row in reference["coefficients"]}
                got = {row["term"]: row for row in shifted["coefficients"]}
                expected_estimates = {
                    "(Intercept)": ref["(Intercept)"]["estimate"] - 1e8 * ref["x"]["estimate"],
                    "big_x": ref["x"]["estimate"],
                    "tiny_count": 1e6 * ref["count"]["estimate"],
                }
                ref_cov = reference["coefficient_covariance"]["matrix"]
                transform = [[1.0, -1e8, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1e6]]
                expected_cov = [[math.fsum(transform[i][k] * ref_cov[k][j] for k in range(3))
                                 for j in range(3)] for i in range(3)]
                expected_cov = [[math.fsum(expected_cov[i][k] * transform[j][k] for k in range(3))
                                 for j in range(3)] for i in range(3)]
                expected_terms = ["(Intercept)", "big_x", "tiny_count"]
                for j, term in enumerate(expected_terms):
                    expected_se = math.sqrt(max(0.0, expected_cov[j][j]))
                    self.assertAlmostEqual(got[term]["estimate"], expected_estimates[term],
                                           delta=1e-7 * max(1.0, abs(expected_estimates[term])))
                    self.assertAlmostEqual(got[term]["std_error"], expected_se,
                                           delta=1e-7 * max(1.0, expected_se))
                    self.assertAlmostEqual(got[term]["t"], expected_estimates[term] / expected_se,
                                           delta=1e-6 * max(1.0, abs(expected_estimates[term] / expected_se)))
                    expected_p = analyze.p_two_sided_t(expected_estimates[term] / expected_se, shifted["df_residual"])
                    self.assertAlmostEqual(got[term]["p_value"], expected_p,
                                           delta=1e-6 * max(1e-30, expected_p))
                    for k in range(3):
                        self.assertAlmostEqual(shifted["coefficient_covariance"]["matrix"][j][k], expected_cov[j][k],
                                               delta=2e-7 * max(1.0, abs(expected_cov[j][k])))

    def test_cv_scaling_is_training_local_and_solver_stable(self):
        rows = []
        for i in range(40):
            count = float((i * 7) % 13)
            rows.append({"big_x": 1e8 + i, "tiny_count": 1e-6 * count,
                         "y": 2.0 + 3.0 * i + 4.0 * count + 0.1 * ((i % 3) - 1)})
        cleaned = {"columns": ["y", "big_x", "tiny_count"], "rows": rows}
        solvers = ["stdlib"] + (["numpy"] if importlib.util.find_spec("numpy") else [])
        fits = {}
        for solver in solvers:
            with self.subTest(solver=solver):
                fit = analyze.multivariate_ols(cleaned, "y", ["big_x", "tiny_count"],
                                               cv_folds=5, cv_seed=19, solver=solver)
                self.assertEqual(fit["status"], "ok", json.dumps(fit, ensure_ascii=True))
                cv = fit["cross_validation"]
                self.assertEqual(cv["status"], "ok", json.dumps(cv, ensure_ascii=True))
                self.assertTrue(math.isfinite(cv["r2"]) and math.isfinite(cv["rmse"]))
                saw_fold_specific_center = False
                for fold in cv["folds"]:
                    self.assertEqual(fold["status"], "ok")
                    test = set(fold["test_indices_0based"])
                    train = [i for i in range(len(rows)) if i not in test]
                    for name in ("big_x", "tiny_count"):
                        train_values = [rows[i][name] for i in train]
                        expected_center = math.fsum(train_values) / len(train_values)
                        expected_scale = math.sqrt(math.fsum((value - expected_center) ** 2 for value in train_values) / len(train_values))
                        preprocessing = fold["preprocessing"]
                        self.assertEqual(preprocessing["estimated_on"], "training fold only")
                        self.assertAlmostEqual(preprocessing["centers"][name], expected_center,
                                               delta=1e-12 * max(1.0, abs(expected_center)))
                        self.assertAlmostEqual(preprocessing["scales"][name], expected_scale,
                                               delta=1e-12 * max(1.0, abs(expected_scale)))
                        if preprocessing["centers"][name] != fit["predictor_preprocessing"]["centers"][name]:
                            saw_fold_specific_center = True
                self.assertTrue(saw_fold_specific_center)
                fits[solver] = cv
        if len(fits) == 2:
            self.assertAlmostEqual(fits["numpy"]["r2"], fits["stdlib"]["r2"], places=10)
            self.assertAlmostEqual(fits["numpy"]["rmse"], fits["stdlib"]["rmse"], places=10)
            for numpy_fold, stdlib_fold in zip(fits["numpy"]["folds"], fits["stdlib"]["folds"]):
                self.assertEqual(numpy_fold["test_indices_0based"], stdlib_fold["test_indices_0based"])
                self.assertAlmostEqual(numpy_fold["rmse"], stdlib_fold["rmse"], places=10)

    def test_zero_anova_f_has_unit_right_tail(self):
        self.assertEqual(analyze.p_f(0.0, 2, 10), 1.0)
        self.assertTrue(math.isnan(analyze.p_f(-0.1, 2, 10)))

    def test_sqlite_still_runs_read_only(self):
        input_dir, case_path = make_input(self.base, "sqlite")
        db_path = os.path.join(input_dir, "iris_like.sqlite")
        connection = sqlite3.connect(db_path)
        connection.execute("CREATE TABLE samples (species TEXT, length REAL, width REAL)")
        connection.executemany("INSERT INTO samples VALUES (?, ?, ?)", [
            ("setosa", 1.0, 0.2), ("setosa", 1.2, 0.3), ("setosa", 1.4, 0.2),
            ("virginica", 5.0, 1.5), ("virginica", 5.2, 1.6), ("virginica", 5.4, 1.7)])
        connection.commit()
        connection.close()
        result = analyze.run_pipeline(input_dir, case_path, os.path.join(self.base, "out"),
                                      os.path.join(self.base, "work"), no_figures=True)
        self.assertEqual(result["status"], "success", json.dumps(result, ensure_ascii=True))
        self.assertEqual(result["results"]["row_counts"]["iris_like:samples"]["after_dedup"], 6)
        self.assertEqual(result["results"]["correlations"][0]["source_file"], "iris_like.sqlite")


if __name__ == "__main__":
    unittest.main(verbosity=2)
