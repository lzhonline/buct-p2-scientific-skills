#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Multistep scientific data analysis pipeline (Skill resource for agent-6aefb2fd).

Deterministic, auditable pipeline:
  discover -> snapshot -> profile -> clean (logged) -> describe -> test -> correlate
  -> regression -> figures -> report.md -> result.json (output_contract aware)

Usage (runtime contract paths shown):
  python analyze.py --input /input --case /input/case.json --out /app/output --work /app/work
  python analyze.py --self-test

Design rules
  * never silently drop or rewrite data: every removed/flagged row is counted and logged
  * every number in report.md is rendered from the same metrics dict written to result.json
  * analysis degrades honestly (status partial / insufficient_evidence / failed)
  * stdlib only is required for the analysis core; matplotlib, numpy, openpyxl are optional
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import math
import os
import platform
import posixpath
import re
import sqlite3
import statistics
import sys
import tempfile
import traceback
import zipfile
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import verify_contract as vk  # noqa: E402

TABLE_EXT = {".csv", ".tsv", ".txt", ".xlsx", ".xls"}
DB_EXT = {".sqlite", ".sqlite3", ".db"}
ID_LIKE = re.compile(r"(^id$|_id$|^idx$|^index$|^row$|^no$|^编号$)", re.I)
MISSING_STRINGS = frozenset({"na", "n/a", "nan", "null", "none", "missing", "-", "—",
                             "inf", "+inf", "-inf", "infinity", "+infinity", "-infinity"})
NUMERIC_NAME = re.compile(r"(strength|mpa|age|day|years?|kg|cm|mm|dose|value|score|rate|temp|pressure|"
                          r"length|width|height|weight|mass|conc|concentration|ph|price|amount|area|volume)", re.I)


# ----------------------------------------------------------------------------- math helpers
def _betacf(a, b, x):
    MAXIT, EPS, FPMIN = 200, 3e-14, 1e-300
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < FPMIN:
        d = FPMIN
    d = 1.0 / d
    h = d
    for m in range(1, MAXIT + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < FPMIN:
            d = FPMIN
        c = 1.0 + aa / c
        if abs(c) < FPMIN:
            c = FPMIN
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < FPMIN:
            d = FPMIN
        c = 1.0 + aa / c
        if abs(c) < FPMIN:
            c = FPMIN
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < EPS:
            break
    return h


def betai(a, b, x):
    """Regularized incomplete beta I_x(a, b)."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    bt = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
                  + a * math.log(x) + b * math.log(1.0 - x))
    if x < (a + 1.0) / (a + b + 2.0):
        return bt * _betacf(a, b, x) / a
    return 1.0 - bt * _betacf(b, a, 1.0 - x) / b


def _gser(a, x):
    ap = a
    s = 1.0 / a
    delta = s
    for _ in range(300):
        ap += 1.0
        delta *= x / ap
        s += delta
        if abs(delta) < abs(s) * 3e-14:
            break
    return s * math.exp(-x + a * math.log(x) - math.lgamma(a))


def _gcf(a, x):
    FPMIN = 1e-300
    b = x + 1.0 - a
    c = 1.0 / FPMIN
    d = 1.0 / b
    h = d
    for i in range(1, 300):
        an = -i * (i - a)
        b += 2.0
        d = an * d + b
        if abs(d) < FPMIN:
            d = FPMIN
        c = b + an / c
        if abs(c) < FPMIN:
            c = FPMIN
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 3e-14:
            break
    return math.exp(-x + a * math.log(x) - math.lgamma(a)) * h


def gammainc_q(a, x):
    """Regularized upper incomplete gamma Q(a, x) = 1 - P(a, x)."""
    if x <= 0.0:
        return 1.0
    if x < a + 1.0:
        return 1.0 - _gser(a, x)
    return _gcf(a, x)


def p_two_sided_t(t, df):
    if df <= 0 or math.isnan(t):
        return float("nan")
    if math.isinf(t):
        return 0.0
    return betai(df / 2.0, 0.5, df / (df + t * t))


def p_f(F, df1, df2):
    if df1 <= 0 or df2 <= 0 or F < 0 or math.isnan(F):
        return float("nan")
    if F == 0.0:
        return 1.0
    return betai(df2 / 2.0, df1 / 2.0, df2 / (df2 + df1 * F))


def p_chi2(x, df):
    if df <= 0 or x < 0:
        return float("nan")
    return gammainc_q(df / 2.0, x / 2.0)


def p_normal_two_sided(z):
    return math.erfc(abs(z) / math.sqrt(2.0))


def mean(xs):
    return sum(xs) / len(xs) if xs else float("nan")


def sd(xs):
    return statistics.stdev(xs) if len(xs) >= 2 else float("nan")


def quantile(sorted_xs, q):
    if not sorted_xs:
        return float("nan")
    n = len(sorted_xs)
    h = (n - 1) * q
    lo = int(math.floor(h))
    hi = int(math.ceil(h))
    return sorted_xs[lo] + (h - lo) * (sorted_xs[hi] - sorted_xs[lo])


def pearson(x, y):
    pairs = [(a, b) for a, b in zip(x, y) if a is not None and b is not None]
    n = len(pairs)
    if n < 3:
        return float("nan"), float("nan"), n
    xs = [p[0] for p in pairs]
    ys = [p[1] for p in pairs]
    mx, my = mean(xs), mean(ys)
    sxx = sum((a - mx) ** 2 for a in xs)
    syy = sum((b - my) ** 2 for b in ys)
    sxy = sum((a - mx) * (b - my) for a, b in pairs)
    if sxx == 0 or syy == 0:
        return float("nan"), float("nan"), n
    r = sxy / math.sqrt(sxx * syy)
    r = max(-1.0, min(1.0, r))
    if abs(r) >= 1.0:
        return r, 0.0, n
    t = r * math.sqrt((n - 2) / (1.0 - r * r))
    return r, p_two_sided_t(t, n - 2), n


def _ranks(vals):
    order = sorted(range(len(vals)), key=lambda i: vals[i])
    ranks = [0.0] * len(vals)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and vals[order[j + 1]] == vals[order[i]]:
            j += 1
        avg = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[order[k]] = avg
        i = j + 1
    return ranks


def spearman(x, y):
    pairs = [(a, b) for a, b in zip(x, y) if a is not None and b is not None]
    if len(pairs) < 3:
        return float("nan"), float("nan"), len(pairs)
    rx = _ranks([p[0] for p in pairs])
    ry = _ranks([p[1] for p in pairs])
    return pearson(rx, ry)


def welch_t(a, b):
    n1, n2 = len(a), len(b)
    if n1 < 2 or n2 < 2:
        return {}
    m1, m2 = mean(a), mean(b)
    v1, v2 = statistics.variance(a), statistics.variance(b)
    se2 = v1 / n1 + v2 / n2
    if se2 <= 0:
        return {"t": float("nan"), "df": float("nan"), "p_value": float("nan"), "diff": m1 - m2}
    t = (m1 - m2) / math.sqrt(se2)
    df = se2 ** 2 / ((v1 / n1) ** 2 / (n1 - 1) + (v2 / n2) ** 2 / (n2 - 1))
    return {"t": t, "df": df, "p_value": p_two_sided_t(t, df), "diff": m1 - m2}


def anova(groups):
    groups = [g for g in groups if len(g) >= 2]
    k = len(groups)
    if k < 2:
        return {}
    N = sum(len(g) for g in groups)
    if N <= k:
        return {}
    grand = mean([v for g in groups for v in g])
    ssb = sum(len(g) * (mean(g) - grand) ** 2 for g in groups)
    ssw = sum(sum((v - mean(g)) ** 2 for v in g) for g in groups)
    df1, df2 = k - 1, N - k
    if ssw <= 0:
        return {"F": float("nan"), "df1": df1, "df2": df2, "p_value": float("nan")}
    F = (ssb / df1) / (ssw / df2)
    return {"F": F, "df1": df1, "df2": df2, "p_value": p_f(F, df1, df2)}


def ols(x, y):
    """Simple OLS evaluated about the observed means, never at a large x offset."""
    pairs = [(a, b) for a, b in zip(x, y) if a is not None and b is not None]
    n = len(pairs)
    if n < 3 or any(not math.isfinite(float(a)) or not math.isfinite(float(b)) for a, b in pairs):
        return None
    xs = [float(p[0]) for p in pairs]
    ys = [float(p[1]) for p in pairs]
    mx, my = math.fsum(xs) / n, math.fsum(ys) / n
    dx, dy = [a - mx for a in xs], [b - my for b in ys]
    sxx = math.fsum(value * value for value in dx)
    syy = math.fsum(value * value for value in dy)
    sxy = math.fsum(a * b for a, b in zip(dx, dy))
    if not math.isfinite(sxx) or sxx <= 0:
        return None
    slope = sxy / sxx
    intercept = my - slope * mx
    # Evaluating my+slope*(x-mx) avoids catastrophic intercept cancellation.
    ssres = math.fsum((b - (my + slope * (a - mx))) ** 2 for a, b in pairs)
    r2 = 1.0 - ssres / syy if syy > 0 else float("nan")
    if ssres == 0:
        se_slope = 0.0
        t = math.copysign(math.inf, slope) if slope != 0 else float("nan")
    else:
        se_slope = math.sqrt((ssres / (n - 2)) / sxx)
        t = slope / se_slope
    return {"slope": slope, "intercept": intercept, "r2": r2, "n": n,
            "slope_se": se_slope, "p_value": p_two_sided_t(t, n - 2) if not math.isnan(t) else float("nan")}


def holm(pvals):
    """Holm-Bonferroni adjusted p-values (order preserved)."""
    m = len(pvals)
    order = sorted(range(m), key=lambda i: (pvals[i] if not math.isnan(pvals[i]) else 2.0))
    adj = [float("nan")] * m
    running = 0.0
    for rank, i in enumerate(order):
        p = pvals[i]
        if math.isnan(p):
            continue
        val = min(1.0, (m - rank) * p)
        running = max(running, val)
        adj[i] = running
    return adj


def _f(x, nd=6):
    if x is None:
        return None
    try:
        v = float(x)
    except Exception:
        return x
    if math.isnan(v) or math.isinf(v):
        return None
    return round(v, nd)


# ----------------------------------------------------------------------------- IO helpers
def read_text_lossless(path):
    with open(path, "rb") as handle:
        raw = handle.read()
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace"), "utf-8-replace"


def sniff_delimiter(sample):
    try:
        return csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
    except Exception:
        return ","


def normalize_header_option(value):
    """Normalize an explicit header rule without treating arbitrary text as false."""
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, str):
        text = value.strip().lower()
        if text in ("present", "true", "yes", "1", "header"):
            return True
        if text in ("absent", "false", "no", "0", "headerless", "none"):
            return False
    raise ValueError("header must be true/false, present/absent, or null")


def is_blank(value):
    """True only for an actually empty cell, not a textual missing sentinel."""
    return value is None or str(value).strip() == ""


def is_missing(value):
    """Missing semantics shared by profiling, cleaning, grouping and statistics."""
    if value is None:
        return True
    if isinstance(value, float) and not math.isfinite(value):
        return True
    text = str(value).strip()
    return text == "" or text.lower() in MISSING_STRINGS


def parse_number(s):
    if s is None or is_missing(s) or isinstance(s, bool):
        return None
    try:
        value = float(str(s).strip().replace(",", "")) if not isinstance(s, (int, float)) else float(s)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def _matrix_to_table(matrix, header=None):
    """Convert a rectangular-ish matrix without losing blank rows or extra cells.

    ``header`` may explicitly be True/False. Otherwise UCI exports are inferred
    as headerless from all-numeric rows or a mixed numeric/categorical pattern.
    A single numeric column is headerless only when following rows corroborate
    the numeric type, so its first observation is never silently made a header.
    """
    if header not in (None, True, False):
        raise ValueError("header must be true, false, or null")
    matrix = list(matrix)
    first = next((i for i, row in enumerate(matrix)
                  if any(not is_blank(cell) for cell in row)), None)
    if first is None:
        return {"columns": [], "rows": [], "raw_row_count": 0, "header_present": None}
    first_row = list(matrix[first])
    first_numeric = [not is_missing(cell) and parse_number(cell) is not None for cell in first_row]
    following = [list(row) for row in matrix[first + 1:]
                 if any(not is_blank(cell) for cell in row)][:5]
    headerless = len(first_row) >= 2 and all(first_numeric)
    inference = ""
    if len(first_row) == 1 and all(first_numeric) and following:
        following_numeric = [parse_number(row[0]) is not None for row in following
                             if row and not is_missing(row[0])]
        if following_numeric and all(following_numeric):
            headerless = True
            inference = "single-column first row and all comparable following rows were numeric"
    if not headerless and len(first_row) >= 2 and any(first_numeric):
        comparisons = 0
        agreements = 0
        for j, first_is_num in enumerate(first_numeric):
            observed = []
            for row in following:
                if j < len(row) and not is_missing(row[j]):
                    observed.append(parse_number(row[j]) is not None)
            if not observed:
                continue
            # Majority type over up to five observed rows; ties go to non-numeric.
            expected_num = sum(observed) > len(observed) / 2.0
            comparisons += 1
            agreements += int(expected_num == first_is_num)
        if comparisons >= 2 and agreements == comparisons:
            headerless = True
            inference = "first-row numeric/categorical pattern matched all comparable columns in up to five following rows"
    if header is not None:
        headerless = not header
        inference = "explicit header=%s" % str(header).lower()
    if headerless and not inference:
        inference = "all cells in the multi-column first row were numeric"
    data_start = first if headerless else first + 1
    data_matrix = [list(row) for row in matrix[data_start:]]
    if headerless:
        header = ["column_%d" % (i + 1) for i in range(len(first_row))]
    else:
        header = [str(cell).strip() if not is_blank(cell) else "column_%d" % (i + 1)
                  for i, cell in enumerate(first_row)]
    width = max([len(header)] + [len(row) for row in data_matrix])
    header += ["column_%d" % (i + 1) for i in range(len(header), width)]
    seen = Counter()
    cols = []
    for name in header:
        seen[name] += 1
        cols.append(name if seen[name] == 1 else "%s_%d" % (name, seen[name]))
    data = []
    for row in data_matrix:
        padded = row + [None] * (len(cols) - len(row))
        data.append({cols[i]: padded[i] for i in range(len(cols))})
    result = {"columns": cols, "rows": data, "raw_row_count": len(data),
              "header_raw": [] if headerless else [str(cell).strip() for cell in first_row],
              "header_present": not headerless}
    if headerless:
        result["header_inference"] = inference + "; generated column names"
    return result


def load_csv_like(path, header=None):
    text, enc = read_text_lossless(path)
    lines = text.splitlines()
    sample = "\n".join(lines[:20])
    delim = sniff_delimiter(sample) if sample else ","
    rows = list(csv.reader(io.StringIO(text), delimiter=delim, strict=True))
    table = _matrix_to_table(rows, header=header)
    table.update({"encoding": enc, "delimiter": delim})
    return table


def _xlsx_col_index(cell_ref, fallback):
    match = re.match(r"([A-Za-z]+)", cell_ref or "")
    if not match:
        return fallback
    index = 0
    for char in match.group(1).upper():
        index = index * 26 + ord(char) - ord("A") + 1
    return index - 1


def _xml_text_nodes(element):
    """Concatenate text nodes by local name (works across ElementTree versions)."""
    if element is None:
        return ""
    return "".join(node.text or "" for node in element.iter()
                   if isinstance(node.tag, str) and node.tag.rsplit("}", 1)[-1] == "t")


def _load_xlsx_stdlib(path):
    """Read ordinary XLSX worksheets using only ZIP + XML from the stdlib."""
    tables = []
    with zipfile.ZipFile(path) as archive:
        shared = []
        if "xl/sharedStrings.xml" in archive.namelist():
            root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
            for item in root.findall("{*}si"):
                shared.append(_xml_text_nodes(item))
        workbook = ET.fromstring(archive.read("xl/workbook.xml"))
        rels = {}
        rel_path = "xl/_rels/workbook.xml.rels"
        if rel_path in archive.namelist():
            rel_root = ET.fromstring(archive.read(rel_path))
            for rel in rel_root.findall("{*}Relationship"):
                rels[rel.attrib.get("Id")] = rel.attrib.get("Target", "")
        for position, sheet in enumerate(workbook.findall(".//{*}sheet"), 1):
            name = sheet.attrib.get("name", "Sheet%d" % position)
            rel_id = sheet.attrib.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")
            target = rels.get(rel_id, "worksheets/sheet%d.xml" % position)
            member = posixpath.normpath(target.lstrip("/") if target.startswith("/")
                                        else posixpath.join("xl", target))
            root = ET.fromstring(archive.read(member))
            matrix = []
            for row_node in root.findall(".//{*}sheetData/{*}row"):
                values = []
                for fallback_index, cell in enumerate(row_node.findall("{*}c")):
                    col_index = _xlsx_col_index(cell.attrib.get("r"), fallback_index)
                    values += [None] * (col_index - len(values) + 1)
                    cell_type = cell.attrib.get("t")
                    value_node = cell.find("{*}v")
                    if cell_type == "inlineStr":
                        inline = cell.find("{*}is")
                        value = _xml_text_nodes(inline)
                    elif value_node is None:
                        value = None
                    elif cell_type == "s":
                        try:
                            value = shared[int(value_node.text)]
                        except (ValueError, TypeError, IndexError):
                            value = value_node.text
                    elif cell_type == "b":
                        value = value_node.text == "1"
                    else:
                        value = value_node.text
                    values[col_index] = value
                matrix.append(values)
            table = _matrix_to_table(matrix)
            if table["columns"]:
                table.update({"sheet": name, "reader": "stdlib-zip-xml"})
                tables.append(table)
    return tables


def load_xlsx(path):
    try:
        import openpyxl  # type: ignore
    except Exception:
        return _load_xlsx_stdlib(path)
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    tables = []
    for ws in wb.worksheets:
        table = _matrix_to_table(ws.iter_rows(values_only=True))
        if table["columns"]:
            table.update({"sheet": ws.title, "reader": "openpyxl"})
            tables.append(table)
    wb.close()
    return tables


def load_sqlite(path):
    con = sqlite3.connect("file:%s?mode=ro" % path, uri=True)
    cur = con.cursor()
    tables = []
    names = [r[0] for r in cur.execute(
        "SELECT name FROM sqlite_master WHERE type IN ('table','view') AND name NOT LIKE 'sqlite_%'").fetchall()]
    for name in names:
        try:
            cur.execute('SELECT * FROM "%s"' % name.replace('"', '""'))
            cols = [d[0] for d in cur.description]
            rows = [dict(zip(cols, r)) for r in cur.fetchall()]
            tables.append({"sheet": name, "columns": cols, "rows": rows, "raw_row_count": len(rows)})
        except Exception as e:
            tables.append({"sheet": name, "columns": [], "rows": [], "raw_row_count": 0, "error": str(e)})
    con.close()
    return tables


def discover_inputs(input_dir):
    files = []
    for root, _dirs, names in os.walk(input_dir):
        for n in sorted(names):
            full = os.path.join(root, n)
            rel = os.path.relpath(full, input_dir).replace("\\", "/")
            ext = os.path.splitext(n)[1].lower()
            files.append({"path": full, "rel": rel, "ext": ext,
                          "size": os.path.getsize(full),
                          "kind": ("db" if ext in DB_EXT else "table" if ext in TABLE_EXT
                                   else "doc" if ext in {".md", ".txt", ".json", ".yaml", ".yml"}
                                   else "image" if ext in {".png", ".jpg", ".jpeg", ".svg"} else "other")})
    return files


def load_tables(files):
    tables = []
    for f in files:
        ext = f["ext"]
        if ext in {".csv", ".tsv", ".txt"}:
            try:
                t = load_csv_like(f["path"])
                t.update({"name": os.path.splitext(os.path.basename(f["path"]))[0], "source_file": f["rel"]})
                tables.append(t)
            except Exception as e:
                tables.append({"name": os.path.splitext(os.path.basename(f["path"]))[0], "source_file": f["rel"],
                               "columns": [], "rows": [], "error": str(e), "raw_row_count": 0})
        elif ext in {".xlsx", ".xls"}:
            try:
                for t in load_xlsx(f["path"]):
                    t.update({"name": "%s:%s" % (os.path.splitext(os.path.basename(f["path"]))[0], t["sheet"]),
                              "source_file": f["rel"]})
                    tables.append(t)
            except Exception as e:
                tables.append({"name": os.path.basename(f["path"]), "source_file": f["rel"], "columns": [],
                               "rows": [], "error": str(e), "raw_row_count": 0})
        elif ext in DB_EXT:
            try:
                for t in load_sqlite(f["path"]):
                    t.update({"name": "%s:%s" % (os.path.splitext(os.path.basename(f["path"]))[0], t["sheet"]),
                              "source_file": f["rel"]})
                    tables.append(t)
            except Exception as e:
                tables.append({"name": os.path.basename(f["path"]), "source_file": f["rel"], "columns": [],
                               "rows": [], "error": str(e), "raw_row_count": 0})
    return tables


# ----------------------------------------------------------------------------- profiling / cleaning
def infer_numeric_col(rows, col):
    vals = [r.get(col) for r in rows]
    non_empty = [v for v in vals if not is_missing(v)]
    if not non_empty:
        return False
    parsed = [parse_number(v) for v in non_empty]
    ok = sum(1 for p in parsed if p is not None)
    return ok >= 0.8 * len(non_empty) and ok >= 3


def column_profile(rows, col):
    vals = [r.get(col) for r in rows]
    non_empty = [v for v in vals if not is_missing(v)]
    missing = len(vals) - len(non_empty)
    uniq = len(set(map(str, non_empty)))
    is_num = infer_numeric_col(rows, col)
    prof = {"column": col, "n": len(vals), "missing": missing,
            "missing_rate": _f(missing / len(vals)) if vals else None,
            "unique": uniq, "dtype": "numeric" if is_num else ("empty" if not non_empty else "categorical/text")}
    if is_num:
        nums = [parse_number(v) for v in non_empty]
        nums = [x for x in nums if x is not None]
        prof["numeric_parse_failures"] = len(non_empty) - len(nums)
        if nums:
            prof["min"], prof["max"], prof["mean"], prof["median"] = _f(min(nums)), _f(max(nums)), _f(mean(nums)), _f(statistics.median(nums))
    return prof


def clean_table(table):
    rows = table["rows"]
    cols = table["columns"]
    log = []
    raw_n = len(rows)
    if table.get("header_present") is False:
        log.append({"rule": "infer_headerless_table", "action": "generated column_1...column_N names",
                    "note": table.get("header_inference", "numeric first row retained as data")})
    # Drop fully blank rows, but retain rows containing explicit missing sentinels.
    kept = [r for r in rows if any(not is_blank(v) for v in r.values())]
    kept_indices = [i + 1 for i, r in enumerate(rows) if any(not is_blank(v) for v in r.values())]
    if len(kept) != raw_n:
        log.append({"rule": "drop_all_empty_rows", "removed": raw_n - len(kept), "note": "rows whose every cell was blank"})
    # exact duplicate rows (on all columns); indices refer to raw data rows.
    seen = set()
    dedup = []
    dup_idx = []
    for raw_index, r in zip(kept_indices, kept):
        key = tuple("" if r.get(c) is None else str(r.get(c)).strip() for c in cols)
        if key in seen:
            dup_idx.append(raw_index)
            continue
        seen.add(key)
        dedup.append(r)
    if dup_idx:
        log.append({"rule": "drop_exact_duplicate_rows", "removed": len(dup_idx), "row_index_1based": dup_idx[:50],
                    "note": "kept first occurrence; raw snapshot preserved in work/"})
    cleaned = [dict(r) for r in dedup]
    # numeric coercion report (values are not modified in cleaned table)
    coerce_issues = []
    numeric_cols = []
    for c in cols:
        if infer_numeric_col(cleaned, c):
            if ID_LIKE.search(c):
                continue  # identifier-like numeric columns are not analysis variables
            numeric_cols.append(c)
            bad = 0
            for i, r in enumerate(cleaned):
                v = r.get(c)
                if is_missing(v):
                    continue
                if parse_number(v) is None:
                    bad += 1
            if bad:
                coerce_issues.append({"column": c, "unparseable_non_empty": bad})
    # Missing sentinels and non-finite numbers are counted, never silently rewritten.
    miss = []
    for c in cols:
        m = sum(1 for r in cleaned if is_missing(r.get(c)))
        if m:
            miss.append({"column": c, "missing": m, "rate": _f(m / len(cleaned)) if cleaned else None})
    if miss:
        log.append({"rule": "count_missing_values", "action": "counted, not imputed", "columns": miss})
    # outliers by IQR per numeric col (flag only)
    outliers = []
    for c in numeric_cols:
        vals = sorted(parse_number(r.get(c)) for r in cleaned if parse_number(r.get(c)) is not None)
        if len(vals) < 4:
            continue
        q1, q3 = quantile(vals, 0.25), quantile(vals, 0.75)
        iqr = q3 - q1
        lo, hi = q1 - 1.5 * iqr, q3 + 1.5 * iqr
        cnt = 0
        for i, r in enumerate(cleaned):
            v = parse_number(r.get(c))
            if v is not None and (v < lo or v > hi):
                cnt += 1
                if len(outliers) < 200:
                    outliers.append({"row_index_1based": i + 1, "column": c, "value": v,
                                     "q1": _f(q1), "q3": _f(q3), "iqr": _f(iqr),
                                     "lower": _f(lo), "upper": _f(hi), "rule": "IQR_1.5"})
        if cnt:
            log.append({"rule": "flag_outliers_iqr1.5", "column": c, "flagged": cnt, "action": "flagged, not removed"})
    return {
        "columns": cols, "rows": cleaned, "numeric_cols": numeric_cols,
        "row_counts": {"raw": raw_n, "after_empty_drop": len(kept), "after_dedup": len(cleaned),
                       "duplicates_removed": len(dup_idx)},
        "cleaning_log": log, "missingness": miss, "coercion_issues": coerce_issues,
        "outlier_flags": outliers, "outlier_flagged_total": sum(o.get("flagged", 0) for o in log if o.get("rule", "").startswith("flag_outliers")),
        "header_present": table.get("header_present"), "header_inference": table.get("header_inference"),
        "reader": table.get("reader"),
    }


def type_columns(cleaned):
    rows, cols = cleaned["rows"], cleaned["columns"]
    numeric = [c for c in cols if infer_numeric_col(rows, c) and not ID_LIKE.search(c)]
    cats = []
    for c in cols:
        if c in numeric:
            continue
        vals = [str(r.get(c)).strip() for r in rows if not is_missing(r.get(c))]
        uniq = set(vals)
        if 2 <= len(uniq) <= 15 and len(vals) >= 4 and not ID_LIKE.search(c):
            cats.append(c)
    return numeric, cats


def describe(cleaned):
    rows, numeric, cats = cleaned["rows"], cleaned["numeric_cols"], type_columns(cleaned)[1]
    out = []
    for c in numeric:
        vals = [parse_number(r.get(c)) for r in rows]
        vals = [v for v in vals if v is not None]
        if not vals:
            continue
        sv = sorted(vals)
        out.append({"group": "ALL", "variable": c, "n": len(vals), "mean": _f(mean(vals)), "sd": _f(sd(vals)),
                    "median": _f(statistics.median(vals)), "q1": _f(quantile(sv, 0.25)), "q3": _f(quantile(sv, 0.75)),
                    "min": _f(min(vals)), "max": _f(max(vals))})
    for g in cats:
        levels = sorted(set(str(r.get(g)).strip() for r in rows if not is_missing(r.get(g))))
        for lv in levels:
            sub = [r for r in rows if str(r.get(g)).strip() == lv]
            for c in numeric:
                vals = [parse_number(r.get(c)) for r in sub]
                vals = [v for v in vals if v is not None]
                if not vals:
                    continue
                sv = sorted(vals)
                out.append({"group": "%s=%s" % (g, lv), "variable": c, "n": len(vals), "mean": _f(mean(vals)),
                            "sd": _f(sd(vals)), "median": _f(statistics.median(vals)),
                            "q1": _f(quantile(sv, 0.25)), "q3": _f(quantile(sv, 0.75)),
                            "min": _f(min(vals)), "max": _f(max(vals))})
    return out


def group_tests(cleaned):
    rows, numeric, cats = cleaned["rows"], cleaned["numeric_cols"], type_columns(cleaned)[1]
    out = []
    for g in cats:
        levels = sorted(set(str(r.get(g)).strip() for r in rows if not is_missing(r.get(g))))
        if len(levels) < 2:
            continue
        for c in numeric:
            groups = []
            for lv in levels:
                vals = [parse_number(r.get(c)) for r in rows if str(r.get(g)).strip() == lv]
                vals = [v for v in vals if v is not None]
                if len(vals) >= 2:
                    groups.append((lv, vals))
            if len(groups) < 2:
                continue
            if len(groups) == 2:
                res = welch_t(groups[0][1], groups[1][1])
                if not res:
                    continue
                out.append({"group_var": g, "outcome": c, "method": "Welch two-sample t-test",
                            "groups": "%s(n=%d) vs %s(n=%d)" % (groups[0][0], len(groups[0][1]), groups[1][0], len(groups[1][1])),
                            "statistic": _f(res.get("t"), 4), "df": _f(res.get("df"), 3),
                            "p_value": _f(res.get("p_value"), 6), "mean_diff": _f(res.get("diff"))})
            else:
                res = anova([vals for _lv, vals in groups])
                if not res:
                    continue
                out.append({"group_var": g, "outcome": c, "method": "One-way ANOVA",
                            "groups": "%d groups (%s)" % (len(groups), ", ".join(lv for lv, _ in groups)[:200]),
                            "statistic": _f(res.get("F"), 4), "df": "%d,%d" % (res.get("df1", 0), res.get("df2", 0)),
                            "p_value": _f(res.get("p_value"), 6), "mean_diff": None})
    ps = [t["p_value"] if t["p_value"] is not None else float("nan") for t in out]
    adj = holm(ps)
    for t, a in zip(out, adj):
        t["p_value_holm"] = _f(a, 6)
        t["significant_holm_0.05"] = bool(a == a and a < 0.05)
    return out


def correlation_pairs(cleaned):
    rows, numeric = cleaned["rows"], cleaned["numeric_cols"]
    pairs = []
    for i in range(len(numeric)):
        for j in range(i + 1, len(numeric)):
            x = [parse_number(r.get(numeric[i])) for r in rows]
            y = [parse_number(r.get(numeric[j])) for r in rows]
            r, p, n = pearson(x, y)
            rho, p_rho, n2 = spearman(x, y)
            pairs.append({"var1": numeric[i], "var2": numeric[j], "n": n, "pearson_r": _f(r, 4),
                          "pearson_p": _f(p, 6), "spearman_rho": _f(rho, 4), "spearman_p": _f(p_rho, 6)})
    return pairs


def regressions(cleaned, corr, limit=5):
    rows = cleaned["rows"]
    ranked = sorted([c for c in corr if c["pearson_r"] is not None],
                    key=lambda c: abs(c["pearson_r"]), reverse=True)[:limit]
    out = []
    for c in ranked:
        x = [parse_number(r.get(c["var1"])) for r in rows]
        y = [parse_number(r.get(c["var2"])) for r in rows]
        fit = ols(x, y)
        if fit:
            fit.update({"predictor": c["var1"], "outcome": c["var2"]})
            out.append({k: (_f(v) if isinstance(v, float) else v) for k, v in fit.items()})
    return out


# ----------------------------------------------------------------------------- multivariate OLS
def _finite_tree(value):
    """Convert non-finite values in new multivariate results to explicit JSON null."""
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {str(key): _finite_tree(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_finite_tree(item) for item in value]
    return value


RANK_TOLERANCE = 1e-12


def _matrix_rank(matrix, tolerance=RANK_TOLERANCE):
    """Column-scaled pivoted Gaussian rank; reject pivots <= ``tolerance``.

    Callers pass the same centered/scaled predictor design used for fitting, so
    offsets and units cannot change the collinearity decision.
    """
    if not matrix or not matrix[0]:
        return 0
    a = [list(map(float, row)) for row in matrix]
    rows, cols = len(a), len(a[0])
    if any(len(row) != cols for row in a) or any(not math.isfinite(value) for row in a for value in row):
        raise ValueError("rank design must be rectangular and contain only finite values")
    scales = [max(abs(a[i][j]) for i in range(rows)) for j in range(cols)]
    for j in range(cols):
        if scales[j] == 0:
            continue
        for i in range(rows):
            a[i][j] /= scales[j]
    rank = 0
    for column in range(cols):
        pivot = max(range(rank, rows), key=lambda i: abs(a[i][column]), default=rank)
        if rank >= rows or abs(a[pivot][column]) <= tolerance:
            continue
        a[rank], a[pivot] = a[pivot], a[rank]
        pivot_value = a[rank][column]
        for i in range(rank + 1, rows):
            factor = a[i][column] / pivot_value
            if factor == 0:
                continue
            for j in range(column, cols):
                a[i][j] -= factor * a[rank][j]
        rank += 1
        if rank == rows:
            break
    return rank


def _gaussian_solve(matrix, vector):
    """Solve a small dense system with scaled partial pivoting (stdlib fallback)."""
    a = [list(map(float, row)) + [float(value)] for row, value in zip(matrix, vector)]
    n = len(a)
    for i, row in enumerate(a):
        scale = max(abs(value) for value in row[:-1])
        if scale == 0:
            raise ValueError("singular design matrix")
        for j in range(n + 1):
            row[j] /= scale
    for column in range(n):
        pivot = max(range(column, n), key=lambda i: abs(a[i][column]))
        if abs(a[pivot][column]) <= RANK_TOLERANCE:
            raise ValueError("singular or numerically rank-deficient design matrix (pivot tolerance %g)" % RANK_TOLERANCE)
        a[column], a[pivot] = a[pivot], a[column]
        for i in range(column + 1, n):
            factor = a[i][column] / a[column][column]
            for j in range(column, n + 1):
                a[i][j] -= factor * a[column][j]
    solution = [0.0] * n
    for i in range(n - 1, -1, -1):
        solution[i] = (a[i][n] - math.fsum(a[i][j] * solution[j] for j in range(i + 1, n))) / a[i][i]
    return solution


def _least_squares(design, outcome, solver="auto"):
    """Return coefficients and (X'X)^-1 for a finite, full-rank scaled design."""
    if solver not in ("auto", "numpy", "stdlib"):
        raise ValueError("solver must be auto, numpy, or stdlib")
    if not design or not outcome or len(design) != len(outcome) or not design[0]:
        raise ValueError("least-squares design and outcome must be non-empty and have equal lengths")
    width = len(design[0])
    if any(len(row) != width for row in design):
        raise ValueError("least-squares design must be rectangular")
    design = [[float(value) for value in row] for row in design]
    outcome = [float(value) for value in outcome]
    if any(not math.isfinite(value) for row in design for value in row) or any(not math.isfinite(value) for value in outcome):
        raise ValueError("least-squares design and outcome must contain only finite values")
    np = None
    if solver in ("auto", "numpy"):
        try:
            import numpy as np  # type: ignore
        except Exception:
            if solver == "numpy":
                raise RuntimeError("NumPy solver explicitly requested but unavailable") from None
    if np is not None:
        x = np.asarray(design, dtype=float)
        y = np.asarray(outcome, dtype=float)
        beta = np.linalg.lstsq(x, y, rcond=None)[0]
        inverse = np.linalg.solve(x.T @ x, np.eye(width))
        return [float(value) for value in beta], [[float(value) for value in row] for row in inverse], "numpy.linalg.lstsq"
    xtx = [[math.fsum(row[i] * row[j] for row in design) for j in range(width)]
           for i in range(width)]
    xty = [math.fsum(row[i] * value for row, value in zip(design, outcome)) for i in range(width)]
    beta = _gaussian_solve(xtx, xty)
    inverse = []
    for j in range(width):
        unit = [1.0 if i == j else 0.0 for i in range(width)]
        inverse.append(_gaussian_solve(xtx, unit))
    # The loops above produce columns; transpose to a conventional inverse matrix.
    inverse = [[inverse[j][i] for j in range(width)] for i in range(width)]
    return beta, inverse, "stdlib Gaussian elimination on normal equations (scaled partial pivoting)"


def _column_center_scale(values):
    """RMS scale about the mean, computed without avoidable squared-overflow."""
    values = [float(value) for value in values]
    if not values or any(not math.isfinite(value) for value in values):
        raise ValueError("predictor must be non-empty and finite")
    try:
        center = math.fsum(values) / len(values)
    except OverflowError:
        raise ValueError("predictor center is not finite") from None
    deviations = [value - center for value in values]
    if not math.isfinite(center) or any(not math.isfinite(value) for value in deviations):
        raise ValueError("predictor centering produced a non-finite value")
    max_deviation = max(map(abs, deviations))
    if max_deviation == 0:
        raise ValueError("predictor has zero scale")
    scale = max_deviation * math.sqrt(math.fsum((value / max_deviation) ** 2 for value in deviations) / len(values))
    if not math.isfinite(scale) or scale <= 0:
        raise ValueError("predictor has zero or non-finite scale")
    return center, scale


def _center_scale_predictors(raw_x):
    """Center/scale every predictor for the actual fit, not merely for rank."""
    if not raw_x or not raw_x[0]:
        raise ValueError("predictor matrix must be non-empty")
    width = len(raw_x[0])
    if any(len(row) != width for row in raw_x):
        raise ValueError("predictor matrix must be rectangular")
    centers, scales = [], []
    for j in range(width):
        center, scale = _column_center_scale([row[j] for row in raw_x])
        centers.append(center)
        scales.append(scale)
    return _apply_predictor_scaling(raw_x, centers, scales), centers, scales


def _apply_predictor_scaling(raw_x, centers, scales):
    """Apply previously estimated training parameters without refitting them."""
    if not raw_x or len(centers) != len(scales) or not centers:
        raise ValueError("predictor matrix and center/scale parameters must be non-empty")
    if any(len(row) != len(centers) for row in raw_x):
        raise ValueError("predictor matrix width does not match center/scale parameters")
    if any(not math.isfinite(value) or value <= 0 for value in scales) or any(not math.isfinite(value) for value in centers):
        raise ValueError("center/scale parameters must be finite and scales strictly positive")
    scaled = []
    for row in raw_x:
        transformed = [(float(value) - center) / scale for value, center, scale in zip(row, centers, scales)]
        if any(not math.isfinite(value) for value in transformed):
            raise ValueError("predictor scaling produced a non-finite value")
        scaled.append(transformed)
    return scaled


def _fit_scaled_ols(raw_x, outcome, solver):
    """Fit [1, (x-center)/scale] and retain everything needed for unit reversal."""
    scaled_x, centers, scales = _center_scale_predictors(raw_x)
    design = [[1.0] + row for row in scaled_x]
    rank = _matrix_rank(design)
    if rank < len(design[0]):
        raise ValueError("centered/scaled training design is rank deficient at tolerance %g" % RANK_TOLERANCE)
    beta, inverse, used_solver = _least_squares(design, outcome, solver)
    fitted = [math.fsum(beta[j] * row[j] for j in range(len(beta))) for row in design]
    return {"beta_scaled": beta, "inverse_scaled": inverse, "solver": used_solver,
            "centers": centers, "scales": scales, "scaled_design": design, "fitted": fitted}


def _original_unit_coefficients(beta_scaled, inverse_scaled, centers, scales):
    """Apply beta_original=T beta_scaled and (X'X)^-1_original=T (...)T'."""
    p = len(centers)
    transform = [[0.0] * (p + 1) for _ in range(p + 1)]
    transform[0][0] = 1.0
    for j in range(p):
        transform[0][j + 1] = -centers[j] / scales[j]
        transform[j + 1][j + 1] = 1.0 / scales[j]
    beta = [math.fsum(transform[i][k] * beta_scaled[k] for k in range(p + 1)) for i in range(p + 1)]
    intermediate = [[math.fsum(transform[i][k] * inverse_scaled[k][j] for k in range(p + 1))
                     for j in range(p + 1)] for i in range(p + 1)]
    inverse = [[math.fsum(intermediate[i][k] * transform[j][k] for k in range(p + 1))
                for j in range(p + 1)] for i in range(p + 1)]
    return beta, inverse


def _independent_predictor_columns(design_without_intercept, names, tolerance=RANK_TOLERANCE):
    scaled, _centers, _scales = _center_scale_predictors(design_without_intercept)
    kept_indices, dropped = [], []
    current = [[1.0] for _ in scaled]
    current_rank = _matrix_rank(current, tolerance)
    for index, name in enumerate(names):
        candidate = [current[i] + [scaled[i][index]] for i in range(len(current))]
        candidate_rank = _matrix_rank(candidate, tolerance)
        if candidate_rank == current_rank:
            dropped.append({"predictor": name, "reason": "collinear_with_earlier_predictors",
                            "rank_tolerance": tolerance})
        else:
            kept_indices.append(index)
            current, current_rank = candidate, candidate_rank
    return kept_indices, dropped


def _deterministic_kfold_cv(design, outcome, predictor_names, k, seed, solver):
    """Seeded out-of-fold predictions with training-fold-only center/scale."""
    import random
    n, p = len(outcome), len(predictor_names)
    result = {"method": "deterministic shuffled K-fold OLS; same preselected predictors in every fold",
              "preprocessing": "each fold centers and RMS-scales predictors on its training rows only, then applies those parameters to validation rows",
              "rank_tolerance": RANK_TOLERANCE,
              "k": k, "seed": seed, "status": "ok", "folds": [],
              "r2": None, "rmse": None, "mean_fold_r2": None, "mean_fold_rmse": None,
              "r2_definition": "pooled out-of-fold 1-SSE/SST around the full-sample outcome mean",
              "rmse_definition": "sqrt(pooled out-of-fold SSE/n)"}
    if k in (None, False, 0):
        result.update({"status": "unexecuted_disabled", "reason": "cv_folds was explicitly disabled"})
        return result
    if isinstance(k, bool) or not isinstance(k, int) or not 2 <= k <= 20 or k > n:
        result.update({"status": "invalid_configuration", "reason": "cv_folds must be an integer in [2,min(20,n)]"})
        return result
    if isinstance(seed, bool) or not isinstance(seed, int):
        result.update({"status": "invalid_configuration", "reason": "cv_seed must be an integer"})
        return result
    if len(design) != n or any(len(row) != p + 1 for row in design):
        result.update({"status": "invalid_configuration", "reason": "design must have one intercept plus each predictor per outcome"})
        return result
    indices = list(range(n))
    random.Random(seed).shuffle(indices)
    fold_indices = [indices[i::k] for i in range(k)]
    if any(n - len(test) <= p + 2 for test in fold_indices):
        result.update({"status": "unexecuted_insufficient_training_sample",
                       "reason": "every training fold must satisfy n_train>p+2"})
        return result
    all_test_indices, all_predictions = [], []
    fold_r2_values, fold_rmse_values = [], []
    for number, test in enumerate(fold_indices, start=1):
        test_set = set(test)
        train = [i for i in range(n) if i not in test_set]
        fold = {"fold": number, "n_train": len(train), "n_test": len(test),
                "test_indices_0based": test, "status": "ok", "r2": None, "rmse": None}
        try:
            train_x = [design[i][1:] for i in train]
            fit = _fit_scaled_ols(train_x, [outcome[i] for i in train], solver)
            centers, scales = fit["centers"], fit["scales"]
            fold["preprocessing"] = {"estimated_on": "training fold only",
                                     "centers": dict(zip(predictor_names, centers)),
                                     "scales": dict(zip(predictor_names, scales))}
            test_scaled = _apply_predictor_scaling([design[i][1:] for i in test], centers, scales)
            beta = fit["beta_scaled"]
            predictions = [beta[0] + math.fsum(beta[j + 1] * row[j] for j in range(p)) for row in test_scaled]
            errors = [outcome[i] - prediction for i, prediction in zip(test, predictions)]
            sse = math.fsum(error ** 2 for error in errors)
            test_mean = math.fsum(outcome[i] for i in test) / len(test)
            sst = math.fsum((outcome[i] - test_mean) ** 2 for i in test)
            fold.update({"r2": 1.0 - sse / sst if sst > 0 else None,
                         "rmse": math.sqrt(sse / len(test)), "solver": fit["solver"]})
            if sst > 0:
                fold_r2_values.append(fold["r2"])
            fold_rmse_values.append(fold["rmse"])
            all_test_indices.extend(test)
            all_predictions.extend(predictions)
        except Exception as exc:
            fold.update({"status": "unexecuted", "error": str(exc)})
        result["folds"].append(fold)
    result["mean_fold_r2"] = mean(fold_r2_values) if fold_r2_values else None
    result["mean_fold_rmse"] = mean(fold_rmse_values) if fold_rmse_values else None
    if len(all_test_indices) != n:
        result["status"] = "partial"
        result["reason"] = "one or more folds failed; pooled CV metrics are not fabricated"
        return result
    errors = [outcome[i] - prediction for i, prediction in zip(all_test_indices, all_predictions)]
    sse = math.fsum(error ** 2 for error in errors)
    outcome_mean = math.fsum(outcome) / n
    sst = math.fsum((value - outcome_mean) ** 2 for value in outcome)
    result["r2"] = 1.0 - sse / sst if sst > 0 else None
    result["rmse"] = math.sqrt(sse / n)
    return result


def _residual_diagnostics(residuals, fitted):
    n = len(residuals)
    result = {"n": n, "mean": mean(residuals) if residuals else None,
              "sd": sd(residuals) if n >= 2 else None,
              "max_absolute": max(map(abs, residuals)) if residuals else None,
              "durbin_watson_row_order": (sum((residuals[i] - residuals[i - 1]) ** 2 for i in range(1, n)) /
                                           sum(value ** 2 for value in residuals))
              if n >= 2 and sum(value ** 2 for value in residuals) > 0 else None,
              "skewness": None, "excess_kurtosis": None, "jarque_bera": None, "jarque_bera_p": None,
              "status": "insufficient_sample" if n < 3 else "ok",
              "note": "Moment diagnostics and row-order Durbin-Watson are descriptive, not proof of assumptions."}
    if n < 3:
        return result
    center = mean(residuals)
    m2 = sum((value - center) ** 2 for value in residuals) / n
    if m2 <= 0:
        result["status"] = "zero_residual_variance"
        return result
    m3 = sum((value - center) ** 3 for value in residuals) / n
    m4 = sum((value - center) ** 4 for value in residuals) / n
    result["skewness"] = m3 / m2 ** 1.5
    result["excess_kurtosis"] = m4 / m2 ** 2 - 3.0
    if n >= 8:
        jb = n / 6.0 * (result["skewness"] ** 2 + result["excess_kurtosis"] ** 2 / 4.0)
        result["jarque_bera"] = jb
        result["jarque_bera_p"] = p_chi2(jb, 2)
    correlation, _p, _n = pearson(fitted, [abs(value) for value in residuals])
    result["fitted_vs_absolute_residual_pearson_r"] = correlation
    return result


def multivariate_ols(cleaned, outcome, predictors, cv_folds=5, cv_seed=0,
                     max_missing_rate=0.2, solver="auto"):
    """Explicit-outcome/predictor OLS on numeric complete cases, with honest exclusions.

    No outcome or predictor is inferred from p values. High-unusable-rate,
    non-numeric, constant/zero-scale and collinear predictors are reported.
    Every fit uses centered/RMS-scaled predictors (NumPy ``lstsq`` or pivoted
    stdlib normal equations); coefficients, covariance, SE and p values are
    transformed back to original units. CV learns scaling in each training fold.
    """
    rows = cleaned["rows"]
    columns = cleaned["columns"]
    requested = list(predictors) if isinstance(predictors, (list, tuple)) else []
    result = {"method": "Multivariable ordinary least squares with intercept",
              "status": "ok", "outcome": outcome, "requested_predictors": requested,
              "predictors": [], "excluded_predictors": [], "n": 0, "p": 0,
              "coefficients": [], "coefficient_covariance": None,
              "standardized_coefficients": {}, "r2": None,
              "adjusted_r2": None, "rmse": None, "residual_standard_error": None,
              "df_residual": None, "vif": {}, "residual_diagnostics": None,
              "cross_validation": None, "solver": None, "predictor_preprocessing": None,
              "complete_case_exclusion": {"rows_excluded": 0, "excluded_source_rows_1based": []},
              "source": {"file": "cleaned_table", "columns": ([outcome] if outcome else []) + requested},
              "selection": {"max_unusable_rate": max_missing_rate, "rank_tolerance": RANK_TOLERANCE,
                            "rule": "explicit case configuration; numeric complete cases; n>p+2; no significance-based selection; centered/RMS-scaled rank and fit"}}
    if outcome not in columns or not requested or any(name not in columns for name in requested):
        result.update({"status": "invalid_configuration",
                       "error": "outcome and every requested predictor must name existing columns; at least one predictor is required"})
        return result
    if len(set(requested)) != len(requested) or outcome in requested:
        result.update({"status": "invalid_configuration", "error": "predictors must be unique and distinct from outcome"})
        return result
    if not isinstance(max_missing_rate, (int, float)) or isinstance(max_missing_rate, bool) or not 0 <= max_missing_rate < 1:
        result.update({"status": "invalid_configuration", "error": "max_missing_rate must be in [0,1)"})
        return result

    def numeric_profile(column):
        nonmissing = [row.get(column) for row in rows if not is_missing(row.get(column))]
        numeric = sum(parse_number(value) is not None for value in nonmissing)
        return {"nonmissing": len(nonmissing), "numeric": numeric,
                "unusable_rate": (len(rows) - numeric) / len(rows) if rows else 1.0}

    outcome_profile = numeric_profile(outcome)
    if outcome_profile["numeric"] < 3 or outcome_profile["numeric"] < 0.8 * max(1, outcome_profile["nonmissing"]):
        result.update({"status": "invalid_configuration", "error": "outcome is not a usable numeric column",
                       "outcome_profile": outcome_profile})
        return result
    if outcome_profile["unusable_rate"] > max_missing_rate:
        result.update({"status": "unexecuted_high_missing_outcome", "outcome_profile": outcome_profile,
                       "error": "outcome exceeds max_missing_rate; it was not silently imputed"})
        return result
    candidates = []
    for name in requested:
        profile = numeric_profile(name)
        reason = None
        if ID_LIKE.search(name):
            reason = "identifier_like_column"
        elif profile["unusable_rate"] > max_missing_rate:
            reason = "high_missing_or_unusable"
        elif profile["numeric"] < 3 or profile["numeric"] < 0.8 * max(1, profile["nonmissing"]):
            reason = "not_numeric"
        if reason:
            result["excluded_predictors"].append({"predictor": name, "reason": reason, **profile})
        else:
            candidates.append(name)
    if not candidates:
        result.update({"status": "unexecuted_no_usable_predictors"})
        return result

    complete_rows, complete_values, excluded_rows = [], [], []
    for index, row in enumerate(rows, start=1):
        values = [parse_number(row.get(column)) for column in [outcome] + candidates]
        if any(value is None for value in values):
            excluded_rows.append(index)
        else:
            complete_rows.append(index)
            complete_values.append(values)
    result["source_rows_1based"] = complete_rows
    result["complete_case_exclusion"] = {"rows_excluded": len(excluded_rows),
                                         "excluded_source_rows_1based": excluded_rows,
                                         "action": "whole-row exclusion for this model only; no imputation"}
    result["n"] = len(complete_values)
    if not complete_values:
        result.update({"status": "insufficient_complete_cases"})
        return result
    y = [values[0] for values in complete_values]
    if max(y) == min(y):
        result.update({"status": "zero_variance_outcome", "error": "constant outcome has no OLS variance decomposition"})
        return result
    nonconstant = []
    for j, name in enumerate(candidates, start=1):
        values = [row[j] for row in complete_values]
        if max(values) == min(values):
            result["excluded_predictors"].append({"predictor": name, "reason": "constant_on_complete_cases"})
        else:
            try:
                _column_center_scale(values)
            except ValueError as exc:
                result["excluded_predictors"].append({"predictor": name, "reason": "zero_or_nonfinite_scale_on_complete_cases",
                                                      "detail": str(exc)})
            else:
                nonconstant.append(name)
    candidate_indices = [candidates.index(name) + 1 for name in nonconstant]
    raw_x = [[values[j] for j in candidate_indices] for values in complete_values]
    kept_indices, collinear = _independent_predictor_columns(raw_x, nonconstant)
    result["excluded_predictors"].extend(collinear)
    selected = [nonconstant[index] for index in kept_indices]
    result["predictors"] = selected
    p = len(selected)
    result["p"] = p
    if p == 0:
        result.update({"status": "unexecuted_no_independent_predictors"})
        return result
    if len(y) <= p + 2:
        result.update({"status": "insufficient_complete_cases",
                       "error": "complete-case n must be strictly greater than retained predictor count + 2"})
        return result
    x = [[values[candidates.index(name) + 1] for name in selected] for values in complete_values]
    design = [[1.0] + row for row in x]  # raw units retained only as CV input
    try:
        fit = _fit_scaled_ols(x, y, solver)
    except Exception as exc:
        result.update({"status": "unexecuted_solver", "error": str(exc)})
        return result
    used_solver = fit["solver"]
    beta, inverse = _original_unit_coefficients(fit["beta_scaled"], fit["inverse_scaled"],
                                                fit["centers"], fit["scales"])
    fitted = fit["fitted"]  # scaled-space prediction avoids large-intercept cancellation
    residuals = [value - prediction for value, prediction in zip(y, fitted)]
    ssres = math.fsum(value ** 2 for value in residuals)
    outcome_mean = math.fsum(y) / len(y)
    sst = math.fsum((value - outcome_mean) ** 2 for value in y)
    df_residual = len(y) - p - 1
    sigma2 = ssres / df_residual
    covariance = [[sigma2 * value for value in row] for row in inverse]
    r2 = 1.0 - ssres / sst
    y_sd = sd(y)
    coefficient_rows = []
    standardized = {}
    for j, term in enumerate(["(Intercept)"] + selected):
        variance = covariance[j][j]
        standard_error = math.sqrt(max(0.0, variance))
        estimate = beta[j]
        if standard_error > 0:
            t_value = estimate / standard_error
            p_value = p_two_sided_t(t_value, df_residual)
        elif estimate != 0:
            t_value, p_value = math.copysign(math.inf, estimate), 0.0
        else:
            t_value, p_value = None, None
        coefficient_rows.append({"term": term, "estimate": estimate, "std_error": standard_error,
                                 "t": t_value, "p_value": p_value})
        if j > 0:
            standardized[term] = estimate * sd([row[j - 1] for row in x]) / y_sd
    result.update({"coefficients": coefficient_rows,
                   "coefficient_covariance": {"terms": ["(Intercept)"] + selected, "matrix": covariance,
                                               "units": "original outcome/predictor units"},
                   "standardized_coefficients": standardized,
                   "predictor_preprocessing": {"centers": dict(zip(selected, fit["centers"])),
                                                "scales": dict(zip(selected, fit["scales"])),
                                                "scale_definition": "sqrt(sum((x-center)^2)/n) on complete-case training rows",
                                                "fit_design": "[1, (x-center)/scale]; coefficients and covariance transformed back to raw units"},
                   "r2": r2, "adjusted_r2": 1.0 - (1.0 - r2) * (len(y) - 1) / df_residual,
                   "rmse": math.sqrt(ssres / len(y)), "residual_standard_error": math.sqrt(max(0.0, sigma2)),
                   "df_residual": df_residual, "solver": used_solver,
                   "residual_diagnostics": _residual_diagnostics(residuals, fitted),
                   "ss_residual": ssres, "ss_total": sst})

    vif = {}
    for j, name in enumerate(selected):
        if p == 1:
            vif[name] = 1.0
            continue
        # For a scaled design, VIF_j=(Z_j'Z_j)*[(Z'Z)^-1]_jj; this is the
        # same auxiliary-regression definition without another raw-unit fit.
        column_ss = math.fsum(row[j + 1] ** 2 for row in fit["scaled_design"])
        value = column_ss * fit["inverse_scaled"][j + 1][j + 1]
        vif[name] = value if math.isfinite(value) and value >= 0 else None
    result["vif"] = vif
    result["vif_note"] = "VIF=1/(1-R²), computed as (Z_j'Z_j)*inverse(Z'Z)_jj on the centered/RMS-scaled design; null means numerically undefined."
    result["cross_validation"] = _deterministic_kfold_cv(design, y, selected, cv_folds, cv_seed, solver)
    return _finite_tree(result)


# ----------------------------------------------------------------------------- figures
def write_svg_bar_fallback(path, labels, values, title, ylabel):
    w, h, pad = 640, 400, 60
    mx = max([abs(v) for v in values if v is not None] + [1e-9])
    bw = (w - 2 * pad) / max(1, len(values))
    parts = ['<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d">' % (w, h, w, h),
             '<rect width="100%" height="100%" fill="white"/>',
             '<text x="%d" y="24" font-family="sans-serif" font-size="14" text-anchor="middle">%s</text>' % (w // 2, _xml_escape(title)),
             '<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="#333"/>' % (pad, h - pad, w - pad // 2, h - pad),
             '<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="#333"/>' % (pad, h - pad, pad, pad)]
    for i, (lab, v) in enumerate(zip(labels, values)):
        if v is None:
            continue
        bh = (abs(v) / mx) * (h - 2 * pad - 20)
        x = pad + i * bw + bw * 0.15
        y = h - pad - bh
        parts.append('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" fill="#4C72B0" data-value="%s"/>' % (x, y, bw * 0.7, bh, v))
        parts.append('<text x="%.1f" y="%d" font-family="sans-serif" font-size="11" text-anchor="middle">%s</text>' % (x + bw * 0.35, h - pad + 16, _xml_escape(str(lab))))
    parts.append('<text x="14" y="%d" font-family="sans-serif" font-size="11" transform="rotate(-90 14 %d)">%s</text>' % (h // 2, h // 2, _xml_escape(ylabel)))
    parts.append("</svg>")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(parts))


def _xml_escape(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;"))


def make_figures(cleaned, desc, tests, corr, out_dir, max_figures=3, name_prefix=""):
    figs = []
    fig_dir = os.path.join(out_dir, "figures")
    os.makedirs(fig_dir, exist_ok=True)
    rows = cleaned["rows"]
    numeric, cats = cleaned["numeric_cols"], type_columns(cleaned)[1]
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        plt.rcParams["svg.fonttype"] = "none"
        plt.rcParams["font.family"] = "DejaVu Sans"
        has_mpl = True
    except Exception:
        has_mpl = False

    def save(fig, name, manifest_extra):
        png = os.path.join(fig_dir, name + ".png")
        svg = os.path.join(fig_dir, name + ".svg")
        fig.savefig(png, dpi=150, bbox_inches="tight")
        fig.savefig(svg, bbox_inches="tight")
        plt.close(fig)
        figs.append({"figure": name, "png": os.path.relpath(png, out_dir).replace("\\", "/"),
                     "svg": os.path.relpath(svg, out_dir).replace("\\", "/"), **manifest_extra})

    # 1) group comparison bar for the most significant computable test.
    test_candidates = (sorted([t for t in tests if t.get("p_value") is not None],
                              key=lambda t: t["p_value"]) if max_figures >= 1 and cats else [])
    if test_candidates:
        t0 = test_candidates[0]
        g, yv = t0["group_var"], t0["outcome"]
        levels = []
        seen = set()
        for r in rows:
            if is_missing(r.get(g)):
                continue
            lv = str(r.get(g)).strip()
            if lv not in seen:
                seen.add(lv)
                levels.append(lv)
        plot_levels, means, sds = [], [], []
        for lv in levels:
            vals = [parse_number(r.get(yv)) for r in rows if str(r.get(g)).strip() == lv]
            vals = [v for v in vals if v is not None]
            if vals:
                plot_levels.append(lv)
                means.append(mean(vals))
                sds.append(sd(vals) if len(vals) > 1 else 0.0)
        levels = plot_levels
        if has_mpl and levels:
            fig, ax = plt.subplots(figsize=(6.4, 4.2))
            ax.bar(levels, means, yerr=sds, capsize=4, color="#4C72B0", edgecolor="#1f2937", linewidth=0.6)
            ax.set_xlabel(g)
            ax.set_ylabel(yv)
            ax.set_title("%s by %s (mean ± SD)" % (yv, g))
            ax.grid(axis="y", alpha=0.25)
            save(fig, name_prefix + "fig1_group_means", {"chart": "bar", "x": g, "y": yv, "levels": levels,
                                                          "values": [_f(v) for v in means], "sd": [_f(v) for v in sds],
                                                          "source": {"file": "cleaned_table", "columns": [g, yv]}})
        elif levels:
            p = os.path.join(fig_dir, name_prefix + "fig1_group_means.svg")
            write_svg_bar_fallback(p, levels, means, "%s by %s" % (yv, g), yv)
            figs.append({"figure": name_prefix + "fig1_group_means", "png": None,
                         "svg": os.path.relpath(p, out_dir).replace("\\", "/"),
                         "chart": "bar(fallback-svg)", "x": g, "y": yv, "levels": levels,
                         "values": [_f(v) for v in means]})

    # 2) scatter + OLS for strongest computable correlation pair.
    corr_candidates = (sorted([c for c in corr if c["pearson_r"] is not None],
                              key=lambda c: abs(c["pearson_r"]), reverse=True) if max_figures >= 2 else [])
    if corr_candidates:
        c0 = corr_candidates[0]
        xv, yv = c0["var1"], c0["var2"]
        pts = [(parse_number(r.get(xv)), parse_number(r.get(yv))) for r in rows]
        pts = [(a, b) for a, b in pts if a is not None and b is not None]
        if has_mpl and len(pts) >= 3:
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            fit = ols(xs, ys)
            fig, ax = plt.subplots(figsize=(6.0, 4.2))
            ax.scatter(xs, ys, s=18, alpha=0.7, color="#DD8452", edgecolor="none")
            if fit:
                xx = [min(xs), max(xs)]
                ax.plot(xx, [fit["intercept"] + fit["slope"] * v for v in xx], color="#1f2937", linewidth=1.2,
                        label="OLS: y=%.3gx%+.3g (R²=%.3f)" % (fit["slope"], fit["intercept"], fit["r2"]))
                ax.legend(fontsize=8, frameon=False)
            ax.set_xlabel(xv)
            ax.set_ylabel(yv)
            ax.set_title("%s vs %s" % (yv, xv))
            ax.grid(alpha=0.25)
            save(fig, name_prefix + "fig2_scatter_ols", {"chart": "scatter", "x": xv, "y": yv, "n_points": len(pts),
                                                          "pearson_r": c0["pearson_r"], "r2": _f(fit["r2"]) if fit else None,
                                                          "source": {"file": "cleaned_table", "columns": [xv, yv]}})

    # 3) histogram of first numeric
    if max_figures >= 3 and numeric and has_mpl:
        vcol = numeric[0]
        vals = [parse_number(r.get(vcol)) for r in rows]
        vals = [v for v in vals if v is not None]
        if len(vals) >= 3:
            fig, ax = plt.subplots(figsize=(6.0, 4.0))
            ax.hist(vals, bins="auto", color="#55A868", edgecolor="#1f2937", linewidth=0.5)
            ax.set_xlabel(vcol)
            ax.set_ylabel("Count")
            ax.set_title("Distribution of %s (n=%d)" % (vcol, len(vals)))
            ax.grid(alpha=0.25)
            save(fig, name_prefix + "fig3_histogram", {"chart": "histogram", "x": vcol, "n": len(vals),
                                                        "source": {"file": "cleaned_table", "columns": [vcol]}})
    return figs


# ----------------------------------------------------------------------------- report
def fmt_p(p):
    if p is None:
        return "NA"
    if p < 1e-4:
        return "%.2e" % p
    return "%.4f" % p


def build_report(case_meta, files, table_summaries, desc, tests, corr, regs, figs, warnings, multi_regs=None):
    L = []
    L.append("# 数据分析报告（自动生成，所有数字与 result.json 同源）\n")
    L.append("## 1. 数据快照\n")
    L.append("- 输入文件数：%d" % len(files))
    for f in files:
        L.append("- `%s`（%s，%.1f KB，sha256=%s…）" % (f["rel"], f["kind"], f["size"] / 1024.0, f.get("sha256", "")[:12]))
    L.append("")
    for ts in table_summaries:
        rc = ts["row_counts"]
        L.append("### 表 `%s`（来源 `%s`）\n" % (ts["name"], ts["source_file"]))
        L.append("- 行数：原始 %d → 空行剔除后 %d → 去重后 %d；剔除重复行 %d" % (rc["raw"], rc["after_empty_drop"], rc["after_dedup"], rc["duplicates_removed"]))
        L.append("- 列（%d）：%s" % (len(ts["columns"]), ", ".join(ts["columns"])))
        if ts.get("error"):
            L.append("- **读取错误**：%s" % ts["error"])
        L.append("")
    L.append("## 2. 清洗记录（不静默修改数据）\n")
    any_log = False
    for ts in table_summaries:
        for e in ts["cleaning_log"]:
            any_log = True
            L.append("- `%s`: %s" % (ts["name"], json.dumps(e, ensure_ascii=False)))
    if not any_log:
        L.append("- 未发现空行、重复行或异常值标记；未做任何删改。")
    L.append("")
    L.append("## 3. 描述统计（节选）\n")
    L.append("| 分组 | 变量 | n | mean | sd | median | min | max |")
    L.append("|---|---|---:|---:|---:|---:|---:|---:|")
    for d in desc[:40]:
        L.append("| {group} | {variable} | {n} | {mean} | {sd} | {median} | {min} | {max} |".format(**d))
    if len(desc) > 40:
        L.append("\n（完整表见 `tables/descriptive.csv`，共 %d 行）" % len(desc))
    L.append("")
    L.append("## 4. 组间检验（Holm 校正）\n")
    if tests:
        L.append("| 分组变量 | 结果变量 | 方法 | 统计量 | 自由度 | p | p(Holm) | 显著(0.05) |")
        L.append("|---|---|---|---:|---|---:|---:|---|")
        for t in tests[:30]:
            L.append("| {group_var} | {outcome} | {method} | {statistic} | {df} | {p} | {ph} | {sig} |".format(
                group_var=t["group_var"], outcome=t["outcome"], method=t["method"], statistic=t["statistic"],
                df=t["df"], p=fmt_p(t["p_value"]), ph=fmt_p(t.get("p_value_holm")), sig=t.get("significant_holm_0.05")))
    else:
        L.append("- 没有满足条件的“数值 × 分类”组合可供检验（或样本量不足）。")
    L.append("")
    L.append("## 5. 相关与回归\n")
    if corr:
        L.append("| var1 | var2 | n | Pearson r | p | Spearman ρ | p |")
        L.append("|---|---|---:|---:|---:|---:|---:|")
        for c in sorted([c for c in corr if c["pearson_r"] is not None], key=lambda c: abs(c["pearson_r"]), reverse=True)[:15]:
            L.append("| {var1} | {var2} | {n} | {r} | {p} | {rho} | {prho} |".format(
                var1=c["var1"], var2=c["var2"], n=c["n"], r=c["pearson_r"], p=fmt_p(c["pearson_p"]),
                rho=c["spearman_rho"], prho=fmt_p(c["spearman_p"])))
    if regs:
        L.append("\n最相关的 %d 对变量的简单 OLS：\n" % len(regs))
        for r in regs:
            L.append("- `%s ~ %s`: slope=%s, intercept=%s, R²=%s, n=%s, p=%s" % (
                r["outcome"], r["predictor"], r["slope"], r["intercept"], r["r2"], r["n"], fmt_p(r["p_value"])))
    if multi_regs:
        L.append("\n### case 显式配置的多变量 OLS\n")
        L.append("仅在 `case.multivariate_ols` 明确指定 outcome/predictors 后运行；不是按显著性自动选模。")
        L.append("拟合先对各 predictor 中心化并按 RMS 尺度化，再将系数、协方差/SE/p 变回原始单位；CV 每折仅用训练折估计 center/scale，近共线 pivot 阈值为 1e-12。")
        L.append("| 名称 | 表/来源 | outcome | 保留 predictors | 状态 | n | R² | 调整R² | RMSE | CV R² | CV RMSE | solver |")
        L.append("|---|---|---|---|---|---:|---:|---:|---:|---:|---:|---|")
        for model in multi_regs:
            cv = model.get("cross_validation") or {}
            L.append("| %s | %s / %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
                model.get("name"), model.get("table"), model.get("source_file"), model.get("outcome"),
                ", ".join(model.get("predictors") or []), model.get("status"), model.get("n"),
                model.get("r2"), model.get("adjusted_r2"), model.get("rmse"), cv.get("r2"), cv.get("rmse"),
                model.get("solver")))
            if model.get("coefficients"):
                L.append("\n系数（标准化系数仅用于 predictor；VIF 与诊断见 JSON/CSV）：")
                L.append("| term | estimate | SE | standardized | VIF |")
                L.append("|---|---:|---:|---:|---:|")
                for coefficient in model["coefficients"]:
                    term = coefficient["term"]
                    L.append("| %s | %s | %s | %s | %s |" % (
                        term, coefficient.get("estimate"), coefficient.get("std_error"),
                        (model.get("standardized_coefficients") or {}).get(term),
                        (model.get("vif") or {}).get(term)))
            if model.get("excluded_predictors"):
                L.append("\n排除 predictors：`%s`。" % json.dumps(model["excluded_predictors"], ensure_ascii=False))
            if model.get("error"):
                L.append("\n未执行原因：%s" % model["error"])
    L.append("")
    L.append("## 6. 图表\n")
    if figs:
        for f in figs:
            L.append("- `%s`：%s（%s）" % (f["figure"], f["chart"], f.get("svg") or f.get("png")))
    else:
        L.append("- 未生成图表（无合适的数值列或绘图库不可用）。")
    L.append("")
    L.append("## 7. 局限与不确定项\n")
    for w in warnings:
        L.append("- %s" % w)
    L.append("- 本报告为确定性统计汇总；若题目要求的特定口径（如自定义分组阈值、权重、纳入排除标准）未在 case/task 中给出，结果不应被解读为满足该口径。")
    L.append("")
    return "\n".join(L)


# ----------------------------------------------------------------------------- pipeline
def configured_multivariate_ols(cleaned_tables, case):
    """Run only models explicitly declared by ``case.multivariate_ols``."""
    raw = case.get("multivariate_ols", case.get("multivariate_regression", [])) if isinstance(case, dict) else []
    if not raw:
        return []
    if isinstance(raw, dict):
        raw = [raw]
    if not isinstance(raw, list):
        return [{"status": "invalid_configuration", "error": "case.multivariate_ols must be an object or list"}]
    models = []
    for index, config in enumerate(raw, start=1):
        if not isinstance(config, dict):
            models.append({"status": "invalid_configuration", "config_index": index,
                           "error": "each multivariate_ols entry must be an object"})
            continue
        selector = config.get("table", config.get("source_file"))
        matches = [c for c in cleaned_tables if selector is not None and
                   selector in (c.get("name"), c.get("source_file"))]
        if selector is None and len(cleaned_tables) == 1:
            matches = list(cleaned_tables)
        if not matches:
            models.append({"status": "invalid_configuration", "config_index": index,
                           "outcome": config.get("outcome"), "requested_predictors": config.get("predictors"),
                           "error": ("table must identify a unique loaded table when multiple tables are present"
                                     if selector is None else "configured table was not found or was ambiguous")})
            continue
        for cleaned in matches:
            fit = multivariate_ols(cleaned, config.get("outcome"), config.get("predictors"),
                                   cv_folds=config.get("cv_folds", 5), cv_seed=config.get("cv_seed", 0),
                                   max_missing_rate=config.get("max_missing_rate", 0.2),
                                   solver=config.get("solver", "auto"))
            fit.update({"table": cleaned["name"], "source_file": cleaned["source_file"],
                        "config_index": index, "name": config.get("name") or "multivariate_ols_%d" % index})
            models.append(fit)
    return models


def snapshot_files(files, work_dir):
    snap = os.path.join(work_dir, "snapshots")
    os.makedirs(snap, exist_ok=True)
    for f in files:
        f["sha256"] = vk.sha256_file(f["path"])
    vk.write_json(os.path.join(snap, "input_manifest.json"), files)
    return files


def run_pipeline(input_dir, case_path, out_dir, work_dir, max_figures=3, no_figures=False, overrides=None):
    os.makedirs(out_dir, exist_ok=True)
    os.makedirs(work_dir, exist_ok=True)
    os.makedirs(os.path.join(out_dir, "tables"), exist_ok=True)
    warnings = []
    case = vk.read_json(case_path) if case_path and os.path.exists(case_path) else {}
    files = discover_inputs(input_dir)
    snapshot_files(files, work_dir)
    tables = load_tables([f for f in files if f["kind"] in ("table", "db")])
    table_summaries, cleaned_tables = [], []
    for t in tables:
        if t.get("error"):
            table_summaries.append({"name": t["name"], "source_file": t["source_file"], "columns": [],
                                    "row_counts": {"raw": 0, "after_empty_drop": 0, "after_dedup": 0, "duplicates_removed": 0},
                                    "cleaning_log": [{"rule": "load_error", "error": t["error"]}],
                                    "missingness": [], "outlier_flags": [], "error": t["error"]})
            warnings.append("表 %s 读取失败：%s" % (t["name"], t["error"]))
            continue
        c = clean_table(t)
        # keep dtype info per column
        prof = [column_profile(c["rows"], col) for col in c["columns"]]
        c["profiles"] = prof
        c["name"] = t["name"]
        c["source_file"] = t["source_file"]
        cleaned_tables.append(c)
        table_summaries.append({k: c[k] for k in ("name", "source_file", "columns", "row_counts", "cleaning_log",
                                                  "missingness", "outlier_flagged_total", "coercion_issues", "profiles",
                                                  "header_present", "header_inference", "reader") if c.get(k) is not None})
        # persist cleaned table
        safe = re.sub(r"[^A-Za-z0-9_\-]+", "_", t["name"])[:60] or "table"
        p = os.path.join(out_dir, "tables", "cleaned_%s.csv" % safe)
        with open(p, "w", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=c["columns"])
            w.writeheader()
            for r in c["rows"]:
                w.writerow({k: ("" if r.get(k) is None else r.get(k)) for k in c["columns"]})
        c["cleaned_csv"] = os.path.relpath(p, out_dir).replace("\\", "/")

    desc_all, tests_all, corr_all, regs_all, figs = [], [], [], [], []
    for c in cleaned_tables:
        desc = describe(c)
        tests = group_tests(c)
        corr = correlation_pairs(c)
        regs = regressions(c, corr)
        provenance = {"table": c["name"], "source_file": c["source_file"]}
        for collection in (desc, tests, corr, regs):
            for row in collection:
                row.update(provenance)
        desc_all.extend(desc)
        tests_all.extend(tests)
        corr_all.extend(corr)
        regs_all.extend(regs)
        remaining_figures = max_figures - len(figs)
        if not no_figures and remaining_figures > 0:
            prefix = "" if len(cleaned_tables) == 1 else re.sub(r"[^A-Za-z0-9_\-]+", "_", c["name"])[:45] + "__"
            local_figs = make_figures(c, desc, tests, corr, out_dir, remaining_figures, prefix)
            for figure in local_figs:
                figure.update(provenance)
            figs.extend(local_figs)
    multi_regs_all = configured_multivariate_ols(cleaned_tables, case)
    for model in multi_regs_all:
        if model.get("status") != "ok":
            warnings.append("多变量 OLS %s 未完整执行：%s（%s）" % (
                model.get("name", model.get("config_index")), model.get("status"), model.get("error", "inspect exclusions")))
        elif (model.get("cross_validation") or {}).get("status") != "ok":
            warnings.append("多变量 OLS %s 的 CV 状态为 %s；拟合与 CV 分开报告。" % (
                model.get("name"), (model.get("cross_validation") or {}).get("status")))
    if not figs:
        warnings.append("未生成图表（无可计算图形、数据不合适、已禁用绘图或 matplotlib 不可用）。")

    # write tables
    def write_rows(name, rows, cols):
        p = os.path.join(out_dir, "tables", name)
        with open(p, "w", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
            w.writeheader()
            for r in rows:
                w.writerow(r)
        return os.path.relpath(p, out_dir).replace("\\", "/")

    art = []
    if desc_all:
        art.append({"path": write_rows("descriptive.csv", desc_all, list(desc_all[0].keys())), "kind": "table"})
    if tests_all:
        art.append({"path": write_rows("group_tests.csv", tests_all, list(tests_all[0].keys())), "kind": "table"})
    if corr_all:
        art.append({"path": write_rows("correlations.csv", corr_all, list(corr_all[0].keys())), "kind": "table"})
    if regs_all:
        art.append({"path": write_rows("regressions.csv", regs_all, list(regs_all[0].keys())), "kind": "table"})
    if multi_regs_all:
        flat_multi = []
        for model in multi_regs_all:
            cv = model.get("cross_validation") or {}
            flat_multi.append({
                "name": model.get("name"), "table": model.get("table"), "source_file": model.get("source_file"),
                "outcome": model.get("outcome"), "predictors": json.dumps(model.get("predictors") or [], ensure_ascii=False),
                "requested_predictors": json.dumps(model.get("requested_predictors") or [], ensure_ascii=False),
                "excluded_predictors": json.dumps(model.get("excluded_predictors") or [], ensure_ascii=False),
                "status": model.get("status"), "error": model.get("error"), "n": model.get("n"), "p": model.get("p"),
                "r2": model.get("r2"), "adjusted_r2": model.get("adjusted_r2"), "rmse": model.get("rmse"),
                "df_residual": model.get("df_residual"), "coefficients_json": json.dumps(model.get("coefficients") or [], ensure_ascii=False),
                "standardized_coefficients_json": json.dumps(model.get("standardized_coefficients") or {}, ensure_ascii=False),
                "vif_json": json.dumps(model.get("vif") or {}, ensure_ascii=False),
                "residual_diagnostics_json": json.dumps(model.get("residual_diagnostics"), ensure_ascii=False),
                "cv_status": cv.get("status"), "cv_k": cv.get("k"), "cv_seed": cv.get("seed"),
                "cv_r2": cv.get("r2"), "cv_rmse": cv.get("rmse"),
                "cv_mean_fold_r2": cv.get("mean_fold_r2"), "cv_mean_fold_rmse": cv.get("mean_fold_rmse"),
                "solver": model.get("solver"), "complete_case_excluded_rows": (model.get("complete_case_exclusion") or {}).get("rows_excluded"),
                "source_rows_1based": json.dumps(model.get("source_rows_1based") or [])})
        multi_columns = ["name", "table", "source_file", "outcome", "predictors", "requested_predictors",
                         "excluded_predictors", "status", "error", "n", "p", "r2", "adjusted_r2", "rmse",
                         "df_residual", "coefficients_json", "standardized_coefficients_json", "vif_json",
                         "residual_diagnostics_json", "cv_status", "cv_k", "cv_seed", "cv_r2", "cv_rmse",
                         "cv_mean_fold_r2", "cv_mean_fold_rmse", "solver", "complete_case_excluded_rows", "source_rows_1based"]
        art.append({"path": write_rows("multivariate_regressions.csv", flat_multi, multi_columns), "kind": "table"})
    for f in figs:
        for k in ("png", "svg"):
            if f.get(k):
                art.append({"path": f[k], "kind": "figure"})
    for c in cleaned_tables:
        art.append({"path": c["cleaned_csv"], "kind": "cleaned_table"})

    report_md = build_report(case, files, table_summaries, desc_all, tests_all, corr_all, regs_all, figs, warnings,
                             multi_regs=multi_regs_all)
    rp = os.path.join(out_dir, "report.md")
    with open(rp, "w", encoding="utf-8") as fh:
        fh.write(report_md)
    art.append({"path": "report.md", "kind": "report"})

    status = "success" if cleaned_tables and any(c["rows"] for c in cleaned_tables) else (
        "partial" if files else "failed")
    if not cleaned_tables:
        warnings.append("输入目录中未发现可解析的表格/数据库文件。")
    if any(c.get("error") for c in tables):
        status = "partial" if cleaned_tables else "failed"

    sources = [{"file": f["rel"], "locator": os.path.join("input", f["rel"]).replace("\\", "/"),
                "sha256": f.get("sha256"), "bytes": f["size"]} for f in files if f["kind"] in ("table", "db", "doc")]
    results = {
        "case_meta": {k: case.get(k) for k in ("title", "case_id", "name") if isinstance(case, dict) and k in case},
        "tables": table_summaries,
        "descriptive_statistics": desc_all,
        "group_tests": tests_all,
        "correlations": corr_all,
        "regressions": regs_all,
        "multivariate_regressions": multi_regs_all,
        "figures": figs,
        "row_counts": {c["name"]: c["row_counts"] for c in cleaned_tables},
        "warnings": warnings,
    }
    result = vk.build_result(
        case, status, results,
        sources=sources,
        uncertainty=warnings + ["统计检验假设（正态性/方差齐性）未做正态性检验；小样本结论需谨慎。"],
        change_records=[
            {"time": vk.now_iso(), "action": "discover", "detail": "%d files, %d tables" % (len(files), len(cleaned_tables))},
            {"time": vk.now_iso(), "action": "clean", "detail": "empty-row drop, exact dedup, IQR flagging (non-destructive)"},
            {"time": vk.now_iso(), "action": "analyze", "detail": "descriptive, Welch/ANOVA, Pearson/Spearman, OLS, Holm"},
            {"time": vk.now_iso(), "action": "render", "detail": "report.md and figures from same metrics dict"},
        ],
        artifacts=art,
        contract_overrides=overrides,
    )
    # attach report path inside results too
    result["results"]["report_path"] = "report.md"
    unmapped = result.get("contract_coverage", {}).get("fields_unmapped") or []
    if result.get("status") == "success" and unmapped:
        result["status"] = "partial"
        result["uncertainty"].append(
            "Contract fields remain unmapped (%s); supply evidence-based overrides or retain partial status." %
            ", ".join(unmapped))
    vk.write_json(os.path.join(out_dir, "result.json"), result)
    return result


# ----------------------------------------------------------------------------- self-test
def _self_test():
    import random
    random.seed(7)
    tmp = vk.selftest_dir("analyze_selftest_")
    inp = os.path.join(tmp, "input")
    os.makedirs(inp)
    # synthetic dataset: 2 groups with true difference, duplicates, missing, an outlier
    rows = ["id,group,x,y,note"]
    for i in range(1, 61):
        g = "A" if i % 2 == 0 else "B"
        x = random.gauss(10, 2)
        y = 2.5 * x + random.gauss(0, 2) + (4 if g == "A" else 0)
        if i in (5, 17):
            xs = ""
        elif i == 23:
            xs = "NA"  # explicit missing sentinel must be counted, not treated as a category
        else:
            xs = "%.4f" % x
        rows.append('%d,%s,%s,%.4f,%s' % (i, g, xs, y, "ok"))
    rows.append("61,A,10.0000,25.0000,dup")
    rows.append(rows[-1])  # exact duplicate
    rows.append("62,B,45.0,80.0,outlier")
    with open(os.path.join(inp, "demo.csv"), "w", encoding="utf-8") as f:
        f.write("\n".join(rows) + "\n")
    with open(os.path.join(inp, "task.md"), "w", encoding="utf-8") as f:
        f.write("Synthetic demo task (not a formal case).\n")
    case = {"case_id": "selftest-001", "title": "selftest",
            "output_contract": {"fields": {"summary": {"type": "string"}, "n_rows": {"type": "integer"},
                                           "group_tests": {"type": "array"}}}}
    case_path = os.path.join(inp, "case.json")
    vk.write_json(case_path, case)
    out, work = os.path.join(tmp, "out"), os.path.join(tmp, "work")
    res = run_pipeline(inp, case_path, out, work, max_figures=2)
    assert res["status"] in ("success", "partial"), res["status"]
    assert res["case_id"] == "selftest-001"
    ts = res["results"]["tables"][0]
    assert ts["row_counts"]["duplicates_removed"] == 1, ts["row_counts"]
    assert ts["row_counts"]["after_dedup"] == 62, ts["row_counts"]
    assert res["results"]["group_tests"], "expected group tests"
    assert any(t["outcome"] == "y" and t["group_var"] == "group" for t in res["results"]["group_tests"])
    assert os.path.exists(os.path.join(out, "report.md"))
    assert os.path.exists(os.path.join(out, "result.json"))
    # contract mapped: n_rows is not a results key? row_counts is; group_tests and summary mapping check
    rep = vk.verify_result(case_path, os.path.join(out, "result.json"), out)
    assert rep["ok"], rep
    assert next(m["missing"] for m in ts["missingness"] if m["column"] == "x") == 3

    # Regression edges: headerless UCI-like CSV, blank-row accounting and exact OLS.
    edge_csv = os.path.join(tmp, "headerless.csv")
    with open(edge_csv, "w", encoding="utf-8") as f:
        f.write("1,2\n3,4\n\n5,6\n")
    edge = load_csv_like(edge_csv)
    assert edge["header_present"] is False and edge["columns"] == ["column_1", "column_2"]
    assert edge["raw_row_count"] == 4  # includes the interior blank row
    edge_clean = clean_table(edge)
    assert edge_clean["row_counts"]["after_empty_drop"] == 3
    assert edge_clean["cleaning_log"][0]["rule"] == "infer_headerless_table"
    # Mixed numeric + class-label first row (Iris-like) is data, not a header.
    iris_csv = os.path.join(tmp, "iris_like_headerless.csv")
    with open(iris_csv, "w", encoding="utf-8") as f:
        f.write("5.1,3.5,1.4,0.2,Iris-setosa\n4.9,3.0,1.4,0.2,Iris-setosa\n6.2,3.4,5.4,2.3,Iris-virginica\n")
    iris_like = load_csv_like(iris_csv)
    assert iris_like["header_present"] is False and iris_like["raw_row_count"] == 3
    assert iris_like["rows"][0]["column_5"] == "Iris-setosa"
    # The same values with an explicit header must still consume exactly one header row.
    headed_csv = os.path.join(tmp, "iris_like_headed.csv")
    with open(headed_csv, "w", encoding="utf-8") as f:
        f.write("sepal_length,sepal_width,petal_length,petal_width,class\n5.1,3.5,1.4,0.2,Iris-setosa\n4.9,3.0,1.4,0.2,Iris-setosa\n")
    headed = load_csv_like(headed_csv)
    assert headed["header_present"] is True and headed["raw_row_count"] == 2
    exact_fit = ols([1, 2, 3], [3, 5, 7])
    assert exact_fit["slope_se"] == 0.0 and exact_fit["p_value"] == 0.0
    assert p_f(0.0, 2, 10) == 1.0
    assert parse_number("inf") is None and is_missing("NaN")

    # Constant columns must not cause empty-list indexing in figure selection.
    constant = clean_table({"columns": ["group", "x", "y"], "rows": [
        {"group": "A", "x": "1", "y": "1"}, {"group": "A", "x": "1", "y": "1"},
        {"group": "B", "x": "1", "y": "1"}, {"group": "B", "x": "1", "y": "1"}]})
    constant_figs = make_figures(constant, describe(constant), group_tests(constant),
                                 correlation_pairs(constant), os.path.join(tmp, "constant_out"), 3)
    assert not any(f["chart"] in ("bar", "bar(fallback-svg)", "scatter") for f in constant_figs)

    # Minimal XLSX with shared strings exercises the no-openpyxl ZIP/XML reader.
    xlsx_path = os.path.join(tmp, "minimal.xlsx")
    with zipfile.ZipFile(xlsx_path, "w") as archive:
        archive.writestr("xl/workbook.xml", '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Data" sheetId="1" r:id="rId1"/></sheets></workbook>')
        archive.writestr("xl/_rels/workbook.xml.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>')
        archive.writestr("xl/sharedStrings.xml", '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><si><t>A</t></si><si><t>B</t></si></sst>')
        archive.writestr("xl/worksheets/sheet1.xml", '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>group</t></is></c><c r="B1" t="inlineStr"><is><t>x</t></is></c></row><row r="2"><c r="A2" t="s"><v>0</v></c><c r="B2"><v>1</v></c></row><row r="3"><c r="A3" t="s"><v>1</v></c><c r="B3"><v>2</v></c></row></sheetData></worksheet>')
    xlsx_tables = _load_xlsx_stdlib(xlsx_path)
    assert xlsx_tables[0]["columns"] == ["group", "x"]
    assert xlsx_tables[0]["rows"] == [{"group": "A", "x": "1"}, {"group": "B", "x": "2"}]

    # Explicit multivariate OLS: exact coefficients, collinearity exclusion, VIF and seeded CV.
    multi_rows = []
    for i in range(36):
        x1, x2 = float(i % 6), float((i * 2) % 7)
        multi_rows.append({"x1": x1, "x2": x2, "x_copy": 2 * x1, "constant": 1,
                           "y": 1.0 + 2.0 * x1 + 3.0 * x2})
    multi_clean = {"columns": ["y", "x1", "x2", "x_copy", "constant"], "rows": multi_rows}
    multi_fit = multivariate_ols(multi_clean, "y", ["x1", "x2", "x_copy", "constant"],
                                 cv_folds=6, cv_seed=13, solver="stdlib")
    assert multi_fit["status"] == "ok" and multi_fit["predictors"] == ["x1", "x2"]
    assert [row["reason"] for row in multi_fit["excluded_predictors"]] == ["constant_on_complete_cases", "collinear_with_earlier_predictors"]
    estimates = {row["term"]: row["estimate"] for row in multi_fit["coefficients"]}
    assert abs(estimates["(Intercept)"] - 1.0) < 1e-10
    assert abs(estimates["x1"] - 2.0) < 1e-10 and abs(estimates["x2"] - 3.0) < 1e-10
    assert abs(multi_fit["r2"] - 1.0) < 1e-12 and multi_fit["cross_validation"]["rmse"] < 1e-10
    assert all(value is not None and value >= 1.0 for value in multi_fit["vif"].values())

    # Large-offset red team: both numerical backends fit in scaled coordinates.
    offset_clean = {"columns": ["y", "x"], "rows": [
        {"x": 1e8 + i, "y": 1 + 3 * i + 0.1 * (i % 2)} for i in range(10)]}
    offset_solvers = ["stdlib"]
    try:
        import numpy  # type: ignore  # noqa: F401
        offset_solvers.append("numpy")
    except Exception:
        pass
    for offset_solver in offset_solvers:
        offset_fit = multivariate_ols(offset_clean, "y", ["x"], cv_folds=0, solver=offset_solver)
        offset_estimates = {row["term"]: row["estimate"] for row in offset_fit["coefficients"]}
        assert offset_fit["status"] == "ok"
        assert abs(offset_estimates["x"] - 3.003030303030303) < 1e-10
        assert abs(offset_fit["r2"] - 0.9999674171913008) < 1e-12

    # verify script self-test is also exercised
    vk._self_test()
    print("SELF-TEST PASSED")
    print("  tmp:", tmp)
    print("  status:", res["status"], "| tests:", len(res["results"]["group_tests"]),
          "| corr:", len(res["results"]["correlations"]), "| figs:", len(res["results"]["figures"]))
    print("  contract coverage:", json.dumps(res["contract_coverage"], ensure_ascii=False))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="Multistep scientific data analysis pipeline (Skill resource)")
    ap.add_argument("--input", default="/input", help="input directory (case.json, task.md, data files)")
    ap.add_argument("--case", default="/input/case.json", help="path to case.json")
    ap.add_argument("--out", default="/app/output", help="output directory (result.json, report.md, tables/, figures/)")
    ap.add_argument("--work", default="/app/work", help="work directory (snapshots, logs)")
    ap.add_argument("--max-figures", type=int, default=3, help="max figures to generate (default 3)")
    ap.add_argument("--no-figures", action="store_true", help="skip figure generation")
    ap.add_argument("--overrides", help="optional JSON file mapping output_contract field names to agent-authored values (e.g. summary)")
    ap.add_argument("--self-test", action="store_true", help="run on a synthetic dataset and exit")
    args = ap.parse_args(argv)
    if args.self_test:
        return _self_test()
    try:
        overrides = vk.read_json(args.overrides) if args.overrides else None
        res = run_pipeline(args.input, args.case, args.out, args.work, max_figures=args.max_figures,
                           no_figures=args.no_figures, overrides=overrides)
    except Exception as e:
        tb = traceback.format_exc()
        os.makedirs(args.out, exist_ok=True)
        case = {}
        try:
            case = vk.read_json(args.case)
        except Exception:
            pass
        result = vk.build_result(case, "failed", {"error": str(e), "traceback": tb},
                                 uncertainty=["pipeline exception; see results.traceback"],
                                 change_records=[{"time": vk.now_iso(), "action": "exception", "detail": str(e)}])
        vk.write_json(os.path.join(args.out, "result.json"), result)
        print("FAILED:", e, file=sys.stderr)
        return 2
    print(json.dumps({"status": res["status"], "case_id": res["case_id"],
                      "contract_coverage": res["contract_coverage"],
                      "tables": list(res["results"]["row_counts"].keys()),
                      "group_tests": len(res["results"]["group_tests"]),
                      "correlations": len(res["results"]["correlations"]),
                      "multivariate_regressions": len(res["results"].get("multivariate_regressions", [])),
                      "figures": [f["figure"] for f in res["results"]["figures"]]}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
