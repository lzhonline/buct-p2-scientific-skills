#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build a literal label plan and audit Agent-supplied visual observations.

No translation or OCR is performed.  ``plan`` copies replacement/bilingual text
from case.json, JSON task files, JSON fenced blocks, or explicit Markdown tables.
``verify`` compares Unicode strings exactly; it cannot prove that an observation
was truthful, so the Agent must still inspect the real rendered output.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sys
import tempfile
import xml.etree.ElementTree as ET

SOURCE_KEYS = ("source", "original", "from", "current", "incorrect", "before", "old", "原文", "错误文字")
TARGET_KEYS = ("expected", "target", "to", "corrected", "replacement", "after", "new", "text", "修正后", "目标文字")
ID_KEYS = ("id", "label_id", "key", "name")
COLLECTION_KEYS = {
    "replacements", "replacement_table", "label_replacements", "text_replacements",
    "corrections", "label_map", "labels", "bilingual", "bilingual_labels",
    "translations", "translation_table", "zh_en", "en_zh", "label_plan",
}
TARGET_LANGUAGE_KEYS = {"target_language", "target_languages", "output_language", "output_languages"}
LANGUAGE_ALIASES = {
    "zh": "zh", "zh-cn": "zh", "zh_cn": "zh", "chinese": "zh", "中文": "zh", "中": "zh",
    "en": "en", "en-us": "en", "en_us": "en", "english": "en", "英文": "en", "英语": "en", "英": "en",
}


def read_json(path):
    with open(path, "r", encoding="utf-8-sig") as handle:
        return json.load(handle)


def write_json(path, value):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2, allow_nan=False)
        handle.write("\n")


def language(value):
    if not isinstance(value, str):
        return None
    token = value.strip().lower()
    if token in (" bilingual", "bilingual", "中英双语", "双语", "zh+en", "en+zh",
                 "chinese and english", "english and chinese", "中文和英文", "英文和中文"):
        return "bilingual"
    return LANGUAGE_ALIASES.get(token)


def languages_from(value):
    if isinstance(value, str):
        lang = language(value)
        return ["zh", "en"] if lang == "bilingual" else ([lang] if lang else [])
    if isinstance(value, list):
        result = []
        for item in value:
            for lang in languages_from(item):
                if lang not in result:
                    result.append(lang)
        return result
    return []


def walk_named(value, names):
    if isinstance(value, dict):
        for key, child in value.items():
            if str(key).lower() in names:
                yield child
            yield from walk_named(child, names)
    elif isinstance(value, list):
        for child in value:
            yield from walk_named(child, names)


def first_value(record, keys):
    for key in keys:
        if key in record and isinstance(record[key], str):
            return record[key]
    lowered = {str(k).lower(): v for k, v in record.items()}
    for key in keys:
        value = lowered.get(key.lower())
        if isinstance(value, str):
            return value
    return None


def bilingual_values(record):
    result = {}
    lowered = {str(k).lower(): v for k, v in record.items()}
    for lang, keys in (("zh", ("zh", "zh_cn", "zh-cn", "chinese", "中文")),
                       ("en", ("en", "en_us", "en-us", "english", "英文"))):
        for key in keys:
            value = lowered.get(key.lower())
            if isinstance(value, str):
                result[lang] = value
                break
    return result


def records_from(collection, target_languages):
    """Copy explicitly supplied label text into canonical records."""
    output = []

    def add(record, fallback_id=None, forced_language=None):
        if isinstance(record, str):
            if len(target_languages) == 1 or forced_language:
                output.append({"id": fallback_id or "label_%03d" % (len(output) + 1),
                               "expected": record,
                               "language": forced_language or target_languages[0]})
            return
        if not isinstance(record, dict):
            return
        base_id = first_value(record, ID_KEYS) or fallback_id or "label_%03d" % (len(output) + 1)
        source = first_value(record, SOURCE_KEYS)
        bilingual = bilingual_values(record)
        if bilingual:
            for lang in target_languages:
                if lang in bilingual:
                    suffix = ":" + lang if len(target_languages) > 1 else ""
                    output.append({"id": base_id + suffix, "source": source,
                                   "expected": bilingual[lang], "language": lang})
            return
        expected = first_value(record, TARGET_KEYS)
        if expected is None:
            return
        lang = language(first_value(record, ("language", "lang", "语言"))) or forced_language
        if lang == "bilingual":
            lang = None
        if lang is None and len(target_languages) == 1:
            lang = target_languages[0]
        output.append({"id": base_id, "source": source, "expected": expected, "language": lang})

    if isinstance(collection, dict):
        bilingual = bilingual_values(collection)
        if bilingual or first_value(collection, TARGET_KEYS) is not None:
            add(collection)
        else:
            for source, target in collection.items():
                if isinstance(target, dict):
                    record = dict(target)
                    record.setdefault("source", source)
                    record.setdefault("id", str(source))
                    add(record)
                elif isinstance(target, str):
                    add({"id": str(source), "source": source, "expected": target})
    elif isinstance(collection, list):
        for index, record in enumerate(collection):
            add(record, "label_%03d" % (index + 1))
    # Keep exact duplicate declarations out, but never deduplicate different text.
    unique = []
    seen = set()
    for record in output:
        marker = (record.get("id"), record.get("expected"), record.get("language"))
        if marker not in seen:
            seen.add(marker)
            unique.append(record)
    return unique


def markdown_tables(text):
    lines = text.splitlines()
    for index in range(len(lines) - 1):
        if "|" not in lines[index] or not re.match(r"^\s*\|?\s*:?-+", lines[index + 1]):
            continue
        def cells(line):
            return [part.strip() for part in line.strip().strip("|").split("|")]
        headers = cells(lines[index])
        rows = []
        cursor = index + 2
        while cursor < len(lines) and "|" in lines[cursor]:
            values = cells(lines[cursor])
            if len(values) == len(headers):
                rows.append(dict(zip(headers, values)))
            cursor += 1
        lower = [h.lower() for h in headers]
        has_target = any(h in TARGET_KEYS or h in ("zh", "zh_cn", "chinese", "中文", "en", "english", "英文") for h in lower)
        zh_headers = {"zh", "zh_cn", "zh-cn", "chinese", "中文"}
        en_headers = {"en", "en_us", "en-us", "english", "英文"}
        has_bilingual_columns = bool(set(lower) & zh_headers) and bool(set(lower) & en_headers)
        has_source = any(h in SOURCE_KEYS for h in lower) or has_bilingual_columns
        if has_target and has_source:
            for row in rows:
                yield row


def json_blocks(text):
    for match in re.finditer(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S | re.I):
        try:
            yield json.loads(match.group(1))
        except json.JSONDecodeError:
            continue


def load_case_materials(value):
    if os.path.isdir(value):
        directory = value
        case_file = os.path.join(directory, "case.json")
        task_file = os.path.join(directory, "task.md")
    else:
        case_file = value
        directory = os.path.dirname(os.path.abspath(value))
        task_file = os.path.join(directory, "task.md")
    case = read_json(case_file) if os.path.isfile(case_file) else {}
    task_text = ""
    if os.path.isfile(task_file):
        with open(task_file, "r", encoding="utf-8-sig") as handle:
            task_text = handle.read()
    # A JSON task supplied directly is also accepted.
    if str(value).lower().endswith(".json") and os.path.basename(value).lower().startswith("task"):
        task_object = read_json(value)
        case = {"task": task_object}
    return case, task_text


def build_plan(case_value):
    case, task_text = load_case_materials(case_value)
    targets = []
    for key in TARGET_LANGUAGE_KEYS:
        for value in walk_named(case, {key}):
            for lang in languages_from(value):
                if lang not in targets:
                    targets.append(lang)
    # A top-level language field is explicit enough; nested per-label fields are not global targets.
    if isinstance(case, dict):
        for lang in languages_from(case.get("language", case.get("languages"))):
            if lang not in targets:
                targets.append(lang)
    for text in (task_text,):
        for match in re.finditer(r"(?:目标语言|输出语言|target language|output language)\s*[:：]\s*([^\n。;；]+)", text, re.I):
            for lang in languages_from(match.group(1).strip()):
                if lang not in targets:
                    targets.append(lang)
        for obj in json_blocks(text):
            for key in TARGET_LANGUAGE_KEYS:
                for value in walk_named(obj, {key}):
                    for lang in languages_from(value):
                        if lang not in targets:
                            targets.append(lang)
    if not targets:
        raise ValueError("target language is not explicitly declared in case/task")

    labels = []
    for collection in walk_named(case, COLLECTION_KEYS):
        labels.extend(records_from(collection, targets))
    for obj in json_blocks(task_text):
        for collection in walk_named(obj, COLLECTION_KEYS):
            labels.extend(records_from(collection, targets))
    for row in markdown_tables(task_text):
        labels.extend(records_from(row, targets))
    unique = []
    seen = set()
    for label in labels:
        marker = (label.get("id"), label.get("expected"), label.get("language"))
        if marker not in seen:
            seen.add(marker)
            unique.append(label)
    labels = unique
    if not labels:
        raise ValueError("no explicit replacement/bilingual label table found; refusing to invent translations")
    for label in labels:
        if not label.get("expected") or label.get("language") not in targets:
            raise ValueError("every planned label needs exact expected text and a requested language: %r" % label)
    case_id = case.get("case_id", case.get("id", "unknown")) if isinstance(case, dict) else "unknown"
    return {
        "schema_version": "1.0", "case_id": str(case_id), "target_languages": targets,
        "labels": labels, "translation_performed": False,
        "comparison": "exact Unicode string equality; digits, symbols, case, subscripts, units and qualifiers are significant",
    }


def layout_check(observed, names):
    containers = [observed]
    for key in ("layout", "layout_checks", "checks"):
        if isinstance(observed.get(key), dict):
            containers.append(observed[key])
    lowered_names = {name.lower() for name in names}
    for container in containers:
        for key, value in container.items():
            if str(key).lower() not in lowered_names:
                continue
            if isinstance(value, bool):
                return {"recorded": True, "pass": value, "measured": value}
            if isinstance(value, list):
                return {"recorded": True, "pass": len(value) == 0, "measured": value}
            if isinstance(value, dict):
                recorded = value.get("checked") is True or "issues" in value or "pass" in value
                issues = value.get("issues")
                passed = value.get("pass")
                if passed is None and isinstance(issues, list):
                    passed = len(issues) == 0
                return {"recorded": recorded, "pass": passed is True, "measured": value}
            return {"recorded": True, "pass": False, "measured": value}
    return {"recorded": False, "pass": False, "measured": None}


def artifact_check(checks, errors, name, passed, measured, note=None):
    checks.append({"name": name, "required": True, "measured": measured,
                   "pass": bool(passed), **({"note": note} if note else {})})
    if not passed:
        errors.append("artifact check failed: %s" % name)


def artifact_file(observed, key, problems):
    value = observed.get(key)
    if not isinstance(value, str) or not value.strip():
        problems.append("%s must be a non-empty path string" % key)
        return None
    path = os.path.abspath(value)
    if not os.path.isfile(path):
        problems.append("%s file does not exist: %s" % (key, value))
        return None
    return path


def bitmap_regions(value, size):
    problems = []
    regions = []
    if not isinstance(value, list) or not value:
        return [], ["target_regions must be a non-empty array of pixel rectangles"]
    for index, record in enumerate(value):
        if not isinstance(record, dict):
            problems.append("target_regions[%d] must be an object" % index)
            continue
        normalized = {}
        for key in ("x", "y", "width", "height"):
            item = record.get(key)
            if isinstance(item, bool) or not isinstance(item, (int, float)) or not math.isfinite(item) or int(item) != item:
                problems.append("target_regions[%d].%s must be a finite integer" % (index, key))
            else:
                normalized[key] = int(item)
        if len(normalized) != 4:
            continue
        x, y, width, height = (normalized[key] for key in ("x", "y", "width", "height"))
        if x < 0 or y < 0 or width <= 0 or height <= 0 or (size and (x + width > size[0] or y + height > size[1])):
            problems.append("target_regions[%d] is empty, negative, or outside the bitmap" % index)
        else:
            regions.append(normalized)
    return regions, problems


def audit_bitmap(observed):
    checks, errors = [], []
    problems = []
    source_path = artifact_file(observed, "source_image", problems)
    edited_path = artifact_file(observed, "edited_image", problems)
    tolerance = observed.get("tolerance", observed.get("bitmap_tolerance", 0))
    if isinstance(tolerance, bool) or not isinstance(tolerance, (int, float)) or not math.isfinite(tolerance) or not 0 <= tolerance <= 64:
        problems.append("tolerance must be a number from 0 through 64; larger values can conceal non-target edits")
        tolerance = 0
    source = edited = None
    size = None
    try:
        from PIL import Image, ImageChops, ImageDraw
    except ImportError as exc:
        artifact_check(checks, errors, "bitmap_inputs", False, {"error": "Pillow is required: %s" % exc})
        artifact_check(checks, errors, "bitmap_non_target_diff", False, {"executed": False})
        return checks, errors, None
    try:
        if source_path:
            source = Image.open(source_path)
            source.load()
        if edited_path:
            edited = Image.open(edited_path)
            edited.load()
    except Exception as exc:
        problems.append("cannot decode bitmap: %s" % exc)
    if source is not None and edited is not None:
        size = edited.size
        if source.size != edited.size:
            problems.append("source_image and edited_image dimensions differ: %r != %r" % (source.size, edited.size))
    elif edited is not None:
        size = edited.size
    elif source is not None:
        size = source.size
    regions, region_problems = bitmap_regions(observed.get("target_regions"), size)
    problems.extend(region_problems)
    measured_inputs = {"source_image": source_path, "edited_image": edited_path,
                       "source_size": source.size if source is not None else None,
                       "edited_size": edited.size if edited is not None else None,
                       "target_regions": regions, "tolerance": tolerance, "errors": problems}
    artifact_check(checks, errors, "bitmap_inputs", not problems, measured_inputs)
    if problems or source is None or edited is None:
        artifact_check(checks, errors, "bitmap_non_target_diff", False, {"executed": False, "errors": problems})
        return checks, errors, size

    source_rgba = source.convert("RGBA")
    edited_rgba = edited.convert("RGBA")
    difference = ImageChops.difference(source_rgba, edited_rgba)
    channels = difference.split()
    maximum = channels[0]
    for channel in channels[1:]:
        maximum = ImageChops.lighter(maximum, channel)
    changed = maximum.point(lambda value: 255 if value > tolerance else 0)
    target_mask = Image.new("L", size, 0)
    draw = ImageDraw.Draw(target_mask)
    for region in regions:
        x, y, width, height = (region[key] for key in ("x", "y", "width", "height"))
        draw.rectangle((x, y, x + width - 1, y + height - 1), fill=255)
    target_pixels = target_mask.histogram()[255]
    outside_pixels = size[0] * size[1] - target_pixels
    if outside_pixels <= 0:
        artifact_check(checks, errors, "bitmap_non_target_diff", False,
                       {"executed": False, "error": "target_regions cover the entire bitmap; no non-target pixels remain to audit",
                        "target_regions": regions, "dimensions": list(size)})
        return checks, errors, size
    outside = Image.new("L", size, 0)
    outside.paste(changed, mask=ImageChops.invert(target_mask))
    changed_outside = outside.histogram()[255]
    ratio = changed_outside / outside_pixels if outside_pixels else 0.0
    measured = {"executed": True, "tolerance": tolerance, "non_target_different_pixels": changed_outside,
                "non_target_pixels": outside_pixels, "non_target_different_ratio": ratio,
                "target_regions": regions, "dimensions": list(size)}
    artifact_check(checks, errors, "bitmap_non_target_diff", changed_outside == 0, measured,
                   "A pixel differs when any RGBA channel differs by more than tolerance; target rectangles are excluded.")
    return checks, errors, size


def svg_local_tag(element):
    return element.tag.rsplit("}", 1)[-1] if isinstance(element.tag, str) else ""


def svg_canvas(root):
    view_box = root.get("viewBox")
    if view_box:
        try:
            values = [float(item) for item in re.split(r"[\s,]+", view_box.strip()) if item]
            if len(values) == 4 and all(math.isfinite(item) for item in values) and values[2] > 0 and values[3] > 0:
                return values
        except ValueError:
            pass
    dimensions = []
    for key in ("width", "height"):
        match = re.fullmatch(r"\s*([+]?(?:\d+(?:\.\d*)?|\.\d+))(?:px)?\s*", root.get(key, ""), re.I)
        if not match:
            return None
        dimensions.append(float(match.group(1)))
    return tuple(dimensions) if all(item > 0 for item in dimensions) else None


def non_target_svg_dom(path, target_ids):
    try:
        root = ET.parse(path).getroot()
    except (ET.ParseError, OSError, UnicodeError) as exc:
        raise ValueError("invalid SVG XML in %s: %s" % (path, exc))
    if svg_local_tag(root) != "svg":
        raise ValueError("XML root must be <svg>: %s" % path)
    canvas = svg_canvas(root)
    indexed = {}
    parents = {child: parent for parent in root.iter() for child in parent}
    for element in root.iter():
        if element.get("id"):
            indexed.setdefault(element.get("id"), []).append(element)
    targets = []
    for target_id in target_ids:
        matches = indexed.get(target_id, [])
        if len(matches) != 1:
            raise ValueError("target element id %r must occur exactly once in %s" % (target_id, path))
        element = matches[0]
        if svg_local_tag(element) not in ("text", "tspan"):
            raise ValueError("target element id %r must be text/tspan, not %s" % (target_id, svg_local_tag(element)))
        targets.append(element)
    target_set = set(targets)
    for element in targets:
        ancestor = parents.get(element)
        while ancestor is not None:
            if ancestor in target_set:
                raise ValueError("nested target_element_ids are ambiguous")
            ancestor = parents.get(ancestor)
    for element in targets:
        parent = parents[element]
        # ElementTree.remove() also drops element.tail. Tail text after a tspan is
        # usually non-target scientific text and must remain part of the DOM diff.
        if element.tail:
            siblings = list(parent)
            position = siblings.index(element)
            if position:
                previous = siblings[position - 1]
                previous.tail = (previous.tail or "") + element.tail
            else:
                parent.text = (parent.text or "") + element.tail
        parent.remove(element)
    # Pretty-printing whitespace is not a graphical DOM change. Non-whitespace
    # text, every remaining attribute, and all graphics remain significant.
    for element in root.iter():
        if element.text is not None and not element.text.strip():
            element.text = None
        if element.tail is not None and not element.tail.strip():
            element.tail = None
    serialized = ET.tostring(root, encoding="unicode")
    canonical = ET.canonicalize(xml_data=serialized, with_comments=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest(), canvas


def audit_svg(observed):
    checks, errors = [], []
    problems = []
    source_path = artifact_file(observed, "source_svg", problems)
    edited_path = artifact_file(observed, "edited_svg", problems)
    target_ids = observed.get("target_element_ids")
    if (not isinstance(target_ids, list) or not target_ids or
            any(not isinstance(item, str) or not item for item in target_ids) or len(set(target_ids)) != len(target_ids)):
        problems.append("target_element_ids must be a non-empty array of unique, non-empty strings")
        target_ids = []
    canvas = None
    source_hash = edited_hash = None
    if not problems:
        try:
            source_hash, source_canvas = non_target_svg_dom(source_path, target_ids)
            edited_hash, edited_canvas = non_target_svg_dom(edited_path, target_ids)
            canvas = edited_canvas
            if source_canvas != edited_canvas:
                problems.append("source_svg and edited_svg canvas dimensions differ")
        except ValueError as exc:
            problems.append(str(exc))
            try:
                canvas = svg_canvas(ET.parse(edited_path).getroot())
            except Exception:
                canvas = None
    artifact_check(checks, errors, "svg_inputs", not problems,
                   {"source_svg": source_path, "edited_svg": edited_path,
                    "target_element_ids": target_ids, "errors": problems})
    dom_pass = not problems and source_hash is not None and source_hash == edited_hash
    artifact_check(checks, errors, "svg_non_target_dom_diff", dom_pass,
                   {"executed": source_hash is not None and edited_hash is not None,
                    "non_target_changed": source_hash is not None and edited_hash is not None and source_hash != edited_hash,
                    "source_non_target_canonical_sha256": source_hash,
                    "edited_non_target_canonical_sha256": edited_hash,
                    "target_element_ids": target_ids, "errors": problems})
    return checks, errors, canvas


def audit_label_boxes(observed, canvas):
    checks, errors = [], []
    if "label_boxes" not in observed:
        return checks, errors
    raw = observed.get("label_boxes")
    problems = []
    boxes = []
    if not isinstance(raw, list) or not raw:
        raw = []
        problems.append("label_boxes must be a non-empty array when supplied")
    if canvas is None:
        problems.append("label_boxes require a measurable edited SVG viewBox/width-height or bitmap canvas")
    for index, record in enumerate(raw):
        if not isinstance(record, dict):
            problems.append("label_boxes[%d] must be an object" % index)
            continue
        box = {}
        for key in ("id", "x", "y", "width", "height", "font_size"):
            value = record.get(key)
            if key == "id":
                if not isinstance(value, str) or not value:
                    problems.append("label_boxes[%d].id must be non-empty" % index)
                else:
                    box[key] = value
            elif isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                problems.append("label_boxes[%d].%s must be a finite number" % (index, key))
            else:
                box[key] = float(value)
        if len(box) == 6:
            boxes.append(box)
    ids = [box["id"] for box in boxes]
    duplicate_ids = sorted({item for item in ids if ids.count(item) > 1})
    if duplicate_ids:
        problems.append("label_boxes ids must be unique: %s" % duplicate_ids)
    canvas_bounds = None
    if canvas is not None:
        if len(canvas) == 4:
            canvas_bounds = tuple(float(value) for value in canvas)
        elif len(canvas) == 2:
            canvas_bounds = (0.0, 0.0, float(canvas[0]), float(canvas[1]))
        else:
            problems.append("unsupported canvas measurement")
    bounds_failures = []
    for box in boxes:
        if box["width"] <= 0 or box["height"] <= 0:
            bounds_failures.append({"id": box["id"], "reason": "non-positive size"})
        elif canvas_bounds:
            x0, y0, canvas_width, canvas_height = canvas_bounds
            if (box["x"] < x0 - 1e-9 or box["y"] < y0 - 1e-9 or
                    box["x"] + box["width"] > x0 + canvas_width + 1e-9 or
                    box["y"] + box["height"] > y0 + canvas_height + 1e-9):
                bounds_failures.append({"id": box["id"], "reason": "outside canvas", "canvas": list(canvas_bounds)})
    artifact_check(checks, errors, "label_box_bounds", not problems and not bounds_failures,
                   {"canvas": list(canvas) if canvas else None, "schema_errors": problems, "failures": bounds_failures})
    overlaps = []
    for left_index, left in enumerate(boxes):
        for right in boxes[left_index + 1:]:
            overlap_width = min(left["x"] + left["width"], right["x"] + right["width"]) - max(left["x"], right["x"])
            overlap_height = min(left["y"] + left["height"], right["y"] + right["height"]) - max(left["y"], right["y"])
            if overlap_width > 0 and overlap_height > 0:
                overlaps.append({"ids": [left["id"], right["id"]], "overlap_width": overlap_width, "overlap_height": overlap_height})
    artifact_check(checks, errors, "label_box_overlap", not overlaps, {"overlap_pairs": overlaps})
    minimum = observed.get("min_font_size", 6.0)
    minimum_valid = not isinstance(minimum, bool) and isinstance(minimum, (int, float)) and math.isfinite(minimum) and minimum > 0
    too_small = [{"id": box["id"], "font_size": box["font_size"]} for box in boxes
                 if box["font_size"] <= 0 or minimum_valid and box["font_size"] < minimum]
    artifact_check(checks, errors, "label_box_min_font_size", minimum_valid and not too_small,
                   {"minimum": minimum, "failures": too_small})
    return checks, errors


def audit_real_artifacts(observed):
    bitmap_keys = {"source_image", "edited_image", "target_regions"}
    svg_keys = {"source_svg", "edited_svg", "target_element_ids"}
    has_bitmap = any(key in observed for key in bitmap_keys)
    has_svg = any(key in observed for key in svg_keys)
    checks, errors = [], []
    canvas = None
    if has_bitmap and has_svg:
        artifact_check(checks, errors, "artifact_evidence", False,
                       {"error": "provide exactly one bitmap or SVG artifact pair, not both"})
    elif has_bitmap:
        checks, errors, canvas = audit_bitmap(observed)
    elif has_svg:
        checks, errors, canvas = audit_svg(observed)
    else:
        artifact_check(checks, errors, "artifact_evidence", False,
                       {"error": "real delivery requires source_image/edited_image/target_regions or source_svg/edited_svg/target_element_ids; observation declarations alone are insufficient"})
    box_checks, box_errors = audit_label_boxes(observed, canvas)
    checks.extend(box_checks)
    errors.extend(box_errors)
    return checks, errors


def verify_plan(plan, observed):
    errors = []
    checks = []

    def add(name, passed, measured, note=None):
        checks.append({"name": name, "required": True, "measured": measured,
                       "pass": bool(passed), **({"note": note} if note else {})})

    expected = plan.get("labels", [])
    targets = plan.get("target_languages", [])
    if not isinstance(expected, list) or not expected:
        errors.append("plan.labels must be a non-empty array")
        expected = []
    if not isinstance(targets, list) or not targets or any(item not in ("zh", "en") for item in targets):
        errors.append("plan.target_languages must explicitly contain zh and/or en")
        targets = []
    raw_labels = observed.get("labels", observed.get("observed"))
    if isinstance(raw_labels, dict):
        raw_labels = [{"id": key, "text": value} for key, value in raw_labels.items()]
    if not isinstance(raw_labels, list):
        raw_labels = []
        errors.append("observed.labels must be an array or id-to-text object")
    actual = {}
    duplicates = []
    for index, record in enumerate(raw_labels):
        if not isinstance(record, dict):
            errors.append("observed label %d is not an object" % index)
            continue
        lid = record.get("id", record.get("label_id"))
        text = record.get("text", record.get("observed", record.get("value")))
        lang = language(record.get("language", record.get("lang")))
        if not isinstance(lid, str) or not lid:
            errors.append("observed label %d has no id" % index)
            continue
        if lid in actual:
            duplicates.append(lid)
        actual[lid] = {"text": text, "language": lang}
    plan_errors = []
    valid_expected = []
    for index, record in enumerate(expected):
        if not isinstance(record, dict):
            plan_errors.append("plan label %d is not an object" % index)
            continue
        lid = record.get("id")
        wanted_text = record.get("expected")
        wanted_language = record.get("language")
        if not isinstance(lid, str) or not lid.strip():
            plan_errors.append("plan label %d has no non-empty string id" % index)
            continue
        if not isinstance(wanted_text, str) or not wanted_text:
            plan_errors.append("plan label %s has no non-empty expected string" % lid)
            continue
        if wanted_language not in ("zh", "en") or wanted_language not in targets:
            plan_errors.append("plan label %s has invalid/unrequested language %r" % (lid, wanted_language))
            continue
        valid_expected.append(record)
    add("plan_label_schema", not plan_errors and len(valid_expected) == len(expected), plan_errors)
    errors.extend(plan_errors)
    expected_ids = [record.get("id") for record in valid_expected]
    expected_duplicates = sorted({lid for lid in expected_ids if expected_ids.count(lid) > 1})
    expected_by_id = {record["id"]: record for record in valid_expected}
    missing = [lid for lid in expected_by_id if lid not in actual]
    unexpected = [lid for lid in actual if lid not in expected_by_id]
    mismatches = []
    wrong_languages = []
    for lid, wanted in expected_by_id.items():
        if lid not in actual:
            continue
        got = actual[lid]
        # Deliberately no whitespace, Unicode compatibility, number, or case normalization.
        if got["text"] != wanted["expected"]:
            mismatches.append({"id": lid, "expected": wanted["expected"], "observed": got["text"]})
        if got["language"] != wanted["language"]:
            wrong_languages.append({"id": lid, "expected": wanted["language"], "observed": got["language"]})
    extra_recorded = "extra_labels" in observed or "extras" in observed
    declared_extra = observed.get("extra_labels", observed.get("extras", []))
    if not isinstance(declared_extra, list):
        errors.append("extra_labels must be an explicitly recorded array")
        declared_extra = []
    if not extra_recorded:
        errors.append("extra_labels must be explicitly recorded")
    unrequested_recorded = "unrequested_languages" in observed
    declared_unrequested = observed.get("unrequested_languages", [])
    if not isinstance(declared_unrequested, list):
        errors.append("unrequested_languages must be an explicitly recorded array")
        declared_unrequested = []
    if not unrequested_recorded:
        errors.append("unrequested_languages must be explicitly recorded")
    unrequested = wrong_languages + [{"declared": item} for item in declared_unrequested]
    add("missing_labels", not missing, missing)
    add("unexpected_or_extra_labels", not unexpected and not declared_extra and not duplicates and not expected_duplicates and extra_recorded,
        {"unexpected_ids": unexpected, "extra_labels": declared_extra, "duplicate_observed_ids": duplicates,
         "duplicate_plan_ids": expected_duplicates, "explicitly_recorded": extra_recorded})
    add("exact_label_text", not mismatches, mismatches,
        "Exact comparison preserves digits, symbols, subscripts, units and scientific qualifiers.")
    add("requested_languages_only", not unrequested and unrequested_recorded,
        {"items": unrequested, "explicitly_recorded": unrequested_recorded})
    for canonical, aliases in (
        ("line_breaks", ("line_breaks", "linebreaks", "换行")),
        ("overlap", ("overlap", "overlaps", "重叠")),
        ("occlusion", ("occlusion", "occlusions", "遮挡")),
        ("non_target_changes", ("non_target_changes", "non_target_change", "非目标改变")),
    ):
        result = layout_check(observed, aliases)
        add(canonical, result["recorded"] and result["pass"], result["measured"],
            "Must be explicitly recorded from Agent visual review; pass means no unresolved issue." if not result["recorded"] else None)
    reviewed_output = observed.get("reviewed_output")
    method = observed.get("observation_method")
    add("real_output_visual_review", bool(reviewed_output) and method == "agent_visual_review",
        {"reviewed_output": reviewed_output, "observation_method": method},
        "This is a provenance declaration, not OCR or independent proof of visual truth.")
    artifact_checks, artifact_errors = audit_real_artifacts(observed)
    errors.extend(artifact_errors)
    errors.extend(["missing labels: %s" % missing] if missing else [])
    errors.extend(["unexpected labels: %s" % unexpected] if unexpected else [])
    errors.extend(["exact text mismatch: %s" % item["id"] for item in mismatches])
    errors.extend(["wrong/unrequested language: %s" % item.get("id", "declared") for item in unrequested])
    errors.extend(["layout/review check failed: %s" % item["name"] for item in checks if not item["pass"] and item["name"] not in {
        "missing_labels", "unexpected_or_extra_labels", "exact_label_text", "requested_languages_only"
    }])
    return {
        "pass": not errors and all(item["pass"] for item in checks),
        "case_id": plan.get("case_id"), "target_languages": targets,
        "checks": checks, "artifact_checks": artifact_checks, "errors": errors,
        "note": "Exact-text and Agent-observation audit plus real bitmap/SVG comparisons; no OCR, translation, rendering, or image editing was executed. Automated checks do not prove scientific quality.",
    }


def command_plan(args):
    plan = build_plan(args.case)
    write_json(args.out, plan)
    print(json.dumps({"ok": True, "out": args.out, "label_count": len(plan["labels"]),
                      "target_languages": plan["target_languages"], "translation_performed": False}, ensure_ascii=False, indent=2))
    return 0


def command_verify(args):
    try:
        plan = read_json(args.plan)
        observed = read_json(args.observed)
        if not isinstance(plan, dict) or not isinstance(observed, dict):
            raise ValueError("plan and observed roots must be objects")
        audit = verify_plan(plan, observed)
    except Exception as exc:
        audit = {"pass": False, "checks": [{"name": "input", "required": True, "measured": None, "pass": False}],
                 "errors": [str(exc)], "note": "Verification failed before comparison; no OCR was performed."}
    write_json(args.out, audit)
    print(json.dumps(audit, ensure_ascii=False, indent=2))
    return 0 if audit["pass"] else 1


def _self_test():
    with tempfile.TemporaryDirectory(prefix="labelcheck_selftest_") as tmp:
        case = {
            "case_id": "synthetic-label", "target_language": "en",
            "replacements": [
                {"id": "title", "from": "Control", "to": "Control (n = 3)"},
                {"id": "axis", "from": "bad", "to": "H₂O at 25 °C"},
            ],
        }
        case_file = os.path.join(tmp, "case.json")
        write_json(case_file, case)
        plan = build_plan(case_file)
        assert [item["expected"] for item in plan["labels"]] == ["Control (n = 3)", "H₂O at 25 °C"]
        source_svg = os.path.join(tmp, "source.svg")
        edited_svg = os.path.join(tmp, "real-output.svg")
        with open(source_svg, "w", encoding="utf-8") as handle:
            handle.write("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 200 100'><path id='curve' d='M0 0L1 1'/><text id='title'>Control</text><text id='axis'>bad</text></svg>")
        with open(edited_svg, "w", encoding="utf-8") as handle:
            handle.write("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 200 100'><path id='curve' d='M0 0L1 1'/><text id='title'>Control (n = 3)</text><text id='axis'>H₂O at 25 °C</text></svg>")
        clean_layout = {name: {"checked": True, "issues": []} for name in
                        ("line_breaks", "overlap", "occlusion", "non_target_changes")}
        observed = {
            "reviewed_output": edited_svg, "observation_method": "agent_visual_review",
            "source_svg": source_svg, "edited_svg": edited_svg, "target_element_ids": ["title", "axis"],
            "labels": [{"id": item["id"], "text": item["expected"], "language": "en"} for item in plan["labels"]],
            "extra_labels": [], "unrequested_languages": [], "layout": clean_layout,
        }
        assert verify_plan(plan, observed)["pass"]
        failures = 0
        changed = json.loads(json.dumps(observed)); changed["labels"][0]["text"] = "Control (n=3)"
        assert not verify_plan(plan, changed)["pass"]; failures += 1
        changed = json.loads(json.dumps(observed)); changed["labels"].pop()
        assert not verify_plan(plan, changed)["pass"]; failures += 1
        changed = json.loads(json.dumps(observed)); changed["labels"][0]["language"] = "zh"
        assert not verify_plan(plan, changed)["pass"]; failures += 1
        changed = json.loads(json.dumps(observed)); changed["extra_labels"] = ["unrequested"]
        assert not verify_plan(plan, changed)["pass"]; failures += 1
        changed = json.loads(json.dumps(observed)); del changed["layout"]["overlap"]
        assert not verify_plan(plan, changed)["pass"]; failures += 1
        changed = json.loads(json.dumps(observed)); changed["layout"]["non_target_changes"] = {"checked": True, "issues": ["arrow moved"]}
        assert not verify_plan(plan, changed)["pass"]; failures += 1
        print(json.dumps({"ok": True, "exact_comparison": True, "failing_cases_detected": failures,
                          "translation_performed": False, "ocr_performed": False}, ensure_ascii=False, indent=2))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Literal scientific label planning and Agent-observation audit (no OCR/translation)")
    sub = parser.add_subparsers(dest="command")
    plan = sub.add_parser("plan")
    plan.add_argument("--case", required=True, help="case.json, task JSON, or input directory")
    plan.add_argument("--out", required=True)
    verify = sub.add_parser("verify")
    verify.add_argument("--plan", required=True)
    verify.add_argument("--observed", required=True)
    verify.add_argument("--out", required=True, help="label_audit.json path")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.self_test:
            return _self_test()
        if args.command == "plan":
            return command_plan(args)
        if args.command == "verify":
            return command_verify(args)
        parser.error("use plan, verify, or --self-test")
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc), "translation_performed": False}, ensure_ascii=False, indent=2))
        return 2


if __name__ == "__main__":
    sys.exit(main())
