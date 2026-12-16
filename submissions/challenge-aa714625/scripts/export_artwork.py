#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Export a real matplotlib Figure and run format-specific preflight checks.

Required positional interface:
    python export_artwork.py REQUIREMENTS.json FIGURE_SCRIPT.py OUTPUT_DIRECTORY

FIGURE_SCRIPT.py must define make_figure() returning matplotlib.figure.Figure.
The output directory receives the requested artwork and preflight.json.  Failures
also produce preflight.json and a non-zero exit.  No visual review, LibreOffice,
Acrobat, or other external prepress validation is claimed.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import math
import os
import re
import sys
import tempfile
import time
import traceback
import uuid

FORMATS = {"tiff": "tiff", "tif": "tiff", "pdf": "pdf", "eps": "eps"}
UNIT_TO_INCH = {"in": 1.0, "inch": 1.0, "inches": 1.0,
                "mm": 1.0 / 25.4, "cm": 1.0 / 2.54, "pt": 1.0 / 72.0, "points": 1.0 / 72.0}
MODE_ALIASES = {"rgb": "RGB", "rgba": "RGBA", "cmyk": "CMYK", "l": "L", "gray": "L",
                "grey": "L", "grayscale": "L", "greyscale": "L", "monochrome": "1", "1": "1"}
COMPRESSION_ALIASES = {"none": "none", "raw": "none", "lzw": "lzw", "tiff_lzw": "lzw",
                       "deflate": "deflate", "adobe_deflate": "deflate", "tiff_deflate": "deflate",
                       "tiff_adobe_deflate": "deflate", "zip": "deflate", "packbits": "packbits",
                       "tiff_packbits": "packbits"}
TIFF_TAG_COMPRESSION = {1: "none", 5: "lzw", 8: "deflate", 32946: "deflate", 32773: "packbits"}
PILLOW_COMPRESSION = {"none": "raw", "lzw": "tiff_lzw", "deflate": "tiff_adobe_deflate", "packbits": "packbits"}


def read_json(path):
    with open(path, "r", encoding="utf-8-sig") as handle:
        return json.load(handle)


def write_json(path, value):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    temporary = path + ".tmp-" + uuid.uuid4().hex
    try:
        with open(temporary, "w", encoding="utf-8") as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2, allow_nan=False)
            handle.write("\n")
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)


def pick(config, names, default=None):
    containers = [config]
    for key in ("export", "output", "figure", "requirements"):
        if isinstance(config.get(key), dict):
            containers.append(config[key])
    for container in containers:
        for name in names:
            if name in container and container[name] is not None:
                return container[name]
    return default


def finite_positive(value, label):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) or value <= 0:
        raise ValueError("%s must be a positive finite number" % label)
    return float(value)


def dimensions(config):
    figsize = pick(config, ("figsize", "figure_size"))
    if isinstance(figsize, (list, tuple)) and len(figsize) == 2:
        return finite_positive(figsize[0], "figsize width"), finite_positive(figsize[1], "figsize height")
    size = pick(config, ("size", "dimensions"), {})
    if isinstance(size, (list, tuple)) and len(size) == 2:
        return finite_positive(size[0], "size width"), finite_positive(size[1], "size height")
    if not isinstance(size, dict):
        size = {}
    width_in = pick(config, ("width_in",), size.get("width_in"))
    height_in = pick(config, ("height_in",), size.get("height_in"))
    if width_in is not None and height_in is not None:
        return finite_positive(width_in, "width_in"), finite_positive(height_in, "height_in")
    width_mm = pick(config, ("width_mm",), size.get("width_mm"))
    height_mm = pick(config, ("height_mm",), size.get("height_mm"))
    if width_mm is not None and height_mm is not None:
        return finite_positive(width_mm, "width_mm") / 25.4, finite_positive(height_mm, "height_mm") / 25.4
    width_cm = pick(config, ("width_cm",), size.get("width_cm"))
    height_cm = pick(config, ("height_cm",), size.get("height_cm"))
    if width_cm is not None and height_cm is not None:
        return finite_positive(width_cm, "width_cm") / 2.54, finite_positive(height_cm, "height_cm") / 2.54
    width = pick(config, ("width",), size.get("width"))
    height = pick(config, ("height",), size.get("height"))
    units = str(pick(config, ("units", "unit", "size_unit"), size.get("units", size.get("unit", "in")))).lower()
    if units not in UNIT_TO_INCH:
        raise ValueError("unsupported size unit: %s" % units)
    return (finite_positive(width, "width") * UNIT_TO_INCH[units],
            finite_positive(height, "height") * UNIT_TO_INCH[units])


def normalize_settings(config):
    name = pick(config, ("file_name", "filename", "output_file", "name"))
    if not isinstance(name, str) or not name.strip():
        raise ValueError("file_name is required")
    name = name.strip()
    if (name in (".", "..") or os.path.isabs(name) or "/" in name or "\\" in name or
            any(ord(char) < 32 or char in '<>:"|?*' for char in name)):
        raise ValueError("file_name must be a safe basename without separators, ADS, or control characters")
    if os.path.basename(name) != name:
        raise ValueError("file_name must not escape the output directory")
    raw_format = pick(config, ("format", "file_format", "output_format"))
    if not isinstance(raw_format, str) or raw_format.lower().lstrip(".") not in FORMATS:
        raise ValueError("format must be one of tiff, pdf, eps")
    fmt = FORMATS[raw_format.lower().lstrip(".")]
    expected_extensions = (".tif", ".tiff") if fmt == "tiff" else ("." + fmt,)
    root, extension = os.path.splitext(name)
    if not root:
        raise ValueError("file_name has no basename")
    if not extension:
        name += ".tiff" if fmt == "tiff" else "." + fmt
    elif extension.lower() not in expected_extensions:
        raise ValueError("file_name extension %s does not match format %s" % (extension, fmt))
    width, height = dimensions(config)
    dpi = finite_positive(pick(config, ("dpi", "resolution", "resolution_dpi"), 300), "dpi")
    raw_mode = pick(config, ("color_mode", "colour_mode", "mode"))
    if raw_mode is None:
        mode = None
    elif isinstance(raw_mode, str) and raw_mode.lower() in MODE_ALIASES:
        mode = MODE_ALIASES[raw_mode.lower()]
    else:
        raise ValueError("unsupported color_mode: %r" % raw_mode)
    raw_compression = pick(config, ("compression", "tiff_compression"))
    if raw_compression is None:
        compression = None
    elif isinstance(raw_compression, str) and raw_compression.lower() in COMPRESSION_ALIASES:
        compression = COMPRESSION_ALIASES[raw_compression.lower()]
    else:
        raise ValueError("unsupported compression: %r" % raw_compression)
    if fmt != "tiff" and compression is not None:
        raise ValueError("compression measurement is supported only for TIFF")
    transparent = pick(config, ("transparent", "transparency"), False)
    if not isinstance(transparent, bool):
        raise ValueError("transparent must be boolean")
    if fmt == "eps" and transparent:
        raise ValueError("transparent=true is incompatible with EPS export")
    if fmt == "tiff" and transparent and mode in ("RGB", "CMYK", "L", "1"):
        raise ValueError("transparent TIFF requires color_mode=RGBA (or an unspecified mode)")
    max_bytes = pick(config, ("max_bytes", "max_file_size_bytes", "max_size_bytes", "maximum_bytes"))
    if max_bytes is not None:
        max_bytes = int(finite_positive(max_bytes, "max_bytes"))
        if max_bytes < 1:
            raise ValueError("max_bytes must be at least one byte")
    font = pick(config, ("font", "fonts"), {})
    if isinstance(font, str):
        font = {"family": font}
    if not isinstance(font, dict):
        raise ValueError("font must be a string or object")
    font_family = pick(config, ("font_family",), font.get("family"))
    if font_family is not None and (not isinstance(font_family, str) or not font_family.strip()):
        raise ValueError("font_family must be a non-empty string")
    if isinstance(font_family, str):
        font_family = font_family.strip()
    font_size = pick(config, ("font_size", "font_size_pt"), font.get("size", font.get("size_pt")))
    if font_size is not None:
        font_size = finite_positive(font_size, "font_size")
    embedded = pick(config, ("require_embedded_fonts", "embed_fonts"), font.get("embed", font.get("embedded", False)))
    if not isinstance(embedded, bool):
        raise ValueError("font embedding flag must be boolean")
    line_width = pick(config, ("line_width", "line_width_pt", "linewidth"))
    if line_width is not None:
        line_width = finite_positive(line_width, "line_width")
    return {"file_name": name, "format": fmt, "width_in": width, "height_in": height,
            "dpi": dpi, "color_mode": mode, "compression": compression,
            "transparent": transparent, "max_bytes": max_bytes, "font_family": font_family,
            "font_size": font_size, "require_embedded_fonts": embedded, "line_width": line_width}


def rc_params(settings):
    params = {"pdf.fonttype": 42, "ps.fonttype": 42, "savefig.dpi": settings["dpi"]}
    if settings["font_family"]:
        params["font.family"] = settings["font_family"]
    if settings["font_size"]:
        params["font.size"] = settings["font_size"]
    if settings["line_width"]:
        params["lines.linewidth"] = settings["line_width"]
        params["axes.linewidth"] = settings["line_width"]
    return params


def validate_requested_font(settings):
    """Resolve the requested family without matplotlib's silent default fallback."""
    family = settings["font_family"]
    if not family:
        return None
    from matplotlib import font_manager
    try:
        path = font_manager.findfont(font_manager.FontProperties(family=family),
                                     fallback_to_default=False)
    except Exception as exc:
        raise ValueError("requested font_family is unavailable: %s (%s)" % (family, exc)) from exc
    actual = font_manager.FontProperties(fname=path).get_name()
    return {"requested": family, "resolved": actual, "path": os.path.abspath(path)}


def normalized_font_name(value):
    value = re.sub(r"^[A-Z]{6}\+", "", str(value or ""))
    return re.sub(r"[^a-z0-9]", "", value.lower())


def requested_font_matches(requested, declared_names):
    """Match a specific family to actual font declarations; generic families are not identities."""
    if not requested or requested.lower() in {"serif", "sans-serif", "monospace", "cursive", "fantasy"}:
        return True
    wanted = normalized_font_name(requested)
    for name in declared_names:
        actual = normalized_font_name(name)
        if wanted and actual and (wanted in actual or actual in wanted):
            return True
    return False


def pdf_declared_fonts(data):
    names = []
    for match in re.finditer(rb"/BaseFont\s*/([A-Za-z0-9+_,.-]+)", data):
        name = match.group(1).decode("latin-1", "replace")
        if name not in names:
            names.append(name)
    return names


def eps_declared_fonts(data):
    names = []
    patterns = (rb"/FontName\s*/([A-Za-z0-9+_,.-]+)",
                rb"/([A-Za-z][A-Za-z0-9+_,.-]{2,})\s+findfont\b",
                rb"^%%DocumentFonts:\s*(.+)$")
    for pattern in patterns:
        for match in re.finditer(pattern, data, re.M):
            raw = match.group(1).decode("latin-1", "replace")
            for name in (raw.split() if pattern.startswith(b"^%%") else [raw]):
                name = name.lstrip("/").strip()
                if name and name not in names:
                    names.append(name)
    return names


def load_figure(script_path):
    script_path = os.path.abspath(script_path)
    if not os.path.isfile(script_path):
        raise ValueError("figure script does not exist: %s" % script_path)
    module_name = "artwork_source_" + uuid.uuid4().hex
    spec = importlib.util.spec_from_file_location(module_name, script_path)
    if spec is None or spec.loader is None:
        raise ValueError("cannot create importlib spec for %s" % script_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    maker = getattr(module, "make_figure", None)
    if not callable(maker):
        raise ValueError("figure script must define callable make_figure()")
    figure = maker()
    from matplotlib.figure import Figure
    if not isinstance(figure, Figure):
        raise TypeError("make_figure() must return matplotlib.figure.Figure, got %s" % type(figure).__name__)
    return figure


def close_to(actual, expected, tolerance):
    return isinstance(actual, (int, float)) and math.isfinite(actual) and abs(actual - expected) <= tolerance


def inspect_tiff(path, settings, add):
    from PIL import Image
    with Image.open(path) as image:
        image.load()
        measured_format = image.format
        mode = image.mode
        pixels = image.size
        dpi_raw = image.info.get("dpi")
        dpi_values = None
        if isinstance(dpi_raw, (tuple, list)) and len(dpi_raw) >= 2:
            try:
                dpi_values = (float(dpi_raw[0]), float(dpi_raw[1]))
            except (TypeError, ValueError, ZeroDivisionError):
                dpi_values = None
        tag = image.tag_v2.get(259) if hasattr(image, "tag_v2") else None
        compression = TIFF_TAG_COMPRESSION.get(tag, str(image.info.get("compression")) if image.info.get("compression") else None)
        if isinstance(compression, str):
            compression = COMPRESSION_ALIASES.get(compression.lower(), compression)
    add("tiff_format", True, measured_format == "TIFF", measured_format)
    add("tiff_color_mode", settings["color_mode"] is not None,
        settings["color_mode"] is None or mode == settings["color_mode"], mode,
        None if settings["color_mode"] else "No color mode was requested; measured for information only.")
    tolerance = max(1.0 / settings["dpi"], 0.011)
    add("tiff_pixel_dimensions", True,
        close_to(pixels[0] / dpi_values[0], settings["width_in"], tolerance) and
        close_to(pixels[1] / dpi_values[1], settings["height_in"], tolerance) if dpi_values and all(dpi_values) else False,
        {"pixels": list(pixels), "dpi": dpi_values,
         "physical_inches": [pixels[0] / dpi_values[0], pixels[1] / dpi_values[1]] if dpi_values and all(dpi_values) else None,
         "required_inches": [settings["width_in"], settings["height_in"]], "tolerance_inches": tolerance})
    add("tiff_dpi", True, dpi_values is not None and close_to(dpi_values[0], settings["dpi"], 0.05) and
        close_to(dpi_values[1], settings["dpi"], 0.05), dpi_values)
    add("tiff_compression", settings["compression"] is not None,
        settings["compression"] is None or compression == settings["compression"], compression,
        None if settings["compression"] else "No compression was requested; measured for information only.")


def pdf_media_box(data):
    match = re.search(rb"/MediaBox\s*\[\s*([-+0-9.]+)\s+([-+0-9.]+)\s+([-+0-9.]+)\s+([-+0-9.]+)\s*\]", data)
    if not match:
        return None
    try:
        box = [float(match.group(i)) for i in range(1, 5)]
        return [(box[2] - box[0]) / 72.0, (box[3] - box[1]) / 72.0], box
    except (ValueError, ZeroDivisionError):
        return None


def inspect_pdf(path, settings, add):
    with open(path, "rb") as handle:
        data = handle.read()
    add("pdf_header", True, data.startswith(b"%PDF-"), data[:16].decode("latin-1", "replace"))
    stripped = data.rstrip()
    add("pdf_eof", True, stripped.endswith(b"%%EOF"), stripped[-16:].decode("latin-1", "replace"))
    box = pdf_media_box(data)
    add("pdf_media_box_dimensions", True,
        box is not None and close_to(box[0][0], settings["width_in"], 0.02) and
        close_to(box[0][1], settings["height_in"], 0.02),
        {"physical_inches": box[0], "media_box_points": box[1],
         "required_inches": [settings["width_in"], settings["height_in"]]} if box else None,
        None if box else "MediaBox was absent, indirect, or not safely parseable.")
    markers = sorted(set(match.group(0).decode("ascii") for match in re.finditer(rb"/FontFile(?:2|3)?\b", data)))
    declared_fonts = pdf_declared_fonts(data)
    add("pdf_requested_font_identity", settings["font_family"] is not None,
        requested_font_matches(settings["font_family"], declared_fonts),
        {"requested": settings["font_family"], "declared_BaseFont": declared_fonts},
        "Specific requested families must match an actual BaseFont declaration after subset-prefix normalization.")
    embedded_required = settings["require_embedded_fonts"]
    add("pdf_font_embedding_markers", embedded_required, bool(markers) if embedded_required else (True if markers else None),
        {"font_file_markers": markers},
        "Marker scan only, not a complete font audit. Null means no marker was measurable and embedding was not explicitly required.")
    if settings["color_mode"] is not None:
        add("pdf_color_mode", True, None, None,
            "A vector PDF color mode was requested, but this lightweight preflight cannot reliably measure all object color spaces; external prepress validation is required.")


def inspect_eps(path, settings, add):
    with open(path, "rb") as handle:
        data = handle.read()
    first = data[:256].decode("latin-1", "replace")
    add("eps_header", True, data.startswith(b"%!PS-Adobe") and "EPSF-" in first, first.splitlines()[0] if first else "")
    add("eps_eof", True, b"%%EOF" in data[-2048:], data.rstrip()[-16:].decode("latin-1", "replace"))
    match = re.search(rb"^%%HiResBoundingBox:\s*([-+0-9.]+)\s+([-+0-9.]+)\s+([-+0-9.]+)\s+([-+0-9.]+)", data, re.M)
    add("eps_bounding_box", True, re.search(rb"^%%BoundingBox:\s*-?\d+\s+-?\d+\s+-?\d+\s+-?\d+", data, re.M) is not None,
        "%%BoundingBox" if re.search(rb"^%%BoundingBox:", data, re.M) else None)
    kind = "HiResBoundingBox"
    if not match:
        match = re.search(rb"^%%BoundingBox:\s*(-?\d+)\s+(-?\d+)\s+(-?\d+)\s+(-?\d+)", data, re.M)
        kind = "BoundingBox"
    physical = None
    box = None
    if match:
        box = [float(match.group(i)) for i in range(1, 5)]
        physical = [(box[2] - box[0]) / 72.0, (box[3] - box[1]) / 72.0]
    add("eps_bounding_box_dimensions", True,
        physical is not None and close_to(physical[0], settings["width_in"], 0.02) and
        close_to(physical[1], settings["height_in"], 0.02),
        {"physical_inches": physical, "bounding_box_points": box, "kind": kind,
         "required_inches": [settings["width_in"], settings["height_in"]]} if box else None)
    declared_fonts = eps_declared_fonts(data)
    add("eps_requested_font_identity", settings["font_family"] is not None,
        requested_font_matches(settings["font_family"], declared_fonts),
        {"requested": settings["font_family"], "declared_fonts": declared_fonts},
        "Specific requested families must match an actual EPS font declaration.")
    add("eps_no_transparency", True, not settings["transparent"],
        {"transparent_requested": settings["transparent"]},
        "EPS transparency requests are rejected before export.")
    if settings["color_mode"] is not None:
        add("eps_color_mode", True, None, None,
            "A vector EPS color mode was requested, but this lightweight preflight cannot reliably measure all object color spaces; external prepress validation is required.")


def remove_temporary(path):
    """Best-effort cleanup tolerant of transient Windows indexer file locks."""
    if not path:
        return
    for attempt in range(10):
        if not os.path.exists(path):
            return
        try:
            os.remove(path)
            return
        except OSError:
            if attempt < 9:
                time.sleep(0.03)


def export_artwork(config_path, script_path, output_dir):
    output_dir = os.path.abspath(output_dir)
    os.makedirs(output_dir, exist_ok=True)
    preflight_path = os.path.join(output_dir, "preflight.json")
    checks = []
    errors = []
    output_path = None
    source_tiff = None
    figure = None

    def add(name, required, passed, measured, note=None):
        checks.append({"name": name, "required": bool(required), "measured": measured,
                       "pass": passed if passed is None else bool(passed),
                       **({"note": note} if note else {})})

    settings = None
    try:
        config = read_json(config_path)
        if not isinstance(config, dict):
            raise ValueError("requirements JSON root must be an object")
        settings = normalize_settings(config)
        output_path = os.path.realpath(os.path.join(output_dir, settings["file_name"]))
        if os.path.commonpath([os.path.realpath(output_dir), output_path]) != os.path.realpath(output_dir):
            raise ValueError("output path escapes output directory")
        import matplotlib
        matplotlib.use("Agg", force=False)
        font_info = validate_requested_font(settings)
        add("requested_font_available", settings["font_family"] is not None, True, font_info,
            "Resolved with fallback_to_default=False before figure export." if font_info else "No font family was requested.")
        with matplotlib.rc_context(rc=rc_params(settings)):
            figure = load_figure(script_path)
            figure.set_size_inches(settings["width_in"], settings["height_in"], forward=True)
            save_kwargs = {"format": settings["format"], "dpi": settings["dpi"],
                           "transparent": settings["transparent"]}
            if settings["format"] == "tiff" and settings["compression"]:
                save_kwargs["pil_kwargs"] = {"compression": PILLOW_COMPRESSION[settings["compression"]]}
            save_target = output_path
            if settings["format"] == "tiff":
                source_tiff = output_path + ".matplotlib-" + uuid.uuid4().hex + ".tiff"
                save_target = source_tiff
            figure.savefig(save_target, **save_kwargs)
        rendered_path = source_tiff if settings["format"] == "tiff" else output_path
        if not os.path.isfile(rendered_path) or os.path.getsize(rendered_path) <= 0:
            raise OSError("savefig did not create a non-empty output")
        # Some matplotlib backends end EPS at showpage.  Add the standard DSC EOF
        # comment when absent; this changes no drawing operators or bounding box.
        if settings["format"] == "eps":
            with open(output_path, "rb") as handle:
                eps_tail = handle.read()[-2048:]
            if b"%%EOF" not in eps_tail:
                with open(output_path, "ab") as handle:
                    handle.write(b"\n%%EOF\n")
        # Normalize TIFF through Pillow so mode, DPI and compression are measured
        # from an explicitly encoded file rather than trusting backend defaults.
        if settings["format"] == "tiff":
            from PIL import Image
            with Image.open(source_tiff) as image:
                image.load()
                target_mode = settings["color_mode"] or ("RGBA" if image.mode == "P" else image.mode)
                converted = Image.frombytes(target_mode, image.size,
                                            image.convert(target_mode).tobytes())
            save_compression = PILLOW_COMPRESSION[settings["compression"] or "none"]
            try:
                converted.save(output_path, format="TIFF", dpi=(settings["dpi"], settings["dpi"]),
                               compression=save_compression)
            finally:
                converted.close()
                remove_temporary(source_tiff)
                if not os.path.exists(source_tiff):
                    source_tiff = None
        add("export_completed", True, True, {"path": output_path, "bytes": os.path.getsize(output_path)})
        if settings["format"] == "tiff":
            inspect_tiff(output_path, settings, add)
        elif settings["format"] == "pdf":
            inspect_pdf(output_path, settings, add)
        else:
            inspect_eps(output_path, settings, add)
        size = os.path.getsize(output_path)
        add("maximum_file_bytes", settings["max_bytes"] is not None,
            settings["max_bytes"] is None or size <= settings["max_bytes"],
            {"bytes": size, "max_bytes": settings["max_bytes"]},
            None if settings["max_bytes"] is not None else "No maximum file size was requested.")
    except Exception as exc:
        errors.append({"stage": "export_or_preflight", "type": type(exc).__name__, "message": str(exc),
                       "traceback": traceback.format_exc()})
        if not any(item["name"] == "export_completed" for item in checks):
            add("export_completed", True, False, {"path": output_path}, str(exc))
    finally:
        if source_tiff and os.path.exists(source_tiff):
            remove_temporary(source_tiff)
        if figure is not None:
            try:
                import matplotlib.pyplot as plt
                plt.close(figure)
            except Exception:
                pass
    required_pass = all(item["pass"] is True for item in checks if item["required"])
    report = {
        "all_pass": not errors and required_pass and any(item["name"] == "export_completed" and item["pass"] for item in checks),
        "requirements": os.path.abspath(config_path), "figure_script": os.path.abspath(script_path),
        "output_directory": output_dir, "output_file": output_path,
        "resolved_settings": settings, "checks": checks, "errors": errors,
        "unexecuted_checks": [
            {"name": "visual_review", "executed": False, "pass": None,
             "note": "Agent must visually inspect the real exported artwork; export preflight does not assess aesthetics or scientific correctness."},
            {"name": "LibreOffice_validation", "executed": False, "pass": None,
             "note": "LibreOffice was not invoked and no compatibility claim is made."},
            {"name": "Acrobat_preflight", "executed": False, "pass": None,
             "note": "Adobe Acrobat was not invoked and no Acrobat preflight claim is made."},
        ],
    }
    write_json(preflight_path, report)
    return report


def _self_test():
    with tempfile.TemporaryDirectory(prefix="export_artwork_selftest_") as tmp:
        source = os.path.join(tmp, "synthetic_figure.py")
        with open(source, "w", encoding="utf-8") as handle:
            handle.write(
                "import matplotlib.pyplot as plt\n"
                "def make_figure():\n"
                "    fig, ax = plt.subplots(figsize=(2.0, 1.5))\n"
                "    ax.plot([0, 1, 2], [0, 1, 0], color='#2255AA')\n"
                "    ax.set_title('Synthetic 25 C')\n"
                "    ax.set_xlabel('x (a.u.)')\n"
                "    return fig\n")
        results = {}
        specifications = {
            "tiff": {"file_name": "synthetic.tiff", "format": "tiff", "width": 2, "height": 1.5,
                     "units": "in", "dpi": 120, "color_mode": "RGB", "compression": "lzw",
                     "font": {"family": "DejaVu Sans", "size": 8}, "line_width": 0.8,
                     "max_bytes": 2000000, "transparent": False},
            "pdf": {"file_name": "synthetic.pdf", "format": "pdf", "size": {"width": 50.8, "height": 38.1, "units": "mm"},
                    "font": {"family": "DejaVu Sans", "embed": True}},
            "eps": {"file_name": "synthetic.eps", "format": "eps", "figsize": [2, 1.5], "transparent": False},
        }
        for fmt, config in specifications.items():
            directory = os.path.join(tmp, fmt)
            config_path = os.path.join(tmp, fmt + ".json")
            write_json(config_path, config)
            report = export_artwork(config_path, source, directory)
            assert report["all_pass"], json.dumps(report, ensure_ascii=False)
            assert os.path.getsize(os.path.join(directory, config["file_name"])) > 0
            results[fmt] = True
        bad = {"file_name": "bad.eps", "format": "eps", "figsize": [2, 1.5], "transparent": True}
        bad_path = os.path.join(tmp, "bad.json")
        write_json(bad_path, bad)
        failed = export_artwork(bad_path, source, os.path.join(tmp, "bad"))
        assert not failed["all_pass"] and failed["errors"]
        assert os.path.isfile(os.path.join(tmp, "bad", "preflight.json"))
        print(json.dumps({"ok": True, "formats_passed": results, "failure_config_detected": True,
                          "visual_review_executed": False, "external_prepress_executed": False}, ensure_ascii=False, indent=2))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Export make_figure() with real TIFF/PDF/EPS preflight")
    parser.add_argument("requirements", nargs="?", help="requirements JSON")
    parser.add_argument("figure_script", nargs="?", help="Python file defining make_figure()")
    parser.add_argument("output_directory", nargs="?")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args(argv)
    if args.self_test:
        if args.requirements or args.figure_script or args.output_directory:
            parser.error("--self-test does not accept positional arguments")
        try:
            return _self_test()
        except Exception as exc:
            print(json.dumps({"ok": False, "error": str(exc), "traceback": traceback.format_exc()}, ensure_ascii=False, indent=2))
            return 1
    if not (args.requirements and args.figure_script and args.output_directory):
        parser.error("requirements.json, figure_script.py and output_directory are required")
    try:
        report = export_artwork(args.requirements, args.figure_script, args.output_directory)
    except Exception as exc:
        # Last-resort fallback, including invalid output/configuration errors not caught above.
        report = {"all_pass": False, "checks": [{"name": "export_completed", "required": True, "measured": None, "pass": False}],
                  "errors": [{"stage": "fatal", "type": type(exc).__name__, "message": str(exc)}],
                  "unexecuted_checks": [{"name": "visual_review", "executed": False, "pass": None}]}
        try:
            os.makedirs(args.output_directory, exist_ok=True)
            write_json(os.path.join(args.output_directory, "preflight.json"), report)
        except Exception as write_exc:
            report["errors"].append({"stage": "write_preflight", "message": str(write_exc)})
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return 0 if report["all_pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
