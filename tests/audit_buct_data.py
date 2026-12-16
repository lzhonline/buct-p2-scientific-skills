#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Independent synthetic regression audit for the three BUCT Period-2 data Skills.

Only temporary data are created. Modules are imported directly from the new
submission directories; no official answers or external services are used.
Prints one JSON result and exits non-zero on any failure.
"""
from __future__ import annotations

import csv
import importlib.util
import json
import math
import os
import sys
import tempfile
import traceback

sys.dont_write_bytecode = True
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_module(name, relative):
    path = os.path.join(ROOT, relative)
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError("cannot load %s" % path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


clean = load_module("buct_clean_data", "submissions/challenge-a0e888fa/scripts/clean_data.py")
stat = load_module("buct_statcheck", "submissions/challenge-c0e1e220/scripts/statcheck.py")
fig = load_module("buct_figtool", "submissions/challenge-9562cc8d/scripts/figtool.py")


def write_csv(path, header, rows):
    with open(path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)


def read_json(path):
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def expected_holm(p_values):
    order = sorted(range(len(p_values)), key=lambda index: p_values[index])
    output = [None] * len(p_values)
    running = 0.0
    for rank, index in enumerate(order):
        running = max(running, min(1.0, (len(p_values) - rank) * p_values[index]))
        output[index] = running
    return output


def audit_cleaning(tmp):
    source = os.path.join(tmp, "clean.csv")
    write_csv(source, ["id", "conc", "zero", "note"], [
        ["A", "1000", "0", "x"], ["B", "0", "0", "NA"], ["C", "0.5", "2", "x"],
        ["C", "0.5", "2", "x"], ["D", "NA", "3", "1000"], ["E", "2", "4", "z"],
    ])
    rules = {
        "missing_sentinels": ["NULL"],
        "columns": {"conc": {"type": "number", "physical_range": [0, 2],
                              "unit_conversion": {"from": "ug/L", "to": "mg/L"}},
                    "zero": {"type": "number"}},
        "exact_duplicates": {"action": "merge"},
    }
    out = os.path.join(tmp, "clean-out")
    report = clean.clean_table(source, rules, out)
    with open(os.path.join(out, "cleaned.csv"), encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 5
    assert rows[0]["conc"] == "1" and rows[1]["conc"] == "0", "ug/L -> mg/L factor must be 0.001"
    assert rows[0]["zero"] == "0" and report["after"]["zero"]["missing"] == 0
    assert rows[3]["conc"] == "NA", "missing source value was replaced"
    assert report["counts"]["imputed_cells"] == 0
    assert report["counts"]["input_rows"] == 6 and report["counts"]["output_rows"] == 5
    assert report["counts"]["merged_rows"] == 1
    assert report["counts"]["missing_cells_after"] == sum(
        clean._is_missing(row.get(col), clean._sentinels(rules)) for row in rows for col in rows[0])
    assert all(report["consistency"].values())
    log = read_json(os.path.join(out, "cleaning_log.json"))
    assert len(log["row_lineage"]) == len(rows)
    assert log["merged_rows"][0]["merged_source_row"] == 4
    assert not any("imput" in action["action"].lower() for action in log["field_actions"])
    for name in ("cleaned.csv", "cleaning_log.json", "quality_report.json", "quality_report.md"):
        assert os.path.isfile(os.path.join(out, name))

    # Normalized real-key duplicates: first survives; conflicting key stays explicit partial.
    key_source = os.path.join(tmp, "keys.csv")
    write_csv(key_source, ["sample", "value"], [[" A ", "1"], ["a", "1"], ["B", "2"], ["b", "3"]])
    key_rules = {"key_duplicates": {"keys": ["sample"], "action": "merge", "casefold": True}}
    key_out = os.path.join(tmp, "key-out")
    key_report = clean.clean_table(key_source, key_rules, key_out)
    key_log = read_json(os.path.join(key_out, "cleaning_log.json"))
    assert key_report["counts"]["merged_rows"] == 1
    assert key_report["counts"]["primary_key_conflicts"] == 1
    assert key_report["status"] == "partial"
    assert key_log["row_lineage"][0]["source_rows_1based"] == [1, 2]
    with open(os.path.join(key_out, "cleaned.csv"), encoding="utf-8", newline="") as handle:
        key_rows = list(csv.DictReader(handle))
    assert len(key_rows) == 3 and key_rows[0]["sample"] == " A ", "key normalization must not rewrite source key"

    unknown = clean.clean_table(source, {"columns": {"conc": {
        "type": "number", "unit_conversion": {"from": "mg/L", "to": "not-a-unit"}}}}, os.path.join(tmp, "unknown"))
    assert unknown["status"] == "partial" and any(i["code"] == "unknown_unit" for i in unknown["issues"])
    all_missing_source = os.path.join(tmp, "all-missing.csv")
    write_csv(all_missing_source, ["x", "y"], [["NA", ""], [None, "NULL"]])
    all_missing = clean.clean_table(all_missing_source, {"missing_sentinels": ["NULL"]}, os.path.join(tmp, "all-missing"))
    assert all_missing["status"] == "partial" and any(i["code"] == "all_missing" for i in all_missing["issues"])
    single = os.path.join(tmp, "single.csv")
    with open(single, "w", encoding="utf-8") as handle:
        handle.write("10\n20\n30\n")
    single_report = clean.clean_table(single, {}, os.path.join(tmp, "single-out"))
    assert single_report["counts"]["input_rows"] == single_report["counts"]["output_rows"] == 3
    with open(os.path.join(tmp, "single-out", "cleaned.csv"), encoding="utf-8", newline="") as handle:
        assert [row["column_1"] for row in csv.DictReader(handle)] == ["10", "20", "30"]
    headed = clean.clean_table(single, {"header": True}, os.path.join(tmp, "single-headed"))
    assert headed["counts"]["input_rows"] == 2
    return ["zero_not_missing", "unit_conversion", "exact_and_key_duplicates", "key_conflict_partial",
            "no_imputation", "lineage_and_recomputed_reports", "unknown_unit_and_all_missing_partial",
            "single_column_header_inference_and_explicit_override"]


def audit_statistics(tmp):
    a, b = [1.0, 2.0, 3.0], [3.0, 5.0, 7.0]
    welch = stat.welch_t(a, b)
    expected_t = -3.0 / math.sqrt(5.0 / 3.0)
    assert abs(welch["statistic"] - expected_t) < 1e-12
    assert abs(welch["mean_difference"] + 3.0) < 1e-12
    assert welch["mean_difference_ci"]["lower"] < -3.0 < welch["mean_difference_ci"]["upper"]
    student = stat.student_t(a, b)
    assert student["df"] == 4 and student["hedges_g"] is not None
    paired = stat.paired_t([1.0, 2.0, 4.0], [2.0, 4.0, 8.0])
    assert paired["n_pairs"] == 3 and abs(paired["mean_difference"] - 7.0 / 3.0) < 1e-12
    zero = stat.paired_t([1.0, 2.0], [2.0, 3.0])
    assert zero["status"] == "zero_variance" and zero["p_value"] is None
    ranks = stat.mann_whitney([1.0, 2.0], [3.0, 4.0])
    assert ranks["rank_biserial"] == -1.0 and ranks["u1"] == 0.0
    fit = stat.anova([[1.0, 2.0], [3.0, 4.0], [5.0, 6.0]])
    assert abs(fit["eta_squared"] - 16.0 / 17.5) < 1e-12

    source = os.path.join(tmp, "stats.csv")
    write_csv(source, ["id", "group", "value", "pre", "post"], [
        ["1", "A", "1", "1", "2"], ["2", "A", "2", "2", "4"], ["3", "A", "NA", "4", "8"],
        ["4", "B", "3", "1", "2"], ["5", "B", "4", "2", "5"], ["6", "B", "5", "3", "7"],
        ["6", "B", "5", "3", "7"],
    ])
    plan = {"units": {"value": "mg/L"}, "duplicate_keys": ["id"], "descriptive": [{"column": "value", "by": "group"}],
            "tests": [{"name": "welch", "type": "welch_t", "outcome": "value", "group": "group", "groups": ["A", "B"]},
                      {"name": "student", "type": "student_t", "outcome": "value", "group": "group", "groups": ["A", "B"]},
                      {"name": "mw", "type": "mann_whitney", "outcome": "value", "group": "group", "groups": ["A", "B"]},
                      {"name": "paired", "type": "paired_t", "before": "pre", "after": "post"}]}
    out = os.path.join(tmp, "stats-out")
    result = stat.run_analysis(source, plan, out)
    assert result["tests"][0]["groups"][0]["n"] == 2
    assert result["tests"][0]["missing_excluded"] == 1
    assert result["tests"][0]["unit"] == "mg/L"
    assert result["tests"][0]["groups"][0]["source_rows_1based"] == [1, 2]
    assert result["tests"][3]["n_pairs"] == 7
    assert result["duplicate_records"]["exact_duplicate_extra_rows"] == 1
    assert result["duplicate_records"]["key_duplicate_extra_rows"] == 1
    observed = [test["p_value_holm"] for test in result["tests"]]
    expected = expected_holm([test["p_value"] for test in result["tests"]])
    assert all(abs(x - y) < 1e-12 for x, y in zip(observed, expected)), (observed, expected)
    assert os.path.isfile(os.path.join(out, "report.md"))
    with open(os.path.join(out, "statistics.json"), encoding="utf-8") as handle:
        serialized = handle.read()
    assert "NaN" not in serialized and "Infinity" not in serialized
    return ["known_welch_student_and_ci", "paired_and_zero_variance", "anova_and_rank_effects",
            "missing_exclusion_source_rows_units", "duplicate_hints", "independent_Holm_recalculation", "json_no_nan"]


def audit_visualization(tmp):
    source = os.path.join(tmp, "figure.csv")
    write_csv(source, ["dose", "response"], [["1", "2"], ["2", "4"]])
    manifest = {
        "chart": "line", "title": "Synthetic response", "y_label": "Response (uM)",
        "x": {"column": "dose", "label": "Dose", "unit": "mg"},
        "series": [{"name": "Response", "column": "response", "unit": "uM"}],
        "elements": [{"series": "Response", "x": "1", "value": 2.0,
                      "source": {"file": "figure.csv", "row_1based": 2, "column": "response"}}],
        "formats": {},
    }
    valid = fig.validate_manifest(manifest, source)
    assert valid["ok"] and valid["stats"]["elements_checked"] == 1
    tampered = json.loads(json.dumps(manifest))
    tampered["elements"][0]["value"] = 3.0
    assert not fig.validate_manifest(tampered, source)["ok"]
    return ["manifest_source_row_value_validation", "tamper_detection"]


def main():
    checks = {}
    try:
        with tempfile.TemporaryDirectory(prefix="audit_buct_data_") as tmp:
            for key, function, dirname in (("cleaning", audit_cleaning, "c"),
                                           ("statistics", audit_statistics, "s"),
                                           ("visualization", audit_visualization, "v")):
                directory = os.path.join(tmp, dirname)
                os.makedirs(directory)
                checks[key] = function(directory)
        print(json.dumps({"ok": True, "checks": checks}, ensure_ascii=False))
        return 0
    except Exception as exc:
        print(json.dumps({"ok": False, "checks": checks, "error": str(exc), "traceback": traceback.format_exc()},
                         ensure_ascii=False))
        return 1


if __name__ == "__main__":
    sys.exit(main())
