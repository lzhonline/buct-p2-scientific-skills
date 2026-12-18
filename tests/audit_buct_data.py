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

    # Hand-calculated tie-corrected KW: H0=6.25, tie correction=41/42.
    kw = stat.kruskal_wallis([[1.0, 2.0, 2.0], [3.0, 4.0], [5.0, 6.0, 6.0]], dunn=True)
    assert abs(kw["H_uncorrected"] - 6.25) < 1e-12
    assert abs(kw["tie_correction"] - 41.0 / 42.0) < 1e-12
    assert abs(kw["H"] - 262.5 / 41.0) < 1e-12 and kw["df"] == 2
    assert abs(kw["epsilon_squared"] - (262.5 / 41.0) / 7.0) < 1e-12
    pair_p = [pair["p_value"] for pair in kw["dunn_pairwise"]]
    pair_adjusted = [pair["p_value_holm"] for pair in kw["dunn_pairwise"]]
    assert all(abs(x - y) < 1e-12 for x, y in zip(pair_adjusted, expected_holm(pair_p)))

    fisher = stat.fisher_exact_2x2([[1, 9], [11, 3]])
    # Exact rational enumeration gives 0.0027594561852200836.
    assert abs(fisher["p_value"] - 0.0027594561852200836) < 1e-12
    assert abs(fisher["odds_ratio"] - 1.0 / 33.0) < 1e-12
    zero_cell = stat.fisher_exact_2x2([[1, 0], [2, 3]])
    assert zero_cell["odds_ratio"] is None
    assert zero_cell["zero_cell_correction"]["applied"]
    assert zero_cell["zero_cell_correction"]["added_to_each_cell"] == 0.5
    assert zero_cell["zero_cell_correction"]["corrected_table"] == [[1.5, 0.5], [2.5, 3.5]]

    chi = stat.chi_square_contingency([[10, 20], [30, 40]])
    assert chi["expected_counts"] == [[12.0, 18.0], [28.0, 42.0]]
    assert abs(chi["statistic"] - 0.7936507936507936) < 1e-12
    assert chi["df"] == 1 and abs(chi["cramers_v"] - math.sqrt(chi["statistic"] / 100.0)) < 1e-12
    small_expected = stat.chi_square_contingency([[1, 2], [3, 4]])
    assert small_expected["expected_counts_below_5"] == 4 and small_expected["warnings"]

    repeated = stat.repeated_measures_anova([[1, 2, 3], [2, 3, 4], [3, 4, 6], [4, 5, 7]])
    assert abs(repeated["ss_condition"] - 38.0 / 3.0) < 1e-12
    assert abs(repeated["ss_error"] - 2.0 / 3.0) < 1e-12
    assert abs(repeated["statistic"] - 57.0) < 1e-12
    assert (repeated["df1"], repeated["df2"]) == (2, 6)
    assert abs(repeated["partial_eta_squared"] - 0.95) < 1e-12
    boot1 = stat.bootstrap_ci(a, b, statistic="mean_difference", B=200, seed=29)
    boot2 = stat.bootstrap_ci(a, b, statistic="mean_difference", B=200, seed=29)
    assert boot1 == boot2 and boot1["B"] == boot1["successful_resamples"] == 200
    assert boot1["method"].startswith("stratified nonparametric") and boot1["seed"] == 29
    assert stat.bootstrap_ci(a, b, B=10001)["status"] == "invalid"
    assert stat.kruskal_wallis([[1.0, float("nan")], [2.0]])["status"] == "invalid_non_finite"
    assert stat.fisher_exact_2x2([[1, float("inf")], [2, 3]])["status"] == "invalid_non_finite"
    assert stat.chi_square_contingency([[1, float("nan")], [2, 3]])["status"] == "invalid_non_finite"
    assert stat.repeated_measures_anova([[1, float("inf")], [2, 3]])["status"] == "invalid_non_finite"
    assert stat.bootstrap_ci([1.0, float("nan")], b)["status"] == "invalid_non_finite"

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

    advanced_source = os.path.join(tmp, "advanced-stats.csv")
    write_csv(advanced_source, ["subject", "group", "value", "t1", "t2", "t3"], [
        ["S1", "A", 1, 1, 2, 3], ["S2", "A", 2, 2, 3, 4], ["S3", "A", 2, 3, 4, 6],
        ["S4", "B", 3, 4, 5, 7], ["S5", "B", 4, 1, 3, 4], ["S6", "C", 5, 2, 4, 5],
        ["S7", "C", 6, 3, 5, 8], ["S8", "C", 6, 4, 6, "NA"],
    ])
    advanced_plan = {"descriptive": [], "tests": [
        {"name": "kw", "type": "kruskal_wallis", "outcome": "value", "group": "group", "post_hoc": "dunn_holm"},
        {"name": "fisher", "type": "fisher_exact_2x2", "table": [[1, 9], [11, 3]]},
        {"name": "chi", "type": "chi_square_contingency", "table": [[10, 20], [30, 40]]},
        {"name": "rm", "type": "repeated_measures_anova", "subject": "subject", "conditions": ["t1", "t2", "t3"]},
        {"name": "boot", "type": "welch_t", "outcome": "value", "group": "group", "groups": ["A", "B"],
         "bootstrap": {"statistic": "hedges_g", "B": 200, "seed": 31}},
    ]}
    advanced_out = os.path.join(tmp, "advanced-stats-out")
    advanced = stat.run_analysis(advanced_source, advanced_plan, advanced_out)
    assert advanced["tests"][0]["dunn_pairwise"][0]["group1"] == "A"
    assert advanced["tests"][3]["n_subjects"] == 7
    assert advanced["tests"][3]["missing_excluded"] == 1
    assert advanced["tests"][3]["excluded_subjects"] == [{"source_row_1based": 8, "subject": "S8", "reason": "incomplete_subject"}]
    assert advanced["tests"][4]["bootstrap_ci"]["statistic"] == "hedges_g"
    assert advanced["tests"][4]["bootstrap_ci"]["B"] == 200
    assert advanced["multiple_comparison"]["m"] == 5
    with open(os.path.join(advanced_out, "statistics.json"), encoding="utf-8") as handle:
        advanced_serialized = handle.read()
    assert "NaN" not in advanced_serialized and "Infinity" not in advanced_serialized
    return ["known_welch_student_and_ci", "paired_and_zero_variance", "anova_and_rank_effects",
            "kruskal_wallis_hand_calculation_ties_dunn_holm", "fisher_exact_and_zero_cell_correction",
            "chi_square_expected_counts_warning_and_cramers_v", "repeated_measures_hand_calculation_complete_subjects",
            "bootstrap_seed_reproducibility_and_B_cap", "nonfinite_rejection",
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
