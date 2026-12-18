#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Scientific data figure generation, source-preserving SVG edit, and audit
(Skill resource for challenge-9562cc8d).

Commands
  inspect  --input DIR
  plot     --data CSV --spec spec.json --out DIR [--formats svg,png,pdf]
  edit-svg --svg IN --ops ops.json --out OUT [--preview-dir DIR]
  export   --svg IN --out DIR [--formats pdf,png]
  validate --manifest FILE [--data CSV] [--svg FILE]
  --self-test

Design principles
  * every plotted element is traceable to a source file + 1-based row + column (manifest)
  * editable SVG keeps text as <text> (matplotlib svg.fonttype='none'), PDF embeds TrueType
  * audit re-reads the CSV and checks manifest values, legend/series consistency, axis labels/unit
  * edits are applied in place to the original SVG DOM (no flattening); every change is logged
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import math
import os
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import verify_contract as vk  # noqa: E402

SVG_NS = "http://www.w3.org/2000/svg"
ET.register_namespace("", SVG_NS)
ET.register_namespace("xlink", "http://www.w3.org/1999/xlink")

FONT_FALLBACK = ["DejaVu Sans", "Noto Sans CJK SC", "Noto Sans SC", "WenQuanYi Zen Hei",
                 "Microsoft YaHei", "SimHei", "Arial Unicode MS"]
PALETTE = ["#4C72B0", "#DD8452", "#55A868", "#C44E52", "#8172B3", "#937860", "#DA8BC3", "#8C8C8C"]


# ----------------------------------------------------------------------------- helpers
def read_csv_table(path):
    raw = open(path, "rb").read()
    text = None
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        text = raw.decode("utf-8", "replace")
    sample = "\n".join(text.splitlines()[:20])
    try:
        delim = csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
    except Exception:
        delim = ","
    raw_rows = list(csv.reader(io.StringIO(text), delimiter=delim, strict=True))
    # Keep physical 1-based line numbers even when blank lines are ignored as records.
    rows = [(i, r) for i, r in enumerate(raw_rows, start=1)
            if any(str(c).strip() != "" for c in r)]
    header = [str(h).strip() for h in rows[0][1]]
    data = []
    for i, r in rows[1:]:
        if len(r) < len(header):
            r = r + [""] * (len(header) - len(r))
        d = {header[j]: r[j] for j in range(len(header))}
        d["__row__"] = i
        data.append(d)
    return header, data


def to_float(x):
    try:
        value = float(str(x).strip().replace(",", ""))
        return value if math.isfinite(value) else None
    except Exception:
        return None


def list_inputs(input_dir):
    out = []
    for root, _dirs, names in os.walk(input_dir):
        for n in sorted(names):
            full = os.path.join(root, n)
            out.append({"rel": os.path.relpath(full, input_dir).replace("\\", "/"), "bytes": os.path.getsize(full),
                        "ext": os.path.splitext(n)[1].lower()})
    return out


# ----------------------------------------------------------------------------- inspect
def cmd_inspect(args):
    files = list_inputs(args.input)
    summary = {"input": args.input, "files": files, "tables": [], "svgs": [], "images": [], "pptx": [], "text": []}
    for f in files:
        full = os.path.join(args.input, f["rel"])
        try:
            if f["ext"] in (".csv", ".tsv"):
                h, d = read_csv_table(full)
                summary["tables"].append({"file": f["rel"], "columns": h, "n_rows": len(d),
                                          "numeric_columns": [c for c in h if sum(1 for r in d[:50] if to_float(r[c]) is not None) >= max(1, len(d[:50]) // 2)]})
            elif f["ext"] == ".svg":
                tree = ET.parse(full)
                root = tree.getroot()
                texts = [(t.text or "") for t in root.iter("{%s}text" % SVG_NS)]
                ids = [e.get("id") for e in root.iter() if e.get("id")]
                summary["svgs"].append({"file": f["rel"], "text_count": len(texts), "id_count": len(ids),
                                        "sample_text": texts[:15], "sample_ids": ids[:15]})
            elif f["ext"] in (".png", ".jpg", ".jpeg"):
                summary["images"].append({"file": f["rel"]})
            elif f["ext"] == ".pptx":
                summary["pptx"].append({"file": f["rel"]})
            elif f["ext"] in (".json", ".md", ".txt", ".yaml", ".yml"):
                summary["text"].append({"file": f["rel"]})
        except Exception as e:
            summary.setdefault("errors", []).append({"file": f["rel"], "error": str(e)})
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


# ----------------------------------------------------------------------------- plotting
def _aggregate_values(values, how="mean"):
    """Aggregate finite numeric values; never silently substitute mean for another method."""
    if not values:
        raise ValueError("cannot aggregate an empty value list")
    if how == "mean":
        return sum(values) / len(values)
    if how == "median":
        ordered = sorted(values)
        mid = len(ordered) // 2
        return ordered[mid] if len(ordered) % 2 else (ordered[mid - 1] + ordered[mid]) / 2.0
    if how == "sum":
        return sum(values)
    if how == "min":
        return min(values)
    if how == "max":
        return max(values)
    if how == "count":
        return len(values)
    raise ValueError("unsupported aggregate: %s (use mean, median, sum, min, max, or count)" % how)


def _log_axis_values(vals, scale, axis):
    """Convert source x values for a log axis, rejecting silently clipped coordinates."""
    raw = [v["x"] for v in vals]
    if scale == "linear":
        return raw
    converted = []
    for value in raw:
        number = to_float(value)
        if number is None or number <= 0:
            raise ValueError("%s log axis requires numeric values > 0; got %r" % (axis, value))
        converted.append(number)
    return converted


def _prepare_series(header, rows, y_spec):
    """Return list of series dicts: {name, values:[(x, value, row_no, col)]} for value-level charts."""
    series = []
    for ys in y_spec:
        if isinstance(ys, str):
            ys = {"column": ys}
        col = ys["column"]
        if col not in header:
            raise ValueError("column not found: %s (available: %s)" % (col, header))
        label = ys.get("label") or col
        unit = ys.get("unit")
        vals = []
        for r in rows:
            v = to_float(r.get(col))
            if v is None:
                continue
            vals.append({"x": r.get("__x__"), "value": v, "row": r["__row__"], "column": col})
        series.append({"name": label, "column": col, "unit": unit, "values": vals})
    return series


def cmd_plot(args):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except Exception as e:
        print(json.dumps({"error": "matplotlib unavailable: %s" % e, "status": "failed"}, ensure_ascii=False))
        return 3
    spec = vk.read_json(args.spec)
    header, rows = read_csv_table(args.data)
    chart = spec.get("chart", "bar").lower()
    style = spec.get("style") or {}
    font = style.get("font")
    plt.rcParams["svg.fonttype"] = "none"       # keep text editable
    plt.rcParams["pdf.fonttype"] = 42           # embed TrueType (editable-ish)
    plt.rcParams["ps.fonttype"] = 42
    fam = ([font] if font else []) + FONT_FALLBACK
    plt.rcParams["font.family"] = "sans-serif"
    plt.rcParams["font.sans-serif"] = fam
    plt.rcParams["axes.unicode_minus"] = False
    fs = style.get("font_size", 10)
    plt.rcParams.update({"font.size": fs, "axes.titlesize": fs + 2, "axes.labelsize": fs})
    palette = style.get("palette") or PALETTE
    figsize = style.get("figsize") or [6.4, 4.2]
    title = spec.get("title", "")
    xspec = spec.get("x")
    if isinstance(xspec, str):
        xcol, xlabel, xunit = xspec, xspec, ""
    elif isinstance(xspec, dict):
        xcol, xlabel, xunit = xspec.get("column"), xspec.get("label") or xspec.get("column"), xspec.get("unit", "")
    else:
        raise ValueError("spec.x is required (column name or {column,label,unit})")
    if xcol not in header:
        raise ValueError("x column not found: %s" % xcol)

    # build rows with x attached
    xrows = []
    for r in rows:
        rr = dict(r)
        rr["__x__"] = r.get(xcol)
        xrows.append(rr)

    yspec = spec.get("y") or []
    if isinstance(yspec, (str, dict)):
        yspec = [yspec]
    agg = str(spec.get("aggregate", "mean")).lower()
    err_kind = str(spec.get("error", "sd")).lower()
    _aggregate_values([1.0], agg)  # validate before creating any output
    if err_kind not in ("sd", "se", "none"):
        raise ValueError("unsupported error: %s (use sd, se, or none)" % err_kind)
    x_scale = str(spec.get("x_scale", spec.get("xscale", style.get("x_scale", style.get("xscale", "linear"))))).lower()
    y_scale = str(spec.get("y_scale", spec.get("yscale", style.get("y_scale", style.get("yscale", "linear"))))).lower()
    if x_scale not in ("linear", "log") or y_scale not in ("linear", "log"):
        raise ValueError("x_scale/y_scale must be linear or log")
    if x_scale != "linear" and chart not in ("line", "scatter"):
        raise ValueError("log x axis is supported for line/scatter; categorical bar/box/heatmap require linear x")
    if y_scale != "linear" and chart == "heatmap":
        raise ValueError("heatmap has no numeric y axis; use linear y_scale")
    design = {"title": title, "chart": chart, "x": {"column": xcol, "label": xlabel, "unit": xunit},
              "x_scale": x_scale, "y_scale": y_scale, "series": [], "elements": [],
              "source": {"file": os.path.basename(args.data)}, "warnings": []}
    out_dir = os.path.abspath(args.out)
    fig_dir = os.path.join(out_dir, "figures")
    os.makedirs(fig_dir, exist_ok=True)
    name = spec.get("name") or ("figure_" + chart)
    formats = [f.strip().lower() for f in (args.formats or spec.get("formats") or "svg,png,pdf").split(",") if f.strip()]
    style_used = {"font": fam[0], "font_size": fs, "figsize": figsize, "palette": palette[:max(1, len(yspec))]}

    fig, ax = plt.subplots(figsize=tuple(figsize))
    if chart in ("bar", "line", "scatter"):
        series = _prepare_series(header, xrows, yspec)
        # All bar series share one category order; offsets prevent same-x bars overlapping.
        bar_order = []
        if chart == "bar":
            for s in series:
                for v in s["values"]:
                    key = str(v["x"])
                    if key not in bar_order:
                        bar_order.append(key)
        bar_width = 0.8 / max(1, len(series))
        for i, s in enumerate(series):
            vals = s["values"]
            color = palette[i % len(palette)]
            manifest_count = 0
            if chart == "bar":
                groups = {}
                for v in vals:
                    groups.setdefault(str(v["x"]), []).append(v)
                keys = [key for key in bar_order if key in groups]
                positions = [bar_order.index(key) + (i - (len(series) - 1) / 2.0) * bar_width
                             for key in keys]
                aggregates, yerrs = [], []
                for key in keys:
                    g = groups[key]
                    ys = [v["value"] for v in g]
                    if err_kind in ("sd", "se") and len(ys) < 2:
                        raise ValueError("sample %s is undefined for n=1 at x=%s series=%s; use error='none' and report n=1" %
                                         (err_kind.upper(), key, s["name"]))
                    value = _aggregate_values(ys, agg)
                    if y_scale == "log" and value <= 0:
                        raise ValueError("y log axis cannot show aggregate %s at x=%s in series=%s" %
                                         (value, key, s["name"]))
                    aggregates.append(value)
                    sample_mean = sum(ys) / len(ys)
                    sdv = (sum((y - sample_mean) ** 2 for y in ys) / (len(ys) - 1)) ** 0.5 if len(ys) > 1 else 0.0
                    if err_kind == "se":
                        sdv = sdv / (len(ys) ** 0.5)
                    error = sdv if err_kind in ("sd", "se") else 0.0
                    if y_scale == "log" and err_kind in ("sd", "se") and value - error <= 0:
                        warning = "lower error bar is clipped on log y axis at x=%s series=%s" % (key, s["name"])
                        if warning not in design["warnings"]:
                            design["warnings"].append(warning)
                    yerrs.append(error)
                ax.bar(positions, aggregates, width=bar_width,
                       yerr=yerrs if err_kind in ("sd", "se") else None,
                       capsize=3 if err_kind in ("sd", "se") else 0, color=color,
                       edgecolor="#1f2937", linewidth=0.6, label=s["name"], alpha=0.92)
                for key, position, value, error in zip(keys, positions, aggregates, yerrs):
                    g = groups[key]
                    design["elements"].append({
                        "series": s["name"], "x": key, "value": value, "error": error,
                        "error_kind": err_kind if err_kind in ("sd", "se") else None,
                        "n": len(g), "values": [v["value"] for v in g],
                        "source_rows": [v["row"] for v in g], "plot_position": position,
                        "source": {"file": os.path.basename(args.data), "rows_1based": [v["row"] for v in g],
                                   "column": s["column"], "aggregate": agg},
                    })
            elif chart == "line":
                if y_scale == "log" and any(v["value"] <= 0 for v in vals):
                    raise ValueError("y log axis requires all line values > 0 (series=%s)" % s["name"])
                ax.plot(_log_axis_values(vals, x_scale, "x"), [v["value"] for v in vals], marker="o", markersize=4,
                        linewidth=1.6, color=color, label=s["name"])
                for v in vals:
                    if manifest_count < 2500:
                        design["elements"].append({"series": s["name"], "x": v["x"], "value": v["value"],
                                                   "source": {"file": os.path.basename(args.data),
                                                              "row_1based": v["row"], "column": v["column"]}})
                        manifest_count += 1
            else:
                if y_scale == "log" and any(v["value"] <= 0 for v in vals):
                    raise ValueError("y log axis requires all scatter values > 0 (series=%s)" % s["name"])
                ax.scatter(_log_axis_values(vals, x_scale, "x"), [v["value"] for v in vals], s=26, color=color,
                           label=s["name"], alpha=0.85, edgecolors="none")
                for v in vals:
                    if manifest_count < 2500:
                        design["elements"].append({"series": s["name"], "x": v["x"], "value": v["value"],
                                                   "source": {"file": os.path.basename(args.data),
                                                              "row_1based": v["row"], "column": v["column"]}})
                        manifest_count += 1
            design["series"].append({"name": s["name"], "column": s["column"], "unit": s.get("unit"),
                                     "n": len(vals)})
        if chart == "bar":
            ax.set_xticks(range(len(bar_order)))
            ax.set_xticklabels(bar_order)
            ax.set_xlim(-0.5, max(0.5, len(bar_order) - 0.5))
        if len(series) > 1:
            ax.legend(frameon=False)
        if style.get("grid", True) and chart != "bar":
            ax.grid(axis="y", alpha=0.25)
    elif chart == "box":
        # x is grouping column, y is numeric column list
        data, names = [], []
        for ys in yspec:
            if isinstance(ys, str):
                ys = {"column": ys}
            col = ys["column"]
            levels = []
            for r in rows:
                lv = str(r.get(xcol))
                if lv not in levels:
                    levels.append(lv)
            for lv in levels:
                vals = [to_float(r.get(col)) for r in rows if str(r.get(xcol)) == lv]
                vals = [v for v in vals if v is not None]
                if y_scale == "log" and any(v <= 0 for v in vals):
                    raise ValueError("y log axis requires all box values > 0 (column=%s, x=%s)" % (col, lv))
                if vals:
                    data.append(vals)
                    names.append("%s=%s" % (col, lv))
            design["series"].append({"name": ys.get("label") or col, "column": col, "n": sum(
                1 for r in rows if to_float(r.get(col)) is not None)})
            if len(design["elements"]) < 500:
                for r in rows:
                    v = to_float(r.get(col))
                    if v is not None:
                        design["elements"].append({"series": col, "x": r.get(xcol), "value": v,
                                                   "source": {"file": os.path.basename(args.data),
                                                              "row_1based": r["__row__"], "column": col}})
        box_kwargs = dict(showfliers=True, patch_artist=True,
                          boxprops=dict(facecolor="#4C72B0", alpha=0.5))
        try:
            ax.boxplot(data, tick_labels=names, **box_kwargs)  # matplotlib >= 3.9
        except TypeError:
            ax.boxplot(data, labels=names, **box_kwargs)       # older matplotlib
        ax.tick_params(axis="x", labelrotation=style.get("x_rotation", 30))
    elif chart == "heatmap":
        # x is one column, y is list of numeric columns -> matrix rows=x-categories, cols=y columns
        cols = [ys["column"] if isinstance(ys, dict) else ys for ys in yspec]
        levels = []
        for r in rows:
            lv = str(r.get(xcol))
            if lv not in levels:
                levels.append(lv)
        mat = []
        for lv in levels:
            srows = [r for r in rows if str(r.get(xcol)) == lv]
            line = []
            for c in cols:
                vals = [to_float(r.get(c)) for r in srows]
                vals = [v for v in vals if v is not None]
                line.append(sum(vals) / len(vals) if vals else None)
            mat.append(line)
        plot_mat = [[float("nan") if v is None else v for v in line] for line in mat]
        im = ax.imshow(plot_mat, aspect="auto", cmap=style.get("cmap", "viridis"))
        ax.set_xticks(range(len(cols)))
        ax.set_xticklabels(cols, rotation=style.get("x_rotation", 30), ha="right")
        ax.set_yticks(range(len(levels)))
        ax.set_yticklabels(levels)
        fig.colorbar(im, ax=ax, shrink=0.85)
        design["series"].append({"name": "heatmap", "columns": cols, "levels": levels})
        design["matrix"] = mat
    else:
        raise ValueError("unsupported chart: %s" % chart)

    explicit_ylabel = spec.get("y_label", spec.get("ylabel"))
    ylabel = "" if explicit_ylabel is None else str(explicit_ylabel)
    first_y = yspec[0] if yspec else ""
    if explicit_ylabel is None and isinstance(first_y, dict):
        ylabel = first_y.get("label") or first_y.get("column") or ""
        if first_y.get("unit"):
            ylabel = "%s (%s)" % (ylabel, first_y["unit"])
    elif explicit_ylabel is None and isinstance(first_y, str):
        ylabel = first_y
    xlab = xlabel + ((" (%s)" % xunit) if xunit else "")
    ax.set_xlabel(xlab)
    if ylabel and chart != "heatmap":
        ax.set_ylabel(ylabel)
    if title:
        ax.set_title(title)
    if chart in ("line", "scatter"):
        ax.set_xscale(x_scale)
    if chart != "heatmap":
        ax.set_yscale(y_scale)
    design["y_label"] = ylabel
    fig.tight_layout()

    written = {}
    for fmt in formats:
        p = os.path.join(fig_dir, "%s.%s" % (name, fmt))
        fig.savefig(p, format=fmt, dpi=style.get("dpi", 200), bbox_inches="tight",
                    facecolor=style.get("facecolor", "white"))
        written[fmt] = os.path.relpath(p, out_dir).replace("\\", "/")
    plt.close(fig)

    design.update({"name": name, "formats": written, "style": style_used, "generated_at": vk.now_iso()})
    manifest_path = os.path.join(fig_dir, "%s.manifest.json" % name)
    vk.write_json(manifest_path, design)

    # auto-audit right after plotting
    audit = validate_manifest(design, args.data, written.get("svg") and os.path.join(out_dir, written["svg"]),
                              artifact_root=out_dir)
    design["validation"] = audit
    vk.write_json(manifest_path, design)
    print(json.dumps({"manifest": os.path.relpath(manifest_path, out_dir).replace("\\", "/"),
                      "formats": written, "validation": audit}, ensure_ascii=False, indent=2))
    return 0 if audit["ok"] else 1


# ----------------------------------------------------------------------------- validation
def _svg_texts(svg_path):
    tree = ET.parse(svg_path)
    root = tree.getroot()
    texts = []
    for el in root.iter("{%s}text" % SVG_NS):
        s = "".join(el.itertext()).strip()
        if s:
            texts.append(s)
    return texts, root


def validate_manifest(manifest, data_path=None, svg_path=None, artifact_root=None):
    errors, warnings = [], []
    elements = manifest.get("elements") or []
    series = manifest.get("series") or []
    chart = manifest.get("chart")
    # 1. values vs source data
    if data_path:
        header, rows = read_csv_table(data_path)
        by_row = {r["__row__"]: r for r in rows}
        xcol = (manifest.get("x") or {}).get("column")
        mismatches = 0
        checked = 0

        def mismatch(message):
            nonlocal mismatches
            mismatches += 1
            if mismatches <= 10:
                errors.append(message)

        for e in elements:
            src = e.get("source") or {}
            col = src.get("column")
            if e.get("source_rows"):
                if col not in header:
                    mismatch("source column missing for element %s: %s" % (e.get("x"), col))
                    continue
                source_rows = list(e["source_rows"])
                missing = [r for r in source_rows if r not in by_row]
                if missing:
                    mismatch("source rows missing for element %s: %s" % (e.get("x"), missing))
                    continue
                checked += 1
                vals = [to_float(by_row[r].get(col)) for r in source_rows]
                if any(v is None for v in vals):
                    mismatch("non-numeric source value for element %s column %s" % (e.get("x"), col))
                    continue
                if xcol in header:
                    expected_rows = [r["__row__"] for r in rows
                                     if str(r.get(xcol)) == str(e.get("x")) and to_float(r.get(col)) is not None]
                    if source_rows != expected_rows:
                        mismatch("source group mismatch at x=%s column=%s: manifest=%s expected=%s" %
                                 (e.get("x"), col, source_rows, expected_rows))
                if "n" in e and e.get("n") != len(vals):
                    mismatch("n mismatch at x=%s: manifest=%s computed=%s" % (e.get("x"), e.get("n"), len(vals)))
                how = src.get("aggregate", "mean")
                try:
                    expected = _aggregate_values(vals, how)
                except ValueError as exc:
                    mismatch(str(exc))
                    continue
                if abs(expected - float(e.get("value", 0))) > 1e-6 * max(1.0, abs(expected)):
                    mismatch("aggregate mismatch at x=%s: manifest=%s data-%s=%s" %
                             (e.get("x"), e.get("value"), how, expected))
                sample_mean = sum(vals) / len(vals)
                if e.get("error_kind") in ("sd", "se"):
                    if len(vals) < 2:
                        mismatch("sample %s is undefined for n=1 at x=%s; manifest must not encode it as zero" %
                                 (e["error_kind"].upper(), e.get("x")))
                        continue
                    sdv = (sum((v - sample_mean) ** 2 for v in vals) / (len(vals) - 1)) ** 0.5
                    if e["error_kind"] == "se":
                        sdv = sdv / (len(vals) ** 0.5)
                    if abs(sdv - float(e.get("error", 0))) > 1e-6 * max(1.0, sdv):
                        mismatch("error-bar mismatch at x=%s: manifest=%s computed=%s" %
                                 (e.get("x"), e.get("error"), sdv))
                continue
            row = src.get("row_1based")
            if row is not None:
                if row not in by_row or col not in header:
                    mismatch("unmatched source reference at row %s col %s" % (row, col))
                    continue
                checked += 1
                v = to_float(by_row[row].get(col))
                if v is None or abs(v - float(e.get("value", 0))) > 1e-6 * max(1.0, abs(v)):
                    mismatch("value mismatch at row %s col %s: manifest=%s data=%s" % (row, col, e.get("value"), v))
                if xcol in header and e.get("x") is not None and str(by_row[row].get(xcol)) != str(e.get("x")):
                    mismatch("x mismatch at row %s: manifest=%s data=%s" % (row, e.get("x"), by_row[row].get(xcol)))

        # Heatmap cells are aggregates too, although they have no per-point elements.
        if chart == "heatmap" and series:
            cols = series[0].get("columns") or []
            levels = series[0].get("levels") or []
            matrix = manifest.get("matrix") or []
            for i, level in enumerate(levels):
                for j, col in enumerate(cols):
                    if col not in header:
                        mismatch("heatmap source column missing: %s" % col)
                        continue
                    vals = [to_float(r.get(col)) for r in rows if str(r.get(xcol)) == str(level)]
                    vals = [v for v in vals if v is not None]
                    checked += 1
                    try:
                        actual = matrix[i][j]
                    except (IndexError, TypeError):
                        actual = None
                    if not vals:
                        if actual is not None:
                            mismatch("heatmap missing-data cell must be null at level=%s column=%s: manifest=%s" %
                                     (level, col, actual))
                        continue
                    expected = sum(vals) / len(vals)
                    if actual is None or abs(expected - float(actual)) > 1e-6 * max(1.0, abs(expected)):
                        mismatch("heatmap mismatch at level=%s column=%s: manifest=%s computed=%s" %
                                 (level, col, actual, expected))
        if checked == 0 and (elements or chart == "heatmap"):
            warnings.append("no manifest element could be matched to data rows")
        audit_stats = {"elements_checked": checked, "mismatches": mismatches}
    else:
        audit_stats = {"elements_checked": 0, "mismatches": 0}

    # 2. Check text that each chart type actually renders (not a fictitious legend).
    if svg_path and os.path.exists(svg_path):
        texts, root = _svg_texts(svg_path)
        if not texts:
            errors.append("SVG contains no <text> elements (text may have been converted to paths)")

        def require_text(value, role):
            if value and value not in texts:
                errors.append("%s missing from SVG text: %s" % (role, value))

        if chart in ("bar", "line", "scatter"):
            if len(series) > 1:
                for s in series:
                    require_text(s.get("name"), "series legend label")
            elif len(series) == 1:
                s = series[0]
                ylabel = manifest.get("y_label")
                if ylabel is None:
                    ylabel = s.get("name") or ""
                    if s.get("unit"):
                        ylabel += " (%s)" % s["unit"]
                require_text(ylabel, "y axis label")
        elif chart == "box":
            for s in series:
                col = s.get("column")
                if col and not any(t == col or t.startswith(col + "=") for t in texts):
                    errors.append("box column label missing from SVG text: %s" % col)
        elif chart == "heatmap" and series:
            for col in series[0].get("columns") or []:
                require_text(col, "heatmap column label")
        else:
            for s in series:
                require_text(s.get("name"), "series label")
        ax = manifest.get("x") or {}
        xl = ax.get("label") or ""
        if xl and ax.get("unit"):
            xl += " (%s)" % ax["unit"]
        require_text(xl, "x axis label")
        require_text(manifest.get("title"), "title")
        xml_txt = open(svg_path, "r", encoding="utf-8", errors="replace").read()
        if "font-family" not in xml_txt and "font:" not in xml_txt:
            warnings.append("no font-family attribute found in SVG")
        audit_stats["svg_text_count"] = len(texts)
        audit_stats["svg_texts_sample"] = texts[:10]
    elif svg_path:
        errors.append("SVG file missing: %s" % svg_path)

    # 3. Formats must be real non-empty files when their output root is known.
    for fmt, rel in (manifest.get("formats") or {}).items():
        if not rel:
            errors.append("format not produced: %s" % fmt)
            continue
        if not artifact_root:
            continue
        root_abs = os.path.abspath(artifact_root)
        full = os.path.abspath(os.path.join(root_abs, rel))
        if not (full == root_abs or full.startswith(root_abs + os.sep)):
            errors.append("format path outside output root: %s" % rel)
        elif not os.path.isfile(full) or os.path.getsize(full) == 0:
            errors.append("format file missing or empty: %s" % rel)
        else:
            with open(full, "rb") as fh:
                magic = fh.read(8)
            if fmt == "png" and not magic.startswith(b"\x89PNG\r\n\x1a\n"):
                errors.append("invalid PNG signature: %s" % rel)
            if fmt == "pdf" and not magic.startswith(b"%PDF-"):
                errors.append("invalid PDF signature: %s" % rel)
    for err in (manifest.get("last_export") or {}).get("errors", []):
        errors.append("last export incomplete: %s" % err)
    return {"ok": not errors, "errors": errors, "warnings": warnings, "stats": audit_stats}


def cmd_validate(args):
    manifest = vk.read_json(args.manifest)
    svg = args.svg
    if not svg and manifest.get("formats", {}).get("svg"):
        svg = os.path.join(os.path.dirname(os.path.abspath(args.manifest)), "..", manifest["formats"]["svg"])
        svg = os.path.normpath(svg)
    artifact_root = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(args.manifest)), ".."))
    rep = validate_manifest(manifest, args.data, svg, artifact_root=artifact_root)
    manifest["validation"] = rep
    manifest["validated_svg"] = os.path.abspath(svg) if svg else None
    vk.write_json(args.manifest, manifest)
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0 if rep["ok"] else 1


# ----------------------------------------------------------------------------- SVG edit / export
def _text_slots(text_el):
    """Return editable text/tail slots in itertext order, without dropping XML structure."""
    slots = []

    def visit(el):
        slots.append([el, "text", el.text or ""])
        for child in list(el):
            visit(child)
            slots.append([child, "tail", child.tail or ""])

    visit(text_el)
    return slots


def _replace_text_slots(text_el, replacements):
    """Apply (start, end, replacement) ranges while preserving every node and attribute.

    Unchanged characters stay in their original text/tspan slots.  A replacement is
    carried by the slot where it starts, even when the match spans multiple tspans.
    """
    slots = _text_slots(text_el)
    full = "".join(slot[2] for slot in slots)
    if not replacements:
        return full, full
    starts = []
    cursor = 0
    for slot in slots:
        starts.append(cursor)
        cursor += len(slot[2])
    output = ["" for _ in slots]

    def copy_original(start, end):
        for i, slot in enumerate(slots):
            slot_start = starts[i]
            slot_end = slot_start + len(slot[2])
            left, right = max(start, slot_start), min(end, slot_end)
            if left < right:
                output[i] += full[left - slot_start:right - slot_start]

    cursor = 0
    for start, end, replacement in replacements:
        copy_original(cursor, start)
        carrier = None
        for i, slot_start in enumerate(starts):
            if slot_start <= start < slot_start + len(slots[i][2]):
                carrier = i
                break
        if carrier is None:
            raise ValueError("cannot place replacement in empty text element")
        output[carrier] += replacement
        cursor = end
    copy_original(cursor, len(full))
    for slot, value in zip(slots, output):
        setattr(slot[0], slot[1], value)
    return full, "".join(output)


def _text_replacements(full, match, replacement, exact):
    if exact:
        return [(0, len(full), replacement)] if full == match else []
    if not match:
        raise ValueError("contains/all text replacement requires a non-empty match")
    spans = []
    start = 0
    while True:
        index = full.find(match, start)
        if index < 0:
            break
        spans.append((index, index + len(match), replacement))
        start = index + len(match)
    return spans


def _manifest_text_edit(manifest, match, replacement, exact):
    """Mirror a successful visible-text edit into all manifest text roles."""
    def edited(value):
        if not isinstance(value, str):
            return value
        if exact:
            return replacement if value == match else value
        return value.replace(match, replacement) if match else value

    manifest["title"] = edited(manifest.get("title"))
    manifest["y_label"] = edited(manifest.get("y_label"))
    x = manifest.get("x") or {}
    if isinstance(x, dict):
        old_display = str(x.get("label") or "") + ((" (%s)" % x.get("unit")) if x.get("unit") else "")
        new_display = edited(old_display)
        if new_display != old_display:
            x["label"], x["unit"] = new_display, ""
        else:
            x["label"] = edited(x.get("label"))
    for s in manifest.get("series") or []:
        if isinstance(s, dict):
            s["name"] = edited(s.get("name"))


def _find_by_id(root, eid):
    for el in root.iter():
        if el.get("id") == eid:
            return el
    return None


def cmd_edit_svg(args):
    tree = ET.parse(args.svg)
    root = tree.getroot()
    ops = vk.read_json(args.ops)
    if isinstance(ops, dict):
        ops = ops.get("ops") or ops.get("operations") or []
    changes = []
    text_els = list(root.iter("{%s}text" % SVG_NS))
    for i, op in enumerate(ops):
        kind = (op.get("op") or "").lower()
        rec = {"op": kind, "index": i}
        if kind == "set_text":
            match, repl = op.get("match", ""), op.get("replace", "")
            mode = op.get("mode", "exact")
            if mode not in ("exact", "contains"):
                raise ValueError("set_text mode must be exact or contains")
            n = 0
            instances = []
            for t in text_els:
                full = "".join(t.itertext())
                replacements = _text_replacements(full, match, repl, mode == "exact")
                if replacements:
                    old, new = _replace_text_slots(t, replacements)
                    instances.append({"old": old, "new": new})
                    n += 1
            rec.update({"match": match, "replace": repl, "mode": mode, "applied": n,
                        "instances": instances})
            if n == 0:
                rec["warning"] = "no text element matched"
        elif kind == "set_attr":
            target = op.get("id")
            el = _find_by_id(root, target) if target else None
            if el is None:
                rec["applied"] = 0
                rec["warning"] = "id not found: %s" % target
            else:
                attr = op.get("attr") or "fill"
                old = el.get(attr)
                el.set(attr, str(op.get("value")))
                rec.update({"id": target, "attr": attr, "old": old, "new": op.get("value"), "applied": 1})
        elif kind == "set_style":
            target = op.get("id")
            el = _find_by_id(root, target) if target else None
            if el is None:
                rec["applied"] = 0
                rec["warning"] = "id not found: %s" % target
            else:
                old = el.get("style") or ""
                parts = {}
                for kv in old.split(";"):
                    if ":" in kv:
                        k, v = kv.split(":", 1)
                        parts[k.strip()] = v.strip()
                for k, v in (op.get("style") or {}).items():
                    parts[k] = str(v)
                new = ";".join("%s:%s" % (k, v) for k, v in parts.items() if v != "")
                el.set("style", new)
                rec.update({"id": target, "old": old, "new": new, "applied": 1})
        elif kind == "remove":
            target = op.get("id")
            el = _find_by_id(root, target) if target else None
            if el is None:
                rec["applied"] = 0
                rec["warning"] = "id not found: %s" % target
            else:
                parent = {c: p for p in root.iter() for c in p}.get(el)
                if parent is not None:
                    parent.remove(el)
                    text_els = list(root.iter("{%s}text" % SVG_NS))
                    rec.update({"id": target, "applied": 1})
                else:
                    rec["applied"] = 0
        elif kind == "replace_text_all":
            old, new = op.get("from", ""), op.get("to", "")
            n = 0
            instances = []
            for t in text_els:
                full = "".join(t.itertext())
                replacements = _text_replacements(full, old, new, False)
                if replacements:
                    before, after = _replace_text_slots(t, replacements)
                    instances.append({"old": before, "new": after})
                    n += 1
            rec.update({"from": old, "to": new, "applied": n, "instances": instances})
            if n == 0:
                rec["warning"] = "no text element matched"
        else:
            rec["warning"] = "unknown op ignored"
        changes.append(rec)
    out = args.out or os.path.splitext(args.svg)[0] + ".edited.svg"
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    tree.write(out, encoding="utf-8", xml_declaration=True)
    # structural check
    count_after = len(list(ET.parse(out).getroot().iter("{%s}text" % SVG_NS)))
    result = {"src": args.svg, "out": out, "text_elements_after": count_after, "changes": changes,
              "applied_total": sum(c.get("applied", 0) for c in changes),
              "failed_ops": sum(1 for c in changes if c.get("applied", 0) == 0)}
    # optional: keep manifest title / x label in sync when those texts were edited
    if getattr(args, "manifest", None) and os.path.exists(args.manifest):
        man = vk.read_json(args.manifest)
        hist = man.setdefault("edit_history", [])
        for c in changes:
            if c.get("op") == "set_text" and c.get("applied"):
                _manifest_text_edit(man, c.get("match", ""), c.get("replace", ""),
                                    c.get("mode", "exact") == "exact")
            if c.get("op") == "replace_text_all" and c.get("applied"):
                _manifest_text_edit(man, c.get("from", ""), c.get("to", ""), False)
        hist.append({"time": vk.now_iso(), "edit_svg": out, "changes": changes})
        man["edited_svg"] = out
        artifact_root = os.path.dirname(os.path.dirname(os.path.abspath(args.manifest)))
        formats = man.setdefault("formats", {})
        formats["svg"] = os.path.relpath(os.path.abspath(out), artifact_root).replace("\\", "/")
        for fmt in ("png", "pdf"):
            if fmt in formats:
                formats[fmt] = None  # old exports predate the edit and must not be delivered as current
        man["validation"] = {
            "ok": False,
            "errors": ["validation is stale after SVG edit; export the edited SVG and rerun validate"],
            "warnings": [], "stale_after_edit": True,
        }
        man["validated_svg"] = None
        vk.write_json(args.manifest, man)
        result["manifest_synced"] = args.manifest
    # optional preview
    if args.preview_dir:
        result["preview"] = render_svg_preview(out, args.preview_dir)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["applied_total"] > 0 else 1


def render_svg_preview(svg_path, out_dir, fmt="png"):
    """Render a real PNG/PDF with cairosvg / rsvg-convert / inkscape / magick."""
    if fmt not in ("png", "pdf"):
        raise ValueError("SVG export format must be png or pdf")
    os.makedirs(out_dir, exist_ok=True)
    base = os.path.splitext(os.path.basename(svg_path))[0]
    out_path = os.path.join(out_dir, base + "." + fmt)
    tries = []
    try:
        import cairosvg  # type: ignore
        if fmt == "pdf":
            cairosvg.svg2pdf(url=svg_path, write_to=out_path)
        else:
            cairosvg.svg2png(url=svg_path, write_to=out_path)
        if os.path.isfile(out_path) and os.path.getsize(out_path) > 0:
            return {"ok": True, "tool": "cairosvg", "path": out_path}
    except Exception as e:
        tries.append("cairosvg: %s" % e)
    for cmd in (["rsvg-convert", "-f", fmt, "-o", out_path, svg_path],
                ["inkscape", svg_path, "--export-type=" + fmt, "--export-filename=" + out_path],
                ["magick", svg_path, out_path]):
        exe = shutil.which(cmd[0])
        if not exe:
            tries.append("%s: not found" % cmd[0])
            continue
        try:
            subprocess.run(cmd, check=True, capture_output=True, timeout=60)
            if os.path.isfile(out_path) and os.path.getsize(out_path) > 0:
                return {"ok": True, "tool": cmd[0], "path": out_path}
        except Exception as e:
            tries.append("%s: %s" % (cmd[0], e))
    return {"ok": False, "path": None, "tries": tries,
            "note": "no SVG renderer available; SVG itself is delivered and remains editable"}


def cmd_export(args):
    formats = [f.strip().lower() for f in args.formats.split(",") if f.strip()]
    out_dir = os.path.abspath(args.out)
    os.makedirs(out_dir, exist_ok=True)
    res = {"src": args.svg, "outputs": {}, "errors": []}
    for fmt in formats:
        if fmt == "svg":
            dst = os.path.join(out_dir, os.path.basename(args.svg))
            if os.path.abspath(args.svg) != os.path.abspath(dst):
                shutil.copyfile(args.svg, dst)
            res["outputs"]["svg"] = dst
            continue
        if fmt not in ("png", "pdf"):
            res["errors"].append("unsupported export format: %s" % fmt)
            continue
        p = render_svg_preview(args.svg, out_dir, fmt=fmt)
        if p.get("ok"):
            res["outputs"][fmt] = p["path"]
        else:
            res["errors"].append("export %s failed: %s" % (fmt, p.get("tries") or p.get("note")))
    if getattr(args, "manifest", None):
        man = vk.read_json(args.manifest)
        artifact_root = os.path.dirname(os.path.dirname(os.path.abspath(args.manifest)))
        formats = man.setdefault("formats", {})
        for fmt, path in res["outputs"].items():
            formats[fmt] = os.path.relpath(os.path.abspath(path), artifact_root).replace("\\", "/")
        for fmt in [f.strip().lower() for f in args.formats.split(",") if f.strip()]:
            if fmt not in res["outputs"]:
                formats[fmt] = None
        man["last_export"] = {"src": os.path.abspath(args.svg), "outputs": res["outputs"], "errors": res["errors"]}
        man["validation"] = {
            "ok": False, "errors": ["export paths changed; rerun validate on the edited SVG"],
            "warnings": [], "stale_after_export": True,
        }
        man["validated_svg"] = None
        vk.write_json(args.manifest, man)
        res["manifest_synced"] = args.manifest
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if not res["errors"] else 2


# ----------------------------------------------------------------------------- self-test
def _self_test():
    tmp = vk.selftest_dir("figtool_selftest_")
    csv_path = os.path.join(tmp, "demo.csv")
    with open(csv_path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["group", "value", "value2", "time"])
        for g, base in (("Control", 12.0), ("Low dose", 15.5), ("High dose", 20.2)):
            for i in range(4):
                w.writerow([g, round(base + i * 0.4, 2), round(2 * base + i * 0.8, 2), i + 1])

    def run_plot(spec):
        sp = os.path.join(tmp, spec["name"] + ".spec.json")
        vk.write_json(sp, spec)
        out = os.path.join(tmp, spec["name"] + ".out")
        rc = cmd_plot(argparse.Namespace(data=csv_path, spec=sp, out=out, formats=None))
        assert rc == 0, (spec["name"], rc)
        path = os.path.join(out, "figures", spec["name"] + ".manifest.json")
        return out, path, vk.read_json(path)

    out, manifest_path, man = run_plot({
        "name": "demo_bar", "chart": "bar", "title": "Demo: response by group",
        "x": {"column": "group", "label": "Group"},
        "y": [{"column": "value", "label": "Response", "unit": "a.u."}],
        "formats": "svg,png,pdf", "style": {"font_size": 10}})
    assert man["validation"]["ok"], man["validation"]
    assert len(man["elements"]) == 3, len(man["elements"])
    g0 = man["elements"][0]
    assert g0["n"] == 4 and len(g0["source_rows"]) == 4, g0
    svg = os.path.join(out, "figures", "demo_bar.svg")
    assert os.path.getsize(svg) > 500

    # Edit text and synchronize its manifest roles.
    ops = [{"op": "set_text", "match": "Demo: response by group", "replace": "Demo: edited title"},
           {"op": "replace_text_all", "from": "Response (a.u.)", "to": "Response (AU)"}]
    op_path = os.path.join(tmp, "ops.json")
    vk.write_json(op_path, ops)
    edited = os.path.join(out, "figures", "demo_bar.edited.svg")
    args = argparse.Namespace(svg=svg, ops=op_path, out=edited, preview_dir=None, manifest=manifest_path)
    assert cmd_edit_svg(args) == 0
    texts, _ = _svg_texts(edited)
    assert "Demo: edited title" in texts, texts[:10]
    assert "Response (AU)" in texts
    edited_man = vk.read_json(manifest_path)
    assert edited_man["title"] == "Demo: edited title" and edited_man["y_label"] == "Response (AU)"
    assert edited_man["formats"]["svg"] == "figures/demo_bar.edited.svg"
    assert edited_man["formats"]["png"] is None and edited_man["formats"]["pdf"] is None
    assert edited_man["validation"]["stale_after_edit"]
    assert not validate_manifest(edited_man, csv_path, edited, artifact_root=out)["ok"]
    content_man = json.loads(json.dumps(edited_man))
    content_man["formats"] = {"svg": "figures/demo_bar.edited.svg"}
    assert validate_manifest(content_man, csv_path, edited, artifact_root=out)["ok"]

    # Grouped bars: non-default aggregate, SE, log y, and non-overlapping positions.
    _multi_out, _multi_path, multi = run_plot({
        "name": "demo_grouped", "chart": "bar", "title": "Grouped medians",
        "x": {"column": "group", "label": "Group"},
        "y": [{"column": "value", "label": "Response"}, {"column": "value2", "label": "Second"}],
        "aggregate": "median", "error": "se", "y_scale": "log", "y_label": "Value",
        "formats": "svg"})
    assert len(multi["elements"]) == 6
    assert multi["elements"][0]["value"] == _aggregate_values(multi["elements"][0]["values"], "median")
    positions = {(e["series"], e["x"]): e["plot_position"] for e in multi["elements"]}
    assert positions[("Response", "Control")] != positions[("Second", "Control")]
    assert multi["validation"]["ok"], multi["validation"]

    # A cross-tspan replacement must preserve nodes and all positioning/style attrs.
    structured_path = os.path.join(tmp, "structured.svg")
    root = ET.Element("{%s}svg" % SVG_NS)
    text = ET.SubElement(root, "{%s}text" % SVG_NS,
                         {"id": "title", "x": "10", "style": "font-family:DejaVu Sans"})
    left = ET.SubElement(text, "{%s}tspan" % SVG_NS, {"id": "left", "fill": "#f00"})
    left.text = "Alpha"
    right = ET.SubElement(text, "{%s}tspan" % SVG_NS, {"id": "right"})
    right.text = "Beta"
    ET.SubElement(root, "{%s}text" % SVG_NS).text = "Group"
    ET.ElementTree(root).write(structured_path, encoding="utf-8", xml_declaration=True)
    structured_ops = os.path.join(tmp, "structured.ops.json")
    vk.write_json(structured_ops, [{"op": "set_text", "match": "AlphaBeta", "replace": "GammaDelta"}])
    structured_out = os.path.join(tmp, "structured.edited.svg")
    assert cmd_edit_svg(argparse.Namespace(svg=structured_path, ops=structured_ops, out=structured_out,
                                           preview_dir=None, manifest=None)) == 0
    structured = ET.parse(structured_out).getroot()
    title_el = _find_by_id(structured, "title")
    assert title_el.get("x") == "10" and len(list(title_el)) == 2
    assert _find_by_id(structured, "left").get("fill") == "#f00"
    assert "".join(title_el.itertext()) == "GammaDelta"

    # Box/heatmap have real labels but no mandatory legend; heatmap cells are audited.
    _box_out, _box_path, box = run_plot({
        "name": "demo_box", "chart": "box", "title": "Box", "x": {"column": "group", "label": "Group"},
        "y": [{"column": "value", "label": "Custom label"}], "formats": "svg"})
    assert box["validation"]["ok"], box["validation"]
    _heat_out, _heat_path, heat = run_plot({
        "name": "demo_heatmap", "chart": "heatmap", "title": "Heatmap",
        "x": {"column": "group", "label": "Group"}, "y": ["value", "value2"], "formats": "svg"})
    assert heat["validation"]["ok"] and heat["validation"]["stats"]["elements_checked"] == 6
    bad_heat = json.loads(json.dumps(heat))
    bad_heat["matrix"][0][0] += 1
    assert not validate_manifest(bad_heat, csv_path)["ok"]
    missing = json.loads(json.dumps(man))
    missing["formats"]["png"] = "figures/missing.png"
    assert not validate_manifest(missing, artifact_root=out)["ok"]

    print("SELF-TEST PASSED")
    print("  tmp:", tmp)
    print("  synthetic checks: aggregate/SE/grouping/log, SVG tspans/manifest, box/heatmap, artifacts")
    print("  base elements:", len(man["elements"]), "| grouped elements:", len(multi["elements"]),
          "| svg texts:", len(texts))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="Scientific figure toolkit: plot / edit-svg / validate / export")
    sub = ap.add_subparsers(dest="cmd")

    p = sub.add_parser("inspect", help="summarise input files")
    p.add_argument("--input", default="/input")
    p.set_defaults(func=cmd_inspect)

    p = sub.add_parser("plot", help="generate SVG/PNG/PDF + source value manifest from data + spec")
    p.add_argument("--data", required=True)
    p.add_argument("--spec", required=True)
    p.add_argument("--out", default="/app/output")
    p.add_argument("--formats", default=None)
    p.set_defaults(func=cmd_plot)

    p = sub.add_parser("edit-svg", help="apply ops.json edits in place on an SVG, preserving structure")
    p.add_argument("--svg", required=True)
    p.add_argument("--ops", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--preview-dir", default=None)
    p.add_argument("--manifest", default=None, help="optional manifest JSON to sync title, axis labels, y_label and series names")
    p.set_defaults(func=cmd_edit_svg)

    p = sub.add_parser("export", help="export an SVG to PNG/PDF with available renderer")
    p.add_argument("--svg", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--formats", default="png,pdf")
    p.add_argument("--manifest", default=None, help="optional manifest JSON to update with the actual export paths")
    p.set_defaults(func=cmd_export)

    p = sub.add_parser("validate", help="audit manifest against source data and SVG text")
    p.add_argument("--manifest", required=True)
    p.add_argument("--data", default=None)
    p.add_argument("--svg", default=None)
    p.set_defaults(func=cmd_validate)

    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args(argv)
    if args.self_test:
        return _self_test()
    if not getattr(args, "cmd", None):
        ap.print_help()
        return 2
    try:
        return args.func(args)
    except Exception as e:
        print(json.dumps({"error": str(e)}, ensure_ascii=False), file=sys.stderr)
        return 4


if __name__ == "__main__":
    sys.exit(main())
