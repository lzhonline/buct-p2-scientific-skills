#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Scientific chart parsing / digitisation toolkit (Skill resource for challenge-f35e4ca5).

Commands
  info     --image IMG [--out JSON]
  calibrate --spec calib_spec.json --out calib.json
  digitize --image IMG --calib calib.json --series series.json --out DIR [--overlay]
  table    --table FILE [--out JSON]
  xcheck   --digitized CSV --table CSV --xcol NAME --ycol NAME [--x-tol X] [--out JSON]
  --self-test

What the script does deterministically
  * pixel -> data calibration for linear and log10 axes from tick reference points
  * colour-mask extraction of line / scatter / bar series inside a plot box
  * per-point pixel evidence, pixel-level uncertainty, match quality
  * cross-check against organiser-provided tables

What the Agent must supply (from vision/OCR or the task): plot box (or accept auto
candidate), tick pixel positions & their values, axis type, units, series colours/names.
The script never guesses tick labels or units.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import sys
from collections import deque

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import verify_contract as vk  # noqa: E402

try:
    import numpy as np
    from PIL import Image, ImageDraw
    _HAS_IMG = True
except Exception:  # pragma: no cover
    _HAS_IMG = False


def _load_rgb(path):
    im = Image.open(path).convert("RGB")
    return np.asarray(im).astype(np.float32), im.size  # (H, W, 3), (W, H)


def _hex_rgb(s):
    s = s.strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    return np.array([int(s[i:i + 2], 16) for i in (0, 2, 4)], dtype=np.float32)


# ----------------------------------------------------------------------------- info
def detect_plot_box(arr, dark_thr=110, min_frac=0.45):
    """Find candidate frame box from dark-pixel projections. Returns [x0,y0,x1,y1] or None."""
    H, W, _ = arr.shape
    lum = arr.mean(axis=2)
    dark = lum < dark_thr
    col_counts = dark.sum(axis=0)
    row_counts = dark.sum(axis=1)
    # columns/rows that contain a long dark line
    cx = np.where(col_counts >= min_frac * H)[0]
    ry = np.where(row_counts >= min_frac * W)[0]
    if len(cx) == 0 or len(ry) == 0:
        # relax
        cx = np.where(col_counts >= 0.3 * H)[0]
        ry = np.where(row_counts >= 0.3 * W)[0]
        if len(cx) == 0 or len(ry) == 0:
            return None
    x0, x1 = int(cx.min()), int(cx.max())
    y0, y1 = int(ry.min()), int(ry.max())
    if x1 - x0 < 20 or y1 - y0 < 20:
        return None
    return [x0, y0, x1, y1]


def cmd_info(args):
    if not _HAS_IMG:
        print(json.dumps({"error": "numpy/Pillow not available"})); return 3
    arr, (W, H) = _load_rgb(args.image)
    lum = arr.mean(axis=2)
    box = detect_plot_box(arr)
    out = {"image": args.image, "width": W, "height": H, "mode": "RGB",
           "mean_luminance": round(float(lum.mean()), 2),
           "is_effectively_grayscale": bool(np.abs(arr[..., 0] - arr[..., 2]).max() < 3),
           "auto_plot_box_xyxy": box,
           "note": "auto_plot_box is a candidate from dark-line projection; confirm by eye and pass an explicit plot_box if needed"}
    text = json.dumps(out, ensure_ascii=False, indent=2)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text + "\n")
    print(text)
    return 0


# ----------------------------------------------------------------------------- calibration
def _fit(scale, refs):
    """refs: [{'pix': number, 'value': number}] -> calibration dict."""
    scale = str(scale).lower()
    if scale not in ("linear", "log10"):
        raise ValueError("axis scale must be 'linear' or 'log10', got %r" % scale)
    if len(refs) < 2:
        raise ValueError("at least two reference points are required per axis")
    xs = np.array([float(r["pix"]) for r in refs], dtype=float)
    vs = np.array([float(r["value"]) for r in refs], dtype=float)
    if not np.all(np.isfinite(xs)) or not np.all(np.isfinite(vs)):
        raise ValueError("reference pixels and values must be finite")
    if len(set(xs.tolist())) < 2:
        raise ValueError("reference pixel positions must differ")
    if scale == "log10":
        if np.any(vs <= 0):
            raise ValueError("log10 axis requires positive reference values")
        target = np.log10(vs)
    else:
        target = vs
    A = np.vstack([xs, np.ones_like(xs)]).T
    a, b = np.linalg.lstsq(A, target, rcond=None)[0]
    if not np.isfinite(a) or not np.isfinite(b) or abs(a) < 1e-15:
        raise ValueError("axis calibration is singular or non-finite")
    pred = a * xs + b
    resid = target - pred
    value_pred = 10.0 ** pred if scale == "log10" else pred
    value_resid = vs - value_pred
    return {"scale": scale, "a": float(a), "b": float(b),
            "refs": refs, "max_abs_residual_log_or_linear": float(np.max(np.abs(resid))),
            "residual": [float(x) for x in resid],
            "max_abs_residual": float(np.max(np.abs(value_resid))),
            "value_residual": [float(x) for x in value_resid]}


def apply_calib(cal, pix):
    v = cal["a"] * float(pix) + cal["b"]
    return 10.0 ** v if cal["scale"] == "log10" else v


def pix_from_value(cal, value):
    value = float(value)
    if not math.isfinite(value):
        return float("nan")
    if cal["scale"] == "log10":
        if value <= 0:
            return float("nan")
        v = math.log10(value)
    else:
        v = value
    return (v - cal["b"]) / cal["a"]


def _value_uncertainty(cal, pix):
    """Conservative symmetric bound for a +/-0.5 pixel location error."""
    value = apply_calib(cal, pix)
    lo = abs(value - apply_calib(cal, pix - 0.5))
    hi = abs(apply_calib(cal, pix + 0.5) - value)
    return float(max(lo, hi))


def cmd_calibrate(args):
    spec = vk.read_json(args.spec)
    out = {"image": spec.get("image"), "plot_box_xyxy": spec.get("plot_box"), "axes": {}}
    for ax in ("x", "y"):
        if ax not in spec:
            raise ValueError("calib spec missing axis: %s" % ax)
        out["axes"][ax] = _fit(spec[ax].get("scale", "linear"), spec[ax]["refs"])
        out["axes"][ax]["label"] = spec[ax].get("label")
        out["axes"][ax]["unit"] = spec[ax].get("unit")
    out["generated_at"] = vk.now_iso()
    if args.out:
        vk.write_json(args.out, out)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


# ----------------------------------------------------------------------------- masks
def _color_distance(arr, spec):
    col = _hex_rgb(spec.get("color", "#1f77b4")) if isinstance(spec.get("color"), str) else np.array(spec.get("color"), dtype=np.float32)
    return np.sqrt(((arr - col.reshape((1, 1, 3))) ** 2).sum(axis=2))


def _mask_for_color(arr, spec):
    """spec: {'color':'#1f77b4','tol':60} or {'mode':'dark','max_lum':120}."""
    if spec.get("mode") == "dark":
        lum = arr.mean(axis=2)
        return lum <= float(spec.get("max_lum", 120))
    tol = float(spec.get("tol", 60))
    if tol < 0 or not math.isfinite(tol):
        raise ValueError("color tol must be a finite non-negative number")
    return _color_distance(arr, spec) <= tol


def _disambiguate_color_masks(arr, specs, masks):
    """Give overlapping colour pixels only to the nearest series colour.

    Distance is normalised by each series' tolerance. Exact ties are discarded:
    copying the same pixels into multiple series would fabricate evidence.
    Dark masks are excluded because luminance and RGB distances are incomparable.
    """
    resolved = [m.copy() for m in masks]
    stats = [{"overlap_pixels": 0, "assigned_pixels": 0, "ambiguous_pixels": 0}
             for _ in specs]
    eligible = [i for i, s in enumerate(specs) if s.get("mode") != "dark"]
    if len(eligible) < 2:
        return resolved, stats
    claim = np.stack([masks[i] for i in eligible], axis=0)
    distances = np.stack([_color_distance(arr, specs[i]) for i in eligible], axis=0)
    tolerances = np.array([max(float(specs[i].get("tol", 60)), 1e-12) for i in eligible], dtype=np.float32)
    scores = np.where(claim, distances / tolerances.reshape((-1, 1, 1)), np.inf)
    count = claim.sum(axis=0)
    owner = np.argmin(scores, axis=0)
    best = np.min(scores, axis=0)
    # A tolerance-scaled exact tie is unresolved, not arbitrarily assigned.
    tied = (np.sum(scores == best.reshape((1,) + best.shape), axis=0) > 1)
    for k, i in enumerate(eligible):
        overlap = masks[i] & (count > 1)
        assigned = overlap & (owner == k) & ~tied
        ambiguous = overlap & tied
        resolved[i][overlap] = False
        resolved[i][assigned] = True
        stats[i] = {"overlap_pixels": int(overlap.sum()),
                    "assigned_pixels": int(assigned.sum()),
                    "ambiguous_pixels": int(ambiguous.sum())}
    return resolved, stats


def _box_limits(box, W, H):
    x0, y0, x1, y1 = [int(v) for v in box]
    x0, x1 = max(0, min(W - 1, x0)), max(0, min(W - 1, x1))
    y0, y1 = max(0, min(H - 1, y0)), max(0, min(H - 1, y1))
    if x1 < x0:
        x0, x1 = x1, x0
    if y1 < y0:
        y0, y1 = y1, y0
    return x0, y0, x1, y1


def _components(mask, min_size=3, max_components=3000):
    """8-connected components on a boolean mask. Returns list of (rows, cols) arrays."""
    H, W = mask.shape
    seen = np.zeros_like(mask, dtype=bool)
    comps = []
    ys, xs = np.nonzero(mask)
    for sy, sx in zip(ys.tolist(), xs.tolist()):
        if seen[sy, sx]:
            continue
        q = deque([(sy, sx)])
        seen[sy, sx] = True
        rows, cols = [], []
        while q:
            y, x = q.popleft()
            rows.append(y); cols.append(x)
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    ny, nx = y + dy, x + dx
                    if 0 <= ny < H and 0 <= nx < W and mask[ny, nx] and not seen[ny, nx]:
                        seen[ny, nx] = True
                        q.append((ny, nx))
        if len(rows) >= min_size:
            comps.append((np.array(rows), np.array(cols)))
            if len(comps) >= max_components:
                break
    return comps


def _bar_top_from_body(mask, a, b):
    """Return solid-bar body top, separating bottom-connected fill from error stems.

    A same-colour error bar is typically a narrow stem above a wide, solid bar.
    We walk upwards from the bottom across rows with >=60% horizontal coverage and
    stop at the first narrow row.  Hollow/irregular geometry is returned as ambiguous.
    """
    region = mask[:, a:b + 1]
    ys, xs = np.nonzero(region)
    if len(ys) == 0:
        return None
    width = b - a + 1
    topmost = int(ys.min())
    bottom = int(ys.max())
    counts = region.sum(axis=1)
    threshold = max(1, int(math.ceil(0.60 * width)))
    wide = counts >= threshold
    result = {"topmost": float(topmost), "bottom": float(bottom),
              "above_bar_pixels": 0, "method": "ambiguous_non_solid_bar", "reliable": False}
    if width < 3 or not wide[bottom]:
        return result
    top = bottom
    for row in range(bottom - 1, topmost - 1, -1):
        if not wide[row]:
            break
        top = row
    above = int(region[topmost:top, :].sum()) if top > topmost else 0
    result.update({"top": float(top), "above_bar_pixels": above,
                   "method": "bottom_connected_wide_rows", "reliable": True})
    return result


def cmd_digitize(args):
    if not _HAS_IMG:
        print(json.dumps({"error": "numpy/Pillow not available"})); return 3
    cal = vk.read_json(args.calib)
    arr, (W, H) = _load_rgb(args.image)
    box = cal.get("plot_box_xyxy") or detect_plot_box(arr)
    if not box:
        raise ValueError("plot box unknown; add plot_box_xyxy to calibration JSON")
    x0, y0, x1, y1 = _box_limits(box, W, H)
    cx, cy = cal["axes"]["x"], cal["axes"]["y"]
    series_spec = vk.read_json(args.series)
    mode = (series_spec.get("mode") or "line").lower()
    out_dir = os.path.abspath(args.out)
    os.makedirs(out_dir, exist_ok=True)
    results = []
    overlay = Image.open(args.image).convert("RGB") if args.overlay else None
    draw = ImageDraw.Draw(overlay) if overlay is not None else None

    specs = series_spec.get("series", [])
    full_masks = []
    for s in specs:
        raw = _mask_for_color(arr, s)
        full = np.zeros_like(raw)
        full[y0:y1 + 1, x0:x1 + 1] = raw[y0:y1 + 1, x0:x1 + 1]
        full_masks.append(full)
    full_masks, color_overlap = _disambiguate_color_masks(arr, specs, full_masks)
    used_csv_names = set()

    for series_index, s in enumerate(specs):
        name = s.get("name") or "series_%d" % (len(results) + 1)
        mask = full_masks[series_index]
        # Restrict to plot box (+ a small inset to avoid the frame lines).
        inset = int(s.get("inset_px", 1))
        if inset < 0:
            raise ValueError("inset_px must be non-negative")
        sub = np.zeros_like(mask)
        sub[y0 + inset:y1 - inset + 1, x0 + inset:x1 - inset + 1] = mask[y0 + inset:y1 - inset + 1,
                                                                         x0 + inset:x1 - inset + 1]
        # Fallback region without inset (points sitting on the axis boundary).
        sub_full = mask
        pts = []
        if mode == "line":
            for tv in s.get("target_x", []):
                try:
                    target_x = float(tv)
                except (TypeError, ValueError):
                    pts.append({"x": None, "supplied_x": str(tv), "value": None, "status": "invalid_target_x"})
                    continue
                px = pix_from_value(cx, target_x)
                if not math.isfinite(target_x) or not math.isfinite(px):
                    pts.append({"x": target_x if math.isfinite(target_x) else None,
                                "supplied_x": str(tv), "value": None, "status": "invalid_target_x"})
                    continue
                if px < x0 - 1.0 or px > x1 + 1.0:
                    pts.append({"x": target_x, "value": None, "status": "out_of_plot_box",
                                "x_pix_target": float(px)})
                    continue
                c = int(round(min(max(px, x0), x1)))
                w = int(s.get("window_px", 1))
                if w < 0:
                    raise ValueError("window_px must be non-negative")
                cols = range(max(x0, c - w), min(x1, c + w) + 1)
                ys = []
                for cc in cols:
                    ys.extend(np.nonzero(sub[:, cc])[0].tolist())
                used_fallback = False
                if not ys:
                    for cc in cols:
                        ys.extend(np.nonzero(sub_full[:, cc])[0].tolist())
                    used_fallback = bool(ys)
                if not ys:
                    pts.append({"x": target_x, "value": None, "status": "no_pixel_match", "x_pix": c,
                                "x_pix_target": float(px)})
                    continue
                ys = np.array(ys, dtype=float)
                ypix = float(np.median(ys))
                val = apply_calib(cy, ypix)
                spread = float(np.percentile(ys, 95) - np.percentile(ys, 5))
                unc = _value_uncertainty(cy, ypix)
                pts.append({"x": target_x, "value": float(val), "value_uncertainty": unc,
                            "x_pix": c, "y_pix": ypix, "x_pix_target": float(px), "n_pixels": int(len(ys)),
                            "y_spread_px": spread, "status": "ok", "on_axis_boundary": used_fallback})
                if draw is not None:
                    draw.ellipse([c - 4, ypix - 4, c + 4, ypix + 4], outline=(255, 0, 0), width=2)
        elif mode == "scatter":
            # For RGB series, use full components only when they also have
            # interior pixels: restore boundary markers without a bare frame.
            # Dark masks stay inset because a boundary marker may touch axes.
            if s.get("mode") == "dark":
                comps = _components(sub, min_size=int(s.get("min_size", 3)))
            else:
                full_comps = _components(sub_full, min_size=int(s.get("min_size", 3)))
                comps = [(rows, cols) for rows, cols in full_comps if np.any(sub[rows, cols])]
            for rows, cols in comps:
                yp = float(rows.mean()); xp = float(cols.mean())
                spread = float(np.percentile(rows, 95) - np.percentile(rows, 5))
                on_boundary = bool(rows.min() <= y0 or rows.max() >= y1 or cols.min() <= x0 or cols.max() >= x1)
                pts.append({"x": float(apply_calib(cx, xp)), "value": float(apply_calib(cy, yp)),
                            "value_uncertainty": _value_uncertainty(cy, yp),
                            "x_pix": xp, "y_pix": yp, "n_pixels": int(len(rows)),
                            "y_spread_px": spread, "status": "ok", "on_axis_boundary": on_boundary})
                if draw is not None:
                    draw.ellipse([xp - 3, yp - 3, xp + 3, yp + 3], outline=(255, 0, 0), width=1)
        elif mode == "bar":
            col_has = sub.any(axis=0)
            runs = []
            cc = x0
            gap_tol = int(s.get("gap_tol_px", 1))
            while cc <= x1:
                if col_has[cc]:
                    start = cc
                    last = cc
                    cc += 1
                    while cc <= x1 and (col_has[cc] or cc - last <= gap_tol):
                        if col_has[cc]:
                            last = cc
                        cc += 1
                    runs.append((start, last))
                else:
                    cc += 1
            for (a, b) in runs:
                if b - a + 1 < int(s.get("min_bar_width_px", 2)):
                    continue
                ys, xs = np.nonzero(sub[:, a:b + 1])
                if len(ys) == 0:
                    continue
                body = _bar_top_from_body(sub, a, b)
                if body is None:
                    continue
                topmost = body["topmost"]
                bottom = body["bottom"]
                center = a + (b - a) / 2.0
                reliable = body["reliable"]
                top = body["top"] if reliable else topmost
                above = body["above_bar_pixels"]
                status = "ok"
                value = float(apply_calib(cy, top)) if reliable else None
                unc = _value_uncertainty(cy, top)
                if reliable and above:
                    status = "ok_with_above_bar_features"
                    unc = max(unc, abs(apply_calib(cy, top) - apply_calib(cy, topmost)))
                elif not reliable:
                    status = "ambiguous_bar_geometry"
                pts.append({"x": float(apply_calib(cx, center)), "value": value,
                            "value_uncertainty": unc,
                            "value_alt_topmost": float(apply_calib(cy, topmost)),
                            "y_pix_top": top, "y_pix_bottom": bottom, "x_pix_center": center,
                            "width_px": int(b - a + 1), "n_pixels": int(len(ys)), "status": status,
                            "bar_top_method": body["method"], "above_bar_pixels": above})
                if draw is not None:
                    draw.rectangle([a, top, b, bottom], outline=(255, 0, 0), width=1)
        else:
            raise ValueError("unsupported digitize mode: %s" % mode)
        # write CSV; sanitised display names may collide, so reserve unique paths.
        slug = "".join(ch if ch.isalnum() else "_" for ch in name)[:40].strip("_") or "series"
        candidate = slug
        suffix = 2
        while candidate.lower() in used_csv_names:
            candidate = "%s_%d" % (slug, suffix)
            suffix += 1
        used_csv_names.add(candidate.lower())
        csv_path = os.path.join(out_dir, "series_%s.csv" % candidate)
        keys = ["x", "value", "value_uncertainty", "status", "x_pix", "x_pix_target", "x_pix_center",
                "y_pix", "y_pix_top", "y_pix_bottom", "width_px", "y_spread_px", "n_pixels", "on_axis_boundary",
                "bar_top_method", "above_bar_pixels", "value_alt_topmost"]
        with open(csv_path, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=keys, extrasaction="ignore")
            w.writeheader()
            for p in pts:
                w.writerow(p)
        results.append({"name": name, "mode": mode, "color_spec": {k: s.get(k) for k in ("color", "tol", "mode", "max_lum") if k in s},
                        "color_overlap": color_overlap[series_index],
                        "n_points": len(pts), "n_ok": sum(1 for p in pts if str(p.get("status", "")).startswith("ok")),
                        "csv": os.path.relpath(csv_path, out_dir).replace("\\", "/"), "points": pts})
    if overlay is not None:
        ov_path = os.path.join(out_dir, "overlay_matches.png")
        overlay.save(ov_path)
    summary = {"image": args.image, "plot_box_xyxy": [x0, y0, x1, y1], "mode": mode, "series": results,
               "overlay": ("overlay_matches.png" if overlay is not None else None)}
    vk.write_json(os.path.join(out_dir, "digitized.json"), summary)
    print(json.dumps({"digitized": os.path.relpath(os.path.join(out_dir, "digitized.json"), out_dir),
                      "series": [{"name": r["name"], "n_points": r["n_points"], "n_ok": r["n_ok"], "csv": r["csv"]} for r in results]},
                     ensure_ascii=False, indent=2))
    return 0


# ----------------------------------------------------------------------------- table + cross-check
def _read_table(path):
    if path.lower().endswith((".xlsx", ".xls")):
        try:
            import openpyxl  # type: ignore
            wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
            ws = wb.worksheets[0]
            rows = list(ws.iter_rows(values_only=True))
            header = [str(h) for h in rows[0]]
            return header, [dict(zip(header, r)) for r in rows[1:] if any(c is not None for c in r)]
        except Exception as e:
            raise RuntimeError("xlsx read failed: %s" % e)
    with open(path, "r", encoding="utf-8-sig", errors="replace") as f:
        sample = f.read(4096)
        f.seek(0)
        try:
            delim = csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
        except Exception:
            delim = ","
        rd = csv.DictReader(f, delimiter=delim)
        return list(rd.fieldnames or []), list(rd)


def cmd_table(args):
    header, rows = _read_table(args.table)
    out = {"table": args.table, "columns": header, "n_rows": len(rows), "rows": rows}
    text = json.dumps(out, ensure_ascii=False, indent=2)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text + "\n")
    print(json.dumps({"table": args.table, "columns": header, "n_rows": len(rows), "sample": rows[:3]}, ensure_ascii=False, indent=2))
    return 0


def _finite_cell(value):
    if value in (None, ""):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def cmd_xcheck(args):
    header_d, rows_d = _read_table(args.digitized)
    header_t, rows_t = _read_table(args.table)
    if "x" not in header_d or "value" not in header_d:
        raise ValueError("digitized CSV requires x and value columns (have %s)" % header_d)
    if args.xcol not in header_t or args.ycol not in header_t:
        raise ValueError("table columns missing: %s / %s (have %s)" % (args.xcol, args.ycol, header_t))
    x_tol = getattr(args, "x_tol", None)
    if x_tol is not None:
        x_tol = float(x_tol)
        if not math.isfinite(x_tol) or x_tol < 0:
            raise ValueError("x_tol must be a finite non-negative number in x-axis units")

    digitized = []
    skipped_d = 0
    for i, row in enumerate(rows_d):
        x, y = _finite_cell(row.get("x")), _finite_cell(row.get("value"))
        status = str(row.get("status", "ok"))
        if x is None or y is None or not (status == "" or status.startswith("ok")):
            skipped_d += 1
            continue
        digitized.append({"x": x, "y": y, "row": i + 2})
    table = []
    skipped_t = 0
    for i, row in enumerate(rows_t):
        x, y = _finite_cell(row.get(args.xcol)), _finite_cell(row.get(args.ycol))
        if x is None or y is None:
            skipped_t += 1
            continue
        table.append({"x": x, "y": y, "row": i + 2})

    # Match one-to-one by increasing x distance. Without --x-tol, only exact
    # values (plus floating-point round-off) match; a far nearest x is not a pair.
    candidates = []
    for i, d in enumerate(digitized):
        for j, t in enumerate(table):
            distance = abs(d["x"] - t["x"])
            tolerance = x_tol if x_tol is not None else 1e-9 * max(1.0, abs(d["x"]), abs(t["x"]))
            if distance <= tolerance:
                candidates.append((distance, i, j))
    candidates.sort(key=lambda item: (item[0], item[1], item[2]))
    matched_d, matched_t, matches = set(), set(), []
    for distance, i, j in candidates:
        if i in matched_d or j in matched_t:
            continue
        matched_d.add(i); matched_t.add(j)
        d, t = digitized[i], table[j]
        relative = abs(d["y"] - t["y"]) / abs(t["y"]) if t["y"] != 0 else None
        matches.append((i, {"x": d["x"], "digitized": d["y"], "table_x": t["x"], "table": t["y"],
                            "x_abs_diff": distance, "abs_diff": abs(d["y"] - t["y"]),
                            "rel_diff": relative,
                            "rel_diff_status": "ok" if relative is not None else "undefined_table_zero",
                            "digitized_row": d["row"], "table_row": t["row"], "status": "matched"}))
    pairs = [pair for _, pair in sorted(matches, key=lambda item: item[0])]
    unmatched = [{"x": d["x"], "digitized": d["y"], "digitized_row": d["row"],
                  "status": "no_x_match_within_tolerance"}
                 for i, d in enumerate(digitized) if i not in matched_d]
    diffs = [p["abs_diff"] for p in pairs]
    rels = [p["rel_diff"] for p in pairs if p["rel_diff"] is not None]
    out = {"digitized_csv": args.digitized, "table": args.table, "n_pairs": len(pairs),
           "n_unmatched_digitized": len(unmatched), "n_unused_table_rows": len(table) - len(matched_t),
           "n_skipped_digitized_rows": skipped_d, "n_skipped_table_rows": skipped_t,
           "x_tol": x_tol, "x_match": "one_to_one_nearest_within_tolerance",
           "default_x_tol": None if x_tol is not None else "1e-9*max(1,abs(x),abs(table_x))",
           "max_abs_diff": max(diffs) if diffs else None,
           "max_rel_diff": max(rels) if rels else None, "n_rel_pairs": len(rels),
           "mean_rel_diff": (sum(rels) / len(rels)) if rels else None,
           "pairs": pairs[:200], "unmatched": unmatched[:200],
           "pairs_truncated": len(pairs) > 200, "unmatched_truncated": len(unmatched) > 200}
    text = json.dumps(out, ensure_ascii=False, indent=2, allow_nan=False)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text + "\n")
    print(json.dumps({k: v for k, v in out.items() if k not in ("pairs", "unmatched")}, ensure_ascii=False, indent=2))
    return 0


# ----------------------------------------------------------------------------- self-test
def _self_test():
    if not _HAS_IMG:
        print("SELF-TEST SKIPPED (numpy/Pillow missing)"); return 0
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    tmp = vk.selftest_dir("chartparse_selftest_")
    # ---- synthetic line chart
    xs = [0, 2, 4, 6, 8, 10]
    ys = [2 * x + 1 for x in xs]
    fig, ax = plt.subplots(figsize=(6, 4), dpi=150)
    ax.plot(xs, ys, color="#1f77b4", linewidth=2)
    ax.set_xlim(-0.5, 10.5); ax.set_ylim(0, 22)
    ax.set_xlabel("Time (h)"); ax.set_ylabel("Signal (mV)")
    fig.canvas.draw()
    img_path = os.path.join(tmp, "demo_line.png")
    fig.savefig(img_path, dpi=150)
    # data -> pixel via matplotlib transform (origin bottom-left); convert to image coords (top-left)
    H = int(fig.get_figheight() * 150); W = int(fig.get_figwidth() * 150)
    T = ax.transData

    def img_pix(x, y):
        px, py = T.transform((x, y))
        return float(px), float(H - py)

    p0 = img_pix(0, 0); p10 = img_pix(10, 0); py0 = img_pix(0, 0); py22 = img_pix(0, 22)
    bbox = ax.get_window_extent()
    box = [bbox.x0, H - bbox.y1, bbox.x1, H - bbox.y0]
    spec = {
        "image": img_path, "plot_box": [int(round(v)) for v in box],
        "x": {"scale": "linear", "label": "Time", "unit": "h",
              "refs": [{"pix": p0[0], "value": 0}, {"pix": p10[0], "value": 10}]},
        "y": {"scale": "linear", "label": "Signal", "unit": "mV",
              "refs": [{"pix": py0[1], "value": 0}, {"pix": py22[1], "value": 22}]},
    }
    sp = os.path.join(tmp, "calib_spec.json"); vk.write_json(sp, spec)
    calp = os.path.join(tmp, "calib.json")
    assert cmd_calibrate(argparse.Namespace(spec=sp, out=calp)) == 0
    # ---- log axis calibration sanity
    logfit = _fit("log10", [{"pix": 0, "value": 1}, {"pix": 100, "value": 100}])
    assert abs(apply_calib(logfit, 50) - 10.0) < 1e-6, apply_calib(logfit, 50)
    assert logfit["max_abs_residual"] < 1e-6
    assert math.isnan(pix_from_value(logfit, 0))
    assert _value_uncertainty(logfit, 50) > 0
    try:
        _fit("log", [{"pix": 0, "value": 1}, {"pix": 100, "value": 100}])
        raise AssertionError("invalid scale was silently accepted")
    except ValueError:
        pass
    # Overlapping colour masks: nearest normalised RGB wins; exact ties vanish.
    tiny = np.array([[[192, 0, 64], [64, 0, 192], [128, 0, 128]]], dtype=np.float32)
    colour_specs = [{"color": "#ff0000", "tol": 200}, {"color": "#0000ff", "tol": 200}]
    masks = [_mask_for_color(tiny, s) for s in colour_specs]
    resolved, overlap_stats = _disambiguate_color_masks(tiny, colour_specs, masks)
    assert resolved[0][0, 0] and not resolved[1][0, 0]
    assert resolved[1][0, 1] and not resolved[0][0, 1]
    assert not resolved[0][0, 2] and not resolved[1][0, 2]
    assert sum(s["ambiguous_pixels"] for s in overlap_stats) == 2
    # ---- digitize line
    series = {"mode": "line", "series": [{"name": "demo", "color": "#1f77b4", "tol": 70, "target_x": xs}]}
    serp = os.path.join(tmp, "series.json"); vk.write_json(serp, series)
    out = os.path.join(tmp, "out")
    assert cmd_digitize(argparse.Namespace(image=img_path, calib=calp, series=serp, out=out, overlay=True)) == 0
    dig = vk.read_json(os.path.join(out, "digitized.json"))
    pts = dig["series"][0]["points"]
    assert len(pts) == len(xs)
    errs = [abs(p["value"] - (2 * p["x"] + 1)) for p in pts if p.get("status") == "ok"]
    assert len(errs) == len(xs) and max(errs) < 0.6, errs
    # ---- xcheck vs table
    tp = os.path.join(tmp, "table.csv")
    with open(tp, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f); w.writerow(["time", "signal"])
        for x, y in zip(xs, ys):
            w.writerow([x, y])
    xc = os.path.join(tmp, "xcheck.json")
    rc = cmd_xcheck(argparse.Namespace(digitized=os.path.join(out, "series_demo.csv"), table=tp,
                                       xcol="time", ycol="signal", out=xc))
    assert rc == 0
    rep = vk.read_json(xc)
    assert rep["max_abs_diff"] < 0.6, rep
    # ---- guarded x matching, duplicate use, invalid rows and zero denominator
    gd = os.path.join(tmp, "guard_digitized.csv")
    gt = os.path.join(tmp, "guard_table.csv")
    with open(gd, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f); w.writerow(["x", "value", "status"])
        w.writerows([[0, 2, "ok"], [0, 3, "ok"], [50, 4, "ok"], ["", "", "no_pixel_match"]])
    with open(gt, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f); w.writerow(["time", "signal"]); w.writerows([[0, 0], [0.1, 4]])
    gx = os.path.join(tmp, "guard_xcheck.json")
    assert cmd_xcheck(argparse.Namespace(digitized=gd, table=gt, xcol="time", ycol="signal",
                                        out=gx, x_tol=None)) == 0
    guard = vk.read_json(gx)
    assert guard["n_pairs"] == 1 and guard["n_unmatched_digitized"] == 2
    assert guard["n_rel_pairs"] == 0 and guard["max_rel_diff"] is None
    assert guard["n_skipped_digitized_rows"] == 1
    assert cmd_xcheck(argparse.Namespace(digitized=gd, table=gt, xcol="time", ycol="signal",
                                        out=gx, x_tol=0.2)) == 0
    guard = vk.read_json(gx)
    assert guard["n_pairs"] == 2 and guard["n_unmatched_digitized"] == 1 and guard["n_rel_pairs"] == 1
    print("SELF-TEST PASSED")
    print("  tmp:", tmp)
    print("  max digitized error:", round(max(errs), 3), "| xcheck max_abs_diff:", round(rep["max_abs_diff"], 3))
    print("  guard checks: invalid log x, colour overlap/ties, one-to-one x tolerance, zero relative denominator")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="Scientific chart parsing toolkit (info / calibrate / digitize / table / xcheck)")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("info"); p.add_argument("--image", required=True); p.add_argument("--out", default=None); p.set_defaults(func=cmd_info)
    p = sub.add_parser("calibrate"); p.add_argument("--spec", required=True); p.add_argument("--out", required=True); p.set_defaults(func=cmd_calibrate)
    p = sub.add_parser("digitize")
    p.add_argument("--image", required=True); p.add_argument("--calib", required=True); p.add_argument("--series", required=True)
    p.add_argument("--out", required=True); p.add_argument("--overlay", action="store_true")
    p.set_defaults(func=cmd_digitize)
    p = sub.add_parser("table"); p.add_argument("--table", required=True); p.add_argument("--out", default=None); p.set_defaults(func=cmd_table)
    p = sub.add_parser("xcheck")
    p.add_argument("--digitized", required=True); p.add_argument("--table", required=True)
    p.add_argument("--xcol", required=True); p.add_argument("--ycol", required=True); p.add_argument("--out", default=None)
    p.add_argument("--x-tol", type=float, default=None,
                   help="maximum absolute x mismatch in x-axis units; default only exact/round-off matches")
    p.set_defaults(func=cmd_xcheck)
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args(argv)
    if args.self_test:
        return _self_test()
    if not getattr(args, "cmd", None):
        ap.print_help(); return 2
    try:
        return args.func(args)
    except Exception as e:
        print(json.dumps({"error": str(e)}, ensure_ascii=False), file=sys.stderr)
        return 4


if __name__ == "__main__":
    sys.exit(main())
