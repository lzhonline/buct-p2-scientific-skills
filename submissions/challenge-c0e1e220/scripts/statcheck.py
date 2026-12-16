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
        else:
            result = {"test": kind, "status": "invalid",
                      "error": "supported tests: welch_t, student_t, paired_t, anova, mann_whitney"}
        result = {**base, **result}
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
    status = "partial" if not rows or any(item.get("status") in ("invalid", "empty") for item in descriptive) or any(
        test.get("status") != "ok" for test in tests) else "success"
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
                  "| 名称 | 方法 | 状态 | n/组 | 统计量 | df | p | Holm p | 均值差 | 95%或其他水平CI | Hedges g | eta² | rank-biserial |",
                  "|---|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"])
    for test in result["tests"]:
        groups = "; ".join("%s:n=%s" % (group.get("label"), group.get("n")) for group in test.get("groups", []))
        if test.get("test") == "paired_t":
            groups = "pairs=%s" % test.get("n_pairs")
        ci = test.get("mean_difference_ci") or {}
        ci_text = "[%s, %s] (level=%s)" % (_fmt(ci.get("lower")), _fmt(ci.get("upper")), _fmt(ci.get("level"))) if ci else "NA"
        df = test.get("df", ",".join(_fmt(test.get(k)) for k in ("df1", "df2")) if test.get("df1") is not None else None)
        lines.append("| %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |" % tuple(_fmt(v) for v in (
            test.get("name"), test.get("method", test.get("test")), test.get("status"), groups,
            test.get("statistic"), df, test.get("p_value"), test.get("p_value_holm"), test.get("mean_difference"),
            ci_text, test.get("hedges_g"), test.get("eta_squared"), test.get("rank_biserial"))))
        lines.append("\n> %s：%s 缺失排除=%s，非法排除=%s；诊断详见 `statistics.json`。" %
                     (test.get("name"), test.get("interpretation", test.get("error", "")),
                      test.get("missing_excluded"), test.get("invalid_excluded")))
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
        print(json.dumps({"ok": True, "checks": ["known_welch_student", "paired", "Holm", "zero_variance",
                          "mann_whitney_anova", "missing_exclusion", "json_no_nan"]}, ensure_ascii=False))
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
