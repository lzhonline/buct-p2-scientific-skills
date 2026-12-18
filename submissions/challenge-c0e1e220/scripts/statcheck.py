#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Transparent descriptive and comparative statistics without requiring SciPy.

Usage:
  python statcheck.py --self-test
  python statcheck.py run --data FILE --plan JSON --out DIR

The plan, not column-name guessing, determines comparative tests. Missing values
are excluded per analysis and counted; source data rows remain in every result.
All non-finite intermediate values become JSON null with an explicit status.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import random
import statistics
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import analyze as az  # noqa: E402


class StatError(ValueError):
    pass


def _finite(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) else None


def _mean(values):
    return sum(values) / len(values) if values else None


def _variance(values):
    return statistics.variance(values) if len(values) >= 2 else None


def _sd(values):
    variance = _variance(values)
    return math.sqrt(variance) if variance is not None else None


def _round_free_json(value):
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {str(k): _round_free_json(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_round_free_json(v) for v in value]
    return value


def write_json(path, value):
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(_round_free_json(value), handle, ensure_ascii=False, indent=2, allow_nan=False)
        handle.write("\n")


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_input(path, selector=None, header=None):
    if not os.path.isfile(path):
        raise StatError("input file does not exist: %s" % path)
    ext = os.path.splitext(path)[1].lower()
    try:
        if ext in (".csv", ".tsv", ".txt"):
            tables = [az.load_csv_like(path, header=header)]
        elif ext == ".xlsx":
            if header is not None:
                raise StatError("plan.header is supported only for CSV/TSV/TXT inputs")
            tables = az.load_xlsx(path)
        elif ext in (".sqlite", ".sqlite3", ".db"):
            if header is not None:
                raise StatError("plan.header is supported only for CSV/TSV/TXT inputs")
            tables = az.load_sqlite(path)
        else:
            raise StatError("unsupported input extension %r" % ext)
    except StatError:
        raise
    except Exception as exc:
        raise StatError("failed to load input: %s" % exc) from exc
    tables = [table for table in tables if not table.get("error")]
    if not tables:
        raise StatError("no readable table found")
    if selector is not None:
        selected = [table for table in tables if str(table.get("sheet", "")) == str(selector)]
        if not selected:
            raise StatError("sheet/table %r not found" % selector)
        return selected[0]
    if len(tables) > 1:
        raise StatError("multiple sheets/tables require plan.sheet; available: %s" %
                        [table.get("sheet") for table in tables])
    return tables[0]


def t_cdf(t, df):
    if df <= 0 or not math.isfinite(t):
        return None
    p_two = az.p_two_sided_t(t, df)
    return 1.0 - 0.5 * p_two if t >= 0 else 0.5 * p_two


def t_critical(df, confidence=0.95):
    """Two-sided t critical value by deterministic inversion (stdlib only)."""
    if df <= 0 or not 0 < confidence < 1:
        return None
    target = 0.5 + confidence / 2.0
    low, high = 0.0, 1.0
    while t_cdf(high, df) < target and high < 1e8:
        high *= 2.0
    for _ in range(100):
        middle = (low + high) / 2.0
        if t_cdf(middle, df) < target:
            low = middle
        else:
            high = middle
    return (low + high) / 2.0


def mean_difference_ci(difference, standard_error, df, confidence=0.95):
    if standard_error is None or df is None or standard_error <= 0 or df <= 0:
        return {"level": confidence, "lower": None, "upper": None, "status": "undefined"}
    critical = t_critical(df, confidence)
    return {"level": confidence, "lower": difference - critical * standard_error,
            "upper": difference + critical * standard_error,
            "status": "ok", "method": "two-sided t confidence interval"}


def hedges_g(a, b):
    n1, n2 = len(a), len(b)
    if n1 < 2 or n2 < 2:
        return None
    df = n1 + n2 - 2
    pooled = ((n1 - 1) * statistics.variance(a) + (n2 - 1) * statistics.variance(b)) / df
    if pooled <= 0:
        return None
    d = (_mean(a) - _mean(b)) / math.sqrt(pooled)
    correction = 1.0 - 3.0 / (4.0 * df - 1.0) if df > 0.5 else 1.0
    return correction * d


def normality_diagnostic(values):
    """Jarque-Bera/skewness diagnostics; small samples are explicitly insufficient."""
    n = len(values)
    result = {"n": n, "method": None, "status": "insufficient_sample" if n < 8 else "ok",
              "skewness": None, "excess_kurtosis": None, "statistic": None, "p_value": None,
              "note": "Diagnostic evidence, not proof of normality or non-normality."}
    if n < 3:
        return result
    center = _mean(values)
    m2 = sum((v - center) ** 2 for v in values) / n
    if m2 <= 0:
        result.update({"status": "zero_variance", "note": "Normality diagnostics undefined for a constant sample."})
        return result
    m3 = sum((v - center) ** 3 for v in values) / n
    m4 = sum((v - center) ** 4 for v in values) / n
    result["skewness"] = m3 / m2 ** 1.5
    result["excess_kurtosis"] = m4 / m2 ** 2 - 3.0
    if n >= 8:
        jb = n / 6.0 * (result["skewness"] ** 2 + result["excess_kurtosis"] ** 2 / 4.0)
        result.update({"method": "Jarque-Bera (asymptotic, df=2)", "statistic": jb,
                       "p_value": az.p_chi2(jb, 2),
                       "note": "A small p flags moment-based departure; it does not prove a distributional mechanism."})
    else:
        result["note"] = "n<8: skew/kurtosis not reported as a formal test; inspect plots and design."
    return result


def variance_diagnostic(groups):
    """Brown-Forsythe (Levene about medians) using the stdlib ANOVA core."""
    deviations = [[abs(v - statistics.median(group)) for v in group] for group in groups if len(group) >= 2]
    result = {"method": "Brown-Forsythe/Levene absolute deviations from group medians",
              "status": "insufficient_sample" if len(deviations) < 2 else "ok",
              "statistic": None, "df1": None, "df2": None, "p_value": None}
    if len(deviations) < 2:
        return result
    fit = az.anova(deviations)
    if not fit:
        result["status"] = "insufficient_sample"
        return result
    if not math.isfinite(fit.get("F", float("nan"))):
        result["status"] = "zero_spread"
        result["df1"], result["df2"] = fit.get("df1"), fit.get("df2")
        result["note"] = "All median absolute deviations have zero within-group spread."
        return result
    result.update({"statistic": fit["F"], "df1": fit["df1"], "df2": fit["df2"],
                   "p_value": fit["p_value"]})
    return result


def welch_t(a, b, confidence=0.95):
    result = {"test": "welch_t", "method": "Welch two-sample t-test", "status": "ok",
              "n1": len(a), "n2": len(b), "mean_difference": None, "statistic": None,
              "df": None, "p_value": None, "hedges_g": None, "mean_difference_ci": None}
    if len(a) < 2 or len(b) < 2:
        result["status"] = "insufficient_sample"
        return result
    difference = _mean(a) - _mean(b)
    v1, v2 = statistics.variance(a), statistics.variance(b)
    se2 = v1 / len(a) + v2 / len(b)
    result.update({"mean_difference": difference, "hedges_g": hedges_g(a, b),
                   "mean_difference_ci": mean_difference_ci(difference, math.sqrt(se2) if se2 > 0 else None,
                                                             None, confidence)})
    if se2 <= 0:
        result["status"] = "zero_variance"
        result["note"] = "Both groups have zero variance; t, df, p, standardized effect and t CI are undefined."
        return result
    df = se2 ** 2 / ((v1 / len(a)) ** 2 / (len(a) - 1) + (v2 / len(b)) ** 2 / (len(b) - 1))
    se = math.sqrt(se2)
    statistic = difference / se
    result.update({"statistic": statistic, "df": df, "p_value": az.p_two_sided_t(statistic, df),
                   "mean_difference_ci": mean_difference_ci(difference, se, df, confidence)})
    return result


def student_t(a, b, confidence=0.95):
    result = {"test": "student_t", "method": "Student independent two-sample t-test (equal variances assumed)",
              "status": "ok", "n1": len(a), "n2": len(b), "mean_difference": None,
              "statistic": None, "df": None, "p_value": None, "hedges_g": None, "mean_difference_ci": None}
    if len(a) < 2 or len(b) < 2:
        result["status"] = "insufficient_sample"
        return result
    n1, n2 = len(a), len(b)
    df = n1 + n2 - 2
    difference = _mean(a) - _mean(b)
    pooled = ((n1 - 1) * statistics.variance(a) + (n2 - 1) * statistics.variance(b)) / df
    se = math.sqrt(pooled * (1.0 / n1 + 1.0 / n2)) if pooled > 0 else None
    result.update({"mean_difference": difference, "df": df, "hedges_g": hedges_g(a, b),
                   "mean_difference_ci": mean_difference_ci(difference, se, df, confidence)})
    if se is None or se == 0:
        result["status"] = "zero_variance"
        result["note"] = "Pooled variance is zero; t, p, standardized effect and t CI are undefined."
        return result
    statistic = difference / se
    result.update({"statistic": statistic, "p_value": az.p_two_sided_t(statistic, df)})
    return result


def paired_t(a, b, confidence=0.95):
    """Paired t on b-a; callers must pass complete, corresponding pairs only."""
    result = {"test": "paired_t", "method": "Paired t-test; difference = after/second minus before/first",
              "status": "ok", "n_pairs": len(a), "mean_difference": None, "statistic": None,
              "df": None, "p_value": None, "hedges_g": None, "mean_difference_ci": None}
    if len(a) != len(b) or len(a) < 2:
        result["status"] = "insufficient_sample"
        return result
    differences = [second - first for first, second in zip(a, b)]
    difference = _mean(differences)
    sd = _sd(differences)
    se = sd / math.sqrt(len(differences)) if sd is not None and sd > 0 else None
    df = len(differences) - 1
    correction = 1.0 - 3.0 / (4.0 * df - 1.0) if df > 0.5 else 1.0
    result.update({"mean_difference": difference, "df": df,
                   "hedges_g": correction * difference / sd if sd and sd > 0 else None,
                   "hedges_g_basis": "SD of paired differences (paired dz standardization)",
                   "mean_difference_ci": mean_difference_ci(difference, se, df, confidence),
                   "difference_normality": normality_diagnostic(differences)})
    if se is None or se == 0:
        result["status"] = "zero_variance"
        result["note"] = "Paired differences have zero variance; t, p, standardized effect and t CI are undefined."
        return result
    statistic = difference / se
    result.update({"statistic": statistic, "p_value": az.p_two_sided_t(statistic, df)})
    return result


def mann_whitney(a, b):
    """Two-sided Mann-Whitney U with tie-corrected normal approximation."""
    result = {"test": "mann_whitney", "method": "Mann-Whitney U; two-sided tie-corrected normal approximation",
              "status": "ok", "n1": len(a), "n2": len(b), "u1": None, "u2": None,
              "statistic": None, "p_value": None, "rank_biserial": None,
              "effect_direction": "rank_biserial = 2*U1/(n1*n2)-1; positive means group 1 tends larger"}
    if not a or not b:
        result["status"] = "insufficient_sample"
        return result
    combined = list(a) + list(b)
    ranks = az._ranks(combined)
    n1, n2 = len(a), len(b)
    u1 = sum(ranks[:n1]) - n1 * (n1 + 1) / 2.0
    u2 = n1 * n2 - u1
    mean_u = n1 * n2 / 2.0
    n = n1 + n2
    counts = {}
    for value in combined:
        counts[value] = counts.get(value, 0) + 1
    tie_sum = sum(count ** 3 - count for count in counts.values())
    variance_u = n1 * n2 / 12.0 * ((n + 1) - tie_sum / (n * (n - 1))) if n > 1 else 0.0
    result.update({"u1": u1, "u2": u2, "statistic": u1,
                   "rank_biserial": 2.0 * u1 / (n1 * n2) - 1.0})
    if variance_u <= 0:
        result["status"] = "zero_variance"
        result["note"] = "All observations are tied; the normal-approximation p value is undefined."
        return result
    z = (u1 - mean_u) / math.sqrt(variance_u)
    result["z"] = z
    result["p_value"] = math.erfc(abs(z) / math.sqrt(2.0))
    if min(n1, n2) < 8:
        result["small_sample_note"] = "Normal approximation may be inaccurate for small samples; no exact p is claimed."
    return result


def anova(groups, confidence=0.95):
    del confidence  # eta squared does not use a mean-difference t interval.
    result = {"test": "anova", "method": "One-way independent ANOVA", "status": "ok",
              "statistic": None, "df1": None, "df2": None, "p_value": None, "eta_squared": None}
    groups = [list(group) for group in groups]
    k = len(groups)
    N = sum(len(group) for group in groups)
    if k < 2 or any(not group for group in groups) or N <= k:
        result["status"] = "insufficient_sample"
        return result
    all_values = [v for group in groups for v in group]
    grand = _mean(all_values)
    ssb = sum(len(group) * (_mean(group) - grand) ** 2 for group in groups)
    ssw = sum(sum((v - _mean(group)) ** 2 for v in group) for group in groups)
    sst = ssb + ssw
    df1, df2 = k - 1, N - k
    result.update({"df1": df1, "df2": df2, "eta_squared": ssb / sst if sst > 0 else None})
    if ssw <= 0:
        result["status"] = "zero_variance"
        result["note"] = "Within-group sum of squares is zero; F and p are undefined."
        return result
    statistic = (ssb / df1) / (ssw / df2)
    result.update({"statistic": statistic, "p_value": az.p_f(statistic, df1, df2)})
    return result


def _groups_have_nonfinite(groups):
    return any(not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value)
               for group in groups for value in group)


def kruskal_wallis(groups, dunn=False):
    """Kruskal-Wallis H with tie correction and optional Dunn/Holm comparisons.

    ``epsilon_squared = H / (N - 1)``. Dunn p values use the same pooled ranks
    and tie-corrected variance as the omnibus test, not separate pairwise ranks.
    The chi-square and normal approximations are explicitly not exact tests.
    """
    groups = [list(group) for group in groups]
    result = {"test": "kruskal_wallis",
              "method": "Kruskal-Wallis H with tie correction; chi-square approximation",
              "status": "ok", "H": None, "statistic": None, "df": None, "p_value": None,
              "epsilon_squared": None, "tie_correction": None, "tie_sum": None,
              "n": sum(len(group) for group in groups), "group_sizes": [len(group) for group in groups],
              "dunn_pairwise": [], "dunn_requested": bool(dunn)}
    if _groups_have_nonfinite(groups):
        result["status"] = "invalid_non_finite"
        result["error"] = "Kruskal-Wallis requires only finite numeric observations; no values were imputed."
        return result
    k = len(groups)
    if k < 2 or any(not group for group in groups) or result["n"] <= k:
        result["status"] = "insufficient_sample"
        return result
    combined = [value for group in groups for value in group]
    ranks = az._ranks(combined)
    rank_sums, offset = [], 0
    for group in groups:
        rank_sums.append(sum(ranks[offset:offset + len(group)]))
        offset += len(group)
    n = result["n"]
    h_uncorrected = 12.0 / (n * (n + 1.0)) * sum(
        rank_sum ** 2 / len(group) for rank_sum, group in zip(rank_sums, groups)) - 3.0 * (n + 1.0)
    counts = {}
    for value in combined:
        counts[value] = counts.get(value, 0) + 1
    tie_sum = sum(count ** 3 - count for count in counts.values())
    correction = 1.0 - tie_sum / float(n ** 3 - n)
    result.update({"df": k - 1, "tie_sum": tie_sum, "tie_correction": correction,
                   "H_uncorrected": h_uncorrected})
    if correction <= 0:
        result["status"] = "zero_variance"
        result["note"] = "All observations are tied; tie-corrected H, Dunn z and p values are undefined."
        return result
    h = h_uncorrected / correction
    # Round-off can produce a tiny negative H for pathological floating input.
    if h < 0 and abs(h) < 1e-12:
        h = 0.0
    result.update({"H": h, "statistic": h, "epsilon_squared": h / (n - 1.0),
                   "p_value": az.p_chi2(h, k - 1) if h >= 0 else None})
    if min(len(group) for group in groups) < 5:
        result["small_sample_note"] = "Chi-square/Dunn normal approximations may be inaccurate for small groups; no exact p is claimed."
    if dunn:
        rank_means = [rank_sum / len(group) for rank_sum, group in zip(rank_sums, groups)]
        variance_factor = n * (n + 1.0) / 12.0 - tie_sum / (12.0 * (n - 1.0))
        for i in range(k):
            for j in range(i + 1, k):
                pair = {"group1_index": i, "group2_index": j,
                        "group1_mean_rank": rank_means[i], "group2_mean_rank": rank_means[j],
                        "mean_rank_difference": rank_means[i] - rank_means[j],
                        "z": None, "p_value": None, "p_value_holm": None,
                        "status": "ok", "method": "Dunn pairwise pooled-rank z with tie correction"}
                variance = variance_factor * (1.0 / len(groups[i]) + 1.0 / len(groups[j]))
                if variance <= 0:
                    pair["status"] = "zero_variance"
                else:
                    pair["z"] = pair["mean_rank_difference"] / math.sqrt(variance)
                    pair["p_value"] = az.p_normal_two_sided(pair["z"])
                result["dunn_pairwise"].append(pair)
        valid_pairs = [pair for pair in result["dunn_pairwise"] if pair["p_value"] is not None]
        adjusted = az.holm([pair["p_value"] for pair in valid_pairs]) if valid_pairs else []
        for pair, p_adj in zip(valid_pairs, adjusted):
            pair["p_value_holm"] = p_adj
            pair["reject_holm_at_0.05"] = p_adj < 0.05
        result["dunn_multiple_comparison"] = {
            "method": "Holm-Bonferroni across Dunn pairs within this Kruskal-Wallis test",
            "m": len(valid_pairs), "undefined_p_values_excluded": len(result["dunn_pairwise"]) - len(valid_pairs)}
    return result


def _validate_count_table(table):
    if not isinstance(table, (list, tuple)) or len(table) < 2:
        return "table must be a rectangular list with at least two rows and two columns"
    if not all(isinstance(row, (list, tuple)) for row in table):
        return "every table row must be a list"
    width = len(table[0])
    if width < 2 or any(len(row) != width for row in table):
        return "table must be rectangular with at least two columns"
    for row in table:
        for value in row:
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                return "counts must be finite numbers"
            if value < 0 or int(value) != value:
                return "counts must be non-negative integers"
    return None


def fisher_exact_2x2(table):
    """Two-sided Fisher exact test by summing hypergeometric tables no more probable than observed.

    If any cell is zero, Haldane-Anscombe correction adds 0.5 to every cell for
    the separately labelled corrected odds ratio. The exact p itself is never
    corrected. Raw OR is null when its denominator is zero.
    """
    result = {"test": "fisher_exact_2x2", "method": "Fisher exact two-sided (probability ordering)",
              "status": "ok", "p_value": None, "odds_ratio": None,
              "odds_ratio_corrected": None, "risk_ratio": None, "risk_difference": None,
              "zero_cell_correction": {"applied": False, "method": None, "added_to_each_cell": 0.0}}
    error = _validate_count_table(table)
    if error or len(table) != 2 or len(table[0]) != 2:
        result["status"] = "invalid_non_finite" if error == "counts must be finite numbers" else "invalid"
        result["error"] = error or "Fisher exact requires a 2x2 table"
        return result
    cells = [[int(value) for value in row] for row in table]
    a, b = cells[0]
    c, d = cells[1]
    result["table"] = cells
    row1, row2, col1 = a + b, c + d, a + c
    n = a + b + c + d
    result["n"] = n
    if n == 0 or min(row1, row2, col1, b + d) <= 0:
        result["status"] = "zero_margin"
        result["error"] = "Fisher exact is not informative with an empty row or column margin."
        return result
    if b * c:
        result["odds_ratio"] = a * d / float(b * c)
    risk1, risk2 = a / float(row1), c / float(row2)
    result["risk_difference"] = risk1 - risk2
    if risk2 > 0:
        result["risk_ratio"] = risk1 / risk2
    if 0 in (a, b, c, d):
        corrected = [value + 0.5 for value in (a, b, c, d)]
        result["odds_ratio_corrected"] = corrected[0] * corrected[3] / (corrected[1] * corrected[2])
        corrected_risk1 = corrected[0] / (corrected[0] + corrected[1])
        corrected_risk2 = corrected[2] / (corrected[2] + corrected[3])
        result["risk_ratio_corrected"] = corrected_risk1 / corrected_risk2 if corrected_risk2 else None
        result["zero_cell_correction"] = {
            "applied": True, "method": "Haldane-Anscombe for effect estimates only; not used for Fisher p",
            "added_to_each_cell": 0.5, "corrected_table": [corrected[:2], corrected[2:]]}

    low, high = max(0, row1 - (b + d)), min(row1, col1)
    if high - low + 1 > 1000000:
        result["status"] = "computational_limit"
        result["error"] = "More than 1,000,000 conditional tables would be required; exact p was not computed."
        return result
    # Probabilities relative to the observed table avoid lgamma cancellation.
    relative = {a: 1.0}
    for top_left in range(a, high):
        bottom_right = row2 - col1 + top_left
        ratio = ((col1 - top_left) * (row1 - top_left) /
                 float((top_left + 1) * (bottom_right + 1)))
        relative[top_left + 1] = relative[top_left] * ratio
    for top_left in range(a, low, -1):
        bottom_right = row2 - col1 + top_left
        ratio = (top_left * bottom_right /
                 float((col1 - top_left + 1) * (row1 - top_left + 1)))
        relative[top_left - 1] = relative[top_left] * ratio
    normalization = sum(relative.values())
    selected = [value for value in relative.values() if value <= 1.0 + 1e-12]
    result["p_value"] = min(1.0, sum(selected) / normalization) if normalization > 0 else None
    result["conditional_tables_in_two_sided_p"] = len(selected)
    result["conditional_support_size"] = high - low + 1
    return result


def chi_square_contingency(table, yates_correction=False):
    """Pearson chi-square contingency test with expected-cell diagnostics and Cramer's V."""
    result = {"test": "chi_square_contingency",
              "method": "Pearson chi-square contingency test" + (" with Yates continuity correction" if yates_correction else ""),
              "status": "ok", "statistic": None, "df": None, "p_value": None,
              "cramers_v": None, "expected_counts": None, "warnings": [],
              "yates_correction": bool(yates_correction)}
    error = _validate_count_table(table)
    if error:
        result["status"] = "invalid_non_finite" if error == "counts must be finite numbers" else "invalid"
        result["error"] = error
        return result
    cells = [[int(value) for value in row] for row in table]
    rows, cols = len(cells), len(cells[0])
    row_totals = [sum(row) for row in cells]
    col_totals = [sum(cells[i][j] for i in range(rows)) for j in range(cols)]
    n = sum(row_totals)
    result.update({"table": cells, "n": n})
    if n == 0 or any(total == 0 for total in row_totals + col_totals):
        result["status"] = "zero_margin"
        result["error"] = "Chi-square expected counts are undefined for empty margins."
        return result
    expected = [[row_totals[i] * col_totals[j] / float(n) for j in range(cols)] for i in range(rows)]
    statistic = 0.0
    for i in range(rows):
        for j in range(cols):
            difference = abs(cells[i][j] - expected[i][j])
            if yates_correction and rows == 2 and cols == 2:
                difference = max(0.0, difference - 0.5)
            statistic += difference ** 2 / expected[i][j]
    df = (rows - 1) * (cols - 1)
    small = sum(value < 5 for row in expected for value in row)
    below_one = sum(value < 1 for row in expected for value in row)
    if small:
        result["warnings"].append("%d of %d expected counts are <5; chi-square approximation may be inaccurate." %
                                  (small, rows * cols))
    if below_one:
        result["warnings"].append("%d expected counts are <1; consider exact/design-appropriate inference." % below_one)
    result.update({"statistic": statistic, "df": df, "p_value": az.p_chi2(statistic, df),
                   "cramers_v": math.sqrt(statistic / (n * min(rows - 1, cols - 1))),
                   "expected_counts": expected, "expected_counts_below_5": small,
                   "expected_counts_below_1": below_one})
    return result


def bootstrap_ci(a, b, statistic="mean_difference", B=2000, seed=0, confidence=0.95, method="percentile"):
    """Deterministic stratified nonparametric bootstrap for independent-group effects.

    Resampling is within each group with replacement. Percentile intervals use
    linear interpolation. B is limited to [100, 10000] to prevent accidental
    excessive computation; degenerate Hedges-g resamples are counted, not hidden.
    """
    a, b = list(a), list(b)
    result = {"test": "bootstrap_ci", "status": "ok", "statistic": statistic,
              "method": "stratified nonparametric bootstrap percentile CI; resample independently within groups",
              "interval_method": method, "B": B, "seed": seed, "level": confidence,
              "observed": None, "lower": None, "upper": None,
              "successful_resamples": 0, "degenerate_resamples_excluded": 0}
    if _groups_have_nonfinite([a, b]):
        result["status"] = "invalid_non_finite"
        result["error"] = "Bootstrap inputs must be finite numeric observations."
        return result
    if statistic not in ("mean_difference", "hedges_g"):
        result["status"] = "invalid"
        result["error"] = "statistic must be mean_difference or hedges_g"
        return result
    if method != "percentile" or isinstance(B, bool) or not isinstance(B, int) or not 100 <= B <= 10000:
        result["status"] = "invalid"
        result["error"] = "method must be percentile and integer B must be between 100 and 10000"
        return result
    if isinstance(seed, bool) or not isinstance(seed, int) or not 0 < confidence < 1:
        result["status"] = "invalid"
        result["error"] = "seed must be an integer and confidence must be between 0 and 1"
        return result
    if len(a) < 2 or len(b) < 2:
        result["status"] = "insufficient_sample"
        return result
    observed = _mean(a) - _mean(b) if statistic == "mean_difference" else hedges_g(a, b)
    result["observed"] = observed
    if observed is None or (statistic == "mean_difference" and
                            statistics.variance(a) == 0 and statistics.variance(b) == 0):
        result["status"] = "zero_variance"
        result["note"] = ("Both groups have zero within-group variance; a degenerate bootstrap interval is not inferential."
                          if statistic == "mean_difference" else
                          "The requested standardized effect is undefined at zero pooled variance.")
        return result
    rng = random.Random(seed)
    estimates = []
    for _ in range(B):
        sample_a = [a[rng.randrange(len(a))] for _ in a]
        sample_b = [b[rng.randrange(len(b))] for _ in b]
        estimate = (_mean(sample_a) - _mean(sample_b) if statistic == "mean_difference"
                    else hedges_g(sample_a, sample_b))
        if estimate is None or not math.isfinite(estimate):
            result["degenerate_resamples_excluded"] += 1
        else:
            estimates.append(estimate)
    result["successful_resamples"] = len(estimates)
    if not estimates:
        result["status"] = "zero_variance"
        result["note"] = "Every bootstrap resample was degenerate; no interval is reported."
        return result
    estimates.sort()
    result["lower"] = az.quantile(estimates, (1.0 - confidence) / 2.0)
    result["upper"] = az.quantile(estimates, 1.0 - (1.0 - confidence) / 2.0)
    if result["degenerate_resamples_excluded"]:
        result["status"] = "partial_degenerate_resamples"
        result["note"] = "Degenerate resamples were excluded and counted; interval uses successful resamples only."
    if min(len(a), len(b)) < 5:
        result["small_sample_note"] = "Bootstrap intervals can be unstable in very small samples; resampling does not create information."
    return result


def repeated_measures_anova(measurements):
    """One-way repeated-measures ANOVA for complete subjects-by-conditions rows.

    Input must be a finite rectangular matrix: rows are subjects and columns are
    conditions. Missing rows are never imputed here; the plan adapter excludes
    and counts incomplete subjects before calling this function.
    """
    rows = [list(row) for row in measurements]
    result = {"test": "repeated_measures_anova",
              "method": "One-way repeated-measures ANOVA; complete subjects, condition within subject",
              "status": "ok", "statistic": None, "df1": None, "df2": None, "p_value": None,
              "partial_eta_squared": None, "n_subjects": len(rows),
              "n_conditions": len(rows[0]) if rows else 0}
    if not rows or any(len(row) != result["n_conditions"] for row in rows):
        result["status"] = "invalid"
        result["error"] = "measurements must be a non-empty rectangular subjects-by-conditions matrix"
        return result
    if _groups_have_nonfinite(rows):
        result["status"] = "invalid_non_finite"
        result["error"] = "Repeated-measures measurements must all be finite numeric values."
        return result
    n, k = len(rows), len(rows[0])
    if n < 2 or k < 2:
        result["status"] = "insufficient_sample"
        return result
    grand = _mean([value for row in rows for value in row])
    condition_means = [_mean([row[j] for row in rows]) for j in range(k)]
    subject_means = [_mean(row) for row in rows]
    ss_condition = n * sum((value - grand) ** 2 for value in condition_means)
    ss_subject = k * sum((value - grand) ** 2 for value in subject_means)
    ss_total = sum((value - grand) ** 2 for row in rows for value in row)
    ss_error = sum((row[j] - subject_means[i] - condition_means[j] + grand) ** 2
                   for i, row in enumerate(rows) for j in range(k))
    df1, df2 = k - 1, (k - 1) * (n - 1)
    result.update({"df1": df1, "df2": df2, "condition_means": condition_means,
                   "ss_condition": ss_condition, "ss_subject": ss_subject,
                   "ss_error": ss_error, "ss_total": ss_total,
                   "partial_eta_squared": ss_condition / (ss_condition + ss_error)
                   if ss_condition + ss_error > 0 else None})
    if ss_error <= 0:
        result["status"] = "zero_error_variance"
        result["note"] = "Residual error sum of squares is zero; F and p are undefined rather than infinite."
        return result
    statistic = (ss_condition / df1) / (ss_error / df2)
    result.update({"statistic": statistic, "p_value": az.p_f(statistic, df1, df2)})
    if n < 3:
        result["small_sample_note"] = "Only two complete subjects: df are defined but inference is extremely fragile."
    return result


def _is_missing(value, extra_sentinels):
    return az.is_missing(value) or str(value).strip().lower() in extra_sentinels


def _observations(rows, column, extra_sentinels, predicate=None):
    values, source_rows = [], []
    missing = invalid = 0
    for index, row in enumerate(rows, start=1):
        if predicate is not None and not predicate(row):
            continue
        value = row.get(column)
        if _is_missing(value, extra_sentinels):
            missing += 1
            continue
        number = az.parse_number(value)
        if number is None:
            invalid += 1
            continue
        values.append(number)
        source_rows.append(index)
    return {"values": values, "source_rows_1based": source_rows,
            "missing_excluded": missing, "invalid_excluded": invalid}


def _describe(values):
    result = {"n": len(values), "mean": None, "sd": None, "variance": None, "se": None,
              "median": None, "q1": None, "q3": None, "min": None, "max": None,
              "status": "empty" if not values else "ok"}
    if not values:
        return result
    ordered = sorted(values)
    result.update({"mean": _mean(values), "median": statistics.median(values),
                   "q1": az.quantile(ordered, 0.25), "q3": az.quantile(ordered, 0.75),
                   "min": ordered[0], "max": ordered[-1]})
    if len(values) >= 2:
        variance = _variance(values)
        sd = math.sqrt(variance)
        result.update({"variance": variance, "sd": sd, "se": sd / math.sqrt(len(values))})
        if variance == 0:
            result["status"] = "zero_variance_descriptive"
    return result


def _group_levels(rows, group, extra_sentinels):
    levels, seen = [], set()
    for row in rows:
        value = row.get(group)
        if _is_missing(value, extra_sentinels):
            continue
        label = str(value).strip()
        if label not in seen:
            seen.add(label)
            levels.append(label)
    return levels


def _duplicate_hints(rows, columns, keys):
    seen, duplicate_rows = {}, []
    for index, row in enumerate(rows, start=1):
        signature = tuple("" if row.get(c) is None else str(row.get(c)).strip() for c in columns)
        if signature in seen:
            duplicate_rows.append({"source_row_1based": index, "first_source_row_1based": seen[signature]})
        else:
            seen[signature] = index
    result = {"exact_duplicate_extra_rows": len(duplicate_rows), "exact_duplicates": duplicate_rows,
              "action": "retained and reported; no automatic deduplication"}
    if keys:
        seen_keys, key_rows = {}, []
        for index, row in enumerate(rows, start=1):
            signature = tuple(str(row.get(c, "")).strip().casefold() for c in keys)
            if any(v == "" for v in signature):
                continue
            if signature in seen_keys:
                key_rows.append({"source_row_1based": index, "first_source_row_1based": seen_keys[signature],
                                 "normalized_key": dict(zip(keys, signature))})
            else:
                seen_keys[signature] = index
        result.update({"key_columns": keys, "key_duplicate_extra_rows": len(key_rows), "key_duplicates": key_rows})
    return result


def _unit(plan, column):
    units = plan.get("units") or {}
    if column in units:
        return units[column]
    variable = (plan.get("variables") or {}).get(column) or {}
    return variable.get("unit") if isinstance(variable, dict) else None


def _planned_contingency(spec, rows, columns, extra_sentinels):
    """Build a count table from inline counts or two explicitly planned categorical columns."""
    if "table" in spec:
        return {"table": spec.get("table"), "source_rows_1based": [],
                "missing_excluded": 0, "invalid_excluded": 0}
    row_column, column_column = spec.get("row"), spec.get("column")
    if row_column not in columns or column_column not in columns:
        return {"error": "contingency requires inline table or existing row and column categorical fields"}
    row_levels = spec.get("row_levels") or _group_levels(rows, row_column, extra_sentinels)
    column_levels = spec.get("column_levels") or _group_levels(rows, column_column, extra_sentinels)
    row_levels, column_levels = [str(value) for value in row_levels], [str(value) for value in column_levels]
    if len(row_levels) < 2 or len(column_levels) < 2:
        return {"error": "contingency requires at least two row and two column levels"}
    counts = [[0 for _ in column_levels] for _ in row_levels]
    missing = invalid = 0
    source_rows = []
    for index, row in enumerate(rows, start=1):
        row_value, column_value = row.get(row_column), row.get(column_column)
        if _is_missing(row_value, extra_sentinels) or _is_missing(column_value, extra_sentinels):
            missing += 1
            continue
        row_label, column_label = str(row_value).strip(), str(column_value).strip()
        if row_label not in row_levels or column_label not in column_levels:
            invalid += 1
            continue
        counts[row_levels.index(row_label)][column_levels.index(column_label)] += 1
        source_rows.append(index)
    return {"table": counts, "row": row_column, "column": column_column,
            "row_levels": row_levels, "column_levels": column_levels,
            "source_rows_1based": source_rows, "missing_excluded": missing, "invalid_excluded": invalid}


def _planned_repeated_measurements(spec, rows, columns, extra_sentinels):
    conditions = spec.get("conditions") or spec.get("columns_within")
    subject = spec.get("subject")
    if not isinstance(conditions, list) or len(conditions) < 2 or any(column not in columns for column in conditions):
        return {"error": "repeated_measures_anova requires at least two existing condition columns"}
    if subject is not None and subject not in columns:
        return {"error": "subject column not found"}
    measurements, complete_rows, complete_subjects, excluded = [], [], [], []
    seen = set()
    duplicates = []
    missing = invalid = 0
    for index, row in enumerate(rows, start=1):
        subject_value = str(row.get(subject, index)).strip() if subject else str(index)
        if subject and _is_missing(row.get(subject), extra_sentinels):
            missing += 1
            excluded.append({"source_row_1based": index, "reason": "missing_subject"})
            continue
        if subject_value in seen:
            duplicates.append(subject_value)
        seen.add(subject_value)
        values = [row.get(column) for column in conditions]
        if any(_is_missing(value, extra_sentinels) for value in values):
            missing += 1
            excluded.append({"source_row_1based": index, "subject": subject_value, "reason": "incomplete_subject"})
            continue
        numbers = [az.parse_number(value) for value in values]
        if any(value is None for value in numbers):
            invalid += 1
            excluded.append({"source_row_1based": index, "subject": subject_value, "reason": "invalid_numeric_measurement"})
            continue
        measurements.append(numbers)
        complete_rows.append(index)
        complete_subjects.append(subject_value)
    if duplicates:
        return {"error": "duplicate subject IDs violate one-row-per-subject wide input: %s" % sorted(set(duplicates)),
                "duplicate_subjects": sorted(set(duplicates)), "excluded_subjects": excluded}
    return {"measurements": measurements, "conditions": conditions, "subject": subject,
            "source_rows_1based": complete_rows, "complete_subjects": complete_subjects,
            "missing_excluded": missing, "invalid_excluded": invalid, "excluded_subjects": excluded}


def run_analysis(data_path, plan, out_dir):
    if not isinstance(plan, dict):
        raise StatError("plan JSON must contain an object")
    try:
        header_option = az.normalize_header_option(plan.get("header", plan.get("header_present")))
        table = load_input(data_path, plan.get("sheet", plan.get("table")), header=header_option)
    except StatError:
        raise
    except Exception as exc:
        raise StatError(str(exc)) from exc
    rows = table.get("rows") or []
    columns = list(table.get("columns") or [])
    extra_sentinels = {str(v).strip().lower() for v in plan.get("missing_sentinels", [])}
    confidence = float(plan.get("confidence_level", 0.95))
    if not 0 < confidence < 1:
        raise StatError("confidence_level must be between 0 and 1")
    os.makedirs(out_dir, exist_ok=True)
    warnings = ["p values quantify compatibility under model assumptions; they do not prove truth, absence of effect, or causality."]
    descriptive = []
    requests = plan.get("descriptive", plan.get("describe"))
    if requests is None:
        requests = [col for col in columns if not az.ID_LIKE.search(col) and az.infer_numeric_col(rows, col)]
    if isinstance(requests, str):
        requests = [requests]
    for request in requests:
        if isinstance(request, str):
            request = {"column": request}
        column = request.get("column", request.get("outcome"))
        group = request.get("by", request.get("group"))
        if column not in columns:
            descriptive.append({"column": column, "status": "invalid", "error": "column not found"})
            continue
        predicates = [(None, None)]
        if group:
            if group not in columns:
                descriptive.append({"column": column, "group": group, "status": "invalid", "error": "group column not found"})
                continue
            predicates = [(level, lambda row, g=group, level=level: str(row.get(g, "")).strip() == level)
                          for level in _group_levels(rows, group, extra_sentinels)]
        for level, predicate in predicates:
            observed = _observations(rows, column, extra_sentinels, predicate)
            item = {"column": column, "group_column": group, "group": level, "unit": _unit(plan, column),
                    **_describe(observed["values"]),
                    "missing_excluded": observed["missing_excluded"], "invalid_excluded": observed["invalid_excluded"],
                    "source_rows_1based": observed["source_rows_1based"]}
            descriptive.append(item)

    tests = []
    for index, spec in enumerate(plan.get("tests") or [], start=1):
        if not isinstance(spec, dict):
            tests.append({"plan_index": index, "status": "invalid", "error": "test must be an object"})
            continue
        kind = str(spec.get("type", spec.get("test", ""))).lower()
        name = spec.get("name") or "%s_%d" % (kind or "test", index)
        base = {"plan_index": index, "name": name, "requested_type": kind,
                "unit": _unit(plan, spec.get("outcome", spec.get("before", spec.get("first", "")))),
                "missing_excluded": 0, "invalid_excluded": 0, "source_rows_1based": []}
        if kind in ("fisher_exact", "fisher_exact_2x2", "chi_square", "chi_square_contingency"):
            planned = _planned_contingency(spec, rows, columns, extra_sentinels)
            if planned.get("error"):
                result = {"test": kind, "status": "invalid", "error": planned["error"]}
            elif kind in ("fisher_exact", "fisher_exact_2x2"):
                result = fisher_exact_2x2(planned["table"])
            else:
                result = chi_square_contingency(planned["table"], bool(spec.get("yates_correction", False)))
            result = {**base, **{key: value for key, value in planned.items() if key != "table"}, **result}
            result["interpretation"] = ("Effect estimates and expected-cell warnings must accompany p; associations are not causal."
                                        if result.get("p_value") is not None else
                                        "No inferential p value is available; inspect the explicit status and table margins.")
            tests.append(result)
            continue
        if kind in ("repeated_measures_anova", "repeated_anova", "rm_anova"):
            planned = _planned_repeated_measurements(spec, rows, columns, extra_sentinels)
            if planned.get("error"):
                result = {"test": "repeated_measures_anova", "status": "invalid", "error": planned["error"],
                          "excluded_subjects": planned.get("excluded_subjects", [])}
            else:
                result = repeated_measures_anova(planned["measurements"])
            result = {**base, **{key: value for key, value in planned.items() if key != "measurements"}, **result}
            result["unit"] = _unit(plan, (spec.get("conditions") or [""])[0])
            result["interpretation"] = ("Within-subject condition effect; complete subjects only, with exclusions explicitly counted."
                                        if result.get("p_value") is not None else
                                        "No repeated-measures p value is available; inspect complete-case and variance status.")
            tests.append(result)
            continue
        if kind == "paired_t":
            first = spec.get("before", spec.get("first", spec.get("column1")))
            second = spec.get("after", spec.get("second", spec.get("column2")))
            if first not in columns or second not in columns:
                tests.append({**base, "test": kind, "status": "invalid", "error": "paired columns not found"})
                continue
            a, b, source_rows = [], [], []
            missing = invalid = 0
            for row_index, row in enumerate(rows, start=1):
                v1, v2 = row.get(first), row.get(second)
                if _is_missing(v1, extra_sentinels) or _is_missing(v2, extra_sentinels):
                    missing += 1
                    continue
                n1, n2 = az.parse_number(v1), az.parse_number(v2)
                if n1 is None or n2 is None:
                    invalid += 1
                    continue
                a.append(n1)
                b.append(n2)
                source_rows.append(row_index)
            result = paired_t(a, b, confidence)
            result.update(base, before=first, after=second, missing_excluded=missing,
                          invalid_excluded=invalid, source_rows_1based=source_rows)
            result["unit"] = _unit(plan, second) or _unit(plan, first)
            tests.append(result)
            continue

        outcome, group = spec.get("outcome", spec.get("column")), spec.get("group")
        if outcome not in columns or group not in columns:
            tests.append({**base, "test": kind, "status": "invalid", "error": "outcome/group column not found"})
            continue
        levels = spec.get("groups") or _group_levels(rows, group, extra_sentinels)
        levels = [str(level) for level in levels]
        group_results = []
        for level in levels:
            predicate = lambda row, g=group, level=level: (
                not _is_missing(row.get(g), extra_sentinels) and str(row.get(g, "")).strip() == level)
            observed = _observations(rows, outcome, extra_sentinels, predicate)
            group_results.append({"label": level, **_describe(observed["values"]),
                                  "missing_excluded": observed["missing_excluded"],
                                  "invalid_excluded": observed["invalid_excluded"],
                                  "source_rows_1based": observed["source_rows_1based"]})
        raw_groups = []
        for level in levels:
            predicate = lambda row, g=group, level=level: (
                not _is_missing(row.get(g), extra_sentinels) and str(row.get(g, "")).strip() == level)
            raw_groups.append(_observations(rows, outcome, extra_sentinels, predicate)["values"])
        base.update({"test": kind, "outcome": outcome, "group_column": group, "groups": group_results,
                     "group_levels": levels,
                     "missing_excluded": sum(item["missing_excluded"] for item in group_results),
                     "invalid_excluded": sum(item["invalid_excluded"] for item in group_results),
                     "group_missing_excluded": sum(_is_missing(row.get(group), extra_sentinels) for row in rows),
                     "source_rows_1based": [row for item in group_results for row in item["source_rows_1based"]],
                     "normality_diagnostics": {item["label"]: normality_diagnostic(raw_groups[i])
                                                for i, item in enumerate(group_results)},
                     "variance_diagnostic": variance_diagnostic(raw_groups)})
        if kind in ("welch_t", "student_t", "mann_whitney"):
            if len(raw_groups) != 2:
                result = {"test": kind, "status": "invalid", "error": "exactly two non-empty group labels must be selected"}
            elif kind == "welch_t":
                result = welch_t(raw_groups[0], raw_groups[1], confidence)
            elif kind == "student_t":
                result = student_t(raw_groups[0], raw_groups[1], confidence)
            else:
                result = mann_whitney(raw_groups[0], raw_groups[1])
        elif kind == "anova":
            result = anova(raw_groups, confidence)
        elif kind in ("kruskal_wallis", "kruskal", "kw"):
            dunn_option = spec.get("post_hoc", spec.get("dunn", False))
            if dunn_option not in (False, None, True, "dunn", "dunn_holm"):
                result = {"test": "kruskal_wallis", "status": "invalid",
                          "error": "post_hoc must be true, 'dunn', or 'dunn_holm'; no post-hoc method is selected automatically"}
            else:
                result = kruskal_wallis(raw_groups, dunn=bool(dunn_option))
                for pair in result.get("dunn_pairwise", []):
                    pair["group1"] = levels[pair["group1_index"]]
                    pair["group2"] = levels[pair["group2_index"]]
        else:
            result = {"test": kind, "status": "invalid",
                      "error": "supported tests: welch_t, student_t, paired_t, anova, mann_whitney, kruskal_wallis, fisher_exact_2x2, chi_square_contingency, repeated_measures_anova"}
        result = {**base, **result}
        bootstrap = spec.get("bootstrap", spec.get("bootstrap_ci"))
        if bootstrap is not None:
            if kind not in ("welch_t", "student_t") or len(raw_groups) != 2:
                result["bootstrap_ci"] = {"status": "invalid", "error": "bootstrap is supported only for a planned independent two-group t test"}
            else:
                if bootstrap is True:
                    bootstrap = {}
                if not isinstance(bootstrap, dict):
                    result["bootstrap_ci"] = {"status": "invalid", "error": "bootstrap must be an object or true"}
                else:
                    result["bootstrap_ci"] = bootstrap_ci(
                        raw_groups[0], raw_groups[1], statistic=bootstrap.get("statistic", "mean_difference"),
                        B=bootstrap.get("B", 2000), seed=bootstrap.get("seed", 0),
                        confidence=float(bootstrap.get("confidence_level", confidence)),
                        method=bootstrap.get("method", "percentile"))
        result = _round_free_json(result)
        if result.get("p_value") is not None:
            result["interpretation"] = "Report effect size, interval and diagnostics together; this p value is not proof."
        else:
            result["interpretation"] = "No inferential p value is available; inspect the explicit status and data limitations."
        tests.append(result)

    # One Holm family across all computable plan tests. Undefined p values stay null.
    valid = [(i, test["p_value"]) for i, test in enumerate(tests)
             if isinstance(test.get("p_value"), (int, float)) and math.isfinite(test["p_value"])]
    adjusted = az.holm([p for _i, p in valid]) if valid else []
    for (original_index, _p), p_adj in zip(valid, adjusted):
        tests[original_index]["p_value_holm"] = p_adj
        tests[original_index]["reject_holm_at_0.05"] = p_adj < 0.05
    for test in tests:
        test.setdefault("p_value_holm", None)
        test.setdefault("reject_holm_at_0.05", None)
    duplicate_keys = plan.get("duplicate_keys", [])
    if isinstance(duplicate_keys, str):
        duplicate_keys = [duplicate_keys]
    missing_keys = sorted(set(duplicate_keys) - set(columns))
    if missing_keys:
        raise StatError("duplicate_keys not found: %s" % missing_keys)
    duplicates = _duplicate_hints(rows, columns, duplicate_keys)
    if duplicates["exact_duplicate_extra_rows"]:
        warnings.append("Exact duplicate records are retained; review whether they are true replicates before interpreting n.")
    if duplicates.get("key_duplicate_extra_rows"):
        warnings.append("Normalized key duplicates are retained; review experimental independence.")
    if any(test.get("status") != "ok" for test in tests):
        warnings.append("One or more requested tests are invalid, insufficient, or zero-variance; null p values are intentional.")
    if any(test.get("test") == "mann_whitney" and test.get("small_sample_note") for test in tests):
        warnings.append("Small-sample Mann-Whitney p values use a normal approximation, not an exact permutation distribution.")
    if any(test.get("test") == "kruskal_wallis" and test.get("small_sample_note") for test in tests):
        warnings.append("Small-group Kruskal-Wallis/Dunn p values use chi-square/normal approximations, not exact permutation distributions.")
    for test in tests:
        for warning in test.get("warnings") or []:
            warnings.append("%s: %s" % (test.get("name"), warning))
        if test.get("zero_cell_correction", {}).get("applied"):
            warnings.append("%s: zero cells triggered the separately reported +0.5 effect-estimate correction; Fisher p used original counts." % test.get("name"))
        bootstrap = test.get("bootstrap_ci") or {}
        if bootstrap and bootstrap.get("status") != "ok":
            warnings.append("%s: bootstrap status=%s; inspect statistics.json." % (test.get("name"), bootstrap.get("status")))
    status = "partial" if not rows or any(item.get("status") in ("invalid", "empty") for item in descriptive) or any(
        test.get("status") != "ok" or (test.get("bootstrap_ci") and test["bootstrap_ci"].get("status") != "ok")
        for test in tests) else "success"
    result = {
        "status": status,
        "input": {"file": os.path.basename(data_path), "sha256": sha256_file(data_path),
                  "sheet_or_table": table.get("sheet"), "rows": len(rows), "columns": columns,
                  "source_row_numbering": "1-based data rows, excluding the header"},
        "plan": plan, "confidence_level": confidence, "descriptive_statistics": descriptive,
        "tests": tests,
        "multiple_comparison": {"method": "Holm-Bonferroni", "family": "all computable tests in plan",
                                "m": len(valid), "undefined_p_values_excluded": len(tests) - len(valid)},
        "duplicate_records": duplicates, "warnings": warnings,
        "sources": [{"file": os.path.basename(data_path), "sha256": sha256_file(data_path)}],
        "change_records": [{"action": "load", "detail": "input hashed; source rows retained"},
                           {"action": "analyze", "detail": "per-analysis missing/invalid exclusion; descriptive and requested tests"},
                           {"action": "adjust", "detail": "Holm adjustment over computable plan p values"}],
    }
    result = _round_free_json(result)
    write_json(os.path.join(out_dir, "statistics.json"), result)
    with open(os.path.join(out_dir, "report.md"), "w", encoding="utf-8") as handle:
        handle.write(build_report(result))
    return result


def _fmt(value):
    if value is None:
        return "NA"
    if isinstance(value, float):
        return "%.6g" % value
    return str(value)


def build_report(result):
    lines = ["# 统计分析报告", "", "- 状态：**%s**" % result["status"],
             "- 来源：`%s`；SHA-256 `%s`；%d 行。" %
             (result["input"]["file"], result["input"]["sha256"], result["input"]["rows"]),
             "- 行号为排除表头后的 1-based 源数据行；缺失/非法值按分析排除并计数，不做填补。",
             "- **p 值不是对假设、无效效应或因果关系的证明；须结合效应量、区间、设计和诊断。**", "",
             "## 描述统计", "", "| 列 | 组 | 单位 | n | 均值 | SD | 中位数 | Q1 | Q3 | 缺失排除 | 非法排除 | 状态 |",
             "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|"]
    for item in result["descriptive_statistics"]:
        lines.append("| %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |" % tuple(
            _fmt(item.get(key)) for key in ("column", "group", "unit", "n", "mean", "sd", "median", "q1", "q3",
                                             "missing_excluded", "invalid_excluded", "status")))
    lines.extend(["", "## 计划检验与 Holm 校正", "",
                  "| 名称 | 方法 | 状态 | n/组 | 统计量 | df | p | Holm p | 均值差 | t/bootstrap CI | 效应量 |",
                  "|---|---|---|---|---|---:|---:|---:|---:|---:|---:|"])
    for test in result["tests"]:
        groups = "; ".join("%s:n=%s" % (group.get("label"), group.get("n")) for group in test.get("groups", []))
        if test.get("test") == "paired_t":
            groups = "pairs=%s" % test.get("n_pairs")
        elif test.get("test") == "repeated_measures_anova":
            groups = "subjects=%s; conditions=%s" % (test.get("n_subjects"), test.get("n_conditions"))
        elif test.get("test") in ("fisher_exact_2x2", "chi_square_contingency"):
            groups = "n=%s" % test.get("n")
        ci = test.get("mean_difference_ci") or {}
        ci_text = "[%s, %s] (level=%s)" % (_fmt(ci.get("lower")), _fmt(ci.get("upper")), _fmt(ci.get("level"))) if ci else "NA"
        bootstrap = test.get("bootstrap_ci") or {}
        if bootstrap:
            ci_text += "; bootstrap %s [%s, %s] (B=%s, seed=%s, status=%s)" % (
                bootstrap.get("statistic"), _fmt(bootstrap.get("lower")), _fmt(bootstrap.get("upper")),
                bootstrap.get("B"), bootstrap.get("seed"), bootstrap.get("status"))
        df = test.get("df", ",".join(_fmt(test.get(k)) for k in ("df1", "df2")) if test.get("df1") is not None else None)
        effects = []
        for key in ("hedges_g", "eta_squared", "epsilon_squared", "partial_eta_squared", "rank_biserial",
                    "odds_ratio", "odds_ratio_corrected", "risk_ratio", "risk_difference", "cramers_v"):
            if test.get(key) is not None:
                effects.append("%s=%s" % (key, _fmt(test.get(key))))
        lines.append("| %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |" % tuple(_fmt(v) for v in (
            test.get("name"), test.get("method", test.get("test")), test.get("status"), groups,
            test.get("statistic"), df, test.get("p_value"), test.get("p_value_holm"), test.get("mean_difference"),
            ci_text, "; ".join(effects) or None)))
        lines.append("\n> %s：%s 缺失排除=%s，非法排除=%s；诊断详见 `statistics.json`。" %
                     (test.get("name"), test.get("interpretation", test.get("error", "")),
                      test.get("missing_excluded"), test.get("invalid_excluded")))
        if test.get("dunn_pairwise"):
            lines.extend(["", "| Dunn 组1 | Dunn 组2 | 平均秩差 | z | p | Holm p | 状态 |", "|---|---|---:|---:|---:|---:|---|"])
            for pair in test["dunn_pairwise"]:
                lines.append("| %s | %s | %s | %s | %s | %s | %s |" % tuple(_fmt(pair.get(key)) for key in (
                    "group1", "group2", "mean_rank_difference", "z", "p_value", "p_value_holm", "status")))
    lines.extend(["", "## 重复记录提示", "", "```json", json.dumps(result["duplicate_records"], ensure_ascii=False, indent=2),
                  "```", "", "## 不确定性", ""])
    lines.extend("- %s" % warning for warning in result["warnings"])
    lines.extend(["", "正态性使用偏度/峰度及 n≥8 时的 Jarque-Bera 渐近诊断；方差诊断使用中位数偏差的 Brown-Forsythe/Levene。诊断不替代实验设计与图形检查。", ""])
    return "\n".join(lines)


def _self_test():
    a, b = [1.0, 2.0, 3.0], [3.0, 5.0, 7.0]
    welch = welch_t(a, b)
    assert welch["status"] == "ok" and abs(welch["mean_difference"] + 3.0) < 1e-12
    assert abs(welch["statistic"] - (-3.0 / math.sqrt(5.0 / 3.0))) < 1e-12
    student = student_t(a, b)
    assert student["status"] == "ok" and abs(student["df"] - 4) < 1e-12
    paired = paired_t([1.0, 2.0, 4.0], [2.0, 4.0, 8.0])
    assert paired["status"] == "ok" and paired["n_pairs"] == 3
    assert abs(paired["mean_difference"] - 7.0 / 3.0) < 1e-12
    adjusted = az.holm([0.01, 0.04, 0.03])
    assert all(abs(x - y) < 1e-12 for x, y in zip(adjusted, [0.03, 0.06, 0.06])), adjusted
    zero = welch_t([1.0, 1.0], [1.0, 1.0])
    assert zero["status"] == "zero_variance" and zero["p_value"] is None
    mw = mann_whitney([1.0, 2.0], [3.0, 4.0])
    assert mw["u1"] == 0 and mw["rank_biserial"] == -1
    an = anova([[1.0, 2.0], [3.0, 4.0], [5.0, 6.0]])
    assert an["status"] == "ok" and abs(an["eta_squared"] - 16.0 / 17.5) < 1e-12
    kw = kruskal_wallis([[1.0, 2.0, 2.0], [3.0, 4.0], [5.0, 6.0, 6.0]], dunn=True)
    assert abs(kw["H"] - 262.5 / 41.0) < 1e-12 and kw["df"] == 2
    assert len(kw["dunn_pairwise"]) == 3 and all(pair["p_value_holm"] is not None for pair in kw["dunn_pairwise"])
    fisher = fisher_exact_2x2([[1, 9], [11, 3]])
    assert abs(fisher["p_value"] - 0.0027594561852200836) < 1e-12
    assert abs(fisher["odds_ratio"] - 1.0 / 33.0) < 1e-12
    corrected = fisher_exact_2x2([[1, 0], [2, 3]])
    assert corrected["odds_ratio"] is None and corrected["zero_cell_correction"]["applied"]
    chi = chi_square_contingency([[10, 20], [30, 40]])
    assert abs(chi["statistic"] - 0.7936507936507936) < 1e-12
    assert chi_square_contingency([[1, 2], [3, 4]])["warnings"]
    repeated = repeated_measures_anova([[1, 2, 3], [2, 3, 4], [3, 4, 6], [4, 5, 7]])
    assert repeated["status"] == "ok" and (repeated["df1"], repeated["df2"]) == (2, 6)
    boot1 = bootstrap_ci(a, b, B=200, seed=19)
    boot2 = bootstrap_ci(a, b, B=200, seed=19)
    assert boot1 == boot2 and boot1["successful_resamples"] == 200
    assert kruskal_wallis([[1.0, float("nan")], [2.0]])["status"] == "invalid_non_finite"
    assert fisher_exact_2x2([[1, float("inf")], [2, 3]])["status"] == "invalid_non_finite"
    assert repeated_measures_anova([[1, float("nan")], [2, 3]])["status"] == "invalid_non_finite"
    with tempfile.TemporaryDirectory(prefix="statcheck_selftest_") as tmp:
        source = os.path.join(tmp, "synthetic.csv")
        with open(source, "w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(["group", "value", "pre", "post"])
            writer.writerows([["A", "1", "1", "2"], ["A", "2", "2", "4"], ["A", "NA", "4", "8"],
                              ["B", "3", "1", "2"], ["B", "4", "2", "5"], ["B", "5", "3", "7"]])
        plan = {"descriptive": ["value"],
                "tests": [{"name": "welch", "type": "welch_t", "outcome": "value", "group": "group", "groups": ["A", "B"]},
                          {"name": "student", "type": "student_t", "outcome": "value", "group": "group", "groups": ["A", "B"]},
                          {"name": "paired", "type": "paired_t", "before": "pre", "after": "post"}]}
        result = run_analysis(source, plan, os.path.join(tmp, "out"))
        assert result["tests"][0]["missing_excluded"] == 1
        assert result["tests"][0]["groups"][0]["n"] == 2
        assert result["tests"][2]["n_pairs"] == 6
        assert result["multiple_comparison"]["m"] == 3
        assert all(test["p_value_holm"] is not None for test in result["tests"])
        with open(os.path.join(tmp, "out", "statistics.json"), encoding="utf-8") as handle:
            text = handle.read()
        assert "NaN" not in text and "Infinity" not in text
        advanced_source = os.path.join(tmp, "advanced.csv")
        with open(advanced_source, "w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(["subject", "group", "value", "t1", "t2", "t3"])
            writer.writerows([["S1", "A", 1, 1, 2, 3], ["S2", "A", 2, 2, 3, 4],
                              ["S3", "A", 2, 3, 4, 6], ["S4", "B", 3, 4, 5, 7],
                              ["S5", "B", 4, 1, 3, 4], ["S6", "C", 5, 2, 4, 5],
                              ["S7", "C", 6, 3, 5, 8], ["S8", "C", 6, 4, 6, 9]])
        advanced_plan = {"descriptive": [], "tests": [
            {"name": "kw", "type": "kruskal_wallis", "outcome": "value", "group": "group", "post_hoc": "dunn_holm"},
            {"name": "fisher", "type": "fisher_exact_2x2", "table": [[1, 9], [11, 3]]},
            {"name": "chi", "type": "chi_square_contingency", "table": [[10, 20], [30, 40]]},
            {"name": "rm", "type": "repeated_measures_anova", "subject": "subject", "conditions": ["t1", "t2", "t3"]},
            {"name": "boot", "type": "welch_t", "outcome": "value", "group": "group", "groups": ["A", "B"],
             "bootstrap": {"statistic": "mean_difference", "B": 200, "seed": 19}}]}
        advanced = run_analysis(advanced_source, advanced_plan, os.path.join(tmp, "advanced-out"))
        assert advanced["tests"][0]["dunn_pairwise"][0]["group1"] == "A"
        assert advanced["tests"][3]["n_subjects"] == 8
        assert advanced["tests"][4]["bootstrap_ci"]["seed"] == 19
        assert advanced["multiple_comparison"]["m"] == 5
        print(json.dumps({"ok": True, "checks": ["known_welch_student", "paired", "Holm", "zero_variance",
                          "mann_whitney_anova", "kruskal_wallis_dunn", "fisher_chi_square", "repeated_measures",
                          "bootstrap_reproducibility", "nonfinite_rejection", "missing_exclusion", "json_no_nan"]}, ensure_ascii=False))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Auditable statistical checks with stdlib-only fallbacks")
    parser.add_argument("--self-test", action="store_true")
    sub = parser.add_subparsers(dest="command")
    run = sub.add_parser("run", help="run a statistical plan")
    run.add_argument("--data", required=True)
    run.add_argument("--plan", required=True, help="JSON file or inline JSON object")
    run.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    if args.self_test:
        return _self_test()
    if args.command != "run":
        parser.error("use run --data FILE --plan JSON --out DIR, or --self-test")
    try:
        if os.path.isfile(args.plan):
            with open(args.plan, "r", encoding="utf-8-sig") as handle:
                plan = json.load(handle)
        else:
            plan = json.loads(args.plan)
        result = run_analysis(args.data, plan, args.out)
        print(json.dumps({"ok": True, "status": result["status"], "out": os.path.abspath(args.out),
                          "tests": len(result["tests"]), "warnings": result["warnings"]}, ensure_ascii=False, indent=2))
        return 0 if result["status"] == "success" else 2
    except (StatError, json.JSONDecodeError, OSError, KeyError) as exc:
        print(json.dumps({"ok": False, "status": "error", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
