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
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
import uuid
import zlib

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
    require_render = pick(config, ("require_render", "render_required"), False)
    if not isinstance(require_render, bool):
        raise ValueError("require_render must be boolean")
    max_edge_ink_fraction = pick(config, ("max_edge_ink_fraction", "maximum_edge_ink_fraction"))
    if max_edge_ink_fraction is not None:
        if (isinstance(max_edge_ink_fraction, bool) or
                not isinstance(max_edge_ink_fraction, (int, float)) or
                not math.isfinite(float(max_edge_ink_fraction)) or
                not 0 <= float(max_edge_ink_fraction) <= 1):
            raise ValueError("max_edge_ink_fraction must be a finite number between 0 and 1")
        max_edge_ink_fraction = float(max_edge_ink_fraction)
    require_glyph_coverage = pick(config, ("require_glyph_coverage", "glyph_coverage_required"), False)
    if not isinstance(require_glyph_coverage, bool):
        raise ValueError("require_glyph_coverage must be boolean")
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
            "font_size": font_size, "require_embedded_fonts": embedded, "line_width": line_width,
            "require_render": require_render, "max_edge_ink_fraction": max_edge_ink_fraction,
            "require_glyph_coverage": require_glyph_coverage}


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


def figure_text_values(figure):
    """Collect every realized Matplotlib Text artist, including annotations and tables."""
    from matplotlib.text import Text
    values = []
    try:
        artists = figure.findobj(match=Text, include_self=True)
    except Exception:
        artists = list(figure.texts)
        for axes in figure.axes:
            artists.extend(axes.texts)
    for index, text_artist in enumerate(artists):
        try:
            value = text_artist.get_text()
        except Exception:
            continue
        if value:
            values.append({"origin": "matplotlib.Text[%d]" % index, "text": str(value)})
    return values


def inspect_glyph_coverage(figure, font_info, settings, add, add_unexecuted):
    """Check actual text codepoints against the requested font's real cmap."""
    name = "font_glyph_coverage"
    required_setting = settings["require_glyph_coverage"]
    if not font_info:
        add_unexecuted(name, "No specific font family was requested, so no pre-export font path was available.",
                       {"require_glyph_coverage": required_setting})
        if required_setting:
            add(name, True, False, {"executed": False, "reason": "no requested font path"},
                "require_glyph_coverage=true requires a resolvable requested font.")
        return
    try:
        from fontTools.ttLib import TTFont
    except (ImportError, ModuleNotFoundError) as exc:
        add_unexecuted(name, "fontTools is unavailable; glyph coverage was not claimed.",
                       {"font_path": font_info["path"], "error": str(exc),
                        "require_glyph_coverage": required_setting})
        if required_setting:
            add(name, True, False, {"executed": False, "font_path": font_info["path"]},
                "fontTools is required when require_glyph_coverage=true.")
        return
    texts = figure_text_values(figure)
    try:
        font = TTFont(font_info["path"], lazy=True)
        try:
            cmap = font.getBestCmap() or {}
            codepoints = set(cmap)
        finally:
            font.close()
    except Exception as exc:
        add_unexecuted(name, "The requested font could not be parsed for glyph coverage: %s" % exc,
                       {"font_path": font_info["path"], "require_glyph_coverage": required_setting})
        add(name, True, False, {"executed": False, "font_path": font_info["path"],
                                "error": "%s: %s" % (type(exc).__name__, str(exc))},
            "A requested font whose cmap cannot be read has not passed glyph coverage.")
        return
    missing = {}
    for item in texts:
        for character in item["text"]:
            if character in "\r\n\t" or ord(character) in codepoints:
                continue
            row = missing.setdefault(character, {"character": character,
                                                  "codepoint": "U+%04X" % ord(character),
                                                  "origins": []})
            if item["origin"] not in row["origins"]:
                row["origins"].append(item["origin"])
    missing_rows = sorted(missing.values(), key=lambda row: ord(row["character"]))
    add(name, True, not missing_rows,
        {"executed": True, "font_path": font_info["path"], "font_family": font_info["resolved"],
         "cmap_codepoints": len(codepoints), "text_objects": texts,
         "missing_characters": missing_rows},
        "Missing characters are required-check failures; no fallback glyph coverage is assumed.")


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


def strip_pdf_text_and_comments(data):
    """Blank PDF literal/hex strings and comments while preserving operators."""
    output = bytearray(data)
    index = 0
    length = len(data)
    while index < length:
        byte = data[index]
        if byte == 37:  # % comment
            end = index + 1
            while end < length and data[end] not in (10, 13):
                output[end] = 32
                end += 1
            output[index] = 32
            index = end
            continue
        if byte == 40:  # (literal string), including nesting and escapes
            depth = 1
            end = index + 1
            output[index] = 32
            while end < length and depth:
                current = data[end]
                output[end] = 32 if current not in (10, 13) else current
                if current == 92:  # backslash escape
                    end += 1
                    if end < length:
                        output[end] = 32 if data[end] not in (10, 13) else data[end]
                elif current == 40:
                    depth += 1
                elif current == 41:
                    depth -= 1
                end += 1
            index = end
            continue
        if byte == 60 and index + 1 < length and data[index + 1] != 60:  # <hex string>
            end = data.find(b">", index + 1)
            end = length - 1 if end < 0 else end
            for position in range(index, end + 1):
                if output[position] not in (10, 13):
                    output[position] = 32
            index = end + 1
            continue
        index += 1
    # Inline image bytes are not page operators. This conservative removal also
    # prevents accidental rg/k tokens in BI...ID...EI payloads.
    return re.sub(rb"(?<![A-Za-z0-9])BI\b.*?\bID\b.*?\bEI(?![A-Za-z0-9])",
                  lambda match: re.sub(rb"[^\r\n]", b" ", match.group(0)),
                  bytes(output), flags=re.S)


def vector_color_measurements(data, fmt):
    """Measure color spaces in vector dictionaries and sanitized drawing streams."""
    markers = {}
    spaces = set()
    if fmt == "pdf":
        non_stream_data = re.sub(rb"stream(?:\r\n|\n|\r).*?endstream", b"stream endstream", data, flags=re.S)
        scan_parts = [non_stream_data]
    else:
        scan_parts = [data]
    operator_parts = []
    inflated_streams = 0
    inflated_bytes = 0
    stream_errors = 0
    if fmt == "pdf":
        # Matplotlib commonly writes RGB content as Flate-compressed rg/RG
        # operators without a literal /DeviceRGB resource token.  Decode those
        # real streams with a strict size cap rather than guessing from the header.
        for match in list(re.finditer(rb"stream(?:\r\n|\n|\r)", data))[:256]:
            start = match.end()
            end = data.find(b"endstream", start)
            if end < 0:
                continue
            raw = data[start:end].rstrip(b"\r\n")
            object_start = data.rfind(b"obj", 0, match.start())
            dictionary = data[object_start:match.start()] if object_start >= 0 else data[max(0, match.start() - 1024):match.start()]
            # Font/image/metadata streams are binary payloads, not page drawing operators.
            is_drawing_stream = not re.search(rb"/Length[123]\b|/Subtype\s*/Image\b|/Type\s*/(?:Metadata|CMap)\b", dictionary)
            try:
                inflater = zlib.decompressobj()
                decoded = inflater.decompress(raw, 32 * 1024 * 1024)
                if inflater.unconsumed_tail or not decoded:
                    continue
                if inflated_bytes + len(decoded) > 64 * 1024 * 1024:
                    break
                if is_drawing_stream:
                    sanitized = strip_pdf_text_and_comments(decoded)
                    scan_parts.append(sanitized)
                    operator_parts.append(sanitized)
                inflated_streams += 1
                inflated_bytes += len(decoded)
            except zlib.error:
                stream_errors += 1
                if is_drawing_stream and b"/Filter" not in dictionary and raw:
                    sanitized = strip_pdf_text_and_comments(raw)
                    scan_parts.append(sanitized)
                    operator_parts.append(sanitized)
    scan_data = strip_pdf_text_and_comments(b"\n".join(scan_parts))
    for token in (b"DeviceRGB", b"DeviceCMYK", b"DeviceGray", b"CalRGB", b"CalGray",
                  b"ICCBased", b"Lab", b"Indexed", b"Separation", b"DeviceN"):
        count = len(re.findall(rb"/" + token + rb"\b", scan_data))
        if count:
            name = token.decode("ascii")
            markers[name] = count
            if name != "ICCBased":
                spaces.add(name)
    icc_components = []
    if markers.get("ICCBased"):
        for raw in re.findall(rb"/N\s+([134])\b", scan_data):
            value = int(raw)
            if value not in icc_components:
                icc_components.append(value)
        for value in icc_components:
            spaces.add({1: "ICCBased_Gray", 3: "ICCBased_RGB", 4: "ICCBased_CMYK"}[value])
        if not icc_components:
            spaces.add("ICCBased_unknown")
    operator_counts = {}
    if fmt == "eps":
        operators = {b"setrgbcolor": "DeviceRGB", b"setcmykcolor": "DeviceCMYK",
                     b"setgray": "DeviceGray"}
    else:
        operators = {b"rg": "DeviceRGB", b"RG": "DeviceRGB",
                     b"k": "DeviceCMYK", b"K": "DeviceCMYK",
                     b"g": "DeviceGray", b"G": "DeviceGray"}
    operator_data = scan_data if fmt == "eps" else b"\n".join(operator_parts)
    for operator, name in operators.items():
        count = len(re.findall(rb"(?<![A-Za-z0-9/])" + operator + rb"(?![A-Za-z0-9])", operator_data))
        if count:
            operator_counts[operator.decode("ascii")] = count
            spaces.add(name)
    return {"spaces": sorted(spaces), "markers": markers, "color_operators": operator_counts,
            "icc_components": sorted(icc_components), "bytes_scanned": len(data),
            "inflated_streams": inflated_streams, "inflated_bytes": inflated_bytes,
            "stream_errors": stream_errors}


def requested_color_matches(mode, measured):
    primary = {
        "RGB": {"DeviceRGB", "ICCBased_RGB", "CalRGB"},
        "L": {"DeviceGray", "ICCBased_Gray", "CalGray"},
        "CMYK": {"DeviceCMYK", "ICCBased_CMYK"},
    }.get(mode)
    gray = {"DeviceGray", "ICCBased_Gray", "CalGray"}
    # Black/gray text is legitimate inside RGB and CMYK artwork. The requested
    # primary space must nevertheless be present and no competing primary is allowed.
    allowed = primary if mode == "L" else set(primary or set()) | gray
    actual = set(measured["spaces"])
    return bool(primary and actual and actual.issubset(allowed) and actual.intersection(primary))


def find_pdftoppm():
    return shutil.which("pdftoppm")


def find_ghostscript():
    for name in ("gs", "gswin64c", "gswin32c", "gswin64", "gswin32"):
        path = shutil.which(name)
        if path:
            return path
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
        colors = vector_color_measurements(data, "pdf")
        colors["requested"] = settings["color_mode"]
        add("pdf_color_mode", True, requested_color_matches(settings["color_mode"], colors), colors,
            "Measured from color-space resources and drawing content streams. Gray text is allowed with RGB/CMYK; the requested primary space must be present and competing primary spaces fail.")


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
        colors = vector_color_measurements(data, "eps")
        colors["requested"] = settings["color_mode"]
        add("eps_color_mode", True, requested_color_matches(settings["color_mode"], colors), colors,
            "Measured from Device* tokens and setrgbcolor/setcmykcolor/setgray operators in the actual EPS bytes; no label-only conversion is accepted.")


def convert_vector_color_if_needed(path, settings, add, add_unexecuted, errors):
    """Use Ghostscript's vector writers only when measured colors do not match."""
    fmt = settings["format"]
    mode = settings["color_mode"]
    if fmt not in ("pdf", "eps") or mode is None:
        return
    with open(path, "rb") as handle:
        before = vector_color_measurements(handle.read(), fmt)
    if requested_color_matches(mode, before):
        return
    name = fmt + "_color_conversion"
    gs = find_ghostscript()
    if not gs:
        add_unexecuted(name,
                       "Ghostscript was not found; requested vector color conversion was not executed and the original file was retained.",
                       {"requested": mode, "before": before, "tool": None})
        return
    strategies = {"RGB": ("RGB", "/DeviceRGB"), "L": ("Gray", "/DeviceGray"),
                  "CMYK": ("CMYK", "/DeviceCMYK")}
    if mode not in strategies:
        add(name, True, False, {"requested": mode, "before": before, "tool": gs},
            "This vector color request has no honest pdfwrite/eps2write conversion strategy.")
        return
    strategy, process_model = strategies[mode]
    device = "pdfwrite" if fmt == "pdf" else "eps2write"
    try:
        with tempfile.TemporaryDirectory(prefix="artwork_color_conversion_") as temporary_dir:
            converted = os.path.join(temporary_dir, "converted." + fmt)
            output_argument = "-sOutputFile=" + converted
            command = [gs, "-dSAFER", "-dBATCH", "-dNOPAUSE", "-dQUIET",
                       "-sDEVICE=" + device, "-dAutoRotatePages=/None",
                       "-sColorConversionStrategy=" + strategy,
                       "-dProcessColorModel=" + process_model,
                       "-dEmbedAllFonts=true", output_argument, path]
            try:
                process = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                         text=True, encoding="utf-8", errors="replace", timeout=120)
                returncode = process.returncode
                stdout = process.stdout[-4000:]
                stderr = process.stderr[-4000:]
            except Exception as exc:
                add(name, True, False, {"executed": True, "command": command, "tool": gs,
                                        "requested": mode, "before": before,
                                        "error": "%s: %s" % (type(exc).__name__, str(exc))},
                    "Ghostscript conversion did not produce a validated replacement; original vector retained.")
                errors.append({"stage": name, "type": type(exc).__name__, "message": str(exc),
                               "traceback": traceback.format_exc()})
                return
            exists = os.path.isfile(converted)
            size = os.path.getsize(converted) if exists else 0
            measured = {"executed": True, "command": command, "tool": gs, "device": device,
                        "requested": mode, "before": before, "returncode": returncode,
                        "stdout_tail": stdout, "stderr_tail": stderr,
                        "output_exists": exists, "output_bytes": size}
            if returncode != 0 or not exists or size <= 0:
                add(name, True, False, measured,
                    "Ghostscript return code and non-empty output checks failed; original vector retained.")
                errors.append({"stage": name, "type": "ColorConversionError",
                               "message": "Ghostscript failed with return code %r; output bytes=%d" % (returncode, size)})
                return
            with open(converted, "rb") as handle:
                after = vector_color_measurements(handle.read(), fmt)
            measured["after"] = after
            if not requested_color_matches(mode, after):
                add(name, True, False, measured,
                    "The converted file's measured color spaces still do not match; original vector retained.")
                errors.append({"stage": name, "type": "ColorConversionError",
                               "message": "Converted vector colors do not match requested %s" % mode})
                return
            os.replace(converted, path)
            add(name, True, True, measured,
                "Ghostscript %s preserved a vector workflow; the replacement was accepted only after byte-level color verification." % device)
    except Exception as exc:
        add(name, True, False, {"executed": True, "tool": gs, "requested": mode, "before": before,
                                "error": "%s: %s" % (type(exc).__name__, str(exc))},
            "Vector color conversion failed; no success is claimed.")
        errors.append({"stage": name, "type": type(exc).__name__, "message": str(exc),
                       "traceback": traceback.format_exc()})


def analyze_rendered_image(path):
    """Return objective ink measurements after compositing transparency on white."""
    from PIL import Image, ImageChops
    with Image.open(path) as image:
        image.load()
        source_format = image.format
        source_mode = image.mode
        rgba = image.convert("RGBA")
    try:
        white = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        white.alpha_composite(rgba)
        rgb = white.convert("RGB")
        difference = ImageChops.difference(rgb, Image.new("RGB", rgb.size, (255, 255, 255)))
        content_bbox = difference.getbbox()
        mask = difference.convert("L").point(lambda value: 255 if value else 0)
        histogram = mask.histogram()
        ink_pixels = histogram[255]
        width, height = mask.size
        pixels = mask.load()
        edge_total = 0
        edge_ink = 0
        if width and height:
            coordinates = set()
            coordinates.update((x, 0) for x in range(width))
            coordinates.update((x, height - 1) for x in range(width))
            coordinates.update((0, y) for y in range(height))
            coordinates.update((width - 1, y) for y in range(height))
            edge_total = len(coordinates)
            edge_ink = sum(1 for x, y in coordinates if pixels[x, y])
        return {"pillow_readable": True, "source_format": source_format, "source_mode": source_mode,
                "pixels": [width, height], "content_bbox": list(content_bbox) if content_bbox else None,
                "ink_pixels": ink_pixels, "ink_fraction": ink_pixels / float(width * height) if width and height else 0.0,
                "nonblank": bool(content_bbox and ink_pixels),
                "edge_ink_pixels": edge_ink, "edge_pixel_count": edge_total,
                "edge_ink_fraction": edge_ink / float(edge_total) if edge_total else 0.0}
    finally:
        rgba.close()


def render_artwork(path, settings, add, add_unexecuted, errors):
    """Really render vector output (or load TIFF) and reject blank/failed renders."""
    fmt = settings["format"]
    name = fmt + "_render"
    required_setting = settings["require_render"]
    if fmt == "tiff":
        try:
            measured = analyze_rendered_image(path)
            measured.update({"executed": True, "renderer": "Pillow", "output_bytes": os.path.getsize(path)})
            add(name, True, measured["nonblank"], measured,
                "TIFF was loaded with Pillow and checked for actual non-white ink.")
            threshold = settings["max_edge_ink_fraction"]
            add("tiff_render_edge_ink", threshold is not None,
                measured["edge_ink_fraction"] <= threshold if threshold is not None else None,
                {"edge_ink_fraction": measured["edge_ink_fraction"], "max_edge_ink_fraction": threshold},
                "Informational unless max_edge_ink_fraction is configured.")
        except Exception as exc:
            add(name, True, False, {"executed": True, "renderer": "Pillow",
                                    "error": "%s: %s" % (type(exc).__name__, str(exc))},
                "TIFF Pillow load or ink analysis failed.")
            errors.append({"stage": name, "type": type(exc).__name__, "message": str(exc),
                           "traceback": traceback.format_exc()})
        return

    pdftoppm = find_pdftoppm() if fmt == "pdf" else None
    gs = find_ghostscript()
    tool = pdftoppm or gs
    if not tool:
        measured = {"executed": False, "renderer": None, "pdftoppm": pdftoppm, "ghostscript": gs}
        add(name, required_setting, False if required_setting else None, measured,
            "No rendering tool was available; rendering is unexecuted, not passed.")
        add_unexecuted(name, "Neither the preferred PDF renderer nor Ghostscript was available." if fmt == "pdf"
                       else "Ghostscript was not available for EPS rendering.", measured)
        return

    try:
        with tempfile.TemporaryDirectory(prefix="artwork_render_") as temporary_dir:
            prefix = os.path.join(temporary_dir, "first-page")
            rendered = prefix + ".png"
            if pdftoppm:
                command = [pdftoppm, "-f", "1", "-l", "1", "-singlefile", "-png", "-r", "150", path, prefix]
                renderer = "pdftoppm"
            else:
                rendered = os.path.join(temporary_dir, "first-page.png")
                command = [gs, "-dSAFER", "-dBATCH", "-dNOPAUSE", "-dQUIET", "-sDEVICE=png16m", "-r150"]
                if fmt == "eps":
                    command.append("-dEPSCrop")
                else:
                    command.extend(["-dFirstPage=1", "-dLastPage=1"])
                command.extend(["-sOutputFile=" + rendered, path])
                renderer = "ghostscript"
            try:
                process = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                         text=True, encoding="utf-8", errors="replace", timeout=120)
                returncode = process.returncode
                stdout = process.stdout[-4000:]
                stderr = process.stderr[-4000:]
            except Exception as exc:
                add(name, True, False, {"executed": True, "renderer": renderer, "command": command,
                                        "error": "%s: %s" % (type(exc).__name__, str(exc))},
                    "The renderer was present and invoked, but execution failed.")
                errors.append({"stage": name, "type": type(exc).__name__, "message": str(exc),
                               "traceback": traceback.format_exc()})
                return
            exists = os.path.isfile(rendered)
            size = os.path.getsize(rendered) if exists else 0
            measured = {"executed": True, "renderer": renderer, "command": command,
                        "returncode": returncode, "stdout_tail": stdout, "stderr_tail": stderr,
                        "output_exists": exists, "output_bytes": size, "pillow_readable": False}
            if returncode != 0 or not exists or size <= 0:
                add(name, True, False, measured,
                    "Renderer return code, output existence and non-empty file checks are mandatory.")
                errors.append({"stage": name, "type": "RenderError",
                               "message": "%s returned %r; rendered output bytes=%d" % (renderer, returncode, size)})
                return
            try:
                measured.update(analyze_rendered_image(rendered))
            except Exception as exc:
                measured["error"] = "%s: %s" % (type(exc).__name__, str(exc))
                add(name, True, False, measured, "The rendered PNG was not readable by Pillow.")
                errors.append({"stage": name, "type": type(exc).__name__, "message": str(exc),
                               "traceback": traceback.format_exc()})
                return
            add(name, True, measured["nonblank"], measured,
                "The first page was really rendered; a non-empty readable image must contain non-white ink.")
            threshold = settings["max_edge_ink_fraction"]
            add(fmt + "_render_edge_ink", threshold is not None,
                measured["edge_ink_fraction"] <= threshold if threshold is not None else None,
                {"edge_ink_fraction": measured["edge_ink_fraction"], "max_edge_ink_fraction": threshold},
                "Outer-pixel ink is informational unless max_edge_ink_fraction is configured; no default threshold rejects artwork.")
    except Exception as exc:
        add(name, True, False, {"executed": True, "renderer": tool,
                                "error": "%s: %s" % (type(exc).__name__, str(exc))},
            "Render setup, execution or cleanup failed; no rendered pass is claimed.")
        errors.append({"stage": name, "type": type(exc).__name__, "message": str(exc),
                       "traceback": traceback.format_exc()})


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
    unexecuted_checks = [
        {"name": "visual_review", "executed": False, "pass": None,
         "note": "Agent must visually inspect the real exported artwork; export preflight does not assess aesthetics or scientific correctness."},
        {"name": "LibreOffice_validation", "executed": False, "pass": None,
         "note": "LibreOffice was not invoked and no compatibility claim is made."},
        {"name": "Acrobat_preflight", "executed": False, "pass": None,
         "note": "Adobe Acrobat was not invoked and no Acrobat preflight claim is made."},
    ]
    output_path = None
    source_tiff = None
    figure = None

    def add(name, required, passed, measured, note=None):
        checks.append({"name": name, "required": bool(required), "measured": measured,
                       "pass": passed if passed is None else bool(passed),
                       **({"note": note} if note else {})})

    def add_unexecuted(name, note, measured=None):
        item = {"name": name, "executed": False, "pass": None, "note": note}
        if measured is not None:
            item["measured"] = measured
        unexecuted_checks.append(item)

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
            # Realize automatic tick labels before collecting the Figure's actual text.
            figure.canvas.draw()
            inspect_glyph_coverage(figure, font_info, settings, add, add_unexecuted)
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
        convert_vector_color_if_needed(output_path, settings, add, add_unexecuted, errors)
        if settings["format"] == "tiff":
            inspect_tiff(output_path, settings, add)
        elif settings["format"] == "pdf":
            inspect_pdf(output_path, settings, add)
        else:
            inspect_eps(output_path, settings, add)
        render_artwork(output_path, settings, add, add_unexecuted, errors)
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
        "unexecuted_checks": unexecuted_checks,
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
