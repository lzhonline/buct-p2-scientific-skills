#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Independent regression tests for the agent-6aefb2fd analysis package.

Run from bohrium/buct-p2:
  python -B tests/audit_data_analysis.py

Only stdlib is required. Matplotlib is optional; assertions accept its honest
fallback behaviour. No test writes into the submission package.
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
