#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deterministic, non-imputing scientific table cleaning.

Usage:
  python clean_data.py --self-test
  python clean_data.py clean --data FILE --rules JSON --out DIR

CSV/TSV/TXT, XLSX and SQLite inputs are read through the copied analyze.py.
The cleaned representation is always CSV. Missing and invalid source values are
never replaced by means, models, neighbouring rows, or values from duplicates.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import re
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import analyze as az  # noqa: E402


class CleaningError(ValueError):
    """An explicit input or rule error (the CLI returns non-zero)."""


def _norm_unit(unit):
    value = str(unit or "").strip().replace("μ", "u").replace("µ", "u")
    value = re.sub(r"\s+", "", value)
    # Case is scientifically meaningful: mm is millimetre while mM is millimolar.
    if value in {"M", "uM", "nM", "mM", "m", "cm", "mm", "um", "nm",
                 "s", "ms", "min", "h", "day"}:
        return value
    upper_aliases = {"UM": "uM", "NM": "nM", "MM": "mM"}
    if value.upper() in upper_aliases:
        return upper_aliases[value.upper()]
    aliases = {"ug/ml": "ug/mL", "mg/l": "mg/L", "ug/l": "ug/L", "g/l": "g/L",
               "ng/ml": "ng/mL", "mg/dl": "mg/dL", "mg/ml": "mg/mL", "mg/kg": "mg/kg",
               "ug/g": "ug/g", "g/kg": "g/kg", "mg/g": "mg/g", "ug/kg": "ug/kg",
               "ng/g": "ng/g", "sec": "s", "hr": "h"}
    return aliases.get(value.lower(), value)


# Scales within one explicitly defined dimension. No guessed meaning for ppm,
# percent, assay-specific units, or unknown labels.
_UNIT_SCALES = {
    "mass_concentration": (("ug/mL", 1.0), ("mg/L", 1.0), ("g/L", 1000.0),
                           ("mg/mL", 1000.0), ("ug/L", 0.001), ("ng/mL", 0.001),
                           ("mg/dL", 10.0)),
    "mass_ratio": (("mg/kg", 1.0), ("ug/g", 1.0), ("g/kg", 1000.0),
                   ("mg/g", 1000.0), ("ug/kg", 0.001), ("ng/g", 0.001)),
    "molar_concentration": (("uM", 1.0), ("nM", 0.001), ("mM", 1000.0), ("M", 1000000.0)),
    "time": (("s", 1.0), ("ms", 0.001), ("min", 60.0), ("h", 3600.0), ("day", 86400.0)),
    "length": (("m", 1.0), ("cm", 0.01), ("mm", 0.001), ("um", 0.000001), ("nm", 1e-9)),
}


def conversion_factor(source, target):
    """Return an explicit multiplicative factor or raise for unknown units."""
    src, dst = _norm_unit(source), _norm_unit(target)
    if not src or not dst:
        raise CleaningError("unit conversion requires non-empty from/to units")
    if src == dst:
        return 1.0
    for entries in _UNIT_SCALES.values():
        scales = {name: factor for name, factor in entries}
        if src in scales and dst in scales:
            return scales[src] / scales[dst]
    known = sorted({name for entries in _UNIT_SCALES.values() for name, _factor in entries})
    raise CleaningError("unknown or cross-dimension unit conversion %r -> %r; known units: %s" %
                        (source, target, ", ".join(known)))


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_input(path, selector=None, header=None):
    """Load one explicitly selected table; never silently select among many."""
    ext = os.path.splitext(path)[1].lower()
    if not os.path.isfile(path):
        raise CleaningError("input file does not exist: %s" % path)
    try:
        if ext in (".csv", ".tsv", ".txt"):
            table = az.load_csv_like(path, header=header)
            tables = [table]
        elif ext == ".xlsx":
            if header is not None:
                raise CleaningError("rules.header is supported only for CSV/TSV/TXT inputs")
            tables = az.load_xlsx(path)
        elif ext in (".sqlite", ".sqlite3", ".db"):
            if header is not None:
                raise CleaningError("rules.header is supported only for CSV/TSV/TXT inputs")
            tables = az.load_sqlite(path)
        else:
            raise CleaningError("unsupported input extension %r; use CSV/TSV/TXT, XLSX, or SQLite" % ext)
    except CleaningError:
        raise
    except Exception as exc:
        raise CleaningError("failed to read %s: %s" % (path, exc)) from exc
    tables = [t for t in tables if not t.get("error")]
    if not tables:
        raise CleaningError("no readable table in %s" % path)
    if selector is not None:
        matches = [t for t in tables if str(t.get("sheet", "")) == str(selector)]
        if not matches:
            raise CleaningError("sheet/table %r not found; available: %s" %
                                (selector, [t.get("sheet") for t in tables]))
        return matches[0]
    if len(tables) != 1:
        raise CleaningError("input contains multiple sheets/tables; set rules.sheet explicitly: %s" %
                            [t.get("sheet") for t in tables])
    return tables[0]


def _sentinels(rules):
    configured = rules.get("missing_sentinels", [])
    if isinstance(configured, str):
        configured = [configured]
    if not isinstance(configured, list) or not all(isinstance(v, (str, int, float)) for v in configured):
        raise CleaningError("rules.missing_sentinels must be a string or an array of scalars")
    values = set() if rules.get("default_missing_sentinels") is False else set(az.MISSING_STRINGS)
    values.update(str(v).strip().lower() for v in configured)
    return values


def _is_missing(value, sentinels):
    if value is None:
        return True
    if isinstance(value, float) and not math.isfinite(value):
        return True
    text = str(value).strip()
    return text == "" or text.lower() in sentinels


def _column_rules(rules):
    columns = rules.get("columns", {})
    if not isinstance(columns, dict):
        raise CleaningError("rules.columns must be an object keyed by column name")
    result = {}
    for name, spec in columns.items():
        if isinstance(spec, str):
            spec = {"type": spec}
        if not isinstance(spec, dict):
            raise CleaningError("column rule for %r must be an object or type string" % name)
        result[str(name)] = dict(spec)
    for name, dtype in (rules.get("types") or {}).items():
        result.setdefault(str(name), {})["type"] = dtype
    units = rules.get("units") or {}
    if isinstance(units, list):
        units = {item.get("column"): item for item in units if isinstance(item, dict)}
    if not isinstance(units, dict):
        raise CleaningError("rules.units must be an object or an array containing column")
    for name, spec in units.items():
        if isinstance(spec, (list, tuple)) and len(spec) == 2:
            spec = {"from": spec[0], "to": spec[1]}
        if not isinstance(spec, dict):
            raise CleaningError("unit rule for %r must contain from/to" % name)
        result.setdefault(str(name), {})["unit_conversion"] = spec
    return result


def _conversion_spec(spec):
    conv = spec.get("unit_conversion")
    if conv is None and ("source_unit" in spec or "from_unit" in spec):
        conv = spec
    if conv is None:
        return None
    if not isinstance(conv, dict):
        raise CleaningError("unit_conversion must be an object with from/to")
    source = conv.get("from", conv.get("source_unit", conv.get("from_unit")))
    target = conv.get("to", conv.get("target_unit", conv.get("to_unit", spec.get("unit"))))
    if source is None or target is None:
        raise CleaningError("unit conversion requires from/source_unit and to/target_unit")
    return source, target


def _canonical(value):
    if value is None:
        return ""
    if isinstance(value, float):
        if not math.isfinite(value):
            return str(value).lower()
        return format(value, ".17g")
    return str(value).strip()


def _normalize_key(value, spec):
    if value is None:
        return ""
    text = str(value)
    if spec.get("trim", True):
        text = text.strip()
    if spec.get("casefold", False):
        text = text.casefold()
    return text


def _dedup_specs(rules):
    general = rules.get("deduplicate", {})
    if isinstance(general, bool):
        general = {"exact": {"action": "merge" if general else "detect"}}
    if not isinstance(general, dict):
        raise CleaningError("rules.deduplicate must be a boolean or object")
    exact = rules.get("exact_duplicates", general.get("exact", {}))
    if isinstance(exact, bool):
        exact = {"action": "merge" if exact else "detect"}
    if not isinstance(exact, dict):
        raise CleaningError("exact_duplicates must be a boolean or object")
    key = rules.get("key_duplicates")
    if key is None and any(k in general for k in ("keys", "key", "columns")):
        key = general
    if key is None and rules.get("primary_key") is not None:
        key = {"keys": rules.get("primary_key"), "action": "detect"}
    if key is None:
        key = {}
    if isinstance(key, (list, str)):
        key = {"keys": key}
    if not isinstance(key, dict):
        raise CleaningError("key_duplicates must be an object, key list, or key string")
    keys = key.get("keys", key.get("key", key.get("columns", [])))
    if isinstance(keys, str):
        keys = [keys]
    key = dict(key)
    key["keys"] = list(keys or [])
    return exact, key


def _merge_requested(spec):
    return str(spec.get("action", "detect")).lower() in ("merge", "keep_first", "remove_duplicates")


def _display_number(value):
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    return format(value, ".15g")


def _profile(rows, columns, sentinels):
    profiles = {}
    for col in columns:
        values = [row.get(col) for row in rows]
        missing = sum(_is_missing(v, sentinels) for v in values)
        present = [v for v in values if not _is_missing(v, sentinels)]
        numeric = [az.parse_number(v) for v in present]
        numeric = [v for v in numeric if v is not None]
        profiles[col] = {
            "rows": len(values), "missing": missing, "non_missing": len(values) - missing,
            "distinct_non_missing": len({_canonical(v) for v in present}),
            "numeric_parseable": len(numeric), "zero_count": sum(v == 0 for v in numeric),
            "min": min(numeric) if numeric else None, "max": max(numeric) if numeric else None,
        }
    return profiles


def _issue(issues, code, detail, severity="partial"):
    issues.append({"code": code, "severity": severity, "detail": detail})


def clean_table(data_path, rules, out_dir):
    """Clean one table and write the four contracted outputs.

    Returns the recomputed quality report. Rule/input failures raise
    CleaningError; data-quality limitations are retained as status=partial.
    """
    if not isinstance(rules, dict):
        raise CleaningError("rules JSON must contain an object")
    os.makedirs(out_dir, exist_ok=True)
    try:
        header_option = az.normalize_header_option(rules.get("header", rules.get("header_present")))
        table = load_input(data_path, rules.get("sheet", rules.get("table")), header=header_option)
    except CleaningError:
        raise
    except Exception as exc:
        raise CleaningError(str(exc)) from exc
    columns = list(table.get("columns") or [])
    original = [dict(row) for row in (table.get("rows") or [])]
    sentinels = _sentinels(rules)
    column_rules = _column_rules(rules)
    unknown_columns = sorted(set(column_rules) - set(columns))
    issues, warnings = [], []
    if unknown_columns:
        _issue(issues, "unknown_rule_columns", "rules reference absent columns: %s" % unknown_columns)
    for col in columns:
        column_rules.setdefault(col, {})

    rows = [{"values": {c: row.get(c) for c in columns}, "source_rows": [i],
             "lineage": [], "flags": []}
            for i, row in enumerate(original, start=1)]
    field_actions = []

    def act(row, col, action, before, after, reason):
        record = {"source_row_1based": row["source_rows"][0], "column": col,
                  "action": action, "before": before, "after": after, "reason": reason}
        field_actions.append(record)
        row["lineage"].append({"column": col, "action": action})

    # Validate unit declarations before modifying values; unknown conversions stay unchanged.
    conversions = {}
    for col, spec in column_rules.items():
        if col not in columns:
            continue
        conv = _conversion_spec(spec)
        if conv:
            try:
                conversions[col] = (conv[0], conv[1], conversion_factor(*conv))
            except CleaningError as exc:
                _issue(issues, "unknown_unit", "%s: %s; values retained" % (col, exc))

    # Missing is flagged, not filled. Valid zero is never in missing semantics.
    for row in rows:
        for col in columns:
            value = row["values"].get(col)
            if _is_missing(value, sentinels):
                act(row, col, "flag_missing", value, value, "retained; no imputation")
                row["flags"].append({"column": col, "kind": "missing"})
                continue
            spec = column_rules[col]
            dtype = str(spec.get("type", "")).lower()
            value_before = value
            converted = value
            failure = None
            if dtype in ("number", "numeric", "float", "integer", "int"):
                number = az.parse_number(value)
                if number is None:
                    failure = "safe numeric conversion failed; original retained"
                else:
                    if dtype in ("integer", "int") and not number.is_integer():
                        failure = "non-integer value for integer column; original retained"
                    else:
                        converted = int(number) if dtype in ("integer", "int") else number
            elif dtype in ("string", "str", "text"):
                converted = str(value)
                if spec.get("trim", True):
                    converted = converted.strip()
            elif dtype in ("boolean", "bool"):
                labels = {"true": True, "false": False, "1": True, "0": False,
                          "yes": True, "no": False, "y": True, "n": False}
                label = str(value).strip().lower()
                if label in labels:
                    converted = labels[label]
                else:
                    failure = "safe boolean conversion failed; original retained"
            elif dtype:
                failure = "unsupported configured type %r; original retained" % dtype
            if failure:
                act(row, col, "conversion_error", value_before, value_before, failure)
                row["flags"].append({"column": col, "kind": "conversion_error", "detail": failure})
                _issue(issues, "conversion_error", "source row %d column %s: %s" %
                       (row["source_rows"][0], col, failure))
                continue
            if converted is not value_before and _canonical(converted) != _canonical(value_before):
                act(row, col, "safe_type_conversion", value_before, converted, dtype)
                row["values"][col] = converted
            elif dtype:
                row["values"][col] = converted
            if col in conversions:
                number = az.parse_number(row["values"].get(col))
                source, target, factor = conversions[col]
                if number is None:
                    act(row, col, "unit_conversion_error", row["values"].get(col),
                        row["values"].get(col), "not numeric; source retained")
                    row["flags"].append({"column": col, "kind": "unit_conversion_error"})
                    _issue(issues, "unit_conversion_error", "source row %d column %s is not numeric" %
                           (row["source_rows"][0], col))
                else:
                    before = row["values"][col]
                    after = number * factor
                    row["values"][col] = after
                    act(row, col, "unit_conversion", before, after,
                        "%s -> %s; multiply by %.17g" % (source, target, factor))

    # Physical limits are inclusive. Outliers and invalid-range values remain real rows.
    for row in rows:
        for col, spec in column_rules.items():
            if col not in columns:
                continue
            limits = spec.get("physical_range", spec.get("range"))
            if limits is None:
                continue
            if not isinstance(limits, (list, tuple)) or len(limits) != 2:
                raise CleaningError("physical_range for %s must be [min,max]; null means unbounded" % col)
            number = az.parse_number(row["values"].get(col))
            if number is None:
                continue
            low, high = limits
            if (low is not None and number < float(low)) or (high is not None and number > float(high)):
                flag = {"column": col, "kind": "physical_range", "value": number,
                        "lower": low, "upper": high, "action": "flag_only"}
                row["flags"].append(flag)
                act(row, col, "flag_physical_range", number, number, "outside inclusive limits; retained")

    exact_spec, key_spec = _dedup_specs(rules)
    if key_spec["keys"]:
        absent = sorted(set(key_spec["keys"]) - set(columns))
        if absent:
            raise CleaningError("deduplication key columns absent: %s" % absent)
    duplicate_groups, merged_rows = [], []
    key_conflicts = []

    # Exact duplicate detection uses the complete current row. Only an explicit
    # merge action removes later copies; the surviving row is always the first.
    seen_exact = {}
    for row in rows:
        signature = tuple(_canonical(row["values"].get(c)) for c in columns)
        if signature in seen_exact:
            first = seen_exact[signature]
            group = {"kind": "exact", "first_source_row": first["source_rows"][0],
                     "duplicate_source_row": row["source_rows"][0]}
            duplicate_groups.append(group)
            row["exact_duplicate_of"] = first["source_rows"][0]
            row["merge_target"] = first["source_rows"][0]
            if _merge_requested(exact_spec):
                row["merge"] = True
        else:
            seen_exact[signature] = row

    # Real-key detection has explicit normalization and conflict handling.
    if key_spec["keys"]:
        keys = key_spec["keys"]
        seen_keys = {}
        for row in rows:
            if row.get("merge"):
                continue
            normal_spec = key_spec.get("normalize", {})
            key_values = []
            missing_key = False
            for col in keys:
                spec = normal_spec.get(col, {}) if isinstance(normal_spec, dict) else {}
                if key_spec.get("casefold") is not None:
                    spec = dict(spec)
                    spec.setdefault("casefold", key_spec.get("casefold"))
                raw = row["values"].get(col)
                missing_key = missing_key or _is_missing(raw, sentinels)
                normalized = _normalize_key(raw, spec)
                if _canonical(raw) != normalized:
                    act(row, col, "key_normalization_for_comparison", raw, normalized,
                        "comparison only; source value retained")
                key_values.append(normalized)
            if missing_key or any(v == "" for v in key_values):
                row["flags"].append({"column": keys, "kind": "missing_dedup_key"})
                _issue(issues, "missing_dedup_key", "source row %d has missing key %s; not merged" %
                       (row["source_rows"][0], keys))
                continue
            signature = tuple(key_values)
            if signature not in seen_keys:
                seen_keys[signature] = row
                continue
            first = seen_keys[signature]
            duplicate_groups.append({"kind": "key", "keys": dict(zip(keys, signature)),
                                     "first_source_row": first["source_rows"][0],
                                     "duplicate_source_row": row["source_rows"][0]})
            non_keys = [c for c in columns if c not in keys]
            conflict = any(_canonical(first["values"].get(c)) != _canonical(row["values"].get(c))
                           for c in non_keys)
            if conflict:
                key_conflicts.append({"normalized_key": dict(zip(keys, signature)),
                                      "source_rows": [first["source_rows"][0], row["source_rows"][0]],
                                      "action": "both retained" if not key_spec.get("allow_conflicts") else
                                      "later conflicting row merged only because allow_conflicts=true"})
                _issue(issues, "primary_key_conflict", "normalized key %r has conflicting source rows %d and %d" %
                       (signature, first["source_rows"][0], row["source_rows"][0]))
            row["merge_target"] = first["source_rows"][0]
            if _merge_requested(key_spec) and (not conflict or key_spec.get("allow_conflicts") is True):
                row["merge"] = True

    kept = []
    for row in rows:
        if row.get("merge"):
            target = row.get("merge_target")
            first_row = next((candidate for candidate in rows
                              if candidate["source_rows"][0] == target), None)
            merged_rows.append({"merged_source_row": row["source_rows"][0], "kept_source_row": target,
                                "reason": "explicit exact/key first-row merge rule"})
            if first_row is not None:
                first_row["source_rows"].append(row["source_rows"][0])
                first_row["lineage"].append({"action": "merged_duplicate", "source_row": row["source_rows"][0]})
        else:
            kept.append(row)

    # IQR flags are computed on retained numeric observations, never used for deletion.
    outlier_rule = rules.get("outliers", {})
    if not isinstance(outlier_rule, dict):
        raise CleaningError("rules.outliers must be an object")
    multiplier = float(outlier_rule.get("iqr_multiplier", 1.5))
    if multiplier <= 0:
        raise CleaningError("outliers.iqr_multiplier must be positive")
    configured_iqr = outlier_rule.get("columns")
    numeric_columns = []
    for col in columns:
        dtype = str(column_rules[col].get("type", "")).lower()
        values = [az.parse_number(row["values"].get(col)) for row in kept]
        observed = [v for v in values if v is not None]
        nonmissing = sum(not _is_missing(row["values"].get(col), sentinels) for row in kept)
        if dtype in ("number", "numeric", "float", "integer", "int") or (
                nonmissing >= 3 and len(observed) == nonmissing):
            numeric_columns.append(col)
    iqr_columns = list(configured_iqr) if configured_iqr is not None else numeric_columns
    absent_iqr = sorted(set(iqr_columns) - set(numeric_columns))
    if absent_iqr:
        _issue(issues, "iqr_non_numeric_columns", "IQR requested for non-numeric/absent columns: %s" % absent_iqr)
    for col in [c for c in iqr_columns if c in numeric_columns]:
        values = sorted(v for v in (az.parse_number(row["values"].get(col)) for row in kept) if v is not None)
        if len(values) < int(outlier_rule.get("min_n", 4)):
            continue
        q1, q3 = az.quantile(values, 0.25), az.quantile(values, 0.75)
        iqr = q3 - q1
        low, high = q1 - multiplier * iqr, q3 + multiplier * iqr
        for row in kept:
            value = az.parse_number(row["values"].get(col))
            if value is not None and (value < low or value > high):
                flag = {"column": col, "kind": "iqr_outlier", "value": value, "q1": q1,
                        "q3": q3, "lower": low, "upper": high, "action": "flag_only"}
                row["flags"].append(flag)
                act(row, col, "flag_iqr_outlier", value, value,
                    "outside Q1-%g*IQR/Q3+%g*IQR; retained" % (multiplier, multiplier))

    if not columns:
        _issue(issues, "empty_table", "input has no columns")
    if not original:
        _issue(issues, "empty_table", "input has no data rows")
    elif columns and all(_is_missing(row.get(c), sentinels) for row in original for c in columns):
        _issue(issues, "all_missing", "every source cell is missing under the configured sentinels")

    cleaned_path = os.path.join(out_dir, "cleaned.csv")
    with open(cleaned_path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        for row in kept:
            output = {}
            for col in columns:
                value = row["values"].get(col)
                if value is None:
                    output[col] = ""
                elif isinstance(value, bool):
                    output[col] = "true" if value else "false"
                elif isinstance(value, (int, float)) and not isinstance(value, bool):
                    output[col] = _display_number(value)
                else:
                    output[col] = value
            writer.writerow(output)

    # Re-read the actual deliverable. All after/count values below derive from it.
    with open(cleaned_path, "r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        actual_columns = list(reader.fieldnames or [])
        actual_rows = list(reader)
    missing_before = sum(_is_missing(row.get(c), sentinels) for row in original for c in columns)
    missing_after = sum(_is_missing(row.get(c), sentinels) for row in actual_rows for c in actual_columns)
    output_source_rows = {source for row in kept for source in row["source_rows"][:1]}
    output_flags = [dict(flag, primary_source_row=row["source_rows"][0])
                    for row in kept for flag in row["flags"]]
    status = "partial" if issues else "success"
    counts = {
        "input_rows": len(original), "output_rows": len(actual_rows),
        "output_columns": len(actual_columns), "merged_rows": len(merged_rows),
        "duplicate_groups_detected": len(duplicate_groups), "primary_key_conflicts": len(key_conflicts),
        "missing_cells_before": missing_before, "missing_cells_after": missing_after,
        "conversion_errors_in_output": sum(f["kind"] in ("conversion_error", "unit_conversion_error")
                                            for f in output_flags),
        "physical_range_flags_in_output": sum(f["kind"] == "physical_range" for f in output_flags),
        "iqr_outlier_flags_in_output": sum(f["kind"] == "iqr_outlier" for f in output_flags),
        "imputed_cells": 0,
    }
    consistency = {
        "output_rows_recomputed": len(actual_rows) == counts["output_rows"],
        "row_balance": len(original) == len(actual_rows) + len(merged_rows),
        "lineage_one_per_output": len(kept) == len(actual_rows),
        "missing_after_recomputed": missing_after == counts["missing_cells_after"],
        "no_imputation_by_construction": counts["imputed_cells"] == 0,
    }
    if not all(consistency.values()):
        raise CleaningError("internal output/report consistency check failed: %s" % consistency)
    report = {
        "status": status, "input": {"file": os.path.basename(data_path), "sha256": sha256_file(data_path),
                                     "sheet_or_table": table.get("sheet"), "header_present": table.get("header_present"),
                                     "source_row_numbering": "1-based data rows, excluding the header"},
        "counts": counts, "before": _profile(original, columns, sentinels),
        "after": _profile(actual_rows, actual_columns, sentinels),
        "issues": issues, "warnings": warnings, "outlier_policy": "flag only; no automatic deletion",
        "missing_policy": "flag and retain; no mean/model/neighbour/duplicate-value imputation",
        "outputs": {"cleaned_csv": "cleaned.csv", "cleaning_log": "cleaning_log.json",
                    "quality_report_json": "quality_report.json", "quality_report_md": "quality_report.md"},
        "consistency": consistency,
    }
    cleaning_log = {
        "status": status, "input_sha256": report["input"]["sha256"], "rules": rules,
        "field_actions": field_actions, "duplicate_groups": duplicate_groups,
        "primary_key_conflicts": key_conflicts, "merged_rows": merged_rows,
        "row_lineage": [{"output_row_1based": i, "source_rows_1based": row["source_rows"],
                         "actions": row["lineage"], "flags": row["flags"]}
                        for i, row in enumerate(kept, start=1)],
        "output_flags": output_flags, "counts": counts, "issues": issues,
    }
    _write_json(os.path.join(out_dir, "cleaning_log.json"), cleaning_log)
    _write_json(os.path.join(out_dir, "quality_report.json"), report)
    lines = ["# 数据清洗质量报告", "", "- 状态：**%s**" % status,
             "- 输入 SHA-256：`%s`" % report["input"]["sha256"],
             "- 行数：输入 %d；输出 %d；按明确规则合并 %d。" %
             (counts["input_rows"], counts["output_rows"], counts["merged_rows"]),
             "- 缺失单元格：清洗前 %d；实际输出重算 %d；填补 **0**。" %
             (missing_before, missing_after), "- 真实异常仅标记，不自动删除。", "",
             "| 字段 | 前缺失 | 后缺失 | 后非缺失 | 后零值 |", "|---|---:|---:|---:|---:|"]
    for col in actual_columns:
        lines.append("| %s | %d | %d | %d | %d |" %
                     (col, report["before"].get(col, {}).get("missing", 0), report["after"][col]["missing"],
                      report["after"][col]["non_missing"], report["after"][col]["zero_count"]))
    lines.extend(["", "## 问题与限制", ""])
    if issues:
        lines.extend("- `%s`：%s" % (item["code"], item["detail"]) for item in issues)
    else:
        lines.append("- 未发现使结果降为 partial 的问题。")
    lines.extend(["", "完整逐字段动作、重复组合并行、行级 lineage 与异常标记见 `cleaning_log.json`。", ""])
    with open(os.path.join(out_dir, "quality_report.md"), "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines))
    return report


def _write_json(path, value):
    def clean(value):
        if isinstance(value, float) and not math.isfinite(value):
            return None
        if isinstance(value, dict):
            return {str(k): clean(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [clean(v) for v in value]
        return value
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(clean(value), handle, ensure_ascii=False, indent=2, allow_nan=False)
        handle.write("\n")


def _self_test():
    assert math.isclose(conversion_factor("mM", "uM"), 1000.0, rel_tol=1e-15)
    assert math.isclose(conversion_factor("mm", "um"), 1000.0, rel_tol=1e-15), \
        "unit case must distinguish millimetre from millimolar"
    with tempfile.TemporaryDirectory(prefix="clean_data_selftest_") as tmp:
        source = os.path.join(tmp, "synthetic.csv")
        with open(source, "w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(["id", "conc", "note"])
            writer.writerows([["A", "1", "x"], ["B", "0", "NA"], ["C", "0.5", "x"],
                              ["C", "0.5", "x"], ["D", "NA", "1000"], ["E", "2", "z"]])
        rules = {"missing_sentinels": ["NULL"],
                 "columns": {"conc": {"type": "number", "physical_range": [0, 2],
                                       "unit_conversion": {"from": "mg/L", "to": "ug/mL"}}},
                 "exact_duplicates": {"action": "merge"}}
        out = os.path.join(tmp, "out")
        report = clean_table(source, rules, out)
        with open(os.path.join(out, "cleaned.csv"), encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
        assert len(rows) == 5 and rows[1]["conc"] == "0", rows
        assert rows[1]["conc"] != "", "zero was confused with missing"
        assert rows[2]["conc"] == "0.5", "mg/L to ug/mL must have factor 1"
        assert rows[3]["conc"] == "NA", "missing sentinel must be retained, not imputed"
        assert report["counts"]["imputed_cells"] == 0
        assert report["counts"]["merged_rows"] == 1
        assert report["counts"]["output_rows"] == len(rows)
        log = json.load(open(os.path.join(out, "cleaning_log.json"), encoding="utf-8"))
        assert not any(a["action"] == "impute" for a in log["field_actions"])
        assert len(log["row_lineage"]) == len(rows)
        assert all(report["consistency"].values())
        # Unknown conversion is explicit and leaves source values untouched.
        bad = {"columns": {"conc": {"type": "number", "unit_conversion": {"from": "mg/L", "to": "unknown-unit"}}}}
        partial = clean_table(source, bad, os.path.join(tmp, "unknown"))
        assert partial["status"] == "partial" and partial["issues"][0]["code"] == "unknown_unit"
        # Key comparison normalization is comparison-only; first source key is retained.
        key_source = os.path.join(tmp, "keys.csv")
        with open(key_source, "w", encoding="utf-8", newline="") as handle:
            handle.write("id,value\n A ,1\na,1\n")
        key_rules = {"key_duplicates": {"keys": ["id"], "action": "merge", "casefold": True}}
        key_report = clean_table(key_source, key_rules, os.path.join(tmp, "keys"))
        assert key_report["counts"]["merged_rows"] == 1
        key_log = json.load(open(os.path.join(tmp, "keys", "cleaning_log.json"), encoding="utf-8"))
        assert key_log["row_lineage"][0]["source_rows_1based"] == [1, 2]
        print(json.dumps({"ok": True, "checks": ["zero_not_missing", "explicit_unit_conversion",
                          "exact_and_normalized_key_duplicates", "no_imputation", "report_consistency",
                          "unknown_unit_partial"]}, ensure_ascii=False))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Non-imputing scientific data cleaning with lineage")
    parser.add_argument("--self-test", action="store_true")
    sub = parser.add_subparsers(dest="command")
    clean = sub.add_parser("clean", help="clean one table")
    clean.add_argument("--data", required=True)
    clean.add_argument("--rules", required=True, help="JSON file or inline JSON object")
    clean.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    if args.self_test:
        return _self_test()
    if args.command != "clean":
        parser.error("use clean --data FILE --rules JSON --out DIR, or --self-test")
    try:
        if os.path.isfile(args.rules):
            with open(args.rules, "r", encoding="utf-8-sig") as handle:
                rules = json.load(handle)
        else:
            rules = json.loads(args.rules)
        report = clean_table(args.data, rules, args.out)
        print(json.dumps({"ok": True, "status": report["status"], "out": os.path.abspath(args.out),
                          "counts": report["counts"]}, ensure_ascii=False, indent=2))
        return 0 if report["status"] == "success" else 2
    except (CleaningError, json.JSONDecodeError, OSError) as exc:
        print(json.dumps({"ok": False, "status": "error", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
